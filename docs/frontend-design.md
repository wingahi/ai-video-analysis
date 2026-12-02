# AI 视频人物分析系统 前端设计

| 项目 | 内容 |
|------|------|
| 文档版本 | V1.3 |
| 编制日期 | 2026-11-30 |
| 技术栈 | Vue 3（`<script setup>`）+ Vite + Element Plus + Pinia + Vue Router + Axios |
| 接口基线 | [接口设计 V1.7](api-design.md) |
| 需求基线 | [需求分析文档 V0.8](requirements-analysis.md) |
| 范围 | 页面清单、导航、权限点、登录与 Token、报告/证据 URL 配合、后端补充接口、工程结构 |

> 本文记录前端设计、页面契约与实现约定；源码位于 `frontend/`。所有页面均使用真实后端接口，不使用假数据；空态与异常态必须显式呈现。

---

## 1. 技术选型与工程结构

### 1.1 选型

| 能力 | 选型 | 说明 |
|------|------|------|
| 框架 | Vue 3 最新版 | Composition API + `<script setup>` |
| 构建 | Vite | 开发代理 `/api` → 后端 18000 |
| UI | Element Plus | 表格、表单、抽屉、上传、分页 |
| 状态 | Pinia | 会话、任务轮询、字典缓存 |
| 路由 | Vue Router | 基于 `meta.permission` 的路由守卫 |
| 请求 | Axios | 统一错误包络、401/403、请求 ID |
| 图表 | ECharts | 仅仪表盘/统计使用 |

### 1.2 推荐目录（前后端分离）

```text
ai-video-analysis/
├── backend/
│   ├── app/
│   ├── tests/
│   ├── alembic/
│   ├── alembic.ini
│   ├── pyproject.toml
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── api/            # 按后端资源拆分的请求模块
│   │   ├── components/     # 通用组件（状态徽标、证据查看器、任务进度）
│   │   ├── composables/    # useTaskPolling、useEvidenceUrls、usePermission
│   │   ├── layouts/        # 侧边导航 + 顶栏
│   │   ├── router/         # 路由与守卫
│   │   ├── stores/         # session、task、dict
│   │   ├── views/          # 页面
│   │   ├── styles/
│   │   └── main.ts
│   ├── index.html
│   ├── package.json
│   ├── vite.config.ts
│   └── Dockerfile
├── deploy/
│   ├── docker-compose.yml
│   └── .env.example
└── docs/
```

- 后端唯一入口为 `backend/app/main.py`，前端唯一入口为 `frontend/index.html`；不保留第二套启动方式。
- 迁移时保持 `app` 包名不变（`backend/app`），Docker/CI 只改工作目录。

---

## 2. 角色与权限点

### 2.1 角色映射

| 角色 | 说明 | 后端 scope |
|------|------|-----------|
| 审核员 `reviewer` | 查看任务与报告、处理人工复核、刷新证据 | `tasks:read`、`tasks:write` |
| 运营 `operator` | 创建/取消/重试任务、管理直播源、导出 | `tasks:read`、`tasks:write` |
| 管理员 `admin` | 运营权限 + Webhook 密钥、删除视频、评测运行与校准 | `tasks:read`、`tasks:write`、`videos:delete`、`admin` |
| 只读 `viewer` | 仅查看任务与报告 | `tasks:read` |

> 权限完全由后端 scope 决定；前端只做展示控制，不作为安全边界。

### 2.2 权限点

| 权限点 | 对应能力 | 需要的 scope | 涉及页面 |
|--------|----------|--------------|----------|
| `task:create` | 上传/URL 创建任务 | `tasks:write` | 新建任务 |
| `task:read` | 任务列表/详情/阶段 | `tasks:read` | 任务列表、任务详情 |
| `task:cancel` | 取消任务 | `tasks:write` | 任务详情 |
| `task:retry` | 重试失败任务 | `tasks:write` | 任务详情 |
| `report:read` | JSON/HTML/PDF 报告 | `tasks:read` | 报告页 |
| `evidence:refresh` | 刷新证据签名 URL | `tasks:read` | 报告页 |
| `finding:review` | 人工复核结论 | `tasks:write` | 复核工作台 |
| `task:export` | JSONL 导出 | `tasks:read` | 任务列表 |
| `stream:manage` | 创建/停止直播源 | `tasks:write` | 直播管理 |
| `video:delete` | 删除视频与关联数据 | `videos:delete` | 任务详情 |
| `admin:webhook` | 回调密钥轮换 | `admin` | 系统设置 |
| `rulepack:read` | 已移除（知识库外置，前端不再有规则包页） | - | - |
| `scoring:read` | 评分样本/校准历史查询 | `tasks:read` | 评分校准（只读） |
| `scoring:write` | 新增/导入/删除评分样本 | `tasks:write` | 评分校准 |
| `scoring:calibrate` | 计算/启用/停用校准 | `admin` | 评分校准 |
| `eval:read` | 评测集/运行/报告查询 | `tasks:read` | 评测平台 |
| `eval:manage` | 建评测集、导入/删除标注 | `tasks:write` | 评测平台 |
| `eval:run` | 触发离线评测 | `admin` | 评测平台 |

