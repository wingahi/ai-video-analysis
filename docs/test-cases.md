# 端到端冒烟测试用例

| 项目 | 内容 |
|------|------|
| 文档版本 | V1.0 |
| 适用范围 | 本仓库 `backend/` + `frontend/` + `deploy/` 本地 compose 冒烟 |
| 前置条件 | PostgreSQL 15、Redis 已启动；api/worker/scheduler/frontend 已启动；规则包已种子；`testdata/videos/com_illegal_01.mp4` 存在 |
| 通过标准 | 登录可进入、可创建任务、详情能看到阶段推进、报告页可打开、主要页面无阻断错误 |
| 说明 | `WGH_RAG_API_KEY` 为空导致 `JUDGING` 失败属于已知预期，单独标注，不计缺陷 |

## 0. 鉴权现状

系统**没有账号口令登录**，没有 `user` 表与 `/login` 接口；北向鉴权为 **Bearer Token + scope**，支持三种模式：

| 模式 | 配置 | 行为 |
|------|------|------|
| `jwt`（Compose 默认） | `AUTH_TOKEN_MODE=jwt` | 校验 wgh-rag-system 本地会话凭证：HS256、共享密钥 `AUTH_JWT_SECRET`（= 对方 `WGH_AUTH_LOCAL_JWT_SECRET`）、`iss`/`aud`（默认 `wgh-local`）、`tokenType=local`、`exp`；任一不符返回 401 |
| `registry` | `AUTH_TOKEN_MODE=registry` | Token 必须命中 `API_TOKENS_JSON` 或开发默认 `DEFAULT_API_TOKEN`，使用注册表中的 tenant/scopes |
| `parse_only`（仅 dev/test 显式开关） | `AUTH_TOKEN_MODE=parse_only` | 只 base64 解析 payload 的租户，**不验签、不校验过期**；`APP_ENV=prod` 时禁止 |

- claim 映射：`tenantId`（兼容 `tenant`/`tenant_id`）→ 租户；`scopes`/`scope` claim 直通；`roles` 默认映射 `admin`→全量 scope、`editor`→读写、`viewer`→只读，可用 `AUTH_ROLE_SCOPES_JSON` 覆盖。
- scope：`tasks:read`、`tasks:write`、`videos:delete`、`admin`；`admin` 隐含全部权限。
- 密钥与 `iss`/`aud` 全部由配置注入，不硬编码；`jwt` 模式密钥不足 32 字节时启动失败（fail-closed）。
- 启动日志输出 `auth_token_mode`；`parse_only` 时额外输出 `auth_parse_only_enabled` 警告；`/readyz` 返回 `authMode` 与 `authWarning`。
- 获取真实 Token（wgh-rag-system admin）：

```bash
curl -s -X POST http://localhost:8080/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"aaaa1111"}'
```

- 本系统签发（供对方校验）：`cd deploy && ../backend/.venv/bin/python ../backend/scripts/issue_token.py --sub admin --user-id 16 --roles admin --tenant default --pv 2`。
- `parse_only` 模式示例 JWT（仅测试用，签名故意无效；payload：`tenant=default`、`sub=dev-e2e`、全量 scopes）：

```text
eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ0ZW5hbnQiOiJkZWZhdWx0Iiwic3ViIjoiZGV2LWUyZSIsInNjb3BlcyI6WyJ0YXNrczpyZWFkIiwidGFza3M6d3JpdGUiLCJ2aWRlb3M6ZGVsZXRlIiwiYWRtaW4iXSwiaWF0IjoxNzk2MDAwMDAwLCJleHAiOjIxNDc0ODM2NDd9.dev-signature-not-verified
```

前端登录页直接粘贴 Token 即可（sessionStorage 保存，Axios 自动加 `Authorization: Bearer`）。

## 1. 用例清单

### 1.1 鉴权与基础

