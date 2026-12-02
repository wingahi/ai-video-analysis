# AI 视频人物分析系统 概要设计

| 项目 | 内容 |
|------|------|
| 文档版本 | V1.7 |
| 编制日期 | 2026-11-30 |
| 文档状态 | 设计已评审，已与需求 V0.8、详设 V1.5 对齐 |
| 需求基线 | [需求分析文档 V0.6](requirements-analysis.md)（Q1–Q16 + 第 15 节 8 项评审 + 无降级口径 + 第 16 节扩展能力） |
| 设计范围 | P0 全量、P1 扩展点 |
| 技术栈 | 后端 Python 3.11；前端 Vue 3 + Vite + Element Plus（禁止 Java/JVM/Spring） |
| 关联系统 | wgh-rag-system 2.0.0（OpenAI 兼容 `/v1`） |

### 修订记录

| 版本 | 日期 | 说明 |
|------|------|------|
| V1.0 | 2026-11-30 | 首版概要设计与接口设计 |
| V1.1 | 2026-11-30 | 回填第 15 节 8 项评审：队列、OCR、对象存储、GPU、签名 URL、报告模板、评分、回调密钥 |
| V1.2 | 2026-11-30 | 一致性评审修订：阶段消息与 GPU 路由、`PARTIAL` 终态、RAG 全局并发、单轮判定上限、评分重归一化、对象生命周期按前缀、配置与数据模型对齐需求 V0.4 |
| V1.3 | 2026-11-30 | 取消降级：移除 `PARTIAL`/`degradations`；启动与 `/readyz` 全能力预检；阶段能力不可用即 `FAILED`；GPU 优先与全能力镜像；新增 StreamSupervisor 直播切片（P2-A） |
| V1.4 | 2026-11-30 | 补齐 P1/P2-B：说话人分离、细粒度手势、评分校准、评测/训练平台、真实规则包与合成测试样本；报告 Schema 1.2；数据库镜像统一 PostgreSQL 15 |
| V1.5 | 2026-11-30 | 对象存储支持本地共享卷后端（默认 compose 不再依赖 MinIO）：ObjectStore 抽象不变，签名 URL/过期校验/前缀删除/留存清理语义保持；补充等价与差异说明 |
| V1.6 | 2026-12-01 | 知识库统一由外部 wgh-rag-system 维护：移除本地规则包表/服务/接口/前端页/种子脚本，改为静态判定门禁目录；新增知识库导入 PDF/Markdown 与窗口绑定说明 |
| V1.7 | 2026-12-01 | 宿主机端口重编号（前端 18080、API 18000、PG 15432、Redis 16379、入口 18088）；新增按系统前缀的统一入口；Token 与 wgh-rag-system 互通（HS256 共享密钥、roles→scope 映射） |

---

## 1. 设计依据与范围

### 1.1 设计依据

本设计以 V0.3 需求文档的已确认结论为基线，关键约束如下：

| 编号 | 结论 | 设计影响 |
|------|------|----------|
| Q1 | 通用社区 + 电商广告两个判定门禁目录 | 目录静态内置，P0 预置两项；条款正文在外部知识库 |
| Q2 | 五维质量评分 + 100–300 条人工评分校准 | 评分器可配置权重，权重版本入报告 |
| Q3 | 中文普通话 | ASR/OCR 以中文为主，数据模型保留语言字段 |
| Q4 | 单文件 ≤30 分钟、日 1000 条、峰值 20 并发 | 异步队列 + 无状态 Worker 水平扩展 |
| Q5 | 私有化 + 可选 GPU、CPU 兜底 | 容器化部署，GPU Worker 可选，CPU 档位可用 |
| Q6 | 7/30/180 天留存、删除与审计 P0 | 生命周期任务 + 物理删除 + 审计日志 |
| Q7 | 仅匿名轨迹，不做身份识别/聚类 | 人物数据只保留匿名 ID 与统计特征 |
| Q8 | 报告 Schema 1.0 为内部基线 | 内部模型稳定，下游契约通过适配层转换 |
| Q9 | RAG 资源部分就绪、验收必须真实窗口 | 开发期 mock，验收门禁强制真实 RAG |
| Q10 | P0 纯文本 + 结构化视觉特征 | 不向 LLM 传图；视觉违规由本地模型筛候选 |
| Q11 | 人工复核 P0 留字段、P1 开接口 | `finding` 预留人工结论字段 |
| Q12 | 估算 Token + 算力核算 | 成本表按任务记录估算值，不作账单 |
| Q13 | 仅离线批处理 | 不引入流式采集与实时推理 |
| Q14 | 只输出建议，不建工单/不下架 | Webhook 仅通知，处置在业务侧 |
| Q15 | `MODEL_CITED` + 抽检；不做本地镜像 | 报告标注引用级别；两阶段引用可选 |
| Q16 | RAG 管理员维护窗口 | 本系统只登记窗口配置快照并做变更回归 |

### 1.2 P0 设计范围

- 视频上传/URL 接入、探测、去重、对象存储。
- 场景切分、抽帧、音频提取、ASR。
- 人物检测与匿名跟踪、表情/手势/姿态/视线结构化特征。
- 画面/音频客观质量指标；OCR 为 P1。
- 两个判定门禁目录（通用社区、电商广告）：仅含 ruleId/类目/阈值/引文元数据，静态内置、不落库。
- 知识库由外部 wgh-rag-system 维护；本系统通过附件 SDK 调用绑定知识库的判定窗口，3 轮一致性投票。导入物料见 `knowledge-base/`。
- 违规判定、五维评分、报告、证据、任务 API、Webhook。
- 留存、删除、审计、指标与成本估算。

### 1.3 明确不做

- 人脸身份识别、人脸聚类、跨视频人物关联、生物特征库。
- 规则内容的编辑/审批/发布（在 wgh-rag-system 完成）。
- 自动下架、处罚、工单、申诉。
- 直播/实时流分析（P2 评估）。
- 自研模型训练与微调。

---

## 2. 设计目标与原则

| 原则 | 落地方式 |
|------|----------|
| 结论可追溯 | 每条结论带时间、证据、规则引用、模型/窗口/提示词版本 |
| 失败不降级 | 任何 RAG/LLM/ASR/OCR/视觉异常不得自动 `PASS`，也不得产出部分报告；任务直接 `FAILED` 并返回错误码 |
| 规则外置 | 条款正文在外部 RAG 知识库；本系统只保留门禁目录（白名单/阈值）与任务快照 |
| 模块解耦 | 媒体、感知、规则、判定、报告通过 DTO 与适配器交互 |
| 成本可控 | 分析档位、抽帧降采样、判定窗口数、Token 预算与告警 |
| 隐私优先 | 匿名轨迹、最小化采集、留存到期删除、日志脱敏 |
| 可扩展 | ASR/视觉/OCR/LLM/存储均为可替换适配器 |
| 契约稳定 | 北向 API 版本化、报告 `schemaVersion` 独立演进 |

---

## 3. 系统上下文

```mermaid
flowchart LR
  U[业务系统 / 审核端] -->|REST + Bearer| A[API 服务]
  A --> DB[(PostgreSQL)]
  A --> Q[(Redis 队列)]
  Q --> W[分析 Worker]
  W --> DB
  W --> O[(对象存储)]
  W -->|OpenAI 兼容 /v1| R[wgh-rag-system]
  R -->|检索| K[(外部知识库 wgh-rag)]
  W -->|Webhook| U
  A -->|签名 URL| O
```

**边界说明**：

- 本系统只负责采集、分析和输出结论，不执行处置。
- wgh-rag-system 负责规则存储、检索与 LLM 调用；本系统不直接读取向量库。
- 对象存储保存原始视频、音频、关键帧、报告；数据库只保存结构化元数据与索引。
- 鉴权与 wgh-rag-system 互通：本系统直接校验对方签发的本地会话凭证（HS256、共享密钥、`iss`/`aud`=`wgh-local`、`tokenType=local`、`exp`）；`roles=admin` 映射为全量 scope，`scopes` claim 直通，租户取 `tenantId`。本系统也可按同一结构签发 Token 调用对方接口。

---

## 4. 总体架构

### 4.1 分层架构

