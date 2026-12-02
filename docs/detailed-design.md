# AI 视频人物分析系统 详细设计

| 项目 | 内容 |
|------|------|
| 文档版本 | V1.5 |
| 编制日期 | 2026-11-30 |
| 文档状态 | 已评审，可进入实现 |
| 需求基线 | [需求分析文档 V0.8](requirements-analysis.md) |
| 概要设计 | [概要设计 V1.6](design-overview.md) |
| 接口设计 | [接口设计 V1.7](api-design.md) |
| 评分规范 | [评分规范 V1.3](scoring-spec.md) |
| 技术栈 | 后端 Python 3.11（禁止 Java/JVM/Spring）；前端 Vue 3 + Vite + Element Plus |

### 修订记录

| 版本 | 日期 | 说明 |
|------|------|------|
| V1.0 | 2026-11-30 | 首版：包结构、DDL、状态机、阶段实现、评分/报告/API/回调、部署与测试 |
| V1.1 | 2026-11-30 | 一致性评审修订：一阶段一消息与 CPU/GPU 路由、`PARTIAL` 终态、阶段超时与进度映射、DDL 补租户/快照/取消/心跳字段、判定窗口预算、视觉弱信号、对象生命周期按前缀、RAG 全局令牌桶、单轮判定上限、评分重归一化 |
| V1.2 | 2026-11-30 | 取消降级：删 `PARTIAL`/`degradations` 与 `model_run.PARTIAL`；新增能力预检模块与启动失败语义；新增 `stream_source`/`stream_segment` 与 StreamSupervisor（P2-A）；错误码全量对齐；P0 完成定义改为“全能力通过、无部分报告” |
| V1.3 | 2026-11-30 | 新增说话人分离、细粒度手势、评分校准、评测与训练骨架、真实规则包与测试样本的实现设计；新增 6 张表与迁移 0002；报告 Schema 1.2；PostgreSQL 统一 15 |
| V1.4 | 2026-11-30 | 对象存储新增本地共享卷后端（compose 默认，不依赖 MinIO）：HMAC 签名下载端点、过期与路径校验、前缀删除/留存清理保持一致；补充等价与差异说明 |
| V1.5 | 2026-12-01 | 移除本地 rule_pack 表/服务/种子与知识检索，改为静态判定门禁目录；新增外部知识库导入 PDF/Markdown 生成脚本与窗口绑定说明；迁移 0003 删除 rule_pack |

---

## 1. 范围与实现目标

本文把概要设计落到可实现粒度，覆盖：

- Python 包结构、模块职责、关键类与接口。
- PostgreSQL 表 DDL、索引、事务边界。
- 任务状态机、阶段执行、幂等、重试、取消、补偿。
- 媒体/感知/规则/判定/评分/报告的实现流程。
- 北向 API、Webhook、RAG 客户端与对象存储的实现要点。
- 部署、运维、测试与 P0 实施顺序。

不包含：实际源码、前端页面实现细节（见 [frontend-design.md](frontend-design.md)）、wgh-rag-system 内部实现。

**P0 完成定义**：100 条真实视频端到端跑通；两个判定门禁目录可用且外部知识库完成导入；报告通过 Schema 校验；能力预检全绿且任一失败均 `FAILED` + 明确错误码；留存/删除/审计可验证。

---

## 2. 运行时与包结构

### 2.1 进程模型

| 进程 | 职责 | 扩展方式 |
|------|------|----------|
| `api` | REST、鉴权、限流、报告读取、证据 URL | 多副本，无状态 |
| `worker-cpu` | 媒体、感知、CPU 推理、判定 | 水平扩展，按队列消费 |
| `worker-gpu` | ASR/视觉/OCR 加速（可选） | 一进程一 GPU |
| `scheduler` | 留存清理、回调重试、补偿扫描、窗口配置校验 | 单活/租约锁 |
| `postgres` | 元数据、任务、结论、报告 | 主备 |
| `redis` | Dramatiq broker、锁、限流 | 主从/哨兵 |
| `local/s3` | 视频、帧、报告、证据 | 本地共享卷（默认）/ S3 兼容 |

### 2.2 包结构

```text
backend/app/                  # Python 包名仍为 app
  main.py                     # FastAPI 入口
  worker.py                   # Dramatiq Worker 入口
  scheduler.py                # Scheduler 入口
  config/
    settings.py               # Pydantic Settings
    constants.py              # 枚举/阶段/错误码
    capabilities.py           # 启动能力预检
  api/
    deps.py                   # 鉴权、租户、DB Session
    errors.py                 # 异常与错误响应
    middleware.py             # requestId、日志
    routers/
      tasks.py                # 创建/查询/列表/导出/取消/重试
      findings.py             # 复核结论列表与提交
      reports.py              # 报告与证据 URL 刷新
      rule_catalog.py         # 静态门禁目录（无知识库）
      videos.py               # 历史报告/删除
      streams.py              # 直播源（P2-A）
      me.py                   # 当前身份与 scope
      admin.py                # Webhook 密钥
      health.py               # healthz/readyz/metrics
    schemas/
      task.py
      report.py
      review.py
      stream.py
      common.py
  orchestrator/
    task_service.py           # 创建任务、幂等、入队
    queue.py                  # TaskQueue 抽象 + Dramatiq 实现
    stage_runner.py           # 单阶段执行、下一阶段入队
    stages.py                 # 阶段处理器注册表
    state_machine.py          # 状态迁移校验
    retry.py                  # 重试策略
    cancel.py                 # 取消
    compensation.py           # 超时/失联补偿
  media/
    probe.py
    transcode.py
    scene.py
    frames.py
    audio.py
  perception/
    asr.py
    vision.py
    quality.py
    visual_flags.py           # 视觉弱信号（肤色/运动/疑似器械）
    ocr.py
    dto.py
  knowledge/
    rule_catalog.py           # 门禁目录解析/快照
    judge_input.py            # 判定输入构造
    citations.py              # 引用解析/校验
  judge/
    prompt.py
    rag_judge.py              # 多轮调用
    window_budget.py          # 判定窗口筛选/上限
    schema.py                 # 输出 Schema
    consensus.py              # 投票/合并
    decision.py               # 处置策略
  report/
    scorer.py                 # 评分实现
    assembler.py              # 报告组装
    evidence.py               # 证据键/签名
    templates/                # P1 Jinja2
  integration/
    rag_gateway.py            # RagGateway 接口
    wgh_rag_client.py         # 附件 SDK 封装
    object_store.py           # S3/ObjectStore
    callback.py               # Webhook 投递/签名
    webhook_keys.py           # 租户密钥/轮换
  storage/
    models.py                 # SQLAlchemy
    repositories.py
    uow.py                    # UnitOfWork
    migrations/               # Alembic
  observability/
    logging.py
    metrics.py
    tracing.py
    cost.py
```

### 2.3 依赖方向

```text
api → orchestrator → media / perception / knowledge / judge / report
                         ↓
                  integration / storage
```

- 领域模块不依赖 FastAPI、Dramatiq、SQLAlchemy 具体类型。
- 外部 SDK 只在 `integration` 内出现。
- 所有跨模块数据使用 Pydantic DTO / dataclass。

---

## 3. 配置设计

### 3.1 配置分组

| 分组 | 关键配置 |
|------|----------|
| 运行 | `APP_ENV`、`API_HOST`、`API_PORT`、`LOG_LEVEL` |
| 数据库 | `DATABASE_URL`、`DB_POOL_SIZE`、`DB_ECHO` |
| 队列 | `TASK_QUEUE_BACKEND=dramatiq`、`REDIS_URL`、`WORKER_CONCURRENCY` |
| Scheduler | `SCHEDULER_ENABLED`、`RETENTION_SCAN_INTERVAL`、`CALLBACK_SCAN_INTERVAL` |
| 上传 | `MAX_UPLOAD_BYTES`、`MAX_DURATION_SECONDS`、`ALLOWED_VIDEO_FORMATS` |
| 媒体 | `FFMPEG_TIMEOUT_SECONDS`、`FRAME_PROFILE_FAST/STANDARD/DEEP` |
| ASR | `ASR_MODEL=small`（默认，CPU 可跑）、`ASR_FALLBACK_ENABLED=false`、`ASR_FALLBACK_MODELS=medium,base`、`ASR_DEVICE`、`ASR_COMPUTE_TYPE`、`ASR_BEAM_SIZE` |
| 视觉 | `VISION_DEVICE`、`VISION_SAMPLE_FPS`、`VISION_MAX_PERSONS` |
| OCR | `OCR_ENGINE=paddleocr`、`OCR_DEVICE=cpu`、`OCR_LANG=ch` |
| GPU | `GPU_WORKER_ENABLED`、`GPU_DEVICE_IDS`、`GPU_QUEUE` |
| 对象存储 | `S3_ENDPOINT`、`S3_BUCKET`、`S3_REGION`、`S3_ACCESS_KEY`、`S3_SECRET_KEY`、`S3_SSE`、`S3_PRESIGN_TTL=900`、`S3_LIFECYCLE_VIDEO_DAYS=7`、`S3_LIFECYCLE_FRAME_DAYS=30`、`S3_LIFECYCLE_REPORT_DAYS=180` |
| RAG | `RAG_MODE=wgh`、`WGH_RAG_BASE_URL`、`WGH_RAG_API_KEY`、`WGH_RAG_JUDGE_MODEL`、`WGH_RAG_TIMEOUT_SECONDS`、`WGH_RAG_JUDGE_RUNS`、`RAG_GLOBAL_CONCURRENCY=4`、`JUDGE_MAX_WINDOWS_FAST=15`、`JUDGE_MAX_WINDOWS_STANDARD=40`、`JUDGE_MAX_WINDOWS_DEEP=80` |
| 留存 | `RETENTION_VIDEO_DAYS=7`、`RETENTION_FRAME_DAYS=30`、`RETENTION_REPORT_DAYS=180`、`RETENTION_AUDIT_DAYS=365` |
| Webhook | `WEBHOOK_SECRET`（P0 单密钥）、`WEBHOOK_KEY_ROTATION_DAYS=7`、`WEBHOOK_TIMEOUT_SECONDS=5` |
| 报告 | `REPORT_TEMPLATE_VERSION=p0-json-v1` |

