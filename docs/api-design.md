# AI 视频人物分析系统 接口设计

| 项目 | 内容 |
|------|------|
| 文档版本 | V1.8 |
| 编制日期 | 2026-11-30 |
| 文档状态 | 已评审，与详设 V1.3、前端实现对齐 |
| 需求基线 | [需求分析文档 V0.8](requirements-analysis.md)（Q1–Q16 + 第 15 节 8 项评审 + 无降级口径 + 第 16 节扩展能力） |
| 关联设计 | [概要设计 V1.6](design-overview.md)、[详细设计 V1.5](detailed-design.md) |
| 技术栈 | 后端 Python 3.11（禁止 Java/JVM/Spring）；前端 Vue 3 仅消费本契约 |
| 接口范围 | 北向 REST API、Webhook、RAG 集成接口、内部适配器接口 |
| 协议 | HTTPS + JSON；上传使用 `multipart/form-data` |

---

## 1. 范围与约定

### 1.1 范围

本文定义：

1. 业务系统/审核端调用本系统的北向 REST API。
2. 本系统向业务系统发送的 Webhook 事件。
3. 本系统调用 wgh-rag-system 的内部集成接口（OpenAI 兼容 `/v1`）。
4. 媒体、感知、判定、存储等内部适配器接口。

不包含：wgh-rag-system 自身的 API 定义、第三方模型 API、前端页面。

> 本系统全部服务与内部接口均使用 Python 实现，不引入 Java/JVM/Spring 依赖；外部 wgh-rag-system 只通过 HTTP 调用。

### 1.2 Base URL

```text
https://{host}/api/v1                 # 直连 API（宿主 18000）
https://{host}/video-analysis/api/v1  # 经统一入口 18088 的 AIVA 前缀
```

- 版本通过 URL 路径 `v1` 管理。
- 健康检查与指标不在 `/api/v1` 下：`/healthz`、`/readyz`、`/metrics`（统一入口未代理健康检查，健康检查请直连 18000）。
- 经统一入口时，前端构建基路径为 `/video-analysis/`，API 基路径为 `/video-analysis/api`；网关剥离 `/video-analysis` 前缀后转发到 `/api/`。
- 所有时间使用 ISO 8601，带时区，例如 `2026-11-30T09:00:00+08:00`。
- 所有时长使用毫秒整数，字段名以 `Ms` 结尾。

### 1.3 鉴权与 scope

请求头：

```http
Authorization: Bearer <access_token>
```

北向 Token 按调用方发放，支持以下 scope：

| scope | 权限 |
|-------|------|
| `tasks:write` | 创建任务、取消、重试 |
| `tasks:read` | 查询任务、列表、报告 |
| `videos:delete` | 删除视频及关联数据 |
| `admin` | 指标、运维、评测运行与校准管理接口 |

- 缺失/无效 Token → `401 UNAUTHORIZED`。
- scope 不足 → `403 FORBIDDEN`。
- 北向 Token 与 RAG API Key 完全分离，RAG Key 不暴露给调用方。

鉴权模式（`AUTH_TOKEN_MODE`）：

| 模式 | 行为 |
|------|------|
| `jwt`（Compose 默认） | 校验 wgh-rag-system 本地会话凭证：HS256、共享密钥 `AUTH_JWT_SECRET`（= 对方 `WGH_AUTH_LOCAL_JWT_SECRET`，≥32 字节）、`iss`/`aud`（默认 `wgh-local`）、`tokenType=local`、`exp`（含 30s skew）；`roles` 默认映射 `admin`→全量、`editor`→读写、`viewer`→只读，`scopes`/`scope` claim 直通，租户取 `tenantId`/`tenant` |
| `registry` | Bearer Token 命中 `API_TOKENS_JSON` / `DEFAULT_API_TOKEN`，使用注册表 tenant/scopes |
| `parse_only` | 仅 dev/test 显式开关：只解析 payload，不验签、不校验过期；`APP_ENV=prod` 禁止 |

- 签名/`iss`/`aud`/`exp` 任一不符即 401；密钥与 issuer/audience 全部来自配置，不硬编码。
- 服务间调用对方接口时用 `backend/scripts/issue_token.py` 按同一结构签发 Token。

### 1.4 请求头

| 请求头 | 必填 | 说明 |
|--------|------|------|
| `Authorization` | 是 | `Bearer <token>` |
| `Content-Type` | 是 | `application/json` 或 `multipart/form-data` |
| `Idempotency-Key` | 否（强烈建议） | 创建任务幂等键，建议 UUID；24 小时内有效 |
| `X-Request-Id` | 否 | 调用方请求 ID；未传则服务端生成 |
| `Accept` | 否 | 默认 `application/json` |

响应头：

| 响应头 | 说明 |
|--------|------|
| `X-Request-Id` | 服务端请求 ID，与响应体 `requestId` 一致 |
| `Retry-After` | 429/503 时返回建议重试秒数 |
| `Cache-Control` | 报告接口返回 `no-store` |

### 1.5 响应包络

**成功响应**：

```json
{
  "requestId": "req_01JABCDEF",
  "data": {}
}
```

**错误响应**：

```json
{
  "requestId": "req_01JABCDEF",
  "error": {
    "code": "INVALID_REQUEST",
    "message": "file is required when source.type=upload",
    "details": {"field": "file"}
  }
}
```

- 成功使用 HTTP 2xx；失败使用 4xx/5xx。
- 错误 `code` 稳定，`message` 可读，`details` 可选。
- 不返回堆栈、内部路径、API Key。

### 1.6 分页

列表接口统一参数：

| 参数 | 默认 | 说明 |
|------|------|------|
| `page` | 1 | 从 1 开始 |
| `size` | 20 | 最大 100 |

响应：

```json
{
  "requestId": "req_01JABCDEF",
  "data": {
    "items": [],
    "total": 0,
    "page": 1,
    "size": 20
  }
}
```

### 1.7 限流

| 接口 | 默认限制 |
|------|----------|
| 创建任务 | 20 次/分钟/Token |
| 查询/报告 | 120 次/分钟/Token |
| 其他写操作 | 60 次/分钟/Token |

- 超限返回 `429 RATE_LIMITED` + `Retry-After`。
- 队列积压时，创建任务可返回 `429` 或 `503`，并在 `details` 中说明。

### 1.8 HTTP 状态码

| 状态码 | 用途 |
|--------|------|
| 200 | 查询成功、同步操作成功 |
| 202 | 已接受，异步处理中 |
| 400 | 请求格式/参数错误 |
| 401 | 未认证 |
| 403 | 无权限/scope 不足 |
| 404 | 资源不存在 |
| 409 | 状态冲突/幂等冲突 |
| 413 | 文件过大 |
| 415 | 媒体类型不支持 |
| 422 | 参数语义校验失败 |
| 429 | 限流/配额不足 |
| 500 | 服务内部错误 |
| 502/503/504 | 上游/依赖不可用或超时 |

---

## 2. 枚举与资源

### 2.1 任务状态

| 值 | 说明 |
|----|------|
| `CREATED` | 已创建，未入队 |
| `QUEUED` | 已入队 |
| `INGESTING` | 接入/探测/去重 |
| `PREPROCESSING` | 转码/切分/抽帧/音频 |
| `TRANSCRIBING` | ASR |
| `PERCEIVING` | 人物/表情/手势/质量/OCR |
| `RETRIEVING_RULES` | 判定门禁目录校验与判定输入构造（无本地知识检索） |
| `JUDGING` | 调用 RAG 判定 |
| `AGGREGATING` | 聚合/评分/报告 |
| `COMPLETED` | 全部成功 |
| `FAILED` | 任一阶段失败（含能力缺失），无报告 |
| `CANCELLED` | 已取消 |

### 2.2 阶段

`stages[]` 中使用的阶段：

```text
INGESTING, PREPROCESSING, TRANSCRIBING, PERCEIVING,
RETRIEVING_RULES, JUDGING, AGGREGATING
```

阶段状态：`PENDING`、`RUNNING`、`SUCCESS`、`FAILED`、`SKIPPED`。

### 2.3 判定与评分

| 字段 | 值 |
|------|----|
| `decision.result` | `PASS` / `REVIEW` / `REJECT` |
| `decision.riskLevel` | `HIGH` / `MEDIUM` / `LOW` / `NONE` |
| `violation.severity` | `HIGH` / `MEDIUM` / `LOW` |
| `quality.grade` | `A` / `B` / `C` / `D` |
| `quality.dimensions` | `visual`、`audio`、`performance`、`expression`、`production` |

### 2.4 请求选项

| 字段 | 值 | 默认 |
|------|----|------|
| `profile` | `fast` / `standard` / `deep` | `standard` |
| `priority` | `low` / `normal` / `high` | `normal` |
| `language` | P0 仅 `zh-CN` | `zh-CN` |
| `rulePackId` | 判定门禁目录 ID（静态目录，无本地知识库） | `rp_community_v1` |

P0 预置门禁目录（静态，不落库；条款正文在外部知识库）：

| rulePackId | 名称 | 默认 | 外部导入文件 |
|------------|------|------|--------------|
| `rp_community_v1` | 通用社区 | 是 | `knowledge-base/rp_community_v1.pdf` |
| `rp_ecommerce_v1` | 电商广告 | 否 | `knowledge-base/rp_ecommerce_v1.pdf` |

### 2.5 资源关系

```text
video_asset 1 ── N analysis_task 1 ── 1 report
analysis_task 1 ── N task_stage
analysis_task 1 ── N media_segment
analysis_task 1 ── N person_track
analysis_task 1 ── N finding
analysis_task 1 ── N model_run
analysis_task 1 ── N callback_delivery
```

---