```mermaid
flowchart TB
  subgraph Access[接入层]
    API[FastAPI 路由]
    AUTH[鉴权/限流/幂等]
    HOOK[Webhook 管理]
  end

  subgraph App[应用编排层]
    TASK[TaskService]
    ORCH[Orchestrator / StageRunner]
    RETRY[RetryPolicy]
    CANCEL[CancelService]
  end

  subgraph Domain[领域层]
    MEDIA[media 媒体处理]
    PERC[perception 感知分析]
    KNOW[judge 门禁目录/输入构造]
    JUDGE[judge 判定/一致性]
    REPORT[report 评分/报告]
  end

  subgraph Infra[集成与基础设施]
    RAG[RagGateway]
    STORE[ObjectStore]
    DB[(PostgreSQL)]
    QUEUE[(Redis)]
    OBS[observability]
  end

  API --> AUTH --> TASK
  TASK --> ORCH
  ORCH --> MEDIA
  ORCH --> PERC
  ORCH --> KNOW
  ORCH --> JUDGE
  ORCH --> REPORT
  JUDGE --> RAG
  MEDIA --> STORE
  PERC --> STORE
  REPORT --> STORE
  TASK --> DB
  ORCH --> QUEUE
  API --> OBS
  ORCH --> OBS
```

### 4.2 依赖规则

- `api` 只依赖 `orchestrator` 的应用服务与 DTO，不直接调用领域实现。
- `orchestrator` 依赖领域接口与 `storage` 仓储，不反向依赖 `api`。
- `judge` 依赖 `RagGateway` 接口，不直接依赖附件 SDK 的类。
- `media`/`perception` 不依赖 `knowledge`/`judge`。
- `integration` 实现外部适配器，供领域层通过接口调用。
- 所有跨层数据使用 Pydantic DTO 或 dataclass，避免 ORM 实体外泄。

### 4.3 运行形态

- **API 服务**：无状态，处理 REST、鉴权、任务创建/查询、报告读取、回调管理。
- **Worker**：无状态，消费队列，执行阶段任务；CPU Worker 与可选 GPU Worker 分组。
- **PostgreSQL**：任务、阶段、人物轨迹、结论、评分、报告、审计。
- **Redis**：任务队列、分布式锁/限流、短期幂等缓存。
- **对象存储**：原始视频、分析音频、关键帧、报告 JSON、导出文件。
- **wgh-rag-system**：规则检索与 LLM 判定，通过 OpenAI 兼容 `/v1` 调用。
- **统一入口（gateway）**：独立 nginx（宿主 `18088`，按系统前缀）—— `/video-analysis/` → 本系统前端、`/video-analysis/api/` → 本系统 API、`/rag-system/` → wgh 前端、`/rag-system/api/` → wgh 后端；根路径 302 到 `/video-analysis/`。带前缀场景保留 SPA 回退、静态资源、SSE 不缓冲、上传体积（本系统 2GB，wgh 210MB）与 WebSocket 头；wgh API 转发时剥离 `Origin`/`Referer`（对方 CORS 仅白名单 5173，同源代理无需 CORS）。两套系统的直连端口保持不变（本系统 `18080/18000`，wgh `5173/8080`）。

---

## 5. 模块设计

### 5.1 代码结构

```text
backend/
  app/                 # FastAPI 路由、请求/响应模型、鉴权、错误处理
  app/api/adapters/    # 下游契约映射（按需）
  app/orchestrator/    # 任务服务、阶段编排、重试、取消、幂等、直播切片
  app/media/           # ffprobe/ffmpeg、转码、场景切分、抽帧、音频提取
  app/perception/      # ASR、人物跟踪、表情/手势/姿态/视线、质量指标、OCR
  app/judge/           # 判定门禁目录、提示词、引用解析、RAG 判定
  app/judge/           # 提示词、WghRag 调用、Schema 校验、投票、决策
  app/report/          # 聚合、评分、证据、报告组装、Schema 注册
  app/integration/     # RagGateway、WghRagClient、对象存储、Webhook
  app/storage/         # ORM 模型、仓储、迁移、事务
  app/observability/   # 日志、指标、追踪、成本
  app/config/          # 配置模型与启动校验
  app/main.py          # API 入口
  app/worker.py        # Worker 入口
  tests/               # pytest
  alembic.ini
  pyproject.toml
  Dockerfile
frontend/              # 控制台（Vue 3 + Vite + Element Plus）
  src/api/             # 按后端资源拆分的请求模块
  src/views/           # 页面
  src/router/          # 路由与权限守卫
  src/stores/          # Pinia 会话
  Dockerfile
deploy/
  docker-compose.yml
  .env.example
docs/
```

### 5.2 技术栈选型（后端 Python + 前端 Vue）

**硬性约束：后端业务实现仅使用 Python 3.11，禁止引入 Java/JVM/Spring，不提供 Java 备选方案；前端为 Vue 3 展示层，只消费 REST API，不承载业务规则。**

| 层 | 选型 | 说明 |
|----|------|------|
| 前端 | Vue 3 + Vite + Element Plus + Pinia + Vue Router | 控制台；Token 存 sessionStorage，权限由后端 scope 决定 |
| Web API | FastAPI + Pydantic + Uvicorn | 异步 REST、Schema 校验 |
| 任务队列 | Dramatiq + Redis | 按阶段拆分子任务；保留 `TaskQueue` 抽象 |
| 周期任务 | 独立 Scheduler 进程 | 留存清理、回调重试、补偿扫描 |
| ORM/迁移 | SQLAlchemy + Alembic | PostgreSQL 15 |
| 数据库 | PostgreSQL 15 | 结构化元数据 |
| 对象存储 | S3 API 抽象（可选 MinIO/OSS/S3）+ 本地对象存储（共享卷 + HMAC 短期签名 URL） | 私有访问、过期校验、前缀删除与留存清理在两种后端语义一致 |
| 媒体处理 | ffmpeg / ffprobe（subprocess） | 禁止 shell 拼接 |
| ASR | faster-whisper | 可替换云 ASR |
| 视觉 | OpenCV + MediaPipe | 人物/表情/手势/姿态 |
| OCR | PaddleOCR 最新版，GPU 优先 | 无替代引擎；缺失即启动失败 |
| GPU 调度 | 独立 GPU Worker 池 + 队列路由 | 一进程一 GPU，CPU 池兜底 |
| 报告模板 | P0 JSON；P1 Jinja2 + WeasyPrint | 模板版本化，写入 `templateVersion` |
| RAG 客户端 | 附件 `WghRagClient` | 仅 `/v1` OpenAI 兼容接口 |
| 可观测 | structlog + prometheus-client + OpenTelemetry | 日志/指标/追踪 |
| 测试 | pytest + pytest-asyncio + httpx | 单元/接口测试 |
| 工程 | uv 或 Poetry、ruff、mypy | 依赖与质量 |

**实现约束**：

- 后端业务代码、脚本、测试全部使用 Python 3.11；前端只使用 Vue 3 + TypeScript 做展示与交互。
- 不引入 Java/JVM/Spring 依赖、JVM 服务或非 Python 后端业务实现。
- 外部 wgh-rag-system 仅通过 HTTP 调用，不在本仓库引入 JVM 依赖。
- Docker、YAML、SQL、Shell 等配置文件不属于业务代码语言，允许使用。
- CI 分两条流水线：后端安装 Python 依赖并跑 pytest/ruff/mypy，前端执行 `npm ci && npm run build`；代码评审拒绝把业务规则下沉到前端。

### 5.3 模块职责

| 模块 | 职责 | 关键接口/类 | 依赖 |
|------|------|-------------|------|
| `api` | REST 路由、鉴权、限流、请求校验、错误映射 | `TaskRouter`、`ReportRouter`、`AuthMiddleware` | orchestrator, storage |
| `orchestrator` | 任务创建、状态机、阶段调度、重试、取消、幂等 | `TaskService`、`StageRunner`、`RetryPolicy` | domain interfaces, storage |
| `media` | 媒体探测、转码、场景切分、抽帧、音频提取 | `MediaProbe`、`Transcoder`、`SceneDetector`、`FrameSampler` | ffmpeg, ObjectStore |
| `perception` | ASR、人物检测跟踪、表情/手势/姿态、质量、OCR | `AsrProvider`、`VisionProvider`、`QualityAnalyzer`、`OcrProvider` | media outputs, ObjectStore |
| `judge` | 门禁目录解析、判定输入构造、引用解析、RAG 判定 | `RuleCatalog`、`JudgeInputBuilder`、`CitationParser` | config |
| `judge` | 调用 RAG、解析输出、投票、决策 | `LlmJudge`、`ConsistencyAggregator`、`DecisionPolicy` | RagGateway, knowledge |
| `report` | 评分、证据、报告组装、Schema 校验 | `QualityScorer`、`ReportAssembler`、`SchemaRegistry` | storage, ObjectStore |
| `integration` | RAG 客户端封装、对象存储、Webhook 投递 | `RagGateway`、`S3ObjectStore`、`CallbackClient` | 外部服务 |
| `storage` | 表模型、仓储、事务、迁移 | `TaskRepository`、`FindingRepository`、`UnitOfWork` | PostgreSQL |
| `observability` | 结构化日志、指标、追踪、成本 | `Metrics`、`Tracer`、`CostRecorder` | 所有模块 |

