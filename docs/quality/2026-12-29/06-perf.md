# W10-6 性能第二轮摘要（2026-12-29）

对应 issue `#101`，完整方法与原始表见 [`docs/engineering/performance-round2.md`](../../engineering/performance-round2.md)。目标是在排除第三方 LLM 时延的业务层继续压缩单请求可避免工作量，并把「100x」逐维度量化。

## 一句话结论

本轮 6 组行为不变的改动把确定性指标继续压低：`/api/home` SQL 5→4、`/api/projects` 3→2、`/api/projects/{id}` 3→2、概览 7→6、`/api/session` 3→2、消息入队 12→11、app 子域静态热请求 2→1；大 JSON 与静态 JS 启用应用层 gzip 后传输字节降 38%–90%（SPA 入口 459 KB→146 KB）。延迟在共享主机上噪声很大，只作方向性参考。

## 瓶颈表（确定性指标，第二轮基线 → 优化后）

| 端点 / 资源 | SQL 条数 | 响应字节（gzip 后） | 说明 |
| --- | --- | --- | --- |
| `GET /api/session` | 3→2 | 333→333 | provider 存在性并入默认项目查询 |
| `GET /api/home` | 5→4 | 5,371→1,359 | 项目+Issue 进度合并为一条 SQL；gzip |
| `GET /api/projects` | 3→2 | 11,464→1,153 | 同上；gzip |
| `GET /api/projects/{id}` | 3→2 | 660→411 | 同上；gzip |
| `GET /api/projects/{id}/overview` | 7→6 | 8,970→1,729 | 项目进度复用；gzip |
| `GET /api/conversations/{id}/messages` | 4→4 | 20,786→2,229 | gzip −89.3% |
| `POST /api/conversations/{id}/messages` | 12→11 | 408→408 | `session.get(Project)` 改为直接 UPDATE |
| `GET /api/projects/{id}/versions/tree` | 3→3 | 6,654→1,121 | gzip |
| `GET /api/versions/{id}` | 4→4 | 639→393 | gzip |
| `GET /`（SPA index） | 0→0 | 514→318 | 静态内存缓存 + 预压缩 gzip |
| `GET /app-host /`（发布首页） | 3→2（冷）/2→1（热） | 59→59 | Version+Artifact 合并查询（样例文件小于压缩阈值） |
| `GET /app-host /assets/app.js` | 2→1 | 24→24 | 同上；大文件会缓存 gzip 变体 |
| `GET /assets/index-*.js`（SPA） | 0→0 | 458,952→145,739 | 预压缩 gzip + 内存缓存 + ETag/304 |

并发 50、14 端点、每端点 300 样本：基线 0% 错误 → 优化后 0% 错误（当前 `main` 已含第一轮连接池修复）。配对低负载运行中方向性延迟：`/api/conversations/{id}/messages` c10 p95 99.1→48.9 ms；`/app-host /assets/app.js` c10 p95 80.3→23.6 ms、RPS 389→699；其余多数端点在噪声范围内波动。

## 100x 对照（诚实口径）

| 维度 | 原始基线（第一轮文档） | 本轮结果 | 判断 |
| --- | --- | --- | --- |
| `/api/home` SQL | 25 | 4 | 6.25x 更少 |
| `/api/projects` SQL | 22 | 2 | 11x 更少 |
| `/api/session` SQL | 4 | 2 | 2x 更少 |
| app 静态资源 SQL | 3–4 | 1 | 3–4x 更少 |
| 并发 50 `/api/session` 错误率 / RPS | 66.7% / 1.92 | 0% / 461–479 | 错误消除，约 240x 吞吐（从故障态恢复） |
| 消息列表传输字节 | 未启用压缩 | 20.8 KB→2.2 KB | 相对本轮基线 9.3x |
| 单请求 p50/p95 延迟 | 10–100 ms 级 | 3–30 ms 级（配对低负载） | 约 2–6x，**未到 100x** |
| 前端入口 JS | 404 KB（第一轮构建） | 459 KB 原始 / 146 KB 传输 | 功能增长使原始体积变大，靠服务端 gzip 降传输 |

