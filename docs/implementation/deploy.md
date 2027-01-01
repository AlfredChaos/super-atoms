# Super Atoms 部署手册（Bangkok k3s）

> **状态**：S0-04 产出（2026-12-28）；**GATE-S0 真实部署已于 2026-12-28 完成**（`main@23bab5c4effe15fa517c4a669fe2a461ecad9db5`），`hello-*` 资源已按 §8 清理；随后滚动更新到 `main@a92b532f9f86c0b60ba104b45af56358e1bed55c`（见 deploy-log §12.7）。**本文是运行手册（§0–§10）**；各次部署与验证历史见 [`deploy-log.md`](deploy-log.md)（§11–§24）。
> **对应 issue**：GitHub #2（T0-04 事实来源）、#9（S0-04）。
> **安全声明**：本文只记录资源名称、键名与命令模板，**不含任何 Secret 值、kubeconfig 或连接串明文**。

## 0. 背景与范围

Bangkok k3s 上已经搭好 ingress-nginx、Cloudflare 通配 TLS、共享 PostgreSQL 和 `local-path` 存储（T0-04 验证）。S0-04 把「每次合入可检查、可部署」的骨架落进仓库；镜像改为按需发布，不随 merge 自动构建（见 §4.1/§4.4）：

| 交付物 | 路径 | 说明 |
|---|---|---|
| CI workflow | `.github/workflows/ci.yml` | backend / frontend / sandbox 检查；GHCR 镜像按需构建推送（§4.4） |
| Web/Worker 镜像 | `Dockerfile`、`.dockerignore` | Python 3.13 + uv，非 root；web/worker/migrate 共用同一镜像不同 command |
| K8s manifests | `deploy/k8s/` | Kustomize 资源集：namespace、ConfigMap、PVC、web/worker/sandbox、migrate Job、Ingress、NetworkPolicy |
| 部署文档 | `docs/implementation/deploy.md` | 本文 |

设计约束来自 T0-04 与契约冻结（`docs/implementation/spike-report.md` §1.4/§2）：无 Helm，全部 `kubectl apply`/Kustomize；镜像 `ghcr.io/alfredchaos/super-atoms-web:<sha>` 与 `ghcr.io/alfredchaos/super-atoms-sandbox:<sha>`；工作台/发布/预览走单级通配子域。

## 1. 环境事实（来自 T0-04，2026-12-28 复核）

| 项 | 值 |
|---|---|
| 访问方式 | SSH 主机 `bangkok`，`kubectl` 使用节点上的 `~/.kube/config`；**kubeconfig 不复制到仓库或本机** |
| 集群 | k3s `v1.35.5+k3s1`，单节点 `vm-0-4-ubuntu`（amd64，4 核，7.5 GiB 内存，约 41 GiB 可用磁盘） |
| Namespace | `super-atoms`（T0-04 已创建；`namespace.yaml` 幂等 apply） |
| IngressClass | `nginx`（`ingress-nginx-controller` v1.12.1，hostPort 80/443） |
| 域名 / DNS | `alfred-develop.online` 由 Cloudflare 托管；`super-atoms.alfred-develop.online`、`*.alfred-develop.online`（**仅一级子域**）解析到本集群 |
| TLS Secret | `super-atoms/cloudflare-origin-tls`（已从 `infra` 复制，SAN `*.alfred-develop.online, alfred-develop.online`，到期 2041-05-22） |
| 数据库 | `postgres.infra.svc.cluster.local:5432`，PostgreSQL 16.14（`infra/postgres-0`，`pgvector/pgvector:pg16`，单实例无 HA）；**`super_atoms` 库与专用角色已于 GATE-S0 创建**（见 §12） |
| 存储 | `local-path`（`WaitForFirstConsumer`、RWO、回收策略 `Delete`、无快照、单节点本地目录 `/var/lib/rancher/k3s/storage/`） |
| Helm | 未安装；使用 `kubectl apply -k`（kubectl 自带 kustomize） |
| T0-04 残留 | `hello-web` Deployment/Service/Ingress、`hello-worker-sim` Deployment、`hello-web-conf` ConfigMap、`hello-data` PVC、`cloudflare-origin-tls` Secret（**保留未动**） |

## 2. 资源清单与命名

所有资源都在 namespace `super-atoms`，统一标签 `app.kubernetes.io/part-of: super-atoms`、`app.kubernetes.io/component: <web|worker|builder-sandbox|migrate|storage|web>`。

| 文件 | 资源 | 说明 |
|---|---|---|
| `deploy/k8s/namespace.yaml` | Namespace `super-atoms` | 已存在，apply 只对账标签 |
| `deploy/k8s/configmap.yaml` | ConfigMap `web-config` | 非敏感配置，web/worker/migrate 共享 |
| `deploy/k8s/pvc.yaml` | PVC `data` | 5Gi，`local-path`，RWO；web/worker/migrate 不挂 migrate；web 与 worker 同挂 `/data` |
| `deploy/k8s/web.yaml` | Deployment `web` + Service `web`（ClusterIP 80→8000） | 镜像 `super-atoms-web:<sha>`；默认 entrypoint `uvicorn app.main:app`；挂 PVC `/data` |
| `deploy/k8s/worker.yaml` | Deployment `worker` | 同镜像，`command: ["python", "-m", "app.worker"]`；无 Service/Ingress/ports；挂 PVC `/data` |
| `deploy/k8s/sandbox.yaml` | Deployment `builder-sandbox` + Service `builder-sandbox`（ClusterIP 8080→8080） | 镜像 `super-atoms-sandbox:<sha>`；**无 Secret/DB/PVC**；仅集群内可达 |
| `deploy/k8s/migrate-job.yaml` | Job `migrate` | 同 web 镜像，`command: ["python", "-m", "app.db", "setup"]`；一次性 |
| `deploy/k8s/ingress.yaml` | Ingress `super-atoms` | `className: nginx`；host `super-atoms.alfred-develop.online` + `*.alfred-develop.online`；TLS `cloudflare-origin-tls` |
| `deploy/k8s/networkpolicy.yaml` | NetworkPolicy `builder-sandbox-deny-all` + `builder-sandbox-allow-worker` | 沙箱默认拒绝全部 Ingress/Egress，仅放通 worker Pod → TCP 8080 |
| `deploy/k8s/kustomization.yaml` | Kustomization | 汇总以上资源 |