### 5.4 关键 DTO

| DTO | 关键字段 |
|-----|----------|
| `VideoMetadata` | `video_id`、`sha256`、`duration_ms`、`width`、`height`、`fps`、`codec`、`has_audio`、`language` |
| `Transcript` | `language`、`segments[]`、`full_text` |
| `TranscriptSegment` | `start_ms`、`end_ms`、`text`、`confidence`、`speaker_id?` |
| `PersonTrack` | `person_key`、`start_ms`、`end_ms`、`screen_time_ms`、`screen_time_ratio`、`face_visibility_ratio`、`confidence` |
| `VisionObservation` | `person_key`、`segment_id`、`emotion`、`gesture`、`gaze`、`posture`、`confidence` |
| `QualityMetrics` | `visual{}`、`audio{}` |
| `JudgeContext` | `task_id`、`video`、`window`、`persons[]`、`transcript`、`ocr_text`、`signals`、`retrieval_hints[]`、`citation_mode` |
| `JudgeResult` | `findings[]`、`no_finding_reason`、`raw_content`、`session_id`、`latency_ms`、`usage_estimated` |
| `Report` | `schema_version`、`task_id`、`video`、`rule_pack`、`decision`、`violations[]`、`persons[]`、`quality`、`processing` |

---

## 6. 核心流程设计

### 6.1 任务生命周期

```mermaid
sequenceDiagram
  participant C as 调用方
  participant A as API
  participant DB as PostgreSQL
  participant Q as Redis
  participant W as Worker
  participant M as 媒体/感知
  participant R as wgh-rag
  participant O as 对象存储

  C->>A: POST /api/v1/tasks
  A->>A: 校验/鉴权/幂等
  A->>O: 保存原始视频
  A->>DB: 写 video_asset + analysis_task
  A->>Q: 入队
  A-->>C: 202 taskId

  Q->>W: 消费阶段消息（CPU/GPU 队列）
  W->>DB: 更新阶段 INGESTING
  W->>M: 探测/转码/切分/抽帧/音频
  M-->>W: 场景、帧、音频、元数据
  W->>DB: 写 media_segment

  W->>M: ASR + 人物/表情/手势/质量
  M-->>W: 转写、人物轨迹、观测、指标
  W->>DB: 写 person_track / observation

  W->>DB: 读取任务与门禁目录快照
  W->>R: POST /v1/chat/completions（3 轮）
  R-->>W: JSON findings + wgh_session_id
  W->>DB: 写 model_run / rule_citation

  W->>DB: 聚合结论、评分、报告
  W->>O: 保存报告与证据
  W->>DB: 更新 COMPLETED
  W->>C: Webhook 通知（可选）
```

### 6.2 阶段说明

| 阶段 | 输入 | 输出 | 失败处理 |
|------|------|------|----------|
| `INGESTING` | 上传文件/URL | `video_asset`、原始对象、元数据 | 格式/大小/下载失败 → `FAILED` |
| `PREPROCESSING` | 原始视频 | 场景、关键帧、音频 WAV、缩略图 | 转码失败重试 1 次 → `FAILED` |
| `TRANSCRIBING` | 音频 | `Transcript`、低置信标记 | 重试 2 次；仍失败 → `FAILED`（`ASR_FAILED`） |
| `PERCEIVING` | 关键帧、视频 | 人物轨迹、观测、质量指标、视觉弱信号、OCR | 任一帧/模型/OCR 失败 → `FAILED`（`VISION_*`/`OCR_*`/`NO_PERSON_DETECTED`） |
| `RETRIEVING_RULES` | 门禁目录 ID、窗口特征 | 门禁目录快照、判定输入 | 目录缺失 → `FAILED`（`RULE_PACK_SNAPSHOT_INVALID`） |
| `JUDGING` | `JudgeContext` | `JudgeResult`、模型运行记录 | 按 RAG 错误表重试；仍失败 → `FAILED`（`RAG_UNAVAILABLE`/`RAG_OUTPUT_INVALID`） |
| `AGGREGATING` | 所有阶段产物 | 结论合并、评分、报告 | 重试 2 次；仍失败 → `FAILED`（`QUALITY_METRICS_MISSING`） |

> `RETRIEVING_RULES` 只做门禁目录校验与判定输入构造（无本地检索）；知识检索在 `JUDGING` 调用外部窗口时由 wgh-rag 完成。
>
> 阶段按“一阶段一条消息”执行：阶段完成后入队下一阶段，并按阶段路由 CPU/GPU 队列；单个 Worker 不承担整条管线。任一阶段失败即任务 `FAILED`，报告仅在全部阶段成功后生成一次。

### 6.3 媒体预处理

1. **探测**：ffprobe 读取容器、编码、时长、分辨率、帧率、音轨；校验时长/大小/格式。
2. **转码**：仅当编码不兼容或需要统一分析输入时转码；保留原片用于证据截图。
3. **场景切分**：基于镜头变化检测；碎片不足 1 秒并入相邻场景。
4. **抽帧**：`fast` 0.5 fps、`standard` 1 fps、`deep` 2–5 fps；场景首帧/峰值帧加密。
5. **音频提取**：16kHz 单声道 PCM；保留原始音轨用于质量指标。
6. **落盘**：关键帧、音频、缩略图写入对象存储；数据库保存键与时间戳。

### 6.4 感知分析

- **ASR**：VAD 分段，输出句级时间戳与置信度；低置信片段标记。
- **人物检测/跟踪**：每 0.5 秒检测，场景切换强制检测；匿名 `person_key`，合并/拆分基于外观与时空连续性。
- **表情/手势/姿态/视线**：输出窗口级观测与置信度；遮挡/侧脸输出 `unknown`。
- **质量指标**：清晰度、曝光、噪点、抖动、构图；响度、削波、噪声、静音比例等。
- **OCR（P0）**：PaddleOCR 最新版本地部署，GPU 优先；关键帧文字、二维码、联系方式、水印。引擎缺失即启动失败。

### 6.5 判定流程

1. `RuleCatalog` 按任务选择静态门禁目录，读取目录版本、规则白名单、阈值；窗口模型由配置提供，知识库绑定在外部系统完成。
2. `JudgeInputBuilder` 将窗口特征、人物观测、转写、OCR、质量信号、检索线索组装为 JSON。
3. `LlmJudge` 调用 `RagGateway.chat()`，默认非流式、每次新建会话（不传 `session_id`）。
4. `SchemaValidator` 校验输出；失败进入修复重试（最多 2 次）。
5. 3 轮独立判定；`ConsistencyAggregator` 按“类目 + 时间重叠 + 人物”聚合投票。
6. `DecisionPolicy` 根据严重度、置信度、一致性输出 `PASS/REVIEW/REJECT`。

### 6.6 两阶段引用（可选，`deep` 或高风险）

```mermaid
sequenceDiagram
  participant J as LlmJudge
  participant R as wgh-rag
  J->>R: 第一阶段：列出适用规则条款
  R-->>J: rules JSON + wgh_session_id
  J->>R: 第二阶段：证据 + rules，session_id 复用
  R-->>J: findings JSON
```

- 第一阶段只要求规则列表与原文摘录。
- 第二阶段限定只引用第一阶段规则。
- 两阶段在同一 `session_id` 内完成；不同投票轮次不复用会话。

### 6.7 聚合、评分与报告