### 3.2 启动校验

- 必填：数据库、Redis、S3、RAG Base URL/Key。
- `APP_ENV=prod` 时 `RAG_MODE` 必须为 `wgh`，`mock` 直接拒绝启动；开发/测试可用 `mock`。
- 启动时校验 `/v1/models` 中目标窗口存在；失败不阻止 API 启动，但 `readyz` 标记 `rag=degraded`。
- 窗口配置由 Scheduler 每 10 分钟校验一次，与启动校验共用同一实现。
- `APP_ENV=prod` 时禁止默认密钥、禁止 HTTP 回调、禁止本地文件存储。
- 配置缺失/非法直接失败启动，避免运行期才发现。

---

## 4. 数据模型与 DDL

### 4.1 约定

- 主键使用应用生成的 `TEXT`（带前缀），便于日志与 API 排障。
- 时间统一 `TIMESTAMPTZ`；时长统一毫秒整数。
- JSON 使用 `JSONB`；金额使用 `NUMERIC(12,4)`。
- 所有表包含创建时间字段（一般为 `created_at`，报告为 `generated_at`）；需要审计的表包含 `updated_at`。
- 删除策略：任务/视频删除时级联删除阶段、人物、结论、评分、报告；审计日志保留。
- 命名映射：API/DTO 的 `personId` 对应存储列 `person_key`；`finding.person_id`、`quality_score.person_id` 存 `person_key` 值，不是 `person_track.id`。
- `media_segment` 表示“分析窗口”（5–15 秒），不是镜头表；`shot_id` 仅记录所属镜头，镜头边界不单独建表。

### 4.2 DDL

```sql
CREATE TABLE video_asset (
  id              TEXT PRIMARY KEY,
  tenant_id       TEXT NOT NULL,
  sha256          CHAR(64) NOT NULL,
  source_type     TEXT NOT NULL CHECK (source_type IN ('upload','url','object_key','stream')),
  source_uri      TEXT,
  storage_key     TEXT NOT NULL,
  duration_ms     INTEGER NOT NULL CHECK (duration_ms > 0),
  width           INTEGER,
  height          INTEGER,
  fps             NUMERIC(6,2),
  codec           TEXT,
  has_audio       BOOLEAN NOT NULL DEFAULT FALSE,
  language        TEXT NOT NULL DEFAULT 'zh-CN',
  status          TEXT NOT NULL CHECK (status IN ('READY','DELETING','DELETED','FAILED')),
  expires_at      TIMESTAMPTZ,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, sha256)
);
CREATE INDEX idx_video_expires ON video_asset (expires_at);

CREATE TABLE analysis_task (
  id              TEXT PRIMARY KEY,
  tenant_id       TEXT NOT NULL,
  video_id        TEXT NOT NULL REFERENCES video_asset(id) ON DELETE CASCADE,
  rule_pack_id    TEXT NOT NULL,
  rule_pack_snapshot JSONB NOT NULL DEFAULT '{}',
  profile         TEXT NOT NULL CHECK (profile IN ('fast','standard','deep')),
  status          TEXT NOT NULL CHECK (status IN (
                    'CREATED','QUEUED','INGESTING','PREPROCESSING','TRANSCRIBING',
                    'PERCEIVING','RETRIEVING_RULES','JUDGING','AGGREGATING',
                    'COMPLETED','FAILED','CANCELLED')),
  current_stage   TEXT,
  resume_stage    TEXT,
  progress        SMALLINT NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
  priority        TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('low','normal','high')),
  idempotency_key TEXT,
  idempotency_request_hash CHAR(64),
  callback_url    TEXT,
  cancel_requested BOOLEAN NOT NULL DEFAULT FALSE,
  heartbeat_at    TIMESTAMPTZ,
  transcript_key  TEXT,
  error_code      TEXT,
  error_msg       TEXT,
  token_in        INTEGER NOT NULL DEFAULT 0,
  token_out       INTEGER NOT NULL DEFAULT 0,
  estimated_cost  NUMERIC(12,4) NOT NULL DEFAULT 0,
  trace_id        TEXT,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  started_at      TIMESTAMPTZ,
  finished_at     TIMESTAMPTZ
);
CREATE UNIQUE INDEX uq_task_idem ON analysis_task (tenant_id, idempotency_key)
  WHERE idempotency_key IS NOT NULL;
CREATE INDEX idx_task_status ON analysis_task (status, priority, created_at);
CREATE INDEX idx_task_video ON analysis_task (video_id);
CREATE INDEX idx_task_tenant ON analysis_task (tenant_id, created_at);

CREATE TABLE task_stage (
  id          BIGSERIAL PRIMARY KEY,
  task_id     TEXT NOT NULL REFERENCES analysis_task(id) ON DELETE CASCADE,
  stage       TEXT NOT NULL,
  status      TEXT NOT NULL CHECK (status IN ('PENDING','RUNNING','SUCCESS','FAILED','SKIPPED')),
  attempt     SMALLINT NOT NULL DEFAULT 1,
  started_at  TIMESTAMPTZ,
  finished_at TIMESTAMPTZ,
  error_code  TEXT,
  error_msg   TEXT,
  UNIQUE (task_id, stage, attempt)
);

CREATE TABLE media_segment (
  id           TEXT PRIMARY KEY,
  task_id      TEXT NOT NULL REFERENCES analysis_task(id) ON DELETE CASCADE,
  seq          INTEGER NOT NULL,
  start_ms     INTEGER NOT NULL,
  end_ms       INTEGER NOT NULL,
  shot_id      TEXT,
  keyframe_key TEXT,
  audio_key    TEXT,
  asr_text     TEXT,
  ocr_text     TEXT,
  metrics_json JSONB,
  UNIQUE (task_id, seq)
);

CREATE TABLE person_track (
  id                   TEXT PRIMARY KEY,
  task_id              TEXT NOT NULL REFERENCES analysis_task(id) ON DELETE CASCADE,
  person_key           TEXT NOT NULL,
  start_ms             INTEGER NOT NULL,
  end_ms               INTEGER NOT NULL,
  screen_time_ms       INTEGER NOT NULL,
  screen_time_ratio    NUMERIC(5,4) NOT NULL,
  face_visibility_ratio NUMERIC(5,4) NOT NULL,
  thumbnail_key        TEXT,
  confidence           NUMERIC(4,3) NOT NULL DEFAULT 0.8,
  UNIQUE (task_id, person_key)
);

CREATE TABLE person_observation (
  id              BIGSERIAL PRIMARY KEY,
  task_id         TEXT NOT NULL REFERENCES analysis_task(id) ON DELETE CASCADE,
  person_track_id TEXT NOT NULL REFERENCES person_track(id) ON DELETE CASCADE,
  segment_id      TEXT NOT NULL REFERENCES media_segment(id) ON DELETE CASCADE,
  emotion_json    JSONB,
  gesture_json    JSONB,
  gaze_json       JSONB,
  posture_json    JSONB,
  confidence      NUMERIC(4,3) NOT NULL DEFAULT 0.8,
  UNIQUE (task_id, person_track_id, segment_id)
);

-- 本地不建知识库/规则包表；知识库由外部 wgh-rag-system 维护。
-- 任务通过 rule_pack_id + rule_pack_snapshot 审计当次门禁目录版本。

CREATE TABLE model_run (
  id             TEXT PRIMARY KEY,
  task_id        TEXT NOT NULL REFERENCES analysis_task(id) ON DELETE CASCADE,
  stage          TEXT NOT NULL,
  run_no         SMALLINT NOT NULL,
  provider       TEXT NOT NULL,
  model          TEXT NOT NULL,
  prompt_version TEXT,
  input_hash     CHAR(64),
  output_json    JSONB,
  latency_ms     INTEGER,
  tokens_in      INTEGER,
  tokens_out     INTEGER,
  status         TEXT NOT NULL CHECK (status IN ('SUCCESS','FAILED')),
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (task_id, stage, run_no)
);

CREATE TABLE rule_citation (
  id             BIGSERIAL PRIMARY KEY,
  task_id        TEXT NOT NULL REFERENCES analysis_task(id) ON DELETE CASCADE,
  segment_id     TEXT REFERENCES media_segment(id) ON DELETE SET NULL,
  model_run_id   TEXT REFERENCES model_run(id) ON DELETE SET NULL,
  rule_id        TEXT NOT NULL,
  title          TEXT,
  severity       TEXT CHECK (severity IN ('HIGH','MEDIUM','LOW')),
  quote          TEXT NOT NULL,
  verification   TEXT NOT NULL DEFAULT 'MODEL_CITED',
  prompt_version TEXT
);
CREATE INDEX idx_citation_task ON rule_citation (task_id, rule_id);

CREATE TABLE finding (
  id            TEXT PRIMARY KEY,
  task_id       TEXT NOT NULL REFERENCES analysis_task(id) ON DELETE CASCADE,
  person_id     TEXT,
  category      TEXT NOT NULL,
  sub_category  TEXT,
  severity      TEXT NOT NULL CHECK (severity IN ('HIGH','MEDIUM','LOW')),
  confidence    NUMERIC(4,3) NOT NULL,
  agreement     NUMERIC(4,3) NOT NULL,
  start_ms      INTEGER NOT NULL,
  end_ms        INTEGER NOT NULL,
  evidence_json JSONB NOT NULL,
  rule_refs_json JSONB NOT NULL,
  explanation   TEXT NOT NULL,
  decision      TEXT NOT NULL CHECK (decision IN ('PASS','REVIEW','REJECT')),
  human_decision TEXT CHECK (human_decision IN ('PASS','REVIEW','REJECT')),
  human_reason  TEXT,
  reviewed_at   TIMESTAMPTZ,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_finding_task ON finding (task_id, category, start_ms);
CREATE INDEX idx_finding_person ON finding (task_id, person_id);

CREATE TABLE quality_score (
  id         BIGSERIAL PRIMARY KEY,
  task_id    TEXT NOT NULL REFERENCES analysis_task(id) ON DELETE CASCADE,
  person_id  TEXT NOT NULL DEFAULT '',
  dimension  TEXT NOT NULL,
  score      NUMERIC(5,2),
  grade      TEXT CHECK (grade IN ('A','B','C','D')),
  detail_json JSONB NOT NULL DEFAULT '{}',
  UNIQUE (task_id, person_id, dimension)
);

CREATE TABLE report (
  id             TEXT PRIMARY KEY,
  task_id        TEXT NOT NULL UNIQUE REFERENCES analysis_task(id) ON DELETE CASCADE,
  schema_version TEXT NOT NULL,
  template_version TEXT,
  payload_json   JSONB NOT NULL,
  summary        TEXT,
  generated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE callback_delivery (
  id            TEXT PRIMARY KEY,
  task_id       TEXT NOT NULL REFERENCES analysis_task(id) ON DELETE CASCADE,
  event_id      TEXT NOT NULL UNIQUE,
  url           TEXT NOT NULL,
  status        TEXT NOT NULL CHECK (status IN ('PENDING','DELIVERED','FAILED')),
  attempts      SMALLINT NOT NULL DEFAULT 0,
  last_error    TEXT,
  next_retry_at TIMESTAMPTZ,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_callback_retry ON callback_delivery (status, next_retry_at);

CREATE TABLE webhook_key (
  id               BIGSERIAL PRIMARY KEY,
  tenant_id        TEXT NOT NULL,
  key_id           TEXT NOT NULL,
  secret_encrypted TEXT NOT NULL,
  status           TEXT NOT NULL CHECK (status IN ('ACTIVE','RETIRING','RETIRED')),
  overlap_until    TIMESTAMPTZ,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  retired_at       TIMESTAMPTZ,
  UNIQUE (tenant_id, key_id)
);
CREATE INDEX idx_webhook_key_active ON webhook_key (tenant_id, status);

CREATE TABLE audit_log (
  id          BIGSERIAL PRIMARY KEY,
  tenant_id   TEXT NOT NULL,
  actor       TEXT NOT NULL,
  action      TEXT NOT NULL,
  resource    TEXT NOT NULL,
  detail_json JSONB NOT NULL DEFAULT '{}',
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_audit_created ON audit_log (created_at);
CREATE INDEX idx_audit_tenant ON audit_log (tenant_id, created_at);

-- P2-A 直播拉流
CREATE TABLE stream_source (
  id                   TEXT PRIMARY KEY,
  tenant_id            TEXT NOT NULL,
  url                  TEXT NOT NULL,
  profile              TEXT NOT NULL DEFAULT 'standard' CHECK (profile IN ('fast','standard','deep')),
  rule_pack_id         TEXT,
  segment_seconds      SMALLINT NOT NULL DEFAULT 30 CHECK (segment_seconds BETWEEN 5 AND 300),
  status               TEXT NOT NULL CHECK (status IN ('ACTIVE','STOPPED','ERROR')),
  consecutive_failures SMALLINT NOT NULL DEFAULT 0,
  last_error           TEXT,
  created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
  stopped_at           TIMESTAMPTZ
);
CREATE INDEX idx_stream_status ON stream_source (status, created_at);

CREATE TABLE stream_segment (
  id          TEXT PRIMARY KEY,
  stream_id   TEXT NOT NULL REFERENCES stream_source(id) ON DELETE CASCADE,
  seq         INTEGER NOT NULL,
  object_key  TEXT,
  task_id     TEXT REFERENCES analysis_task(id) ON DELETE SET NULL,
  status      TEXT NOT NULL CHECK (status IN ('PENDING','INGESTED','FAILED')),
  started_at  TIMESTAMPTZ,
  finished_at TIMESTAMPTZ,
  error_msg   TEXT,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (stream_id, seq)
);
CREATE INDEX idx_stream_segment_task ON stream_segment (task_id);
```