---

## 3. 导航结构

```text
工作台（/）
├── 总览 Dashboard            permission: task:read
├── 任务
│   ├── 任务列表 /tasks        permission: task:read
│   ├── 新建任务 /tasks/new    permission: task:create（按钮级控制）
│   └── 任务详情 /tasks/:id    permission: task:read
│       ├── 概览与阶段
│       ├── 报告（JSON/HTML/PDF）
│       ├── 证据查看
│       └── 人工复核
├── 复核工作台 /review         permission: finding:review
├── 直播管理 /streams          permission: task:read（操作需 stream:manage）
├── 判定门禁（无独立页，任务/直播内选择）
├── 评分校准 /calibration      permission: scoring:read（写操作需 scoring:write，校准需 scoring:calibrate）
├── 评测平台 /eval             permission: eval:read（标注管理需 eval:manage，运行需 eval:run）
└── 系统设置 /settings         permission: admin:webhook
    └── Webhook 密钥
```

- 顶栏：当前租户、当前角色、Token 状态、退出登录。
- 侧栏按权限点过滤；无权限路由直接 403 页面，不发请求。

---

## 4. 页面清单

### 4.1 登录页 `/login`

| 项 | 内容 |
|----|------|
| 目标用户 | 全部 |
| 核心操作 | 输入 Bearer Token（或企业 SSO 占位）；校验并写入会话 |
| 依赖接口 | `GET /api/v1/me`；登录即校验 Token 与 scope，失败直接提示，不做业务接口探测 |
| 空态 | 首次进入显示说明与 Token 获取方式 |
| 异常态 | 401 提示 Token 无效；403 提示无访问权限；网络错误可重试 |

### 4.2 总览 `/`

| 项 | 内容 |
|----|------|
| 目标用户 | 运营、管理员 |
| 核心操作 | 查看任务状态分布、失败错误码 Top、近 7 天任务量、直播源状态 |
| 依赖接口 | `GET /api/v1/tasks`（分页拉取 + 前端聚合）；`GET /api/v1/streams` |
| 空态 | 无任务时展示引导“创建第一个任务” |
| 异常态 | 接口失败显示错误包络 `requestId` 与重试按钮；不使用占位数字 |

### 4.3 任务列表 `/tasks`

| 项 | 内容 |
|----|------|
| 目标用户 | 审核员、运营 |
| 核心操作 | 按状态筛选、分页、跳转详情、导出 JSONL、创建任务 |
| 依赖接口 | `GET /api/v1/tasks?status&page&size`；`GET /api/v1/tasks/export` |
| 空态 | 表格空态 + “新建任务” |
| 异常态 | 403 显示无权限；500 显示 `error.code`/`requestId`；导出失败保留当前筛选 |

### 4.4 新建任务 `/tasks/new`

| 项 | 内容 |
|----|------|
| 目标用户 | 运营 |
| 核心操作 | 上传文件或填写 URL；选择档位、优先级、判定门禁、回调地址；提交后可复制 taskId |
| 依赖接口 | `POST /api/v1/tasks`（multipart 或 JSON）；`GET /api/v1/rule-packs` |
| 空态 | 未选择源时禁用提交 |
| 异常态 | 413 文件过大、415/422 格式不支持、409 幂等冲突、网络失败；逐项映射后端错误码，不吞错 |

### 4.5 任务详情 `/tasks/:id`

| 项 | 内容 |
|----|------|
| 目标用户 | 审核员、运营 |
| 核心操作 | 查看状态/进度/阶段耗时/错误码；取消、重试、打开报告、删除视频（`videos:delete`） |
| 依赖接口 | `GET /api/v1/tasks/{id}`（含 `stages[]`、`error`）；`POST /cancel`；`POST /retry`；`DELETE /api/v1/videos/{videoId}` |
| 空态 | 任务创建后立即展示 `QUEUED` 与 0% |
| 异常态 | `FAILED` 时显著展示 `error.code` + 建议动作（重试/检查源）；`CANCELLED` 只读；轮询失败退避并提示 |