## 3. 北向 API

### 3.1 创建任务

```http
POST /api/v1/tasks
```

支持两种请求：

#### A. 文件上传（multipart/form-data）

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | file | 是 | 视频文件 |
| `rulePackId` | string | 否 | 默认 `rp_community_v1` |
| `profile` | string | 否 | 默认 `standard` |
| `language` | string | 否 | 默认 `zh-CN` |
| `priority` | string | 否 | 默认 `normal` |
| `callbackUrl` | string | 否 | HTTPS 回调地址 |

```bash
curl -X POST "https://api.example.com/api/v1/tasks" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Idempotency-Key: 2f1c9e0a-..." \
  -F "file=@demo.mp4" \
  -F "rulePackId=rp_ecommerce_v1" \
  -F "profile=standard" \
  -F "callbackUrl=https://biz.example.com/hooks/video"
```

#### B. URL / 对象存储键（application/json）

```json
{
  "source": {
    "type": "url",
    "url": "https://cdn.example.com/videos/demo.mp4"
  },
  "rulePackId": "rp_ecommerce_v1",
  "profile": "standard",
  "language": "zh-CN",
  "priority": "normal",
  "callbackUrl": "https://biz.example.com/hooks/video"
}
```

`source.type`：

| 值 | 说明 |
|----|------|
| `url` | 公网 HTTP/HTTPS 地址；生产仅允许 HTTPS |
| `object_key` | 内部对象存储键，需额外 `admin` scope |

**响应**：`202 Accepted`

```json
{
  "requestId": "req_01JABCDEF",
  "data": {
    "taskId": "task_20261130_000001",
    "videoId": "vid_9f2c1a",
    "status": "QUEUED",
    "profile": "standard",
    "rulePackId": "rp_ecommerce_v1",
    "createdAt": "2026-11-30T09:00:00+08:00",
    "links": {
      "self": "/api/v1/tasks/task_20261130_000001",
      "report": "/api/v1/tasks/task_20261130_000001/report"
    }
  }
}
```

**校验规则**：

- 文件 ≤ 2GB、时长 ≤ 30 分钟；容器 `mp4/mov/mkv/avi/flv/webm`。
- 通过 MIME + 文件头 + ffprobe 三重校验；不信任扩展名。
- URL 拉取防 SSRF：拒绝私网、回环、链路本地、云元数据地址；限制重定向次数与下载大小。
- 内容 SHA-256 去重：相同视频复用 `videoId`，任务仍独立创建。
- 同一 `Idempotency-Key` + 同一请求体返回同一任务；不同请求体 → `409 IDEMPOTENCY_CONFLICT`。

**错误**：

| 场景 | HTTP | code |
|------|------|------|
| 缺文件/参数非法 | 400/422 | `INVALID_REQUEST` / `VALIDATION_ERROR` |
| 文件过大 | 413 | `PAYLOAD_TOO_LARGE` |
| 媒体类型不支持 | 415 | `UNSUPPORTED_MEDIA_TYPE` |
| 视频格式无法解析 | 422 | `UNSUPPORTED_VIDEO_FORMAT` |
| 视频超长 | 422 | `VIDEO_TOO_LONG` |
| 语言不支持 | 422 | `UNSUPPORTED_LANGUAGE` |
| 规则包 ID 非法 | 422 | `RULE_PACK_INVALID` |
| 幂等冲突 | 409 | `IDEMPOTENCY_CONFLICT` |
| 队列过载 | 429/503 | `RATE_LIMITED` / `QUEUE_OVERLOADED` |

---

### 3.2 查询任务

```http
GET /api/v1/tasks/{taskId}
```

**响应**：`200 OK`

```json
{
  "requestId": "req_01JABCDEF",
  "data": {
    "taskId": "task_20261130_000001",
    "videoId": "vid_9f2c1a",
    "status": "JUDGING",
    "currentStage": "JUDGING",
    "progress": 78,
    "profile": "standard",
    "rulePackId": "rp_ecommerce_v1",
    "video": {
      "durationMs": 186000,
      "width": 1080,
      "height": 1920,
      "fps": 30,
      "hasAudio": true,
      "language": "zh-CN"
    },
    "result": null,
    "error": null,
    "timestamps": {
      "createdAt": "2026-11-30T09:00:00+08:00",
      "startedAt": "2026-11-30T09:00:02+08:00",
      "finishedAt": null
    },
    "stages": [
      {
        "stage": "INGESTING",
        "status": "SUCCESS",
        "attempt": 1,
        "durationMs": 3200
      },
      {
        "stage": "JUDGING",
        "status": "RUNNING",
        "attempt": 1,
        "durationMs": null
      }
    ],
    "links": {
      "self": "/api/v1/tasks/task_20261130_000001",
      "report": "/api/v1/tasks/task_20261130_000001/report"
    }
  }
}
```

完成/部分完成时 `result`：

```json
{
  "decision": "REVIEW",
  "riskLevel": "MEDIUM",
  "qualityScore": 75.5,
  "qualityGrade": "B",
  "violationCount": 1
}
```

失败时 `error`：

```json
{
  "code": "RAG_UNAVAILABLE",
  "message": "judge window unavailable after retries",
  "stage": "JUDGING",
  "retryable": true,
  "occurredAt": "2026-11-30T09:03:35+08:00"
}
```

**说明**：

- `currentStage` 为当前/最后执行的阶段；`QUEUED` 时为 `null`。
- `progress` 为 0–100 的估算值，不代表精确时间。
- `FAILED` 时 `error` 记录阶段与错误码，`result` 不返回；不存在部分报告。
- 任务不存在或已删除 → `404 TASK_NOT_FOUND`。

---

### 3.3 获取报告

```http
GET /api/v1/tasks/{taskId}/report
```

**响应**：`200 OK`，`Content-Type: application/json`，`Cache-Control: no-store`。

报告为 V0.3 需求文档定义的 Schema 1.0。结构：

```json
{
  "requestId": "req_01JABCDEF",
  "data": {
    "schemaVersion": "1.0",
    "taskId": "task_20261130_000001",
    "video": {
      "videoId": "vid_9f2c1a",
      "durationMs": 186000,
      "width": 1080,
      "height": 1920,
      "fps": 30,
      "codec": "h264",
      "hasAudio": true,
      "language": "zh-CN",
      "sha256": "9f2c1a..."
    },
    "rulePack": {
      "rulePackId": "rp_ecommerce_v1",
      "rulePackName": "电商广告",
      "version": "2026-11-20",
      "windowModel": "wgh-window-8",
      "windowId": 8,
      "kbIds": [12],
      "promptVersion": "video-judge-v1.2",
      "citationMode": "SINGLE_PASS",
      "citedRules": [
        {
          "ruleId": "AD-ABS-001",
          "title": "绝对化用语",
          "severity": "HIGH",
          "quote": "广告中不得使用‘国家级’‘最高级’‘最佳’等绝对化用语。",
          "verification": "MODEL_CITED"
        }
      ]
    },
    "decision": {
      "result": "REVIEW",
      "riskLevel": "MEDIUM",
      "confidence": 0.74,
      "agreement": 0.67,
      "summary": "00:42 出现“全网最低价”绝对化用语，建议人工复核。",
      "reasons": [
        "00:42–00:45 转写与屏幕文字均命中“绝对化用语”规则"
      ]
    },
    "violations": [
      {
        "findingId": "f_0001",
        "category": "FALSE_AD",
        "subCategory": "ABSOLUTE_TERMS",
        "severity": "HIGH",
        "confidence": 0.78,
        "agreement": 0.67,
        "startMs": 42000,
        "endMs": 45500,
        "personId": "p_1",
        "evidence": {
          "transcript": "这是全网最低价",
          "ocrText": "全网最低价",
          "keyframes": ["tasks/task_20261130_000001/evidence/f_0001_42000.jpg"],
          "ruleRefs": [
            {
              "ruleId": "AD-ABS-001",
              "quote": "广告中不得使用‘国家级’‘最高级’‘最佳’等绝对化用语。",
              "verification": "MODEL_CITED"
            }
          ]
        },
        "explanation": "使用绝对化用语“全网最低价”，且画面未展示证明材料。",
        "votes": [1, 1, 0]
      }
    ],
    "persons": [
      {
        "personId": "p_1",
        "trackConfidence": 0.91,
        "firstSeenMs": 0,
        "lastSeenMs": 182000,
        "screenTimeMs": 142000,
        "screenTimeRatio": 0.76,
        "faceVisibilityRatio": 0.83,
        "quality": {
          "score": 75.5,
          "grade": "B",
          "dimensions": {
            "visual": 80,
            "audio": 75,
            "performance": 74,
            "expression": 72,
            "production": 78
          },
          "comment": "画面清晰、曝光正常；语速偏快，口头禅较多；手势自然但变化偏少。"
        },
        "emotionSummary": {
          "dominant": "positive",
          "valence": 0.62,
          "arousal": 0.48,
          "confidence": 0.71
        },
        "gestureSummary": {
          "gestureRatePerMin": 12.4,
          "types": {"open_palm": 8, "pointing": 2, "hand_to_face": 1}
        },
        "violationCount": 1
      }
    ],
    "quality": {
      "score": 75.5,
      "grade": "B",
      "dimensions": {
        "visual": 80,
        "audio": 75,
        "performance": 74,
        "expression": 72,
        "production": 78
      }
    },
    "processing": {
      "startedAt": "2026-11-30T09:00:00+08:00",
      "finishedAt": "2026-11-30T09:03:35+08:00",
      "durationMs": 215000,
      "profile": "standard",
      "templateVersion": "p1-html-v1",
      "stages": [
        {"name": "INGESTING", "status": "SUCCESS", "durationMs": 3200},
        {"name": "JUDGING", "status": "SUCCESS", "durationMs": 59000}
      ],
      "modelVersions": {
        "asr": "faster-whisper-small",
        "vision": "mediapipe+opencv",
        "llm": "wgh-window-8",
        "windowConfig": "wgh-window-8@2026-11-20",
        "prompt": "video-judge-v1.2"
      },
      "tokenUsage": {"prompt": 18200, "completion": 2100, "estimated": true},
      "windowBudget": {"limit": 40, "selected": 32}
    },
    "disclaimer": "AI 辅助分析结果，不构成最终法律或平台处置结论。"
  }
}
```

