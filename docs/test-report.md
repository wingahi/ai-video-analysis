# 端到端测试报告

| 项目 | 内容 |
|------|------|
| 报告版本 | V1.0 |
| 执行日期 | 2026-12-01 |
| 用例文档 | [test-cases.md](test-cases.md) V1.0 |
| 环境 | Docker Compose；PostgreSQL 15、Redis；api/worker/scheduler/frontend；本地对象存储；CPU 版 torch |
| 鉴权 | 本报告历史用例使用 `AUTH_TOKEN_MODE=parse_only`；2026-12-01 起 Compose 默认 `AUTH_TOKEN_MODE=jwt`（与 wgh-rag-system 共享密钥），见第 5 节复验 |
| ASR | `ASR_MODEL=small`，兜底链关闭；`HF_ENDPOINT=https://hf-mirror.com` |
| 已知限制 | `WGH_RAG_API_KEY` 为空；`HF_TOKEN` 为空 |

## 1. 结果汇总

| 指标 | 数值 |
|------|------|
| 用例总数 | 35 |
| 通过 | 28 |
| 失败 | 0 |
| 跳过/未执行 | 7 |
| 执行通过率 | 100%（28/28） |
| 全量覆盖率 | 80%（28/35） |
| 阻断性缺陷 | 0（发现的 3 个阻断问题已修复） |

失败项：无。
跳过项：`TC-AUTH-04`、`TC-TASK-05`、`TC-RAG-01`、`TC-WEB-04`、`TC-WEB-05`、`TC-WEB-12`、`TC-WEB-13`。

## 2. 详细结果

### 2.1 鉴权与基础

| 编号 | 结果 | 实际现象 | 证据 |
|------|------|----------|------|
| TC-AUTH-01 | 通过 | 无 Token 返回 401 `UNAUTHORIZED` | `logs/me_noauth.json` |
| TC-AUTH-02 | 通过 | 示例 JWT 返回 200，`tenant=default`，含 `admin` | 总览页显示租户 default、角色管理员 |
| TC-AUTH-03 | 通过 | `not-a-jwt` 返回 401 `invalid JWT`，requestId `req_09b995ae3469439b` | `logs/me_bad.json` |
| TC-AUTH-04 | 跳过 | 未预置“只读 scope”Token，避免轮换容器 | - |
| TC-AUTH-05 | 通过 | `/readyz` 返回 `authMode=parse_only`、`authWarning` 非空；启动日志有 `auth_parse_only_enabled` | `logs/readyz2.json` |
| TC-HEALTH-01 | 通过 | `GET /healthz` 200 | 直接访问 localhost:18000 |
| TC-HEALTH-02 | 通过 | `/readyz` 200，`missing=[]` | `logs/readyz2.json` |

说明：`/healthz`、`/readyz` 未被 nginx 反代，经 18080 访问会落到 SPA，因此健康检查走 18000；业务接口全部经 18080 验证。

> 端口重编号（2026-12-01）：API 8000→18000、前端 8080→18080、PostgreSQL 5432→15432、Redis 6379→16379；下列历史证据文件中的地址仍为旧端口。

### 2.2 规则包与任务链路

| 编号 | 结果 | 实际现象 | 证据 |
|------|------|----------|------|
| TC-RULE-01 | 通过 | 2 个规则包，`rp_community_v1`/`rp_ecommerce_v1` 各 10 条规则 | 规则包页显示 2 条；接口返回 ruleCount=10 |
| TC-TASK-01 | 通过 | 上传 `com_illegal_01.mp4` 创建任务，202，taskId `task_20261201_022007_2190a96a` | `logs/task_create4.json` |
| TC-TASK-02 | 通过 | 阶段 INGESTING→PREPROCESSING→TRANSCRIBING，progress 0→45 | `logs/t4_final.json` 的 stages |
| TC-TASK-03 | 通过 | 终态 `FAILED`，`DIARIZATION_UNAVAILABLE`：`HF_TOKEN is required to download the pyannote diarization model` | `logs/t4_final.json` |
| TC-TASK-04 | 通过 | 任务列表包含 5 条任务，显示失败状态与错误码入口 | 浏览器任务列表页 |
| TC-TASK-05 | 跳过 | 未执行幂等重复创建 | - |
| TC-TASK-06 | 通过 | 对失败任务调用 retry 返回 202 并重新入队 | `logs/retry.json` |
| TC-RAG-01 | 跳过（已知） | 任务在 TRANSCRIBING 因缺少 `HF_TOKEN` 失败，未进入 JUDGING；`WGH_RAG_API_KEY` 仍为空，JUDGING 预期失败分支未触达 | - |

任务耗时（API 创建任务）：