镜像 tag 使用 `__IMAGE_TAG__` 占位符，部署时以 commit SHA 替换（见 §4.3）。`imagePullPolicy: IfNotPresent`，因为 tag 是 commit SHA，不可变。

## 3. 配置、环境变量与 Secret

### 3.1 ConfigMap `super-atoms/web-config`（键值，非敏感）

| 键 | 值 | 说明 |
|---|---|---|
| `PUBLIC_BASE_URL` | `https://super-atoms.alfred-develop.online` | 工作台/API 公网地址 |
| `PUBLIC_APP_DOMAIN` | `alfred-develop.online` | 发布/预览子域基域（`Settings.public_app_domain`） |
| `DATA_DIR` | `/data` | 共享 PVC 挂载点 |
| `ASSET_STORE` | `local` | P0 本地资产存储（ADR-0010） |
| `AGNO_TELEMETRY` | `false` | 强制关闭 Agno 遥测 |
| `DEMO_TOOLS_ENABLED` | `false` | 生产关闭 mock 连接器/工具 |
| `CONNECTOR_PROVIDER` | `composio` | W9-C：连接器通道走真实 Composio REST + Session MCP；`mock` 仅本地开发/测试。`COMPOSIO_MCP_URL_TEMPLATE`/`COMPOSIO_OAUTH_URL_TEMPLATE` 已废弃且不再需要 |
| `DEMO_SHARED_OWNER` | `true` | W7-IDENTITY 演示共享身份模式（ADR-0017）：所有访客共享一个演示 owner，内容公开可读写；改回 `false` 并滚动重启即恢复每设备匿名隔离（见 [`docs/engineering/identity-and-isolation.md`](../engineering/identity-and-isolation.md) §3） |
| `SYSTEM_LLM_ADAPTER` | `openai_like` | 系统默认 LLM adapter（当前渠道 DeepSeek 官方，OpenAI-compatible） |
| `SYSTEM_LLM_MODEL` | `deepseek-flash` | 系统默认模型 |
| `SYSTEM_LLM_BASE_URL` | `https://api.deepseek.com` | 可选；OpenAI-compatible 网关地址 |
| `SYSTEM_LLM_EXTRA_HEADERS` | —（已不再使用） | 原为 opencode-go 网关所需的非敏感请求头（`x-opencode-session`）；当前 DeepSeek 官方配置不设置该键 |
| `BUILDER_SANDBOX_URL` | `http://builder-sandbox.super-atoms.svc.cluster.local:8080` | 内部 builder-sandbox 地址（`Settings.builder_sandbox_url`） |
| `WORKER_SHUTDOWN_GRACE_SECONDS` | `150` | 必须小于 worker `terminationGracePeriodSeconds: 180` |
| `WATCHDOG_RUN_TIMEOUT_SECONDS` | `1800` | 运行中 assignment 超时阈值（秒）。真实 LLM 生成（Nova）约 18–20 分钟，30 分钟给足余量；默认值同为 1800 |
| `RATE_LIMIT_ENABLED` | `true` | W7-PLATFORM 限流总开关（HTTP/SSE/run 并发；不关闭 token 预算，见 [`../engineering/limits.md`](../engineering/limits.md)） |
| `RATE_LIMIT_TRUST_PROXY_HEADERS` | `true` | 信任 ingress-nginx 传入的 `X-Real-IP`/`X-Forwarded-For`（web 不直接暴露时保持 true） |
| `RATE_LIMIT_API_REQUESTS` / `RATE_LIMIT_API_IP_REQUESTS` / `RATE_LIMIT_API_WINDOW_SECONDS` | `300` / `600` / `60` | 通用 `/api/*` 限流（owner / IP / 窗口秒） |
| `RATE_LIMIT_MESSAGES_PER_OWNER` / `RATE_LIMIT_MESSAGES_PER_CONVERSATION` / `RATE_LIMIT_MESSAGES_WINDOW_SECONDS` | `30` / `20` / `60` | 发消息限流（在通用 API 桶之外叠加） |
| `RATE_LIMIT_WEBHOOK_REQUESTS` / `RATE_LIMIT_WEBHOOK_IP_REQUESTS` / `RATE_LIMIT_WEBHOOK_WINDOW_SECONDS` | `60` / `120` / `60` | Webhook 入站限流（端点 / IP / 窗口秒） |
| `RATE_LIMIT_SSE_CONNECTIONS_PER_OWNER` | `10` | 每 owner SSE 并发连接数 |
| `RATE_LIMIT_MAX_ACTIVE_RUNS_PER_OWNER` / `RATE_LIMIT_MAX_ACTIVE_RUNS_GLOBAL` / `RATE_LIMIT_ACTIVE_RUN_RETRY_DELAY_SECONDS` | `2` / `4` / `5` | Agent run 并发准入（owner / worker 进程）与超限重投延迟（秒） |
| `DEMO_DAILY_TOKEN_BUDGET` | `40000000` | owner 每日 token 预算（UTC 日，`tokens_in+tokens_out`）；**代码默认 5,000,000**，生产 ConfigMap 按 1.1–1.6M tokens/次校准为 40,000,000（≈25 次完整生成/天）；`policy.daily_token_budget` 非空时覆盖 |
| `DEMO_GLOBAL_DAILY_TOKEN_BUDGET` | `60000000` | 全站每日 token 上限；**代码默认 50,000,000**，生产 ConfigMap 校准为 60,000,000；0 表示不限 |

> **系统默认 LLM 的四套口径**：生产 ConfigMap 与 `.env.example` 使用 DeepSeek 官方 OpenAI-compatible 配置（`SYSTEM_LLM_ADAPTER=openai_like`、`SYSTEM_LLM_MODEL=deepseek-flash`、`SYSTEM_LLM_BASE_URL=https://api.deepseek.com`）；`app/core/config.py:Settings` 在环境变量完全未设置时的内置默认仍为 `deepseek` / `deepseek-chat` / `base_url=None`（测试依赖这些默认，未改动）。实际部署与本地 `cp .env.example .env` 均显式设置前者；文档示例统一按生产配置书写。