**错误**：

| 场景 | HTTP | code |
|------|------|------|
| 任务不存在 | 404 | `TASK_NOT_FOUND` |
| 报告未生成 | 409 | `REPORT_NOT_READY` |
| 任务失败且无报告 | 404 | `REPORT_NOT_FOUND` |
| 无权限 | 403 | `FORBIDDEN` |

**字段说明**：

| 字段 | 必填 | 说明 |
|------|------|------|
| `schemaVersion` | 是 | 报告结构版本 |
| `video` | 是 | 视频元数据 |
| `rulePack` | 是 | 规则包、窗口配置与规则引用快照 |
| `decision` | 是 | 视频级处置建议与摘要 |
| `violations[]` | 是 | 可为空数组 |
| `persons[]` | 是 | 无人时为空数组 |
| `quality` | 是 | 视频级评分 |
| `processing` | 是 | 阶段、版本、模板版本、估算 Token、窗口预算 |
| `disclaimer` | 是 | 免责声明 |

> `keyframes` 为对象键（如 `tasks/task_20261130_000001/evidence/f_0001_42000.jpg`），不是长期 URL；读取时通过 3.10 刷新为 15 分钟签名 URL。`ocrText` 为 P0 字段（PaddleOCR）。评分口径见 [scoring-spec.md](scoring-spec.md)。本 Schema 为内部基线；下游有契约时在 API 适配层转换，不改变内部模型。

---

### 3.4 取消任务

```http
POST /api/v1/tasks/{taskId}/cancel
```

请求：

```json
{"reason": "用户撤回"}
```

**响应**：`202 Accepted`

```json
{
  "requestId": "req_01JABCDEF",
  "data": {
    "taskId": "task_20261130_000001",
    "status": "CANCELLED"
  }
}
```

**语义**：

- 排队中立即取消；处理中在阶段检查点停止，不再发起新的 RAG 调用。
- 已执行中的 RAG 请求可能继续完成（附件 SDK 客户端断开不取消服务端生成），成本计入估算。
- 已完成/已失败任务不可取消 → `409 TASK_NOT_CANCELLABLE`。

---

### 3.5 重试任务

```http
POST /api/v1/tasks/{taskId}/retry
```

请求：

```json
{"fromStage": "JUDGING"}
```

- `fromStage` 可选；默认从失败阶段继续。
- 仅 `FAILED` 任务可重试；`COMPLETED` 任务需复跑时创建新任务，避免覆盖已生成报告。
- 已完成/已取消 → `409 TASK_NOT_RETRYABLE`。

**响应**：`202 Accepted`

```json
{
  "requestId": "req_01JABCDEF",
  "data": {
    "taskId": "task_20261130_000001",
    "status": "QUEUED"
  }
}
```

---

### 3.6 查询视频历史报告

```http
GET /api/v1/videos/{videoId}/reports?page=1&size=20
```

**响应**：`200 OK`

```json
{
  "requestId": "req_01JABCDEF",
  "data": {
    "items": [
      {
        "taskId": "task_20261130_000001",
        "status": "COMPLETED",
        "decision": "REVIEW",
        "qualityGrade": "B",
        "rulePackId": "rp_ecommerce_v1",
        "createdAt": "2026-11-30T09:00:00+08:00"
      }
    ],
    "total": 1,
    "page": 1,
    "size": 20
  }
}
```

---

### 3.7 删除视频及关联数据

```http
DELETE /api/v1/videos/{videoId}?deleteReports=true
```

| 参数 | 默认 | 说明 |
|------|------|------|
| `deleteReports` | `true` | 是否同时删除报告 |

**响应**：`202 Accepted`

```json
{
  "requestId": "req_01JABCDEF",
  "data": {
    "videoId": "vid_9f2c1a",
    "status": "DELETING"
  }
}
```

**语义**：

- `status` 为视频删除状态：`DELETING` / `DELETED` / `FAILED`，与任务状态枚举无关。
- 有运行中任务 → `409 VIDEO_IN_USE`。
- 删除为物理删除；对象清理异步执行，失败进入重试队列。
- 删除操作写审计日志；删除后查询返回 `404 VIDEO_NOT_FOUND`。
- 需要 `videos:delete` scope。

---

### 3.8 任务列表

```http
GET /api/v1/tasks?status=&page=1&size=20
```

| 参数 | 说明 |
|------|------|
| `status` | 任务状态，缺省返回全部 |
| `page` | 页码，从 1 开始 |
| `size` | 每页条数，1–100，默认 20 |

响应 `items[]` 字段与 3.2 的任务视图对齐，并额外提供 `currentStage`、`errorCode` 便于前端列表与总览聚合：

```json
{
  "requestId": "req_01JABCDEF",
  "data": {
    "items": [
      {
        "taskId": "task_20261130_000001",
        "videoId": "vid_20261130_000001",
        "status": "COMPLETED",
        "progress": 100,
        "profile": "standard",
        "priority": "normal",
        "currentStage": "AGGREGATING",
        "errorCode": null,
        "createdAt": "2026-11-30T09:00:00+00:00",
        "finishedAt": "2026-11-30T09:12:35+00:00"
      }
    ],
    "total": 1,
    "page": 1,
    "size": 20
  }
}
```

> `decision`、`rulePackId`、时间范围筛选仍在 P1 规划中；当前前端按状态筛选并在本地聚合总览。

---

### 3.9 判定门禁目录（无本地知识库接口）

知识库由外部 wgh-rag-system 维护，本系统**不提供**规则包 CRUD、列表或知识检索接口。

- 任务创建仍接受 `rulePackId`，取值固定为 `rp_community_v1` / `rp_ecommerce_v1`；
  由 `app/judge/rule_catalog.py` 的静态门禁目录解析，未知 ID 返回 422 `RULE_PACK_INVALID`。
- 门禁目录只包含 ruleId、类目、严重度、阈值与引文校验元数据；条款正文来自外部检索结果。
- 导入外部知识库的 PDF/Markdown 与窗口绑定步骤见仓库 `knowledge-base/README.md`。
- 任务快照 `rulePack` 仍保存当次目录版本与规则，用于引用门禁与审计复现。

---

### 3.10 刷新证据 URL

```http
POST /api/v1/evidence/url
```

请求：

```json
{
  "taskId": "task_20261130_000001",
  "objectKeys": [
    "tasks/task_20261130_000001/evidence/f_0001_42000.jpg",
    "tasks/task_20261130_000001/evidence/f_0001_45500.jpg"
  ]
}
```

**响应**：`200 OK`

```json
{
  "requestId": "req_01JABCDEF",
  "data": {
    "items": [
      {
        "key": "tasks/task_20261130_000001/evidence/f_0001_42000.jpg",
        "url": "https://storage.example.com/...signature...",
        "expiresAt": "2026-11-30T09:18:35+08:00"
      }
    ],
    "expiresAt": "2026-11-30T09:18:35+08:00"
  }
}
```

**规则**：

- 默认有效期 **900 秒**（15 分钟），可通过 `EVIDENCE_URL_TTL_SECONDS` 配置。
- 只允许刷新属于该 `taskId` 的对象键；越权或不存在 → `404 EVIDENCE_NOT_FOUND`。
- 需要 `tasks:read` scope。
- 报告只存对象键，不存长期 URL；本接口用于前端/审核端按需刷新。

### 3.11 健康检查与指标

| 路径 | 说明 |
|------|------|
| `GET /healthz` | 进程存活，返回 `{"status":"ok"}` |
| `GET /readyz` | 检查 DB/Redis 与全能力预检；任一缺失返回 503 与 `missing[]` |
| `GET /metrics` | Prometheus 指标，`text/plain` |

`/readyz` 示例（未就绪）：

```json
{
  "status": "unavailable",
  "checks": {
    "database": "ok",
    "redis": "ok",
    "capabilities": "missing"
  },
  "missing": ["binary:ffmpeg", "python:paddleocr"],
  "details": {"ffmpeg": "missing", "paddleocr": "missing"}
}
```

- 任一能力缺失导致 `readyz` 503；不存在 RAG/OCR 能力缺失仍返回 200 的情况。

### 3.12 直播拉流（P2-A）

#### 3.12.1 创建直播源

```http
POST /api/v1/streams
Authorization: Bearer <token>
Content-Type: application/json
```

```json
{"url": "rtsp://camera.example.com/live/1", "profile": "standard", "rulePackId": "rp_community_v1", "segmentSeconds": 30}
```

- `url` 仅支持 `rtsp://`、`http://`、`https://`；`segmentSeconds` 5–300，缺省取 `STREAM_SEGMENT_SECONDS`。
- 创建后 `status=ACTIVE`，由 Scheduler 的 `StreamSupervisor` 持续切片。返回 `202`。

#### 3.12.2 查询直播源

```http
GET /api/v1/streams/{streamId}
GET /api/v1/streams?status=ACTIVE
```

响应包含 `streamId`、`url`、`status`、`consecutiveFailures`、`lastError` 与 `segments[]`（`seq`、`objectKey`、`taskId`、`status`）。

#### 3.12.3 停止直播源

