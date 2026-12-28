------------------------------ MODULE HitlResume ------------------------------
(*
  Model: HITL request answer + at-most-once worker resume under duplicate tasks.

  Implementation mapped to this model:
  - app/domain/requests.py
      respond_to_request -> Respond / DuplicateSame / DuplicateDifferent /
                            Cancel / Expire. Answers are serialized by a row
                            lock; the first answer wins, an identical answer is
                            idempotent (no resume enqueued), a different answer
                            is rejected with 409.
  - app/domain/watchdog.py
      _expire_requests  -> Expire
  - app/worker/attempt.py
      resume_requirement -> Resume. The worker locks the request row, checks
                            payload._runtime.worker_resume_claimed, sets the
                            claim and then calls resume_from_request.
  - app/worker/tickets.py
      stop_ticket -> StopTicket (cancels pending requests/cards when STOP wins)

  Abstracted away:
  - payload contents except the claim flag; ticket/assignment/run internals
  - Agno calls and their latency (resume is one atomic step here)
  - a worker crash between committing the claim and finishing the run. The
    real code intentionally commits the claim first (at-most-once resume);
    app/domain/watchdog.py now fails a stale awaiting_answer ticket with a
    retryable system_problem card for that case. That recovery path is
    covered by tests/test_w7_quality_edges.py, not modelled as a TLA action.
*)

EXTENDS Naturals, TLC

Actions == {"approve", "deny"}
Values == {"v1", "v2"}

VARIABLES
  reqStatus,      \* pending / answered / cancelled / expired
  reqAction,      \* none / approve / deny
  reqValue,       \* none / v1 / v2
  cardState,      \* none / pending / answered / cancelled / expired
  ticketStage,    \* awaiting_answer / done / stopped
  claimed,        \* payload._runtime.worker_resume_claimed
  runs,           \* executed resumes (bounded by at-most-once claim)
  enqueued,       \* resume tasks enqueued by accepted answers (0..1)
  answeredCount   \* accepted first answers (0..1)

vars == <<reqStatus, reqAction, reqValue, cardState, ticketStage,
         claimed, runs, enqueued, answeredCount>>

Init ==
  /\ reqStatus = "pending"
  /\ reqAction = "none"
  /\ reqValue = "none"
  /\ cardState = "pending"
  /\ ticketStage = "awaiting_answer"
  /\ claimed = FALSE
  /\ runs = 0
  /\ enqueued = 0
  /\ answeredCount = 0

(* First accepted answer: pending -> answered, card synced, one resume task. *)
Respond(action, value) ==
  /\ reqStatus = "pending"
  /\ reqAction = "none"
  /\ reqStatus' = "answered"
  /\ reqAction' = action
  /\ reqValue' = value
  /\ cardState' = IF cardState = "pending" THEN "answered" ELSE cardState
  /\ enqueued' = 1
  /\ answeredCount' = 1
  /\ UNCHANGED <<ticketStage, claimed, runs>>

(* Duplicate identical response: idempotent accepted, no extra resume task. *)
DuplicateSame(action, value) ==
  /\ reqStatus = "answered"
  /\ reqAction = action
  /\ reqValue = value
  /\ UNCHANGED vars

(* Conflicting duplicate response: rejected, state untouched. *)
DuplicateDifferent(action, value) ==
  /\ reqStatus = "answered"
  /\ ~(reqAction = action /\ reqValue = value)
  /\ UNCHANGED vars

Cancel ==
  /\ reqStatus = "pending"
  /\ reqStatus' = "cancelled"
  /\ cardState' = IF cardState = "pending" THEN "cancelled" ELSE cardState
  /\ UNCHANGED <<reqAction, reqValue, ticketStage, claimed, runs,
                 enqueued, answeredCount>>

Expire ==
  /\ reqStatus = "pending"
  /\ reqStatus' = "expired"
  /\ cardState' = IF cardState = "pending" THEN "expired" ELSE cardState
  /\ UNCHANGED <<reqAction, reqValue, ticketStage, claimed, runs,
                 enqueued, answeredCount>>