| 编号 | 优先级 | 前置 | 步骤 | 预期结果 |
|------|--------|------|------|----------|
| TC-AUTH-01 | P0 | 服务已启动 | `GET /api/v1/me` 不带 Authorization | 401，错误码 `UNAUTHORIZED`，含 `requestId` |
| TC-AUTH-02 | P0 | `AUTH_TOKEN_MODE=jwt`，已用 wgh admin 登录 | `GET /api/v1/me` 带 wgh 签发 Token | 200，`tenant=default`，scopes 含 `admin` |
| TC-AUTH-03 | P1 | 同上 | `GET /api/v1/me` 带 `Bearer not-a-jwt` | 401 `UNAUTHORIZED`，不泄露 Token 信息 |
| TC-AUTH-04 | P1 | `AUTH_TOKEN_MODE=jwt`，已用 wgh `testB`（viewer）登录 | 用 testB Token 读 `GET /api/v1/tasks`，再调 `GET /api/v1/admin/webhook-keys` | 读接口 200；admin 接口 403 `FORBIDDEN` |
| TC-AUTH-05 | P1 | `AUTH_TOKEN_MODE=parse_only`（仅 dev 显式开启） | 调用 `/readyz` 并查看启动日志 | `authMode=parse_only`、`authWarning` 非空；日志含 `auth_parse_only_enabled` |
| TC-AUTH-06 | P0 | jwt 模式 | 篡改 wgh Token 末位后用 `GET /api/v1/me` | 401 `UNAUTHORIZED`（签名校验失败） |
| TC-AUTH-07 | P1 | jwt 模式 | 使用已过期 Token（`exp` 已过） | 401，提示过期 |
| TC-AUTH-08 | P1 | 本系统已配置共享密钥 | `issue_token.py` 签发 Token 调 wgh `GET /api/auth/me` | 200，返回对应用户与 roles |
| TC-AUTH-09 | P0 | jwt 模式，admin Token | 依次调用任务/直播/评分/评测/Webhook 管理 GET 接口 | 全部 200，无 403 |
| TC-HEALTH-01 | P0 | 同上 | `GET /healthz` | 200 |
| TC-HEALTH-02 | P0 | 同上 | `GET /readyz` | 200 且 `ready=true`（本次 `CAPABILITY_DEEP_CHECK=false`，仅校验二进制/模块） |

### 1.2 规则包与任务链路

| 编号 | 优先级 | 前置 | 步骤 | 预期结果 |
|------|--------|------|------|----------|
| TC-KB-01 | P0 | 仓库已生成导入物料 | 检查 `knowledge-base/rp_community_v1.pdf`、`rp_ecommerce_v1.pdf`、对应 `.md` 与 `README.md` 存在且非空 | 文件存在，PDF 可打开，README 含导入与窗口绑定步骤 |
| TC-KB-02 | P0 | 服务已启动 | `GET /api/v1/rule-packs` | 404（接口已移除），不返回本地规则数据 |
| TC-TASK-01 | P0 | 门禁目录可用 | multipart `POST /api/v1/tasks`，`file=testdata/videos/com_illegal_01.mp4`，`rulePackId=rp_community_v1` | 202，返回 `taskId`、`status=QUEUED/CREATED` |
| TC-TASK-02 | P0 | 已创建任务 | 轮询 `GET /api/v1/tasks/{taskId}` | 阶段依次推进（INGESTING→PREPROCESSING→TRANSCRIBING…），`progress` 单调递增，`stageTimings`/`currentStage` 可见 |
| TC-TASK-03 | P0 | 任务进入终态 | 读取任务详情 | 终态为 `FAILED`：`error.code=DIARIZATION_UNAVAILABLE` 或 `DIARIZATION_FAILED`（`HF_TOKEN` 为空）；若已越过转写则可能为 RAG 相关错误；记录实际错误码与耗时 |
| TC-TASK-04 | P0 | 已有任务 | `GET /api/v1/tasks?page=1&size=20` | 200，列表包含该任务，字段含 `currentStage/errorCode` |
| TC-TASK-05 | P1 | 已创建任务 | 使用相同 `Idempotency-Key` 重复创建 | 返回同一任务，不重复入库 |
| TC-TASK-06 | P1 | 已有失败任务 | `POST /api/v1/tasks/{taskId}/retry` | 202 且任务回到可执行阶段；无 RAG Key 时仍会在同一阶段失败 |
| TC-RAG-01 | P1 | 空 `WGH_RAG_API_KEY` | 若任务进入 `JUDGING` | **预期失败**：`RAG_AUTH_FAILED`/`RAG_UNAVAILABLE`，不计缺陷；记录 errorCode/requestId |

### 1.3 对象存储、报告与评测

| 编号 | 优先级 | 前置 | 步骤 | 预期结果 |
|------|--------|------|------|----------|
| TC-OBJ-01 | P0 | 本地对象存储 | 取任务证据签名 URL，篡改 signature 后下载 | 403 `FORBIDDEN`；原 URL 可下载且 `Cache-Control: private` |
| TC-OBJ-02 | P1 | 同上 | 使用过期 `expires` 下载 | 403，不返回对象内容 |
| TC-REPORT-01 | P1 | 任务失败 | `GET /api/v1/tasks/{taskId}/report` | 409 `REPORT_NOT_READY`，不生成空报告 |
| TC-SCORE-01 | P1 | 无评分样本 | `POST /api/v1/scoring/calibrations`（admin） | 422 `CALIBRATION_INSUFFICIENT_SAMPLES`，`details` 含 `required/received` |
| TC-EVAL-01 | P1 | 无评测集 | `POST /api/v1/eval/datasets` 创建 `smoke-community` | 201，返回 `datasetId` |
| TC-EVAL-02 | P1 | 新建空评测集 | `POST /api/v1/eval/datasets/{id}/runs` | 422 `EVAL_DATASET_EMPTY` |
| TC-EVAL-03 | P2 | 空评测集 | `GET /api/v1/eval/datasets`、`GET /api/v1/eval/runs` | 200，空列表不报错 |