**系统 Provider 自定义请求头（`SYSTEM_LLM_EXTRA_HEADERS`）**：K8s 配置里用 YAML 单引号包住 JSON（例如 `SYSTEM_LLM_EXTRA_HEADERS: '{"x-gateway-tag":"demo"}'`；当前 DeepSeek 官方配置不设置该键，旧 opencode-go 网关的 `x-opencode-session` 示例已废弃），避免冒号/引号被 YAML 误解析。启动/迁移 seed 时，非空对象写入 `provider_configs.params.extra_headers`，空值/空对象则移除旧的 `extra_headers`（其它 `params` 保留）；upsert 幂等。模型构建（含 `/api/providers/{id}/test` 连接探测）会把 `extra_headers`（或 `default_headers`）交给 Agno；值 `"!uuidgen"` 在构建时替换为**每进程一个** UUID4（同进程复用，进程重启变化），数据库只保存字面量。限制：header 名必须是合法 HTTP token，值必须是字符串；`Authorization`、`API-Key`、`Cookie` 等敏感头会被拒绝（密钥只走 K8s Secret/`api_key_ref`）；不支持两种 header 参数的 adapter 会在构建时报 `provider_config_invalid`；错误消息会脱敏 header 值与 key，不写日志。

### 3.2 Secret（只引用，不含值）

| Secret（namespace `super-atoms`） | 键 | 挂载到 | 说明 |
|---|---|---|---|
| `db-credentials` | `DATABASE_URL` | web、worker、migrate | 形态 `postgresql://<user>:<pass>@postgres.infra.svc.cluster.local:5432/super_atoms`；只给业务 Pod，不挂 `infra/postgres-credentials` |
| `llm-credentials` | `SYSTEM_LLM_API_KEY` | web、worker | 系统默认 LLM key；真实 key 不入镜像/ConfigMap/日志（migrate Job 只需要 `db-credentials`） |
| `composio-credentials` | `COMPOSIO_API_KEY` | web、worker（**不挂 sandbox**） | W9-C：Composio API key（真实 key 只放 Secret；`CONNECTOR_PROVIDER=composio` 时 connect/callback/session/verify 都依赖它） |
| `cloudflare-origin-tls` | `tls.crt`、`tls.key` | Ingress | 已存在（T0-04），不要提交值 |
| `ghcr-pull`（可选） | — | 若 GHCR 包私有 | `kubernetes.io/dockerconfigjson`，见 §7 SRE 待办 |

Manifest 里 `secretRef` **不是 `optional`**：Secret 不存在时 Pod 会停在 `CreateContainerConfigError`（不会带着空配置启动）。因此首次部署前必须先由 SRE 创建 `db-credentials`、`llm-credentials` 与 `composio-credentials`（W9-C 起 `web.yaml`/`worker.yaml` 引用）。

**连接器 Secret 创建（W9-C，值只从环境变量/stdin 写入，不落盘、不回显）**：

```bash
kubectl -n super-atoms create secret generic composio-credentials \
  --from-literal=COMPOSIO_API_KEY="$COMPOSIO_API_KEY"
```

`composio-credentials` 不存在时 `web`/`worker` Pod 启动会停在 `CreateContainerConfigError`；`CONNECTOR_PROVIDER=composio` 而未注入 `COMPOSIO_API_KEY` 时连接器 API 返回 503 `connector_unavailable`（不会伪造 connected）。`builder-sandbox` 不挂载该 Secret。

`builder-sandbox` 不挂载任何 Secret/ConfigMap。

## 4. CI 与镜像

### 4.1 `ci.yml` 触发与权限

- 触发：`push` 到 `main`、`pull_request`、`workflow_dispatch`（带 boolean input `publish_images`，默认 `false`）。
- **普通 `push` main / PR 不运行 `images` job、不产出镜像**：只跑 `backend`、`frontend`、`sandbox` 测试；其中 `sandbox` job 保留 `builder_sandbox/Dockerfile` 的无推送构建作为 Dockerfile 校验（普通 CI 只构建这一次）。
- **只有显式按需发布才构建/推送镜像**：`workflow_dispatch` 且 `publish_images=true` 且 ref 为 `refs/heads/main` 时，`images` job 才运行、登录 `ghcr.io` 并推送镜像；其它 dispatch（`publish_images=false`、非 main 分支）只跑测试，`images` job 被跳过且不报错。
- 顶层权限 `contents: read`；仅 `images` job 追加 `packages: write`（推送 GHCR 用 `GITHUB_TOKEN`，无需额外 PAT）。
- 并发组按 workflow + ref 自动取消旧运行。

### 4.2 Jobs

| Job | 内容 | 依赖的目录 |
|---|---|---|
| `backend` | `uv sync --frozen` → `ruff check .` → `python -m app.db setup`（对 CI 的 `postgres:16-alpine` service container）→ `pytest -q`；env：`DATABASE_URL`（迁移 smoke 用）、`TEST_DATABASE_URL`（pytest 的 `pg_url` fixture 用，`tests/conftest.py` 约定）、`AGNO_TELEMETRY=false`、`DEMO_TOOLS_ENABLED=false` | `pyproject.toml`、`uv.lock`、`app/` |
| `frontend` | `pnpm install --frozen-lockfile` → `pnpm build` → `pnpm test`（Node 22，pnpm 10.11.0） | `frontend/package.json`、`frontend/pnpm-lock.yaml` |
| `sandbox` | `npm ci` → `npm test` → 构建 `builder_sandbox/Dockerfile`（不推送） | `builder_sandbox/package.json`、`package-lock.json`、`Dockerfile` |
| `images` | **仅按需运行**（`workflow_dispatch` + `publish_images=true` + `refs/heads/main`）；`needs: [backend, frontend, sandbox]`；登录 `ghcr.io` 并推送 `super-atoms-web:<sha>`、`super-atoms-sandbox:<sha>`（`linux/amd64`，`cache-from/to: type=gha`）；**不推 `latest`**；其它事件该 job 被跳过（不报错） | 根 `Dockerfile` + 上面全部 |

**当前 CI / 镜像准入**：`backend`、`frontend`、`sandbox` 三个 job 对当前仓库均已生效（`app/`、`frontend/`、`builder_sandbox/` 已全部合入，依赖由锁文件冻结），PR/push 必须三者全绿才可合并。`images` job 仅按需发布，且 `needs` 要求上述三个 job 通过、同一 SHA 上构建推送；部署前确认 GHCR 上 `super-atoms-web:<SHA>` 与 `super-atoms-sandbox:<SHA>` 存在且可匿名拉取（§4.4）。早期 S0 阶段“frontend/sandbox 尚未合入、job 显式失败”的说明已过时。

### 4.3 镜像约定