```http
POST /api/v1/streams/{streamId}/stop
```

- 仅 `ACTIVE` 可停止；重复停止 → `409 INVALID_REQUEST`。停止后不再切片，已创建任务不受影响。

**错误**：

| 场景 | HTTP | code |
|------|------|------|
| 源不存在 | 404 | `NOT_FOUND` |
| 协议不支持 | 422 | `VALIDATION_FAILED` |
| 无权限 | 403 | `FORBIDDEN` |

### 3.13 当前身份

```http
GET /api/v1/me
```

```json
{
  "requestId": "req_01JABCDEF",
  "data": {
    "tenantId": "dev",
    "tokenId": "tok_3f9c1a2b7d4e",
    "scopes": ["admin", "tasks:read", "tasks:write", "videos:delete"]
  }
}
```

- 需要任意合法 Bearer Token；用于前端登录校验与按 scope 渲染导航。
- `tokenId` 为 Token 的 SHA-256 前缀，仅用于展示，不返回 Token 本身。
- 无 Token / Token 无效 → `401 UNAUTHORIZED`。

### 3.14 复核结论列表

```http
GET /api/v1/tasks/{taskId}/findings?humanDecision=PENDING&severity=HIGH&page=1&size=20
```

| 参数 | 说明 |
|------|------|
| `humanDecision` | `PENDING`（未复核）/ `CONFIRMED` / `OVERTURNED` / `UNCERTAIN`，缺省返回全部 |
| `severity` | `HIGH` / `MEDIUM` / `LOW` |
| `page` / `size` | 分页，`size` 1–100，默认 20 |

响应：

```json
{
  "requestId": "req_01JABCDEF",
  "data": {
    "items": [
      {
        "taskId": "task_20261130_000001",
        "findingId": "f_0001",
        "personId": "p_01",
        "category": "AD_LAW",
        "subCategory": "绝对化用语",
        "severity": "HIGH",
        "confidence": 0.92,
        "agreement": 0.667,
        "startMs": 42000,
        "endMs": 45500,
        "explanation": "出现“国家级”等禁止用语",
        "ruleRefs": [{"ruleId": "R-102", "title": "绝对化用语", "severity": "HIGH", "quote": "…"}],
        "humanDecision": null,
        "humanReason": null,
        "reviewedAt": null
      }
    ],
    "total": 1,
    "page": 1,
    "size": 20
  }
}
```

- 需要 `tasks:read`；任务不属于当前租户 → `404 NOT_FOUND`。
- 复核提交仍使用 `PATCH /api/v1/tasks/{taskId}/findings/{findingId}`（需要 `tasks:write`）。

---

## 4. Webhook

### 4.1 事件

| 事件 | 触发 |
|------|------|
| `task.completed` | 任务全部成功 |
| `task.failed` | 任一阶段失败（含能力缺失），无报告 |
| `task.failed` | 关键阶段失败，无报告 |

> Webhook 仅通知分析结果，不创建工单、不执行下架/处罚；处置动作由业务侧完成。

### 4.2 请求

```http
POST {callbackUrl}
Content-Type: application/json
X-Event-Id: evt_01JABCDEF
X-Key-Id: whk_tenant_a_202611
X-Timestamp: 1796032800
X-Signature: sha256=<hex>
```

```json
{
  "eventId": "evt_01JABCDEF",
  "event": "task.completed",
  "taskId": "task_20261130_000001",
  "status": "COMPLETED",
  "decision": "REVIEW",
  "qualityGrade": "B",
  "reportUrl": "https://api.example.com/api/v1/tasks/task_20261130_000001/report",
  "occurredAt": "2026-11-30T09:03:35+08:00"
}
```

失败事件额外包含：

```json
{
  "error": {
    "code": "RAG_UNAVAILABLE",
    "message": "judge window unavailable after retries",
    "stage": "JUDGING"
  }
}
```

### 4.3 签名

- `X-Signature = "sha256=" + HMAC-SHA256(secret_for(X-Key-Id), raw_body)`。
- 密钥按调用方/租户独立；`X-Key-Id` 标识密钥版本。
- 轮换时新旧双密钥重叠 **7 天**，接收方按 `X-Key-Id` 选择密钥；P0 可单密钥，但协议头预留。
- 接收方必须使用原始请求体计算，不要重新序列化。
- `X-Timestamp` 用于重放保护，建议窗口 5 分钟。

校验示例：

```python
import hashlib
import hmac

expected = "sha256=" + hmac.new(
    secret_for(key_id).encode("utf-8"),
    raw_body,
    hashlib.sha256,
).hexdigest()

if not hmac.compare_digest(expected, signature_header):
    raise ValueError("invalid signature")
```

### 4.4 重试

| 次数 | 间隔 |
|------|------|
| 1 | 1 秒 |
| 2 | 5 秒 |
| 3 | 30 秒 |
| 4 | 2 分钟 |
| 5 | 10 分钟 |

- 接收方返回 2xx 视为成功；其他状态码重试。
- 至少一次送达；接收方按 `eventId` 幂等。
- 回调地址必须 HTTPS；生产拒绝内网/回环地址。
- 重试由独立 Scheduler 扫描 `callback_delivery` 表驱动。

---

## 5. RAG 集成接口（内部）

### 5.1 配置

| 环境变量 | 示例 | 说明 |
|----------|------|------|
| `WGH_RAG_BASE_URL` | `http://127.0.0.1:8080/v1` | 必须包含 `/v1` |
| `WGH_RAG_API_KEY` | `wgh_sk_xxx` | 密钥管理 |
| `WGH_RAG_JUDGE_MODEL` | `wgh-window-8` | 窗口模型/名称 |
| `WGH_RAG_TIMEOUT_SECONDS` | `120` | 单次超时 |
| `WGH_RAG_JUDGE_RUNS` | `3` | 默认轮数 |
| `WGH_RAG_CITATION_MODE` | `SINGLE_PASS` | `SINGLE_PASS` / `TWO_PHASE` |
| `RAG_GLOBAL_CONCURRENCY` | `4` | 跨 Worker 全局并发（Redis 令牌桶） |
| `WGH_RAG_MODEL_CHECK` | `true` | 启动与每 10 分钟校验窗口 |
| `RAG_MODE` | `wgh` | `wgh` / `mock`；生产禁用 `mock` |

### 5.2 RagGateway 接口

```python
from typing import Protocol

class WindowInfo(Protocol):
    id: str
    owned_by: str

class RagChatResult(Protocol):
    content: str
    session_id: int | None
    usage_estimated: dict[str, int]
    latency_ms: int
    raw: dict

class RagGateway(Protocol):
    def list_windows(self) -> list[WindowInfo]: ...
    def chat(self, model: str, prompt: str, session_id: int | None = None) -> RagChatResult: ...
```

- 底层使用附件 `WghRagClient`：`client.models.list()`、`client.chat.create(..., stream=False)`。
- 不向领域层暴露 SDK 的 `WghRagError`，统一转换为 `RagError`。

HTTP 等价形式：

```http
POST /v1/chat/completions
Authorization: Bearer wgh_sk_xxx
Content-Type: application/json

{
  "model": "wgh-window-8",
  "messages": [
    {"role": "user", "content": "{\"task\":\"judge_window\",...}"}
  ],
  "stream": false
}
```

响应（字段以服务端实际返回为准）：

```json
{
  "id": "chatcmpl-01JABCDEF",
  "object": "chat.completion",
  "model": "wgh-window-8",
  "choices": [
    {
      "index": 0,
      "message": {"role": "assistant", "content": "{\"findings\":[],\"noFindingReason\":\"...\"}"},
      "finish_reason": "stop"
    }
  ],
  "wgh_session_id": 12345,
  "usage": {"prompt_tokens": 1820, "completion_tokens": 210, "total_tokens": 2030}
}
```

> `usage` 为 wgh-rag 本地估算值；`wgh_session_id` 仅在两阶段引用时复用。

### 5.3 判定输入

`LlmJudge` 将 `JudgeContext` 序列化为单个 `user` 消息；系统提示词由本系统 `app/judge/prompt.py` 构造并随每次请求发送。

```json
{
  "task": "judge_window",
  "video": {"durationMs": 186000, "language": "zh-CN"},
  "window": {"startMs": 42000, "endMs": 48000, "scene": "室内口播近景"},
  "persons": [
    {"personId": "p_1", "screenTimeRatio": 0.76, "expression": "兴奋", "gesture": "指向镜头"}
  ],
  "transcript": "这是全网最低价，今天不买就亏了",
  "ocrText": "全网最低价 / 限时秒杀",
  "signals": {"speechRate": 5.8, "volumeLufs": -16.2, "blurScore": 0.82},
  "retrievalHints": ["绝对化用语", "最低价", "限时秒杀", "虚假宣传"],
  "outputSchema": "violation_findings_v1",
  "citationMode": "SINGLE_PASS",
  "rulePack": {
    "rulePackId": "rp_ecommerce_v1",
    "name": "电商广告",
    "version": "2026-11-30",
    "scope": "ecommerce_advertising_compliance",
    "thresholds": {"minAgreement": 0.66, "minConfidence": 0.55, "rejectOnHighSeverity": true},
    "rules": [
      {"ruleId": "ECOM-ABS-01", "title": "广告绝对化用语", "category": "AD_LAW", "subCategory": "绝对化用语", "severity": "HIGH", "thresholds": {"minConfidence": 0.55}, "promptGuidance": "...", "citation": "..."}
    ]
  }
}
```