### 4.3 事务边界

- **创建任务**：`video_asset` 查询/创建 + `analysis_task` 插入同一事务；提交后入队。
- **幂等**：优先查 Redis；未命中再查 `(tenant_id, idempotency_key)`，并比对 `idempotency_request_hash`，避免 Redis 丢失导致重复任务。
- **阶段完成**：`task_stage` 更新 + 业务表写入 + `analysis_task.progress/current_stage` 同一事务。
- **报告生成**：`report` 插入 + `analysis_task` 状态更新同一事务；提交后写 `callback_delivery`。
- **删除**：DB 删除与对象清理分离；对象清理失败由 Scheduler 重试。
- **回调**：`callback_delivery` 状态与 `next_retry_at` 原子更新。

### 4.4 种子数据

- `rp_community_v1`：通用社区，`is_default=true`。
- `rp_ecommerce_v1`：电商广告，`is_default=false`。
- 开发环境创建一条 `webhook_key`（`tenant_id=dev`），生产由管理流程创建。

---

## 5. 状态机与任务编排

### 5.1 状态迁移

| 当前 | 允许下一状态 |
|------|--------------|
| `CREATED` | `QUEUED`、`CANCELLED` |
| `QUEUED` | `INGESTING`、`CANCELLED` |
| `INGESTING` | `PREPROCESSING`、`FAILED`、`CANCELLED` |
| `PREPROCESSING` | `TRANSCRIBING`、`FAILED`、`CANCELLED` |
| `TRANSCRIBING` | `PERCEIVING`、`FAILED`、`CANCELLED` |
| `PERCEIVING` | `RETRIEVING_RULES`、`FAILED`、`CANCELLED` |
| `RETRIEVING_RULES` | `JUDGING`、`FAILED`、`CANCELLED` |
| `JUDGING` | `AGGREGATING`、`FAILED`、`CANCELLED` |
| `AGGREGATING` | `COMPLETED`、`FAILED`、`CANCELLED` |
| `COMPLETED` | 终态 |
| `FAILED` | `QUEUED`（重试，从 `resume_stage` 恢复） |
| `CANCELLED` | 终态 |

- 任何非法迁移抛 `InvalidStateTransition`，不写库。
- 任一阶段失败（含能力缺失）立即写入 `task_stage.error_code` 与 `analysis_task.error_code`，任务 `FAILED`；不存在 `degradations` 与 `PARTIAL`。

### 5.2 任务创建

```text
1. 鉴权 → tenant_id
2. 校验 Idempotency-Key：命中且请求体哈希一致 → 返回原任务
3. 保存上传/下载到临时目录；限制大小/超时
4. ffprobe 校验格式/时长/音轨
5. 计算 SHA-256；查询 video_asset
6. 不存在则上传对象存储并插入 video_asset；存在则复用
7. 解析门禁目录并写 `rule_pack_snapshot`；插入 `analysis_task`（`CREATED`，`resume_stage=null`）
8. 更新 `QUEUED`；提交事务
9. 发送 Dramatiq 消息 `run_stage(task_id, 'INGESTING', 1)`
10. 入队失败：保持 QUEUED，由 Scheduler 补偿扫描重投
11. 返回 202 + taskId
```

鉴权模式：

- `AUTH_TOKEN_MODE=jwt`（Compose 默认）：校验 wgh-rag-system 本地会话凭证。算法固定 HS256，密钥 `AUTH_JWT_SECRET`（与对方 `WGH_AUTH_LOCAL_JWT_SECRET` 相同，≥32 字节），校验 `iss`/`aud`（默认 `wgh-local`）、`tokenType=local`、`exp`（30s skew）。claim 映射：`tenantId`→租户；`scopes`/`scope` 直通；`roles` 默认 `admin`→`{tasks:read,tasks:write,videos:delete,admin}`、`editor`→读写、`viewer`→只读，可用 `AUTH_ROLE_SCOPES_JSON` 覆盖。实现见 `app/api/jwt_auth.py`。
- `AUTH_TOKEN_MODE=registry`：Bearer Token 必须命中 `API_TOKENS_JSON` 或开发默认 `DEFAULT_API_TOKEN`，返回注册表 tenant/scopes。
- `AUTH_TOKEN_MODE=parse_only`（仅 dev/test 显式开关）：`base64url` 解析 payload，**不验签、不校验 `exp`**；缺少租户或非三段 JWT 返回 401。`APP_ENV=prod` 禁止该模式。
- `jwt` 模式密钥缺失或不足 32 字节时启动失败（fail-closed），不允许退回不验签。
- 启动日志输出 `auth_token_mode`；`parse_only` 额外输出 `auth_parse_only_enabled` 警告。`/readyz` 返回 `authMode` 与 `authWarning`。
- 三种模式都只产出 `Principal(tenant_id, scopes)`，后续授权逻辑不变。
- 反向签发：`backend/scripts/issue_token.py` 按同一 claim 结构（`iss/aud/sub/userId/roles/pv/tenantId/tokenType=local`）签发 Token，供调用 wgh-rag-system 接口。