- **结论合并**：同类别、同人物、时间间隔 ≤ 3 秒的相邻结论合并，保留最早/最晚时间与全部证据。
- **评分**：按五维权重计算；人物级按出镜/说话时长加权，视频级汇总；缺失指标重新归一化。
- **报告**：生成不可变 JSON，写入 `report` 表；证据帧写入对象存储；更新任务状态并触发回调。
- **失败**：任一阶段失败不生成报告，任务 `FAILED` 并记录错误码；不存在 `degradations[]`。

---

## 7. 状态机与任务控制

### 7.1 状态机

```mermaid
stateDiagram-v2
  [*] --> CREATED
  CREATED --> QUEUED
  CREATED --> CANCELLED
  QUEUED --> INGESTING
  INGESTING --> PREPROCESSING
  PREPROCESSING --> TRANSCRIBING
  TRANSCRIBING --> PERCEIVING
  PERCEIVING --> RETRIEVING_RULES
  RETRIEVING_RULES --> JUDGING
  JUDGING --> AGGREGATING
  AGGREGATING --> COMPLETED
  INGESTING --> FAILED
  PREPROCESSING --> FAILED
  TRANSCRIBING --> FAILED
  PERCEIVING --> FAILED
  RETRIEVING_RULES --> FAILED
  JUDGING --> FAILED
  AGGREGATING --> FAILED
  QUEUED --> CANCELLED
  INGESTING --> CANCELLED
  PREPROCESSING --> CANCELLED
  TRANSCRIBING --> CANCELLED
  PERCEIVING --> CANCELLED
  RETRIEVING_RULES --> CANCELLED
  JUDGING --> CANCELLED
  FAILED --> QUEUED : retry
  COMPLETED --> [*]
```

> 不存在 `PARTIAL`：任一阶段能力不可用或处理失败即任务 `FAILED`，不生成报告。

### 7.2 状态语义

| 状态 | 含义 | 是否可重试 | 是否有报告 |
|------|------|------------|------------|
| `QUEUED` | 已入队 | - | 否 |
| `INGESTING`–`JUDGING` | 处理中 | - | 否 |
| `COMPLETED` | 全部成功 | 否 | 是 |
| `FAILED` | 任一阶段失败（含能力缺失） | 是（从 `resumeStage` 恢复） | 否 |
| `CANCELLED` | 用户取消 | 可创建新任务 | 否 |

### 7.3 幂等

- 任务创建支持 `Idempotency-Key`：同一租户 + 同一 Key + 同一请求体在 24 小时内返回同一个任务。
- 同一 Key + 不同请求体 → `409 IDEMPOTENCY_CONFLICT`。
- 视频内容按 `(tenant_id, SHA-256)` 去重：相同内容复用 `video_asset`，不重复存储；任务仍可独立创建。
- 阶段结果按 `(task_id, stage, attempt)` 唯一，重试不产生重复记录。

### 7.4 重试

| 场景 | 策略 |
|------|------|
| 媒体/感知阶段 | 最多 2 次，指数退避 2s/8s |
| RAG 429/5xx/超时 | 最多 3 次，指数退避 1s/3s/9s + 抖动 |
| JSON 解析失败 | 修复提示重试 2 次 |
| 回调投递 | 1s/5s/30s/2min/10min，最多 5 次；由独立 Scheduler 扫描重试 |
| 周期任务 | Scheduler 独立进程执行留存清理、回调重试、补偿扫描 |
| 不可重试 | 401/403/404 配置错误、非法输入、任务已取消 |

### 7.5 取消

- 排队中：立即移除队列并标记 `CANCELLED`。
- 处理中：在当前阶段安全检查点终止，不再发起新的 RAG 调用。
- 已在执行的 RAG 请求：客户端断开不会立即取消服务端生成，取消为尽力而为；已发生成本计入任务估算。
- 已完成/已失败任务不可取消。

### 7.6 并发与背压

- API 与 Worker 分离；Worker 无状态，可横向扩展。
- 每 Worker 配置并发槽（默认 4）。
- RAG 并发由 Redis 全局令牌桶控制（默认 4），跨 Worker 共享；429 时退避并释放令牌，避免多 Worker 叠加触发限流。
- 队列积压超过阈值时，API 对新任务返回 `429` 或降低入队优先级。
- 同一任务同一阶段只允许一个 Worker 持有分布式锁。

---

## 8. 关键设计

### 8.1 分析窗口与人物模型

- 窗口长度 5–15 秒，按镜头与说话人边界对齐；超长镜头切分为多个窗口。
- 每个窗口绑定：时间区间、场景、转写片段、关键帧、人物观测、质量信号。
- 人物以匿名 `person_key` 标识，仅在同一任务内有效；不跨任务关联。
- 人物级指标按出镜时长与说话时长加权；无人物时跳过人物级评分并标记。

### 8.2 规则引用设计

- RAG 窗口绑定知识库，调用即检索；本系统不直接读取向量库。
- 模型输出 `ruleRefs[]`：`ruleId`、`title`、`severity`、`quote`、`verification=MODEL_CITED`。
- 引用必须带原文摘录；无规则时输出 `UNKNOWN`，不得编造。
- `TWO_PHASE` 模式先列规则再判定；用于高风险/深度档。
- 报告明确“未独立核验检索分块”；P1 再推动 RAG 暴露检索分块与分数。
- 不建立本地规则镜像，避免版本漂移。

### 8.3 一致性与决策

- 默认 3 轮独立判定，温度由窗口配置控制（建议 0–0.2）。
- 聚合键：`category + subCategory + personId + 时间重叠`。
- `agreement = 采纳次数 / 有效运行次数`。
- `judgeRuns=1` 时 `agreement=null`，决策上限为 `REVIEW`；只有 ≥2 轮才允许 `REJECT`。
- 决策矩阵：

| 条件 | 决策 |
|------|------|
| `HIGH` 且置信度 ≥ 0.70 且一致性 ≥ 2/3 | `REJECT` |
| `HIGH` 且置信度 0.50–0.70，或一致性 < 2/3 | `REVIEW` |
| `MEDIUM` 且置信度 ≥ 0.60 | `REVIEW` |
| 仅 `LOW` 或无命中 | `PASS`（附提示） |
| 规则覆盖不足 / RAG/LLM 异常 / 输出不可解析 | `REVIEW` |
| 质量等级 `D`（按门禁目录配置） | `REVIEW` 或提示人工 |

### 8.4 质量评分

```text
dimensionScore = Σ(indicatorScore_i × indicatorWeight_i)
overallScore   = Σ(dimensionScore_d × dimensionWeight_d) / Σ(dimensionWeight_d)  # 仅可用维度
grade          = A(≥85) / B(70–84.9) / C(55–69.9) / D(<55)
```

- 默认权重：画面 20%、音频 15%、人物表现 25%、语言表达 25%、制作 15%。
- 权重可在门禁目录覆盖；报告记录权重版本。
- P0 采用规则化归一化 + 固定阈值，同时输出维度分与总分；P1 用 100–300 条人工评分校准权重与阈值。
- 缺失指标不按 0 分，重新归一化并记录 `missingIndicators`。
- 指标定义、归一化函数、阈值、聚合与校准方法见 [scoring-spec.md](scoring-spec.md)。

### 8.5 失败矩阵（无降级）

| 异常 | 处理 | 任务状态 | 错误码 |
|------|------|----------|--------|
| 缺 ffmpeg/ASR/OCR/PDF/视觉依赖 | 启动失败，`/readyz` 503 并列出 `missing[]` | 服务不可用 | 启动失败 |
| 无音轨 | 终止，不跳过 ASR | `FAILED` | `NO_AUDIO_STREAM` |
| 未检测到人物 | 终止 | `FAILED` | `NO_PERSON_DETECTED` |
| ASR 失败/不可用 | 终止 | `FAILED` | `ASR_FAILED` / `ASR_UNAVAILABLE` |
| 视觉/关键帧失败 | 终止 | `FAILED` | `VISION_FAILED` / `VISION_UNAVAILABLE` |
| OCR 失败/不可用 | 终止 | `FAILED` | `OCR_FAILED` / `OCR_UNAVAILABLE` |
| 无可判定窗口 | 终止 | `FAILED` | `NO_JUDGE_WINDOWS` |
| RAG 不可用 | 重试/熔断后终止，不启用本地规则镜像 | `FAILED` | `RAG_UNAVAILABLE` |
| LLM 输出不合法 | 修复重试后终止 | `FAILED` | `RAG_OUTPUT_INVALID` |
| 评分聚合失败 | 终止 | `FAILED` | `QUALITY_METRICS_MISSING` |