StopTicket ==
  /\ ticketStage = "awaiting_answer"
  /\ reqStatus = "pending"
  /\ ticketStage' = "stopped"
  /\ reqStatus' = "cancelled"
  /\ cardState' = IF cardState = "pending" THEN "cancelled" ELSE cardState
  /\ UNCHANGED <<reqAction, reqValue, claimed, runs, enqueued, answeredCount>>

(* Duplicate resume tasks are delivered at least once; only one may claim. *)
Resume ==
  /\ reqStatus = "answered"
  /\ ~claimed
  /\ ticketStage = "awaiting_answer"
  /\ reqAction /= "none"
  /\ claimed' = TRUE
  /\ runs' = runs + 1
  /\ ticketStage' \in {"done", "awaiting_answer"}
  /\ UNCHANGED <<reqStatus, reqAction, reqValue, cardState, enqueued,
                 answeredCount>>

(* A stopped ticket must never resume the run. *)
ResumeAfterStop ==
  /\ reqStatus = "answered"
  /\ ticketStage = "stopped"
  /\ UNCHANGED vars

Next ==
  \/ \E a \in Actions, v \in Values : Respond(a, v)
  \/ \E a \in Actions, v \in Values : DuplicateSame(a, v)
  \/ \E a \in Actions, v \in Values : DuplicateDifferent(a, v)
  \/ Cancel
  \/ Expire
  \/ StopTicket
  \/ Resume
  \/ ResumeAfterStop
  \/ UNCHANGED vars

Spec ==
  /\ Init
  /\ [][Next]_vars
  /\ WF_vars(Resume)

--------------------------------------------------------------------------------
(* Safety invariants *)

TypeOK ==
  /\ reqStatus \in {"pending", "answered", "cancelled", "expired"}
  /\ reqAction \in {"none", "approve", "deny"}
  /\ reqValue \in {"none", "v1", "v2"}
  /\ cardState \in {"none", "pending", "answered", "cancelled", "expired"}
  /\ ticketStage \in {"awaiting_answer", "done", "stopped"}
  /\ claimed \in BOOLEAN
  /\ runs \in 0..1
  /\ enqueued \in 0..1
  /\ answeredCount \in 0..1

(* Only the first accepted answer is recorded; duplicates never rewrite it. *)
OneAcceptedAnswer ==
  /\ answeredCount <= 1
  /\ (answeredCount = 1) <=> (reqStatus = "answered" \/ claimed)
  /\ (answeredCount = 1) => reqAction /= "none"

(* Every resume attempt is claimed at most once; duplicate tasks are no-ops. *)
AtMostOnceResume ==
  runs <= 1

(* A resume can only run for a request that was answered and has an action. *)
ResumeNeedsAnswer ==
  (runs = 1) => (answeredCount = 1 /\ claimed /\ reqAction /= "none")

(* Each accepted answer enqueues at most one resume task. *)
AtMostOneEnqueue ==
  enqueued <= 1
  /\ (enqueued = 1) <=> (answeredCount = 1)

(* A stopped ticket never resumes and cannot end up done via a resume. *)
StoppedNeverResumes ==
  (ticketStage = "stopped") => (runs = 0 /\ ~claimed)

(* Pending card implies pending request (no orphan pending UI). *)
CardTracksRequest ==
  (cardState = "pending") => (reqStatus = "pending")

(* Terminal ticket done means a resume actually ran for an answered request. *)
DoneMeansResumed ==
  (ticketStage = "done") => (runs = 1 /\ reqStatus = "answered")

(* Liveness: an answered request on an awaiting ticket is eventually claimed by
   exactly one resume task. Resume may finish the ticket or pause it again
   (awaiting_answer with a new pending request); either way this request's
   claim is permanent. *)
AnsweredEventuallyResolved ==
  (reqStatus = "answered" /\ ticketStage = "awaiting_answer")
    ~> claimed

================================================================================