- `rulePack.rules` 为任务快照中的完整规则（判定条件、阈值、提示词、引用、正反例），窗口 payload 每次携带，保证模型只能引用包内条款。
- 系统提示词由本系统构造（`app/judge/prompt.py`），要求 `ruleRefs.ruleId` 必须来自 `rulePack.rules`、`quote` 为 `citation/promptGuidance` 的逐字片段；RAG 窗口仅执行模型，不再单独维护提示词版本。
- 持久化前还会做二级校验：规则白名单、`minConfidence`、引用原文匹配；不满足的 finding/引用被丢弃。

### 5.4 判定输出

```json
{
  "findings": [
    {
      "category": "FALSE_AD",
      "subCategory": "ABSOLUTE_TERMS",
      "severity": "HIGH",
      "confidence": 0.82,
      "startMs": 42000,
      "endMs": 45500,
      "personId": "p_1",
      "ruleRefs": [
        {
          "ruleId": "AD-ABS-001",
          "title": "绝对化用语",
          "severity": "HIGH",
          "quote": "广告中不得使用‘国家级’‘最高级’‘最佳’等绝对化用语。",
          "verification": "MODEL_CITED"
        }
      ],
      "evidence": {
        "transcript": "这是全网最低价",
        "ocrText": "全网最低价",
        "keyframeRefs": ["seg_0007_kf_01"]
      },
      "explanation": "使用绝对化用语“全网最低价”，且无证明材料。"
    }
  ],
  "noFindingReason": null
}
```

约束：

- `findings` 为空时 `noFindingReason` 必填。
- 有结论时至少一个 `ruleRefs`，且 `quote` 为条款原文摘录。
- `ruleRefs` 只能来自窗口知识库；无规则输出 `UNKNOWN`。
- 时间必须落在窗口内；人物 ID 必须来自输入。

### 5.5 两阶段引用

```python
# 第一阶段：列规则
phase1 = client.chat.create(
    model=model,
    messages=[{"role": "user", "content": rule_prompt}],
    stream=False,
)
rules = phase1["choices"][0]["message"]["content"]
session_id = phase1.get("wgh_session_id")

# 第二阶段：同一会话判定
phase2 = client.chat.create(
    model=model,
    messages=[{"role": "user", "content": judge_prompt_with_rules(rules)}],
    stream=False,
    session_id=session_id,
)
```

- 两阶段仅在同一投票轮次内复用会话。
- 不同轮次、不同窗口、不同视频不复用会话。

### 5.6 错误映射

`WghRagError` → `RagError`：

| HTTP / type / code | 内部 code | 处理 |
|--------------------|-----------|------|
| 400 `invalid_request_error` `invalid_request` | `RAG_INVALID_REQUEST` | 不重试；配置/请求错误 |
| 401 `authentication_error` `invalid_api_key` | `RAG_AUTH_FAILED` | 不重试；告警 |
| 403 `permission_error` `insufficient_permissions` | `RAG_FORBIDDEN` | 不重试；告警 |
| 404 `invalid_request_error` `model_not_found` | `RAG_MODEL_NOT_FOUND` | 不重试；告警 |
| 429 `rate_limit_error` `insufficient_quota` | `RAG_RATE_LIMITED` | 退避重试 3 次；仍失败 → 任务 `FAILED`（`RAG_UNAVAILABLE`） |
| 500 `api_error` `internal_error` | `RAG_INTERNAL_ERROR` | 重试 3 次；仍失败 → 任务 `FAILED` |
| 502/504 `api_error` `upstream_error`/`timeout` | `RAG_UPSTREAM_ERROR` | 重试 3 次；仍失败 → 任务 `FAILED` |
| 0 `connection_error` `unreachable` | `RAG_UNREACHABLE` | 重试 3 次；仍失败 → 任务 `FAILED` |
| JSON/Schema 失败 | `JUDGE_OUTPUT_INVALID` | 修复重试 2 次；仍失败 → 任务 `FAILED`（`RAG_OUTPUT_INVALID`） |

**硬性规则**：任何 RAG/LLM 异常不得自动输出 `PASS`。

### 5.7 会话、并发与超时

- 每次独立投票轮次不传 `session_id`，由服务端新建会话。
- 两阶段模式在同一轮次复用 `session_id`。
- 单实例 RAG 并发默认 4；429 退避不占并发槽。
- 默认超时 120 秒；SDK 默认 300 秒。客户端断开不取消服务端生成，超时设置需留足余量。
- 熔断：连续 5 次失败打开 60 秒；半开探测成功后恢复。

### 5.8 限制

| 限制 | 说明 |
|------|------|
| 不支持客户端覆盖 `temperature`/`top_p`/`max_tokens` | 由 RAG 窗口配置决定 |
| 不声明多模态 | P0 不传图，证据帧只进报告 |
| 不返回检索分块/相似度 | 规则引用为 `MODEL_CITED` |
| `usage` 为估算值 | 不作账单，仅预算与趋势 |
| 不直接调用 `/api/open/v1/*` | 仅使用 `/v1/chat/completions` 与 `/v1/models` |

---

## 6. 内部适配器接口

### 6.1 ASR

```python
class AsrProvider(Protocol):
    def transcribe(self, audio_path: str, language: str) -> "Transcript": ...
```

`Transcript`：

```json
{
  "language": "zh-CN",
  "fullText": "这是全网最低价...",
  "segments": [
    {"startMs": 42000, "endMs": 45500, "text": "这是全网最低价", "confidence": 0.91}
  ]
}
```

- 低置信片段 `confidence < 0.6` 标记，供判定降权。
- 无音轨返回空 `segments` 并标记 `no_audio`。

### 6.2 视觉感知

```python
class VisionProvider(Protocol):
    def analyze(self, frames: list["FrameRef"], tracks: list["TrackHint"]) -> "VisionResult": ...
```

`VisionResult`：

```json
{
  "tracks": [
    {
      "personKey": "p_1",
      "startMs": 0,
      "endMs": 182000,
      "screenTimeMs": 142000,
      "screenTimeRatio": 0.76,
      "faceVisibilityRatio": 0.83,
      "confidence": 0.91
    }
  ],
  "observations": [
    {
      "personKey": "p_1",
      "segmentId": "seg_0007",
      "emotion": {"label": "positive", "valence": 0.62, "arousal": 0.48, "confidence": 0.71},
      "gesture": {"types": ["open_palm"], "ratePerMin": 12.4, "confidence": 0.68},
      "gaze": {"toCameraRatio": 0.72, "confidence": 0.74},
      "posture": {"stability": 0.81, "confidence": 0.7}
    }
  ]
}
```

### 6.3 质量指标

```python
class QualityAnalyzer(Protocol):
    def analyze(self, video_path: str, audio_path: str, meta: "VideoMetadata") -> "QualityMetrics": ...
```

`QualityMetrics`：

```json
{
  "visual": {
    "resolution": 1080,
    "blurScore": 0.82,
    "brightness": 0.54,
    "contrast": 0.61,
    "noise": 0.12,
    "shake": 0.08,
    "overExposureRatio": 0.02,
    "underExposureRatio": 0.01
  },
  "audio": {
    "lufs": -16.2,
    "peakDb": -1.1,
    "clippingRatio": 0.001,
    "snrDb": 28.4,
    "silenceRatio": 0.18,
    "speechRatio": 0.76
  }
}
```

### 6.4 OCR（P1）

```python
class OcrProvider(Protocol):
    def recognize(self, frames: list["FrameRef"]) -> "OcrResult": ...
```

`OcrResult` 包含 `text`、`confidence`、`bbox`、`timestampMs`、`sensitiveMatches[]`。

- 首版实现：**PaddleOCR 本地部署**，CPU 基线、GPU 可选；镜像体积敏感时切换 **RapidOCR**。
- 通过 `OCR_ENGINE` / `OCR_DEVICE` 配置；输出统一 DTO，不把引擎类型暴露给领域层。

### 6.5 判定

```python
class LlmJudge(Protocol):
    def judge(self, ctx: "JudgeContext", rule_pack: "RulePack") -> "JudgeResult": ...
```

- 负责 1–5 轮调用、解析、投票、决策。
- 返回 `findings`、`agreement`、`votes`、`model_versions`；失败时抛 `StageError`，不返回部分结果。

### 6.6 对象存储

```python
class ObjectStore(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> None: ...
    def presign_get(self, key: str, expires_seconds: int = 900) -> str: ...
    def delete_prefix(self, prefix: str) -> int: ...
```

- 统一 ObjectStore 抽象：默认本地共享卷（HMAC 签名下载），可选 S3 API（MinIO/OSS/S3）。
- 报告只存对象键；`presign_get` 默认 900 秒，由 3.10 接口按需刷新。

### 6.7 回调

```python
class CallbackClient(Protocol):
    def send(self, event: "CallbackEvent") -> "DeliveryResult": ...
```

- `DeliveryResult` 包含 `success`、`status_code`、`error`、`retryable`。
- 回调失败写入 `callback_delivery`，由后台任务重试。

---

## 7. 语义与行为

### 7.1 幂等

- `Idempotency-Key` 作用域：同一租户 + 同一 Token + 同一接口。
- 有效期 24 小时；同一 Key + 同一请求体返回首次结果。
- 同一 Key + 不同请求体 → `409 IDEMPOTENCY_CONFLICT`。
- 无 Key 时按视频 SHA-256 复用 `video_asset`，但不保证请求级幂等。

### 7.2 重试

| 对象 | 策略 |
|------|------|
| 任务阶段 | 最多 2 次，指数退避 2s/8s |
| RAG 调用 | 最多 3 次，1s/3s/9s + 抖动 |
| 输出修复 | 最多 2 次 |
| 回调 | 1s/5s/30s/2min/10min，共 5 次 |

- 任务阶段重试由 Dramatiq 执行；回调、留存清理与补偿扫描由独立 Scheduler 驱动。