轮询策略：`QUEUED`/处理中每 2 秒轮询，连续失败指数退避至 30 秒；进入 `COMPLETED`/`FAILED`/`CANCELLED` 停止轮询。

### 4.6 报告页 `/tasks/:id/report`

| 项 | 内容 |
|----|------|
| 目标用户 | 审核员、运营 |
| 核心操作 | 查看结论、违规项、人物、质量五维；切换 JSON/HTML/PDF；刷新证据 URL |
| 依赖接口 | `GET /api/v1/tasks/{id}/report?format=json|html|pdf`；`POST /api/v1/evidence/url` |
| 空态 | 任务未 `COMPLETED` 时显示“报告未就绪”并返回详情；不渲染空白报告 |
| 异常态 | 409 `REPORT_NOT_READY`；404 `REPORT_NOT_FOUND`（FAILED 任务）；403；PDF 渲染失败显示后端错误码 |

> HTML/PDF 接口需要 `Authorization` 头，不能直接 `window.open`。前端用 Axios 携带 Token 取回 `text/html` 或 `blob`，再通过 Blob URL 新窗口打开 / 下载；PDF 文件名取 `Content-Disposition`。

### 4.7 复核工作台 `/review`

| 项 | 内容 |
|----|------|
| 目标用户 | 审核员 |
| 核心操作 | 按任务查看 findings，提交 `PASS/REVIEW/REJECT` 与理由 |
| 依赖接口 | `GET /api/v1/tasks/{taskId}/findings?humanDecision&severity&page&size`；`PATCH /api/v1/tasks/{taskId}/findings/{findingId}` |
| 空态 | 无待复核项时提示“暂无命中结论” |
| 异常态 | 409 已被他人复核时刷新当前项；403 无 `tasks:write`；提交失败保留草稿 |

### 4.8 直播管理 `/streams`

| 项 | 内容 |
|----|------|
| 目标用户 | 运营 |
| 核心操作 | 创建 RTSP/HTTP 源、查看切片与任务、停止源 |
| 依赖接口 | `POST /api/v1/streams`；`GET /api/v1/streams`；`GET /api/v1/streams/{id}`；`POST /api/v1/streams/{id}/stop` |
| 空态 | 无直播源时引导创建；说明切片默认 30 秒 |
| 异常态 | 422 URL 协议/切片长度非法；`ERROR` 状态展示 `lastError` 与连续失败次数；停止重复 409 |

### 4.9 判定门禁（无独立页面）

规则/知识正文由外部 wgh-rag-system 维护，本系统不提供规则包页面或接口。

- 新建任务与直播源仅提供两个静态门禁目录选项：`rp_community_v1`、`rp_ecommerce_v1`。
- 目录元数据来自前端常量 `src/constants/judgingProfiles.ts`，不请求后端规则接口。
- 导入外部知识库的 PDF/Markdown 与窗口绑定步骤见 `knowledge-base/README.md`。

### 4.10 系统设置 `/settings`

| 项 | 内容 |
|----|------|
| 目标用户 | 管理员 |
| 核心操作 | 查看/轮换 Webhook 密钥（双密钥重叠 7 天） |
| 依赖接口 | 现有 admin webhook 密钥接口 |
| 空态 | 无密钥时提示创建 |
| 异常态 | 403 无 `admin`；409 轮换重叠冲突；密钥只在创建时展示一次 |

### 4.11 评分校准 `/calibration`

| 项 | 内容 |
|----|------|
| 目标用户 | 审核员（录入）、管理员（校准） |
| 核心操作 | 查看当前生效校准；为已完成任务录入人工总分/等级/五维分；批量粘贴 JSON 导入；计算校准、启用、停用；查看历史校准指标 |
| 依赖接口 | `GET /api/v1/scoring/calibrations/active`；`GET/POST /scoring/samples`；`POST /scoring/samples/batch`；`DELETE /scoring/samples/{id}`；`POST /scoring/calibrations`；`GET /scoring/calibrations`；`POST /scoring/calibrations/{id}/activate`；`POST /scoring/calibrations/deactivate` |
| 空态 | 无生效校准显示“未启用校准（RULE 模式）”；无样本显示“暂无人工标注，请先在任务报告页录入” |
| 异常态 | 409 `SAMPLE_TASK_NOT_READY` 提示该任务未完成；422 `CALIBRATION_INSUFFICIENT_SAMPLES` 展示 `details.minSamples` 与当前数量；批量导入逐条展示 `errors[]`，不整体回滚 |

