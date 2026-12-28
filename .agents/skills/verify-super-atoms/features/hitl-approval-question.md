# HITL approval and question

When an agent run needs confirmation or user input, the workspace conversation shows an approval or question card; the user responds (approve/always_allow/deny or answers), the card becomes terminal, the `需要你` list updates, and the worker resumes the paused run. STOP cancels an active run and preserves generated drafts.

## Sub-features

- `approval-card` shows title, blast radius (`[data-testid="approval-blast-radius"]`), evidence, optional note (`aria-label="审批备注"`), and payload action buttons (`批准` / `总是允许` / `拒绝`).
- `question-card` renders single-choice, multi-choice, and free-text questions and submits via `提交回答`.
- `request-respond` sends `POST /api/requests/{id}/respond` (`approve`/`deny`/`always_allow` for approval, `answer` for question, `complete`/`cancel` for OAuth); idempotent repeat returns `idempotent:true`, different answer → 409.
- `needs-you` lists pending requests in `[data-testid="overview-needs-you"]` and pending counts on conversation tabs (`aria-label="<n> 个待处理请求"`).
- `stop-run` cancels an active Ticket and queued messages via `aria-label="停止当前运行"` (STOP).
- `hitl-pause-resume` persists pause/resume across worker restarts (integration-tested by backend suite).

## How to get to it (user POV)

- Open `/projects/<project_id>`; cards appear in the chat pane (`[data-testid="chat-pane"]`) linked to conversation messages or standalone, with `[data-testid="card-approval"]` / `[data-testid="card-question"]`.
- Respond with the card's buttons or `提交回答`; watch the card state badge change from `待处理` to `已回答` and the success text.
- Check `概要` tab → `需要你` (`[data-testid="overview-needs-you"]`).
- While a run is active, the composer footer shows `运行中 · 新消息会排队` and the STOP button (`aria-label="停止当前运行"`).

## Driving it with verify-super-atoms

Preconditions:

- `doctor.sh --run-id <id>` exits 0, including a running worker.
- A pending HITL request + card exists in the project/conversation. Real ways: an agent run pauses on a tool approval/question (requires a configured Provider and a tool grant / approval boundary), or the backend tests exercise `create_requests_from_requirements` + `resume_requirement`. There is no S1 dashboard button to create a fake request; seeding a pending `requests` + `cards` row + linked conversation message is a labeled precondition stand-in for the UI interaction, but will NOT have a real Agno paused run for resume.
- For full pause/resume across restart: run `tests/test_pipeline_s1_04.py::test_hitl_pause_resume_new_pause_and_idempotent_resume` / `tests/agent_runtime/test_hitl.py` (integration suite) with a disposable Postgres; these use the mock LLM boundary.

UI steps (when a pending card exists):

- **Approval.** Wait `[data-testid="card-approval"][data-card-state="pending"]`; verify `[data-testid="approval-blast-radius"]` text starts with `影响范围`; optionally fill `aria-label="审批备注"`; click button by payload label (e.g. `批准`). Expect `role="status"` text `已提交：批准` (or `已确认（重复提交已幂等忽略）：批准`), card `data-card-state="answered"`, and terminal text `已响应，等待 Agent 继续执行。`.
- **Question.** Wait `[data-testid="card-question"][data-card-state="pending"]`; for single/multi choose the option label radio/checkbox; for text fill the textarea `aria-label="<question text>"`; click `提交回答`. Expect status `已回答，等待 Agent 继续执行。` and card state `answered`.
- **API/DB side-effect check (auxiliary).** `GET /api/requests/<rid>` with owner cookie shows `status:"answered"`; DB `SELECT kind,status,answered_at FROM requests WHERE id='<rid>';` and `SELECT kind,state FROM cards WHERE id='<cid>';`. Repeating the same respond via curl returns `idempotent:true`; a different action returns 409.
- **Needs-you.** In `概要` tab, pending request title appears in `[data-testid="overview-needs-you"]`; after responding it disappears on refetch/SSE `request.updated`.
- **STOP.** With a run active, click `aria-label="停止当前运行"`; expect status `已请求停止，正在收尾并保留已生成内容…` and messages/ticket update via SSE; verify `POST /api/conversations/{cid}/stop` semantics (`stopped:true`, queued messages cancelled when `cancel_queued` defaults true) and DB ticket/message states. STOP does not delete drafts or change `published_version_id`/conversation current version.
- **Pause/resume across restart.** For an actual paused Agno run, answer the request, restart the worker (`scripts/start-service.sh worker --run-id <id>`), and verify the ticket resumes and completes (`tickets.stage/outcome`, `requests.status`, `runs`/`assignments`). If no paused run exists, report the precondition unmet — do not claim resume verified from UI card state alone.
- **Evidence.** Screenshots before/after responding, card states, `requests`/`cards`/`policies` DB rows (for `always_allow`, `policies.rules` gets a rule), worker log excerpt around `resume_requirement`, and test command output/exit code.

## Gotchas

- **S1 has no in-product trigger for HITL cards.** Cards are created by the agent runtime when a tool requires confirmation or user input; with the placeholder LLM key and no connector/tool grants, a fresh project will not produce them. A seeded pending request can prove card rendering + `/respond` + DB transition, but full `continue_run` resume needs a real paused Agno run; label seeded cards as stand-ins.
- Approval actions are strictly `approve` / `deny` / `always_allow`; the card sends `actions[].id` from its payload (default labels `批准`/`总是允许`/`拒绝`). `always_allow` appends a rule to the project policy; verify it in DB if tested.
- The frontend normalizes `question` payloads (`{id, text|question|label, title, type: single|multi|text, options}`) while the runtime creates `{id, label, type, required}` without choices by default; free-text answers submit a string for one question and `{questionId: value}` for multiple questions. Check the actual payload in `cards.payload` when writing assertions.
- Card `request_id` is required to respond; a card without it shows `该审批卡缺少 request_id，无法响应。`. Terminal states show different text (`已过期`/`已取消`/`已忽略`); answered cards are not actionable.
- Request TTL defaults to 24h (`expires_at`); expired requests return 410 `request_expired`, cancelled 409 `request_cancelled`, different answer 409 `request_already_answered`.
- STOP only affects the active run/ticket for the conversation; with no active Ticket the endpoint returns 200 `stopped:false`. Queued messages are cancelled by default (`cancel_queued:true`).
- Restarting PostgreSQL can make the Procrastinate worker exit; doctor detects it and `start-service.sh worker` restarts it. HITL pause state lives in Agno/domain tables, so worker restart should preserve it — prove via the integration test or a real paused run.