### 7.3 取消

- `QUEUED`：立即取消。
- 执行中：阶段检查点停止；不再发起新 RAG 调用。
- 已发出的 RAG 请求可能完成并计费；报告记录取消前的已发生成本。
- 已完成的阶段产物保留，供审计与重试。

### 7.4 并发

- 同一任务同一阶段仅一个 Worker 持有锁。
- RAG 并发由信号量控制；429 时退避并释放槽位。
- 高优先级任务可插队，但同优先级 FIFO。

### 7.5 `FAILED` 语义

- 任一阶段失败（含能力缺失）：无报告；`error.code` 为任务级错误码（见 12.2），`error.message` 记录失败原因。
- 失败任务可通过重试接口从 `resumeStage` 恢复；已完成任务需复跑时创建新任务。
- 不存在 `PARTIAL` 状态与 `processing.degradations` 字段。

---

## 8. 安全

| 项 | 要求 |
|----|------|
| 传输 | 全链路 HTTPS |
| 鉴权 | 北向 Bearer Token + scope；`AUTH_TOKEN_MODE=jwt`（默认，校验 wgh-rag-system HS256 本地会话凭证，共享密钥 `AUTH_JWT_SECRET`、`iss`/`aud`、`exp`，`roles` 映射 scope）或 `registry`（静态 Token 注册表）；`parse_only` 仅 dev/test 显式开关；RAG API Key 独立 |
| 上传 | MIME + 文件头 + ffprobe 校验；大小/时长限制 |
| URL 拉取 | 防 SSRF：拒绝私网/回环/链路本地/元数据地址；限制重定向 |
| 命令执行 | ffmpeg 使用 argv，不拼接 shell |
| 对象存储 | 私有桶；SSE；生命周期；分片上传；报告只存对象键，签名 URL 默认 15 分钟 |
| 日志 | 不记录 API Key、完整请求头、完整手机号/身份证号 |
| 报告 | `Cache-Control: no-store`；按 Token scope 限制访问 |
| 删除 | 物理删除 + 审计；删除后不可恢复 |
| 回调 | 按租户独立密钥 + `X-Key-Id`；HMAC 签名 + 时间戳重放窗口；双密钥重叠 7 天；HTTPS only |

---

## 9. 版本与兼容

- 北向 API 使用 `/api/v1`；不兼容变更升 `/api/v2`。
- 报告使用独立 `schemaVersion`，新增字段保持向后兼容。
- 枚举新增值视为兼容变更；消费方需容忍未知值。
- 废弃字段先标记 `deprecated`，至少保留一个版本周期。
- 下游契约通过 API 适配层转换，不改变内部模型。

---

## 10. OpenAPI 路径摘要

| Method | Path | 说明 | Scope |
|--------|------|------|-------|
| POST | `/api/v1/tasks` | 创建任务 | `tasks:write` |
| GET | `/api/v1/me` | 当前身份与 scope | 任意有效 Token |
| GET | `/api/v1/tasks/{taskId}` | 查询任务 | `tasks:read` |
| GET | `/api/v1/tasks/{taskId}/report` | 获取报告 | `tasks:read` |
| GET | `/api/v1/tasks/{taskId}/findings` | 复核结论列表 | `tasks:read` |
| PATCH | `/api/v1/tasks/{taskId}/findings/{findingId}` | 提交人工复核 | `tasks:write` |
| POST | `/api/v1/evidence/url` | 刷新证据签名 URL | `tasks:read` |
| POST | `/api/v1/tasks/{taskId}/cancel` | 取消任务 | `tasks:write` |
| POST | `/api/v1/tasks/{taskId}/retry` | 重试任务 | `tasks:write` |
| GET | `/api/v1/tasks/export` | 导出任务 JSONL | `tasks:read` |
| GET | `/api/v1/videos/{videoId}/reports` | 视频历史报告 | `tasks:read` |
| DELETE | `/api/v1/videos/{videoId}` | 删除视频 | `videos:delete` |
| GET | `/api/v1/tasks` | 任务列表 | `tasks:read` |
| GET | `/api/v1/objects/{key}` | 本地对象存储签名下载（无 Bearer，签名+过期校验） | 签名 |
| GET | `/api/v1/scoring/samples` | 评分标注样本列表 | `tasks:read` |
| POST | `/api/v1/scoring/samples` | 新增/更新评分标注 | `tasks:write` |
| POST | `/api/v1/scoring/samples/batch` | 批量导入评分标注 | `tasks:write` |
| DELETE | `/api/v1/scoring/samples/{sampleId}` | 删除评分标注 | `tasks:write` |
| POST | `/api/v1/scoring/calibrations` | 计算校准 | `admin` |
| GET | `/api/v1/scoring/calibrations` | 校准历史 | `tasks:read` |
| GET | `/api/v1/scoring/calibrations/active` | 当前生效校准 | `tasks:read` |
| POST | `/api/v1/scoring/calibrations/{calibrationId}/activate` | 启用校准 | `admin` |
| POST | `/api/v1/scoring/calibrations/deactivate` | 停用校准 | `admin` |
| POST | `/api/v1/eval/datasets` | 创建评测集 | `tasks:write` |
| GET | `/api/v1/eval/datasets` | 评测集列表 | `tasks:read` |
| GET | `/api/v1/eval/datasets/{datasetId}` | 评测集详情 | `tasks:read` |
| GET | `/api/v1/eval/datasets/{datasetId}/samples` | 标注样本列表 | `tasks:read` |
| POST | `/api/v1/eval/datasets/{datasetId}/samples/batch` | 批量导入标注 | `tasks:write` |
| DELETE | `/api/v1/eval/datasets/{datasetId}/samples/{sampleId}` | 删除标注 | `tasks:write` |
| POST | `/api/v1/eval/datasets/{datasetId}/runs` | 运行离线评测 | `admin` |
| GET | `/api/v1/eval/runs` | 评测运行列表 | `tasks:read` |
| GET | `/api/v1/eval/runs/{runId}` | 评测运行详情 | `tasks:read` |
| GET | `/api/v1/eval/runs/{runId}/report` | 下载 Markdown 评测报告 | `tasks:read` |
| POST | `/api/v1/streams` | 创建直播源（P2-A） | `tasks:write` |
| GET | `/api/v1/streams` | 直播源列表（P2-A） | `tasks:read` |
| GET | `/api/v1/streams/{streamId}` | 直播源详情（P2-A） | `tasks:read` |
| POST | `/api/v1/streams/{streamId}/stop` | 停止直播源（P2-A） | `tasks:write` |
| GET | `/healthz` | 存活探针 | - |
| GET | `/readyz` | 就绪探针 | - |
| GET | `/metrics` | Prometheus 指标 | - |

---

## 11. 联调示例

### 11.1 创建 URL 任务

```bash
curl -X POST "https://api.example.com/api/v1/tasks" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: $(uuidgen)" \
  -d '{
    "source": {"type": "url", "url": "https://cdn.example.com/demo.mp4"},
    "rulePackId": "rp_ecommerce_v1",
    "profile": "standard",
    "callbackUrl": "https://biz.example.com/hooks/video"
  }'
```

### 11.2 轮询任务

```bash
curl "https://api.example.com/api/v1/tasks/task_20261130_000001" \
  -H "Authorization: Bearer $TOKEN"
```

### 11.3 获取报告

```bash
curl "https://api.example.com/api/v1/tasks/task_20261130_000001/report" \
  -H "Authorization: Bearer $TOKEN"
```

### 11.4 取消任务

```bash
curl -X POST "https://api.example.com/api/v1/tasks/task_20261130_000001/cancel" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"reason":"用户撤回"}'
```

### 11.5 删除视频

```bash
curl -X DELETE "https://api.example.com/api/v1/videos/vid_9f2c1a?deleteReports=true" \
  -H "Authorization: Bearer $TOKEN"
```

---

## 12. 评分标注与校准接口

评分标注与校准使用真实人工评分样本，不提供任何自动造数接口。校准样本只能来自已完成且报告已生成的任务。

### 12.1 资源视图

`ScoringSample`：

| 字段 | 类型 | 说明 |
|------|------|------|
| `sampleId` | string | 样本 ID |
| `taskId` | string | 来源任务；必须已有报告 |
| `evaluator` | string | 标注人标识；同一任务同一标注人唯一 |
| `overallScore` | number | 人工总分 0–100 |
| `grade` | string \| null | 人工等级 `A`/`B`/`C`/`D` |
| `dimensions` | object | 维度分，键取自 `picture/audio/performance/language/production` |
| `notes` | string \| null | 标注说明 |
| `source` | string | 固定 `MANUAL` |
| `createdAt` | string | ISO 时间 |

`CalibrationRun`：

| 字段 | 类型 | 说明 |
|------|------|------|
| `calibrationId` | string | 校准 ID |
| `status` | string | `COMPUTED` / `ACTIVE` / `ARCHIVED` |
| `sampleCount` | int | 参与拟合的真实样本数 |
| `metrics` | object | `baselineMae`、`calibratedMae`、`maeImprovement`、`spearman`、`gradeAgreement` 等 |
| `config` | object | 维度权重、截距、等级阈值、最小样本数等 |
| `createdBy` | string | 创建租户 |
| `createdAt` / `activatedAt` | string | ISO 时间 |

### 12.2 `GET /api/v1/scoring/samples`

Query：`page`、`size`（≤100）、`taskId`。返回 `{items, total, page, size}`，按创建时间倒序。Scope：`tasks:read`。

### 12.3 `POST /api/v1/scoring/samples`