| 阶段 | 结果 | 耗时 |
|------|------|------|
| INGESTING | SUCCESS | 约 0.02s |
| PREPROCESSING | SUCCESS | 约 0.67s |
| TRANSCRIBING | FAILED | 约 155s（含 small 模型下载与 CPU 转写） |

### 2.3 对象存储、报告与评测

| 编号 | 结果 | 实际现象 | 证据 |
|------|------|----------|------|
| TC-OBJ-01 | 通过（脚本级） | 本地存储有效签名可校验、篡改签名失败、前缀删除生效 | `LocalObjectStore` 自测输出 |
| TC-OBJ-02 | 通过（脚本级） | 过期 `expires` 校验失败 | 同上 |
| TC-REPORT-01 | 通过 | 失败任务报告接口 409 `REPORT_NOT_READY`，requestId `req_9177eef570764ac3` | `logs/report.json` |
| TC-SCORE-01 | 通过 | 无样本校准 422 `CALIBRATION_INSUFFICIENT_SAMPLES`，`required=10` | `logs/calib.json` |
| TC-EVAL-01 | 通过 | 创建评测集 201，id `evalds_20261201_020812_741e6fd2` | `logs/eval_create.json` |
| TC-EVAL-02 | 通过 | 空评测集运行 422 `EVAL_DATASET_EMPTY` | `logs/eval_run.json` |
| TC-EVAL-03 | 通过 | 评测集/评测运行列表 200，空列表不报错 | `logs/eval_list.json`、`logs/eval_runs.json` |

对象存储用例未通过 HTTP 端到端验证（失败任务未产生可下载对象），以模块自测覆盖签名/过期/前缀删除语义。

### 2.4 前端页面

| 编号 | 结果 | 实际现象 |
|------|------|----------|
| TC-WEB-01 | 通过 | JWT 登录后跳转总览，租户 default/管理员，刷新保持登录 |
| TC-WEB-02 | 通过 | 总览统计、最近任务、失败错误码 Top 正常渲染，3 个 XHR 均 200 |
| TC-WEB-03 | 通过 | 浏览器上传 `com_illegal_01.mp4`（126411 字节）创建任务，banner 显示 `task_20261201_022550_db6270c1 已进入队列` |
| TC-WEB-04 | 跳过 | 未在浏览器打开该任务详情页；任务状态与阶段由 API 验证 |
| TC-WEB-05 | 跳过 | 报告页浏览器验证失败（viewport 未就绪）；接口 409 与前端 `REPORT_NOT_READY` 分支已静态确认 |
| TC-WEB-06 | 通过 | 复核工作台正常渲染，0 条数据空态 |
| TC-WEB-07 | 通过 | 任务列表“导出 JSONL”请求 `/api/v1/tasks/export` 返回 200 |
| TC-WEB-08 | 通过 | 直播管理页正常渲染 |
| TC-WEB-09 | 通过 | 规则包页显示 2 个规则包 |
| TC-WEB-10 | 通过 | 评分校准页正常渲染，0 条样本空态 |
| TC-WEB-11 | 通过 | 评测平台页正常渲染，评测集列表可见 |
| TC-WEB-12 | 跳过 | 未执行 sessionStorage 清除后的跳转验证 |
| TC-WEB-13 | 跳过 | 未执行不存在任务详情的 404 页面验证 |

## 3. 执行中发现并修复的问题

| # | 问题 | 现象 | 修复 |
|---|------|------|------|
| 1 | multipart 文件未识别 | 浏览器/接口上传返回 `INVALID_REQUEST · file is required when source.type=upload` | `tasks.py` 同时接受 FastAPI 与 Starlette 的 `UploadFile` 类型 |
| 2 | worker 不消费队列 | 任务长期 QUEUED，Redis 中 `dramatiq:tasks.cpu` 不消费；日志显示只声明 `default` | `worker.py` 显式 `declare_queue("tasks.cpu")`/`("tasks.gpu")`；compose 参数改为 `--queues=tasks.cpu` 且置于模块之前 |
| 3 | worker 健康检查错误 | 继承镜像的 `/healthz` 探测 8000（api 端口），worker 长期 unhealthy | compose 增加 worker 专属探针：检查 PID1 为 dramatiq 进程 |
| 4 | ASR 默认模型过重 | `large-v3` 在 CPU 上下载/转写慢 | 默认改 `small`，新增可选兜底链 `ASR_FALLBACK_ENABLED`/`ASR_FALLBACK_MODELS` |
| 5 | MinIO 镜像不可拉取 | Docker Hub EOF、多个镜像源均失败 | 对象存储改为本地共享卷 + HMAC 签名下载，保留 S3 后端 |

## 4. 已知限制与未覆盖项