> 不存在 `analysis_task.degradations` 字段；失败原因只写 `error_code`/`error_msg` 与 `task_stage`。

### 8.6 成本控制

- 分析档位：`fast` 0.5 fps/480p/单次判定；`standard` 1 fps/720p/3 次；`deep` 2–5 fps/原始/3–5 次 + 两阶段。
- 单任务按估算 Token + 算力设预算；超预算告警并暂停新任务，不降低判定强度。
- RAG `usage` 为本地估算值，仅用于趋势与预算告警，不作账单。
- 失败重试复用已落盘产物，不重复 ASR/视觉推理。

### 8.7 能力预检与直播监督

- 启动预检（`app/config/capabilities.py`）：二进制 `ffmpeg`/`ffprobe`，模块 `faster_whisper`、`paddleocr`、`paddle`、`cv2`、`mediapipe`、`numpy`、`weasyprint`、`boto3`；深度检查实例化 ASR（默认 `small`，开启兜底链时按 `ASR_FALLBACK_MODELS` 顺序尝试）、OCR 并渲染一次 PDF；`RAG_MODE=wgh` 时校验窗口模型。
- `/readyz` 复用预检结果，返回 `missing[]`；未就绪 503。`SKIP_CAPABILITY_CHECK=1` 仅测试可用。
- P2-A `StreamSupervisor` 运行于 Scheduler 进程：对 `ACTIVE` 直播源顺序执行 `ffmpeg -rtsp_transport tcp -i url -t N -c copy`，切片写 `streams/{streamId}/segments/{seq}.mp4`，再以 `sourceType=stream` 创建任务；连续失败 3 次置 `ERROR`。

### 8.7 隐私与留存

- 不做身份识别；人物特征向量仅用于任务内跟踪，不对外输出。
- 原始视频 7 天、关键帧 30 天、报告 180 天，均可配置；审计日志 365 天。
- 删除接口物理删除对象与关联数据；删除操作记审计。
- 日志脱敏：手机号、身份证号、API Key、完整请求头不落日志。

### 8.8 Schema 与版本

- 北向 API 使用 `/api/v1`；报告使用 `schemaVersion` 独立演进。
- 新增字段保持向后兼容；删除/改义需升主版本。
- 下游已有契约时在 `api/adapters` 做映射，不改变领域模型。

---

## 9. 数据设计

### 9.1 逻辑表

| 表 | 关键字段 | 关键索引/约束 |
|----|----------|----------------|
| `video_asset` | `id`、`tenant_id`、`sha256`、`source_type`、`source_uri`、`storage_key`、`duration_ms`、`width`、`height`、`fps`、`codec`、`has_audio`、`language`、`status`、`expires_at` | `(tenant_id, sha256)` 唯一；`expires_at` 索引 |
| `analysis_task` | `id`、`tenant_id`、`video_id`、`rule_pack_id`、`rule_pack_snapshot`、`profile`、`status`、`current_stage`、`resume_stage`、`progress`、`priority`、`idempotency_key`、`idempotency_request_hash`、`callback_url`、`cancel_requested`、`heartbeat_at`、`transcript_key`、`error_code`、`error_msg`、`started_at`、`finished_at`、`token_in`、`token_out`、`estimated_cost`、`trace_id` | `(tenant_id, idempotency_key)` 唯一；`(status, priority, created_at)`；`video_id` |
| `task_stage` | `id`、`task_id`、`stage`、`status`、`attempt`、`started_at`、`finished_at`、`error_code`、`error_msg` | `(task_id, stage, attempt)` 唯一 |
| `media_segment` | `id`、`task_id`、`seq`、`start_ms`、`end_ms`、`shot_id`、`keyframe_key`、`asr_text`、`ocr_text`、`metrics_json` | `(task_id, seq)` 唯一 |
| `person_track` | `id`、`task_id`、`person_key`、`start_ms`、`end_ms`、`screen_time_ms`、`screen_time_ratio`、`face_visibility_ratio`、`thumbnail_key`、`confidence` | `(task_id, person_key)` 唯一 |
| `person_observation` | `id`、`task_id`、`person_id`、`segment_id`、`emotion_json`、`gesture_json`、`gaze_json`、`posture_json`、`confidence` | `(task_id, person_id, segment_id)` 唯一 |
| `rule_citation` | `id`、`task_id`、`segment_id`、`model_run_id`、`rule_id`、`title`、`severity`、`quote`、`verification`、`prompt_version` | `(task_id, rule_id)`；`model_run_id` |
| `model_run` | `id`、`task_id`、`stage`、`run_no`、`provider`、`model`、`prompt_version`、`input_hash`、`output_json`、`latency_ms`、`tokens_in`、`tokens_out`、`status` | `(task_id, stage, run_no)` 唯一 |
| `finding` | `id`、`task_id`、`person_id`、`category`、`sub_category`、`severity`、`confidence`、`agreement`、`start_ms`、`end_ms`、`evidence_json`、`rule_refs_json`、`explanation`、`decision`、`human_decision`、`human_reason`、`reviewed_at` | `(task_id, category, start_ms)`；`(task_id, person_id)` |
| `quality_score` | `id`、`task_id`、`person_id`（可空）、`dimension`、`score`、`grade`、`detail_json` | `(task_id, person_id, dimension)` 唯一 |
| `report` | `id`、`task_id`、`schema_version`、`template_version`、`payload_json`、`summary`、`generated_at` | `task_id` 唯一 |
| `callback_delivery` | `id`、`task_id`、`event_id`、`url`、`status`、`attempts`、`last_error`、`next_retry_at` | `(status, next_retry_at)` |
| `webhook_key` | `id`、`tenant_id`、`key_id`、`secret_encrypted`、`status`、`overlap_until`、`created_at`、`retired_at` | `(tenant_id, key_id)` 唯一 |
| `stream_source` | `id`、`tenant_id`、`url`、`profile`、`rule_pack_id`、`segment_seconds`、`status`、`consecutive_failures`、`last_error`、`created_at`、`stopped_at` | `(status, created_at)` |
| `stream_segment` | `id`、`stream_id`、`seq`、`object_key`、`task_id`、`status`、`started_at`、`finished_at`、`error_msg`、`created_at` | `(stream_id, seq)` 唯一；`task_id` |
| `audit_log` | `id`、`actor`、`action`、`resource`、`detail_json`、`created_at` | `created_at` |

> P0 预置两个静态门禁目录：`rp_community_v1`（默认）、`rp_ecommerce_v1`；不落库，知识正文由外部知识库导入。

### 9.2 对象存储布局

```text
videos/{videoId}/source.{ext}              # 原始视频
videos/{videoId}/analysis.mp4              # 可选，分析转码产物
tasks/{taskId}/audio.wav                   # 16kHz 单声道
tasks/{taskId}/transcript.json             # 带时间戳完整转写
tasks/{taskId}/frames/{segmentId}_{ts}.jpg # 关键帧
tasks/{taskId}/thumbs/{personKey}.jpg      # 人物缩略图
tasks/{taskId}/evidence/{findingId}_{ts}.jpg
reports/{taskId}.json                      # 报告快照
exports/{batchId}.jsonl                    # P1 导出
```

- 报告与证据默认私有；报告只保存对象键，读取时生成 **15 分钟** presigned URL；提供证据 URL 刷新接口。
- 对象存储启用私有桶、服务端加密、生命周期与分片上传；删除任务/视频时按前缀清理对象，生命周期规则兜底。
- 生命周期必须按前缀分别配置：`videos/` 7 天、`tasks/*/frames/` 与 `tasks/*/evidence/` 30 天、`reports/` 180 天；禁止用单一 30 天规则覆盖整桶，否则会误删 180 天报告。

### 9.3 事务与一致性

- **任务创建**：`video_asset` 查询/创建 + `analysis_task` 插入在同一事务；提交后入队；入队失败由补偿扫描器重投。
- **阶段写入**：每阶段完成时写入阶段结果并更新任务进度；重试按 `(task_id, stage, attempt)` 幂等。
- **报告生成**：`report` 插入 + 任务状态更新在同一事务；提交后触发回调。
- **删除**：数据库逻辑删除/物理删除与对象清理分开执行；对象清理失败进入重试队列。
- **补偿**：`QUEUED` 超时未消费、`RUNNING` 心跳超时由扫描器重新入队或标记失败。