| 组件 | 镜像 | tag |
|---|---|---|
| web / worker / migrate | `ghcr.io/alfredchaos/super-atoms-web:<sha>`（同一镜像，不同 `command`） | 完整 commit SHA；**只推 SHA tag，不再推送 `latest`**；部署/回滚一律用 SHA |
| builder-sandbox | `ghcr.io/alfredchaos/super-atoms-sandbox:<sha>`（Dockerfile 由 S0-03 提供，构建上下文 `builder_sandbox/`） | 同上 |
| worker 覆盖 | `command: ["python", "-m", "app.worker"]` | — |
| migrate 覆盖 | `command: ["python", "-m", "app.db", "setup"]` | — |

根 `Dockerfile` 三阶段：
1. `frontend-builder`（`node:22-bookworm-slim` + pnpm 10.11.0）：`pnpm install --frozen-lockfile` + `pnpm build`；
2. `python-builder`（`python:3.13-slim-bookworm` + `ghcr.io/astral-sh/uv:latest`）：`uv sync --frozen --no-dev --no-install-project`，再复制 `app/`、`alembic/`、`skills/`、`builder_sandbox/profiles/` 并 `uv sync --frozen --no-dev`。S0-01 的 `pyproject.toml` 设 `[tool.uv] package = false`（无项目构建步骤，运行时代码由 `PYTHONPATH=/app` 导入；`app/domain/profile.py` 运行时读取 `/app/builder_sandbox/profiles/l1-react-vite-ts.json`），Alembic 配置在 `pyproject.toml [tool.alembic]`，**没有 `alembic.ini`**；`app/core/db.py` 以 `ROOT=/app` 读取 `/app/pyproject.toml` 与 `/app/alembic/`；
3. `runtime`：复制 `/opt/venv`、`/app` 与前端 `dist` 到 `/app/frontend-dist`；创建 uid/gid `10001` 的 `app` 用户，`USER app`；`EXPOSE 8000`；`ENTRYPOINT ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]`；不写任何密钥。

`.dockerignore` 排除 `.git`、`.github`、`.env*`、`node_modules`、`spikes/`、`docs/`、`prototype/`、`deploy/`、`tests/`、`scripts/`、缓存与本地构建输出；`builder_sandbox/*` 被忽略但通过 `!builder_sandbox/profiles` / `!builder_sandbox/profiles/**` 保留共享 profile（`app/domain/profile.py` 导入时必需）。

> **前端内置（已实现）**：根 `Dockerfile` 的 `frontend-builder` 阶段构建 `frontend/dist`，web 镜像内置到 `/app/frontend-dist`，`web.yaml` 设置 `FRONTEND_DIST_DIR=/app/frontend-dist`；FastAPI 按该变量托管 SPA（工作台 Host）。

### 4.4 按需发布镜像（不随 merge 自动构建）

普通 merge / `push main` / PR 不再产生任何 GHCR 镜像；`:latest` 也不再更新。镜像只推 `:<sha>`（不可变），因此部署前必须明确选定一个 `main` 上已通过 CI 的 commit SHA `<SHA>`，再按需发布它。

**触发方式（二选一）**

```bash
# 命令行：在仓库任意 clone 执行，gh 已登录且有 Actions 权限
SHA=$(git rev-parse origin/main)          # 记录本次要发布的 main SHA
gh workflow run ci.yml --ref main -f publish_images=true
sleep 2
gh run list --workflow ci.yml --event workflow_dispatch --limit 5
gh run watch <RUN_ID>                     # 等待 backend/frontend/sandbox/images 全绿
```

GitHub UI：Actions → `CI` → Run workflow → Branch 选 `main` → 勾选 `publish_images` → Run workflow。

- `workflow_dispatch` 的 `github.sha` 是触发时 `main` 的 HEAD，所以 `gh workflow run ... --ref main` 发布的正是当时最新 `main` 提交；若 `main` 在触发前又前进，以 run 详情里的 SHA 为准并重新对齐 `SHA`。需要发布**更早**的 SHA 时，该 SHA 当时若已按需发布过可直接复用；否则只能在对应提交上本地 `docker build`/`push`（不要把旧提交假定为已发布）。
- 发布完成后确认两个包都能**匿名**拉取（`super-atoms-web`、`super-atoms-sandbox` 均为 public）：

```bash
for repo in super-atoms-web super-atoms-sandbox; do
  token=$(curl -sS "https://ghcr.io/token?scope=repository:alfredchaos/${repo}:pull&service=ghcr.io" | jq -r .token)
  curl -sS -o /dev/null -w "${repo}: %{http_code}\n" \
    -H "Authorization: Bearer ${token}" \
    -H 'Accept: application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json' \
    "https://ghcr.io/v2/alfredchaos/${repo}/manifests/${SHA}"   # 期望 200
done
```

**部署流程（SHA 一致）**

1. 选一个 `main` 上的 `<SHA>`（已合入、CI 测试通过）；
2. 按上面方式按需发布镜像，并确认 GHCR 上 `super-atoms-web:<SHA>` 与 `super-atoms-sandbox:<SHA>` 存在且可匿名拉取；
3. 在 `bangkok` 上跑 migrate Job（§5.2）；
4. 用**同一个 `<SHA>`** 更新 `web`、`worker`、`builder-sandbox` Deployment 并冒烟（§5.3）。

> 历史事实：GATE-S0 部署使用的是 `23bab5c` 与 `a92b532`（对应 SHA 镜像已在 GHCR）；其后 `0f63f80`、`8b55a03` 等 merge 未按需发布、也未部署镜像，无需引用，后续可按需清理其（如有）残余 tag。

## 5. 发布流程（GATE-S0 已执行；后续发布复用）

> GATE-S0（2026-12-28）已按本节完成首次发布；后续发布复用同一流程（记录见 [`deploy-log.md`](deploy-log.md)）。

```mermaid
flowchart LR
  A["选定 main SHA"] --> B["按 §4.4 按需发布镜像"]
  B --> C["迁移 Job<br/>python -m app.db setup"]
  C --> D["滚动更新 web / worker / sandbox<br/>同一 SHA"]
  D --> E["冒烟<br/>/health/ready + 子域 Host 路由"]
  E --> F["记录到 deploy-log.md"]
```

### 5.1 一次性前置（SRE，见 §7）

