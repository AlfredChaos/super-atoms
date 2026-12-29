------------------------------ MODULE TicketLifecycle ------------------------------
(*
  Model: Ticket stage machine - decision gate, attempt lifecycle, pause/resume,
  failure, watchdog timeouts, STOP and owner retry.

  Implementation mapped to this model:
  - app/domain/inbox.py
      finalize_decision -> Decide: only outcome=accept creates a Ticket. Outcome
        ignore / clarify / stop / would_accept records a Decision + card and
        completes (or cancels) the message without creating a Ticket or Issue.
  - app/domain/tickets.py
      start_attempt         -> StartAttempt (queued -> working)
      record_pause          -> Pause (working -> awaiting_answer)
      fail_attempt          -> Fail (active -> failed, outcome=failed; no STOP guard)
      mark_attempt_done     -> Complete (working -> done, outcome=delivered;
                               refuses if ticket is terminal or STOP was requested)
      stop_ticket           -> FinalizeStop (non-terminal + cancel_requested ->
                               done, outcome=stopped; keeps cancel_requested_at,
                               never writes delivered)
      reset_ticket_for_retry -> Retry (only failed/blocked -> queued, outcome
                               cleared, cancel_requested_at cleared, attempt+1)
  - app/worker/attempt.py
      _apply_nova_result / resume_requirement -> Resume: awaiting_answer can end
        done+delivered, pause again (new request), or fail. STOP requested before
        resume finalization wins (stop_ticket).
      _run_generation_pipeline: complete/fail paths above.
  - app/domain/watchdog.py
      _block_or_fail_stale_tickets -> WatchdogBlock (queued -> blocked; code
        also clears cancel_requested_at, modelled here).
      _fail_timed_out_assignments / _fail_stale_awaiting_answer -> Fail.
  - app/domain/messages.py
      stop_conversation -> RequestStop (sets cancel_requested_at on an active
        ticket; only queued/working/awaiting_answer/awaiting_review are active).
      cancel_ticket task -> FinalizeStop.

  Abstracted away:
  - Assignment rows and per-attempt status; one attempt counter is enough
    because reset_ticket_for_retry creates one new Assignment per retry.
  - Messages, requests/cards, versions/builds, watchdog timers (timeouts become
    enabled actions, over-approximating the timing).
  - awaiting_review is in the DB enum and ACTIVE_TICKET_STAGES but no code path
    currently writes it; it is kept in the domain and has no incoming action.
  - MaxAttempts bounds retries so the model state space stays finite. Production
    reset_ticket_for_retry has NO retry cap (attempt keeps increasing).

  No liveness properties: retries are unbounded in production and STOP can be
  cleared by WatchdogBlock/Retry, so a fairness-based progress claim would
  describe the model more than the code. Safety invariants only.
*)

EXTENDS Naturals, FiniteSets, TLC

CONSTANTS MaxAttempts

Stages == {"queued", "working", "awaiting_answer", "awaiting_review",
           "blocked", "failed", "done"}
ActiveStages == {"queued", "working", "awaiting_answer", "awaiting_review"}
NonTerminal == ActiveStages \cup {"blocked"}
Outcomes == {"none", "delivered", "stopped", "failed"}
Decisions == {"accept", "ignore", "clarify", "stop", "would_accept"}

VARIABLES
  stage,            \* "none" (no ticket) or one of Stages
  outcome,          \* tickets.outcome
  attempt,          \* number of the latest Assignment.attempt (0 = no ticket)
  cancelRequested,  \* tickets.cancel_requested_at IS NOT NULL
  decision,         \* MiloDecision.outcome persisted for this event
  doneSeen,         \* ghost: ticket has reached stage=done
  prev,             \* ghost: pre-action snapshot of the four state fields
  lastAction        \* ghost: action that produced this state

vars == <<stage, outcome, attempt, cancelRequested, decision, doneSeen,
          prev, lastAction>>

Snapshot == [s |-> stage, o |-> outcome, a |-> attempt, c |-> cancelRequested]

Init ==
  /\ stage = "none"
  /\ outcome = "none"
  /\ attempt = 0
  /\ cancelRequested = FALSE
  /\ decision = "none"
  /\ doneSeen = FALSE
  /\ prev = [s |-> "none", o |-> "none", a |-> 0, c |-> FALSE]
  /\ lastAction = "init"