### 9.4 容量与存储估算

- 日 1000 条、平均 5 分钟、1080p 约 8 Mbps：单条约 300MB，原始视频 7 天约 2.1TB；实际按码率与时长评估。
- 关键帧按 1 fps + 证据帧；建议对象存储开启生命周期与压缩。
- 数据库只存元数据，不存视频二进制；大字段 JSON 控制大小，必要时转对象存储。

---

## 10. 集成设计

### 10.1 配置

| 环境变量 | 示例 | 说明 |
|----------|------|------|
| `WGH_RAG_BASE_URL` | `http://127.0.0.1:8080/v1` | 必须包含 `/v1` |
| `WGH_RAG_API_KEY` | `wgh_sk_xxx` | 密钥管理，不落日志 |
| `WGH_RAG_JUDGE_MODEL` | `wgh-window-8` | 也支持纯数字或窗口名称 |
| `WGH_RAG_TIMEOUT_SECONDS` | `120` | 单次请求超时 |
| `WGH_RAG_JUDGE_RUNS` | `3` | 默认判定轮数 |
| `WGH_RAG_CITATION_MODE` | `SINGLE_PASS` | `SINGLE_PASS` / `TWO_PHASE` |
| `WGH_RAG_MAX_CONCURRENCY` | `4` | 单实例并发 |
| `WGH_RAG_MODEL_CHECK` | `true` | 启动/定时校验窗口 |

### 10.2 RagGateway

```python
class RagGateway(Protocol):
    def list_windows(self) -> list[WindowInfo]: ...
    def chat(self, model: str, prompt: str, session_id: int | None = None) -> RagChatResult: ...
```

- 内部封装附件 `WghRagClient`，不把 SDK 类型暴露给领域层。
- `list_windows()` 调用 `/v1/models`，校验目标窗口存在且启用。
- `chat()` 默认 `stream=False`；`session_id` 仅用于两阶段。
- 统一映射 `WghRagError` 为内部 `RagError`（`status`、`type`、`code`、`retryable`）。
- 开发期提供 `MockRagGateway`（固定样例响应），P0 验收必须切换真实 `WghRagClient` 与真实窗口。

### 10.3 判定输入与输出

输入为单个 `user` 消息，内容为 JSON 字符串；系统提示词配置在 RAG 窗口。输出要求严格 JSON，包含 `findings[]` 与 `ruleRefs[]`。

```json
{
  "task": "judge_window",
  "video": {"durationMs": 186000, "language": "zh-CN"},
  "window": {"startMs": 42000, "endMs": 48000, "scene": "室内口播近景"},
  "persons": [{"personId": "p_1", "screenTimeRatio": 0.76, "expression": "兴奋"}],
  "transcript": "这是全网最低价，今天不买就亏了",
  "ocrText": "全网最低价",
  "signals": {"speechRate": 5.8, "volumeLufs": -16.2},
  "retrievalHints": ["绝对化用语", "最低价"],
  "outputSchema": "violation_findings_v1",
  "citationMode": "SINGLE_PASS"
}
```

### 10.4 错误映射

| RAG 错误 | 内部处理 |
|----------|----------|
| 401/403/404/400 配置类 | 不重试；任务 `FAILED`，告警 |
| 429 | 退避重试 3 次；仍失败 → `FAILED` |
| 500/502/504/超时 | 重试 3 次；仍失败 → `FAILED` |
| JSON/Schema 失败 | 修复重试 2 次；仍失败 → `FAILED` |
| 连接不可达 | 重试 3 次；仍失败 → `FAILED` |

### 10.5 限制

- 不支持客户端覆盖温度、`top_p`、`max_tokens`；这些在窗口配置。
- 附件 SDK 未声明多模态；P0 不传图。
- 不返回检索分块/相似度；规则引用为 `MODEL_CITED`。
- `usage` 为估算值，不作账单。
- 客户端断开不取消服务端生成；取消仅尽力而为。

---

## 11. 部署设计

### 11.1 开发/小规模

```text
docker compose:
  api
  worker
  scheduler
  frontend（Vue 3 静态资源 + nginx 反向代理 /api）
  postgres
  redis
  objdata (shared volume)
```

### 11.2 生产

```mermaid
flowchart LR
  LB[Ingress/Nginx] --> API1[API-1]
  LB --> API2[API-2]
  API1 --> DB[(PostgreSQL 主备)]
  API2 --> DB
  API1 --> REDIS[(Redis)]
  API2 --> REDIS
  REDIS --> W1[CPU Worker 池]
  REDIS --> W2[GPU Worker 池（可选）]
  REDIS --> SCH[Scheduler 进程]
  SCH --> DB
  W1 --> S3[(对象存储)]
  W2 --> S3
  W1 --> RAG[wgh-rag-system]
  W2 --> RAG
```

- API 与 Worker 分离；API 无状态多副本；Worker 按 CPU/GPU 分组。
- GPU 采用独立 Worker 池 + 队列路由；一进程一 GPU（`CUDA_VISIBLE_DEVICES`），CPU 池兜底。
- 队列按阶段拆分：`tasks.cpu` 承载接入/预处理/聚合，`tasks.gpu` 承载 ASR/视觉/OCR；阶段完成后再入队下一阶段，单 Worker 不独占整条任务。
- Scheduler 独立进程负责留存清理、回调重试与补偿扫描。
- 数据库、Redis、对象存储仅内网可达；RAG 通过内网或受控出口访问。
- 可选 Prometheus/Grafana/Loki；管理端口不对外。

### 11.3 容量基线

- 日 1000 条、峰值 20 并发；单条 5 分钟 1080p 标准档 P95 ≤ 6 分钟。
- 初始 5 个 CPU Worker（每 Worker 4 并发）可覆盖约 20 并发；按压测调整。
- GPU Worker 用于 ASR/视觉/OCR 加速；独立 GPU 池 + 队列路由，一进程一 GPU；GPU 优先，无 GPU 时以 CPU 执行（能力不减）。
- RAG 并发为全局 4（Redis 令牌桶），不随 Worker 数量放大；判定窗口上限见 12.1，超限按风险分截断。
- 队列积压、RAG 429、Worker 心跳纳入告警。

---

## 12. 非功能设计

### 12.1 性能预算

| 阶段 | 目标占比 | 说明 |
|------|----------|------|
| 接入/探测 | ≤ 5% | 含下载/校验/哈希 |
| 预处理 | ≤ 10% | 转码/切分/抽帧/音频 |
| ASR | ≤ 20% | 可 GPU 加速；CPU 默认 `medium` 模型 |
| 感知 | ≤ 25% | 人物/表情/手势/质量/视觉弱信号 |
| 判定 | ≤ 35% | RAG 调用 + 投票；受窗口预算约束 |
| 聚合/报告 | ≤ 5% | 证据与报告写入 |

> 判定时延与窗口数强相关：`fast` ≤15、`standard` ≤40、`deep` ≤80 个判定窗口；`standard` 需 RAG 单次 P95 ≤ 8 秒、全局并发 4 才能满足 6 分钟目标，压测不达标时优先下调窗口上限而不是放宽 NFR。

### 12.2 可靠性

- 任务至少一次执行，业务结果幂等；阶段结果落盘后可恢复。
- Worker 心跳与失联回收；队列积压可观测；API 与 Worker 可独立重启。
- RAG 故障时任务 `FAILED` 并告警；数据库/对象存储故障时任务失败可重试。

### 12.3 安全

- 北向 Bearer Token + scope；RAG API Key 独立管理。
- 上传文件类型/大小/内容校验；URL 拉取防 SSRF；ffmpeg 使用 argv 调用与超时。
- 对象存储私有桶 + 服务端加密 + 生命周期；报告只存对象键，读取时生成 15 分钟签名 URL，提供刷新接口。
- Webhook 按调用方/租户独立密钥，`X-Key-Id` 标识；轮换双密钥重叠 7 天，P0 可单密钥但协议头预留。
- 日志脱敏；审计记录删除、取消、重试、门禁目录版本变更。
- 不使用人脸身份特征；人物缩略图按留存策略删除。

### 12.4 可观测性