1. 建库 `super_atoms` 与专用角色；
2. 创建 `super-atoms/db-credentials`、`super-atoms/llm-credentials`、`super-atoms/composio-credentials`（W9-C 起 `web`/`worker` 引用，键 `COMPOSIO_API_KEY`）；
3. 若 GHCR 包私有，创建 `super-atoms/ghcr-pull` 并在 Deployment 加 `imagePullSecrets`；
4. 首次部署前备份现有 `hello-data`（若需要保留 T0-04 演示文件）并安排 PG/`DATA_DIR` 日常备份。

### 5.2 迁移（先于滚动发布）

`python -m app.db setup` = Alembic `upgrade head` + Procrastinate schema 存在性检查与安装（advisory lock 防并发，重复执行安全）。规则：

- **发布顺序**：选定 `main` SHA → 按 §4.4 按需 publish images → 迁移 Job → 用同 SHA 更新 web/worker/builder-sandbox。
- **每次发布先跑迁移，再更新 web/worker/sandbox 镜像**；迁移只前进、向后兼容（不跑破坏性回滚）。
- 全局同时只跑一个迁移 Job；`app.db setup` 自身有 advisory lock 兜底。
- Job 名 `migrate` 不可变：重跑前先删除旧 Job。

```bash
# 在 bangkok 上执行；SHA 为目标 commit
# 1) 生成替换好 tag 的完整清单
kubectl kustomize deploy/k8s | sed "s/__IMAGE_TAG__/${SHA}/g" > /tmp/super-atoms.yaml

# 2) 先单独执行迁移 Job（重跑前先删旧 Job；等待其完成）
kubectl -n super-atoms delete job migrate --ignore-not-found
awk 'BEGIN{RS="---"} /kind: Job/' /tmp/super-atoms.yaml | kubectl apply -f -
kubectl -n super-atoms wait --for=condition=complete job/migrate --timeout=600s
kubectl -n super-atoms logs job/migrate

# 3) 迁移成功后再 apply 全量资源（web/worker/sandbox/ingress 等）
kubectl apply -f /tmp/super-atoms.yaml
```

> 若一次 `kubectl apply -f /tmp/super-atoms.yaml` 把所有资源同时提交，新 Pod 可能先于迁移完成启动；因此**首次发布和含 schema 变更的发布必须按上面的先迁移、后部署顺序**。后续把这一步固化为发布脚本。

### 5.3 部署与冒烟

```bash
# 在 bangkok 上（仓库已更新到目标提交；migrate Job 已按 §5.2 先跑完）
kubectl kustomize deploy/k8s | sed "s/__IMAGE_TAG__/${SHA}/g" | kubectl apply -f -
kubectl -n super-atoms rollout status deploy/web --timeout=180s
kubectl -n super-atoms rollout status deploy/worker --timeout=180s
kubectl -n super-atoms rollout status deploy/builder-sandbox --timeout=180s
kubectl -n super-atoms get pods,pvc,svc,ingress -o wide

# 公网冒烟（本机或任意有网环境）
curl -sS -o /dev/null -w '%{http_code}\n' https://super-atoms.alfred-develop.online/health/live   # 期望 200
curl -sS -o /dev/null -w '%{http_code}\n' https://super-atoms.alfred-develop.online/health/ready  # S0-01 已实现：DB/迁移/资产目录就绪返回 200，否则 503

# 集群内检查
kubectl -n super-atoms logs deploy/web --tail=100
kubectl -n super-atoms logs deploy/worker --tail=100
kubectl -n super-atoms exec deploy/worker -- python -c "import os;print(os.environ.get('DATA_DIR'))"
# 沙箱内网可达（从 worker 容器内）
kubectl -n super-atoms exec deploy/worker -- python -c "import urllib.request;print(urllib.request.urlopen('http://builder-sandbox.super-atoms.svc.cluster.local:8080/healthz', timeout=5).status)"
```

### 5.4 探针与 Host 头

T0-04 实测：`ingress-nginx` 对未知 `Host` 返回 `default_server` 404，Pod 探针默认 Host 是 Pod IP。因此 `web` 的 readiness/liveness 都带：

```yaml
httpHeaders:
  - name: Host
    value: super-atoms.alfred-develop.online
```

当前 `readiness` 使用 `/health/ready`（检查 PostgreSQL 连接、Alembic 迁移至 head、启用的 system default LLM Provider 及其 `api_key_ref` Secret、资产存储；任一失败返回 503，语义见 `docs/api/01-auth-session.md` §1），`liveness` 保持 `/health/live`；两者都带 Host 头。`/health/ready` 已包含 system Provider 校验（缺失返回 503 `provider_not_configured`），不再有 `not_implemented` 占位。
`builder-sandbox` 的探针使用 `exec` 调用容器内 `node` 访问 `http://127.0.0.1:8080/healthz`，避免 NetworkPolicy 拦截 kubelet 的 HTTP 探针流量。`worker` 不暴露 HTTP 端口，未配置 HTTP 探针。

`builder-sandbox` Pod 加固（W10-FIX-D / S-02）：`automountServiceAccountToken: false`、`seccompProfile: RuntimeDefault`、`runAsUser/runAsGroup: 10001`、`readOnlyRootFilesystem: true`、`/tmp` emptyDir `sizeLimit: 2Gi`（`SANDBOX_TMP_ROOT=/tmp/build`）、`ephemeral-storage` requests 1Gi / limits 2Gi、并发信号量默认 2（`SANDBOX_MAX_CONCURRENCY`，超出返回 503 `overloaded`）。因为 npm 11 离线模式仍会改写缓存索引，根文件系统只读后 `/opt/npm-cache` 不可写，manifest 用一个 `seed-npm-cache` initContainer 在每次 Pod 启动时把镜像内缓存复制到可写 `emptyDir`（`/cache`，`sizeLimit: 1Gi`），主容器 `SANDBOX_NPM_CACHE=/cache/npm-cache`。镜像内原始缓存保持只读基线，用户构建代码只能污染本 Pod 的临时副本。web/worker/migrate Pod 也已设 `automountServiceAccountToken: false`。

### 5.5 Worker 优雅退出

- `worker`：`terminationGracePeriodSeconds: 180`，`WORKER_SHUTDOWN_GRACE_SECONDS: 150`（小于 180，留 30 s 余量）。
- 收到 SIGTERM 后 Procrastinate 停止领取新任务并等待在途任务完成；超过 150 s 放弃等待，K8s 在 180 s 发 SIGKILL。任务至少一次投递，重启后重试，**任务副作用必须幂等**（见 T0-02 冻结约束）。
- 超长任务应拆分为可 checkpoint 的短任务。