交互约定：

- 样本表格列：任务 ID、标注人、总分、等级、维度分、来源、创建时间、操作（删除）。
- 新增/导入后刷新列表；校准计算成功后新增记录为 `COMPUTED`，需显式“启用”才影响后续任务。
- 启用/停用按钮仅 `scoring:calibrate` 可见；点击二次确认。
- 校准指标展示 `baselineMae`、`calibratedMae`、`maeImprovement`、`spearman`、`gradeAgreement`，不展示任何前端计算的替代指标。

### 4.12 评测平台 `/eval`

| 项 | 内容 |
|----|------|
| 目标用户 | 管理员、算法/质量同学 |
| 核心操作 | 创建评测集；导入人工标注（`violations` JSON）；运行离线评测；查看运行指标；下载 Markdown 报告 |
| 依赖接口 | `GET/POST /api/v1/eval/datasets`；`GET /eval/datasets/{id}`；`GET/POST /eval/datasets/{id}/samples`；`DELETE /eval/datasets/{id}/samples/{sampleId}`；`POST /eval/datasets/{id}/runs`；`GET /eval/runs`；`GET /eval/runs/{id}`；`GET /eval/runs/{id}/report` |
| 空态 | 无评测集引导创建；数据集无样本时禁用“运行评测”并提示先导入标注 |
| 异常态 | 409 `EVAL_DATASET_EXISTS`；422 `EVAL_DATASET_EMPTY`；409 `EVAL_TASK_NOT_READY` 指出具体 taskId；422 `EVAL_RUN_FAILED` 展示后端 error 与 requestId |

交互约定：

- 左侧评测集列表，右侧样本与运行记录；样本行展示 `split`、标注人、`violations` 摘要（类目/子类/严重度/时间范围）。
- 导入支持 JSON 数组；前端仅做结构校验（必填字段、`endMs >= startMs`），语义校验以后端为准。
- 运行完成后展示整体 P/R/F1、严重度准确率与逐类目指标；`reportKey` 存在时提供“下载报告”（携带 Token 以 Blob 下载）。
- 不内置任何示例标注或默认指标；样本为空、报告缺失时保持空态并说明原因。

---

## 5. 登录与 Token 处理

1. 登录页提交 Token，调用 `GET /api/v1/me` 获取 `tenantId` 与 `scopes`（后端补充；未提供前用一次 `GET /api/v1/tasks?size=1` 探测）。
2. Token 存 `sessionStorage`（关闭标签即失效），不写 `localStorage`、不写 URL、不落日志。
3. Axios 请求拦截器注入 `Authorization: Bearer <token>` 与 `X-Request-Id`（前端生成 `req_` + UUID）。
4. 响应拦截器：
   - 401 → 清空会话并跳转 `/login`，提示“登录已失效”；
   - 403 → 展示 `FORBIDDEN`，不重试；
   - 429 → 读取 `Retry-After`，倒计时后允许重试；
   - 其他错误 → 统一展示 `error.code`、`error.message`、`requestId`。
5. 路由守卫：未登录跳 `/login`；`meta.permission` 不在 `scopes` 映射内 → `/403`。
6. 退出登录清空 Pinia、`sessionStorage`、轮询定时器。

> 当前后端无 refresh token 机制；Token 过期即重新登录，前端不实现静默续期。

---

## 6. 与报告/证据 URL 接口的配合

1. 报告 JSON：`GET /api/v1/tasks/{id}/report`，直接渲染 `decision`、`violations[]`、`persons[]`、`quality`、`processing`。
2. HTML/PDF：`format=html` 直接新窗口打开；`format=pdf` 以 `responseType: "blob"` 下载，文件名取 `Content-Disposition`。
3. 证据：报告只含对象键（`evidence.keyframes[]`）。页面打开报告后调用 `POST /api/v1/evidence/url` 批量换取 15 分钟签名 URL。
4. URL 管理：`useEvidenceUrls` 记录 `expiresAt`，到期前 60 秒自动刷新；刷新失败时图片显示“证据已过期，点击刷新”，不展示破图。
5. 只允许刷新当前任务前缀 `tasks/{taskId}/` 的键；前端不拼接、不猜测对象键。
6. 签名 URL 不写入前端日志、不持久化；复制链接仅当前会话可用。

---

## 7. 后端接口补充（已落地）

