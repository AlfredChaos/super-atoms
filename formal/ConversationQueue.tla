------------------------------ MODULE ConversationQueue ------------------------------
(*
  Model: per-conversation user message queue, cancellation and STOP.

  Implementation mapped to this model:
  - app/domain/messages.py
      enqueue_message       -> Enqueue (queue lock, active count < MAX_QUEUE,
                               queue_order = max + 1)
      cancel_message        -> CancelQueued
      stop_conversation     -> RequestStop (cancel queued messages, set
                               ticket.cancel_requested_at)
  - app/worker/inbox_processor.py
      _process_conversation_queue_locked -> StartNext (lowest queue_order)
  - app/worker/attempt.py
      run_ticket_attempt    -> Complete
      cancel_ticket         -> AckStop (cancels processing message, ticket done)

  Abstracted away:
  - payloads, attachments, inbox events, project events, idempotency keys
  - one conversation with one active ticket; queue capacity is the parameter
    Capacity (production value: 20)
  - at most MaxMsgs enqueues are explored to keep the state space finite
  - messages are identified by their queue_order (1..MaxMsgs)

  A queued message that arrives while a STOP is in flight stays queued and is
  not started until the stopped ticket has been acknowledged, matching the
  worker's "deferred" path.
*)

EXTENDS Naturals, FiniteSets, TLC

CONSTANTS Capacity, MaxMsgs

Statuses == {"empty", "queued", "processing", "completed", "cancelled"}
Msg == 1..MaxMsgs

VARIABLES msgs, nextOrder, processing, stopping, enqueued

vars == <<msgs, nextOrder, processing, stopping, enqueued>>

ActiveCount ==
  (IF processing # 0 THEN 1 ELSE 0)
  + Cardinality({i \in Msg : msgs[i] = "queued"})

QueuedOrders == {i \in Msg : msgs[i] = "queued"}

Init ==
  /\ msgs = [i \in Msg |-> "empty"]
  /\ nextOrder = 1
  /\ processing = 0
  /\ stopping = FALSE
  /\ enqueued = 0

Enqueue ==
  /\ nextOrder <= MaxMsgs
  /\ enqueued < MaxMsgs
  /\ ActiveCount < Capacity
  /\ msgs' = [msgs EXCEPT ![nextOrder] = "queued"]
  /\ nextOrder' = nextOrder + 1
  /\ enqueued' = enqueued + 1
  /\ UNCHANGED <<processing, stopping>>

StartNext ==
  /\ ~stopping
  /\ processing = 0
  /\ QueuedOrders # {}
  /\ LET m == CHOOSE i \in QueuedOrders : \A j \in QueuedOrders : i <= j
     IN /\ msgs' = [msgs EXCEPT ![m] = "processing"]
        /\ processing' = m
        /\ UNCHANGED <<nextOrder, stopping, enqueued>>

Complete ==
  /\ processing # 0
  /\ ~stopping
  /\ msgs' = [msgs EXCEPT ![processing] = "completed"]
  /\ processing' = 0
  /\ UNCHANGED <<nextOrder, stopping, enqueued>>

CancelQueued ==
  /\ \E i \in QueuedOrders :
       /\ msgs' = [msgs EXCEPT ![i] = "cancelled"]
       /\ UNCHANGED <<nextOrder, processing, stopping, enqueued>>

RequestStop ==
  /\ ~stopping
  /\ stopping' = TRUE
  /\ msgs' = [i \in Msg |-> IF msgs[i] = "queued" THEN "cancelled" ELSE msgs[i]]
  /\ UNCHANGED <<nextOrder, processing, enqueued>>

AckStop ==
  /\ stopping
  /\ msgs' = IF processing # 0
             THEN [msgs EXCEPT ![processing] = "cancelled"]
             ELSE msgs
  /\ processing' = 0
  /\ stopping' = FALSE
  /\ UNCHANGED <<nextOrder, enqueued>>

Next ==
  \/ Enqueue
  \/ StartNext
  \/ Complete
  \/ CancelQueued
  \/ RequestStop
  \/ AckStop

Spec ==
  /\ Init
  /\ [][Next]_vars
  /\ WF_vars(StartNext)
  /\ WF_vars(Complete)
  /\ WF_vars(AckStop)

--------------------------------------------------------------------------------
(* Safety invariants *)

TypeOK ==
  /\ msgs \in [Msg -> Statuses]
  /\ nextOrder \in 1..(MaxMsgs + 1)
  /\ processing \in 0..MaxMsgs
  /\ stopping \in BOOLEAN
  /\ enqueued \in 0..MaxMsgs

(* The active queue (queued + processing) never exceeds the capacity. *)
QueueBounded ==
  Capacity > 0 /\ ActiveCount <= Capacity

(* At most one message is processing, and the pointer agrees with its status. *)
AtMostOneProcessing ==
  /\ processing # 0 => msgs[processing] = "processing"
  /\ Cardinality({i \in Msg : msgs[i] = "processing"})
       = (IF processing # 0 THEN 1 ELSE 0)

(* The worker always starts the lowest queue_order that is still queued. *)
FIFO ==
  processing # 0 =>
    \A i \in (IF processing = 0 THEN {} ELSE 1..(processing - 1)) :
      msgs[i] # "queued"

(* queue_order never reuses a slot; only the next fresh order is written. *)
NoSlotReuse ==
  \A i \in (IF nextOrder > MaxMsgs THEN {} ELSE nextOrder..MaxMsgs) :
    msgs[i] = "empty"

(* Liveness: every queued message eventually becomes completed or cancelled. *)
Drain ==
  \A i \in Msg :
    (msgs[i] = "queued") ~> (msgs[i] \in {"completed", "cancelled"})

(* Liveness: a STOP request is eventually acknowledged by the worker. *)
StopSettles ==
  stopping ~> ~stopping

================================================================================