## 6. 备份与恢复注意事项

P0 数据分布在两处，**必须同时备份**：

| 数据 | 位置 | 备份方式 | 现状 |
|---|---|---|---|
| PostgreSQL | `infra/postgres-0`（单实例，`pgvector/pgvector:pg16`） | SRE 定时 `pg_dump` 到节点外/对象存储 | **无 CronJob**（T0-04 实测） |
| `DATA_DIR` 媒体文件 | PVC `data` → 节点目录 `/var/lib/rancher/k3s/storage/pvc-<...>_super-atoms_data` | 定时 `tar`/`rsync` 到节点外；容量/清理策略 | **无自动备份**；`local-path` 无快照 |

```bash
# pg_dump 示例（在 bangkok 上，凭据从 Secret 读取，不落盘明文）
kubectl -n infra exec pod/postgres-0 -- sh -c \
  'PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -U "$POSTGRES_USER" -Fc -d super_atoms' \
  > /backup/super-atoms-$(date -u +%Y%m%dT%H%M%SZ).dump

# DATA_DIR 示例（确认当前 PV 路径后打包；不要在 Pod 写入时直接复制 SQLite 类文件，本应用只有静态文件）
PV_PATH=$(kubectl -n super-atoms get pv -o jsonpath='{range .items[*]}{.spec.claimRef.namespace}/{.spec.claimRef.name} {.spec.hostPath.path}{.spec.local.path}{"\n"}{end}' | awk '$1=="super-atoms/data"{print $2}')
sudo tar -C "$PV_PATH" -czf /backup/super-atoms-data-$(date -u +%Y%m%dT%H%M%SZ).tar.gz .
```

注意：
- `local-path` 回收策略是 `Delete`：**删除 PVC 即删除卷内数据**，不要用「删 PVC 重建」做常规运维。
- PVC 是节点本地 RWO，**跨节点不可共享**；当前单节点成立，加节点后需调度到同节点或改共享存储。
- 恢复顺序：先恢复数据库（`pg_restore` 或重建后恢复）→ 恢复 PVC 目录 → 启动 migrate Job 确认 schema 一致 → 再启动 web/worker。
- 单节点故障 = PostgreSQL 与 `/data` 同时不可用；RTO/RPO 目标由 SRE 在 W3 前确定。

### 6.1 自动备份 CronJob（W10-FIX-D / I-02，manifest 已提供，未部署）

`deploy/k8s/backup-cronjob.yaml` 定义：

- PVC `backups`（`local-path`，5Gi）与 CronJob `pg-backup`（每日 02:17 UTC，`concurrencyPolicy: Forbid`，`backoffLimit: 1`，`activeDeadlineSeconds: 1800`）；
- 容器内用 `pg_dump --format=custom --no-owner --no-privileges --dbname="$DATABASE_URL"` 写到 `/backup/daily/super-atoms-<UTC时间戳>.dump`（先写 `.partial` 再 `mv`，失败不留半成品），保留最近 `BACKUP_RETENTION_DAYS=7` 天（`find -mtime +7 -delete`）；
- 凭据只引用 `db-credentials`（不再挂 `llm-credentials`）；Pod 关闭 SA token、`runAsNonRoot`/uid 10001、`readOnlyRootFilesystem`、`seccompProfile: RuntimeDefault`；`/backup` 通过 initContainer `chown` 给 10001（与 web/worker 的 `data` PVC 同一 local-path 模式）。

运行与验证（SRE 手动执行，需先 apply 新 manifest）：

```bash
# 渲染检查（本地可离线）
kubectl kustomize deploy/k8s >/dev/null

# 部署 PVC + CronJob（或随整份 kustomize apply）
kubectl apply -f deploy/k8s/backup-cronjob.yaml

# 立即跑一次并看日志
kubectl -n super-atoms create job --from=cronjob/pg-backup pg-backup-manual-$(date +%s)
kubectl -n super-atoms get jobs,pods -l app.kubernetes.io/component=backup
kubectl -n super-atoms logs job/<job-name>

# 检查备份 PVC 与 CronJob 状态（备份文件在 PVC 内，需在挂载 /backup 的 Pod 中查看）
kubectl -n super-atoms get pvc backups cronjob/pg-backup
kubectl -n super-atoms get jobs -l app.kubernetes.io/component=backup

# 恢复演练（先恢复到临时库，不要覆盖线上库；用挂载了 backups PVC 的一次性 Pod 读取 dump）
kubectl -n super-atoms run backup-shell --rm -it --restart=Never \
  --image=postgres:16-alpine --overrides='{"spec":{"containers":[{"name":"backup-shell","image":"postgres:16-alpine","command":["sleep","3600"],"volumeMounts":[{"name":"backups","mountPath":"/backup"}]}],"volumes":[{"name":"backups","persistentVolumeClaim":{"claimName":"backups"}}]}}' -- sh
# 在一次性 Pod 内执行：
ls -lh /backup/daily
pg_restore --clean --if-exists --no-owner --no-privileges -d "$RESTORE_DATABASE_URL" /backup/daily/<file>.dump
```

限制与后续：
- `backups` PVC 与 `data` PVC 同为节点本地 `local-path`：能防误删库/坏迁移，**不能防单节点磁盘或节点故障**；仍需定期把 `/backup/daily/*.dump` 复制到节点外/对象存储（SRE 待办）。
- 本变更只提交 manifest 与文档，**未在集群 apply、未实际运行备份/恢复**（`[未验证]`）；`DATA_DIR` 资产卷仍按上方 `tar` 示例手动备份。上述 `kubectl run` 恢复示例只给出思路，未在集群实测。
- 监控可对 “最近成功备份时间” 加告警（检查 `/backup/daily` 最新文件 mtime 或 CronJob `lastSuccessfulTime`）。

## 7. SRE 待办清单（只有名称与命令模板，不含值）