### 1.4 前端页面

| 编号 | 优先级 | 前置 | 步骤 | 预期结果 |
|------|--------|------|------|----------|
| TC-WEB-01 | P0 | 前端已启动 | 打开 `/login`，粘贴 wgh admin Token 登录 | 跳转总览；刷新后保持登录；错误 Token 提示并停留登录页 |
| TC-WEB-02 | P0 | 已登录 | 打开总览 | 页面加载无 4xx/5xx 阻断；统计卡片正常渲染或显式空态 |
| TC-WEB-03 | P0 | 已登录 | 新建任务页上传本地样本、选择通用社区规则包、提交 | 提交成功并跳转任务详情，显示任务 ID |
| TC-WEB-04 | P0 | 任务已创建 | 观察任务详情 | 阶段/进度推进；终态失败时展示错误码与消息，不白屏 |
| TC-WEB-05 | P0 | 任务失败 | 打开报告页 | 显示“报告未就绪/任务未完成”，不显示伪造内容 |
| TC-WEB-06 | P1 | 已登录 | 打开复核工作台 | 页面可打开，空态正常 |
| TC-WEB-07 | P1 | 有任务 | 任务列表点击导出 | 下载 JSONL，包含当前列表字段（UI 文案为“导出 JSONL”） |
| TC-WEB-08 | P1 | 已登录 | 打开直播页 | 页面可打开；无直播源时显示空态/提示 |
| TC-WEB-09 | P0 | 已登录 | 打开导航与 `/rule-packs` | 导航无“规则包”；直接访问 `/rule-packs` 无规则包管理页（回退首页/404），控制台无未捕获异常 |
| TC-WEB-10 | P1 | 已登录 | 打开评分校准页 | 显示未启用校准与样本空态；无前端异常 |
| TC-WEB-11 | P1 | 已登录 | 打开评测平台，创建评测集 | 创建成功；空集运行按钮禁用或返回明确错误 |
| TC-WEB-12 | P1 | 已登录 | 手动清除 sessionStorage 后访问任意页 | 自动跳转 `/login`，不出现未捕获异常 |
| TC-WEB-13 | P1 | 已登录 | 打开不存在的任务详情 | 显示 404/错误提示，不白屏 |

### 1.5 统一入口（nginx 18088，按系统前缀）

| 编号 | 优先级 | 前置 | 步骤 | 预期结果 |
|------|--------|------|------|----------|
| TC-GW-01 | P0 | gateway 已启动 | `GET http://localhost:18088/` | 302 → `http://localhost:18088/video-analysis/` |
| TC-GW-02 | P0 | 同上 | `GET /video-analysis/`、深链 `/video-analysis/tasks`、index 内 `/video-analysis/assets/*.js` | 均 200；SPA 回退正常；静态资源可加载 |
| TC-GW-03 | P0 | 同上 | `GET /video-analysis/api/v1/me`（wgh admin Token） | 200，租户 `default`、全量 scope |
| TC-GW-04 | P0 | 同上 | `GET /rag-system/`、深链 `/rag-system/login`、`/rag-system/assets/*.js` | 均 200；资源前缀正确 |
| TC-GW-05 | P0 | 同上 | 经入口 `POST /rag-system/api/auth/login`，再带 Token `GET /rag-system/api/auth/me` | 200，与直连 8080 一致（前缀被剥离） |
| TC-GW-06 | P1 | 同上 | `POST /rag-system/api/chat/windows/999999/stream` | 与直连 8080 相同状态；响应为 SSE，未被网关缓冲 |
| TC-GW-07 | P1 | 同上 | 经 `/video-analysis/api/v1/tasks` 上传测试视频 | 202，返回 taskId；取消 200 |
| TC-GW-08 | P1 | 同上 | `GET /gateway-healthz` | 200 `ok` |
| TC-GW-09 | P0 | 直连端口 | `GET http://localhost:18080/`、`/video-analysis/`、`/video-analysis/api/v1/me` | 302 → 前缀；页面与 API 均 200 |
| TC-GW-10 | P0 | 同上 | 带浏览器头 `Origin: http://localhost:18088`、`Referer: .../rag-system/login` 调 `POST /rag-system/api/auth/login` | 200 并返回 token（网关剥离 Origin/Referer，避免对方 CORS 白名单 403） |
| TC-GW-11 | P0 | 浏览器 | 在 `/rag-system/login` 用 `admin/aaaa1111` 登录，刷新 `/rag-system/kb` | 进入知识库页；刷新保持登录；全部 XHR 为 `/rag-system/api/` 且 200；无「404 · 页面不存在」 |

## 2. 执行记录方式

每条用例记录：`编号 | 通过/失败/跳过 | 实际现象 | 错误码 | requestId | 证据（截图/命令输出）`。
`TC-RAG-01` 固定标记为“预期失败（已知）”，不进入缺陷列表；其余失败按实际影响分级。
