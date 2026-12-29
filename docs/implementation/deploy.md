# Super Atoms 部署手册（Bangkok k3s）

> **状态**：S0-04 产出（2026-12-28）；**GATE-S0 真实部署已于 2026-12-28 完成**（`main@23bab5c4effe15fa517c4a669fe2a461ecad9db5`），`hello-*` 资源已按 §8 清理；随后滚动更新到 `main@a92b532f9f86c0b60ba104b45af56358e1bed55c`（B-2/S-2 沙箱修复上线，见 §12.7）。线上冒烟与验证记录见 §12。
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

**系统 Provider 自定义请求头（`SYSTEM_LLM_EXTRA_HEADERS`）**：K8s 配置里用 YAML 单引号包住 JSON（如 `SYSTEM_LLM_EXTRA_HEADERS: '{"x-opencode-session":"!uuidgen"}'`），避免冒号/引号被 YAML 误解析。启动/迁移 seed 时，非空对象写入 `provider_configs.params.extra_headers`，空值/空对象则移除旧的 `extra_headers`（其它 `params` 保留）；upsert 幂等。模型构建（含 `/api/providers/{id}/test` 连接探测）会把 `extra_headers`（或 `default_headers`）交给 Agno；值 `"!uuidgen"` 在构建时替换为**每进程一个** UUID4（同进程复用，进程重启变化），数据库只保存字面量。限制：header 名必须是合法 HTTP token，值必须是字符串；`Authorization`、`API-Key`、`Cookie` 等敏感头会被拒绝（密钥只走 K8s Secret/`api_key_ref`）；不支持两种 header 参数的 adapter 会在构建时报 `provider_config_invalid`；错误消息会脱敏 header 值与 key，不写日志。

### 3.2 Secret（只引用，不含值）

| Secret（namespace `super-atoms`） | 键 | 挂载到 | 说明 |
|---|---|---|---|
| `db-credentials` | `DATABASE_URL` | web、worker、migrate | 形态 `postgresql://<user>:<pass>@postgres.infra.svc.cluster.local:5432/super_atoms`；只给业务 Pod，不挂 `infra/postgres-credentials` |
| `llm-credentials` | `SYSTEM_LLM_API_KEY` | web、worker、migrate | 系统默认 LLM key；真实 key 不入镜像/ConfigMap/日志 |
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
| `backend` | `uv sync --frozen` → `ruff check .` → `python -m app.db setup`（对 CI 的 `postgres:16-alpine` service container）→ `pytest -q`；env：`DATABASE_URL`（迁移 smoke 用）、`TEST_DATABASE_URL`（pytest 的 `pg_url` fixture 用，S0-01 `tests/conftest.py` 约定）、`AGNO_TELEMETRY=false`、`DEMO_TOOLS_ENABLED=false` | `pyproject.toml`、`uv.lock`、`app/`（**S0-01**，已合入 `main`） |
| `frontend` | `pnpm install --frozen-lockfile` → `pnpm build` → `pnpm test`（Node 22，pnpm 10.11.0） | `frontend/package.json`、`frontend/pnpm-lock.yaml`（**S0-02**） |
| `sandbox` | `npm ci` → `npm test` → 构建 `builder_sandbox/Dockerfile`（不推送） | `builder_sandbox/package.json`、`package-lock.json`、`Dockerfile`（**S0-03**） |
| `images` | **仅按需运行**（`workflow_dispatch` + `publish_images=true` + `refs/heads/main`）；`needs: [backend, frontend, sandbox]`；登录 `ghcr.io` 并推送 `super-atoms-web:<sha>`、`super-atoms-sandbox:<sha>`（`linux/amd64`，`cache-from/to: type=gha`）；**不推 `latest`**；其它事件该 job 被跳过（不报错） | 根 `Dockerfile` + 上面全部 |

**诚实失败**：S0-01 已合入 `main`（`app/`、`pyproject.toml`、`uv.lock`、`alembic/`），`backend` job 可运行；`frontend/`（S0-02）与 `builder_sandbox/`（S0-03）尚未合入，对应 job（以及显式触发时的 `images` job）的第一步会显式输出 `::error::` 并以非零退出（不使用假成功步骤）。合并顺序不需要固定，但显式发布镜像时 `images` job 需三者全部存在。

### 4.3 镜像约定

| 组件 | 镜像 | tag |
|---|---|---|
| web / worker / migrate | `ghcr.io/alfredchaos/super-atoms-web:<sha>`（同一镜像，不同 `command`） | 完整 commit SHA；**只推 SHA tag，不再推送 `latest`**；部署/回滚一律用 SHA |
| builder-sandbox | `ghcr.io/alfredchaos/super-atoms-sandbox:<sha>`（Dockerfile 由 S0-03 提供，构建上下文 `builder_sandbox/`） | 同上 |
| worker 覆盖 | `command: ["python", "-m", "app.worker"]` | — |
| migrate 覆盖 | `command: ["python", "-m", "app.db", "setup"]` | — |

根 `Dockerfile` 三阶段：
1. `frontend-builder`（`node:22-bookworm-slim` + pnpm 10.11.0）：`pnpm install --frozen-lockfile` + `pnpm build`；
2. `python-builder`（`python:3.13-slim-bookworm` + `ghcr.io/astral-sh/uv:latest`）：`uv sync --frozen --no-dev --no-install-project`，再复制 `app/`、`alembic/`、`skills/` 并 `uv sync --frozen --no-dev`。S0-01 的 `pyproject.toml` 设 `[tool.uv] package = false`（无项目构建步骤，运行时代码由 `PYTHONPATH=/app` 导入），Alembic 配置在 `pyproject.toml [tool.alembic]`，**没有 `alembic.ini`**；`app/core/db.py` 以 `ROOT=/app` 读取 `/app/pyproject.toml` 与 `/app/alembic/`；
3. `runtime`：复制 `/opt/venv`、`/app` 与前端 `dist` 到 `/app/frontend-dist`；创建 uid/gid `10001` 的 `app` 用户，`USER app`；`EXPOSE 8000`；`ENTRYPOINT ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]`；不写任何密钥。

`.dockerignore` 排除 `.git`、`.github`、`.env*`、`node_modules`、`spikes/`、`docs/`、`prototype/`、`deploy/`、`builder_sandbox/`、缓存与本地构建输出。

> **假设（前端内置）**：web 镜像内置 `frontend/dist`，路径 `/app/frontend-dist`，环境变量 `FRONTEND_DIST_DIR`。FastAPI 需按 `FRONTEND_DIST_DIR` 托管 SPA（工作台 Host）；S0-01/S0-02 合并后需核对实际静态目录/变量名并调整（见 §10）。若前端尚未合并，根 `Dockerfile` 的 `COPY frontend/` 会直接构建失败——这是有意的显式失败。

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

> GATE-S0（2026-12-28）已按本节完成首次发布，结果见 §12；后续发布复用同一流程：**先按 §4.4 选定 main SHA 并按需发布镜像**，再执行本节迁移与 rollout。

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

当前两者都访问 `/health/live`。S0-01 已实现 `/health/ready`（检查数据库连接、Alembic head 与 `DATA_DIR` 可写；`system_provider` 仍为 `not_implemented` 占位，不阻塞 200，S1-01 补全 provider 校验）；部署冒烟通过后可把 readiness 切到 `/health/ready`。
`builder-sandbox` 的探针使用 `exec` 调用容器内 `node` 访问 `http://127.0.0.1:8080/healthz`，避免 NetworkPolicy 拦截 kubelet 的 HTTP 探针流量。`worker` 不暴露 HTTP 端口，未配置 HTTP 探针。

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

## 7. SRE 待办清单（只有名称与命令模板，不含值）

| # | 事项 | 命令/要点 |
|---|---|---|
| 1 | 建专用库 `super_atoms` 与专用角色 | **已完成（GATE-S0）**：角色/库/扩展 `pgcrypto`、`uuid-ossp`、`vector` 已建；模板中管理命令对象为 `pod/postgres-0`（StatefulSet 名是 `postgres`） |
| 2 | 创建 Secret `super-atoms/db-credentials` | **已完成（GATE-S0）**：键 `DATABASE_URL`，值指向 `postgres.infra.svc.cluster.local:5432/super_atoms` |
| 3 | 创建 Secret `super-atoms/llm-credentials` | **已完成（GATE-S0）**：键 `SYSTEM_LLM_API_KEY`，值取自运行环境 `DEEPSEEK_OFFICE_KEY`（未落盘/未记录值）；S1-01 接真实 provider 校验 |
| 4 | 确认 TLS Secret | `super-atoms/cloudflare-origin-tls` 已存在并挂到 Ingress `super-atoms`；不要提交值；证书到期前确认 Cloudflare Origin CA 轮换 |
| 5 | GHCR 包可见性与拉取凭据 | **已验证**：`super-atoms-web`、`super-atoms-sandbox` 均为 public，匿名 manifest 拉取 200，无需 `ghcr-pull` |
| 6 | PostgreSQL 定时备份 | 增加 `pg_dump` CronJob（到节点外/对象存储）；当前无 CronJob（仍待 SRE） |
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
- **无存储配额/限流**：无 ResourceQuota/LimitRange；沙箱单 Pod limit 1.5 GiB，需关注节点内存（已用 3.6 GiB / 7.5 GiB）。
- **TLS 单级通配**：`*.alfred-develop.online` 只覆盖一级子域；两级子域不可用（`a.b.alfred-develop.online` TLS 握手失败）。
- **Cloudflare**：回源 TLS 按 Full(strict) 使用 Origin CA 为 `[推断]`（未读 CF 配置）；边缘证书自动续期未验证。
- **真实部署已验证（GATE-S0，2026-12-28）**：镜像当时由 main CI `images` job 构建推送（2026-12-28 起改为按需 `workflow_dispatch` 发布，见 §4.4），业务资源已 apply 并通过线上冒烟；见 §12。首次发布前本机未运行 Docker 的局限已由 CI 弥补。
- **迁移并发**：`app.db setup` 依赖 S0-01 实现 advisory lock；Job 自身单次运行，需按 §5.2 顺序执行，禁止并发跑多个迁移。

### 假设与 S0 合并后待办

| 假设 | 现状 / 待办 |
|---|---|
| Web 镜像内置前端 `dist` 到 `/app/frontend-dist`（`FRONTEND_DIST_DIR`） | S0-02 提供 `frontend/` + `pnpm build` 输出 `dist/`；S0-01 FastAPI 需按该目录/变量托管 SPA，若变量名不同改 `Dockerfile` 与 `web.yaml` |
| 后端入口 `app.main:app`、worker `python -m app.worker`、迁移 `python -m app.db setup` | 已与 S0-01 对齐：`uv sync --frozen` 逻辑、`python -m app.db setup`（`app/db.py`）、`alembic/` 与 `pyproject.toml [tool.alembic]`；无 `alembic.ini` |
| 沙箱端口 8080、健康检查 `/healthz`、Node ≥18 | 来自 T0-03；以 `builder_sandbox/README.md` 与 S0-03 `Dockerfile` 为准；若端口/健康路径不同改 `sandbox.yaml`、`configmap.yaml` 中 `BUILDER_SANDBOX_URL` 与 NetworkPolicy 端口 |
| worker 调用沙箱的环境变量名 `BUILDER_SANDBOX_URL` | S0-01/S0-03 合并后核对；如不同改 `configmap.yaml` |
| `builder_sandbox/Dockerfile` 由 S0-03 提供并以非 root 运行 | CI `sandbox`/`images` job 与 `sandbox.yaml`（`runAsNonRoot: true`）依赖此点；若镜像默认 root，需 S0-03 修复 Dockerfile（本 issue 不改 `builder_sandbox/`） |
| 沙箱 Chromium 在容器 `/dev/shm`（默认 64 MiB）下可运行 | 若 S0-03 镜像未加 `--disable-dev-shm-usage`，部署后按需给 `sandbox.yaml` 加 `emptyDir` `/dev/shm` 并处理非 root 权限 |
| S0-01 提供 `/health/ready` | S0-01 已实现（system_provider 为占位）；`web` readiness 暂用 `/health/live`，S1-01 补全 provider 校验后可切换 `/health/ready` |
| S0-02/S0-03 合并后主分支 CI 需全绿 | 三目录未齐前各 job 的显式 guard 会失败（有意）；全部合并后在 `main` 验证 CI，并按 §4.4 按需发布一版 SHA 镜像，再执行 §8 替换与 §5 部署 |

## 11. 验证记录（2026-12-28；S0-01 合入后已复核）

| 验证 | 命令 | 结果 |
|---|---|---|
| YAML 解析（workflow + `deploy/k8s/*.yaml`） | `python3` + `yaml.safe_load_all` | 11 个文件全部解析成功（`networkpolicy.yaml`、`sandbox.yaml`、`web.yaml` 为多文档） |
| 工作流静态检查 | `actionlint 1.7.12 .github/workflows/ci.yml` | 通过（无输出，退出码 0） |
| 后端 Stage 2 依赖与入口（本地 uv 0.12.13 模拟，非 Docker） | `UV_PROJECT_ENVIRONMENT=/tmp/... uv sync --frozen --no-dev --no-install-project` → 再 `uv sync --frozen --no-dev`；`from app.main import app`；`python -m app.db --help`；带 `DATABASE_URL` 导入 `app.worker.tasks` | 两次 sync 成功（72 包，第二次 `Checked 72 packages in 10ms`）；`app.main:app OK FastAPI`；`python -m app.db` 子命令 `setup/migrate/ensure-procrastinate`；`app.worker.tasks import OK App`；无需 `alembic.ini`（配置来自 `pyproject.toml [tool.alembic]`） |
| 后端 lint/test（本地，与 CI 同命令） | `uv run --frozen ruff check .`；`uv run --frozen pytest -q`（本地临时 PostgreSQL 集群，非 CI service container） | `All checks passed!`；`48 passed in 22.86s` |
| CI backend env 对齐 | 检查 `tests/conftest.py` 的 `pg_url` fixture | `pg_url` 读取 `TEST_DATABASE_URL`，已在 `ci.yml` backend env 中与 `DATABASE_URL` 一起指向 service container 的 `super_atoms_ci` 库 |
| API Server dry-run（非 Ingress） | 经 SSH `bangkok` 在临时目录替换 `__IMAGE_TAG__` 为 40 位 SHA 后 `kubectl apply --dry-run=server -k .` | namespace/configmap/pvc/service(2)/deployment(3)/job/networkpolicy(2) 共 11 个资源全部 `created (server dry run)` 或 `configured (server dry run)`；**唯一失败**为 `Ingress super-atoms` 被 nginx admission webhook 拒绝：`host "super-atoms.alfred-develop.online" and path "/" is already defined in ingress super-atoms/hello-web`（预期：按要求不替换 T0-04 `hello-web`） |
| Ingress 结构验证（替代） | 临时目录中把 host 改为不冲突的 `s040-dryrun.alfred-develop.online` / `*.s040-dryrun.alfred-develop.online` 后 `kubectl apply --dry-run=server -f ingress.yaml` | `ingress.networking.k8s.io/super-atoms created (server dry run)`，退出码 0 |
| T0-04 线上未破坏 | `curl -sS -o /dev/null -w '%{http_code}' https://super-atoms.alfred-develop.online/health/live` | `http_code=200`，body `{"status":"ok","service":"super-atoms-web","probe":"live"}` |
| 集群现状（dry-run 后） | `ssh bangkok 'kubectl get ingress,deploy,pvc -n super-atoms -o wide'` | 仅 T0-04 资源：`ingress/hello-web`、`deployment/hello-web`(1/1)、`deployment/hello-worker-sim`(1/1)、`pvc/hello-data`(Bound 1Gi)；未创建任何新资源 |
| Docker 镜像构建 | — | **`[未验证]`**：本机 Docker daemon 未运行；且当前分支仍缺 `frontend/`（S0-02）、`builder_sandbox/`（S0-03），根 `Dockerfile` 的 `COPY frontend/` 会显式失败；由 CI `images` job 在 S0 目录合并后执行 |
| 实际 apply | — | **未执行**（按任务要求只做 dry-run；真实替换在 GATE-S0 后按 §8/§5 执行，结果见 §12） |

## 12. 验证记录（GATE-S0，2026-12-28）

> 脱敏声明：本节只记录资源名称、键名、commit SHA、run id 与 HTTP 结果，**不含任何 Secret 值、连接串明文或 kubeconfig**。

### 12.1 输入与 CI