| # | 事项 | 命令/要点 |
|---|---|---|
| 1 | 建专用库 `super_atoms` 与专用角色 | **已完成（GATE-S0）**：角色/库/扩展 `pgcrypto`、`uuid-ossp`、`vector` 已建；模板中管理命令对象为 `pod/postgres-0`（StatefulSet 名是 `postgres`） |
| 2 | 创建 Secret `super-atoms/db-credentials` | **已完成（GATE-S0）**：键 `DATABASE_URL`，值指向 `postgres.infra.svc.cluster.local:5432/super_atoms` |
| 3 | 创建 Secret `super-atoms/llm-credentials` | **已完成（GATE-S0）**：键 `SYSTEM_LLM_API_KEY`，值取自运行环境 `DEEPSEEK_OFFICE_KEY`（未落盘/未记录值）；S1-01 接真实 provider 校验 |
| 4 | 确认 TLS Secret | `super-atoms/cloudflare-origin-tls` 已存在并挂到 Ingress `super-atoms`；不要提交值；证书到期前确认 Cloudflare Origin CA 轮换 |
| 5 | GHCR 包可见性与拉取凭据 | **已验证**：`super-atoms-web`、`super-atoms-sandbox` 均为 public，匿名 manifest 拉取 200，无需 `ghcr-pull` |
| 6 | PostgreSQL 定时备份 | W10-FIX-D 已提供 `deploy/k8s/backup-cronjob.yaml`（`pg_dump -Fc` 到 PVC `backups`，保留 7 天，见 §6.1）；**未部署**，且备份在同节点 PVC，仍需 SRE apply/验证并补节点外副本 |
| 7 | `DATA_DIR` 备份与清理策略 | 备份节点目录；监控磁盘（单文件 25 MB 上限由应用层限制）；当前节点约 41 GiB 可用（仍待 SRE） |
| 8 | 资源配额 | 目前无 ResourceQuota/LimitRange；按节点 4C/7.5 GiB 评估后补（仍待 SRE） |
| 9 | 替换 T0-04 `hello-*` 资源 | **已完成（GATE-S0）**，见 §8 与 §12 |
| 10 | NodePort `31522` 防火墙策略 | 业务只用集群内 DNS；确认外部端口风险（仍待 SRE） |

建库/角色模板（在 `bangkok` 上执行；密码用变量传入，勿写进仓库/logs）：

```bash
# 1) 在 postgres-0 内创建角色与库（替换 <DB_USER> / <DB_PASS>）
kubectl -n infra exec -i pod/postgres-0 -- sh -c '
  psql -U "$POSTGRES_USER" -d postgres -v ON_ERROR_STOP=1 <<SQL
CREATE ROLE <DB_USER> LOGIN PASSWORD '\''<DB_PASS>'\'';
CREATE DATABASE super_atoms OWNER <DB_USER>;
SQL
'
# 2) 预建扩展（需要管理员权限的扩展由 SRE 用管理员账号执行）
kubectl -n infra exec -i pod/postgres-0 -- sh -c '
  psql -U "$POSTGRES_USER" -d super_atoms -v ON_ERROR_STOP=1 <<SQL
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS vector;
SQL
'

# 3) 创建业务 Secret（值从环境变量读，不落盘）
kubectl -n super-atoms create secret generic db-credentials \
  --from-literal=DATABASE_URL="$DATABASE_URL"
kubectl -n super-atoms create secret generic llm-credentials \
  --from-literal=SYSTEM_LLM_API_KEY="$SYSTEM_LLM_API_KEY"
kubectl -n super-atoms create secret generic composio-credentials \
  --from-literal=COMPOSIO_API_KEY="$COMPOSIO_API_KEY"

# 4) 可选：GHCR 私有包拉取凭据
kubectl -n super-atoms create secret docker-registry ghcr-pull \
  --docker-server=ghcr.io \
  --docker-username="$GHCR_USER" \
  --docker-password="$GHCR_TOKEN"
```

## 8. T0-04 `hello-*` 资源替换与清理（**已于 2026-12-28 GATE-S0 执行**）

> **执行结果**：新 web/worker/sandbox Pod 全部 Ready 后，已删除 `ingress/hello-web`、`deployment/hello-web`、`deployment/hello-worker-sim`、`service/hello-web`、`configmap/hello-web-conf`、`pvc/hello-data`，并 apply 新 Ingress `super-atoms`；删除前资源清单备份在 bangkok `/tmp/t0-04-hello-backup.yaml`（不含 Secret）。细节见 §12。

S0-04 当时只做 `kubectl apply --dry-run=server`，未 apply/删除任何线上资源。`hello-web` Ingress 曾占用 `super-atoms.alfred-develop.online` 与 `*.alfred-develop.online`，与新的 Ingress `super-atoms` 冲突（admission webhook 会拒绝同时存在相同 host/path 的两个 Ingress）。正式部署按以下顺序替换：

```bash
# 0) 记录现状 & 备份 hello-data（如需保留 T0-04 的共享探测文件）
kubectl -n super-atoms get deploy,svc,ingress,pvc -o wide
# 1) 先删除旧 Ingress（停止 hello 流量入口）
kubectl -n super-atoms delete ingress hello-web --ignore-not-found
# 2) 删除旧工作负载与 ConfigMap
kubectl -n super-atoms delete deployment hello-web hello-worker-sim --ignore-not-found
kubectl -n super-atoms delete service hello-web --ignore-not-found
kubectl -n super-atoms delete configmap hello-web-conf --ignore-not-found
# 3) 删除旧 PVC（会删除卷内数据，确认已不需要后再执行）
kubectl -n super-atoms delete pvc hello-data --ignore-not-found
# 保留：namespace super-atoms、secret/cloudflare-origin-tls
# 4) 再按 §5 部署业务资源（migrate → web/worker/sandbox）
```

- **保留说明**：若 GATE-S0 前还想保留 hello 演示，不要删除 `hello-web`/`hello-web-conf`；但**不要**在 `hello-web` 存在时 apply 新 Ingress（会被 admission 拒绝，或同 host 路由不确定）。
- 清理 `hello-data` 是破坏性操作；执行前确认 T0-04 演示数据无需保留。
- 若需要回滚到 T0-04 hello：按 T0-04 §10 附录重新 apply `hello-*` 清单（`nginx:alpine` 已缓存在节点），并删除新 Ingress `super-atoms`（避免 host 冲突）。

## 9. 回滚

原则：**先回滚镜像，不做破坏性迁移回滚**；schema 迁移只前进且向后兼容。