**幂等**：`Idempotency-Key` + `tenant_id` + 请求体 SHA-256；有效期 24 小时。相同 Key 不同请求体 → `409 IDEMPOTENCY_CONFLICT`。

### 5.3 阶段执行（一阶段一消息）

Dramatiq 每次只执行一个阶段，完成后入队下一阶段。禁止在单条消息里跑完整条管线，否则 CPU/GPU 队列路由失效。

```text
run_stage(task_id, stage, attempt):
  task = load_task(task_id)
  if task.cancel_requested: mark CANCELLED; return
  acquire lock(task_id, stage)
  write task.current_stage = stage; task_stage RUNNING(attempt)
  try:
    STAGE_HANDLERS[stage](task)             # 单阶段，带超时
  except StageError as exc:
    write task_stage FAILED(error_code); task FAILED(resume_stage=stage)
    return
  persist result (idempotent by task_id/stage/attempt)
  write task_stage SUCCESS; task.progress = PROGRESS[stage]
  next = next_stage(stage)
  if next:
    queue.enqueue(next, task_id, attempt=1)  # 按阶段路由 CPU/GPU
  else:
    finalize: COMPLETED
```

- 锁：Redis `SET NX PX`，key=`lock:task:{taskId}:{stage}`，TTL = 阶段超时 + 60 秒。
- 心跳：执行期间每 10 秒更新 `analysis_task.heartbeat_at`；Scheduler 回收超过 5 分钟无心跳的 `RUNNING` 阶段。
- 重试：同阶段 `attempt+1` 重新入队；`resume_stage` 记录失败阶段；下游阶段 attempt 从 1 开始。
- 取消：每个消息开头检查 `cancel_requested`；已发出的 RAG 请求不强制中断。
- 消息级 `max_retries=0`，重试由本系统控制，避免 Dramatiq 与自定义重试叠加。

**阶段超时与进度**：

| 阶段 | 超时 | 进度 |
|------|------|------|
| `INGESTING` | 10 分钟 | 5 |
| `PREPROCESSING` | 15 分钟 | 20 |
| `TRANSCRIBING` | 20 分钟 | 45 |
| `PERCEIVING` | 30 分钟 | 70 |
| `RETRIEVING_RULES` | 3 分钟 | 75 |
| `JUDGING` | 45 分钟（含窗口预算） | 95 |
| `AGGREGATING` | 5 分钟 | 98 |
| `COMPLETED` | - | 100 |

### 5.4 阶段处理器

| 阶段 | 处理器 | 关键输出 | 致命失败 |
|------|--------|----------|----------|
| `INGESTING` | `IngestHandler` | `video_asset`、元数据 | 是 |
| `PREPROCESSING` | `PreprocessHandler` | 场景、帧、音频 | 是 |
| `TRANSCRIBING` | `TranscribeHandler` | `Transcript` | 是 |
| `PERCEIVING` | `PerceiveHandler` | 人物、观测、质量、视觉弱信号、OCR | 是 |
| `RETRIEVING_RULES` | `RuleCatalogHandler` | 门禁目录快照、判定输入 | 是（配置错） |
| `JUDGING` | `JudgeHandler` | `model_run`、findings | 是 |
| `AGGREGATING` | `AggregateHandler` | 结论、评分、报告 | 是 |

### 5.5 补偿扫描

Scheduler 每 30 秒：

- `QUEUED` 超过 10 分钟未消费 → 重新入队。
- `RUNNING` 心跳超过 5 分钟 → 标记 `FAILED`（`WORKER_LOST`），可从 `resume_stage` 人工重试。
- `callback_delivery` 到期 → 投递。
- `video_asset.expires_at` 到期 → 删除。
- 外部 RAG 窗口/模型可用性每 10 分钟校验一次；本系统只校验门禁目录版本与快照完整性。

---

## 6. 媒体处理详细设计

### 6.1 探测

```python
subprocess.run([
  "ffprobe", "-v", "error", "-protocol_whitelist", "file",
  "-print_format", "json", "-show_format", "-show_streams", path
], capture_output=True, timeout=30, check=True)
```

所有 ffmpeg/ffprobe 调用使用 argv 列表并附加 `-nostdin`、`-protocol_whitelist file`，禁止网络协议与 shell 拼接；转码/抽帧超时按 `min(10 分钟, 2 × 视频时长 + 60 秒)` 设置。

校验：

- 容器/编码在允许列表；有视频流。
- 时长 ≤ 1800 秒；文件 ≤ 2GB。
- 音频流为必需：无音轨直接返回 `NO_AUDIO_STREAM`，任务失败。

### 6.2 转码与抽帧

- 仅在编码不兼容或分析档位需要时转码；`-c:v libx264 -preset veryfast -crf 23`。
- 抽帧：
  - `fast` 0.5 fps，最长边 640。
  - `standard` 1 fps，最长边 960。
  - `deep` 2–5 fps，原始分辨率。
- 场景首帧、峰值帧、证据帧额外保存。
- 使用 `ffmpeg -ss ... -frames:v 1` 单帧截取；不拼接 shell。

### 6.3 场景切分

- 使用 PySceneDetect `ContentDetector`；阈值按档位配置。
- 碎片 <1 秒并入相邻场景；超长场景按 15 秒切分。
- 输出 `shot_id`、`start_ms`、`end_ms`。

### 6.4 音频

- 提取 16kHz 单声道 WAV：`-ac 1 -ar 16000 -vn`。
- 质量分析使用原始音轨；ASR 使用提取音频。
- 音频提取或指标计算失败 → `MEDIA_PROCESSING_FAILED`，不生成部分结果。

---

## 7. 感知分析详细设计

### 7.1 ASR

- 引擎：`faster-whisper`；默认 `small`（中文可用、CPU 可跑）；`ASR_DEVICE=auto` 时 GPU 用 `float16`，CPU 用 `int8`。
- 可选兜底链：`ASR_FALLBACK_ENABLED=true` 时按 `ASR_FALLBACK_MODELS`（默认 `medium,base`）顺序尝试；全部失败才抛 `AsrUnavailable`，能力预检同样按链校验并记录实际加载的模型。
- 参数：`language="zh"`、`vad_filter=True`、`word_timestamps=True`、`beam_size=5`。
- 输出：句级 `start_ms`、`end_ms`、`text`、`confidence`。
- 置信度：`exp(avg_logprob)` 截断到 `0–1`；`no_speech_prob` 高时标记低置信。
- 失败：重试 2 次；仍失败 → `FAILED`（`ASR_FAILED`/`ASR_UNAVAILABLE`），不返回空转写。

### 7.2 人物检测与跟踪

- 每 0.5 秒检测人脸/人体；场景切换强制检测。
- 跟踪：IoU + 外观直方图/embedding 距离；连续 3 帧确认，丢失 2 秒终止。
- 匿名 `person_key`（`p_1`、`p_2`），仅任务内有效。
- 不做人脸识别、聚类、跨任务关联；不保存生物特征模板。
- 输出：`start_ms`、`end_ms`、`screen_time_ms`、`screen_time_ratio`、`face_visibility_ratio`、`thumbnail_key`。

### 7.3 表情/手势/姿态/视线

- MediaPipe Face Mesh / Pose / Hands 提取关键点。
- 表情：嘴部/眉毛/眼部几何 + blendshape 规则，映射 `positive/neutral/negative/unknown` 与效价/唤醒度。
- 手势：开掌、指向、手扶脸、挥手等规则；统计频率与类型。
- 姿态：肩线、头部倾斜、身体稳定性。
- 视线：虹膜/头部朝向，估算看镜头比例。
- 每个观测带 `confidence`；遮挡/侧脸输出 `unknown`，不猜测。

### 7.4 质量指标

- 清晰度：Laplacian 方差归一化。
- 曝光：亮度均值 + 过曝/欠曝像素比例。
- 对比度：灰度标准差归一化。
- 噪点：高频残差估计。
- 抖动：帧间特征点位移。
- 音频：LUFS、峰值、削波比例、SNR、静音比例、语音占比。
- 所有指标写入 `media_segment.metrics_json`，供评分与判定使用。

### 7.5 OCR（P0）

- 引擎：PaddleOCR 最新版本地部署，GPU 优先；不提供备用引擎，缺失即启动失败。
- 输入：关键帧；输出文本、置信度、bbox、时间点。
- 识别字幕、贴纸、水印、二维码、联系方式、网址。
- 结果写入 `media_segment.ocr_text`；失败 → `OCR_FAILED`/`OCR_UNAVAILABLE`。

### 7.6 视觉弱信号（P0）

| 信号 | 计算方式 | 用途 |
|------|----------|------|
| `SKIN_EXPOSURE` | 肤色像素占比 + 区域集中度（OpenCV HSV） | 提示可能裸露，触发 `REVIEW` 候选 |
| `RAPID_MOTION` | 帧间光流/位移方差 | 提示打斗、剧烈动作 |
| `WEAPON_LIKE` | 细长高对比形状启发式（可选） | 提示疑似器械 |

