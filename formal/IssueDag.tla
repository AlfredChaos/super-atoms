------------------------------ MODULE IssueDag ------------------------------
(*
  Model: Issue status projection, dependency DAG acyclicity, blocked dispatch,
  and the explicit-patch-only `done` gate.

  Implementation mapped to this model:
  - app/domain/issues.py
      add_dependency / create_issue(depends_on) -> AddDep: rejects self edges,
        duplicate edges and edges that would close a cycle (DFS from the new
        dependency back to the issue).
      remove_dependency                         -> RemoveDep.
      process_issue_inbox_event / maybe_dispatch_issue -> StartTicket:
        requires every dependency `done` and no active ticket, then
        sync_issue_status_for_ticket sets the Issue to in_progress.
      sync_issue_status_for_ticket              -> run after a linked Ticket
        starts / is delivered / fails or is stopped:
          active ticket exists            -> in_progress (unless Issue done)
          no active + a done/delivered    -> in_review (unless Issue done)
          no active + no delivered + in_progress -> todo (failure/stop release)
          Issue done                      -> never changed by projection
      patch_issue                               -> PatchStatus: the ONLY writer
        allowed to set `done` (also callable from Milo update_issue).
  - app/domain/tickets.py / app/worker/attempt.py
      activeTicket flag abstracts queued/working/awaiting_answer/awaiting_review.

  Abstracted away:
  - Ticket internals, retries, assignee checks, policy paused, inbox events,
    dedupe keys and event ordering.
  - Manual dispatch_issue does NOT check Issue.status (only assignee, deps,
    active ticket, paused), so StartTicket is enabled for any Issue status,
    including done/in_review. This is a known gap listed in the report.
  - Each action is one serialized transaction. add_dependency has no project
    lock, so two concurrent opposing AddDep transactions could each pass the
    cycle check; that race is not representable in the atomic-action model and
    is listed as a gap / follow-up test.

  No liveness properties (safety only).
*)

EXTENDS Naturals, FiniteSets, TLC

CONSTANT Issues
Statuses == {"todo", "in_progress", "in_review", "done"}
SyncActions == {"start", "deliver", "cancel"}

VARIABLES
  status,         \* issues.status per issue
  dep,            \* dep[i] = set of issues that i depends on
  activeTicket,   \* an active (queued/working/awaiting_*) Ticket exists for i
  delivered,      \* ghost: some Ticket for i is done + outcome=delivered
  prevStatus,     \* ghost: status[lastIssue] before the last action
  lastAction,     \* ghost: last action name
  lastIssue       \* ghost: issue targeted by the last action

vars == <<status, dep, activeTicket, delivered, prevStatus, lastAction,
          lastIssue>>

RECURSIVE Closure(_, _)
Closure(d, S) ==
  LET Next == S \cup {y \in Issues : \E x \in S : y \in d[x]}
  IN IF Next = S THEN S ELSE Closure(d, Next)

(* Adding edge (i depends on j) closes a cycle iff j can already reach i. *)
WouldCycle(d, i, j) == i \in Closure(d, {j})

Symmetry == Permutations(Issues)

Init ==
  /\ status = [i \in Issues |-> "todo"]
  /\ dep = [i \in Issues |-> {}]
  /\ activeTicket = [i \in Issues |-> FALSE]
  /\ delivered = [i \in Issues |-> FALSE]
  /\ prevStatus = "todo"
  /\ lastAction = "init"
  /\ lastIssue = CHOOSE i \in Issues : TRUE

(* A dispatch event / accepted ticket creates an active Ticket and the
   projection runs. Deps must all be done; Issue status is NOT a guard here
   (manual dispatch_issue and process_issue_inbox_event do not check it). *)
StartTicket(i) ==
  /\ i \in Issues
  /\ ~activeTicket[i]
  /\ \A j \in dep[i] : status[j] = "done"
  /\ activeTicket' = [activeTicket EXCEPT ![i] = TRUE]
  /\ status' = IF status[i] = "done" THEN status
               ELSE [status EXCEPT ![i] = "in_progress"]
  /\ prevStatus' = status[i]
  /\ lastAction' = "start"
  /\ lastIssue' = i
  /\ UNCHANGED <<dep, delivered>>

(* Ticket done + outcome=delivered: projection moves non-done Issues to
   in_review; a done Issue is never changed by the projection. *)
DeliverTicket(i) ==
  /\ i \in Issues
  /\ activeTicket[i]
  /\ activeTicket' = [activeTicket EXCEPT ![i] = FALSE]
  /\ delivered' = [delivered EXCEPT ![i] = TRUE]
  /\ status' = IF status[i] = "done" THEN status
               ELSE [status EXCEPT ![i] = "in_review"]
  /\ prevStatus' = status[i]
  /\ lastAction' = "deliver"
  /\ lastIssue' = i
  /\ UNCHANGED <<dep>>

(* Ticket stopped or failed: projection releases in_progress back to todo only
   when no delivered Ticket exists; done/in_review are not downgraded. *)