100x 在「可避免工作量」（SQL 往返、文本传输字节、连接池故障恢复）上部分达到；在端到端延迟上远未达到，因为固定成本（Python 同步端点 + AnyIO 线程池 + PostgreSQL 往返 + JSON/gzip + 共享主机）决定了下限。继续逼近需要架构改动（多进程/多副本、异步 DB 访问、批量接口），不是继续减 SQL。

## 已落地改动文件

- 新增 `app/api/compression.py`：单块响应 gzip 中间件；`app/main.py` 注册为最外层。
- `app/api/static.py`：SPA 静态文件 LRU 缓存（原始 + gzip）、协商 ETag/304/HEAD、Range 回退 `FileResponse`，首次读取/压缩放线程池。
- `app/domain/host.py` + `app/api/app_host.py`：app Host 的 Version+Artifact 元数据单查询；dist gzip 变体缓存。
- `app/domain/serialize.py` + `app/api/home.py` + `app/api/projects.py` + `app/domain/overview.py`：项目+Issue 进度单查询。
- `app/api/session.py`：默认项目、项目数、provider 存在性单查询。
- `app/domain/messages.py`：入队时直接 UPDATE 项目活跃时间。
- 新增 `tests/test_response_compression.py`：gzip、identity、304、Range 206。
- 基准结果：`scripts/perf/results/round2-{baseline,baseline-lowload,optimized,optimized-lowload}.json`；`scripts/perf/README.md` 补充限流环境变量说明。

## 验证

- `uv run ruff check .`：通过。
- `uv run pytest -q`：601 passed, 1 skipped（3 分 56 秒）。
- `cd frontend && pnpm typecheck && pnpm test && pnpm build`：typecheck 通过；42 文件 / 321 测试通过；build 成功（1.11 s）。
- 未修改沙箱代码；沙箱只做本机测量（starter 构建+验证 2.45–3.50 s，Chromium 预热 launch ≈ 0.19–0.20 s，固定 settle 0.5 s），未运行 `builder_sandbox npm test`。

## 建议未做项（按收益/风险排序）

1. **沙箱复用 Chromium 进程**：每请求约省 0.4 s（总耗时 13%–17%）；需处理崩溃重建、并发 context 隔离、进程退出清理，风险中等，未做。
2. **沙箱 node_modules 快照/硬链接**：按 lockfile 哈希复用离线安装结果，可能再省 0.5–1 s；需处理平台二进制与磁盘配额。
3. **owner 鉴权查询缓存或并入业务查询**：所有登录接口仍固定 1 条 `SELECT owners`；短 TTL 缓存需处理删除/DB 重置/多副本失效，收益每请求约 0.3–0.5 ms，风险高于本轮改动。
4. **POST 消息 token 预算查询合并**：`_usage_rows` + `Policy` 2→1 条；语义/测试风险中等。
5. **消息列表附件查询按需跳过/合并**：4→3 条 SQL（无附件场景）。
6. **SSE 轮询优化**：当前每连接每 0.5 s 一次短 Session 查询；可评估空闲退避（改变事件延迟语义，需产品确认）或 LISTEN/NOTIFY。
7. **前端入口拆包**：`TooltipProvider` 移出入口约省 13 KB gzip，但会增加页面异步依赖/延迟，收益有限。
8. **性能门禁**：在独立低负载 runner 上定时运行，断言 SQL 条数与响应字节（确定性），不把延迟阈值设为硬门禁。

## 限制

- 共享 8 核 macOS 主机，负载在 10–36 波动，延迟重复运行差异 2–4 倍；本文延迟只作方向性参考，SQL/字节/错误率为确定性结果。
- 压测通过环境变量调高限流阈值（中间件保留），避免每端点 300+ 样本触发 429；与第一轮旧提交结果不能直接横比（当前 `main` 新增了限流与等功能）。
- 单进程 uvicorn、本地 PostgreSQL、无真实 LLM、无浏览器级 Lighthouse 测量；压缩字节按应用 `content-length` 计，不含 Ingress/TLS/网络层。
- 未验证生产 Ingress 是否已启用 gzip/brotli；应用层压缩与 Ingress 重复压缩需在部署时确认。