- 输出 `visualFlags[] = {type, score, startMs, endMs}`，写入窗口 `metrics_json.visualFlags`。
- 仅作为 `signals.visualFlags` 输入判定，**不单独生成 `finding`**；单个信号不得直接 `REJECT`。
- 报告在 `processing` 记录 `visualWeakSignals`，明确视觉违规召回存在上限（属于能力说明，不是降级）。

---

## 8. 判定门禁目录与判定详细设计

### 8.1 判定门禁目录加载

```python
pack = catalog_pack(task.rule_pack_id)  # 静态目录，未知 ID -> RULE_PACK_INVALID
snapshot = {
  "rulePackId": pack["id"],
  "version": pack["version"],
  "windowModel": settings.wgh_rag_judge_model,
  "windowId": None,   # 知识库/窗口绑定在外部系统完成
  "kbIds": [],
  "promptVersion": pack["promptVersion"],
  "citationMode": settings.wgh_rag_citation_mode,
  "judgeRuns": settings.wgh_rag_judge_runs,
  "config": pack_config(pack),
}
```

- 目录来自 `app/judge/rule_catalog.py`，不落库、不检索；未知 ID → 422/`RULE_PACK_INVALID`。
- `window_model` 必须是外部 `/v1/models` 返回的可用窗口；知识库绑定在 wgh-rag-system 侧完成。
- 任务创建时快照，后续目录版本变更不影响历史任务。
- 保留目录的目的：`ruleRefs` 白名单、引用原文逐字校验、`minConfidence`/`minAgreement` 门禁；不是知识库。

### 8.2 判定输入

`JudgeInputBuilder` 输出 JSON：

```json
{
  "task": "judge_window",
  "video": {"durationMs": 186000, "language": "zh-CN"},
  "window": {"startMs": 42000, "endMs": 48000, "scene": "室内口播近景"},
  "persons": [
    {"personId": "p_1", "screenTimeRatio": 0.76, "expression": "兴奋", "gesture": "指向镜头"}
  ],
  "transcript": "这是全网最低价，今天不买就亏了",
  "ocrText": null,
  "signals": {"speechRate": 5.8, "volumeLufs": -16.2, "blurScore": 0.82,
              "visualFlags": [{"type": "SKIN_EXPOSURE", "score": 0.31}]},
  "retrievalHints": ["绝对化用语", "最低价", "虚假宣传"],
  "outputSchema": "violation_findings_v1",
  "citationMode": "SINGLE_PASS"
}
```

**窗口预算**：按档位限制判定窗口数（`fast` 15 / `standard` 40 / `deep` 80）。`WindowBudget` 先过滤无语音、无 OCR 变化、无人物变化且无视觉弱信号的窗口，再按风险线索排序；超出预算写入 `processing.windowBudget`（档位设计，不是降级）。

**截断优先级**（超 token 时）：

1. 保留窗口时间、人物 ID、转写首尾。
2. 截断 OCR 文本。
3. 截断人物细节（保留 ID、时长、主要表情/手势）。
4. 截断 signals 到关键字段。
5. 仍超限则返回 `RAG_OUTPUT_INVALID`，不降低判定强度继续。

### 8.3 RAG 调用

```python
client = WghRagClient(base_url, api_key)
resp = client.chat.create(
    model=window_model,
    messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
    stream=False,
)
```

- 每次投票轮次不传 `session_id`；两阶段在同一轮次复用。
- `judgeRuns=1` 时 `agreement=null`，决策上限 `REVIEW`，不得输出 `REJECT`。
- 超时 120 秒；连接/5xx/429 重试 3 次；401/403/404 不重试。
- 熔断：连续 5 次失败打开 60 秒。
- 原始响应写入 `model_run.output_json`，包含 `wgh_session_id`、耗时、估算 usage。

### 8.4 输出解析

1. 去除 Markdown 代码围栏。
2. 提取第一个完整 JSON 对象。
3. Pydantic/JSON Schema 校验。
4. 校验时间范围、人物 ID、`ruleRefs` 非空。
5. 失败 → 修复提示重试 2 次；仍失败 → `FAILED`（`RAG_OUTPUT_INVALID`），不产出部分报告。

### 8.5 一致性聚合

- 运行 3 次（可配置 1–5）。
- 聚合键：`category + subCategory + personId + 时间重叠`。
- 投票：
  - 出现 ≥ 2/3 且严重度一致 → 采纳。
  - 仅 1 次 → 低置信候选，不单独 `REJECT`。
  - 严重度不一致 → 取最高并标记分歧。
- `agreement = 采纳次数 / 有效运行次数`。
- 合并同键、间隔 ≤ 3 秒的相邻结论。
- 每次运行的 `model`、`promptVersion`、`sessionId`、`latency` 写入 `model_run`。

### 8.6 决策

| 条件 | 决策 |
|------|------|
| `HIGH` 且置信度 ≥ 0.70 且一致性 ≥ 2/3 | `REJECT` |
| `HIGH` 且置信度 0.50–0.70，或一致性 < 2/3 | `REVIEW` |
| `MEDIUM` 且置信度 ≥ 0.60 | `REVIEW` |
| 仅 `LOW`/无命中 | `PASS` |
| 规则覆盖不足/RAG/LLM 异常/解析失败 | `REVIEW` |
| 质量等级 D（门禁目录配置） | `REVIEW` |

> `judgeRuns=1` 时 `agreement` 为 `null`，不参与阈值比较，决策上限为 `REVIEW`。

---

## 9. 评分实现

评分口径以 [scoring-spec.md](scoring-spec.md) 为准。实现拆分：

| 类 | 职责 |
|----|------|
| `IndicatorCalculator` | 单指标计算与归一化（视觉/音频/人物/语言/制作） |
| `DimensionScorer` | 维度内加权、缺失重归一化、置信度 |
| `PersonAggregator` | 窗口 → 人物级，按出镜/说话时长加权 |
| `VideoScorer` | 人物级 → 视频级，五维总分与等级 |
| `ScoringConfig` | 权重、阈值、版本（门禁目录覆盖） |
| `ScoreExplainer` | `topDeductions`、`missingIndicators`、`comment` |

关键规则：

- P0 固定公式与阈值；P1 通过人工标注校准权重/阈值。
- 缺失指标不按 0 分；按可用权重重新归一化。
- 无人物/无语音时对应维度为 `null`，总分按剩余维度重算。
- 总分：`overallScore = Σ(d × w) / Σ(w)`，仅计入可用维度；不得把缺失维度按 0 分。
- 评分明细写入 `quality_score.detail_json`；报告写 `quality`。
- 评分与违规判定独立；质量 D 仅作为 `REVIEW` 提示。

---

## 10. 报告与证据详细设计

### 10.1 报告组装

```text
1. 读取 task/video/门禁目录快照/persons/findings/quality/model_run
2. 合并相邻结论；计算视频级 decision
3. 生成 report payload（Schema 1.0）
4. JSON Schema 校验
5. 写入 report(payload_json)
6. 写 callback_delivery（如有 callbackUrl）
7. 更新 task COMPLETED
```

- 报告不可变；同一任务重复 GET 返回同一 payload。
- 重新分析创建新任务，不覆盖旧报告。
- `processing` 包含阶段、模型/提示词/规则包/模板版本、估算 Token、窗口预算与视觉弱信号。
- `processing.templateVersion` 默认 `p1-html-v1`（JSON 报告与 HTML/PDF 共用模板版本）。

### 10.2 证据

- 报告只存对象键：`tasks/{taskId}/evidence/{findingId}_{ts}.jpg`。
- 读取报告时不生成 URL；前端调用 `POST /api/v1/evidence/url` 刷新。
- 签名 URL 默认 900 秒；只允许该任务的对象键。
- 证据帧生成时保留原片时间点，不修改原片。

### 10.3 报告模板（P0）

- Jinja2 模板 + WeasyPrint PDF；模板版本写入 `REPORT_TEMPLATE_VERSION`。
- 渲染时生成短期签名 URL，不持久化。
- 敏感字段脱敏；PDF 字体需覆盖中文。
- WeasyPrint 为启动必需能力；缺失则服务不启动，`/readyz` 返回 503。

---

## 11. API 实现详细设计

### 11.1 路由与依赖

- `APIRouter(prefix="/api/v1")`；健康检查独立。
- 依赖：`get_db`、`get_tenant`、`require_scope`、`rate_limit`、`request_id`。
- 路由使用同步 `def` 时由 FastAPI 线程池执行；需要 `async def` 的端点内，SDK/boto3 等同步调用必须走 `run_in_threadpool`，禁止阻塞事件循环。
- 统一异常处理：`AppError` → 标准错误包络；未捕获异常 → `INTERNAL_ERROR`，记录 traceId。
- 请求体/响应使用 Pydantic；`response_model_exclude_none=False`，保证字段稳定。

### 11.2 创建任务处理器

```text
POST /tasks:
  tenant = require_scope("tasks:write")
  key = Idempotency-Key
  if key: cached = idem.get(tenant, key, body_hash); if cached: return cached
  source = parse multipart/json
  tmp = download_or_save(source)
  meta = probe(tmp)
  validate(meta)
  video = upsert_video(tmp, meta)
  task = create_task(tenant, video, rule_pack, profile, callback)
  enqueue(run_task, task.id)
  idem.put(tenant, key, body_hash, task)
  return 202
```