CancelTicket(i) ==
  /\ i \in Issues
  /\ activeTicket[i]
  /\ activeTicket' = [activeTicket EXCEPT ![i] = FALSE]
  /\ status' = IF status[i] = "done" THEN status
               ELSE IF delivered[i] THEN [status EXCEPT ![i] = "in_review"]
               ELSE IF status[i] = "in_progress" THEN [status EXCEPT ![i] = "todo"]
               ELSE status
  /\ prevStatus' = status[i]
  /\ lastAction' = "cancel"
  /\ lastIssue' = i
  /\ UNCHANGED <<dep, delivered>>

(* Owner (PATCH /api/issues/{id}) or Milo update_issue both call patch_issue;
   any status -> any status is allowed, including -> done. *)
PatchStatus(i, s) ==
  /\ i \in Issues
  /\ s \in Statuses
  /\ status' = [status EXCEPT ![i] = s]
  /\ prevStatus' = status[i]
  /\ lastAction' = "patch"
  /\ lastIssue' = i
  /\ UNCHANGED <<dep, activeTicket, delivered>>

AddDep(i, j) ==
  /\ i \in Issues
  /\ j \in Issues
  /\ i # j
  /\ j \notin dep[i]
  /\ ~WouldCycle(dep, i, j)
  /\ dep' = [dep EXCEPT ![i] = dep[i] \cup {j}]
  /\ prevStatus' = status[i]
  /\ lastAction' = "add-dep"
  /\ lastIssue' = i
  /\ UNCHANGED <<status, activeTicket, delivered>>

RemoveDep(i, j) ==
  /\ i \in Issues
  /\ j \in Issues
  /\ j \in dep[i]
  /\ dep' = [dep EXCEPT ![i] = dep[i] \ {j}]
  /\ prevStatus' = status[i]
  /\ lastAction' = "remove-dep"
  /\ lastIssue' = i
  /\ UNCHANGED <<status, activeTicket, delivered>>

Next ==
  \/ \E i \in Issues : StartTicket(i)
  \/ \E i \in Issues : DeliverTicket(i)
  \/ \E i \in Issues : CancelTicket(i)
  \/ \E i \in Issues, s \in Statuses : PatchStatus(i, s)
  \/ \E i, j \in Issues : AddDep(i, j)
  \/ \E i, j \in Issues : RemoveDep(i, j)
  \/ UNCHANGED vars

Spec == Init /\ [][Next]_vars

--------------------------------------------------------------------------------
(* Safety invariants *)

TypeOK ==
  /\ status \in [Issues -> Statuses]
  /\ dep \in [Issues -> SUBSET Issues]
  /\ activeTicket \in [Issues -> BOOLEAN]
  /\ delivered \in [Issues -> BOOLEAN]
  /\ prevStatus \in Statuses
  /\ lastAction \in {"init", "start", "deliver", "cancel", "patch",
                     "add-dep", "remove-dep"}
  /\ lastIssue \in Issues

CycleExists ==
  \E i \in Issues : \E j \in dep[i] : i \in Closure(dep, {j})

(* Dependency graph never contains a cycle (including self edges). *)
Acyclic == ~CycleExists

(* A Ticket can only be started when every dependency of that Issue is done. *)
StartOnlyWhenDepsDone ==
  (lastAction = "start") => (\A j \in dep[lastIssue] : status[j] = "done")

(* The Ticket projection never writes `done`; only an explicit patch does. *)
SyncNeverCreatesDone ==
  (lastAction \in SyncActions /\ prevStatus # "done") =>
    (status[lastIssue] # "done")

(* Once done, the Ticket projection never changes the Issue status. *)
SyncPreservesDone ==
  (lastAction \in SyncActions /\ prevStatus = "done") =>
    (status[lastIssue] = "done")

(* Active Ticket projecting onto a non-done Issue always yields in_progress. *)
StartSetsInProgress ==
  (lastAction = "start" /\ prevStatus # "done") =>
    (status[lastIssue] = "in_progress")

(* Delivered Ticket projects a non-done Issue to in_review, never done. *)
DeliverSetsInReview ==
  (lastAction = "deliver" /\ prevStatus # "done") =>
    (status[lastIssue] = "in_review")

(* Failed/stopped Ticket releases in_progress back to todo without delivery. *)
FailureReleasesToTodo ==
  (lastAction = "cancel" /\ prevStatus = "in_progress" /\ ~delivered[lastIssue]) =>
    (status[lastIssue] = "todo")

(* A prior delivered Ticket keeps the Issue in_review even if a later Ticket
   fails/stops. *)
PriorDeliveryKeepsInReview ==
  (lastAction = "cancel" /\ prevStatus = "in_progress" /\ delivered[lastIssue]) =>
    (status[lastIssue] = "in_review")

(* cancel/fail never downgrades in_review when nothing was delivered. *)
InReviewKeptOnCancel ==
  (lastAction = "cancel" /\ prevStatus = "in_review") =>
    (status[lastIssue] = "in_review")

================================================================================