- 指标：任务数/状态、阶段耗时、队列深度、RAG 请求与错误、判定一致性、估算 Token、估算成本、失败错误码分布、能力就绪状态、存储量。
- 日志：`traceId`、`taskId`、`stage`、`durationMs`、`errorCode`；不记录密钥与完整敏感信息。
- 追踪：任务级 trace，阶段 span；RAG 调用 span 记录模型/窗口/延迟。
- 告警：失败率、队列积压、RAG 429/5xx、Worker 心跳、成本超预算。

### 12.5 备份与恢复

- PostgreSQL 每日备份 + WAL 归档；对象存储版本/生命周期策略。
- 报告与审计数据优先恢复；原始视频可按留存策略不恢复。
- 恢复演练：任务表、报告表、门禁目录快照一致性校验。

---

## 13. 关键取舍

| 取舍 | 选择 | 理由 | 代价 |
|------|------|------|------|
| 规则检索方式 | 外部窗口绑定知识库 | 附件 SDK 只提供 OpenAI 兼容接口 | 本系统不直接读取检索分块/分数 |
| 规则引用 | `MODEL_CITED` + 两阶段 + 抽检 | 不依赖 RAG 改造，P0 可落地 | 引用不可独立核验 |
| 多模态 | P0 不传图 | 附件未声明多模态，避免不确定依赖 | 视觉违规召回有上限 |
| 身份识别 | 不做 | 合规风险高 | 无法做跨视频人物分析 |
| 处理模式 | 离线批处理 | 架构简单、成本可控 | 不满足实时场景 |
| 判定门禁 | 两个静态目录 | 聚焦通用社区 + 电商广告 | 教育/医疗金融后续扩展；知识库外部维护 |
| 报告 Schema | 内部基线 + 适配层 | 避免被单个下游绑定 | 需要维护适配代码 |

---

## 14. P0/P1 实施边界

### 14.1 P0

- `api`：任务创建/查询/取消/重试、报告读取、删除；Webhook。
- `orchestrator`：状态机、幂等、重试、取消、补偿扫描。
- `media`：探测、转码、场景、抽帧、音频。
- `perception`：ASR、人物跟踪、表情/手势/姿态/视线、质量指标。
- `judge`：静态门禁目录、判定输入、引用解析、窗口快照。
- `judge`：RAG 调用、Schema 校验、3 轮投票、决策。
- `report`：评分、证据、报告、留存/删除。
- `scheduler`：留存清理、回调重试、补偿扫描。
- `observability`：日志、指标、成本估算。
- 全部 P0 模块使用 Python 实现，不引入 JVM 依赖或 Java 构建产物。

### 14.2 P1

- OCR：PaddleOCR 最新版本地部署，GPU 优先；二维码/联系方式/水印。
- 说话人分离与人物-语音关联。
- 细粒度手势与多人交互。
- 外部知识库规则维护、回溯复判、覆盖度报告（均在 wgh-rag-system 侧）。
- 人工复核反馈接口、跨模型多 Judge、提示词 A/B、评分人工校准。
- 查询筛选、看板、告警、Jinja2 + WeasyPrint HTML/PDF 报告、JSONL 导出。
- 强规则引用核验（需 RAG 暴露检索分块）。

### 14.3 P2

- 直播/准实时分析。
- 自定义模型与行业分类器。
- 主动学习与人工反馈闭环。
- 多租户、细粒度权限、GPU 调度优化。

---

## 15. 已确认实现结论（第 15 节评审）

以下 8 项已定稿，不再作为待评审项；后续变更需走版本修订并同步接口与配置。

| 项目 | 结论 | 落地位置 |
|------|------|----------|
| 队列 | **Dramatiq + Redis**；周期任务由独立 **Scheduler** 进程执行；保留 `TaskQueue` 抽象 | 5.2、7.4、11.1/11.2、16.2；需求 9.1；接口 7.2/13 |
| OCR | **PaddleOCR 最新版本地部署**，GPU 优先；缺失即启动失败 | 5.2、6.4、14.2；需求 9.1/9.3；接口 6.4 |
| 对象存储 | 统一 **ObjectStore 抽象**：默认本地共享卷 + HMAC 签名下载；可选 S3 API（MinIO/OSS/S3）。私有访问、过期校验、前缀删除、留存清理语义一致；S3 模式额外支持 SSE、生命周期与分片上传 | 5.2、9.2、11、12.3、16.2、17.8；需求 9.1；接口 6.6/13.13 |
| GPU | **独立 GPU Worker 池 + 队列路由**；一进程一 GPU；CPU 池兜底 | 5.2、11.2/11.3、12.1；需求 9.4；接口 13 |
| 签名 URL | **15 分钟 presigned URL** + 证据 URL 刷新接口；报告只存对象键 | 9.2、12.3、16.2；需求 4.13/9.4；接口 3.3/3.10/6.6 |
| 报告模板 | **P0 JSON**；P1 用 **Jinja2 + WeasyPrint** 生成 HTML/PDF；模板版本化并写入 `templateVersion` | 5.2、14.2；需求 4.13；接口 3.3/13 |
| 评分 | **P0 规则化归一化 + 固定阈值**；P1 过渡到人工标注校准；详见 `scoring-spec.md` | 8.4、16.1；需求 4.11/6.4/12.2；接口 3.3 |
| 回调密钥 | 按调用方/租户独立密钥 + `X-Key-Id`；轮换双密钥重叠 **7 天**；P0 可单密钥但协议头预留 | 12.3、16.2；需求 8.3；接口 4.3/13 |

---

## 16. 附录

### 16.1 参考文档

- [需求分析文档 V0.5](requirements-analysis.md)
- [接口设计 V1.3](api-design.md)
- [详细设计 V1.2](detailed-design.md)
- [评分规范 V1.2](scoring-spec.md)

### 16.2 核心配置

| 配置 | 默认 | 说明 |
|------|------|------|
| `MAX_UPLOAD_BYTES` | 2GB | 单文件上限 |
| `MAX_DURATION_SECONDS` | 1800 | 30 分钟 |
| `TASK_DAILY_LIMIT` | 1000 | 容量基线 |
| `TASK_MAX_CONCURRENCY` | 20 | 峰值并发 |
| `RAG_MAX_CONCURRENCY` | 4 | 单实例 RAG 并发 |
| `TASK_QUEUE_BACKEND` | `dramatiq` | 任务队列 |
| `WORKER_CONCURRENCY` | 4 | 单 Worker 并发槽 |
| `RAG_MODE` | `wgh` | `wgh` / `mock`；`APP_ENV=prod` 禁止 `mock` |
| `JUDGE_MAX_WINDOWS` | `15/40/80` | `fast`/`standard`/`deep` 判定窗口上限 |
| `ASR_MODEL` | `small` | 默认 CPU 可跑的中文档位；GPU 可上调 `medium`/`large-v3` |
| `ASR_FALLBACK_ENABLED` | `false` | 主模型失败时是否启用兜底链 |
| `ASR_FALLBACK_MODELS` | `medium,base` | 兜底顺序，逗号分隔 |
| `SCHEDULER_ENABLED` | `true` | 独立周期任务进程 |
| `OCR_ENGINE` | `paddleocr` | `paddleocr` / `rapidocr` |
| `OCR_DEVICE` | `cpu` | `cpu` / `cuda` |
| `GPU_WORKER_ENABLED` | `false` | 是否启用 GPU Worker 池 |
| `S3_SSE` | `AES256` | 服务端加密 |
| `S3_LIFECYCLE_DAYS` | `365` | 整桶兜底上限，必须大于最长留存；实际按前缀另配 7/30/180 天 |
| `RETENTION_VIDEO_DAYS` | 7 | 原始视频 |
| `RETENTION_FRAME_DAYS` | 30 | 关键帧/证据 |
| `RETENTION_REPORT_DAYS` | 180 | 报告 |
| `RETENTION_AUDIT_DAYS` | 365 | 审计 |
| `WEBHOOK_SECRET` | - | P0 默认回调签名密钥 |
| `WEBHOOK_KEY_ROTATION_DAYS` | 7 | 双密钥重叠天数 |
| `REPORT_TEMPLATE_VERSION` | `p0-json-v1` | 报告模板版本 |
| `EVIDENCE_URL_TTL_SECONDS` | 900 | 证据签名 URL |

> 本文档为概要设计，不包含实现代码；具体表 DDL、OpenAPI 定义与部署清单在详细设计阶段输出。

---

## 17. 扩展能力设计（P1 / P2-B）

### 17.1 模块增量