- 上传使用流式写临时文件，避免内存占用。
- URL 下载：仅允许 `http/https`；先解析 DNS 再校验目标 IP，拒绝私网、回环、链路本地与云元数据地址；重定向 ≤3 次且每跳重新校验；下载上限 2GB、超时 10 分钟。
- 幂等缓存：先查 Redis；未命中回查 `(tenant_id, idempotency_key)` 与请求体哈希，避免缓存丢失造成重复任务。
- 返回 `reportUrl` 相对路径。

### 11.3 查询与报告

- 查询任务：读 `analysis_task` + 最新阶段 + result 摘要。
- 报告：`report` 表命中直接返回；未完成 → `409 REPORT_NOT_READY`。
- `Cache-Control: no-store`；报告内容不做服务端缓存。

### 11.4 证据 URL

```text
POST /evidence/url:
  require_scope("tasks:read")
  task = get_task(body.taskId, tenant)
  for key in body.objectKeys:
    assert key.startswith(f"tasks/{task.id}/evidence/")
    url = object_store.presign_get(key, ttl=900)
  return urls
```

- 越权/不存在 → `404 EVIDENCE_NOT_FOUND`。
- 批量上限 50 个 key。

### 11.5 取消与重试

- 取消：`QUEUED` 直接标记；处理中设置 `cancel_requested`，阶段检查点退出。
- 重试：仅 `FAILED`；重置失败阶段及之后阶段，保留已成功产物。
- 两者都写审计。

### 11.6 限流

- Redis 滑动窗口/令牌桶，按 Token + 接口。
- 超限返回 `429` + `Retry-After`。
- 创建任务额外检查队列积压。

---

## 12. 集成与回调详细设计

### 12.1 RAG 客户端

- `WghRagClient` 封装在 `integration/wgh_rag_client.py`。
- 启动时 `capabilities.check_capabilities()` 校验窗口模型；失败则服务不启动，`/readyz` 返回 503 与 `missing[]`。Scheduler 每 10 分钟刷新。
- RAG 并发由 Redis 全局令牌桶控制（默认 4），跨 Worker 共享；429 退避期间释放令牌。
- `RagGateway` 接口不暴露 SDK 类型。
- 错误映射表见接口设计 5.6；任何异常不得自动 `PASS`。

### 12.2 对象存储

- `S3ObjectStore` 使用 boto3；`endpoint_url` 支持 MinIO/OSS/S3。
- `LocalObjectStore` 写入共享卷，`presign_get()` 返回本服务 `GET /api/v1/objects/{key}?expires=&signature=` 的 HMAC 签名地址；签名基于 `OBJECT_STORE_URL_SECRET`（缺省回退 `WEBHOOK_SECRET`），下载端点校验签名与过期时间。`delete_prefix` 递归删除并返回数量，留存清理无需区分后端。

**本地后端与 S3 的等价/差异**

| 能力 | 本地共享卷 | S3/MinIO |
|------|-----------|----------|
| ObjectStore 接口 | 完全一致 | 完全一致 |
| 私有访问 | HMAC 签名 + 过期校验 | 预签名 URL + 过期 |
| 前缀删除/留存清理 | 一致 | 一致 |
| 多副本 | 需共享卷，不适合无状态扩容 | 天然共享 |
| SSE/生命周期/分片 | 不支持（依赖卷加密与应用层清理） | 支持 |
| 公共可达性 | 由 `PUBLIC_BASE_URL` 决定，需 API 可被客户端访问 | 由对象存储端点决定 |
- 私有桶；`SSE` 默认 AES256。
- 生命周期按前缀配置：`videos/` 7 天、`tasks/*/frames/` 与 `tasks/*/evidence/` 30 天、`reports/` 180 天；整桶兜底 365 天。禁止用单一 30 天规则覆盖整桶。
- 大文件分片上传：阈值 100MB，分片 8MB；预签名 GET 900 秒。
- 本地文件系统实现仅用于开发，不用于生产。

### 12.3 回调与密钥轮换

- `webhook_key` 表按 `tenant_id` 存密钥；`secret_encrypted` 用主密钥加密。
- 发送时读取该租户 `ACTIVE` 密钥，写 `X-Key-Id`。
- 轮换：新密钥 `ACTIVE`，旧密钥 `RETIRING`，`overlap_until = now + 7d`；到期后 `RETIRED`。
- 接收方按 `X-Key-Id` 选择密钥；P0 可单密钥，但头必须存在。
- 签名：`sha256=HMAC-SHA256(secret, raw_body)`；时间戳窗口 5 分钟。
- 投递失败写 `callback_delivery`，Scheduler 按 1s/5s/30s/2min/10min 重试。

### 12.4 GPU 路由

- 队列：`tasks.cpu`、`tasks.gpu`。
- `run_stage` 消息按阶段选择队列：接入/预处理/聚合走 `tasks.cpu`；ASR、视觉、OCR 按配置走 `tasks.gpu` 或 `tasks.cpu`；阶段完成后入队下一阶段。
- GPU 优先：`ASR_DEVICE/VISION_DEVICE/OCR_DEVICE=auto` 自动探测；GPU Worker 启动时设置 `CUDA_VISIBLE_DEVICES`，一进程一 GPU。
- 未启用 GPU 池时阶段在 CPU 队列执行，能力不减；不存在“GPU 失败回退 CPU”的隐式降级。

### 12.5 错误码与失败语义

| 错误码 | 触发阶段 | 含义 |
|--------|----------|------|
| `SOURCE_MISSING` | INGESTING / PREPROCESSING | 源对象/音频对象缺失 |
| `MEDIA_PROCESSING_FAILED` | PREPROCESSING / PERCEIVING | ffmpeg 或帧/音频处理失败 |
| `NO_AUDIO_STREAM` | PREPROCESSING | 无音轨 |
| `ASR_UNAVAILABLE` / `ASR_FAILED` | TRANSCRIBING | ASR 缺失或推理失败 |
| `VISION_UNAVAILABLE` / `VISION_FAILED` | PERCEIVING | OpenCV/MediaPipe 缺失或推理失败 |
| `NO_PERSON_DETECTED` | PERCEIVING | 全部窗口未检测到人物 |
| `OCR_UNAVAILABLE` / `OCR_FAILED` | PERCEIVING | PaddleOCR 缺失或识别失败 |
| `RULE_PACK_SNAPSHOT_INVALID` | RETRIEVING_RULES | 快照缺 `windowModel` |
| `NO_JUDGE_WINDOWS` | JUDGING | 无可判定窗口 |
| `RAG_UNAVAILABLE` / `RAG_OUTPUT_INVALID` | JUDGING | 全部轮次失败 / 输出不合 Schema |
| `QUALITY_METRICS_MISSING` | AGGREGATING | 无可计算质量指标 |
| `STAGE_TIMEOUT` / `STAGE_FAILED` | 任意 | 超时或未分类异常 |
| `WORKER_LOST` | Scheduler | 心跳过期 |

失败写入 `task_stage.error_code/error_msg` 与 `analysis_task.error_code/error_msg`；同一事务提交，供 API 与回调读取。

### 12.6 直播拉流（P2-A）

- 表：`stream_source`、`stream_segment`（见 4.2）。
- `StreamSupervisor` 运行在 Scheduler 进程，轮询 `ACTIVE` 流：
  1. `seq = max(seq)+1`；
  2. `ffmpeg -rtsp_transport tcp -i <url> -t <segmentSeconds> -c copy -movflags +faststart`；
  3. 上传 `streams/{streamId}/segments/{seq}.mp4`；
  4. 以 `source_type=stream` 调用 `create_task`，写 `stream_segment.task_id`；
  5. 入队 `INGESTING`。
- 失败：`consecutive_failures += 1`；达到 `STREAM_MAX_CONSECUTIVE_FAILURES` 置 `ERROR` 并停止。
- API：`POST /api/v1/streams`、`GET /api/v1/streams`、`GET /api/v1/streams/{id}`、`POST /api/v1/streams/{id}/stop`。

---

## 13. 部署与运维详细设计

### 13.1 Docker Compose

```yaml
services:
  api:        { build: ., command: "uvicorn app.main:app --host 0.0.0.0 --port 8000" }
  worker:     { build: ., command: "python -m app.worker --queues tasks.cpu" }
  worker-gpu: { build: ., command: "python -m app.worker --queues tasks.gpu", profiles: ["gpu"] }
  scheduler:  { build: ., command: "python -m app.scheduler" }
  postgres:   { image: "postgres:15" }
  redis:      { image: "redis:7" }
  objdata:    { volume: "共享对象卷" }
```

- `api`/`worker`/`scheduler` 共享全能力镜像（ffmpeg、Pango/Cairo、OpenCV/MediaPipe、中文字体）。
- 健康检查：`/healthz`（进程）、`/readyz`（DB/Redis/全能力）；Worker/Scheduler 心跳。
- 生产：API 多副本、Worker 分组、Scheduler 单活租约、DB 主备、对象存储独立。
- GPU 优先通过 `GPU_WORKER_ENABLED=true` 与 `worker-gpu` 池启用；CPU-only 环境以 CPU 执行。

### 13.2 运维任务

| 任务 | 频率 | 负责 |
|------|------|------|
| 留存清理 | 每小时 | Scheduler |
| 模型输出清理 | 每日 | Scheduler（30 天后清空 `model_run.output_json`） |
| 回调重试 | 每 30 秒 | Scheduler |
| 补偿扫描 | 每 30 秒 | Scheduler |
| 窗口配置校验 | 每 10 分钟 | Scheduler |
| 对象生命周期 | 云/存储策略 | 基础设施 |
| 数据库备份 | 每日 | 基础设施 |