1. `HF_TOKEN` 为空，pyannote 说话人分离在 TRANSCRIBING 阶段失败，任务无法进入 JUDGING；`WGH_RAG_API_KEY` 为空导致的 JUDGING 预期失败未被实际触达。
2. 报告页、任务详情页、权限跳转、404 页面未完成浏览器验证（浏览器会话异常/预算）。
3. 校准需至少 10 条真实人工标注，评测需真实标注样本；本次只验证空态与错误码，未产出指标。
4. 训练平台仅验证代码入口存在，未执行训练（按设计不产出训练结果）。
5. 本报告中的任务均以 `FAILED` 结束，未产出完整报告。
6. 自 2026-12-01 起规则包接口/页面/种子已移除（知识库改由外部维护），本报告中的规则包页结果仅代表当时版本。
7. 自 2026-12-01 起宿主机端口重编号（前端 18080、API 18000、PostgreSQL 15432、Redis 16379、统一入口 18088），旧端口记录不再适用。

## 5. 端口重编号 / 统一入口 / Token 互通复验（2026-12-01）

### 5.1 端口与入口

| 项 | 结果 |
|----|------|
| `GET http://localhost:18088/` | 302 → `http://localhost:18088/video-analysis/` |
| `GET /video-analysis/`、`/video-analysis/tasks`、`/video-analysis/assets/*.js` | 200 / 200 / 200 |
| `GET /video-analysis/api/v1/me`（wgh admin Token） | 200，`tenantId=default`，scopes `admin/tasks:read/tasks:write/videos:delete` |
| `GET /rag-system/`、`/rag-system/login`、`/rag-system/assets/*.js` | 200 / 200 / 200 |
| `POST /rag-system/api/auth/login`、`GET /rag-system/api/auth/me` | 200 / 200 |
| `POST /rag-system/api/chat/windows/999999/stream` | 直连 8080 与入口 18088 同为 200（SSE，网关未缓冲） |
| 经 `/video-analysis/api/v1/tasks` 上传并取消 | 202（taskId 返回）/ 取消 200 |
| 直连 `18080/`、`/video-analysis/`、`/video-analysis/api/v1/me` | 302 / 200 / 200 |
| 直连 `5173`、`8080`、`18000/healthz` | 200 / 401（未带 Token）/ 200 |

### 5.2 Token 互通

wgh admin 登录 Token（`sub=admin`、`userId=16`、`roles=["admin"]`、`tenantId=default`、`pv=2`、`iss/aud=wgh-local`、`tokenType=local`）调用本系统：

| 接口 | 状态 |
|------|------|
| `/api/v1/me` | 200 |
| `/api/v1/tasks` | 200 |
| `/api/v1/streams` | 200 |
| `/api/v1/scoring/calibrations/active` | 200 |
| `/api/v1/scoring/samples` | 200 |
| `/api/v1/eval/datasets` | 200 |
| `/api/v1/eval/runs` | 200 |
| `/api/v1/admin/webhook-keys` | 200 |

- 非 admin（`testB`，viewer）：`/api/v1/me` 200、`/api/v1/tasks` 200、`/api/v1/admin/webhook-keys` **403**。
- 篡改签名 401；过期 Token 401。
- 本系统 `issue_token.py` 签发（`userId=16`、`roles=admin`、`tenant=default`、`pv=2`）调用 wgh `GET /api/auth/me`：**200**，返回 `username=admin` 与 21 项权限。
- 证据文件：`deploy/logs/interop-report.json`。

### 5.3 实机浏览器复验（2026-12-01）

| 场景 | 结果 |
|------|------|
| 打开 `http://localhost:18088/rag-system/` | 渲染 wgh 登录页（重定向 `/rag-system/login?redirect=/kb`），静态资源全部 `/rag-system/assets/*` 200，Console 无错误 |
| `/rag-system/login` 用 `admin/aaaa1111` 登录 | 200，跳转 `/rag-system/kb`，知识库列表正常；无「404 · 页面不存在」 |
| `/rag-system/kb` 刷新 | 保持登录、数据一致；XHR 均为 `/rag-system/api/*` 且 200 |
| 修复前 403 根因 | 浏览器请求带 `Origin: http://localhost:18088`，wgh 的 CORS 白名单仅含 5173，返回 `403 Invalid CORS request`；网关对 `/rag-system/api/` 剥离 `Origin`/`Referer` 后 200 |
| 修复前「页面不存在」根因 | 旧网关将 `/rag-system/` 落到根路径 AIVA 前端，AIVA 路由未匹配显示自身 404；前缀网关重建后不再出现 |

> 说明：wgh 侧无需改代码；但 wgh 后端必须以 `WGH_AUTH_LOCAL_JWT_SECRET`（其 `.env` 中的值）启动，否则每次随机密钥，本系统无法验签。