| 接口 | 用途 | 状态 | 说明 |
|------|------|------|------|
| `GET /api/v1/me` | 返回 `tenantId`、`scopes`、`tokenId` | 已实现 | 前端登录与导航权限依赖；`tokenId` 为 Token 哈希前缀 |
| `GET /api/v1/tasks/{taskId}/findings` | 复核工作台分页拉取 | 已实现 | 支持 `humanDecision`、`severity` 筛选与分页 |
| `GET /api/v1/rule-packs` | 已移除；改用前端静态门禁目录 | - | - |
| `GET /api/v1/stats/overview` | 总览聚合 | 未实现 | 前端基于任务列表前 100 条本地聚合，超出时显式提示 |
| `GET /api/v1/streams/{id}/segments?page` | 直播切片分页 | 未实现 | 当前详情最多返回 50 条，页面按此展示 |

> 已实现接口同步写入 [api-design.md](api-design.md) 第 3.8、3.9、3.13、3.14 节与第 10 节路径摘要。

---

## 8. 空态、异常态与可用性约定

- 所有列表：加载骨架、空态、错误态三态齐全；错误态展示 `requestId` 便于排查。
- 所有写操作：按钮 loading + 防重复提交；失败保留表单内容。
- 任务状态徽标：`QUEUED`/处理中/`COMPLETED`/`FAILED`/`CANCELLED` 固定色，`FAILED` 附错误码。
- 不使用“演示数据”“静态截图”填充页面；接口未就绪时明确提示。
- 大列表分页，默认 20 条；导出走流式下载，不在前端拼 JSON。

---

## 9. 前后端联调与运行

1. 后端补齐 `GET /api/v1/me`、findings 列表与 rule-packs 列表，并同步接口文档（已完成）。
2. 前端搭建布局、登录、路由守卫与 Axios 封装（已完成）。
3. 打通任务列表/详情/新建（含轮询与错误码映射）（已完成）。
4. 打通报告 JSON/HTML/PDF 与证据 URL 刷新（HTML/PDF 经鉴权请求转 Blob 打开）（已完成）。
5. 打通复核工作台、直播管理与 Webhook 密钥（已完成）；规则包页面已按“知识库外置”移除。
6. 目录重组为 `backend/`、`frontend/`、`deploy/`，Compose 增加 frontend 服务（已完成）。

运行方式：

```bash
# 后端（backend/）
cd backend
uvicorn app.main:app --reload --port 18000

# 前端（frontend/），Vite 代理 /api → 127.0.0.1:18000
cd frontend
npm install
npm run dev

# 一体化部署（deploy/）
cd deploy
cp .env.example .env
docker compose up --build
```

- 前端地址 `http://localhost:15173`（开发）或 `http://localhost:18080`（Compose 中的 nginx，根路径 302 到 `/video-analysis/`）。
- 统一入口 `http://localhost:18088/video-analysis/`：构建基路径为 `/video-analysis/`（`VITE_BASE`），Axios `baseURL` 为 `/video-analysis`（`VITE_API_BASE_URL`，业务路径以 `/api/v1` 开头，拼接后即 `/video-analysis/api/v1/...`）；路由使用 `createWebHistory(import.meta.env.BASE_URL)`，401 跳转同样带基路径，深链由 nginx SPA 回退。
- 生产环境中 nginx 将 `/video-analysis/api/` 反向代理到容器内 `api:8000/api/`，无需 CORS。
- 宿主机端口已避开 wgh-rag-system 占用的 8080/8000/5173/9090/5432/6379：前端 18080、API 18000、PostgreSQL 15432、Redis 16379、统一入口 18088。

---

## 10. 报告与新增页面的展示细则

1. **报告页**新增区块：
   - 「说话人」表格：`speakerId`、`speakingMs`、`speakingRatio`、`turnCount`；无说话人数据时显示“本任务无说话人分离结果”，不隐藏区块标题。
   - `quality.scoringMode` 为 `CALIBRATED` 时展示校准 ID 与“已校准”标签；为 `RULE` 时展示“规则评分”。
   - `processing.scoringMode`/`calibrationId` 放在处理信息区，供审计对照。
   - 人物观察中的 `gesture.fineGrained[]` 以标签形式展示手势名与置信度，`UNKNOWN` 不展示。
2. **校准页**与**评测页**共用统一错误包络渲染：`error.code` + `error.message` + `requestId`；4xx 保留表单输入，5xx 提供重试。
3. 两个页面均为 `tasks:read` 可读；写按钮按 permission 隐藏，但后端仍是唯一权限边界。
4. 校准与评测数据均来自真实任务与人工录入；前端不提供“生成示例数据”“一键填充”能力。
5. 评测报告下载必须携带 `Authorization`（Blob 方式），不得直接把接口 URL 放入 `<a href>`。