### 13.3 可观测性

- 指标：任务状态、阶段耗时、队列深度、RAG 错误、判定一致性、估算 Token/成本、失败错误码分布、能力就绪状态、存储量。
- 日志：`traceId`、`taskId`、`stage`、`durationMs`、`errorCode`；不记录密钥/完整敏感信息。
- 追踪：任务级 trace；RAG 调用 span 记录窗口/模型/延迟。
- 告警：失败率、队列积压、RAG 429/5xx、GPU OOM、回调失败、成本超预算。

### 13.4 运行手册

| 场景 | 处理 |
|------|------|
| 队列积压 | 扩容 Worker；暂停低优先级；检查 RAG 限流 |
| RAG 不可用 | 熔断；任务 `FAILED`（`RAG_UNAVAILABLE`）并告警；恢复后人工重试 |
| 能力缺失（ffmpeg/OCR/ASR/PDF） | `/readyz` 503；修复依赖后重启，不使用备用实现 |
| 直播连续失败 | `stream_source.status=ERROR`；检查源地址/网络后重新创建流 |
| GPU OOM | 降低 batch/分辨率；切 CPU；告警 |
| 对象存储失败 | 任务失败可重试；检查桶/密钥/网络 |
| 回调失败 | 检查 `callback_delivery`；手动重投 |
| 密钥轮换 | 新密钥激活；观察 7 天；旧密钥退休 |

---

## 14. 测试设计

### 14.1 单元测试

- 评分：每个指标归一化、缺失重归一化、等级边界。
- 一致性：投票、严重度分歧、合并窗口。
- 决策：矩阵每一条。
- 引用解析：代码围栏、缺字段、越界时间、非知识库 ruleId。
- 幂等：同 Key 同/不同请求体。
- 回调签名：正确/错误/重放。
- 阶段调度：一阶段一消息、CPU/GPU 队列选择、失败后从 `resume_stage` 恢复。
- 判定预算：窗口上限截断、风险排序、单轮 `agreement=null` 且上限 `REVIEW`。

### 14.2 集成测试

- 使用 MockRagGateway + 本地共享卷对象存储。
- 任务创建 → 全阶段 → 报告；检查 DB 状态与对象键。
- 失败注入：ASR 失败、RAG 429、JSON 非法、S3 失败、Worker 崩溃、阶段消息丢失（补偿重投）。
- API 契约：Pydantic/JSON Schema、错误码、幂等、分页。

### 14.3 端到端与性能

- 100 条真实视频，覆盖两个规则包；成功率 ≥98%。
- 20 并发压测，P95 ≤6 分钟（5 分钟 1080p 标准档）。
- RAG 故障演练：任务全部 `FAILED`（`RAG_UNAVAILABLE`），无错误 `PASS`、无部分报告。
- 能力缺失演练：移除 ffmpeg/PaddleOCR 后启动失败，`/readyz` 返回 `missing[]`。
- 直播切片演练：ACTIVE 流持续产出任务；连续失败达到阈值置 `ERROR`。
- 留存/删除/审计验证。
- 真实 RAG 契约测试：窗口、session、错误映射。

### 14.4 测试数据

- 短视频、长视频、无音轨、无人脸、多人、低清晰度、违规/正常样本。
- 评测集与评分标注集分离，避免调参污染。

---

## 15. P0 实施顺序

| 阶段 | 内容 | 退出条件 |
|------|------|----------|
| P0-1 | 包结构、配置、DB 迁移、鉴权、健康检查 | 服务可启动，迁移可回滚 |
| P0-2 | 任务创建、上传/URL、探测、对象存储、队列 | 创建任务并落库/入队 |
| P0-3 | 预处理、ASR、人物/质量、Mock RAG | 单视频产出阶段结果 |
| P0-4 | 规则包、真实 RAG、解析、投票、决策 | 两个规则包可判定 |
| P0-5 | 评分、报告、API、Webhook、证据 URL | 报告可读，回调可送达 |
| P0-6 | 留存/删除/审计、Scheduler、指标 | 生命周期可验证 |
| P0-7 | 100 条评测、20 并发、故障演练 | 达到验收指标 |
| P0-8 | 能力预检、无降级语义、HTML/PDF | 缺依赖启动失败；失败任务无报告 |
| P2-A | 直播拉流切片、StreamSupervisor、streams API | 切片持续产出并复用管线 |

---

## 16. 风险与待验证项

| 风险 | 验证方式 | 缓解 |
|------|----------|------|
| faster-whisper GPU 兼容/显存 | P0-3 Spike | CPU 可执行（能力不减）；模型/计算类型可配 |
| MediaPipe 多人跟踪稳定性 | P0-3 样本测试 | 关键帧级 IoU 跟踪；人工复核；后续换检测器 |
| PaddleOCR 镜像体积/速度 | P0-3 Spike | GPU 优先；镜像预装模型 |
| RAG 输出不稳定 | P0-4 契约测试 | 3 轮投票；Schema 校验；失败即 `FAILED` |
| 对象存储后端差异 | P0-2 Spike | 本地共享卷与 MinIO/S3 各跑一遍签名下载、前缀删除与留存清理 |
| Dramatiq 重试/延迟语义 | P0-2 Spike | 自定义重试中间件；消息级 `max_retries=0`；Scheduler 兜底 |
| 判定窗口上限导致覆盖不足 | P0-7 评测 | 按风险排序截断；报告标注；必要时提高 RAG 并发或上限 |
| CPU ASR 时延超预算 | P0-3 Spike | GPU 优先；CPU 环境接受较低吞吐 |
| 对象生命周期误删报告 | P0-6 | 按前缀规则 + 365 天兜底；上线前 dry-run 校验 |
| 多租户密钥迁移 | P0-5 | 默认租户密钥；`X-Key-Id` 预留 |
| 存储成本 | P0-6 | 生命周期、分辨率上限、留存配置 |

> 本文档为详细设计，不包含源码；实现时以本文件、接口设计与评分规范为准，任何偏离需走设计变更。

---

## 17. 说话人分离实现

### 17.1 模块与依赖

- 文件：`app/perception/diarization.py`。
- 依赖：`torch`、`torchaudio`、`pyannote.audio`；模型 `pyannote/speaker-diarization-3.1`，通过 `HF_TOKEN` 授权。
- 配置：`DIARIZATION_MODEL`、`DIARIZATION_DEVICE`（`auto/cpu/cuda`，`auto` 时按 `torch.cuda.is_available()` 选择）、`DIARIZATION_MIN_SPEAKERS`、`DIARIZATION_MAX_SPEAKERS`。
- 管道按 `(model, device)` 进程内缓存，避免每任务重复加载；`capabilities.deep` 启动时实际加载一次。

### 17.2 执行流程

1. `TRANSCRIBING` 阶段完成 ASR 后，下载同一 `audio.wav` 调用 `diarize(audio_path, settings)`。
2. 管道输出 `SpeakerTurn(speaker, start_ms, end_ms, confidence)` 列表；空列表视为失败。
3. 对每条 ASR 句调用 `assign_speaker(start_ms, end_ms, turns)`：
   - 计算与各轮次的时间重叠，取重叠最大者；
   - 返回 `(speaker, overlap_ratio)`；无重叠时 `overlap=0` 且归属最近轮次。
4. 转写文件写入逐句 `speaker`/`speakerOverlap` 与 `speakers[]`（`summarize()` 按轮次累计时长、占比，按开始时间排序）。
5. `speaker_turn` 表按任务先删后插，供聚合阶段复算。

### 17.3 失败语义

| 场景 | 错误码 | 行为 |
|------|--------|------|
| 依赖/模型/Token 缺失 | `DIARIZATION_UNAVAILABLE` | 阶段失败，任务 `FAILED` |
| 推理异常或无轮次 | `DIARIZATION_FAILED` | 阶段失败，任务 `FAILED` |
| 单说话人 | 正常 | `speakers` 仅 1 条，不虚构多人 |

### 17.4 报告

`report.speakers[]`：`speakerId`、`speakingMs`、`speakingRatio`、`turnCount`；HTML/PDF 渲染“说话人”表；JSON 与页面字段一致。

---

## 18. 细粒度手势实现

### 18.1 模块

- 文件：`app/perception/gesture.py`；MediaPipe Hands（`GESTURE_MODEL_COMPLEXITY` 可配）。
- 输出 `HandGesture(label, confidence, hand)`，`as_dict()` 转为 `{"label","confidence","hand"}`。
- 标签集合：`VICTORY`、`POINTING`、`OPEN_PALM`、`FIST`、`THUMBS_UP`、`THUMBS_DOWN`、`CALL_ME`、`OK`、`PINCH`、`UNKNOWN`。

### 18.2 分类规则

基于 21 个关键点的确定性几何判定（不使用二次模型）：

- 手指伸展：指尖到腕距离 > 对应 PIP 到腕距离 × 阈值；
- 拇指伸展：拇指尖到腕距离与掌宽比较；
- 组合判定：V（食指+中指）、指向（仅食指）、张开掌、握拳、拇指上下、OK/PINCH（拇指与食指指尖距离）、CALL_ME（拇指+小指）；
- 置信度取 MediaPipe 手部关键点置信度，`UNKNOWN` 不参与 `gestureActivity`。

### 18.3 链路接入