| 项 | 值 |
|---|---|
| 部署对象 | `main` SHA `23bab5c4effe15fa517c4a669fe2a461ecad9db5`（合并 `gate-s0-deploy` 修复：`3c67708` CI 预热缓存、`836e3c5` sandbox Dockerfile `/tmp/build`） |
| 前置修复 | main CI run `52177047113` 因 sandbox 离线 npm 缓存未预热失败；分支验证 run `52177856747` 定位 sandbox 镜像构建时 `TMPDIR=/tmp/build` 不存在，随后修复并在分支 run `52178182294` 四个 job 全绿 |
| main CI run | [`52179049126`](https://github.com/AlfredChaos/super-atoms/actions/runs/52179049126)（`push`，2026-12-27T22:09:55Z → 22:16:17Z，结论 **success**） |
| Job 结果 | `backend` ✓（22:10:04→22:10:47Z，43s）；`frontend` ✓（22:10:03→22:10:23Z，20s）；`sandbox` ✓（22:10:04→22:13:32Z，3m28s）；`images` ✓（22:13:38→22:16:16Z，2m38s） |
| 镜像 | `ghcr.io/alfredchaos/super-atoms-web:23bab5c4effe15fa517c4a669fe2a461ecad9db5`（约 99.9 MB）、`ghcr.io/alfredchaos/super-atoms-sandbox:23bab5c4effe15fa517c4a669fe2a461ecad9db5`（约 399 MB）；两包 visibility=public，匿名 manifest 拉取 HTTP 200 |

### 12.2 SRE 配置（只记名称）

- 角色 `super_atoms`、数据库 `super_atoms`、扩展 `pgcrypto` / `uuid-ossp` / `vector`：在 `infra/postgres-0` 创建（幂等，密码由集群侧随机生成且未记录）。
- Secret `super-atoms/db-credentials`：键 `DATABASE_URL`（连通性用临时 Pod 读取 Secret 验证 `SELECT current_user, current_database()` = `super_atoms|super_atoms`）。
- Secret `super-atoms/llm-credentials`：键 `SYSTEM_LLM_API_KEY`（值来自 `DEEPSEEK_OFFICE_KEY`，仅通过 stdin 管道写入，不回显/不落盘）。
- Secret `super-atoms/cloudflare-origin-tls` 保留并挂载到新 Ingress。
- 两 Secret 均先于迁移/部署创建，未将 `infra/postgres-credentials` 挂给业务 Pod。

### 12.3 迁移 Job（可重入）

| 执行 | 时间（UTC） | 结果 |
|---|---|---|
| 第 1 次 | 2026-12-27T22:22:05Z | `alembic: head; procrastinate: installed`（升级 ` -> 0000_baseline`） |
| 第 2 次（删除 `job/migrate` 后重跑） | 2026-12-27T22:22:17Z | `alembic: head; procrastinate: already-present`；库中 `alembic_version=0000_baseline`、`procrastinate_jobs` 表存在 |

Job 镜像与 web 相同；日志无连接串或密钥。

### 12.4 部署与清理（2026-12-27T22:22Z–22:24Z UTC）

| 步骤 | 结果 |
|---|---|
| apply 业务资源（namespace/configmap/pvc/web/worker/sandbox/networkpolicy） | `web`、`worker`、`builder-sandbox` 各 1 副本 RollingUpdate 完成并 Ready；`pvc/data` Bound 5Gi (`local-path`)；镜像 tag 均为 `23bab5c4…` |
| 部署前检查 | `web` 内部 `/health/ready` 200（`database=ok,migrations=ok,asset_store=ok,system_provider=not_implemented`）；sandbox 容器内 `/healthz` 200（`chromium=ok`）；worker→sandbox Service `/healthz` 200；worker `DATA_DIR=/data`；worker 日志无启动错误 |
| 清理 T0-04 `hello-*` | 删除 `ingress/hello-web`、`deployment/hello-web`、`deployment/hello-worker-sim`、`service/hello-web`、`configmap/hello-web-conf`、`pvc/hello-data`；保留 namespace 与 `cloudflare-origin-tls` |
| apply 新 Ingress `super-atoms` | 成功（无 nginx admission 冲突）；host `super-atoms.alfred-develop.online` + `*.alfred-develop.online`，TLS `cloudflare-origin-tls` |
| 最终状态 | `pod/web`、`pod/worker`、`pod/builder-sandbox` Running 1/1；`job/migrate` Completed 1/1；`deploy/web`、`deploy/worker`、`deploy/builder-sandbox` 1/1 Ready；仅有 `service/web` 与 `service/builder-sandbox` |

### 12.5 线上冒烟（2026-12-27T22:24Z UTC）

| 检查 | 命令（Base `https://super-atoms.alfred-develop.online`） | 结果 |
|---|---|---|
| 存活探针 | `curl -fsS -w '%{http_code}' $BASE/health/live` | **200**，`{"status":"alive","service":"super-atoms"}`（`application/json`） |
| 就绪探针 | `curl -fsS -w '%{http_code}' $BASE/health/ready` | **200**，`{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"not_implemented","asset_store":"ok"}}` |
| 前端首页 | `curl -fsS $BASE/` | **200** `text/html; charset=utf-8`，514 B，包含 `<div id="root">` |
| 前端资源 | 抽取 `/assets/index-Do1fhTsi.js` 后请求 | **200** `text/javascript; charset=utf-8`，402239 B |
| API 错误信封 | `curl -sS -w '%{http_code}' $BASE/api/nope` | **404** `application/json`，`{"error":{"code":"not_found","message":"Not Found"},"request_id":"…"}`（不返回 index.html） |
| 通配子域 | `curl https://hello.alfred-develop.online/` 与 `https://pv-test.alfred-develop.online/health/live` | 均 **200**（由新 Ingress 通配规则落到 `web`） |
| 安全头/边缘 | 响应头 | `server: cloudflare`、`strict-transport-security`（Cloudflare 边缘） |

非阻塞观察：web 日志在每次响应后有一条 uvicorn access logger 的 `--- Logging error ---`（`SecretRedactionFilter` 把 `record.args` 置 `None`，`uvicorn.logging.AccessFormatter` 解包失败），请求与探针仍正常返回 200、结构化 JSON 访问日志正常输出；归 S1 日志修复，不作为 GATE-S0 阻塞。

### 12.6 回滚参考

- 业务回滚：`kubectl -n super-atoms rollout undo deploy/web deploy/worker deploy/builder-sandbox`，或以已知良好 SHA `kubectl set image`（见 §9）；当前良好基线为 `a92b532`，上一版为 `23bab5c`（见 §12.7）。
- 回到 T0-04 `hello-*`：用 bangkok `/tmp/t0-04-hello-backup.yaml` 重新 apply，并先删除 Ingress `super-atoms` 释放 host；`hello-data` PVC 内容已随删除丢弃（原为 T0-04 演示数据）。
- 数据库：迁移只前进；本次仅 `0000_baseline` 空迁移 + Procrastinate schema，无破坏性变更。
- 仍待 SRE：§7 的 #6 PostgreSQL 定时备份、#7 `DATA_DIR` 备份策略、#8 资源配额、#10 NodePort 防火墙。

### 12.7 滚动更新（2026-12-28；`main@a92b532`，B-2/S-2 上线）

| 项 | 值 |
|---|---|
| 部署对象 | `main` SHA `a92b532f9f86c0b60ba104b45af56358e1bed55c`（合并 `56fa21f` deploy.md 记录 + `2821f67` fix-s0-sandbox-cache：B-2 warm-cache 预热 packuments、S-2 烘焙资产扩展名/MIME 白名单） |
| main CI run | [`52180996537`](https://github.com/AlfredChaos/super-atoms/actions/runs/52180996537)（`push`，2026-12-27T22:26:08Z → 22:30:56Z，结论 **success**） |
| Job 结果 | `backend` ✓（22:26:14→22:26:53Z，39s）；`frontend` ✓（22:26:26→22:26:49Z，23s）；`sandbox` ✓（22:26:15→22:28:52Z，2m37s）；`images` ✓（22:29:10→22:30:56Z，1m46s） |
| 镜像 | `ghcr.io/alfredchaos/super-atoms-web:a92b532f9f86c0b60ba104b45af56358e1bed55c`、`ghcr.io/alfredchaos/super-atoms-sandbox:a92b532f9f86c0b60ba104b45af56358e1bed55c`；两包 public，匿名 manifest 拉取 HTTP 200 |
| 变更范围 | `app/`、`deploy/`、`alembic/`、`.github/`、根 `Dockerfile` 相对 `23bab5c` 无改动 → **无需迁移**（schema 仍为 `0000_baseline` + Procrastinate）；只做滚动更新 |
| Rollout（22:31Z） | 用新 SHA 渲染 `deploy/k8s/{web,worker,sandbox}.yaml` 并 `kubectl apply`；`rollout status` 三个 Deployment 全部成功，旧 Pod 正常终止；`web-b6d99d8d9-h9vd6`、`worker-7fbd68dc5f-9rgt4`、`builder-sandbox-6b8746976d-bz728` 均 Running 1/1（镜像 tag `a92b532…`） |
| 内部检查 | `web` `/health/ready` 200（`database=ok,migrations=ok,asset_store=ok,system_provider=not_implemented`）；`builder-sandbox` 容器内 `/healthz` 200（`chromium=ok`）；`worker`→sandbox Service `/healthz` 200；worker 日志正常启动（`worker_id=2`，无错误） |
| 线上冒烟（22:32Z） | `/health/live` 200 `{"status":"alive","service":"super-atoms"}`；`/health/ready` 200 `{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"not_implemented","asset_store":"ok"}}`；`/` 200 `text/html` 514 B 含 `<div id="root">`；`/assets/index-Do1fhTsi.js` 200 `text/javascript` 402239 B；`/api/nope` 404 `application/json` 错误信封 |
| B-2 上线验证（容器内） | 在 `builder-sandbox` Pod 内用 `/opt/npm-cache` 执行无锁 `npm install --offline --package-lock=false`（白名单 warm fixture）→ 成功（packuments 已进镜像缓存） |
| S-2 上线验证（容器内） | 调用 `/app/lib/validate.js` 的 `validateRequest`：合法 PNG 资产通过；`public/assets/x.html` + `text/html` 返回 HTTP 400 `bad_request`（`assets[0].path has an extension that is not allowed for binary assets: ".html"`） |

### 12.8 GATE-S1 部署（`main@b588728`，2026-12-28）

> 脱敏声明：只记录资源名、commit SHA、run id、镜像 digest 与 HTTP 结果；**不含**任何 Secret 值、Cookie/token、连接串或 API key。全程未触发 LLM 调用、未修改 Secret。

| 项 | 值 |
|---|---|
| 部署对象 | `main` SHA `b588728affa40e79bc18195d6af3b852f55dfc12`（合并 `s1-09-version-apis`） |
| 前置 push CI | [`52199079834`](https://github.com/AlfredChaos/super-atoms/actions/runs/52199079834)（`push`，2026-12-28T01:00:58Z → 01:05:13Z，结论 **success**；backend/frontend/sandbox ✓，`images` 按设计 skipped） |
| 按需发布 run | [`52199645836`](https://github.com/AlfredChaos/super-atoms/actions/runs/52199645836)（`workflow_dispatch`，`publish_images=true`，`ref=main`；2026-12-28T01:05:35Z → 01:12:01Z，结论 **success**） |
| Job 结果 | `frontend` ✓（01:05:42→01:06:07Z）；`sandbox` ✓（01:05:44→01:07:30Z）；`backend` ✓（01:05:43→01:09:49Z）；`images` ✓（01:09:55→01:12:00Z） |
| 镜像（OCI index digest） | `ghcr.io/alfredchaos/super-atoms-web:b588728affa40e79bc18195d6af3b852f55dfc12` → `sha256:1f7baab3105645136ed07e83ea448ee40f548967a515673c58991cc0a5dc65f1`；`ghcr.io/alfredchaos/super-atoms-sandbox:b588728affa40e79bc18195d6af3b852f55dfc12` → `sha256:3a4e9f4f5b8946c83cb5805dff2fd7dd2bdc9633318339c84652d767bdfdb1c1`；两包匿名 manifest 拉取均 **HTTP 200** |
| 部署前数据库备份 | bangkok `~/backups/super-atoms-pre-gate-s1-20261228T010650Z.dump`（`pg_dump -Fc -d super_atoms`，45,539 B，`sha256:8dd361e364459d7f4e75f8f2faf96afff90c4587f9c7d185741b5ca53c8142fd`，权限 600） |
| 迁移 Job | 先 `delete job migrate` 并用 `b588728` 镜像重建；`job/migrate` **Complete 1/1**（11s）；日志：`Running upgrade 0000_baseline -> 0001_p0_schema` → `Running upgrade 0001_p0_schema -> 0002_idempotency_keys` → `alembic: head; procrastinate: already-present` |
| 迁移后 schema 核对 | `alembic_version=0002_idempotency_keys`；`idempotency_keys`、`provider_configs`、`owners`、`projects`、`conversations`、`messages`、`cards`、`requests`、`owner_skills`、`project_events`、`versions`、`policies`、`procrastinate_jobs` 均存在；`provider_configs` 有 `scope=system, kind=llm, adapter=deepseek, default_model=deepseek-chat, is_default=true, enabled=true` 一条（仅查 schema/配置键，不读业务数据值） |
| 清单变更 | 相对 `a92b532`，`deploy/k8s/` 无改动（ConfigMap `web-config` 与 Ingress 等 apply 均 `unchanged`，仅 deployment 镜像 tag 更新为 `b588728`）；未修改任何 Secret |
| Rollout | `kubectl apply` 渲染后的清单；`rollout status deploy/web deploy/worker deploy/builder-sandbox --timeout=300s` 全部成功（约 30s，`web`/`builder-sandbox` 有旧 Pod 终止等待） |
| 最终 Pod（01:13:25Z） | `web-7fc9d47f77-wqxp2`、`worker-594bd674f9-sjkck`、`builder-sandbox-5cc8f64b96-tmbsw` 均 **Running 1/1、RESTARTS 0**，镜像 tag 均为 `b588728…`；`migrate-z8jm6` Completed（Job `migrate` 保留记录，`ttlSecondsAfterFinished: 86400` 到期自动清理） |
| `/health/live` | **200** `{"status":"alive","service":"super-atoms"}` |
| `/health/ready` | **200** `{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"ok","asset_store":"ok"},"system_default":{"provider_id":"<uuid>","adapter":"deepseek","default_model":"deepseek-chat"}}`（`system_default.provider_id` 为内部 UUID，此处脱敏不展开；Pod 内直连同样 200） |
| 前端与静态 | `/` **200** `text/html` 601 B（`<title>Super Atoms</title>`、`<div id="root">`、入口 `/assets/index-EO83Z-ne.js`）；`/assets/index-EO83Z-ne.js` **200** `text/javascript` 375,309 B；`/skills` **200** SPA HTML；`/skills/foo` **404** `application/json` `{"error":{"code":"not_found",...}}` |
| API 错误信封 | `/api/nope` **404** `application/json` `{"error":{"code":"not_found","message":"Not Found"},"request_id":"…"}` |
| 匿名会话 | `POST /api/session/bootstrap`（带 `Origin`）**200** `owner_created=true, authenticated=true, system_provider_ok=true`，默认项目 `key=SA, name=未命名项目, is_default=true, default_branch=main, status=in_progress, priority=P1`；响应头 `Set-Cookie: sa_owner=<脱敏>; HttpOnly; Secure; SameSite=Lax; Path=/`（无 `Domain`）；`GET /api/session` **200** `authenticated=true, project_count=1` |
| 带 Cookie API | `GET /api/projects` **200** `application/json`（1 个默认项目，`is_default=true`）；`GET /api/home` **200**（`default_project.key=SA, needs_you_count=0, suggestions=[todo-app,booking-site,landing-page]`）；未带 Cookie `GET /api/projects` **401** `unauthenticated` |
| App Host 路由 | `Host: pv-nonexistent.alfred-develop.online` → **404** `application/json` `{"error":{"code":"app_not_found","message":"App not found"},...}`（经 Cloudflare 边缘及直连源站 `--resolve …:443:<node IP>` 结果一致）；`https://unknown.alfred-develop.online/` 与 `Host: unknown.example.com` → 前者 **404** `app_not_found`，后者被 Cloudflare 边缘拒绝 **403**（未到达 origin） |
| 沙箱内部 | `kubectl exec deploy/builder-sandbox` 内 `/healthz` **200** `{"status":"ok","runtime":"node","chromium":"ok"}`；`worker` Pod 经 Service `builder-sandbox:8080/healthz` **200** 同样内容 |
| 日志 | `worker` tail=50 共 4 行（`worker_id=3`，无 traceback）；`web` tail=200 仍有已知非阻塞 `--- Logging error ---` / `Arguments: None`（2 处，uvicorn access logger 与 `SecretRedactionFilter` 兼容问题，响应正常 200，沿用 §12.5 登记，未在本次部署修复） |
| 已知 SRE 待办 | 沿用 §7：PG 定时 `pg_dump` CronJob（#6）、`DATA_DIR` 备份与清理策略（#7）、ResourceQuota/LimitRange（#8）、NodePort `31522` 防火墙（#10）均仍待办；本次新增一次性备份文件在 bangkok `~/backups/`，建议纳入定期备份轮转 |
| 回滚 | 上一已知良好 SHA `a92b532f9f86c0b60ba104b45af56358e1bed55c`（§12.7）；数据库已前进到 `0002_idempotency_keys`，按 §9 只前进不回退，镜像回滚兼容 0002 schema；数据备份见上表 |

## 13. GATE-W2 部署记录（2026-12-28）

> 脱敏声明：只记录资源名、commit SHA、run id、镜像 digest、备份路径/大小/摘要与 HTTP 结果；**不含**任何 Secret 值、Cookie/token、连接串或 API key。全程未修改 Secret、未触发真实 LLM/Composio 调用。

### 13.1 输入与 CI

| 项 | 值 |
|---|---|
| 部署对象 | `main` SHA `1f1dbffdc36ff65fccd8d0dd8b12223947cfd230`（合并 `w2-f3-config-pages`；W2 后端 6 切片 + 前端 5 切片已合入 main） |
| main push CI | [`52213761830`](https://github.com/AlfredChaos/super-atoms/actions/runs/52213761830)（`push`，2026-12-28T03:01:45Z → 03:07:38Z，结论 **success**；`backend` ✓、`frontend` ✓、`sandbox` ✓，`images` 按设计 skipped） |
| 按需发布 run | [`52214532961`](https://github.com/AlfredChaos/super-atoms/actions/runs/52214532961)（`workflow_dispatch`，`publish_images=true`，`ref=main`；2026-12-28T03:08:00Z → 03:17:30Z，结论 **success**） |
| Job 结果 | `frontend` ✓、`sandbox` ✓、`backend` ✓、`images` ✓（约 03:15Z 开始构建，03:17:30Z 完成） |
| 镜像（OCI index digest） | `ghcr.io/alfredchaos/super-atoms-web:1f1dbffdc36ff65fccd8d0dd8b12223947cfd230` → `sha256:2551abf161ce616907f23c33c0d3d3c505dc5d5001210cc0c9e113e9c26526a7`；`ghcr.io/alfredchaos/super-atoms-sandbox:1f1dbffdc36ff65fccd8d0dd8b12223947cfd230` → `sha256:23ce526ead20715c46bdde4950ae15c43406da47d08382a5b6e1ad4572bb55a9`；两包匿名 manifest 拉取均 **HTTP 200** |
| 相对上一版（`b588728`）清单差异 | `deploy/k8s/` 仅 `configmap.yaml`：`PUBLIC_WILDCARD_BASE` → `PUBLIC_APP_DOMAIN: alfred-develop.online`（注释同步）；`Dockerfile`、`alembic/`、CI workflow 无改动 |

### 13.2 备份、迁移与部署

| 项 | 结果 |
|---|---|
| 部署前数据库备份 | bangkok `~/backups/super-atoms-pre-gate-w2-20261228T030813Z.dump`（`pg_dump -Fc -d super_atoms`，**184,027 B**，`sha256:28f7fb81f7b1e4b547e41dbc56074246a7c23f76c77e8ef7eaa9fe18654c5b53`，权限 600）；备份前 `alembic_version=0002_idempotency_keys` |
| 迁移 Job | 先 `delete job migrate` 并用 `1f1dbff` 镜像重建；`job/migrate` **Complete 1/1**（24s）；日志 `alembic: head; procrastinate: already-present`；W2 未新增 Alembic 版本（`alembic/versions/` 仍为 `0000`–`0002`），迁移后 `alembic_version=0002_idempotency_keys`（无 schema 变更） |
| apply 清单 | 用 `kubectl kustomize deploy/k8s` 输出经 `sed s/__IMAGE_TAG__/1f1dbff…/` 替换后 apply：`configmap/web-config configured`、`deployment/apps/{web,worker,builder-sandbox} configured`（镜像 tag 全部为 `1f1dbff…`）；`namespace`/`service`/`pvc`/`ingress`/`networkpolicy`（deny-all 报告 configured）其余无实质变化 |
| Rollout | `rollout status deploy/web deploy/worker deploy/builder-sandbox --timeout=300s` 全部成功（约 30s，含旧 Pod 终止等待） |
| 最终 Pod（2026-12-28T03:20Z） | `web-7946dcb7c-8fn5g`、`worker-88c76d59-mx6wp`、`builder-sandbox-959df7c44-h977f` 均 **Running 1/1、RESTARTS 0**，镜像 tag `1f1dbff…`；`migrate-lhxth` Completed；三个 Deployment 均 1/1 Ready；`ingress/super-atoms` 保持 `super-atoms.alfred-develop.online,*.alfred-develop.online` |
| 沙箱内部 | `builder-sandbox` 容器内 `/healthz` **200** `{"status":"ok","runtime":"node","chromium":"ok"}`；`worker` Pod 经 Service `builder-sandbox:8080/healthz` **200** 同样内容 |

### 13.3 线上冒烟（只读，无 LLM）

| 检查 | 结果 |
|---|---|
| `/health/live` | **200** `{"status":"alive","service":"super-atoms"}` |
| `/health/ready` | **200** `{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"ok","asset_store":"ok"},"system_default":{"adapter":"deepseek","default_model":"deepseek-chat",...}}` |
| `/` 与 `/skills` | 均 **200** `text/html` 601 B（`<title>Super Atoms</title>`、`<div id="root">`、入口 `/assets/index-Cs-LCsIV.js`）；`/assets/index-Cs-LCsIV.js` **200** `text/javascript` 387,828 B；`/favicon.svg` **200** |
| `/skills/foo`、`/api/nope` | 均 **404** `application/json` 错误信封 `{"error":{"code":"not_found","message":"Not Found"},"request_id":"…"}` |
| 未登录 `/api/projects` | **401** `application/json` `{"error":{"code":"unauthenticated","message":"Authentication required"},...}` |
| 匿名 bootstrap | `POST /api/session/bootstrap` **200** `owner_created=true, authenticated=true, system_provider_ok=true`，默认项目 `key=SA, is_default=true`；响应头 `Set-Cookie: sa_owner=<脱敏>; HttpOnly; Secure; SameSite=Lax; Path=/`（无 `Domain`） |
| 带 Cookie 基础 API | `/api/session` **200**（`authenticated=true, project_count=1, system_provider_ok=true`）；`/api/projects` **200**；`/api/home` **200** |
| 应用域 unknown host | `https://pv-nonexistent-w2.alfred-develop.online/api/nope` → **404** `application/json` `{"error":{"code":"app_not_found","message":"App not found"},...}` |
| W2 只读 API（带 Cookie） | `/api/eval/suites` **200**（5 个 suite）、`/api/eval/runs` **200**（`items=[]`）、`/api/eval/summary` **200**、`/api/skills/catalog` **200**、`/api/skills/installed` **200**、`/api/connectors/toolkits` **200**、`/api/connectors/accounts` **200**、`/api/settings/llm` **200**、`/api/providers` **200**、`/api/providers/secret-refs` **200**、`/api/projects/{id}/agents` **200**（Milo/Nova/Pip/Scout）、`/api/agents/{id}` **200**、`/api/agents/{id}/tool-grants` **200**、`/api/projects/{id}/schedules`、`/memory`、`/issues`、`/canvas`、`/versions`、`/tickets`、`/needs-you` 均 **200** |
| Web 日志 | 无 Traceback、无 ERROR（本次未再出现 §12.5 的 uvicorn access logger `Logging error`） |
| Worker 日志 | **存在 Traceback（阻塞项，见 §13.4）**：`schedule_scan_periodic` 每分钟以 `Error` 结束，共 3 次（`schedule_scan_periodic[1]/[4]/[6]`），其余 `watchdog_tick_periodic` / `dispatch_outbox_periodic` 均 `Success` |

### 13.4 遗留问题（需后续业务修复，本次部署未改代码）

- **W2 worker 缺陷：`schedule_scan_periodic` 日志写入触发 `KeyError: "Attempt to overwrite 'created' in LogRecord"`**。
  - 现象：worker 每分钟执行 `schedule_scan_periodic` 时抛出 traceback（`app/worker/always_on.py:118` → `schedule_scan` 的 `logger.info(..., extra={..., **outcome})`），Procrastinate 记该 job 为 `Error`；`watchdog_tick_periodic`、`dispatch_outbox_periodic` 正常 `Success`。
  - 根因：`schedule_scan_once()` 返回 `{"created": len(event_ids), "event_ids": [...]}`（`app/worker/always_on.py:35`），该 `created` 键被展开进 `logging` 的 `extra`，与 `LogRecord` 保留属性 `created` 冲突。
  - 影响：`schedule_scan_once()` 在写日志前已执行（到期 schedule 的事件扫描逻辑本身会跑完），但任务状态每分钟记为失败并持续输出 traceback；日志告警/任务成功率被污染，属于必须修复的 W2 缺陷。
  - 修复方向（未在本次部署执行，遵守「不改业务代码」）：重命名 `schedule_scan_once` 返回键（如 `created_count`），或不要把 `outcome` 直接展开到 `extra`；修复后需重新按需发布镜像并滚动更新 worker。
  - 该问题不阻塞 HTTP 健康与只读 API（均通过），但 **不满足"worker 日志无 traceback"冒烟项**，需 coordinator 安排 W2 修复与复验。
- **已知非阻塞**：§7 SRE 待办（PG 定时备份 #6、`DATA_DIR` 备份策略 #7、资源配额 #8、NodePort 防火墙 #10）仍待办；本次一次性备份在 bangkok `~/backups/`，建议纳入轮转。
- **回滚参考**：上一已知良好 SHA `b588728affa40e79bc18195d6af3b852f55dfc12`（§12.8）；本次无 schema 变更（仍 `0002_idempotency_keys`），镜像回滚即可；备份见 §13.2。

### 13.5 修复后部署（#39 修复 + 复验，2026-12-28）

> 脱敏声明：同 §13；不含任何 Secret 值、Cookie/token、连接串或 API key。未修改 Secret、未触发真实 LLM/Composio 调用。

| 项 | 值 |
|---|---|
| 部署对象 | `main` SHA `3d9324b728bb396bb59af57e0500cdc6379438bd`（在 `c3d769e` 之上仅追加 gate-w2-verify 文档/证据：`a650c51`）。`c3d769e` 已合入 #39 修复（`a41ba41`：`app/worker/always_on.py` 通过 `_log_extra` 把冲突键 `created` 映射为 `created_count`，并新增 `tests/test_w2_03_always_on_logging.py`）及 §13 文档；`c3d769e..3d9324b` 无代码/manifest 变更，`1f1dbff..3d9324b` 唯一运行时代码差异为 `app/worker/always_on.py`（+50/-5） |
| push CI | `c3d769e` 的 push run `52216891243` 被随后合入的 `3d9324b` push 按并发组取消（`cancelled`，03:32:55Z）；`3d9324b` push run [`52217613060`](https://github.com/AlfredChaos/super-atoms/actions/runs/52217613060)（2026-12-28T03:32:33Z → 03:38:45Z）结论 **success**：`backend` ✓、`frontend` ✓、`sandbox` ✓，`images` skipped |
| 按需发布 run | [`52218395334`](https://github.com/AlfredChaos/super-atoms/actions/runs/52218395334)（`workflow_dispatch`，`publish_images=true`，`ref=main`；2026-12-28T03:38:56Z → 03:47:33Z，结论 **success**）：`backend` ✓、`frontend` ✓、`sandbox` ✓、`images` ✓ |
| 镜像（OCI index digest） | `ghcr.io/alfredchaos/super-atoms-web:3d9324b728bb396bb59af57e0500cdc6379438bd` → `sha256:ff2afe7d8b56222e3f363d642018a484b5a8529e0359fa6fb7d5e5609119492b`；`ghcr.io/alfredchaos/super-atoms-sandbox:3d9324b728bb396bb59af57e0500cdc6379438bd` → `sha256:d6a1d94cfdd9d6e6f9e5e96886ff9dc25a0bce45b2f47b1984879e78bc5b5b73`；两包匿名 manifest 拉取均 **HTTP 200** |
| 清单差异 | `deploy/k8s/`、`Dockerfile`、`alembic/`、`.github/` 相对 `1f1dbff` 无改动（`configmap/web-config` apply 为 `unchanged`，仅三个 Deployment 镜像 tag 更新为 `3d9324b…`） |
| 部署前数据库备份 | bangkok `~/backups/super-atoms-pre-gate-w2-c3d769e-20261228T032747Z.dump`（`pg_dump -Fc -d super_atoms`，**186,066 B**，`sha256:818c1f106e1e9bf637375084be02f2fa12c41ffee6f81bbdc316c7599b7802b6`，权限 600）；备份前 `alembic_version=0002_idempotency_keys` |
| 迁移 Job | 删除旧 Job 后用 `3d9324b` 镜像重建；`job/migrate` **Complete 1/1**（11s）；日志 `alembic: head; procrastinate: already-present`；无新迁移，`alembic_version=0002_idempotency_keys` |
| Rollout（03:48:11Z–03:48:42Z） | apply 渲染后的完整清单，`rollout status deploy/web deploy/worker deploy/builder-sandbox --timeout=300s` 全部成功；Pod：`web-7fbcb78697-pfg7k`、`worker-688959f795-k8rfz`、`builder-sandbox-9c66d6f78-wlkwq` 均 **Running 1/1、RESTARTS 0**，镜像 tag `3d9324b…`；`migrate-gjqds` Completed；`deployment` 均 1/1 Ready |
| 线上冒烟（03:49Z，只读） | `/health/live` **200**；`/health/ready` **200**（`database/migrations/system_provider/asset_store` 全 `ok`）；`/`、`/skills` **200** HTML 601 B（入口 `/assets/index-Cs-LCsIV.js`）；`/assets/index-Cs-LCsIV.js` **200** 387,828 B；`/skills/foo`、`/api/nope` **404** JSON；未登录 `/api/projects` **401** `unauthenticated`；bootstrap **200** 且 `Set-Cookie: sa_owner=<脱敏>; HttpOnly; Secure; SameSite=Lax; Path=/`；带 Cookie `/api/session`、`/api/projects`、`/api/home` **200**；unknown app host `pv-nonexistent-w2.alfred-develop.online` **404** `app_not_found`；W2 只读 API（eval suites/runs/summary、skills catalog/installed、connectors toolkits/accounts、settings/llm、providers/secret-refs、project agents/agent/tool-grants/schedules/memory/issues/canvas/versions/tickets/needs-you）全部 **200**；web 日志 0 Traceback/ERROR；worker→sandbox `/healthz` **200** `{"status":"ok","runtime":"node","chromium":"ok"}` |
| Worker 修复复验（worker 启动 `03:48:12Z`，观察至 `03:51:35Z`，≥2 分钟） | 全量 Pod 日志 34 行：`Traceback`=**0**、`KeyError`=**0**、`Attempt to overwrite`=**0**、`"level":"ERROR"`=**0**；`schedule_scan_periodic[70]`（03:49:01Z）、`[72]`（03:50:00Z）、`[75]`（03:51:00Z）均 `ended with status: Success`，日志含 `schedule_scan completed ... "created_count":0`（无 `created` 冲突）；`watchdog_tick_periodic`、`dispatch_outbox_periodic` 同步 `Success` |
| DB `procrastinate_jobs` 复核 | `schedule_scan_periodic` 最近行：id `75`/`72`/`70` 均 `succeeded`（`worker_id=5`，新 Pod）；历史旧镜像失败行 id `68`/`66`/`64`/`61`/`59` 等仍标 `failed`（保留记录，不再增长）。全表状态计数：`schedule_scan_periodic` succeeded 3 / failed 31（historical），`dispatch_outbox_periodic` succeeded 33，`watchdog_tick_periodic` succeeded 8；无新增 failed |
| §13.4 阻塞状态 | **已解除**：#39 修复上线并复验通过，worker 日志无 traceback、`schedule_scan_periodic` 任务为 `Success` |
| 回滚参考 | 上一版 `1f1dbffdc36ff65fccd8d0dd8b12223947cfd230`（含 §13.4 的 #39 缺陷）；本次无 schema 变更（仍 `0002_idempotency_keys`），镜像回滚即可；备份见上表。§7 SRE 待办（#6/#7/#8/#10）仍待办 |

## 14. W3-04 最终部署（2026-12-28）

> 脱敏声明：只记录资源名、commit SHA、run id、镜像 digest、备份路径/大小/摘要与 HTTP 结果；**不含**任何 Secret 值、Cookie/token、连接串或 API key。全程未修改 Secret、未调用真实 LLM/Composio。证据输出另存 `docs/implementation/evidence/final/w3-04-deploy-smoke.txt`，未满足/阻塞项见 `docs/implementation/evidence/final/w3-04-unmet.md`。

### 14.1 输入与镜像

| 项 | 值 |
|---|---|
| 部署对象 | `main` SHA `d5457c058c262441e1d2917d4a4bb718b91ef20b`（合并 `w3-02-ux-fixes`；含 W3-01 安全测试套件、W3-02 UX/响应式修复、W3-03 文档及此前 W2 全部修复） |
| main push CI | [`52223479940`](https://github.com/AlfredChaos/super-atoms/actions/runs/52223479940)（`push`，2026-12-28T04:20:58Z → 04:26:51Z，结论 **success**；`backend` ✓ 04:21:03→04:26:50Z、`frontend` ✓ 04:21:04→04:21:41Z、`sandbox` ✓ 04:21:05→04:22:49Z；`images` 按设计 skipped） |
| 按需发布 run | [`52224253987`](https://github.com/AlfredChaos/super-atoms/actions/runs/52224253987)（`workflow_dispatch`，`publish_images=true`，`ref=main`；2026-12-28T04:27:20Z → 04:35:26Z，结论 **success**；`frontend` ✓ 04:27:28→04:28:10Z、`sandbox` ✓ 04:27:28→04:29:18Z、`backend` ✓ 04:27:27→04:33:29Z、`images` ✓ 04:33:36→04:35:26Z） |
| 镜像（OCI index digest） | `ghcr.io/alfredchaos/super-atoms-web:d5457c058c262441e1d2917d4a4bb718b91ef20b` → `sha256:16d3edb581567f9fcc621c9049d9dd320c4c2d44b549c834ba43e75369f87bcc`；`ghcr.io/alfredchaos/super-atoms-sandbox:d5457c058c262441e1d2917d4a4bb718b91ef20b` → `sha256:26776f9a18d51d9d6bcea5cb80911c7aeec6933327d7e758f53e8756f7217cda`；两包匿名 manifest 拉取均 **HTTP 200** |
| 清单差异 | 相对 `3d9324b`：`deploy/k8s/`、`Dockerfile`、`alembic/`、`.github/` 无改动（ConfigMap/Services/PVC/Ingress/NetworkPolicy apply 仅 `deny-all` 报 `configured`、其余 `unchanged`，仅三个 Deployment 镜像 tag 更新为 `d5457c0…`）；未修改任何 Secret |

### 14.2 备份、迁移与部署

| 项 | 结果 |
|---|---|
| 部署前数据库备份 | bangkok `~/backups/super-atoms-pre-w3-04-20261228T042731Z.dump`（`pg_dump -Fc -d super_atoms`，**191,341 B**，`sha256:b903399c2d94bfeae84d49bd5f80fc6f717e3c932af87f5ab63d6cb30ecefef6`，权限 600）；备份前 `alembic_version=0002_idempotency_keys` |
| 迁移 Job | 先 `delete job migrate` 并用 `d5457c0` 镜像重建；`job/migrate` **Complete 1/1**（job `migrate-98cm9`，04:35:47Z 启动）；日志 `alembic: head; procrastinate: already-present`；无新 Alembic 版本，迁移后 `alembic_version=0002_idempotency_keys` |
| DB schema / provider 核对 | `alembic_version=0002_idempotency_keys`；`provider_configs` 保留 `scope=system, kind=llm, adapter=deepseek, default_model=deepseek-chat, is_default=true, enabled=true`（未改动） |
| Rollout | `kubectl apply` 渲染后的完整清单，`rollout status deploy/web deploy/worker deploy/builder-sandbox --timeout=300s` 全部成功（约 20s）；Pod：`web-6f5498887f-ltzxj`、`worker-65bd9b6d79-md7ml`、`builder-sandbox-f897db585-v227j` 均 **Running 1/1、RESTARTS 0**，镜像 tag `d5457c0…`，启动 `2026-12-28T04:36:04Z`；`migrate-98cm9` Completed；三个 Deployment 1/1 Ready |
| 沙箱内部 | `builder-sandbox` 容器内 `/healthz` **200** `{"status":"ok","runtime":"node","chromium":"ok"}`；`worker` Pod 经 Service `builder-sandbox:8080/healthz` **200** 同样内容；`worker` `DATA_DIR=/data` |

### 14.3 线上非 LLM 冒烟

| 检查 | 结果 |
|---|---|
| `/health/live` | **200** `{"status":"alive","service":"super-atoms"}` |
| `/health/ready` | **200** `{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"ok","asset_store":"ok"},"system_default":{"adapter":"deepseek","default_model":"deepseek-chat",...}}`（`system_provider` 当前值 **`ok`**，`system_default` 为系统默认 DeepSeek Provider；内部 `provider_id` 脱敏不展开） |
| `/`、`/skills`、静态资源 | 均 **200** `text/html` 601 B（`<title>Super Atoms</title>`、`<div id="root">`、入口 `/assets/index-nHXdp7Cn.js`）；该 JS **200** `text/javascript` 390,049 B |
| `/skills/foo`、`/api/nope` | 均 **404** `application/json` 错误信封 `{"error":{"code":"not_found",...}}` |
| 未登录 `/api/projects` | **401** `application/json` `{"error":{"code":"unauthenticated",...}}` |
| 新无痕/无 Cookie bootstrap | `POST /api/session/bootstrap` **200** `owner_created=true, authenticated=true, system_provider_ok=true`，默认项目 `key=SA, is_default=true`；`Set-Cookie: sa_owner=<脱敏>; HttpOnly; Secure; SameSite=Lax; Path=/`（无 `Domain`） |
| 带 Cookie 基础 API | `/api/session` **200**（`authenticated=true, project_count=1, system_provider_ok=true`）；`/api/projects` **200**（1 个默认项目）；`/api/home` **200**（`default_project=SA, needs_you_count=0, suggestions=3`） |
| 应用域 unknown host | `https://pv-nonexistent-w304.alfred-develop.online/` → **404** `application/json` `{"error":{"code":"app_not_found",...}}` |
| `pv-*` 与 `<slug>` 子域（seed 验证版本） | 用 `seed_precondition.py` 在测试项目写入 verified 版本 + dist artifact（**非 LLM 前置 seed，stand-in；Nova/Pip 未执行**）；`POST .../preview-link` → `preview_url=https://pv-f87c4a3f39241627.alfred-develop.online`：`/` **200** `text/html` 2038 B（CSP/nosniff/no-store、无 Set-Cookie），`/sdk.js` **200** `application/javascript`，atomsdb PUT/GET **200**（错误 namespace → **404** `namespace_host_mismatch`）。`POST .../publish {"slug":"w304-smoke-53015f"}` → `https://w304-smoke-53015f.alfred-develop.online`：`/` **200** `text/html` 2038 B（同上安全头），`/sdk.js`/`/assets/app.js` **200**，atomsdb PUT/GET/LIST **200** 且值持久化（`total=1`；DB `app_state` 查出对应行）；app Host 携 owner Cookie 访问 `/api/projects` **401** `unauthorized` 且无 Set-Cookie；app Host `/health/live` **404** |
| W2/W3 只读 API（新 owner 默认项目） | 全 **200**：`/api/eval/suites`（5 个 suite：triage-20/judge-12/build-5/concierge-8/connector-6）、`/api/eval/runs`（0）、`/api/eval/summary`（suites=5,gates=5,disagreements_open=0）、`/api/skills/catalog`（8 个，含 `atomsdb-client`）、`/api/skills/installed`、`/api/connectors/toolkits`（gmail/google_calendar/slack）、`/api/connectors/accounts`、`/api/settings/llm`、`/api/providers`（1 个 system default deepseek/deepseek-chat enabled）、`/api/providers/secret-refs`、`/api/projects/{id}/agents`（Milo/Nova/Pip/Scout）、`schedules`、`webhooks`、`memory`（4 文件）、`issues`、`canvas`（revision=1、共 4 节点、4 个 bot：milo/nova/pip/scout）、`versions`、`tickets`、`needs-you`、`decisions`、`inbox-events`、`outbox-messages`、`policy`、`overview`、`assets` |
| 新测试 owner 完整非 LLM 流程（创建 → 清理） | `POST /api/projects` **201**（key `P01`）；`POST .../issues` **201**（`P01-1`, `status=todo`, `assignee_type=none`，不触发 LLM/agent）；`PATCH /api/issues/{id}` **200**（title/priority 更新）；`GET` detail/list **200**。`POST .../schedules`（`30 8 * * *`, `enabled=false`）**201**；`POST /api/schedules/preview` **200**。`POST .../webhooks` **201**（`secret` 仅创建时返回 `whsec_*`；列表 `has_secret_field=false`；`rotate-secret` **200**）。资产：PNG 上传 **202** → poll **ready**，`/content` **200** `image/png` 70 B；`evil.svg`（`image/svg+xml`）**415** `unsupported_media_type`；SVG 伪装 `image/png` 同样 **415**；`DELETE /api/assets/{id}` **200**。清理：DELETE schedule/webhook/asset、disable preview-link、unpublish 均 **200**；unpublish 与禁用预览后子域均 **404** `app_not_found`；SQL 删除测试 `app_state` 行与测试 owner（级联）；复核残留 `owners/projects/issues/versions/artifacts/schedules/webhooks/assets/app_state/slug` 全为 **0**，移除 pod 内临时 seed 脚本与空 `/data/assets/<pid>` 目录，旧 Cookie 访问 `/api/session` **401** |
| Worker 日志（启动 04:36:07Z，观察至 04:39:51Z，≥3 分钟） | 41 行：`Traceback`=**0**、`ERROR`=**0**、`KeyError`=**0**；`schedule_scan_periodic[176]/[179]/[181]` 均 `ended with status: Success`（`created_count=0`）；`watchdog_tick_periodic`、`dispatch_outbox_periodic` 均 `Success` |
| DB `procrastinate_jobs` 复核 | `schedule_scan_periodic` succeeded n=51（max id 181）、failed n=31（max id 68，历史旧镜像记录，无新增 failed）；`dispatch_outbox_periodic` succeeded n=82（max id 182）；`watchdog_tick_periodic` succeeded n=17（max id 172） |
| Web 日志 | tail 248 行：`Traceback`=**0**、`ERROR`=**0**、`Logging error`=**0**（本次未再出现 §12.5 的 uvicorn access logger 问题） |

### 14.4 未决项与回滚

- **真实 LLM E2E 阻塞**（owner item 137）：issue #35 要求的「无痕浏览器首页 prompt → 生成 → 预览 → 发布 `<slug>` → atomsdb → 刷新仍在」依赖真实 LLM Provider 调用；本任务禁止调用真实 LLM、禁止改 Secret，**该验收项未通过（blocked by owner LLM 决策）**，未伪造。当前 Provider 配置就绪状态仅记录于 `/health/ready` 与 `/api/providers`（system default DeepSeek）；owner 决定后按 §3/§4.4/§5 切换/发布/复验。
- **未在线上执行**：系统默认 Provider 缺失时 `/health/ready` 503 的负向检查（需改线上配置/Secret，本次约束禁止）；离线测试与本地 verify skill 覆盖，线上状态 `[未验证]`。
- **已知限制**：§7 SRE 待办 #6 PG 定时备份、#7 `DATA_DIR` 备份/清理策略、#8 ResourceQuota/LimitRange、#10 NodePort `31522` 防火墙仍待办；本次一次性备份位于 bangkok `~/backups/`，建议纳入轮转。
- **回滚参考**：上一已知良好 SHA `3d9324b728bb396bb59af57e0500cdc6379438bd`（§13.5）；本次无 schema 变更（仍 `0002_idempotency_keys`），按 §9 镜像回滚即可（`kubectl -n super-atoms set image deploy/web web=ghcr.io/alfredchaos/super-atoms-web:3d9324b…`，worker/sandbox 同步替换并 `rollout status`）；备份见 §14.2。

## 15. W4 部署记录（2026-12-28）

> 脱敏声明：只记录资源名、commit SHA、run id、镜像 digest、备份路径/大小/摘要与 HTTP/UI 结果；**不含**任何 Secret 值、Cookie/token、连接串或 API key。全程未修改 Secret，未改业务代码；仅使用现有系统 Provider 做一次 `你好` 对话校验，未跑完整 Nova 生成。浏览器证据见 `docs/implementation/evidence/w4/deploy/`（`README.md`、`checks.json` 与 9 张截图）。

### 15.1 输入与镜像

| 项 | 值 |
|---|---|
| 部署对象 | `main` SHA `502c14da0ccb303faa92c8829ad3118837d23995`（合并 W4-1 Milo 回复/run_steps/32k 上限、W4-2 设置中心/折叠面板/项目对话树、W4-3 原型团队头像/隐藏准入卡/干净输入区、W4-4 watchdog 1800s + Nova 工具预算） |
| main push CI | [`52249781706`](https://github.com/AlfredChaos/super-atoms/actions/runs/52249781706)（`push`，2026-12-28T07:40:16Z 创建）：首轮 `backend` 失败于 `tests/test_w2_03_webhooks.py::test_webhook_inbound_signature_timestamp_size_dedupe_and_untrusted`（`future_ts=ts+301` 在请求耗时 >1s 后落入 300s 容差返回 202，属时间戳边界 flaky）；`gh run rerun 52249781706 --failed` 后 `backend` ✓（07:57:50→08:03:39Z），`frontend` ✓（07:40:46→07:41:24Z）、`sandbox` ✓（07:40:39→07:42:40Z），run 最终结论 **success**；`images` 按设计 skipped |
| 按需发布 run | [`52250804157`](https://github.com/AlfredChaos/super-atoms/actions/runs/52250804157)（`workflow_dispatch`，`publish_images=true`，`ref=main`；2026-12-28T07:47:29Z → 07:57:02Z，结论 **success**）：`frontend` ✓（07:47:36→07:48:09Z）、`sandbox` ✓（07:47:46→07:49:19Z）、`backend` ✓（07:47:38→07:55:03Z）、`images` ✓（07:55:08→07:57:02Z） |
| 镜像（OCI index digest） | `ghcr.io/alfredchaos/super-atoms-web:502c14da0ccb303faa92c8829ad3118837d23995` → `sha256:5c8fee571898a836bd2fd5c9ac895b4877cd693958382cf2ec729eedfb439dfc`；`ghcr.io/alfredchaos/super-atoms-sandbox:502c14da0ccb303faa92c8829ad3118837d23995` → `sha256:5aaedde60d464be1955301f10d42e2f02b95a749b76bf5214f5b73ee0a7c2615`；两包匿名 manifest 拉取均 **HTTP 200** |
| 相对上一部署（`1e9c696`）清单差异 | `deploy/k8s/configmap.yaml` 新增 `WATCHDOG_RUN_TIMEOUT_SECONDS: "1800"`（+3 行含注释）；`deploy/k8s/` 其余文件、`Dockerfile`、`alembic/`、`.github/` 无改动 → 无需新迁移；未修改任何 Secret |

### 15.2 备份、迁移与部署

| 项 | 结果 |
|---|---|
| 部署前数据库备份 | bangkok `~/backups/super-atoms-pre-w4-20261228T074808Z.dump`（`pg_dump -Fc -d super_atoms`，**947,139 B**，`sha256:1161107e01a7f9029c77d879572c983e0772b1ed8012055bac6be8d399df541e`，权限 600）；备份前 `alembic_version=0002_idempotency_keys` |
| 迁移 Job | 先 `delete job migrate` 并用 `502c14d…` 镜像重建；`job/migrate` **Complete 1/1**（pod `migrate-nr7lw`，07:58:13Z 启动，约 11s）；日志 `alembic: head; procrastinate: already-present`；迁移后 `alembic_version=0002_idempotency_keys`（无变化） |
| apply 清单 | 用 `kubectl kustomize deploy/k8s` 经 `sed s/__IMAGE_TAG__/502c14d…/` 渲染后 apply（07:58:24Z）：`configmap/web-config configured`、`deployment.apps/{web,worker,builder-sandbox} configured`、`networkpolicy/builder-sandbox-deny-all configured`、`namespace/service/pvc/job/ingress/allow-worker unchanged`；ConfigMap 生效值 `WATCHDOG_RUN_TIMEOUT_SECONDS=1800` |
| Rollout | `rollout status deploy/web deploy/worker deploy/builder-sandbox --timeout=300s` 全部成功（07:58:24Z → 07:58:43Z，约 19s，旧 Pod 正常终止） |
| 最终 Pod（07:59Z 后） | `web-68f47db7c-7sgpz`、`worker-5b48c96fd7-6xrpf`、`builder-sandbox-54d78875bb-vmg7d` 均 **Running 1/1、RESTARTS 0**，镜像 tag 均为 `502c14d…`；`migrate-nr7lw` Completed；三个 Deployment 1/1 Ready |
| worker 环境 | `kubectl exec deploy/worker`：`WATCHDOG_RUN_TIMEOUT_SECONDS=1800`、`DATA_DIR=/data` |
| 沙箱内部 | `builder-sandbox` 容器内 `/healthz` **200** `{"status":"ok","runtime":"node","chromium":"ok"}`；`worker` Pod 经 Service `builder-sandbox:8080/healthz` **200** |
| Worker 日志（启动 07:58:27Z，`worker_id=9`，观察至 08:03Z） | 全量 tail 中 `Traceback`=**0**、`"level":"ERROR"`=**0**；`schedule_scan_periodic[625]/[627]/[630]/[632]/[635]`、`watchdog_tick_periodic[628]`、`dispatch_outbox_periodic[626]/…` 均 `Success`；`process_inbox[634]`（`你好` 事件）**Success**（4.585s，`processed:ignore`） |
| DB `procrastinate_jobs` 复核 | `id >= 620` 的周期/收件任务全部 `succeeded`：`schedule_scan_periodic` 7、`dispatch_outbox_periodic` 8、`watchdog_tick_periodic` 1、`process_inbox` 1；无新增 failed |
| Web 日志（新 Pod） | `Traceback`=**0**、`"level":"ERROR"`=**0** |

### 15.3 线上非 LLM 冒烟

| 检查 | 结果 |
|---|---|
| `/health/live` | **200** `{"status":"alive","service":"super-atoms"}` |
| `/health/ready` | **200** `{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"ok","asset_store":"ok"},"system_default":{"adapter":"openai_like","default_model":"deepseek-v4.1-flash",...}}`（`provider_id` 为内部 UUID，此处脱敏不展开） |
| `/` | **200** `text/html; charset=utf-8` 601 B，入口 `/assets/index--18RepyS.js`（新前端 bundle） |

### 15.4 线上 UI 验证（Playwright，真实 HTTPS 站点）

用 Playwright 1.63.0 + Chromium headless，1440×900，全新 browser context 打开 `https://super-atoms.alfred-develop.online/`（自动 bootstrap owner），全程无 mock。完整断言与机器可读结果见 `docs/implementation/evidence/w4/deploy/README.md` 与 `checks.json`。

| 验收项 | 结果 |
|---|---|
| Console / page 错误 | `consoleErrors=[]`、`pageErrors=[]`、`failedRequests=[]`（均 0） |
| 左导航 | 无 `工作区` 分区（主导航 `首页/项目/定时/智能体/技能`）；折叠为 64px 图标轨、可展开，`sa.layout.sidebarCollapsed` 刷新后仍生效 |
| 设置中心 | owner 齿轮 → `/settings`，含 `控制台/评测/连接器` 三个 tab；`/console` 重定向到 `/settings/console`（截图 `06-settings-console.png`） |
| 项目分组与新建会话 | 项目分组可折叠/展开；点击 `新建会话` 后 URL 变为 `/projects/<id>?conversation=<uuid>`，新对话出现在导航分组（`03-project-expanded.png`） |
| 右侧工作区面板 | 有折叠/最大化按钮；折叠隐藏面板并显示 `展开侧栏`（`sa.layout.rightPaneState=collapsed`，`04-right-collapsed.png`）；最大化/还原正常（`data-state=maximized→open`，`还原工作区↔最大化工作区`）；左右 resize separator 的 aria 属性存在，键盘 resize 宽度 `232→248` / `540→556` |
| 概要右栏 | 无 `Needs you` 区块/徽标；连接状态下 header 无 `实时` 徽标；团队卡四徽标为原型裸 SVG（Milo `#f8a01c`、Nova `#1f7cf2`、Pip `#1fbf68`、Scout `#8b5cf6`，直接挂在 `a[data-testid=bot-*]` 下、无圆角容器） |
| 输入区 | footer 无顶部分隔线（`border-top-width: 0px`）；聊天区无 `排队`/`0/20`/`0/32000`；placeholder `继续和 Milo 说…`；textarea `maxLength=32000`（`08-composer.png`） |
| `你好` 对话（真实 LLM 单次） | 新会话发送 `你好`，收到 Milo bot 回复（`status=completed`，内容 `你好！我是 Milo，Super Atoms 的项目管家。有什么需要我帮忙安排或跟进的，随时告诉我。`；`07-hello-milo-reply.png`）；聊天区无 `Milo 准入决策`/`准入决策`/`当前策略没有匹配规则`，决策卡片数 0 |
| Decision 后台审计 | API `/api/projects/<id>/decisions` **200**，`count=1`（`outcome=ignore`, `mode=observe`, `model=deepseek-v4.1-flash`）；DB `decisions` 1 行、`messages` `user/completed` + `bot/milo/completed`，worker `process_inbox[634]` `Success` |
| 画布 | 画布 tab 不显示决策卡片/文案（`[data-testid=card-decision]=0`，`09-canvas-no-decision.png`） |

限制：新 owner 的默认项目初始对话数为 0，因此分组内「显示对话」为 `新建会话` 创建后的 `新会话` 节点；本次未执行完整 Nova 生成（单独 E2E）；未修改 Secret。

### 15.5 未决项与回滚

- **未发现线上代码阻塞缺陷**：W4 全部 UI 验证项与 `你好` Milo 回复/后台 Decision 审计通过；无 Secret 变更。
- **观察（非阻塞，需后续修复测试）**：`tests/test_w2_03_webhooks.py` 的未来时间戳用例 `future_ts=ts+301` 与 300s 容差只差 1s，在 CI 慢机上请求处理超过 1s 即误判为可接受（202），导致 push run 首轮 `backend` 失败；重跑通过。建议把该用例的边界留足余量（或改用可控时钟）。
- **已知限制**：§7 SRE 待办 #6 PG 定时备份、#7 `DATA_DIR` 备份/清理策略、#8 ResourceQuota/LimitRange、#10 NodePort `31522` 防火墙仍待办；本次一次性备份在 bangkok `~/backups/super-atoms-pre-w4-20261228T074808Z.dump`，建议纳入轮转。
- **回滚参考**：上一线上版本 SHA `1e9c696bb801f8baaac77ce195776a4430701d4a`（部署前集群正在运行的镜像）；本次无 schema 变更（仍 `0002_idempotency_keys`），按 §9 镜像回滚（`kubectl -n super-atoms set image deploy/web web=ghcr.io/alfredchaos/super-atoms-web:1e9c696…`，worker/sandbox 同步替换并 `rollout status`）；ConfigMap 的 `WATCHDOG_RUN_TIMEOUT_SECONDS` 为增量键，回滚镜像可保留或按 §9 回退；备份见 §15.2。

## 16. W4-FIX 部署记录（2026-12-28）

> 脱敏声明：只记录资源名、commit SHA、run id、镜像 digest、备份路径/大小/摘要与 HTTP/日志计数结果；**不含**任何 Secret 值、Cookie/token、连接串或 API key。全程未修改 Secret、未改 DB 业务数据、未调用真实 LLM；证据另存 `docs/implementation/evidence/w4/fix-deploy/smoke.txt`。

### 16.1 输入与镜像

| 项 | 值 |
|---|---|
| 部署对象 | `main` SHA `4580a4cb51b7d0eb324a92a4d240409e092866eb`（合并 `w4-fix-pipeline`：D1 Pip judge 重试/降级、D2 `run_steps` 身份、D3 终态步骤/UI 状态；相对上一线上 `502c14d` 仅业务代码与测试、文档改动） |
| main push CI | [`52259465822`](https://github.com/AlfredChaos/super-atoms/actions/runs/52259465822)（`push`，2026-12-28T08:45:31Z → 08:52:48Z，结论 **success**）：`backend` ✓（08:45:37→08:52:47Z）、`frontend` ✓（08:45:38→08:46:26Z）、`sandbox` ✓（08:45:53→08:47:37Z），`images` 按设计 skipped |
| 按需发布 run | [`52260605767`](https://github.com/AlfredChaos/super-atoms/actions/runs/52260605767)（`workflow_dispatch`，`publish_images=true`，`ref=main`；2026-12-28T08:53:06Z → 09:05:26Z，结论 **success**）：`frontend` ✓（08:53:13→08:53:50Z）、`sandbox` ✓（08:53:13→08:54:54Z）、`backend` ✓（08:53:13→09:02:59Z）、`images` ✓（09:03:07→09:05:25Z） |
| 镜像（OCI index digest） | `ghcr.io/alfredchaos/super-atoms-web:4580a4cb51b7d0eb324a92a4d240409e092866eb` → `sha256:1f2ea379783498d0b398dd0dc4aa99bfd64fdcab018072ab0fddccddff4ad8c0`；`ghcr.io/alfredchaos/super-atoms-sandbox:4580a4cb51b7d0eb324a92a4d240409e092866eb` → `sha256:7c39e8e14a4c9ec0997147319b2a68527a6e8c8c283754210b938cf202764347`；两包匿名 token 流程 manifest 拉取均 **HTTP 200**（无凭据直连为 401） |
| 清单差异 | 相对上一线上 `502c14d`：`deploy/k8s/`、`alembic/`、`.github/`、`Dockerfile` 无改动 → 无需新迁移；apply 时 `configmap/web-config unchanged`、`networkpolicy/builder-sandbox-deny-all configured`（其余网络策略/Namespace/Service/PVC/Ingress/Job 均 unchanged），仅三个 Deployment 镜像 tag 更新为 `4580a4c…`；未修改任何 Secret |

### 16.2 备份、迁移与部署

| 项 | 结果 |
|---|---|
| 部署前数据库备份 | bangkok `~/backups/super-atoms-pre-w4fix-20261228T085419Z.dump`（`pg_dump -Fc -d super_atoms`，**1,227,186 B**，`sha256:07855ef94740d1546193e7243a90bc6b436754beef27690cceed0cb5364a2836`，权限 600）；备份前 `alembic_version=0002_idempotency_keys` |
| 迁移 Job | 先 `delete job migrate` 再用 `4580a4c…` 镜像重建；`job/migrate` **Complete 1/1**（pod `migrate-t2qwz`，09:05:49Z 启动，11s）；日志 `alembic: head; procrastinate: already-present`；迁移后 `alembic_version=0002_idempotency_keys`（无 schema 变更） |
| apply 清单 | `kubectl kustomize deploy/k8s` 以 `4580a4c…` 替换 `__IMAGE_TAG__` 渲染后 apply（约 09:06:02Z）：`deployment.apps/{web,worker,builder-sandbox} configured`，其余资源 `unchanged`（deny-all 报 configured） |
| Rollout | `rollout status deploy/web deploy/worker deploy/builder-sandbox --timeout=300s` 全部成功；新 Pod 均于 2026-12-28T09:06:05Z 创建，旧 Pod 已全部终止；三个 Deployment 均 1/1 Ready |
| 最终 Pod（2026-12-28T09:10:29Z） | `web-84685d85c-mw6dd`、`worker-5cf79dfcc5-dg4tw`、`builder-sandbox-5485d7cc68-7c6f6` 均 **Running 1/1、RESTARTS 0、Starting 09:06:05Z**，镜像 tag 均为 `4580a4cb51b7d0eb324a92a4d240409e092866eb`；`migrate-t2qwz` Completed |
| worker 环境 | `WATCHDOG_RUN_TIMEOUT_SECONDS=1800`、`DATA_DIR=/data`；ConfigMap `web-config` 生效值 `WATCHDOG_RUN_TIMEOUT_SECONDS=1800` |
| 沙箱内部 | `builder-sandbox` 容器内 `/healthz` **200** `{"status":"ok","runtime":"node","chromium":"ok"}`；`worker` 经 Service `builder-sandbox:8080/healthz` **200** |

### 16.3 线上冒烟（只读，无 LLM）

| 检查 | 结果 |
|---|---|
| `/health/live` | **200** `{"status":"alive","service":"super-atoms"}` |
| `/health/ready` | **200** `{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"ok","asset_store":"ok"},"system_default":{"provider_id":"<脱敏>","adapter":"openai_like","default_model":"deepseek-v4.1-flash"}}`（`system_provider` **ok**） |
| 首页 `/` | **200** `text/html; charset=utf-8` 601 B，`<title>Super Atoms</title>`，入口 bundle `/assets/index-7FJjpGWQ.js` |
| Worker 日志（启动 09:06:07Z，`worker_id=10`，观察至 09:10:29Z，6 分钟窗口） | 51 行：`Traceback`=**0**、`KeyError`=**0**、`"level":"ERROR"`=**0**、`Attempt to overwrite`=**0**；`schedule_scan_periodic[780]/[782]/[784]/[786]`、`dispatch_outbox_periodic[781]/[783]/[785]/[788]`、`watchdog_tick_periodic[787]` 均 `Success` |
| DB `procrastinate_jobs`（只读复核） | id `780..788` 全部 `succeeded`（`worker_id=10`）；`id >= 779` 新增 `failed` = **0**；`alembic_version=0002_idempotency_keys` |
| Web 日志（新 Pod，6 分钟窗口） | 89 行：`Traceback`=**0**、`"level":"ERROR"`=**0**、`Logging error`=**0** |

### 16.4 未决项与回滚

- **本次无阻塞项**：CI/镜像/迁移/rollout/冒烟全部通过；未改 Secret，未触发真实 LLM，未改 DB 业务数据。
- **已知限制**：§7 SRE 待办 #6 PG 定时备份、#7 `DATA_DIR` 备份/清理策略、#8 ResourceQuota/LimitRange、#10 NodePort `31522` 防火墙仍待办；本次一次性备份在 bangkok `~/backups/super-atoms-pre-w4fix-20261228T085419Z.dump`，建议纳入轮转。
- **回滚参考**：上一线上版本 SHA `502c14da0ccb303faa92c8829ad3118837d23995`（部署前集群正在运行的镜像）；本次无 schema 变更（仍 `0002_idempotency_keys`），按 §9 镜像回滚（`kubectl -n super-atoms set image deploy/web web=ghcr.io/alfredchaos/super-atoms-web:502c14d…`，worker/sandbox 同步替换并 `rollout status`）；备份见 §16.2。

## 17. W4-FOLLOWUP 部署记录（2026-12-28）

> 脱敏声明：只记录资源名、commit SHA、run id、镜像 digest、备份路径/大小/摘要与 HTTP/日志计数结果；**不含**任何 Secret 值、Cookie/token、连接串或 API key。全程未修改 Secret、未改 DB 业务数据、未调用真实 LLM；证据另存 `docs/implementation/evidence/w4/followup-deploy/smoke.txt`。

### 17.1 输入与镜像

| 项 | 值 |
|---|---|
| 部署对象 | `main` SHA `741543e5d656e6f25979334db2d6bd5958d582b5`（合并 `w4-followup-activity`：活动卡片状态基于 run 终态，前端改动 #53） |
| main push CI | [`52268132258`](https://github.com/AlfredChaos/super-atoms/actions/runs/52268132258)（`push`，2026-12-28T09:39:52Z 创建，结论 **success**）：`backend` ✓（09:40:04→09:46:37Z）、`frontend` ✓（09:40:00→09:40:45Z）、`sandbox` ✓（09:40:09→09:41:43Z），`images` 按设计 skipped |
| 按需发布 run | [`52269245648`](https://github.com/AlfredChaos/super-atoms/actions/runs/52269245648)（`workflow_dispatch`，`publish_images=true`，`ref=main`；09:46:47Z → 09:55:48Z，结论 **success**）：`frontend` ✓（09:46:55→09:47:41Z）、`sandbox` ✓（09:47:05→09:48:54Z）、`backend` ✓（09:46:54→09:53:53Z）、`images` ✓（09:53:58→09:55:48Z） |
| 镜像（OCI index digest） | `ghcr.io/alfredchaos/super-atoms-web:741543e5d656e6f25979334db2d6bd5958d582b5` → `sha256:d386ed056cdf305f89aeabddbd271592d37cd9d7b34e87483aae27a5605a1735`；`ghcr.io/alfredchaos/super-atoms-sandbox:741543e5d656e6f25979334db2d6bd5958d582b5` → `sha256:af20d940c36014d6d7a13a9ca1942a05d66c08424646b98edfba6aab8f52b3ae`；两包匿名 token 流程 manifest 拉取均 **HTTP 200** |
| 清单差异 | 相对上一线上 `4580a4cb51b7d0eb324a92a4d240409e092866eb`：`deploy/k8s/`、`alembic/`、`.github/`、`Dockerfile` 无改动 → 无需新迁移；apply 时 `configmap/web-config`、Namespace/Service/PVC/Ingress、`builder-sandbox-allow-worker` 均 unchanged，三个 Deployment 镜像 tag 更新为 `741543e…`；未修改任何 Secret |

### 17.2 备份、迁移与部署

| 项 | 结果 |
|---|---|
| 部署前数据库备份 | bangkok `~/backups/super-atoms-pre-followup-20261228T094806Z.dump`（`pg_dump -Fc -d super_atoms`，**1,441,484 B**，`sha256:5a451ccff2cda93ee97b563362819c3a8ad3ee90d6918a33ffaa74e20a707e43`，权限 600）；备份前 `alembic_version=0002_idempotency_keys` |
| 迁移 Job | 先 `delete job migrate` 再用 `741543e…` 镜像重建；`job/migrate` **Complete 1/1**（pod `migrate-kfbxh`，09:56:22Z 前后日志），日志 `alembic: head; procrastinate: already-present`；迁移后 `alembic_version=0002_idempotency_keys`（无 schema 变更） |
| apply 清单 | `kubectl kustomize deploy/k8s` 以 `741543e…` 替换 `__IMAGE_TAG__` 渲染后 apply（约 09:56:10Z）：`deployment.apps/{web,worker,builder-sandbox} configured`、`networkpolicy/builder-sandbox-deny-all configured`、`job.batch/migrate created`，其余资源 unchanged |
| Rollout | `rollout status deploy/web deploy/worker deploy/builder-sandbox --timeout=300s` 全部成功；新 Pod 均于 2026-12-28T09:56:13Z 创建，旧 Pod 已全部终止；三个 Deployment 均 1/1 Ready |
| 最终 Pod（2026-12-28T09:59:53Z） | `web-757c466cd5-rrnw6`、`worker-7f89d46f47-mvb9d`、`builder-sandbox-59bfc7c564-zfzng` 均 **Running 1/1、RESTARTS 0**，镜像 tag 均为 `741543e5d656e6f25979334db2d6bd5958d582b5`；`migrate-kfbxh` Completed |
| worker 环境 | `WATCHDOG_RUN_TIMEOUT_SECONDS=1800`、`DATA_DIR=/data`；ConfigMap `web-config` 生效值 `WATCHDOG_RUN_TIMEOUT_SECONDS=1800` |
| 沙箱内部 | `builder-sandbox` 容器内 `/healthz` **200** `{"status":"ok","runtime":"node","chromium":"ok"}`；`worker` 经 Service `builder-sandbox:8080/healthz` **200** |

### 17.3 线上冒烟（只读，无 LLM）

| 检查 | 结果 |
|---|---|
| `/health/live` | **200** `{"status":"alive","service":"super-atoms"}` |
| `/health/ready` | **200** `{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"ok","asset_store":"ok"},"system_default":{"provider_id":"<脱敏>","adapter":"openai_like","default_model":"deepseek-v4.1-flash"}}`（`system_provider` **ok**） |
| 首页 `/` | **200** `text/html; charset=utf-8`，`<title>Super Atoms</title>`，入口 bundle `/assets/index-BXy2ch9M.js`（新前端 bundle，上一版 `index-7FJjpGWQ.js`） |
| Worker 日志（新 pod，启动 09:56:20Z，`worker_id=11`，观察窗口 09:54Z–10:00:02Z，51 行） | `Traceback`=**0**、`KeyError`=**0**、`"level":"ERROR"`=**0**、`Attempt to overwrite`=**0**；`schedule_scan_periodic[893]/[895]/[897]/[899]`、`dispatch_outbox_periodic[894]/[896]/[898]/[901]`、`watchdog_tick_periodic[900]` 均 `Success` |
| DB `procrastinate_jobs`（只读复核，10:00:02Z） | id `893..901` 全部 `succeeded`（`worker_id=11`）；`id >= 893` 新增 `failed` = **0**；`alembic_version=0002_idempotency_keys` |
| Web 日志（新 pod `web-757c466cd5-rrnw6`，同窗口 77 行，09:59:53Z） | `Traceback`=**0**、`"level":"ERROR"`=**0**、`Logging error`=**0** |

### 17.4 未决项与回滚

- **本次无阻塞项**：CI/镜像/迁移/rollout/冒烟全部通过；未改 Secret，未触发真实 LLM，未改 DB 业务数据。
- **已知限制**：§7 SRE 待办 #6 PG 定时备份、#7 `DATA_DIR` 备份/清理策略、#8 ResourceQuota/LimitRange、#10 NodePort `31522` 防火墙仍待办；本次一次性备份在 bangkok `~/backups/super-atoms-pre-followup-20261228T094806Z.dump`，建议纳入轮转。
- **回滚参考**：上一线上版本 SHA `4580a4cb51b7d0eb324a92a4d240409e092866eb`（部署前集群正在运行的镜像）；本次无 schema 变更（仍 `0002_idempotency_keys`），按 §9 镜像回滚（`kubectl -n super-atoms set image deploy/web web=ghcr.io/alfredchaos/super-atoms-web:4580a4c…`，worker/sandbox 同步替换并 `rollout status`）；备份见 §17.2。

## 18. W6 部署记录（2026-12-28）

> 脱敏声明：只记录资源名、commit SHA、run id、镜像 digest、备份路径/大小/摘要与 HTTP/日志计数结果；**不含**任何 Secret 值、Cookie/token、连接串或 API key。全程未修改 Secret、未改 DB 业务数据、未调用真实 LLM。

### 18.1 输入与镜像

| 项 | 值 |
|---|---|
| 部署对象 | `main` SHA `114343f423d69f190e6a59e54eae0eb07ae814ee`（合并 `w6-doc-readme`：包含 W6 工作台/项目页/Select 重构、Milo 工具与技能、`#68` vitest 异步超时修复、`#67` README 重写与文档域名脱敏；相对上一线上 `741543e` 的业务代码与文档改动） |
| main push CI | [`52325310546`](https://github.com/AlfredChaos/super-atoms/actions/runs/52325310546)（`push`，2026-12-28T15:23:52Z → 15:30:06Z，结论 **success**）：`backend` ✓（15:23:57→15:30:06Z）、`frontend` ✓（15:23:58→15:24:40Z）、`sandbox` ✓（15:23:58→15:25:38Z），`images` 按设计 skipped |
| 按需发布 run | [`52326471076`](https://github.com/AlfredChaos/super-atoms/actions/runs/52326471076)（`workflow_dispatch`，`publish_images=true`，`ref=main`；2026-12-28T15:30:19Z → 15:39:56Z，结论 **success**）：`frontend` ✓（15:30:26→15:31:02Z）、`sandbox` ✓（15:30:28→15:32:22Z）、`backend` ✓（15:30:26→15:37:09Z）、`images` ✓（15:37:15→15:39:56Z） |
| 镜像（OCI index digest） | `ghcr.io/alfredchaos/super-atoms-web:114343f423d69f190e6a59e54eae0eb07ae814ee` → `sha256:a2c9291d9b8793696b3e5641697c87b112f80fde464a52241f6931ca47375392`；`ghcr.io/alfredchaos/super-atoms-sandbox:114343f423d69f190e6a59e54eae0eb07ae814ee` → `sha256:9783f427084c9adf26f2ba6d9db4abe98345a2d270b4168da4273d5ed7f63383`；两包匿名 token 流程 manifest 拉取均 **HTTP 200** |
| 清单差异 | 相对上一线上 `741543e5d656e6f25979334db2d6bd5958d582b5`：`deploy/k8s/`、`alembic/`、`.github/workflows/`、`Dockerfile` 无改动 → 无需新迁移；apply 时 `namespace`/`configmap`/`service`/`persistentvolumeclaim`/`ingress`/`builder-sandbox-allow-worker` 均 unchanged，三个 Deployment 与 `networkpolicy/builder-sandbox-deny-all` configured；未修改任何 Secret |

### 18.2 备份、迁移与部署

| 项 | 结果 |
|---|---|
| 部署前数据库备份 | bangkok `~/backups/super-atoms-pre-w6-deploy-20261228T153034Z.dump`（`pg_dump -Fc -d super_atoms`，**2,002,563 B**，`sha256:379fd1ee97619fdbfc236f16987b11e8ca3215298595219d1062b5fb7877418a`，权限 600）；备份前 `alembic_version=0002_idempotency_keys` |
| 迁移 Job | 先 `delete job migrate` 再用 `114343f…` 镜像重建；`job/migrate` **Complete 1/1**（pod `migrate-q4llz`，15:40:41Z 启动，12s），日志 `alembic: head; procrastinate: already-present`；迁移后 `alembic_version=0002_idempotency_keys`（无 schema 变更） |
| apply 清单 | 本地 `kubectl kustomize deploy/k8s` 以 `114343f…` 替换 `__IMAGE_TAG__` 渲染后上传到 bangkok `/tmp/w6-super-atoms.yaml` 并 apply（15:40:58Z）：`deployment.apps/{builder-sandbox,web,worker} configured`、`networkpolicy/builder-sandbox-deny-all configured`，其余资源 unchanged |
| Rollout | `rollout status deploy/web deploy/worker deploy/builder-sandbox --timeout=300s` 全部成功（15:41:26Z）；新 Pod 均于 2026-12-28T15:40:59Z 创建，旧 Pod 已全部终止；三个 Deployment 均 1/1 Ready |
| 最终 Pod（15:42:20Z） | `web-6db96b97b7-htvlk`、`worker-7bd57668d7-94vvd`、`builder-sandbox-bcbb7b47f-lpxqf` 均 **Running 1/1、RESTARTS 0、start 15:40:59Z**，镜像 tag 均为 `114343f423d69f190e6a59e54eae0eb07ae814ee`；`migrate-q4llz` Succeeded |
| worker 环境 | `WATCHDOG_RUN_TIMEOUT_SECONDS=1800`、`DATA_DIR=/data`；ConfigMap `web-config` 生效值 `WATCHDOG_RUN_TIMEOUT_SECONDS=1800` |
| 沙箱内部 | `builder-sandbox` 容器内 `/healthz` **200** `{"status":"ok","runtime":"node","chromium":"ok"}`；`worker` 经 Service `builder-sandbox:8080/healthz` **200** |

### 18.3 线上冒烟（只读，无 LLM）

| 检查 | 结果 |
|---|---|
| `/health/live` | **200** `{"status":"alive","service":"super-atoms"}` |
| `/health/ready` | **200** `{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"ok","asset_store":"ok"},"system_default":{"provider_id":"<脱敏>","adapter":"openai_like","default_model":"deepseek-v4.1-flash"}}`（`system_provider` **ok**） |
| 首页 `/` | **200** `text/html; charset=utf-8`，601 B，`<title>Super Atoms</title>`，入口 bundle `/assets/index-DRwPIaJ8.js` + `/assets/index-DhSUoek3.css`（新前端构建，上一版入口 `index-BXy2ch9M.js`）；静态资源 JS **200** 404,313 B、CSS **200** 154,715 B |
| 会话 | `POST /api/session/bootstrap` **200**（匿名 owner 初始化）、`GET /api/session` **200**（`authenticated=true`、`project_count=1`、`system_provider_ok=true`） |
| 页面路由 | `/projects` **200** `text/html` 968 B（引用 `index-DRwPIaJ8.js`）；`/projects/<default-project-uuid>` **200** `text/html` 968 B |
| 已发布应用子域 | `https://w4-retest-oky4.alfred-develop.online/`（DB 中已有 slug `w4-retest-oky4` 的已发布项目）**200** `text/html; charset=utf-8` 436 B，标题 `待办清单` |
| Worker 日志（新 pod，启动 15:40:59Z，`worker_id=12`，观察窗口 15:40:59Z–15:45:15Z，52 行） | `Traceback`=**0**、`KeyError`=**0**、`"level":"ERROR"`=**0**、`Attempt to overwrite`=**0**；最近 2 分钟窗口 21 行同样全 0；`schedule_scan_periodic[1658]/[1660]/[1662]/[1664]`、`dispatch_outbox_periodic[1659]/[1661]/[1663]/[1666]`、`watchdog_tick_periodic[1665]` 均 `Success` |
| DB `procrastinate_jobs`（只读复核，15:45:15Z） | id `1658..1666` 共 9 行全部 `succeeded`（`worker_id=12`）；`id >= 1658` `failed` = **0**；`alembic_version=0002_idempotency_keys` |
| Web 日志（新 pod `web-6db96b97b7-htvlk`，15:42Z 窗口 118 行） | `Traceback`=**0**、`"level":"ERROR"`=**0**、`Logging error`=**0** |

### 18.4 未决项与回滚

- **本次无阻塞项**：CI/镜像/迁移/rollout/冒烟全部通过；未改 Secret，未触发真实 LLM，未改 DB 业务数据（冒烟仅按设计经 `/api/session/bootstrap` 初始化匿名 owner）。
- **过程记录**：同一发布流程在 `main@5a2b846` 的按需发布 run `52322851827` 曾因 `src/test/app-shell.test.tsx` 的 `preview-tab` 等待超时失败（push CI 同 SHA 通过）；`#68` 提高 vitest `asyncUtilTimeout=5s`/`testTimeout=15s` 后在 `114343f` 重跑通过。
- **已知限制**：§7 SRE 待办 #6 PG 定时备份、#7 `DATA_DIR` 备份/清理策略、#8 ResourceQuota/LimitRange、#10 NodePort `31522` 防火墙仍待办；本次一次性备份在 bangkok `~/backups/super-atoms-pre-w6-deploy-20261228T153034Z.dump`，建议纳入轮转。
- **回滚参考**：上一线上版本 SHA `741543e5d656e6f25979334db2d6bd5958d582b5`（部署前集群正在运行的镜像）；本次无 schema 变更（仍 `0002_idempotency_keys`），按 §9 镜像回滚（`kubectl -n super-atoms set image deploy/web web=ghcr.io/alfredchaos/super-atoms-web:741543e…`，worker/sandbox 同步替换并 `rollout status`）；备份见 §18.2。

## 19. 线上系统 Provider 切换记录（DeepSeek 官方，2026-12-28）

> 脱敏声明：只记录操作时间、资源名、配置键名与前后非敏感值、备份路径和验证结果；**不含**任何 Secret 值、API key、Cookie/token 或连接串。本次未改代码镜像、未改业务数据、未触发 LLM 调用。

### 19.1 变更背景与时间

- 时间：`2026-12-28T23:48Z`。
- 原因：opencode-go 订阅额度将耗尽，DeepSeek 官方已充值；将 Bangkok 线上系统 Provider 从 opencode-go 切到 DeepSeek 官方。
- 变更对象：ConfigMap `super-atoms/web-config`、Secret `super-atoms/llm-credentials`，随后 `rollout restart` Deployment `web` 与 `worker`。

### 19.2 备份

| 资源 | bangkok 备份路径 | 说明 |
|---|---|---|
| ConfigMap `web-config` | `~/backups/web-config-pre-deepseek-20261228T234817Z.yaml` | `chmod 600`，切换前快照 |
| Secret `llm-credentials` | `~/backups/llm-credentials-pre-deepseek-20261228T234817Z.yaml` | `chmod 600`，切换前快照（含敏感值，不入库、不记录内容） |

### 19.3 变更内容

**ConfigMap `super-atoms/web-config`**：

| 键 | 切换前 | 切换后 |
|---|---|---|
| `SYSTEM_LLM_BASE_URL` | `https://opencode.ai/inference/go/v1` | `https://api.deepseek.com` |
| `SYSTEM_LLM_MODEL` | `deepseek-v4.1-flash` | `deepseek-flash` |
| `SYSTEM_LLM_EXTRA_HEADERS` | 存在（`x-opencode-session` 相关） | **删除**（opencode-go 专用，不再需要） |
| `SYSTEM_LLM_ADAPTER` | `openai_like` | `openai_like`（保持不变） |

**Secret `super-atoms/llm-credentials`**：

| 键 | 变更 |
|---|---|
| `SYSTEM_LLM_API_KEY` | 更新为 DeepSeek 官方 API key（值不记录） |

### 19.4 生效与验证

| 项 | 结果 |
|---|---|
| 滚动重启 | `kubectl -n super-atoms rollout restart deploy/web deploy/worker`；`web`、`worker` rollout 均成功 |
| `/health/ready` | **200** `{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"ok","asset_store":"ok"},"system_default":{"provider_id":"<脱敏>","adapter":"openai_like","default_model":"deepseek-flash"}}`（`system_default.model=deepseek-flash`） |
| 冒烟 | 无异常 |

### 19.5 回滚方式

- 用上述两份备份恢复 ConfigMap `super-atoms/web-config` 与 Secret `super-atoms/llm-credentials`（恢复 `SYSTEM_LLM_BASE_URL`、`SYSTEM_LLM_MODEL`、`SYSTEM_LLM_EXTRA_HEADERS` 与旧 `SYSTEM_LLM_API_KEY`），然后执行 `kubectl -n super-atoms rollout restart deploy/web deploy/worker` 并确认 rollout 成功与 `/health/ready` 的 `system_default` 回到 `deepseek-v4.1-flash`（adapter `openai_like`）。

### 19.6 仓库 manifest 同步（2026-12-29）

- `deploy/k8s/configmap.yaml` 已同步为 DeepSeek 官方配置：`SYSTEM_LLM_ADAPTER: openai_like`、`SYSTEM_LLM_MODEL: deepseek-flash`、`SYSTEM_LLM_BASE_URL: https://api.deepseek.com`，并删除 `SYSTEM_LLM_EXTRA_HEADERS`（不再需要 `x-opencode-session`）。
- 目的：避免下次 `kubectl kustomize deploy/k8s` 渲染并 apply 时把线上 `web-config` 回退到 opencode-go-gmail 旧值；本次仅修改仓库清单与文档，未 apply 到集群，线上运行配置仍与 §19.3 一致。
- §3.1 环境变量表已同步更新，`SYSTEM_LLM_EXTRA_HEADERS` 标注为已不再使用（代码仍保留该可选能力）。

## 20. W7 全量部署记录（5ecd179，2026-12-28）

> 脱敏声明：只记录资源名、commit SHA、run id、镜像 digest、备份路径/大小/摘要、非敏感配置键值与 HTTP/日志计数结果；**不含**任何 Secret 值、Cookie/token、连接串或 API key。全程未修改 Secret、未调用真实 LLM（冒烟不调用聊天/生成）。
> 对应 issue：#80。

### 20.1 输入与镜像

| 项 | 值 |
|---|---|
| 部署对象 | `main` SHA `5ecd179514224a781b209bf3089e31f0f9d9ec45`（W7：前端 UX 重做——右栏 4 tab、三页拆分、聊天横轨、微动效、管理页简化；演示共享身份 `DEMO_SHARED_OWNER=true`（ADR-0017）；限流 + token 限额（迁移 `0004_platform_limits`）；性能优化（DB pool 20/20 等）；HITL/DST 修复；自动命名/聊天跟随/Nova 短回复修复；DeepSeek 官方 provider 配置） |
| 前置预算校准（本分支提交 `4ce1dbe`） | 线上 `llm_calls`（2026-12-28）实测：一次完整生成约 1.1–1.6M tokens（in 约 1.0–1.6M + out 约 0.1M）。共享演示 owner 模式下 `DEMO_DAILY_TOKEN_BUDGET=5000000` 仅约 3 次生成/天；`deploy/k8s/configmap.yaml` 调整为 `DEMO_DAILY_TOKEN_BUDGET=40000000`（≈25 次/天）、`DEMO_GLOBAL_DAILY_TOKEN_BUDGET=60000000`；`docs/engineering/limits.md` 同步校准说明与示例值（代码默认值保持 5,000,000 / 50,000,000） |
| main push CI | [`52335759220`](https://github.com/AlfredChaos/super-atoms/actions/runs/52335759220)（`push`，2026-12-28T16:21:46Z → 16:30:26Z，结论 **success**）：`backend` ✓（16:22:10→16:30:25Z）、`frontend` ✓（16:22:10→16:23:03Z）、`sandbox` ✓（16:22:10→16:23:58Z），`images` 按设计 skipped |
| 按需发布 run | [`52337374147`](https://github.com/AlfredChaos/super-atoms/actions/runs/52337374147)（`workflow_dispatch`，`publish_images=true`，`ref=main`；2026-12-28T16:30:41Z → 16:43:41Z，结论 **success**）：`frontend` ✓（16:30:50→16:31:50Z）、`sandbox` ✓（16:30:50→16:32:46Z）、`backend` ✓（16:30:49→16:40:47Z）、`images` ✓（16:40:53→16:43:40Z） |
| 镜像（OCI index digest） | `ghcr.io/alfredchaos/super-atoms-web:5ecd179514224a781b209bf3089e31f0f9d9ec45` → `sha256:7313fec4a588e5fa3c301e822346ccfa4149992fdfb95bbf60667fa0fe4c1ba9`；`ghcr.io/alfredchaos/super-atoms-sandbox:5ecd179514224a781b209bf3089e31f0f9d9ec45` → `sha256:56eaf8bb9f930f8afefd2ddf6505378f1d3be308fa27d1bc746ea864bf5ca5e5`；两包 token 流程 manifest 拉取均 **HTTP 200**（无凭据直连 401） |
| 清单差异（相对上一线上 `114343f`） | `kubectl diff` 预检：仅三个 Deployment 镜像 tag 更新、`networkpolicy/builder-sandbox-deny-all` generation 变化、ConfigMap `web-config` 新增键（`DEMO_SHARED_OWNER`、15 个 `RATE_LIMIT_*`、`DEMO_DAILY_TOKEN_BUDGET=40000000`、`DEMO_GLOBAL_DAILY_TOKEN_BUDGET=60000000`，共 18 个；合并后 30 键）；`Namespace`/`Service`/`PVC`/`Ingress`/`NetworkPolicy allow-worker` 与既有 ConfigMap 键（含 `SYSTEM_LLM_*`、`WATCHDOG_RUN_TIMEOUT_SECONDS`）均无改动 |

### 20.2 前置检查、备份、迁移与部署

| 项 | 结果 |
|---|---|
| Secret 检查（不读值） | `super-atoms/llm-credentials` 存在键 `SYSTEM_LLM_API_KEY` 且非空（Base64 长度 48 字节，未解码/未打印）；未修改 Secret。ConfigMap 中 `SYSTEM_LLM_ADAPTER=openai_like`、`SYSTEM_LLM_MODEL=deepseek-flash`、`SYSTEM_LLM_BASE_URL=https://api.deepseek.com`（DeepSeek 官方），无 `SYSTEM_LLM_EXTRA_HEADERS` |
| 部署前数据库备份 | bangkok `~/backups/super-atoms-pre-w7-20261228T162333Z.dump`（`pg_dump -Fc -d super_atoms`，**2,481,246 B**，`sha256:7cb6d724108d1c6bffdec569ba581b0c9d4266d2aa2e13c618ee6c2b7c5787c6`，权限 600）；备份前 `alembic_version=0002_idempotency_keys` |
| 迁移 Job | 先 `delete job migrate` 再用 `5ecd179…` 镜像重建；pod `migrate-4khzv`，**Complete 1/1**；日志：`Running upgrade 0002_idempotency_keys -> 0004_platform_limits, platform limits: daily token usage table and enforced policy marker` → `alembic: head; procrastinate: already-present` |
| 迁移后 schema 核对 | `alembic_version=0004_platform_limits`；新表 `token_usage_daily`（列 `day date`、`scope text`、`subject text`、`tokens_in/tokens_out/calls bigint`、`updated_at timestamptz`；主键 `(day, scope, subject)`；索引 `(scope, day)`；CHECK 约束：计数非负、`scope in ('global','owner')`、`global` 对应 `subject='*'` 且 `owner` 对应 `subject<>'*'`）；当前 0 行 |
| apply 清单 | 用 `kubectl kustomize deploy/k8s` 渲染并将 `__IMAGE_TAG__` 替换为 `5ecd179…` 后上传 bangkok 并 apply（16:45:xx Z）：`configmap/web-config configured`、`deployment.apps/{web,worker,builder-sandbox} configured`、`networkpolicy/builder-sandbox-deny-all configured`，`namespace`/`service`×2/`pvc`/`job`/`ingress`/`builder-sandbox-allow-worker` 均 `unchanged`（Ingress 保留 TLS `cloudflare-origin-tls` 与 hosts `super-atoms.alfred-develop.online,*.alfred-develop.online`） |
| ConfigMap 合并核对 | apply 后 `web-config` 共 **30** 键；关键项：`SYSTEM_LLM_ADAPTER=openai_like`、`SYSTEM_LLM_MODEL=deepseek-flash`、`SYSTEM_LLM_BASE_URL=https://api.deepseek.com`、`DEMO_SHARED_OWNER=true`、`DEMO_DAILY_TOKEN_BUDGET=40000000`、`DEMO_GLOBAL_DAILY_TOKEN_BUDGET=60000000`、`WATCHDOG_RUN_TIMEOUT_SECONDS=1800`、`PUBLIC_BASE_URL=https://super-atoms.alfred-develop.online`、`RATE_LIMIT_ENABLED=true`；无缺失 |
| Rollout | `rollout status deploy/web deploy/worker deploy/builder-sandbox --timeout=300s` 全部成功（新 Pod 创建 `2026-12-28T16:45:01Z`，旧 Pod 全部终止） |
| 最终 Pod（16:50:48Z） | `web-6c976d74bb-fkzft`、`worker-5fdf6f7b66-k2ps9`、`builder-sandbox-7c9fc47c49-v99lv` 均 **Running 1/1、RESTARTS 0**，镜像 tag 均为 `5ecd179514224a781b209bf3089e31f0f9d9ec45`；`migrate-4khzv` Completed；三个 Deployment 均 1/1 Ready |
| worker 环境 | `DATA_DIR=/data`、`DEMO_SHARED_OWNER=true`、`DEMO_DAILY_TOKEN_BUDGET=40000000`、`DEMO_GLOBAL_DAILY_TOKEN_BUDGET=60000000`、`RATE_LIMIT_ENABLED=true`、`WATCHDOG_RUN_TIMEOUT_SECONDS=1800`、`SYSTEM_LLM_MODEL=deepseek-flash`、`SYSTEM_LLM_BASE_URL=https://api.deepseek.com`、`SYSTEM_LLM_ADAPTER=openai_like` |
| 沙箱内部 | `builder-sandbox` 容器内 `/healthz` **200** `{"status":"ok","runtime":"node","chromium":"ok"}`；`worker` 经 Service `builder-sandbox:8080/healthz` **200** |

### 20.3 线上冒烟（只读，无 LLM）

| 检查 | 结果 |
|---|---|
| `/health/live` | **200** `{"status":"alive","service":"super-atoms"}` |
| `/health/ready` | **200** `{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"ok","asset_store":"ok"},"system_default":{"provider_id":"<脱敏>","adapter":"openai_like","default_model":"deepseek-flash"}}` |
| 首页 `/` | **200** `text/html; charset=utf-8`，601 B，`<title>Super Atoms</title>`，入口 bundle `/assets/index-B01D9Qj9.js` + `/assets/index-BJv6rRmQ.css`（新前端，上一版入口 `index-DRwPIaJ8.js`）；`/assets/index-B01D9Qj9.js` **200** 404,443 B `text/javascript` |
| 页面路由 | `/projects`、`/settings`、`/skills`、`/console` 均 **200** `text/html` 601 B（SPA 入口） |
| 未登录 `/api/session` | **401** |
| 共享演示身份（两个独立 cookie jar） | 分别 `POST /api/session/bootstrap`（带 `Origin`）均 **200**：jar1 `owner_created=true`、jar2 `owner_created=false`（首次 bootstrap 创建共享 owner，第二个复用）；两者 `Set-Cookie sa_owner` 值相同（32 字符，sha256 前 16 位 `f03eeb87efbe2f23`；值不记录），属性 `HttpOnly; Secure; SameSite=Lax; Path=/`；`default_project.id` 均为 `31a5b150-51ae-493c-bacb-c8b0ac86573e`；`features.demo_shared_owner=true`（两者）；`limits.quota_enforcement=enforced` |
| 带 Cookie API | `GET /api/session` **200**（`authenticated=true`、`project_count=1`、`system_provider_ok=true`、`features.demo_shared_owner=true`）；`GET /api/projects` **200**（1 个默认项目）；`GET /api/home` **200** |
| 限流响应头 | 响应含 `X-RateLimit-Limit/Remaining/Reset`：无 Cookie `POST /api/session/bootstrap` → `600 / 599 / 60`（IP 桶）；带 Cookie `GET /api/projects` → `300 / 299 / 60`（owner 桶）；`/api/session` → `300 / 298`；`/api/home` → `300 / 297` |
| Worker 日志（新 pod，启动 16:45:01Z，`worker_id=14`，观察至 16:50:48Z） | 8 分钟窗口 59 行：`Traceback`=**0**、`KeyError`=**0**、`level=ERROR`=**0** |
| 周期任务（DB `procrastinate_jobs`，只读） | id 1810–1820 共 11 行全部 `succeeded`（`worker_id=14`）：`schedule_scan_periodic` 5、`dispatch_outbox_periodic` 5、`watchdog_tick_periodic` 1（id 1819，16:50:00Z，`Result: {'failed_tickets': []}`）；`worker_id=14` 的 failed = **0** |
| Web 日志（新 pod，8 分钟窗口） | 144 行：`Traceback`=**0**、`level=ERROR`=**0**、`Logging error`=**0** |

### 20.4 未决项与回滚

- **本次无阻塞项**：push CI / 按需发布 / 备份 / 迁移 / rollout / 冒烟全部通过；未修改 Secret，未触发真实 LLM，未改业务数据（冒烟仅执行 `bootstrap` 创建共享演示 owner 及其默认项目）。
- **观察**：共享演示 owner 此前不存在，首次 `bootstrap` 返回 `owner_created=true` 并创建共享 owner 的默认项目（`key=SA, name=未命名项目`）；后续访客复用同一 owner。若需要预置演示内容，由演示准备流程在该 owner 下创建，不属于本次部署。
- **已知限制**：§7 SRE 待办 #6 PG 定时备份、#7 `DATA_DIR` 备份/清理策略、#8 ResourceQuota/LimitRange、#10 NodePort `31522` 防火墙仍待办；本次一次性备份位于 bangkok `~/backups/super-atoms-pre-w7-20261228T162333Z.dump`，建议纳入轮转。
- **回滚参考**：上一线上版本 SHA `114343f423d69f190e6a59e54eae0eb07ae814ee`（§18 W6）。数据库已前进到 `0004_platform_limits`（新增 `token_usage_daily` 表、更新 `policies.quota_enforcement`），按 §9 只前进不回退；镜像回滚：`kubectl -n super-atoms set image deploy/web web=ghcr.io/alfredchaos/super-atoms-web:114343f423d69f190e6a59e54eae0eb07ae814ee`，`deploy/worker` 与 `deploy/builder-sandbox` 同步替换并 `rollout status`；ConfigMap 回退：`kubectl -n super-atoms edit cm web-config` 将 `DEMO_SHARED_OWNER` 改回 `"false"`（或删除新增 `RATE_LIMIT_*`/`DEMO_*` 键；旧镜像忽略这些键），随后 `rollout restart deploy/web deploy/worker`；数据备份见 §20.2。**不要**对本分支 `git push origin main`（由 Conductor 合并）。

## 21. W7-FIX 部署记录（db80abd，2026-12-28）

> 脱敏声明：只记录资源名、commit SHA、run id、镜像 digest、备份路径/大小/摘要、非敏感配置键值与 HTTP/日志计数结果；**不含**任何 Secret 值、Cookie/token、连接串或 API key。全程未修改 Secret、未调用真实 LLM。

### 21.1 输入与镜像

| 项 | 值 |
|---|---|
| 部署对象 | `main` SHA `db80abd371295c2233ad90d567fb7f9b82ac4c67`（fix #83：sandbox 验证用 `/sdk.js` stub、atomsdb 包装检测、Nova SDK 契约；含 `app/domain/pip.py`、`app/agent_runtime/starter.py`、`app/worker/attempt.py` 修复及测试；无前端代码改动） |
| main push CI | [`52349537503`](https://github.com/AlfredChaos/super-atoms/actions/runs/52349537503)（`push`，2026-12-28T17:38:50Z → 17:48:02Z，结论 **success**）：`backend` ✓（17:38:57→17:48:01Z）、`frontend` ✓（17:38:56→17:39:34Z）、`sandbox` ✓（17:38:57→17:41:49Z），`images` 按设计 skipped |
| 按需发布 run | [`52351178877`](https://github.com/AlfredChaos/super-atoms/actions/runs/52351178877)（`workflow_dispatch`，`publish_images=true`，`ref=main`；2026-12-28T17:48:16Z → 18:16:13Z，结论 **success**）：`frontend` ✓（17:48:24→17:49:13Z）、`sandbox` ✓（17:48:23→17:50:13Z）、`backend` ✓（17:48:24→17:59:56Z）、`images` ✓（18:00:02→18:16:12Z；本次 sandbox 镜像构建约 15 分钟，较前几次约 2–3 分钟慢，最终成功、无重试） |
| 镜像（OCI index digest） | `ghcr.io/alfredchaos/super-atoms-web:db80abd371295c2233ad90d567fb7f9b82ac4c67` → `sha256:a7a2c72fc67c2bb838ea6b8fddda3f01fa8f16e9f1edf3d131aac599b9d58622`；`ghcr.io/alfredchaos/super-atoms-sandbox:db80abd371295c2233ad90d567fb7f9b82ac4c67` → `sha256:43b57f6a3c2d87d901f7c2201b066d6c86de8fed20d3675c2acff4a5828e99d5`；两包 token 流程 manifest GET 均 **HTTP 200** |
| 清单差异（相对上一线上 `5ecd179`） | 无 `alembic/` 变更（head 仍 `0004_platform_limits`）；`deploy/k8s/` 相对 `5ecd179` 无新变更（预算校准已随 `main@927b3ab` 合入并在 §20 上线）；本次仅 `kubectl set image` 更新三个 Deployment，未 apply/修改 ConfigMap、Ingress、Service、PVC、NetworkPolicy |

### 21.2 备份、迁移确认与部署

| 项 | 结果 |
|---|---|
| 部署前数据库备份 | bangkok `~/backups/super-atoms-pre-w7fix-20261228T173935Z.dump`（`pg_dump -Fc -d super_atoms`，**2,976,382 B**，`sha256:efe95c0adf128d93050e3eda45b187de683fa28b42635f03ecbdb704671ad831`，权限 600）；备份前 `alembic_version=0004_platform_limits` |
| 迁移 | `db80abd` 无新增 Alembic 版本（`alembic/versions/` 仍 `0000_baseline`/`0001_p0_schema`/`0002_idempotency_keys`/`0004_platform_limits`），**跳过 migrate Job**；`alembic_version` 保持 `0004_platform_limits`；新镜像 worker 内 `/app/alembic/versions` 列表一致（head `0004_platform_limits`） |
| 部署方式 | `kubectl -n super-atoms set image deploy/web web=ghcr.io/alfredchaos/super-atoms-web:db80abd…`，`deploy/worker` 同镜像、`deploy/builder-sandbox` 回 `ghcr.io/alfredchaos/super-atoms-sandbox:db80abd…`；`rollout status deploy/web deploy/worker deploy/builder-sandbox --timeout=300s` 全部成功（新 Pod 创建 `2026-12-28T18:16:44Z`，旧 Pod 全部终止） |
| 最终 Pod（18:20:38Z） | `web-7b98b5b9-47mz6`、`worker-56774758dc-bnzl9`、`builder-sandbox-57cddc7cf4-qq4hz` 均 **Running 1/1、RESTARTS 0**，镜像 tag 均为 `db80abd…`；`migrate-4khzv` 保持 Completed（§20 的旧 Job） |
| sandbox 镜像校验 | 容器内 `/app/lib/verify.js`（16,074 字符）包含 `SDK_STUB_JS`、`normalized === '/sdk.js'` 验证路由与 atomsdb 包装检测（`has_SDK_STUB_JS=true`、`has_sdk_route=true`、`has_wrapper_detect=true`）；容器内 `/healthz` **200** `{"status":"ok","runtime":"node","chromium":"ok"}`；`worker` 经 Service `builder-sandbox:8080/healthz` **200** |
| ConfigMap / Secret | 未修改。ConfigMap `web-config` 仍 30 键（DeepSeek 官方 `openai_like`/`deepseek-flash`/`https://api.deepseek.com`、`DEMO_SHARED_OWNER=true`、`DEMO_DAILY_TOKEN_BUDGET=40000000`、`DEMO_GLOBAL_DAILY_TOKEN_BUDGET=60000000`、`WATCHDOG_RUN_TIMEOUT_SECONDS=1800`）；Secret `llm-credentials` 未读取/未改 |

### 21.3 线上冒烟（只读，无 LLM）

| 检查 | 结果 |
|---|---|
| `/health/live` | **200** `{"status":"alive","service":"super-atoms"}` |
| `/health/ready` | **200** `{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"ok","asset_store":"ok"},"system_default":{"provider_id":"<脱敏>","adapter":"openai_like","default_model":"deepseek-flash"}}` |
| 首页 `/` | **200** `text/html` 601 B；入口 bundle `/assets/index-B01D9Qj9.js` + `/assets/index-BJv6rRmQ.css`，与部署前（`5ecd179`）**一致**（`db80abd` 无前端代码改动，bundle hash 未变化）；该 JS **200** 404,443 B `text/javascript` |
| 页面路由 | `/projects`、`/settings`、`/skills` 均 **200** |
| Worker 日志（新 pod 启动 18:16:44Z，`worker_id=15`，观察至 18:20:38Z） | 5 分钟窗口 51 行：`Traceback`=**0**、`KeyError`=**0**、`level=ERROR`=**0** |
| 周期任务（DB `procrastinate_jobs`） | `worker_id=15` 共 **9** 个任务全部 `succeeded`（failed=**0**），id `2017..2025`：`schedule_scan_periodic` 4、`dispatch_outbox_periodic` 4、`watchdog_tick_periodic` 1（id 2024，18:20:00Z，`Result: {'failed_tickets': []}`）；`alembic_version=0004_platform_limits` |
| Web 日志（新 pod，5 分钟窗口） | 84 行：`Traceback`=**0**、`level=ERROR`=**0**、`Logging error`=**0** |
| 其他只读观察 | `/api/session` 无 Cookie 返回 **200**（`DEMO_SHARED_OWNER=true` 下按 ADR-0017 共享演示 owner 身份解析，非回归）；未触发 LLM 调用 |

### 21.4 未决项与回滚

- **本次无阻塞项**：push CI / 按需发布 / 备份 / 迁移确认 / rollout / 冒烟全部通过；未改 Secret、未触发真实 LLM、未改业务数据。
- **回滚参考**：上一线上 SHA `5ecd179514224a781b209bf3089e31f0f9d9ec45`（§20）。schema 未变更（仍 `0004_platform_limits`），无需回退迁移；镜像回滚：`kubectl -n super-atoms set image deploy/web web=ghcr.io/alfredchaos/super-atoms-web:5ecd179514224a781b209bf3089e31f0f9d9ec45`，`deploy/worker` 同镜像、`deploy/builder-sandbox` 回 `ghcr.io/alfredchaos/super-atoms-sandbox:5ecd179514224a781b209bf3089e31f0f9d9ec45`，随后 `rollout status`；ConfigMap/Secret 本次无改动无需回退；数据备份见 §21.2。**不要**直接 `git push origin main`（由 Conductor 合并）。
- **已知限制**：§7 SRE 待办 #6 PG 定时备份、#7 `DATA_DIR` 备份/清理策略、#8 ResourceQuota/LimitRange、#10 NodePort `31522` 防火墙仍待办；本次一次性备份位于 bangkok `~/backups/super-atoms-pre-w7fix-20261228T173935Z.dump`，建议纳入轮转。

## 22. W7-P2 部署记录（f7d57c6，2026-12-28）

> 脱敏声明：只记录资源名、commit SHA、run id、镜像 digest、备份路径/大小/摘要、非敏感配置键值与 HTTP/日志计数结果；**不含**任何 Secret 值、Cookie/token、连接串或 API key。全程未修改 Secret、未改 demo 数据、未调用真实 LLM。

### 22.1 输入与镜像

| 项 | 值 |
|---|---|
| 部署对象 | `main` SHA `f7d57c6b611ef81b98fab61695f984db559e24ed`（合并 `w7-p2-fix` #84：5 项 P2 修复——画布标题取最新两版；纯工具会话入队 `auto_name`；Milo `run.step` 持久化 + 中文标签；Milo 非阻塞禁提问约束；dashboard CSP 放行 `https://static.cloudflareinsights.com`，应用子域 CSP 不变） |
| main push CI | [`52361031359`](https://github.com/AlfredChaos/super-atoms/actions/runs/52361031359)（`push`，2026-12-28T18:44:22Z → 18:52:25Z，结论 **success**）：`sandbox` ✓（18:44:28→18:45:50Z）、`frontend` ✓（18:44:29→18:45:26Z）、`backend` ✓（18:44:29→18:52:24Z），`images` 按设计 skipped |
| 按需发布 run | [`52362473101`](https://github.com/AlfredChaos/super-atoms/actions/runs/52362473101)（`workflow_dispatch`，`publish_images=true`，`ref=main`；2026-12-28T18:52:37Z → 19:05:53Z，结论 **success**）：`sandbox` ✓（18:52:56→18:54:34Z）、`frontend` ✓（18:52:52→18:53:45Z）、`backend` ✓（18:52:45→19:03:27Z）、`images` ✓（19:03:32→19:05:53Z） |
| 镜像（OCI index digest） | `ghcr.io/alfredchaos/super-atoms-web:f7d57c6b611ef81b98fab61695f984db559e24ed` → `sha256:d82110658f648e716165cb3ff81de8dba6246c6ba3eacd1a2504c461bebbe61e`；`ghcr.io/alfredchaos/super-atoms-sandbox:f7d57c6b611ef81b98fab61695f984db559e24ed` → `sha256:78a21a60ebb3cc1cec3caaa6843ee7028c115ef786b9683541c3e307b62e5317`；两包 token 流程 manifest GET 均 **HTTP 200** |
| 清单差异（相对上一线上 `db80abd`） | `alembic/`、`deploy/k8s/` 均无变更；本次仅重建 migrate Job（no-op）并用 `kubectl set image` 更新三个 Deployment，未修改 ConfigMap/Secret/Ingress/Service/PVC/NetworkPolicy |

### 22.2 备份、迁移与部署

| 项 | 结果 |
|---|---|
| 部署前数据库备份 | bangkok `~/backups/super-atoms-pre-w7-p2-20261228T184517Z.dump`（`pg_dump -Fc -d super_atoms`，**3,556,456 B**，`sha256:4b2d77b3b0abf2bbeb6800b388936359c77355933af2e6f1e6885114744f2310`，权限 600）；备份前 `alembic_version=0004_platform_limits` |
| 迁移 Job | 先 `delete job migrate` 再用 `f7d57c6…` 镜像重建；pod `migrate-tkhsb` **Complete 1/1**；日志 `alembic: head; procrastinate: already-present`（**no-op**，无新迁移）；迁移后 `alembic_version=0004_platform_limits` |
| 部署方式 | `kubectl -n super-atoms set image deploy/web web=ghcr.io/alfredchaos/super-atoms-web:f7d57c6…`，`deploy/worker` 同镜像、`deploy/builder-sandbox` 回 `ghcr.io/alfredchaos/super-atoms-sandbox:f7d57c6…`；`rollout status deploy/web deploy/worker deploy/builder-sandbox --timeout=300s` 全部成功（新 Pod 创建 `2026-12-28T19:06:23–24Z`，旧 Pod 全部终止） |
| 最终 Pod（19:09:33Z） | `web-7fb7754469-877q9`、`worker-78fdf6575-f7f55`、`builder-sandbox-6c76f7d7f4-7xs8v` 均 **Running 1/1、RESTARTS 0**，镜像 tag 均为 `f7d57c6…`；`migrate-tkhsb` Completed |
| 沙箱内部 | 容器内 `/healthz` **200** `{"status":"ok","runtime":"node","chromium":"ok"}`；`worker` 经 Service `builder-sandbox:8080/healthz` **200** |

### 22.3 线上冒烟（只读，无 LLM）

| 检查 | 结果 |
|---|---|
| `/health/live` | **200** |
| `/health/ready` | **200** `checks` 全 `ok`，`system_default.default_model=deepseek-flash`（adapter `openai_like`） |
| 首页 `/` 与 dashboard CSP | **200** `text/html` 601 B；`curl -sI /` 返回 `content-security-policy: script-src 'self' https://static.cloudflareinsights.com`；入口 bundle 由 `index-B01D9Qj9.js` 变为 `index-GB48gVAn.js`（CSS 仍 `index-BJv6rRmQ.css`）；新 JS **200** 404,443 B `text/javascript` |
| 页面路由 | `/projects`、`/settings`、`/skills` 均 **200** |
| 已发布应用域 `app-a6786179.alfred-develop.online` | `/` **200** 948 B（`text/html`）；`/sdk.js` **200** 6,696 B `application/javascript`（`x-content-type-options: nosniff`）；两者的 CSP 保持 `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; font-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'self' https://super-atoms.alfred-develop.online`（**未**放行 cloudflareinsights） |
| Worker 日志（新 pod 启动 19:06:24Z，`worker_id=16`，观察至 19:10:22Z） | 2 分钟窗口 16 行：`Traceback`=**0**、`crashed`=**0**、`KeyError`=**0**、`level=ERROR`=**0**；启动以来 39 行同样全 0 |
| 周期任务（DB `procrastinate_jobs`） | `worker_id=16` 共 **9** 个任务全部 `succeeded`（failed=**0**），最新 id `2134..2142`：`schedule_scan_periodic` 3、`dispatch_outbox_periodic` 3、`watchdog_tick_periodic` 1（id 2141，19:10:00Z，`Result: {'failed_tickets': []}`）；`alembic_version=0004_platform_limits` |
| Web 日志（新 pod） | 78 行：`Traceback`=**0**、`level=ERROR`=**0**、`Logging error`=**0** |

### 22.4 未决项与回滚

- **本次无阻塞项**：push CI / 按需发布 / 备份 / migrate no-op（0004 head 确认）/ rollout / 冒烟全部通过；未改 Secret、未改 demo 数据、未触发真实 LLM。
- **回滚参考**：上一线上 SHA `db80abd371295c2233ad90d567fb7f9b82ac4c67`（§21）。schema 未变更（仍 `0004_platform_limits`），无需回退迁移；镜像回滚：`kubectl -n super-atoms set image deploy/web web=ghcr.io/alfredchaos/super-atoms-web:db80abd…`，`deploy/worker` 同镜像、`deploy/builder-sandbox` 回 `ghcr.io/alfredchaos/super-atoms-sandbox:db80abd…`，随后 `rollout status`；ConfigMap/Secret 本次无改动无需回退；数据备份见 §22.2。
- **已知限制**：§7 SRE 待办 #6 PG 定时备份、#7 `DATA_DIR` 备份/清理策略、#8 ResourceQuota/LimitRange、#10 NodePort `31522` 防火墙仍待办；本次一次性备份位于 bangkok `~/backups/super-atoms-pre-w7-p2-20261228T184517Z.dump`，建议纳入轮转。

## 23. W8 全量上线记录（1e74bd8，2026-12-29）

> 脱敏声明：只记录资源名、commit SHA、run id、镜像 digest、备份路径/大小/摘要、非敏感配置键值与 HTTP/日志计数结果；**不含**任何 Secret 值、Cookie/token、连接串或 API key。全程未修改 Secret、未改 ConfigMap/Ingress/Service/PVC/NetworkPolicy、未删除演示数据、未调用真实 LLM。

### 23.1 输入与镜像

| 项 | 值 |
|---|---|
| 部署对象 | `main` SHA `1e74bd8b669f1a08c307681a712aaf4cd2212f27`（W8 五片：合并 #85 `w8-a` 工作台/首页/画布/右栏 Muse 规格、#86 `w8-b` 项目三页+看板+DAG+Issue 抽屉、#87 `w8-c` Soul 人设后端 + 手动文件编辑 API；新增迁移 `0005_agent_soul` 与 `0006_manual_edit_source_type`） |
| main push CI | [`52421792009`](https://github.com/AlfredChaos/super-atoms/actions/runs/52421792009)（`push`，2026-12-29T01:02:26Z → 01:08:54Z，结论 **success**）：`frontend` ✓（01:02:49→01:03:30Z）、`sandbox` ✓（01:02:49→01:04:50Z）、`backend` ✓（01:02:56→01:08:54Z），`images` 按设计 skipped |
| 按需发布 run | [`52422746230`](https://github.com/AlfredChaos/super-atoms/actions/runs/52422746230)（`workflow_dispatch`，`publish_images=true`，`ref=main`，created 01:09:13Z；**attempt 2 结论 success**）：**attempt 1** `frontend` ✓（01:09:35→01:10:19Z）、`sandbox` ✓（01:09:35→01:11:21Z）、`backend` ✗（01:09:22→01:18:56Z，`tests/test_w3_security_webhooks_injection.py::test_webhook_signature_timestamp_disabled_and_rotation` 第 110 行 `assert 202 == 401`），`images` skipped；**attempt 2**（`gh run rerun --failed`，同 SHA、无代码改动）：`backend` ✓（01:19:40→01:29:01Z）、`images` ✓（01:29:08→01:30:36Z），`frontend`/`sandbox` 复用 attempt 1 结果。失败原因：该测试是既有的秒边界竞态——`now = int(time.time())` 后发 3 个请求，服务端用 `int(current.timestamp())` 判 `abs(diff) > 300`；若期间秒数进位，`now+301` 的实际差值降为 300 而返回 202。该测试与 `app/domain/webhooks.py` 均不在 `f7d57c6..1e74bd8` 改动范围内，同 SHA 的 push CI 通过；未修改代码或测试。 |
| 镜像（OCI index digest） | `ghcr.io/alfredchaos/super-atoms-web:1e74bd8b669f1a08c307681a712aaf4cd2212f27` → `sha256:3ec478c74d52f0fb8abb78240a17399eab4a718740e2117665abb1ddb95ac4b8`；`ghcr.io/alfredchaos/super-atoms-sandbox:1e74bd8b669f1a08c307681a712aaf4cd2212f27` → `sha256:0ab8b0b0a45c574c5e73073385e0cf28c70697234f5148e66f524ba7a9466a6e`；两包 token 流程 manifest GET 均 **HTTP 200** |
| 清单差异（相对上一线上 `f7d57c6`） | `alembic/versions/` 新增 `0005_agent_soul.py`、`0006_manual_edit_source_type.py`（head 由 `0004_platform_limits` 前进到 `0006_manual_edit_source_type`）；`deploy/k8s/` 无变更；本次仅重建 migrate Job 并 `kubectl set image` 更新三个 Deployment |

### 23.2 备份、迁移与部署

| 项 | 结果 |
|---|---|
| 部署前数据库备份 | 第一次（迁移前，01:04:04Z）：bangkok `~/backups/super-atoms-pre-w8-20261229T010404Z.dump`（**3,598,300 B**，`sha256:e772bb088b99759ba2141b5bdb840a36956c183a89848c34b1554d6bf372660e`，权限 600）；迁移前最新一次（01:31:00Z）：`~/backups/super-atoms-pre-w8-migrate-20261229T013100Z.dump`（**3,600,448 B**，`sha256:680b3169b6a093d9d0c1c3b67477073113f9ed3fab4bcbba9d0cdfe7c854c183`，权限 600）；均为 `pg_dump -Fc -d super_atoms`；备份前 `alembic_version=0004_platform_limits` |
| 迁移 Job | 先 `kubectl -n super-atoms delete job migrate` 再用 `1e74bd8…` 镜像重建（Job manifest 取自 `kubectl kustomize deploy/k8s` 渲染后替换 `__IMAGE_TAG__`）；pod `migrate-dhfxw` **Complete 1/1**（11s）；日志：`Running upgrade 0004_platform_limits -> 0005_agent_soul, agent soul persona field` → `Running upgrade 0005_agent_soul -> 0006_manual_edit_source_type, allow manual_edit version source_type` → `alembic: head; procrastinate: already-present` |
| 迁移后 schema 核对 | `alembic_version=0006_manual_edit_source_type`；`agent_definitions.soul` 列存在（`text NOT NULL DEFAULT ''`，注意 Soul 列落在 `agent_definitions` 表而非独立的 `agents` 表）；`ck_versions_source_type_valid` 为 `CHECK (source_type = ANY (ARRAY['chat','issue','restore','system','manual_edit']))` |
| 部署方式 | `kubectl -n super-atoms set image deploy/web web=ghcr.io/alfredchaos/super-atoms-web:1e74bd8…`，`deploy/worker` 同镜像、`deploy/builder-sandbox` 为 `ghcr.io/alfredchaos/super-atoms-sandbox:1e74bd8…`；`rollout status deploy/web deploy/worker deploy/builder-sandbox --timeout=300s` 全部成功（新 Pod 创建约 01:31:29Z，旧 Pod 全部终止） |
| 最终 Pod（01:33:52Z） | `web-66c4c4f66d-khknd`、`worker-84f7ccdf9b-5qzls`、`builder-sandbox-c59f6c9f5-qj6sk` 均 **Running 1/1、RESTARTS 0**，镜像 tag 均为 `1e74bd8…`；`migrate-dhfxw` Completed |
| 沙箱内部 | 容器内 `/healthz` **200** `{"status":"ok","runtime":"node","chromium":"ok"}`；`worker` 经 Service `builder-sandbox:8080/healthz` **200** |
| ConfigMap / Secret | 未修改。ConfigMap `web-config` 仍 30 键，关键项保持 `SYSTEM_LLM_ADAPTER=openai_like`、`SYSTEM_LLM_MODEL=deepseek-flash`、`SYSTEM_LLM_BASE_URL=https://api.deepseek.com`、`DEMO_SHARED_OWNER=true`、`DEMO_DAILY_TOKEN_BUDGET=40000000`、`DEMO_GLOBAL_DAILY_TOKEN_BUDGET=60000000`、`WATCHDOG_RUN_TIMEOUT_SECONDS=1800`；Secret 未读取/未改 |

### 23.3 线上冒烟（只读，无 LLM）

| 检查 | 结果 |
|---|---|
| `/health/live` | **200** `{"status":"alive","service":"super-atoms"}` |
| `/health/ready` | **200** `{"status":"ready","checks":{"database":"ok","migrations":"ok","system_provider":"ok","asset_store":"ok"},"system_default":{"provider_id":"<脱敏>","adapter":"openai_like","default_model":"deepseek-flash"}}` |
| 首页 `/` | **200** `text/html; charset=utf-8`，514 B；入口 bundle 由 `index-GB48gVAn.js` 变为 **`/assets/index-Cx_KLSpL.js`**，CSS 由 `index-BJv6rRmQ.css` 变为 `index-CqPtfh2f.css`；新 JS **200** 458,952 B `text/javascript; charset=utf-8` |
| 页面路由 | `/projects`、`/settings`、`/skills`、`/console` 均 **200** `text/html; charset=utf-8` |
| `/api/session`（无 Cookie） | **200**（`DEMO_SHARED_OWNER=true` 下按共享演示身份解析） |
| 共享演示身份 | `POST /api/session/bootstrap` **200**（既有共享 owner 复用，未新建）；带 Cookie `GET /api/session` **200**：`authenticated=true`、`project_count=2`、`system_provider_ok=true`、`features.demo_shared_owner=true`、`limits.quota_enforcement=enforced`；两个既有演示项目（`SA`/`P01`）保留，未删除/未修改演示数据 |
| Worker 日志（新 pod 启动 01:31:31Z，`worker_id=17`，观察至 01:33:52Z） | 2 分钟窗口 31 行：`Traceback`=**0**、`crashed`=**0**、`KeyError`=**0**、`level=ERROR`=**0** |
| 周期任务（DB `procrastinate_jobs`） | `worker_id=17` 共 4 个任务全部 `succeeded`（failed=**0**），id `2983..2986`：`schedule_scan_periodic` 2（2983、2985）、`dispatch_outbox_periodic` 2（2984、2986），结果均为 0 创建/0 派发；`watchdog_tick_periodic` 为 `*/5` 定时，启动窗口内未到点（最近一次 id 2979 状态 `succeeded`，由旧 worker 执行）；`alembic_version=0006_manual_edit_source_type` |
| Web 日志（新 pod，01:31:20→01:33:52Z） | 71 行：`Traceback`=**0**、`level=ERROR`=**0**、`Logging error`=**0** |

### 23.4 未决项与回滚

- **本次无阻塞项**：push CI / 按需发布（attempt 2）/ 备份 / 迁移（0004→0006）/ rollout / 冒烟全部通过；未改 Secret、未改 ConfigMap、未改演示数据、未触发真实 LLM。
- **已知 CI 脆弱点（非本分支回归）**：`tests/test_w3_security_webhooks_injection.py::test_webhook_signature_timestamp_disabled_and_rotation` 的 `now+301` 断言受秒边界截断影响偶发 202 而非 401；本次以同 SHA 重跑通过，后续如需根治应把测试时间戳改用 `now ± 360` 或冻结时钟（不在本次发布范围）。
- **回滚参考**：上一线上 SHA `f7d57c6b611ef81b98fab61695f984db559e24ed`（§22）。数据库已前进到 `0006_manual_edit_source_type`（新增 `agent_definitions.soul` 列、扩展 `versions.source_type` CHECK 约束），按 §9 只前进不回退；镜像回滚：`kubectl -n super-atoms set image deploy/web web=ghcr.io/alfredchaos/super-atoms-web:f7d57c6b611ef81b98fab61695f984db559e24ed`，`deploy/worker` 同镜像、`deploy/builder-sandbox` 回 `ghcr.io/alfredchaos/super-atoms-sandbox:f7d57c6b611ef81b98fab61695f984db559e24ed`，随后 `rollout status`；ConfigMap/Secret 本次无改动无需回退；数据备份见 §23.2。
- **已知限制**：§7 SRE 待办 #6 PG 定时备份、#7 `DATA_DIR` 备份/清理策略、#8 ResourceQuota/LimitRange、#10 NodePort `31522` 防火墙仍待办；本次一次性备份位于 bangkok `~/backups/super-atoms-pre-w8-20261229T010404Z.dump` 与 `super-atoms-pre-w8-migrate-20261229T013100Z.dump`，建议纳入轮转。

## 24. W9 全量上线记录（fc27a49，2026-12-29）

> 脱敏声明：只记录资源名、commit SHA、run id、镜像 digest、备份路径/大小/摘要、非敏感配置键值与 HTTP/日志计数结果；**不含**任何 Secret 值、Cookie/token、连接串或 API key。本次新增引用 Secret `composio-credentials`（未修改/未写入其值）；未调用真实 LLM；Composio 连接冒烟产生的演示 pending 账号/请求已取消并删除。

### 24.1 输入与镜像

| 项 | 值 |
|---|---|
| 部署对象 | `main` SHA `fc27a498de10ae2998c435fa153979e7e4310126`（W9 四片：W9-B 前端 `fc26d17`（发布面板/DAG 状态/验收/空态文案）、W9-A 后端 `9cc8b56`（首页路由到 owner 项目 + Milo clarify + issue 生命周期）、W9-D 文档 `4a638c7`（设计深潜/复盘/ADR-0018..0020）、W9-C `fc27a49`（真实 Composio 连接器，新增迁移 `0007_milo_clarify_outcome`；`CONNECTOR_PROVIDER=composio`；web/worker 挂 `composio-credentials`）） |
| main push CI | [`52434175320`](https://github.com/AlfredChaos/super-atoms/actions/runs/52434175320)（`push`，created 02:34:55Z → completed 02:41:59Z，结论 **success**）：`frontend` ✓（02:35:19→02:36:12Z）、`sandbox` ✓（02:35:19→02:36:58Z）、`backend` ✓（02:35:31→02:41:58Z），`images` 按设计 skipped |
| 按需发布 run | [`52435113455`](https://github.com/AlfredChaos/super-atoms/actions/runs/52435113455)（`workflow_dispatch`，`publish_images=true`，`ref=main`，created 02:42:10Z → completed 02:54:52Z，结论 **success**）：`frontend` ✓（02:42:18→02:43:08Z）、`sandbox` ✓（02:42:18→02:44:14Z）、`backend` ✓（02:42:18→02:52:46Z）、`images` ✓（02:52:51→02:54:52Z） |
| 镜像（OCI index digest） | `ghcr.io/alfredchaos/super-atoms-web:fc27a498de10ae2998c435fa153979e7e4310126` → `sha256:2d2985c718fddcc6a269a07035d445145a2e774f153b4d5147085cf1c063ded2`；`ghcr.io/alfredchaos/super-atoms-sandbox:fc27a498de10ae2998c435fa153979e7e4310126` → `sha256:137cbdc8e6a82c23779c29cc43c09e3104fa339149beffb98380b3b9ce01d330`；两包 token 流程 manifest GET 均 **HTTP 200** |
| 清单差异（相对上一线上 `1e74bd8`） | `alembic/versions/` 新增 `0007_milo_clarify_outcome.py`（head 由 `0006_manual_edit_source_type` 前进到 `0007_milo_clarify_outcome`）；`deploy/k8s/configmap.yaml` 新增 `CONNECTOR_PROVIDER: "composio"`（30→31 键）；`deploy/k8s/web.yaml` 与 `worker.yaml` 的 `envFrom` 新增 `secretRef: composio-credentials`；`sandbox.yaml`、`ingress.yaml`、`networkpolicy.yaml`、`pvc.yaml`、`migrate-job.yaml` 无变更。本次只 apply `ConfigMap/web-config` + `Deployment/web` + `Deployment/worker`，`builder-sandbox` 未滚动（保持 `1e74bd8`） |

### 24.2 备份、迁移与部署

| 项 | 结果 |
|---|---|
| Secret 检查（不读值） | `super-atoms/composio-credentials` 存在，仅含键 `COMPOSIO_API_KEY`（Base64 长度 32，未解码/未打印）；未修改/未重新写入该 Secret。`db-credentials`、`llm-credentials`、`cloudflare-origin-tls` 未动 |
| ConfigMap 部署前 diff | 用 `kubectl kustomize deploy/k8s` 渲染（`__IMAGE_TAG__`→`fc27a49…`）后与线上 `web-config` 对比：线上 30 键、仓库 31 键，**唯一差异**为新增 `CONNECTOR_PROVIDER=composio`；既有 `SYSTEM_LLM_ADAPTER=openai_like`、`SYSTEM_LLM_MODEL=deepseek-flash`、`SYSTEM_LLM_BASE_URL=https://api.deepseek.com`、`DEMO_SHARED_OWNER=true`、`DEMO_TOOLS_ENABLED=false`、`DEMO_DAILY_TOKEN_BUDGET=40000000`、`DEMO_GLOBAL_DAILY_TOKEN_BUDGET=60000000`、`WATCHDOG_RUN_TIMEOUT_SECONDS=1800`、`RATE_LIMIT_*` 均无变化 |
| 部署前数据库备份 | bangkok `~/backups/super-atoms-pre-w9-20261229T024307Z.dump`（`kubectl -n infra exec postgres-0 -- pg_dump -Fc -d super_atoms`，**4,518,951 B**，`sha256:51867e2d44d5ddb462a7435f384c77d20f9d455ef0ac8e0c433e9acaef2ae3d2`，权限 600）；备份前 `alembic_version=0006_manual_edit_source_type` |
| 迁移 Job | 先 `kubectl -n super-atoms delete job migrate` 再用 `fc27a49…` 镜像重建（Job manifest 取自 `kubectl kustomize deploy/k8s` 渲染后替换 `__IMAGE_TAG__`）；pod `migrate-69f5d` **Complete 1/1**（11s）；日志：`Running upgrade 0006_manual_edit_source_type -> 0007_milo_clarify_outcome, allow clarify decision outcome` → `alembic: head; procrastinate: already-present` |
| 迁移后 schema 核对 | `alembic_version=0007_milo_clarify_outcome`；`ck_decisions_outcome_valid` 更新为 `CHECK (outcome = ANY (ARRAY['accept','ignore','stop','would_accept','clarify']))` |
| 部署方式 | 仅 apply 渲染后的 `ConfigMap/web-config` + `Deployment/web` + `Deployment/worker`（`__IMAGE_TAG__` 替换为 `fc27a49…`）：`configmap/web-config configured`、`deployment.apps/web configured`、`deployment.apps/worker configured`；`rollout status deploy/web` 与 `deploy/worker` 均成功（新 Pod 创建约 02:55:37Z，旧 Pod 全部终止）；`builder-sandbox` 未动 |
| 最终 Pod（02:56:42Z） | `web-5959cb64fd-zmgpf`、`worker-754cd95474-8k7nt`、`builder-sandbox-c59f6c9f5-qj6sk` 均 **Running 1/1、RESTARTS 0**；web/worker 镜像 tag `fc27a49…`，sandbox 仍 `1e74bd8…`；`migrate-69f5d` Completed |
| 运行时环境核对 | web、worker 均 `CONNECTOR_PROVIDER=composio`，`COMPOSIO_API_KEY` 存在（长度 23，不打印）；`builder-sandbox` 中 `COMPOSIO_API_KEY` 未设置；Secret `composio-credentials` 仍仅 `COMPOSIO_API_KEY` 一个键（Base64 长度 32） |
| 沙箱内部 | `builder-sandbox` 未重建（沿用 §23 验证结果），Pod 仍 1/1 Running |

### 24.3 线上冒烟

| 检查 | 结果 |
|---|---|
| `/health/live` | **200** |
| `/health/ready` | **200** `checks` 全 `ok`（`database`/`migrations`/`system_provider`/`asset_store`），`system_default.adapter=openai_like`、`default_model=deepseek-flash` |
| 首页 `/` | **200** `text/html; charset=utf-8`，514 B；入口 bundle 由 `index-Cx_KLSpL.js` 变为 **`/assets/index-vVveqCMT.js`**，CSS 由 `index-CqPtfh2f.css` 变为 `index-BDwgU87l.css`；新 JS **200** 458,952 B `text/javascript; charset=utf-8` |
| 页面路由 | `/projects`、`/projects/{id}`、`/projects/{id}/issues`、`/projects/{id}/workspace` 均 **200** `text/html; charset=utf-8` |
| `/api/session`（带 Cookie） | **200**：`authenticated=true`、`project_count=2`、`system_provider_ok=true`、`features.demo_shared_owner=true`、`limits.quota_enforcement=enforced`；既有演示项目 `SA`/`P01` 保留 |
| 连接器目录 | `GET /api/connectors/toolkits` **200**：`gmail`、`google_calendar`、`slack` 均 `available=true`、`is_mock=false`（部署前为 `is_mock=true` 的 mock 标记） |
| 真实 Composio 连接冒烟 | `POST /api/connectors/accounts/connect` `{"toolkit":"gmail"}` → **202** `mode=oauth`，`auth_url` 以 **`https://connect.composio.dev/link/`** 开头（长度 49；不记录链接 token），先生成 1 个 `status=pending` 账号（`is_mock=false`） |
| 演示数据清理 | `POST /api/requests/{request_id}/respond` `{"action":"cancel"}` → **200**（`request.status=answered`、DB `action=cancel`、卡片 `connector_auth` `state=cancelled`）；随后 `DELETE /api/connectors/accounts/{account_id}` → **200** `removed=true`、`affected_agent_ids=[]`；最终 `GET /api/connectors/accounts` `items=[]`；DB：`connector_accounts` 0 行、`requests` 中 `kind=oauth` 1 行 `answered/cancel`、`cards` 中 `connector_auth` 1 行 `cancelled`，**无 pending 账号/请求/卡片残留**（关联的 `resume_requirement` 任务以 `no_ticket` 成功结束） |
| 项目与 Issue | `GET /api/projects` **200**（2 个：`SA`/`P01`）；`GET /api/projects/{id}/issues` **200**（既有 issue 列表正常返回） |
| Worker 日志（新 pod 启动 02:55:37Z，`worker_id=18`，2 分钟窗口至 02:56:42Z） | 27 行：`Traceback`=**0**、`crashed`=**0**、`KeyError`=**0**、`level=ERROR`=**0** |
| 周期任务（DB `procrastinate_jobs`） | `worker_id=18` 共 3 个任务全部 `succeeded`（failed=**0**）：`schedule_scan_periodic` id 3179（`created=0`）、`dispatch_outbox_periodic` id 3180（`dispatched=0`）、`resume_requirement` id 3181（`no_ticket`）；`watchdog_tick_periodic` 为 `*/5` 定时，启动窗口内未到点（最近一次 id 3177 状态 `succeeded`，由前一 worker 执行）；`alembic_version=0007_milo_clarify_outcome` |
| Web 日志（新 pod，2 分钟窗口） | 96 行：`Traceback`=**0**、`level=ERROR`=**0**、`Logging error`=**0** |

### 24.4 未决项与回滚

- **本次无阻塞项**：push CI / 按需发布 / 备份 / 迁移（0006→0007）/ apply（ConfigMap+web+worker）/ rollout / 冒烟（含真实 Composio link 调用）全部通过；未改 Secret、未触发真实 LLM；Composio 冒烟产生的 pending 账号与请求已取消并删除，无残留。
- **回滚参考**：上一线上 SHA `1e74bd8b669f1a08c307681a712aaf4cd2212f27`（§23）。数据库已前进到 `0007_milo_clarify_outcome`（扩展 `ck_decisions_outcome_valid` 允许 `clarify`），按 §9 只前进不回退；镜像回滚：`kubectl -n super-atoms set image deploy/web web=ghcr.io/alfredchaos/super-atoms-web:1e74bd8b669f1a08c307681a712aaf4cd2212f27`，`deploy/worker` 同镜像，`rollout status`；`builder-sandbox` 本次未动（仍为 `1e74bd8`），无需回滚；ConfigMap 回退：`kubectl -n super-atoms edit cm web-config` 删除 `CONNECTOR_PROVIDER`（或改为 `"mock"`，旧镜像忽略该键），随后 `rollout restart deploy/web deploy/worker`；`deploy/k8s/web.yaml`、`worker.yaml` 中的 `composio-credentials` 引用是仓库变更，旧镜像忽略该环境变量，无需删除 Secret；数据备份见 §24.2。
- **已知限制**：§7 SRE 待办 #6 PG 定时备份、#7 `DATA_DIR` 备份/清理策略、#8 ResourceQuota/LimitRange、#10 NodePort `31522` 防火墙仍待办；本次一次性备份位于 bangkok `~/backups/super-atoms-pre-w9-20261229T024307Z.dump`，建议纳入轮转。