```json
{
  "taskId": "task_01H...",
  "evaluator": "qa_zhang",
  "overallScore": 82.5,
  "grade": "B",
  "dimensions": {"picture": 80, "audio": 78, "performance": 85, "language": 84, "production": 81},
  "notes": "构图稳定，语速偏快"
}
```

- 成功 201，返回样本视图并附 `created`（`true` 表示新建、`false` 表示覆盖更新）。
- 同一 `(tenantId, taskId, evaluator)` 幂等覆盖。
- 未知维度、分数越界 → 422 `VALIDATION_FAILED`；任务无报告 → 409 `SAMPLE_TASK_NOT_READY`。
- Scope：`tasks:write`。

### 12.4 `POST /api/v1/scoring/samples/batch`

请求体 `{"samples": [SampleIn, ...]}`，单次 ≤ 500 条。逐条独立校验，返回：

```json
{"created": 12, "updated": 3, "errors": [{"index": 4, "taskId": "task_...", "code": "SAMPLE_TASK_NOT_READY", "message": "..."}]}
```

单条失败不影响其余样本。Scope：`tasks:write`。

### 12.5 `DELETE /api/v1/scoring/samples/{sampleId}`

物理删除当前租户样本；不存在或跨租户 → 404 `NOT_FOUND`。Scope：`tasks:write`。

### 12.6 `POST /api/v1/scoring/calibrations`

以当前租户全部 `ScoringSample` 拟合校准；创建成功 201 返回 `CalibrationRun`。Scope：`admin`。

- 有效样本不足（默认 `< CALIBRATION_MIN_SAMPLES=10`）、维度不完整或总分退化 → 422 `CALIBRATION_INSUFFICIENT_SAMPLES`，`details` 给出 `sampleCount`、`minSamples` 与缺口说明。
- 校准仅为计算，不自动启用；启用需显式调用 12.8。

### 12.7 `GET /api/v1/scoring/calibrations`

分页返回校准历史（`page`、`size` ≤ 50），按创建时间倒序。Scope：`tasks:read`。

### 12.8 `GET /api/v1/scoring/calibrations/active`

返回当前生效校准；无生效校准时 `data` 为 `null`。Scope：`tasks:read`。

### 12.9 `POST /api/v1/scoring/calibrations/{calibrationId}/activate`

将指定校准置为 `ACTIVE`，同租户其它 `ACTIVE` 自动转 `ARCHIVED`。Scope：`admin`。

### 12.10 `POST /api/v1/scoring/calibrations/deactivate`

停用当前租户全部生效校准，返回 `{"deactivated": n}`。Scope：`admin`。

---

## 13. 评测平台接口

评测使用人工标注的 ground truth 与任务报告中的 findings 对比，按“类目/子类 + 时间 IoU”匹配后计算指标。任何环节缺失真实标注或报告时直接失败，不回填占位数据。

### 13.1 资源视图

- `EvalDataset`：`datasetId`、`name`、`description`、`rulePackId`、`status`、`createdBy`、`createdAt`、`sampleCount`。
- `EvalSample`：`sampleId`、`datasetId`、`taskId`、`labeler`、`split`（`DEV`/`TEST`）、`violations[]`、`notes`、`createdAt`。
- `violations[]` 元素：`category`、`subCategory`、`severity`（`HIGH`/`MEDIUM`/`LOW`/`UNKNOWN`）、`startMs`、`endMs`。
- `EvalRun`：`runId`、`datasetId`、`status`、`sampleCount`、`metrics`、`config`、`reportKey`、`error`、时间戳。

### 13.2 `POST /api/v1/eval/datasets`

```json
{"name": "community-2026Q4", "description": "通用社区回归集", "rulePackId": "rp_community_v1"}
```

同租户重名 → 409 `EVAL_DATASET_EXISTS`。Scope：`tasks:write`。

### 13.3 `GET /api/v1/eval/datasets`

返回 `{items: [EvalDataset + sampleCount]}`，按创建时间倒序。Scope：`tasks:read`。

### 13.4 `GET /api/v1/eval/datasets/{datasetId}`

返回评测集详情（含 `sampleCount`）。不存在或跨租户 → 404。Scope：`tasks:read`。

### 13.5 `GET /api/v1/eval/datasets/{datasetId}/samples`

Query：`page`、`size`（≤100）、`split`。返回分页标注样本。Scope：`tasks:read`。

### 13.6 `POST /api/v1/eval/datasets/{datasetId}/samples/batch`

请求体：

```json
{
  "samples": [
    {
      "taskId": "task_01H...",
      "labeler": "qa_zhang",
      "split": "TEST",
      "violations": [
        {"category": "ILLEGAL", "subCategory": "赌博诈骗", "severity": "HIGH", "startMs": 1200, "endMs": 8400}
      ],
      "notes": "对应样本 com_illegal_01"
    }
  ]
}
```

- 同一 `(datasetId, taskId, labeler)` 幂等覆盖；`violations` 为空表示该样本人工判定为不违规，是合法标注。
- 任务无报告 → 409 `EVAL_TASK_NOT_READY`；`endMs < startMs`、split 非 `DEV/TEST` → 422 `VALIDATION_FAILED`。
- 逐条独立校验，返回 `{created, updated, errors[]}`。Scope：`tasks:write`。

### 13.7 `DELETE /api/v1/eval/datasets/{datasetId}/samples/{sampleId}`

删除标注样本，不存在或不属于该数据集 → 404。Scope：`tasks:write`。

### 13.8 `POST /api/v1/eval/datasets/{datasetId}/runs`

同步执行一次离线评测，返回 201 与 `EvalRun`。Scope：`admin`。

- 数据集为空 → 422 `EVAL_DATASET_EMPTY`。
- 缺报告样本写入 `metrics.errors[]`（`reason=report_not_found`）并跳过；若 **全部** 样本均无可评测报告，运行状态为 `FAILED` 且不写入指标，不补零、不伪造。
- 指标：整体与逐类目 Precision / Recall / F1、严重度准确率、匹配数、样本数、IoU 阈值；时间匹配默认 IoU ≥ 0.3。
- Markdown 报告写入对象存储 `eval/{runId}/report.md`，含总体指标、分类别指标、漏报/误报样例与未评测样本。

### 13.9 `GET /api/v1/eval/runs`

Query：`datasetId`、`page`、`size`。返回评测运行分页列表。Scope：`tasks:read`。

### 13.10 `GET /api/v1/eval/runs/{runId}`

返回单次运行详情，含 `metrics` 与 `config`（`iouThreshold`、`matchedSamples` 等）。Scope：`tasks:read`。

### 13.11 `GET /api/v1/eval/runs/{runId}/report`

返回 `text/markdown; charset=utf-8` 附件，文件名 `{runId}.md`；无报告 → 404 `EVAL_REPORT_NOT_FOUND`。Scope：`tasks:read`。

### 13.12 报告 Schema 1.2 增量

| 位置 | 字段 | 说明 |
|------|------|------|
| 根 | `speakers[]` | 说话人分离结果：`speakerId`、`speakingMs`、`speakingRatio`、`turnCount`（按说话时长倒序） |
| `quality` | `scoringMode` | `RULE` / `CALIBRATED` |
| `quality` | `calibrationId` | 生效校准 ID；未校准时为 `null` |
| `processing` | `scoringMode` / `calibrationId` | 同上，便于审计复算 |
| `transcript.segments[]` | `speaker` / `speakerOverlap` | 每句归属说话人与重叠比例 |
| `persons[].observations[].gesture.fineGrained[]` | 细粒度手势数组 | `label`、`confidence`、`hand` |

### 13.13 本地对象存储签名下载

当 `OBJECT_STORE_BACKEND=local` 时，`presign_get()` 不返回 S3 预签名地址，而是返回：

```text
GET {PUBLIC_BASE_URL}/api/v1/objects/{key}?expires=<unix>&signature=<hex>
```

- `signature = HMAC-SHA256(OBJECT_STORE_URL_SECRET 或 WEBHOOK_SECRET, "{key}:{expires}")`。
- 该端点不要求 Bearer Token，签名与过期时间即访问凭据；签名错误 403 `FORBIDDEN`，过期 403，对象不存在 404。
- 响应头 `Cache-Control: private, max-age=<剩余秒数>`。
- 对象键做路径穿越校验；S3 模式下该端点返回 404，仍使用 S3 预签名 URL。
- `OBJECT_STORE_LOCAL_ROOT` 需由 api/worker/scheduler 共享；多副本部署应切回 S3。

---

## 14. 错误码

### 14.1 请求级错误