1. `PERCEIVING` 每关键帧执行一次，写入 `metrics["gestures"]`。
2. 若该窗口有主人物，附加到 `metrics["persons"][0].gesture["fineGrained"]`，并随 `PersonObservation.gesture_json` 落库。
3. `score_from_segments` 的 `performance.gestureActivity` 优先统计“存在明确手势标签的观测 / 总观测”；否则回退 Pose 手腕/肩线。
4. 失败语义：`GESTURE_UNAVAILABLE`（模型不可用）、`GESTURE_FAILED`（推理异常），均使任务 `FAILED`。

---

## 19. 评分校准实现

### 19.1 数据表

`scoring_sample`：

| 列 | 类型 | 约束 |
|----|------|------|
| `id` | varchar(64) | PK |
| `tenant_id` | varchar(64) | 非空，索引 |
| `task_id` | varchar(64) | FK `analysis_task`，级联删除 |
| `evaluator` | varchar(64) | 非空 |
| `overall_score` | numeric(5,2) | 0–100 |
| `grade` | varchar(2) | 可空，A/B/C/D |
| `dimension_scores` | json(b) | 五维分 |
| `notes` | text | 可空 |
| `source` | varchar(16) | 固定 `MANUAL` |
| `created_at` | timestamptz | 默认 now |

唯一约束：`(tenant_id, task_id, evaluator)`。

`calibration_run`：

| 列 | 类型 | 说明 |
|----|------|------|
| `id` | varchar(64) | PK |
| `tenant_id` | varchar(64) | 非空 |
| `status` | varchar(16) | `COMPUTED/ACTIVE/ARCHIVED` |
| `sample_count` | int | 参与拟合样本数 |
| `metrics_json` | json(b) | 见 8.3 |
| `config_json` | json(b) | `weights/thresholds/intercept/method` |
| `created_by` / `created_at` / `activated_at` | - | 审计 |

索引：`(tenant_id, status, created_at)`。

### 19.2 拟合实现

`app/report/calibration.py`：

1. 过滤五维齐全样本；不足 `CALIBRATION_MIN_SAMPLES` 抛 `CalibrationError`，API 映射 422。
2. `β=(XᵀX+λI)⁻¹Xᵀy`，`λ=1e-3`，截距不正则；权重 `max(β,0)` 归一化。
3. 截距重估、预测分裁剪到 0–100。
4. 等级阈值按人工等级占比取分位数，保证 A>B>C 且至少差 1 分；无等级时用默认阈值并标注方法。
5. 计算 `baselineMae`、`calibratedMae`、`maeImprovement`、`spearman`、`gradeAgreement`。

### 19.3 生效与应用

- `POST /scoring/calibrations`：仅 `admin`；生成 `COMPUTED`。
- `activate`：同租户旧 `ACTIVE` 转 `ARCHIVED`，目标转 `ACTIVE` 并记录 `activated_at`。
- `deactivate`：全部转 `ARCHIVED`。
- `AGGREGATING`：查询租户 `ACTIVE` 校准，`config_from_json` 后传入 `score_from_segments`；`calibration.applies(dimensions)` 不满足时按 RULE 模式计算。
- 报告写 `quality.scoringMode`、`quality.calibrationId`、`processing.scoringMode`、`processing.calibrationId`。

---

## 20. 评测与训练平台实现

### 20.1 评测数据表

`eval_dataset`：`id`、`tenant_id`、`name`（租户内唯一）、`description`、`rule_pack_id`、`status`、`created_by`、`created_at`。

`eval_sample`：`id`、`dataset_id`（FK，级联）、`task_id`（FK，级联）、`labeler`、`split`（`DEV/TEST`）、`ground_truth_json`、`notes`、`created_at`；唯一 `(dataset_id, task_id, labeler)`。

`eval_run`：`id`、`dataset_id`（FK）、`tenant_id`、`status`（`RUNNING/COMPLETED/FAILED`）、`sample_count`、`metrics_json`、`config_json`、`report_key`、`error_msg`、`created_by`、`started_at`、`finished_at`、`created_at`。

迁移：`migrations/versions/0002_p2b_platform.py`，按 `Base.metadata.tables[...].create(checkfirst=True)` 建表，支持重复执行。

### 20.2 匹配与指标

`app/evaluation/metrics.py`：

1. `parse_violations` 支持 `{"violations":[...]}` 或数组，缺类目跳过，`endMs<startMs` 归一到起点。
2. `temporal_iou`：交集 / 并集。
3. `match_sample`：对每条人工标注选同 `category`（且 `subCategory` 一致，若标注提供）的最大 IoU 预测，`IoU ≥ threshold` 记为 TP，否则 FN；未匹配预测为 FP；一对一占用。
4. `aggregate`：整体与逐类目 `tp/fp/fn/precision/recall/f1`，`severityAccuracy = 严重度一致 TP / TP`。
5. 空分母返回 0，不做 0/0 占位。

### 20.3 运行与报告

`app/evaluation/service.py`：

- `evaluate_samples` 读取每样本任务 `Report.payload_json.violations`；缺报告记录 `errors[]`。
- `create_eval_run` 创建 `RUNNING` 运行，聚合指标，`metrics.errors` 与 `evaluatedSamples` 一并写入。
- 全部样本缺报告：状态 `FAILED`，`error_msg="no sample had a report to evaluate"`，不写报告。
- 有结果：`COMPLETED`，Markdown 报告写对象存储 `eval/{runId}/report.md`，`reportKey` 落库。
- Markdown 内容：评测集/运行 ID、样本数、IoU 阈值、总体指标、分类别指标、漏报样例（≤50）、误报样例（≤50）、未评测样本。

### 20.4 入口

- HTTP：`app/api/routers/evaluation.py`（见接口设计 13）。
- CLI：

```bash
cd backend
python -m app.evaluation.cli --dataset-id evalds_xxx --output /tmp/eval.md --iou 0.3 [--persist]
```

`--persist` 时以 `SYSTEM` 身份写入 `eval_run` 并上传报告；否则仅输出本地 Markdown。

### 20.5 训练骨架

`app/training/schema.py` + `app/training/train.py`：

- 输入 JSON 配置（`TrainConfig`）：`dataset_id`（必填）、`backbone`、`epochs`、`learning_rate`、`batch_size`、`seed`、`output_dir`、`notes`。
- 校验评测集存在、样本数 ≥ 5；配置非法返回码 2，样本不足返回码 3。
- 导出 `{output_dir}/{runId}/dataset.jsonl`，每行包含任务、标注、split、报告摘要（缺失报告时 `report=null`）。
- 写同目录 `run_manifest.json`：`runId`、`status="SCAFFOLD_ONLY"`、`trainingExecuted=false`、`reason`、`dataset`、`config`、`artifacts`、`metrics=null`。
- 不导入训练框架、不下载权重、不产出任何指标或模型。

示例：

```bash
cd backend
python -m app.training.train --config scripts/train.example.json --output-dir var/training
```

---

## 21. 规则包与测试样本实现

### 21.1 规则定义

`app/knowledge/rule_packs.py`：

- `COMMUNITY_RULES` / `ECOMMERCE_RULES` 各 10 条；统一结构：`ruleId`、`title`、`category`、`subCategory`、`severity`、`match`（关键词、OCR 关键词、时间容差）、`thresholds`（`minConfidence`、`minAgreement`）、`promptGuidance`、`citation`、`positiveExamples`、`negativeExamples`。
- `RULE_PACKS` 定义包级 `id/name/version/isDefault/description/scope/thresholds/rules`；`pack_config()` 生成落库配置；`default_pack()` 返回默认包。

### 21.2 落库与快照

- `ensure_rule_packs(session, settings)` 逐包幂等写入；已存在且 `config.rulePackVersion` 变化时刷新名称、版本、提示词版本与配置。
- `snapshot_rule_pack` 将 `config`（含 rules/thresholds）写入任务快照，保证判定与事后复算使用同一版本。
- 种子脚本：

```bash
cd backend
python -m scripts.seed_rule_packs
```

输出每包规则条数与默认标记；不生成判定结果。

### 21.3 判定链路

1. `RETRIEVING_RULES` 校验快照 `config.rules` 非空、`ruleId` 非空且唯一。
2. `JUDGING` 将 `rulePack` 注入窗口 payload；提示词要求 `ruleRefs.ruleId` 只能来自 `rulePack.rules`，`quote` 摘自 `citation/promptGuidance`。
3. 持久化前：
   - 丢弃不在规则包内的 `ruleId`；
   - 丢弃 `confidence < rule.thresholds.minConfidence` 的引用；
   - 校验 `quote` 必须是规则 `citation/promptGuidance/title` 的逐字片段（忽略空白），不满足即丢弃该引用；
   - 无有效引用的 finding 不落库；
   - `title` 为空时用规则标题补齐。
4. `decision`：仅当 `severity=HIGH`、`rejectOnHighSeverity=true`、投票一致率非空且 `≥ minAgreement` 时为 `REJECT`，否则 `REVIEW`。

### 21.4 测试样本

- 位置：`testdata/`；`samples.json` 定义 25 个样本（20 个违规 + 5 个反例），覆盖两个规则包全部 20 条规则。
- `generate.py`：ffmpeg 纯色背景 + 中文 `drawtext` + TTS 旁白 + 色块动态元素；支持 `--list`、`--only`；输出 `videos/` 与 `manifest.json`（sha256、真实时长、分辨率、规则、预期结论）。
- 分辨率/时长分层：640x360（4）、854x480（6）、1280x720（15）；8s/10s/12s。
- 信号通道：`ocr`（仅画面）、`asr`（仅旁白）、`both`，用于分别验证 OCR/ASR 通道。
- 不含真实人物影像；说明见 `testdata/README.md`。