(* Milo triage result: only accept instantiates a ticket + assignment #1. *)
Decide(d) ==
  /\ decision = "none"
  /\ d \in Decisions
  /\ decision' = d
  /\ stage' = IF d = "accept" THEN "queued" ELSE "none"
  /\ outcome' = "none"
  /\ attempt' = IF d = "accept" THEN 1 ELSE 0
  /\ cancelRequested' = FALSE
  /\ doneSeen' = FALSE
  /\ prev' = Snapshot
  /\ lastAction' = "decide"

StartAttempt ==
  /\ stage = "queued"
  /\ ~cancelRequested
  /\ stage' = "working"
  /\ lastAction' = "start"
  /\ prev' = Snapshot
  /\ UNCHANGED <<outcome, attempt, cancelRequested, decision, doneSeen>>

Pause ==
  /\ stage = "working"
  /\ ~cancelRequested
  /\ stage' = "awaiting_answer"
  /\ lastAction' = "pause"
  /\ prev' = Snapshot
  /\ UNCHANGED <<outcome, attempt, cancelRequested, decision, doneSeen>>

(* Resume an answered request; the run may finish, pause again, or fail.
   The resumed ticket stays at awaiting_answer until this finalization. *)
Resume(r) ==
  /\ stage = "awaiting_answer"
  /\ ~cancelRequested
  /\ r \in {"delivered", "pause", "failed"}
  /\ stage' = IF r = "delivered" THEN "done"
               ELSE IF r = "pause" THEN "awaiting_answer"
               ELSE "failed"
  /\ outcome' = IF r = "delivered" THEN "delivered"
                ELSE IF r = "pause" THEN "none"
                ELSE "failed"
  /\ doneSeen' = (IF r = "delivered" THEN TRUE ELSE doneSeen)
  /\ lastAction' = IF r = "pause" THEN "pause"
                   ELSE IF r = "delivered" THEN "complete"
                   ELSE "fail"
  /\ prev' = Snapshot
  /\ UNCHANGED <<attempt, cancelRequested, decision>>

Complete ==
  /\ stage = "working"
  /\ ~cancelRequested
  /\ stage' = "done"
  /\ outcome' = "delivered"
  /\ doneSeen' = TRUE
  /\ lastAction' = "complete"
  /\ prev' = Snapshot
  /\ UNCHANGED <<attempt, cancelRequested, decision>>

(* fail_attempt does not check cancel_requested_at (watchdog timeout path). *)
Fail ==
  /\ stage \in ActiveStages
  /\ stage' = "failed"
  /\ outcome' = "failed"
  /\ lastAction' = "fail"
  /\ prev' = Snapshot
  /\ UNCHANGED <<attempt, cancelRequested, decision, doneSeen>>

RequestStop ==
  /\ stage \in ActiveStages
  /\ ~cancelRequested
  /\ cancelRequested' = TRUE
  /\ lastAction' = "request-stop"
  /\ prev' = Snapshot
  /\ UNCHANGED <<stage, outcome, attempt, decision, doneSeen>>

FinalizeStop ==
  /\ stage \in NonTerminal
  /\ cancelRequested
  /\ stage' = "done"
  /\ outcome' = "stopped"
  /\ doneSeen' = TRUE
  /\ lastAction' = "stop"
  /\ prev' = Snapshot
  /\ UNCHANGED <<attempt, cancelRequested, decision>>

(* Watchdog stale-queued path: blocks even when a STOP was already requested,
   and clears cancel_requested_at. *)
WatchdogBlock ==
  /\ stage = "queued"
  /\ stage' = "blocked"
  /\ cancelRequested' = FALSE
  /\ lastAction' = "block"
  /\ prev' = Snapshot
  /\ UNCHANGED <<outcome, attempt, decision, doneSeen>>

Retry ==
  /\ stage \in {"failed", "blocked"}
  /\ attempt < MaxAttempts
  /\ stage' = "queued"
  /\ outcome' = "none"
  /\ attempt' = attempt + 1
  /\ cancelRequested' = FALSE
  /\ lastAction' = "retry"
  /\ prev' = Snapshot
  /\ UNCHANGED <<decision, doneSeen>>

Next ==
  \/ \E d \in Decisions : Decide(d)
  \/ StartAttempt
  \/ Pause
  \/ \E r \in {"delivered", "pause", "failed"} : Resume(r)
  \/ Complete
  \/ Fail
  \/ RequestStop
  \/ FinalizeStop
  \/ WatchdogBlock
  \/ Retry
  \/ UNCHANGED vars

Spec == Init /\ [][Next]_vars

--------------------------------------------------------------------------------
(* Safety invariants *)

TypeOK ==
  /\ stage \in {"none"} \cup Stages
  /\ outcome \in Outcomes
  /\ attempt \in 0..MaxAttempts
  /\ cancelRequested \in BOOLEAN
  /\ decision \in {"none"} \cup Decisions
  /\ doneSeen \in BOOLEAN
  /\ prev \in [s : {"none"} \cup Stages, o : Outcomes, a : 0..MaxAttempts,
               c : BOOLEAN]
  /\ lastAction \in {"init", "decide", "start", "pause", "complete", "fail",
                     "request-stop", "stop", "block", "retry"}

(* clarify / ignore / stop / would_accept never instantiate a ticket. *)
NoTicketUnlessAccepted ==
  (stage # "none") => (decision = "accept")

AcceptedCreatesTicket ==
  (decision = "accept") => (stage # "none")

ClarifyCreatesNoTicket ==
  (decision \in {"ignore", "clarify", "stop", "would_accept"}) => (stage = "none")

(* stage and outcome stay consistent across every transition. *)
OutcomeMatchesStage ==
  /\ (stage = "done") => (outcome \in {"delivered", "stopped"})
  /\ (stage = "failed") <=> (outcome = "failed")
  /\ (stage \in {"none", "queued", "working", "awaiting_answer",
                 "awaiting_review", "blocked"}) => (outcome = "none")

(* done is absorbing: no retry, late result, watchdog or second STOP changes it. *)
DoneNeverUndone ==
  doneSeen => (stage = "done" /\ outcome \in {"delivered", "stopped"})

(* delivered is only reachable without a pending STOP request. *)
DeliveredOnlyWhenNotCancelled ==
  (outcome = "delivered") => (~cancelRequested /\ stage = "done")

CancelRequestedNotDelivered ==
  cancelRequested => (outcome # "delivered")

(* retry is only offered for failed/blocked tickets. *)
RetryOnlyFromFailedOrBlocked ==
  (lastAction = "retry") => (prev.s \in {"failed", "blocked"})

RetryIncrementsAttemptAndClearsStop ==
  (lastAction = "retry") =>
    (attempt = prev.a + 1 /\ outcome = "none" /\ cancelRequested = FALSE)

AttemptMonotonic ==
  /\ attempt >= prev.a
  /\ ((lastAction # "retry" /\ prev.a > 0) => (attempt = prev.a))

DoneRequiresAttempt ==
  (stage = "done") => (attempt >= 1)

StopRequestOnlyFromActive ==
  (lastAction = "request-stop") => (prev.s \in ActiveStages)

================================================================================
