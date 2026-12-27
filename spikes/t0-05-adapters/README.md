# T0-05 · Provider Registry + mock MCP + LocalDirAssetStore spike

可丢弃验证工程，对应 GitHub #3 与 `docs/implementation/spikes/T0-05.md`。
不写真实密钥；所有外部调用指向本地 mock 端点（loopback）。

## 内容

| 路径 | 说明 |
|---|---|
| `t0_05/providers.py` | `provider_configs` 最小模型/种子、Agent→owner→system 解析、能力校验、Agno 适配器构造、`test_connection`（密钥脱敏）、`llm_calls` 形状 |
| `t0_05/connectors.py` | owner 账号 + Agent grants、按 grant 构造 Agno `MCPTools(streamable-http)`、`include_tools`、`header_provider`、`open_connectors`（显式 connect/close）、tool hook 审计与写审批门 |
| `t0_05/mock_mcp_server.py` | FastMCP 4.x streamable-http mock：Gmail / Google Calendar / Slack 读 + 写共 6 个工具；请求头 `x-mock-session` 校验 |
| `t0_05/mock_llm.py` | OpenAI-compatible 本地 mock 端点（确定性 completion / tool_call；可注入 401 验证密钥不泄露） |
| `t0_05/assets.py` | `LocalDirAssetStore`（put/get/delete/exists、路径穿越与 symlink 防护、项目前缀、MIME 白名单与内容嗅探） |
| `t0_05/harness.py` | 在空闲端口启动 mock MCP 子进程 |
| `tests/` | 91 个 pytest 用例 |
| `run_spike.py` | 生成 `evidence/t0_05_evidence.json` |

## 环境

- Python 3.13.7（要求 ≥3.12）
- `agno[openai,mcp]==3.3.6`、`mcp==2.4.1`、`fastmcp==4.2.11`、`openai==3.76.1`（传递依赖）、`pytest==9.2.0`、`pytest-asyncio==1.5.0`

## 复现

```bash
cd spikes/t0-05-adapters
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r pyproject.toml

.venv/bin/python -m pytest -q          # 91 passed
.venv/bin/python run_spike.py          # 写 evidence/t0_05_evidence.json
```

## 边界

- mock MCP 使用与真实 Composio Session MCP 相同的协议与工具名，但**不是**真实接通；账号 `is_mock=true`。真实 Composio key/OAuth 与真实 DeepSeek key 按负责人决定在验收阶段补（记录为 `[未验证]`）。
- 写工具的审批在本 spike 用 tool hook 门控演示；生产实现按 ADR-0008 走 Agno `requires_confirmation` + HITL `continue_run`。
- `.venv/` 已忽略，不提交。
