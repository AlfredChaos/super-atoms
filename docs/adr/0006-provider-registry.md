# ADR-0006: 模型供应商走 Agno 原生适配 + Provider Registry，不引入 Pi

## Status

Accepted — 2026-12-28。修订提案 v0.3 中“固定 DeepSeek / opencode / openrouter 三渠道”的决策；不引入 Pi（负责人原先写作 Phi，已纠正为 Pi）。不改变 ADR-0005“不引 LiteLLM”的结论。

## Context

- 提案 v0.3 把模型供应商写死为 DeepSeek 官方、opencode、openrouter 三个渠道，并在 `ProviderConfig.id` 上使用 `Literal[...]`。这把“可配置供应商”做成了“每加一家都要改代码”。
- 负责人要求：**供应商支持交给开源插件/框架，不再自己写各家的适配器**；优先用 Agno 自带能力，不足再考虑开源供应商插件。
- 核对 Agno 3.3.6（2026-12-27/28）：提供 50+ 原生 provider 类（OpenAI、Anthropic、Google、DeepSeek、OpenRouter、Groq、Mistral、Bedrock、Ollama 等），也提供 `OpenAILike` 接任意 OpenAI-compatible 端点；`provider:model` 字符串与原生类都可用。
- **Pi 不是 Agno 的 Python 插件**：Pi / pi-ai 是 TypeScript/Node 的 coding-agent 与 provider 扩展生态。直接接进 Python 单服务要么增加 Node 侧车进程，要么替换整个 Agent runtime，成本与收益不匹配。
- 仍需支持真实模型切换、每个 Agent 单独模型配置、测试连接、调用记账、失败重试与能力校验；开发期默认 DeepSeek，真实密钥/模型 ID 可在验收阶段补。

## Decision

### 1. 通用 Provider Registry

新增 owner 级表 `provider_configs`（模型连接，不存明文密钥）：

```sql
provider_configs (
  id uuid pk,
  owner_token_hash text not null,
  adapter text not null,          -- 'deepseek' | 'openrouter' | 'openai_like' | 'openai' | 'anthropic' | ...
  label text not null,
  base_url text null,
  api_key_ref text not null,      -- 环境变量 / Secret 名称，不存 key 明文
  default_model text null,
  params jsonb not null default '{}',
  capabilities jsonb not null default '{}', -- tool_calling / structured_output / streaming / vision ...
  enabled bool not null default true,
  created_at timestamptz,
  updated_at timestamptz
)
```

每个 Agent 的 `model_config` 只引用一条 provider 配置：

```json
{
  "provider_config_id": "uuid",
  "model": "model-id",
  "params": { "temperature": 0.2, "max_tokens": 8192 }
}
```

`AgentModelConfig` 不再带 `provider: Literal["deepseek","opencode","openrouter"]`，也不再有按渠道写死的 `if/provider == ...` 分支。

### 2. 适配解析规则

`app/agent_runtime/models.py` 只做一次解析：

1. `adapter` 命中 Agno 原生类（`deepseek`、`openrouter`、`openai`、`anthropic`、`google`、`groq`、`mistral`、`ollama` 等）→ 直接构造该类的 `Model`。
2. 其他 OpenAI-compatible 供应商 → `OpenAILike(id=..., base_url=..., api_key=...)`；这是新增供应商的默认入口。
3. 不在任何适配器的私有协议 → 显式返回 `ModelConfigError`；需要时再在 `agent_runtime/models.py` 写一个薄的 Agno `Model` 适配器，不引入第二个运行时。
4. 解析结果写入 `llm_calls.provider/adapter/model`；不允许静默回落到另一个模型。

### 3. 能力校验与测试连接

- 每个 provider 配置保存能力声明（是否支持 tool calling、structured output、streaming、reasoning 等）；Agent 启动前检查，不满足则失败并给明确错误，不“假装支持”。
- `POST /api/providers` / `PUT /api/providers/:id` / `POST /api/providers/:id/test`：测试连接只发最小请求，验证 key/模型；不回显 key。
- 前端设置页只展示 owner 自己的 provider 配置；Agent 配置里选择 `provider_config_id + model`。
- 缺失/停用 provider 时，Agent run 失败出 `system_problem` 卡；开发期保留一个默认 DeepSeek 配置（使用环境变量），真实 key 验收阶段补。
- 供应商 SDK 按需安装（Agno 的 provider extras 或可选依赖），镜像不为未使用的 provider 装全部依赖。