| code | HTTP | 说明 |
|------|------|------|
| `INVALID_REQUEST` | 400 | 请求格式错误 |
| `VALIDATION_ERROR` | 422 | 参数语义校验失败 |
| `UNAUTHORIZED` | 401 | Token 无效/过期 |
| `FORBIDDEN` | 403 | scope 不足 |
| `TASK_NOT_FOUND` | 404 | 任务不存在 |
| `VIDEO_NOT_FOUND` | 404 | 视频不存在 |
| `RULE_PACK_INVALID` | 422 | 判定门禁目录 ID 非法 |
| `REPORT_NOT_FOUND` | 404 | 无报告 |
| `EVIDENCE_NOT_FOUND` | 404 | 证据对象不存在或不属于该任务 |
| `REPORT_NOT_READY` | 409 | 报告未生成 |
| `IDEMPOTENCY_CONFLICT` | 409 | 幂等键冲突 |
| `TASK_NOT_CANCELLABLE` | 409 | 任务不可取消 |
| `TASK_NOT_RETRYABLE` | 409 | 任务不可重试 |
| `VIDEO_IN_USE` | 409 | 视频有运行中任务 |
| `PAYLOAD_TOO_LARGE` | 413 | 文件过大 |
| `UNSUPPORTED_MEDIA_TYPE` | 415 | Content-Type 不支持 |
| `UNSUPPORTED_VIDEO_FORMAT` | 422 | 视频格式不支持 |
| `VIDEO_TOO_LONG` | 422 | 视频超长 |
| `UNSUPPORTED_LANGUAGE` | 422 | P0 仅支持 zh-CN |
| `RATE_LIMITED` | 429 | 请求限流 |
| `QUEUE_OVERLOADED` | 503 | 队列过载 |
| `SAMPLE_TASK_NOT_READY` | 409 | 标注任务尚未生成报告 |
| `CALIBRATION_INSUFFICIENT_SAMPLES` | 422 | 真实标注样本不足或维度不完整 |
| `CALIBRATION_NOT_FOUND` | 404 | 校准记录不存在 |
| `EVAL_DATASET_EXISTS` | 409 | 评测集名称重复 |
| `EVAL_DATASET_EMPTY` | 422 | 评测集无标注样本 |
| `EVAL_TASK_NOT_READY` | 409 | 标注任务无报告 |
| `EVAL_RUN_FAILED` | 422 | 评测执行失败（缺报告/指标无法计算） |
| `EVAL_REPORT_NOT_FOUND` | 404 | 评测运行无报告 |
| `INTERNAL_ERROR` | 500 | 内部错误 |
| `STORAGE_UNAVAILABLE` | 503 | 对象存储不可用 |

### 14.2 任务错误（`task.error.code`）

| code | 说明 |
|------|------|
| `VIDEO_DECODE_FAILED` | 视频无法解码 |
| `VIDEO_DOWNLOAD_FAILED` | URL 下载失败 |
| `ASR_FAILED` | ASR 失败 |
| `PERCEPTION_FAILED` | 视觉感知失败 |
| `NO_AUDIO_STREAM` | 无音轨（任务失败） |
| `NO_PERSON_DETECTED` | 未检测到人物（任务失败） |
| `RULE_PACK_INVALID` | 规则包配置无效 |
| `RAG_UNAVAILABLE` | RAG 不可用 |
| `RAG_AUTH_FAILED` | RAG Key/scope 无效 |
| `RAG_MODEL_NOT_FOUND` | 窗口不存在 |
| `RAG_RATE_LIMITED` | RAG 限流/配额不足 |
| `JUDGE_OUTPUT_INVALID` | LLM 输出不合法 |
| `SOURCE_MISSING` | 源对象/音频对象缺失 |
| `MEDIA_PROCESSING_FAILED` | ffmpeg 或帧/音频处理失败 |
| `ASR_UNAVAILABLE` | ASR 模型/运行时不可用 |
| `VISION_UNAVAILABLE` / `VISION_FAILED` | 视觉能力缺失或推理失败 |
| `OCR_UNAVAILABLE` / `OCR_FAILED` | OCR 能力缺失或识别失败 |
| `NO_JUDGE_WINDOWS` | 无可判定窗口 |
| `RULE_PACK_SNAPSHOT_INVALID` | 规则包快照缺 `windowModel`/`rules` 或 ruleId 重复 |
| `DIARIZATION_UNAVAILABLE` / `DIARIZATION_FAILED` | 说话人分离模型不可用或未产出说话人 |
| `GESTURE_UNAVAILABLE` / `GESTURE_FAILED` | 细粒度手势模型不可用或推理失败 |
| `QUALITY_METRICS_MISSING` | 无可计算质量指标 |
| `STAGE_FAILED` / `STAGE_TIMEOUT` | 未分类阶段失败/超时 |
| `WORKER_LOST` | Worker 心跳过期 |
| `REPORT_ASSEMBLY_FAILED` | 报告生成失败 |
| `CANCELLED` | 用户取消 |

---

## 15. 配置项

| 配置 | 默认 | 说明 |
|------|------|------|
| `MAX_UPLOAD_BYTES` | 2147483648 | 2GB |
| `MAX_DURATION_SECONDS` | 1800 | 30 分钟 |
| `ALLOWED_VIDEO_FORMATS` | mp4,mov,mkv,avi,flv,webm | 允许容器 |
| `TASK_DAILY_LIMIT` | 1000 | 日任务量基线 |
| `TASK_MAX_CONCURRENCY` | 20 | 峰值并发 |
| `TASK_QUEUE_BACKEND` | dramatiq | 任务队列 |
| `SCHEDULER_ENABLED` | true | 独立周期任务进程 |
| `OCR_ENGINE` | paddleocr | `paddleocr` / `rapidocr` |
| `OCR_DEVICE` | cpu | `cpu` / `cuda` |
| `GPU_WORKER_ENABLED` | false | GPU Worker 池开关 |
| `OBJECT_STORE_BACKEND` | auto | `auto`/`s3`/`local`；auto 有 `S3_ENDPOINT` 用 S3，否则本地 |
| `OBJECT_STORE_LOCAL_ROOT` | var/objects | 本地对象存储根目录（compose 为共享卷） |
| `OBJECT_STORE_URL_SECRET` | 空 | 本地签名密钥；空时回退 `WEBHOOK_SECRET` |
| `PUBLIC_BASE_URL` | http://localhost:18000 | 生成本地签名 URL 的对外地址 |
| `S3_SSE` | AES256 | 服务端加密（S3 模式） |
| `S3_LIFECYCLE_DAYS` | 30 | 对象生命周期兜底（S3 模式） |
| `RAG_MAX_CONCURRENCY` | 4 | RAG 全局并发 |
| `RAG_TIMEOUT_SECONDS` | 120 | RAG 超时 |
| `RAG_JUDGE_RUNS` | 3 | 判定轮数 |
| `RAG_CITATION_MODE` | SINGLE_PASS | 引用模式 |
| `RETENTION_VIDEO_DAYS` | 7 | 原始视频 |
| `RETENTION_FRAME_DAYS` | 30 | 关键帧/证据 |
| `RETENTION_REPORT_DAYS` | 180 | 报告 |
| `RETENTION_AUDIT_DAYS` | 365 | 审计 |
| `WEBHOOK_SECRET` | - | P0 默认回调签名密钥 |
| `WEBHOOK_KEY_ROTATION_DAYS` | 7 | 双密钥重叠天数 |
| `REPORT_TEMPLATE_VERSION` | p0-json-v1 | 报告模板版本 |
| `WEBHOOK_TIMEOUT_SECONDS` | 5 | 回调超时 |
| `EVIDENCE_URL_TTL_SECONDS` | 900 | 证据 URL 有效期 |
| `CALLBACK_MAX_ATTEMPTS` | 5 | 回调最大次数 |
| `HF_TOKEN` | - | pyannote 说话人分离模型授权 Token；ASR 模型下载也复用 |
| `ASR_MODEL` | small | faster-whisper 默认档位（CPU 可跑、中文可用） |
| `ASR_FALLBACK_ENABLED` | false | 主模型失败时是否启用兜底链 |
| `ASR_FALLBACK_MODELS` | medium,base | 兜底模型顺序，逗号分隔 |
| `DIARIZATION_MODEL` | pyannote/speaker-diarization-3.1 | 说话人分离模型 |
| `DIARIZATION_DEVICE` | auto | `auto`/`cpu`/`cuda` |
| `DIARIZATION_MIN_SPEAKERS` / `DIARIZATION_MAX_SPEAKERS` | 空 | 可选取值范围 |
| `GESTURE_MODEL_COMPLEXITY` | 1 | MediaPipe Hands 复杂度 |
| `CALIBRATION_MIN_SAMPLES` | 10 | 校准最小真实样本数 |

---

## 16. 变更记录

| 版本 | 日期 | 说明 |
|------|------|------|
| V1.0 | 2026-11-30 | 首版：北向 API、Webhook、RAG 集成、内部适配器与错误码 |
| V1.1 | 2026-11-30 | 回填第 15 节 8 项评审：证据 URL、Webhook 密钥轮换、OCR、S3、队列、GPU、报告模板、评分 |
| V1.2 | 2026-11-30 | 同步需求 V0.4 / 概设 V1.2 / 详设 V1.1：`PARTIAL` 终态、幂等按租户作用域、任务列表标注 P1 |
| V1.3 | 2026-11-30 | 取消降级：移除 `PARTIAL`/`degradations`；`readyz` 返回 `missing[]` 并在能力缺失时 503；RAG 失败即任务 `FAILED`；新增直播流 API（P2-A） |
| V1.4 | 2026-11-30 | 前端联调：新增 `GET /api/v1/me`、`GET /tasks/{taskId}/findings`；任务列表补充 `currentStage`/`errorCode`；规则包列表字段与证据 URL 响应字段对齐实现 |
| V1.5 | 2026-11-30 | 新增评分标注与校准接口（12）、评测平台接口（13）；报告 Schema 升 1.2（`speakers[]`、`scoringMode`、`calibrationId`、细粒度手势）；补充 DIARIZATION/GESTURE/校准/评测错误码与配置项；错误码与配置项章节顺延为 14/15 |
| V1.6 | 2026-11-30 | 新增本地对象存储签名下载 `GET /api/v1/objects/{key}`（13.13）；补充 `OBJECT_STORE_*`/`PUBLIC_BASE_URL` 配置；对象存储描述改为本地共享卷（默认）+ 可选 S3 |
| V1.7 | 2026-12-01 | 移除本地知识库/规则包接口（`GET/POST /api/v1/rule-packs` 与 3.9 规则包 CRUD）；`rulePackId` 改为静态门禁目录；新增外部知识库导入物料说明；`RETRIEVING_RULES` 明确为目录校验而非本地检索 |

> 本文档为接口设计，不包含实现代码；OpenAPI 定义在详细设计阶段生成并与本文保持一致。