| 模块 | 实现位置 | 职责 |
|------|----------|------|
| 说话人分离 | `app/perception/diarization.py` | pyannote 管道加载/缓存、`diarize()`、逐句说话人归属、`summarize()` 生成 `speakers[]` |
| 细粒度手势 | `app/perception/gesture.py` | MediaPipe Hands 检测、确定性关键点分类器、窗口级 `gestures[]`、启动预热 |
| 评分校准 | `app/report/calibration.py` | 配置序列化、非负岭回归拟合、分位数阈值、MAE/Spearman/等级一致率 |
| 标注与校准 API | `app/api/routers/scoring.py` | 样本 CRUD/批量导入、校准计算/启用/停用 |
| 评测 | `app/evaluation/{metrics,service,cli}.py` | IoU 匹配、指标聚合、Markdown 报告、CLI 入口 |
| 评测 API | `app/api/routers/evaluation.py` | 评测集、标注、运行与报告下载 |
| 训练骨架 | `app/training/{schema,train}.py` | 配置校验、数据集导出、`SCAFFOLD_ONLY` 清单；不执行训练 |
| 门禁目录 | `app/judge/rule_catalog.py` | 静态规则元数据与 `pack_config()`；知识正文在 `knowledge-base/` 供外部导入 |
| 数据模型 | `app/storage/models.py` + `migrations/versions/0002_p2b_platform.py` | 6 张新表与幂等建表迁移 |

### 17.2 流水线变更

| 阶段 | 增量 |
|------|------|
| `TRANSCRIBING` | ASR 后调用 `diarize()`；逐句写入 `speaker`/`speakerOverlap`；转写文件增加 `speakers[]`；`speaker_turn` 落库。模型不可用即阶段 `FAILED` |
| `PERCEIVING` | 每关键帧执行手势识别，结果写入 `metrics.gestures` 并挂到主人物 `gesture.fineGrained`；失败即 `FAILED` |
| `RETRIEVING_RULES` | 校验快照 `config.rules` 非空、`ruleId` 非空且不重复 |
| `JUDGING` | 窗口 payload 增加 `rulePack`（ID/名称/版本/scope/阈值/规则）；持久化前按 `ruleId` 白名单与规则 `minConfidence` 过滤；`REJECT` 需 HIGH + 投票一致率 ≥ 包阈值 |
| `AGGREGATING` | 读取租户 `ACTIVE` 校准并传入评分；读取 `speaker_turn` 生成 `speakers[]`；报告写 `scoringMode`/`calibrationId` |

### 17.3 数据模型增量

| 表 | 关键字段 | 用途 |
|----|----------|------|
| `speaker_turn` | `task_id`、`speaker`、`start_ms`、`end_ms`、`confidence` | 说话人轮次 |
| `scoring_sample` | `tenant_id`、`task_id`、`evaluator`、`overall_score`、`grade`、`dimension_scores` | 人工评分样本（唯一约束租户+任务+标注人） |
| `calibration_run` | `status`、`sample_count`、`metrics_json`、`config_json` | 校准版本与指标 |
| `eval_dataset` | `tenant_id`、`name`、`rule_pack_id`、`status` | 评测集 |
| `eval_sample` | `dataset_id`、`task_id`、`labeler`、`split`、`ground_truth_json` | 人工违规标注 |
| `eval_run` | `dataset_id`、`status`、`metrics_json`、`config_json`、`report_key` | 离线评测运行 |

迁移使用 `Base.metadata.tables[...].create(checkfirst=True)`，可重复执行。

### 17.4 三条边界

1. **校准**只调整维度权重与等级阈值，不改变指标定义；每个租户同时仅一个 `ACTIVE`，历史报告不重算。
2. **评测**只比较“报告 findings vs 人工标注”，缺报告即失败；指标与报告全部由真实数据产生。
3. **训练**仅为可运行骨架：导出数据集与清单，`trainingExecuted=false`、`metrics=null`，不产生任何训练结果。

### 17.5 判定门禁目录、知识库导入与测试数据

- 两个静态门禁目录各 10 条规则，含判定条件、阈值、提示词、引用与正反例；定义在 `app/judge/rule_catalog.py`，不落库、不检索。
- 判定链路只接受目录内 ruleId，避免模型编造条款；条款正文由外部 wgh-rag 知识库检索。
- `backend/scripts/build_kb_docs.py` 生成 `knowledge-base/*.pdf` 与同名 Markdown，供外部知识库导入；导入与窗口绑定步骤见 `knowledge-base/README.md`。
- `testdata/` 提供 25 个 ffmpeg 合成视频（含 4 个反例）、`samples.json`、`generate.py` 与 `manifest.json`；覆盖两个门禁目录的每条规则及 360p/480p/720p、8/10/12 秒分层。

### 17.6 关键取舍

| 取舍 | 结论 | 原因 |
|------|------|------|
| 说话人分离选型 | pyannote 预训练管道 + HF Token | 效果最优；缺依赖/模型时显式失败，符合无降级口径 |
| 手势实现 | MediaPipe Hands + 规则分类 | 无需额外模型下载、可解释、可预热校验 |
| 校准模型 | 非负岭回归 + 分位数阈值 | 可解释、可复算，避免黑盒与主观 LLM 打分 |
| 评测匹配 | 类目/子类 + 时间 IoU ≥ 0.3 | 兼顾判定粒度与时间偏移容忍 |
| 训练平台 | 仅骨架 | 无真实训练数据与算力时不做虚假训练结果 |

### 17.7 部署与配置增量

- 镜像增加 `torch`、`torchaudio`、`pyannote.audio` 与系统库 `libsndfile1`、`libgomp1`。
- 新增环境变量：`HF_TOKEN`、`DIARIZATION_MODEL`、`DIARIZATION_DEVICE`、`DIARIZATION_MIN/MAX_SPEAKERS`、`GESTURE_MODEL_COMPLEXITY`、`CALIBRATION_MIN_SAMPLES`。
- 模型缓存目录需持久化；GPU 部署时 `DIARIZATION_DEVICE=cuda`。
- 数据库镜像统一 `postgres:15`（compose、Dockerfile、文档一致）。

### 17.8 本地对象存储后端（不依赖 MinIO）

MinIO 镜像在部分网络环境无法拉取，因此增加 `OBJECT_STORE_BACKEND=local` 作为 compose 默认后端，同时保留 S3 模式。

**实现方式**

- `LocalObjectStore` 将对象写入共享卷 `OBJECT_STORE_LOCAL_ROOT`（compose 为 `objdata:/var/lib/aiva/objects`），api/worker/scheduler 挂载同一卷。
- `presign_get()` 返回本服务签名下载地址：`{PUBLIC_BASE_URL}/api/v1/objects/{key}?expires=…&signature=…`；签名 = HMAC-SHA256(`OBJECT_STORE_URL_SECRET` 或 `WEBHOOK_SECRET`, `key:expires`)。
- 下载端点校验签名与过期时间，拒绝非法/过期请求；对象键做路径穿越校验。
- `delete_prefix`、`exists`、`download`、`get_bytes` 行为与 S3 后端一致；留存清理任务无需改动。

**与 S3/MinIO 等价的能力**

| 能力 | 说明 |
|------|------|
| ObjectStore 抽象 | 调用方不感知后端差异 |
| 私有访问 | 仅持有短期签名 URL 方可下载；过期即失效 |
| 前缀删除 | 按 key 前缀递归删除，返回删除数量 |
| 留存清理 | 仍由 scheduler 调用 `delete_prefix`，语义不变 |
| 文件存在性/读写 | `exists/download/get_bytes/put_*` 一致 |

**差异与限制**

| 项目 | 本地共享卷 | S3/MinIO |
|------|-----------|----------|
| 协议 | 无 S3 API，仅本服务签名下载端点 | 标准 S3 API |
| 多副本扩展 | 需共享卷（单机/NFS）；不适合无状态横向扩容 | 天然共享 |
| 加密 | 依赖磁盘/卷加密 | 支持 SSE |
| 生命周期 | 仅应用层留存清理 | 支持桶生命周期规则 |
| 大文件 | 直接文件写入，无分片/断点续传 | 支持分片上传 |
| 签名实现 | HMAC，由本服务校验 | 云厂商/S3 签名 |

生产若使用多副本 API 或需要对象存储独立扩容，应切回 `OBJECT_STORE_BACKEND=s3` 并配置 `S3_ENDPOINT`。