```bash
# 1) 镜像回滚到上一个已知良好 SHA（在 bangkok 上）
kubectl -n super-atoms set image deploy/web web=ghcr.io/alfredchaos/super-atoms-web:<PREV_SHA>
kubectl -n super-atoms set image deploy/worker worker=ghcr.io/alfredchaos/super-atoms-web:<PREV_SHA>
kubectl -n super-atoms set image deploy/builder-sandbox builder-sandbox=ghcr.io/alfredchaos/super-atoms-sandbox:<PREV_SHA>
kubectl -n super-atoms rollout status deploy/web deploy/worker deploy/builder-sandbox --timeout=180s

# 2) 或回滚到上一个 Deployment revision
kubectl -n super-atoms rollout history deploy/web
kubectl -n super-atoms rollout undo deploy/web
kubectl -n super-atoms rollout undo deploy/worker
kubectl -n super-atoms rollout undo deploy/builder-sandbox

# 3) 若 ConfigMap 改动导致故障：回退 ConfigMap 并重启 Pod
kubectl -n super-atoms get configmap web-config -o yaml > /tmp/web-config.bak.yaml
# 修改后 apply，然后：
kubectl -n super-atoms rollout restart deploy/web deploy/worker

# 4) 冒烟
curl -sS -o /dev/null -w '%{http_code}\n' https://super-atoms.alfred-develop.online/health/live
kubectl -n super-atoms get pods -o wide
```

- 镜像 tag 保留历史 SHA（GHCR 上不删除旧 tag）；镜像只推 SHA tag，不再推送 `latest`，历史上遗留的 `latest` 可能停在旧 SHA，**不作为部署/回滚依据**。
- 若迁移引入不兼容 schema：前向修复优先（补迁移 + 新镜像），不要手工回退 Alembic；`alembic downgrade` 未纳入发布流程。
- 若 Ingress/TLS 故障（通配子域不可用）：按 ADR-0004/T0-04 §8 回退为 `super-atoms.alfred-develop.online/s/<slug>`，需应用层同步修改（S1-06），本文不自动执行。
- 若 PVC 损坏：`local-path` 无快照，只能从 §6 的外部备份恢复。

## 10. 当前限制与已知假设

### 限制

- **单节点**：k3s 仅 1 个节点（4 核 / 7.5 GiB）；无多节点调度与高可用；PostgreSQL 是单实例（与其他项目共用，limit 1 CPU/1 GiB）。
- **共享卷**：`local-path` RWO，Web/Worker 同节点可共享（已验证）；跨节点不可共享；回收策略 `Delete`；无快照/自动备份。
- **副本数**：`web`、`worker`、`builder-sandbox` 均默认 1 副本；worker 可水平扩（Procrastinate 多副本安全），但 PVC 限制同节点；web 扩副本需注意 PVC 同节点。
- **无资源配额**：无 ResourceQuota/LimitRange；沙箱单 Pod limit 1.5 GiB，需关注节点内存（已用 3.6 GiB / 7.5 GiB）。应用层已实现进程内限流与每日 token 预算（见 [`../engineering/limits.md`](../engineering/limits.md)），但无账号级配额与网关限流，多副本需共享存储。
- **TLS 单级通配**：`*.alfred-develop.online` 只覆盖一级子域；两级子域不可用（`a.b.alfred-develop.online` TLS 握手失败）。
- **Cloudflare**：回源 TLS 按 Full(strict) 使用 Origin CA 为 `[推断]`（未读 CF 配置）；边缘证书自动续期未验证。
- **真实部署已验证（GATE-S0，2026-12-28）**：镜像当时由 main CI `images` job 构建推送（2026-12-28 起改为按需 `workflow_dispatch` 发布，见 §4.4），业务资源已 apply 并通过线上冒烟；见 §12。首次发布前本机未运行 Docker 的局限已由 CI 弥补。
- **迁移并发**：`app.db setup` 依赖 S0-01 实现 advisory lock；Job 自身单次运行，需按 §5.2 顺序执行，禁止并发跑多个迁移。

### CI / 镜像准入（当前）

- **合并前**：`.github/workflows/ci.yml` 的 `backend`（ruff + pytest + 迁移 smoke）、`frontend`（build + vitest）、`sandbox`（`npm test` + Dockerfile 构建）三个 job 必须全绿；三者均已合入主分支并使用锁文件。
- **部署前**：选定 `main` 上通过 CI 的 `<SHA>`，按 §4.4 以 `workflow_dispatch` + `publish_images=true` 发布同 SHA 镜像，并确认 GHCR 上 `super-atoms-web:<SHA>` 与 `super-atoms-sandbox:<SHA>` 可匿名拉取；随后按 §5.2 先跑 migrate Job，再用同一 `<SHA>` 滚动更新 web/worker/builder-sandbox 并按 §5.3 冒烟。
- **探针与入口**：`web` readiness=`/health/ready`、liveness=`/health/live`（均带 Host 头）；`builder-sandbox` 使用 `exec` 探针访问容器内 `http://127.0.0.1:8080/healthz`；`worker` 无 HTTP 探针。入口为 `app.main:app`、`python -m app.worker`、`python -m app.db setup`。
- **已落地的前 S0 假设**：前端 `dist` 路径 `/app/frontend-dist`（`FRONTEND_DIST_DIR`）、沙箱端口 8080/`/healthz`、`BUILDER_SANDBOX_URL` 环境变量、沙箱非 root 镜像与 Chromium 启动参数均已在 `Dockerfile`、`deploy/k8s/*.yaml` 中实现并经 CI 与 GATE-S0 部署冒烟验证；后续若重命名需同步这些清单与本文档。

## 11. 部署记录（历史）

各次部署 / 迁移 / 冒烟证据按时间顺序记录在 **[deploy-log.md](deploy-log.md)**（保留原 §11–§24 编号）。

| 记录 | 阶段 | 内容 |
|---|---|---|
| §11 | S0-01 | workflow 与 manifests 静态校验、API dry-run |
| §12 | GATE-S0 | 首次真实部署与验证（含沙箱 B-2/S-2 修复） |
| §13 | GATE-W2 | 并行铺开后的部署 |
| §14 | W3-04 | 最终交付部署（d5457c0） |
| §15–§17 | W4 | 真实 LLM 首跑、修复与活动卡文案（4580a4c → 741543e） |
| §18 | W6 | 工作台对齐与 Milo 工具扩容 |
| §19 | W7 | 系统 Provider 切换（DeepSeek 官方） |
| §20–§22 | W7 | 限流/预算/身份/形式化/视觉对齐后的三次部署 |
| §23 | W8 | 全量上线（1e74bd8） |
| §24 | W9 | 全量上线（fc27a49，含真实 Composio 连接器） |