### 4. 明确不引入 Pi / 不引入 LiteLLM

- **不引入 Pi**：TS 生态与 Python 单服务不匹配；如果未来 runtime 整体换栈再重新评估。
- **不引入 LiteLLM**：Agno 原生类 + `OpenAILike` 已覆盖需求；避免多一层代理与另一个依赖面。
- 不提供按 provider 硬编码的专用 API/路由；以后新增供应商只增加配置或注册一个适配器。

## Consequences

**更容易**

- 新增一家 OpenAI-compatible 供应商通常只需一条配置；不再为每个渠道写 `if/Literal` 与单测分支。
- 每 Agent 可独立选择 provider/model；开发期默认 DeepSeek、验收阶段切换任意兼容供应商不需要改领域层。
- 调用账本统一：`llm_calls` 记录 adapter/model/capability，评测可按模型对比。
- 密钥只以 `api_key_ref` 引用，不落数据库明文，便于轮换。

**更难 / 需承担**

- 供应商能力差异（工具调用、结构化输出、流式、上下文长度）需要探测与声明；能力声明不准会导致运行期错误，必须有测试连接与失败卡。
- Agno 的 provider extras 安装与镜像体积要管理；不能把所有 SDK 默认装进镜像。
- 现有 `deepseek-flash` / `deepseek-v4-pro` 默认值要迁移为 provider 配置 id + 模型名；历史数据需一次性迁移。
- 没有 Pi 的 provider 扩展生态作为兜底；若某供应商不在 Agno 原生类中且非 OpenAI-compatible，需要写薄适配器。
- 配置后置：opencode/openrouter/其他供应商的真实 key、base URL、模型 ID 在验收阶段补齐；开发期只用默认 DeepSeek，不声称其他渠道已接通。

**T0 验证**

1. 构造 `provider_configs`（DeepSeek 原生、OpenRouter 原生、`openai_like` 指向 mock/兼容端点），验证 `provider_config_id + model` 解析与运行。
2. 缺少某个 provider 可选依赖时，创建/调用该 provider 返回明确错误，不影响其他 provider。
3. 能力校验：不支持 structured output / tool calling 的模型在 Milo/Nova 运行前被拒绝。
4. 测试连接接口不泄露密钥；`llm_calls` 记录 adapter/model/capability。
5. 迁移：旧的三个 `Literal` 渠道配置迁移到 `provider_configs`。

**参考**：Agno provider 文档 <https://docs.agno.com/>；Agno OpenAI-like / OpenAILike 类；Pi（评估后不引入）<https://github.com/earendil-works/pi> 及 pi-ai 生态。

## 实现状态补充（2026-12-28 W7 核对）

- `provider_configs` 实际字段：`id, kind(llm|media), scope(system|owner), owner_token_hash(nullable), is_default, adapter, label, base_url, api_key_ref, default_model, params, capabilities, enabled, created_at, updated_at`；响应额外计算 `read_only`（system scope 为 true）。`api_key_ref` 允许为空字符串仅限 `kind=media, adapter=mock`。
- API 实际为 `POST /api/providers`、`GET /api/providers/{id}`、`PATCH /api/providers/{id}`（非决策文字中的 PUT）、`DELETE /api/providers/{id}`、`POST /api/providers/{id}/test`、`POST /api/providers/{id}/set-default`、`GET/PUT /api/settings/llm`、`GET /api/providers/secret-refs`。
- 系统默认由 `SYSTEM_LLM_*` 环境变量幂等 seed（`SYSTEM_LLM_EXTRA_HEADERS` 可提供非敏感自定义头，值 `"!uuidgen"` 在构建模型时替换为进程级 UUID4）；owner 默认按 kind 至多一个；测试连接始终返回 200 `{ok, latency_ms, adapter, model, error}`（内部异常除外）。
- LLM adapter 白名单：`deepseek/openrouter/openai/anthropic/google/gemini/groq/mistral/ollama/openai_like`；`openai_like` 必须 `base_url`（非本地地址强制 https）。

