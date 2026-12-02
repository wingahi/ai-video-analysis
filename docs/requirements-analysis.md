# AI 视频人物分析系统 需求分析文档

| 项目 | 内容 |
|------|------|
| 文档版本 | V0.8（无降级：全能力就绪才启动，失败即 FAILED） |
| 编制日期 | 2026-11-30 |
| 文档状态 | 需求已确认，已与概设 V1.4、详设 V1.3 对齐 |
| 建设范围 | 视频人物分析、质量评估、违规判定、结构化结果输出 |
| 关联系统 | wgh-rag-system 2.0.0（规则知识库 + 大模型能力） |
| 技术栈 | 仅 Python 3.11（禁止 Java/JVM/Spring，不提供 Java 备选方案） |

### 修订记录

| 版本 | 日期 | 修订人 | 说明 |
|------|------|--------|------|
| V0.1 | 2026-11-30 | - | 初稿：范围、功能、规则知识库、集成、数据与验收标准 |
| V0.2 | 2026-11-30 | - | 按确认结论冻结 Q1–Q16，并同步规则包、评分、容量、部署、留存、Schema、成本等默认值；技术栈明确为仅 Python |
| V0.3 | 2026-11-30 | - | 回填第 15 节 8 项评审：Dramatiq+Scheduler、PaddleOCR、S3 抽象、GPU 池、15 分钟签名 URL、报告模板、规则化评分、Webhook 密钥轮换 |
| V0.4 | 2026-11-30 | - | 一致性评审修订：`PARTIAL` 改为终态、阶段级降级、判定窗口预算、视觉弱信号、单轮判定上限、评分按可用维度重归一化、证据 URL 口径、数据模型补字段、去除“本地规则镜像”表述 |
| V0.5 | 2026-11-30 | - | 取消降级路径：移除 `PARTIAL` 与 `degradations`；启动/`readyz` 全能力预检，缺 ffmpeg/ASR/OCR/PDF 即显式失败；阶段内能力不可用即 `FAILED` + 明确错误码；最优选型 faster-whisper `large-v3`、PaddleOCR、WeasyPrint、GPU 优先；新增 FR-17 能力预检、FR-18 直播切片（P2-A） |
| V0.6 | 2026-11-30 | - | 补齐 P1/P2-B 能力：FR-19 说话人分离（pyannote）、FR-20 细粒度手势（MediaPipe Hands）、FR-21 评分人工标注与校准、FR-22 真实规则包与配套测试视频、FR-23 评测与训练平台骨架；报告 Schema 升 1.2；PostgreSQL 基线统一为 15 |
| V0.7 | 2026-11-30 | - | 对象存储改为“本地共享卷（默认）+ 可选 S3/MinIO”双后端，ObjectStore 抽象与私有访问语义不变；compose 不再依赖 MinIO；补充本地后端的等价能力与差异限制；ASR 默认由 `large-v3` 调整为 `small`（CPU 可跑、中文可用），新增可选兜底链 `ASR_FALLBACK_ENABLED`/`ASR_FALLBACK_MODELS` |
| V0.8 | 2026-12-01 | - | 知识库统一由外部 wgh-rag-system 维护：移除本地规则包存储/接口/页面/种子与本地检索；保留静态判定门禁目录（白名单/阈值）用于引用门禁；新增可导入外部知识库的 PDF/Markdown 物料 |

---

## 1. 项目背景与目标

### 1.1 背景

短视频、直播回放、课程与营销素材的数量持续增长，人工逐条审核存在三个问题：

1. **成本高、吞吐低**：人工需要完整观看视频，难以批量处理。
2. **标准不一致**：不同审核员对“高质量”“违规”的理解与尺度存在差异。
3. **结论难追溯**：口头或表格结论缺少时间点、原文、画面和规则依据，复核与申诉成本高。

本系统定位为**视频数据采集与分析层**：对视频中的对白、语音、表情、手势、姿态、画面质量、屏幕文字等进行结构化分析，结合 wgh-rag-system 中的判定规则，输出人物级与视频级的质量评分、违规结论、证据与置信度。系统不负责规则编写与审批，也不执行下架、处罚、封禁等业务处置。

### 1.2 建设目标

| 编号 | 目标 | 说明 |
|------|------|------|
| G1 | 自动产出人物级与视频级结论 | 每个人物给出质量评分、违规命中情况；视频给出总体等级与处置建议 |
| G2 | 结论可解释、可追溯 | 每条结论必须包含时间区间、证据帧/转写文本、命中规则条款、模型与规则版本 |
| G3 | 规则外置、动态更新 | 判定规则存放在 wgh-rag-system 知识库，规则更新不需要改代码或重新发版 |
| G4 | 标准接口输出 | 通过 REST API + Webhook 输出 JSON，供审核、运营、数据平台消费 |
| G5 | 成本与性能可控 | 支持分级分析档位、抽帧与降采样、Token 预算、失败重试与幂等 |
| G6 | 不越权、不越界 | 不做人脸身份识别，不做自动处罚，AI 结论仅作为辅助依据 |

### 1.3 成功指标（上线后按基线校准）

| 指标 | 目标值 | 说明 |
|------|--------|------|
| 高危违规召回率 | ≥ 90% | 在双人标注基准集上统计，高危漏判是首要控制目标 |
| 总体违规召回率 | ≥ 85% | 覆盖全部违规类目 |
| 违规误报率 | ≤ 15% | 以减少人工无效复核 |
| 结论可追溯率 | 100% | 每条违规结论均有时间点、证据与规则引用 |
| 人工一致率 | ≥ 85%，Cohen's κ ≥ 0.6 | 与人工复核结论对比 |
| 质量分与人工评分相关性 | Spearman ≥ 0.7 | 验证评分体系有效性 |
| 分析成功率 | ≥ 98% | 合法可解码视频 |
| 单视频处理时延 | 5 分钟 1080p 标准档 P95 ≤ 6 分钟 | 8C16G 基准节点，可通过增加 Worker 扩展 |

> 上述质量为**目标值**，需在项目启动阶段用 300 条以上、分层抽样的标注集建立基线后再冻结。

### 1.4 系统边界

**本期范围内：**

- 视频文件上传、URL 拉取、元数据探测、去重与存储。
- 解码、转码、场景切分、抽帧、音频提取。
- 语音识别（ASR）、时间戳对齐、语言识别；说话人分离为增强项。
- 人物检测、人物跟踪、出镜时长、面部可见度、表情、手势、姿态、眼神等特征。
- 画面质量、音频质量、字幕/水印/二维码/联系方式等屏幕文字检测。
- 规则知识库检索、规则条款引用、LLM 结构化判定、多轮一致性校准。
- 人物级与视频级质量评分、违规分级、处置建议、证据包、JSON 报告。
- 任务管理、进度查询、取消/重试、Webhook 回调、用量与成本统计。
- 数据留存、过期删除、审计与可观测性。

**本期范围外：**

- 规则的新增、编辑、审批、发布（由 wgh-rag-system 知识库维护）。
- 人脸身份识别、人脸聚类、姓名推断、跨视频人物关联、生物特征库。
- 自动下架、账号处罚、申诉处理、工单流转。
- 视频剪辑、修复、重新生成、发布。
- 直播实时流分析（列入 P2 评估）。
- 自研模型训练与微调（使用现成模型与可插拔适配器）。

### 1.5 关键假设与约束

1. 待分析视频已获得合法授权，且不包含需要特殊资质才能处理的数据。
2. 判定规则由业务/法务在 wgh-rag-system 中维护，并由“聊天窗口”绑定的知识库提供检索。
3. wgh-rag-system 已按 2.0.0 部署，OpenAI 兼容入口 `/v1` 可用；规则知识库、判定窗口、API Key 按 Q9 为“部分就绪”，按 8.1.9 清单推进，API Key 形如 `wgh_sk_...`，具备 `chat:write`、`model:read` scope。
4. 首期覆盖“通用社区 + 电商广告”两个判定门禁目录，共用一条分析管线；条款正文由外部知识库维护，教育与医疗金融作为后续门禁目录扩展。
5. 首期仅支持中文普通话；数据模型保留语言字段，方言/外语放 P1。
6. 首期仅做离线批处理，不做直播/准实时；P2 再评估。
7. 单文件默认限制 2GB、30 分钟；容量基线为日 1000 条、峰值 20 并发，Worker 水平扩展。
8. 部署采用私有化 + 可选 GPU（CPU 兜底）；首期单机 Docker Compose，API、Worker、Scheduler 分离。
9. P0 不向大模型传图，仅使用文本 + 结构化视觉特征；视觉违规由本地视觉模型筛候选，证据帧只进报告，视觉类召回存在上限。
10. AI 结论为辅助信息，最终处置由人工或业务系统决定；本系统不建工单、不下架。
11. 原始视频/关键帧/报告默认留存 7/30/180 天，可配置；删除接口与审计为 P0 必备。

### 1.6 术语表

| 术语 | 说明 |
|------|------|
| 人物轨迹（Person Track） | 同一人物在视频中的连续出现片段，使用匿名 ID 标识，不代表真实身份 |
| 分析窗口（Window） | 规则检索与判定的最小时间单元，通常 5–15 秒，按镜头与说话人切分 |
| 判定门禁目录 | 静态内置的 ruleId/类目/严重度/阈值/引文元数据，用于 ruleRefs 白名单与阈值门禁；不是知识库 |
| 证据（Evidence） | 支撑结论的时间区间、关键帧、转写片段、OCR 文本、规则条款 |
| 一致性（Agreement） | 多次独立判定中结论一致的比例，用于衡量 LLM 判定稳定性 |
| 处置建议 | `PASS`（通过）/ `REVIEW`（人工复核）/ `REJECT`（建议拦截） |

---

## 2. 用户角色与使用场景

### 2.1 用户角色

| 角色 | 关注点 | 主要操作 |
|------|--------|----------|
| 内容审核员 | 快速定位风险片段、减少完整观看 | 提交视频、查看报告、按证据复核 |
| 内容运营/创作者 | 了解作品质量短板、提升内容表现 | 查看质量评分与维度建议 |
| 平台管理员 | 规则版本、配额、成本、稳定性 | 配置规则包、查看用量与失败任务 |
| 下游业务系统 | 批量接入、结构化结果 | 调用 API、接收 Webhook、拉取报告 |
| 规则管理员（RAG 侧） | 规则准确性与覆盖度 | 在知识库维护法规、平台政策、违禁词、案例 |

### 2.2 核心场景

| 编号 | 场景 | 流程 | 价值 |
|------|------|------|------|
| S1 | 单条视频人工复核前置筛 | 上传视频 → 自动分析 → 查看结论与证据 → 只复核 `REVIEW`/`REJECT` | 降低完整观看比例 |
| S2 | 批量内容巡检 | 业务系统批量提交 URL → 异步分析 → Webhook 通知 → 拉取 JSON | 批量治理 |
| S3 | 创作者质量诊断 | 上传作品 → 获取人物级质量分与维度建议 | 指导改进 |
| S4 | 规则更新后的回溯复判 | 更新知识库规则 → 选择历史视频重新分析 → 对比结论 | 验证规则效果 |
| S5 | 模型/提示词效果评估 | 固定评测集 → 多版本判定 → 统计召回、误报、一致性 | 持续校准 |

### 2.3 用户故事

- 作为审核员，我希望报告直接标出风险发生的时间点和原文，以便我只查看关键片段。
- 作为审核员，我希望每条违规都注明命中的规则条款，以便向创作者解释依据。
- 作为运营，我希望看到人物级的表情、手势、语言表达评分，以便定位质量短板。
- 作为管理员，我希望规则更新后无需发版即可生效，并能追溯某次分析使用的规则版本。
- 作为下游系统，我希望通过一个任务 ID 轮询或接收回调，并获得稳定版本的 JSON。
- 作为合规负责人，我希望系统在规则不足或模型不确定时给出“人工复核”，而不是误判为通过。

---

## 3. 业务流程

### 3.1 端到端分析流程

```mermaid
flowchart LR
  A[视频接入<br/>上传/URL/批量] --> B[探测与解码<br/>ffprobe/转码]
  B --> C[预处理<br/>场景切分/抽帧/音频]
  C --> D[语音分析<br/>ASR/VAD/副语言]
  C --> E[视觉分析<br/>人物检测跟踪/表情/手势/姿态]
  C --> F[画面与屏幕文字<br/>质量指标/OCR/水印]
  D --> G[窗口特征聚合]
  E --> G
  F --> G
  G --> H[规则检索<br/>窗口绑定知识库自动完成]
  H --> I[结构化判定<br/>RAG /v1/chat/completions]
  I --> J[一致性校准<br/>多轮投票/阈值决策]
  J --> K[评分/证据/报告]
  K --> L[结果输出<br/>REST/Webhook/存储]
```

### 3.2 任务状态机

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
  FAILED --> QUEUED : 重试（从失败阶段恢复）
  COMPLETED --> [*]
```

补充说明：

- 不存在 `PARTIAL` 终态：任一阶段能力不可用或处理失败，任务立即进入 `FAILED` 并写入明确 `errorCode`，不生成报告。
- `FAILED → QUEUED` 重试时从 `resumeStage` 记录的位置恢复，不需要全量重跑。

> `RETRIEVING_RULES` 表示“门禁目录校验与判定输入构造”；知识库检索由外部聊天窗口在 `JUDGING` 调用中完成，本系统不存储/不检索知识。

### 3.3 分析粒度与聚合

| 层级 | 粒度 | 用途 |
|------|------|------|
| 视频 | 整条视频 | 总体质量分、总体处置建议、规则包与模型版本 |
| 镜头/场景 | 按画面切换切分 | 避免跨场景误判，控制分析成本 |
| 分析窗口 | 5–15 秒，按镜头与说话人边界对齐 | 规则检索、LLM 判定、证据定位 |
| 人物轨迹 | 同一人物的连续出现片段 | 人物级质量、表情/手势/出镜统计 |
| 人物观测 | 窗口 × 人物 | 单个窗口内的表情、手势、姿态、视线 |
| 结论项 | 可合并的连续窗口 | 同一违规在相邻窗口出现时合并为一条，并记录起止时间 |

### 3.4 异常与失败流程

本系统不设降级路径：能力缺失或处理失败一律显式失败，不产出“部分报告”。

| 异常 | 处理 | 任务状态 | 错误码 |
|------|------|----------|--------|
| 启动时缺 ffmpeg/ffprobe、ASR 模型、OCR、WeasyPrint、视觉依赖或 RAG 不可达 | 拒绝启动；`/readyz` 返回 503 并列出 `missing[]` | 服务不可用 | 启动失败 / `missing[]` |
| 文件损坏/编码不支持 | 不转码兜底，直接终止 | `FAILED` | `UNSUPPORTED_MEDIA` / `MEDIA_PROCESSING_FAILED` |
| 无音轨 | 终止（ASR 为必需能力） | `FAILED` | `NO_AUDIO_STREAM` |
| 音频/帧提取失败 | 终止 | `FAILED` | `MEDIA_PROCESSING_FAILED` |
| 未检测到人物 | 终止 | `FAILED` | `NO_PERSON_DETECTED` |
| ASR 失败/模型不可用 | 终止 | `FAILED` | `ASR_FAILED` / `ASR_UNAVAILABLE` |
| 视觉模型/关键帧读取失败 | 终止 | `FAILED` | `VISION_FAILED` / `VISION_UNAVAILABLE` |
| OCR 失败/引擎不可用 | 终止 | `FAILED` | `OCR_FAILED` / `OCR_UNAVAILABLE` |
| 无任何可判定窗口 | 终止 | `FAILED` | `NO_JUDGE_WINDOWS` |
| RAG 服务不可用（全部轮次失败） | 终止 | `FAILED` | `RAG_UNAVAILABLE` |
| LLM 输出不符合 JSON Schema | 修复重试 2 次，仍失败则终止 | `FAILED` | `RAG_OUTPUT_INVALID` |
| LLM 多次判定分歧大 | 取多数票并标记低一致性（仍为合法判定，不是降级） | `COMPLETED` | - |
| 单阶段超时 | 重试后仍超时则终止 | `FAILED` | `STAGE_TIMEOUT` / `STAGE_FAILED` |
| 质量指标无法计算 | 终止 | `FAILED` | `QUALITY_METRICS_MISSING` |
| 规则包快照缺失 | 终止 | `FAILED` | `RULE_PACK_SNAPSHOT_INVALID` |

> 阶段失败写入 `task_stage.error_code` 与 `analysis_task.error_code`；报告仅在全部阶段成功后生成一次。

---

## 4. 功能需求

### 4.1 需求优先级总览

| 编号 | 需求名称 | 优先级 | 验收要点 |
|------|----------|--------|----------|
| FR-01 | 视频接入与去重 | P0 | 上传/URL、格式校验、SHA-256 去重 |
| FR-02 | 媒体探测与预处理 | P0 | 元数据、转码、场景切分、抽帧、音频提取 |
| FR-03 | 语音识别与对齐 | P0 | 带时间戳转写、语言识别、低置信标记 |
| FR-04 | 人物检测、跟踪与匿名化 | P0 | 匿名轨迹、出镜时长、面部可见度 |
| FR-05 | 表情、手势、姿态、视线分析 | P0 | 窗口级特征、人物级汇总 |
| FR-06 | 画面与音频质量分析 | P0 | 清晰度、曝光、抖动、噪声、响度等 |
| FR-07 | 屏幕文字与敏感信息检测 | P0 | OCR 为基础能力；二维码/联系方式/水印检测 P1 |
| FR-08 | 外部知识库检索 | P0 | 通过 wgh-rag 判定窗口检索条款、引用原文、窗口配置快照；本系统不自建知识库 |
| FR-09 | 违规判定 | P0 | 类目、严重度、证据、置信度、处置建议 |
| FR-10 | 高质量评估 | P0 | 五维评分、等级、人物级与视频级 |
| FR-11 | 多轮一致性校准 | P0 | 多次判定、投票、一致性、低一致性转复核 |
| FR-12 | 报告与证据包 | P0 | Schema 校验、关键帧、转写、规则引用 |
| FR-13 | 任务管理与回调 | P0 | 异步、进度、取消、重试、幂等、Webhook |
| FR-14 | 判定门禁与知识库导入 | P0 | 两个静态门禁目录；产出可导入外部知识库的 PDF/Markdown；不提供本地规则/知识管理 |
| FR-15 | 留存、删除与查询导出 | P0 | 留存/删除/审计 P0；列表筛选、JSONL 导出 P1 |
| FR-16 | 运行治理与成本统计 | P0 | 指标、日志、Token、单任务成本、审计 |
| FR-17 | 能力预检与就绪判定 | P0 | 启动/`/readyz` 校验全部能力，缺项显式失败 |
| FR-18 | 直播拉流切片（P2-A） | P2 | 拉流、定长切片、复用分析管线 |

### 4.2 FR-01 视频接入与去重

**描述**：接收视频文件或可访问 URL，完成格式、大小、时长校验，计算内容哈希去重，登记视频资产。

**规则**：

- 支持容器：`mp4`、`mov`、`mkv`、`avi`、`flv`、`webm`；编码以 H.264/H.265 + AAC 为主。
- 上传默认上限 2GB；URL 拉取需防 SSRF（禁止私网、回环、元数据地址），限制重定向次数。
- 以 SHA-256 作为内容指纹；相同内容重复提交时返回已有 `videoId`，不重复分析、不重复计费。
- 记录来源、文件名、大小、MIME、时长、分辨率、帧率、编码、音轨信息。

**验收标准**：

1. 非法格式/超限文件返回明确错误码与提示，不进入队列。
2. 同一文件二次提交命中幂等，返回原 `videoId`。
3. URL 指向内网地址时被拒绝。
4. 探测结果字段完整，可被后续阶段直接使用。

### 4.3 FR-02 媒体探测与预处理

**描述**：将源视频转换为统一分析输入，输出场景列表、关键帧、音频轨与缩略图。

**规则**：

- 使用 ffprobe 获取媒体信息；必要时转码为分析友好的中间格式。
- 分析分辨率默认上限 720p（保留原始文件用于证据截取），可配置。
- 场景切分基于镜头变化；切分后不足 1 秒的碎片并入相邻场景。
- 抽帧策略：基础 1 fps；场景首帧、峰值帧、违规候选窗口加密抽帧。
- 音频统一为 16kHz 单声道 PCM；保留原始音轨用于质量指标计算。
- 每个场景/窗口生成缩略图，作为证据帧候选。

**验收标准**：

1. 输出的场景边界单调递增且不重叠。
2. 关键帧可访问，时间戳与视频内容一致（误差 ≤ 1 帧）。
3. 转码失败有明确错误码与失败阶段。
4. 预处理耗时与视频时长成线性关系，无明显内存泄漏。

### 4.4 FR-03 语音识别与对齐

**描述**：识别对白并输出带词级/句级时间戳的转写，识别语种，标记低置信片段。

**规则**：

- 使用 VAD 切分语音段，静音与纯音乐段不送入 ASR。
- 输出：文本、起止时间、置信度、语种；可选词级时间戳。
- 支持自定义热词/术语表，提升品牌名、专业词、违禁词识别率。
- 对低置信片段（阈值可配）标记 `low_confidence=true`，供判定阶段降权或转人工。
- 说话人分离（已实现，见 FR-19）：输出匿名 `speakerId`，逐句标注说话人与重叠比例，并与人物轨迹做弱关联。

**验收标准**：

1. 转写时间戳单调、不越界。
2. 基准集上中文 CER/WER 达到项目基线（建议 CER ≤ 12%，按素材类型校准）。
3. 低置信片段可被下游识别。
4. 无音轨视频任务失败并返回 `NO_AUDIO_STREAM`，不生成报告。

### 4.5 FR-04 人物检测、跟踪与匿名化

**描述**：检测画面中的人物/人脸，建立跨帧轨迹，统计出镜与面部可见情况。**只做匿名轨迹，不做人脸聚类、跨视频人物关联与实名身份识别。**

**规则**：

- 检测频率默认每 0.5 秒一帧，场景切换处强制检测。
- 轨迹使用匿名 `personId`（如 `p_1`），不存储姓名、身份证、人脸特征模板等身份信息。
- 轨迹合并/拆分基于外观与时空连续性；轨迹置信度低于阈值时标记。
- 统计：首次出现、最后出现、出镜时长、出镜占比、面部可见时长占比、平均人脸尺寸、遮挡比例。
- 出镜不足 2 秒的轨迹可丢弃或标记为 `transient`。
- 多人画面需区分主人物与背景人物；主人物按出镜时长与中心度排序。

**验收标准**：

1. 单人物视频不产生大量碎片轨迹（轨迹数不超过场景数的合理倍数）。
2. 人物级统计字段完整，且与人工抽检误差在可接受范围。
3. 报告中不出现任何真实身份信息。
4. 人脸不可见时仍可通过人体检测保留轨迹，或明确标记特征不足。

### 4.6 FR-05 表情、手势、姿态、视线分析

**描述**：在窗口级提取人物非语言特征，并在人物级汇总，用于质量评估与违规辅助判断。

**规则**：

- 表情：粗粒度情绪（中性、高兴、惊讶、悲伤、愤怒、厌恶、恐惧）及效价/唤醒度；输出置信度。
- 手势：手部关键点与动作分类。P0 支持挥手、指向、张开手掌、握拳、遮挡面部、双手动作等基础类别；P1 扩展细粒度动作与交互动作。
- 姿态：头部姿态（抬头/低头/侧脸）、身体朝向、坐姿/站姿稳定性、耸肩、驼背等。
- 视线：是否看镜头、视线偏离比例、眨眼频率（可选）。
- 每个特征必须带时间区间与置信度；无法判断时输出 `unknown`，不得强行填充。
- 汇总指标：手势频率（次/分钟）、手势多样性、表情变化频率、看镜头比例、姿态稳定度。

**验收标准**：

1. 窗口级特征可追溯到人物与时间区间。
2. 遮挡、侧脸、快速运动场景下输出低置信或 `unknown`，而非错误高置信。
3. 人物级汇总与窗口级明细可相互校验。
4. 手势类别在基准集上的宏平均 F1 达到项目基线（P0 建议 ≥ 0.65，P1 提升）。

### 4.7 FR-06 画面与音频质量分析

**描述**：计算客观质量指标，为质量评分与“证据可用性”提供依据。

**画面指标**：

- 分辨率、码率、帧率稳定性。
- 清晰度/模糊度（拉普拉斯方差等）、噪点、块效应。
- 亮度、对比度、过曝/欠曝比例、色偏。
- 抖动、滚动快门、画面冻结、黑帧。
- 构图：人物位置、头顶空间、边缘裁切、背景杂乱度。
- 字幕区域占比、遮挡比例。

**音频指标**：

- 响度（LUFS）、峰值、削波比例。
- 信噪比、背景噪声、混响、回声。
- 静音比例、语音占比、语速、停顿频率。
- 音量突变、爆音、电流声。

**验收标准**：

1. 每个指标有明确计算口径、单位与阈值。
2. 指标在抽样视频上与人工判断方向一致。
3. 质量指标不依赖 LLM，可独立复算。
4. 指标异常能定位到时间区间。

### 4.8 FR-07 屏幕文字与敏感信息检测（OCR P0，模式检测 P1）

**描述**：对关键帧进行 OCR，识别字幕、贴纸、水印、二维码、联系方式、网址等。

**规则**：

- OCR 支持中文简体/繁体与英文；输出文本、置信度、边界框、时间点。
- 识别手机号、微信号、QQ、二维码、网址、身份证号、银行卡号等敏感信息模式。
- 识别平台水印、第三方 Logo、搬运痕迹（可作为侵权辅助信号）。
- 字幕文本与 ASR 文本做一致性对比，辅助判断字幕准确性。
- 敏感信息在日志与报告中按需脱敏，原文仅授权角色可见。

**验收标准**：

1. OCR 文本可按时间点检索。
2. 手机号/二维码等模式命中可生成候选证据。
3. 脱敏规则可配置，日志中不出现完整敏感信息。
4. OCR 失败时任务失败并返回 `OCR_FAILED`/`OCR_UNAVAILABLE`，不生成部分报告。

### 4.9 FR-08 规则知识库检索（经判定窗口）

**描述**：将窗口特征构造为判定输入，调用 wgh-rag-system 中**已绑定规则知识库的聊天窗口**；由窗口在服务端完成检索，大模型在结构化输出中引用适用规则。本系统保存输入、原始响应、规则引用与窗口配置快照。

> 接入方式以附件 `README.md` 与 `wgh_rag_client.py` 为准：只使用 OpenAI 兼容的 `/v1/chat/completions` 与 `/v1/models`，不直接调用 `/api/open/v1/kb/search`。

**规则**：

- 规则包配置：`rulePackId`、`windowModel`（如 `wgh-window-8`）、`windowId`、绑定的 `kbIds`（仅登记）、提示词版本、引用模式、判定次数。
- 判定输入由结构化特征生成，包含：转写文本、OCR 文本、场景标签、人物动作/表情摘要、视频主题（可选），并明确要求“从已绑定知识库检索适用规则”。
- 输入长度设上限（建议 ≤ 12000 字符），超出时按信息密度截断，优先保留转写原文与关键动作描述。
- 大模型输出必须包含 `ruleRefs`：`ruleId`、标题、严重度、条款原文摘录；无法引用时输出 `UNKNOWN`。
- 由于 OpenAI 兼容响应不直接返回检索分块与相似度，规则引用标记为 `MODEL_CITED`（模型引用），并保存原始响应供抽检。
- 判定结果与规则引用必须落库，作为报告证据与可追溯依据。
- 支持“两阶段引用”模式：第一阶段让窗口列出适用规则，第二阶段携带该规则列表做判定，以降低引用漂移；该模式在同一 `session_id` 内完成。
- 当模型标记 `UNKNOWN` 或引用为空时，视为“规则覆盖不足”，不得自动判通过。

**验收标准**：

1. 每次判定都能关联到窗口调用记录、原始响应与规则引用。
2. 规则更新后，新任务使用新窗口/新规则包版本；历史任务保留旧快照。
3. 检索/判定失败时任务失败并返回 `RAG_UNAVAILABLE`/`RAG_OUTPUT_INVALID`，不产生“自动通过”。
4. 提示词与输入构造可配置、可回放。

### 4.10 FR-09 违规判定

**描述**：将窗口特征输入绑定了规则知识库的判定窗口，由窗口检索规则并由大模型输出结构化违规结论。

**违规类目（首版）**：

| 类目 | 说明 | 典型示例 |
|------|------|----------|
| `ILLEGAL` | 违法违规 | 赌博、毒品、诈骗、违禁品 |
| `SEXUAL` | 色情低俗 | 裸露、性暗示、低俗表演 |
| `VIOLENCE` | 暴力血腥/危险行为 | 打斗、自残、危险挑战 |
| `HATE` | 仇恨歧视/人身攻击 | 地域歧视、辱骂、侮辱性称呼 |
| `MINOR` | 未成年人保护 | 未成年人不当行为、诱导消费 |
| `PRIVACY` | 隐私泄露 | 手机号、住址、身份证、二维码 |
| `FALSE_AD` | 虚假宣传 | 绝对化用语、虚假功效、伪造数据 |
| `MEDICAL_FINANCE` | 医疗/金融违规 | 违规诊疗建议、保本保收益承诺 |
| `COPYRIGHT` | 侵权/搬运 | 未授权影视片段、他人水印 |
| `TRAFFIC` | 站外导流 | 联系方式、引流话术、二维码 |
| `OTHER` | 其他 | 规则库中定义但未归入上述类目的问题 |

**判定规则**：

- 每条结论包含：类目、子类、严重度（`HIGH`/`MEDIUM`/`LOW`）、置信度（0–1）、起止时间、人物 ID（可空）、证据、规则引用、解释。
- 必须引用窗口知识库中的规则条款（`ruleRefs` 含条款原文摘录）；无可用规则时输出 `UNKNOWN`，不得编造条款。
- 只依据输入证据判断，不补充视频中不存在的事实。
- 输出严格遵循 JSON Schema；解析失败进入修复重试。
- 同一违规跨相邻窗口时合并，保留最早/最晚时间与全部证据。
- 人物无法归属时，结论挂在视频级，`personId=null`。
- P0 仅文本 + 结构化视觉特征，不向大模型传关键帧；视觉类违规由本地视觉模型先筛候选，结论需标注置信度与能力边界。

**处置策略（可配置，默认如下）**：

| 条件 | 处置建议 |
|------|----------|
| 存在 `HIGH` 且置信度 ≥ 0.70 且一致性 ≥ 2/3 | `REJECT` |
| 存在 `HIGH` 但置信度 0.50–0.70，或一致性 < 2/3 | `REVIEW` |
| 存在 `MEDIUM` 且置信度 ≥ 0.60 | `REVIEW` |
| 仅 `LOW` 或未命中 | `PASS`（附提示） |
| 规则覆盖不足、RAG/LLM 不可用、输出无法解析 | `REVIEW` |
| 质量等级为 `D`（按业务配置） | `REVIEW` 或提示人工 |

**判定预算与视觉弱信号**：

- 判定窗口按档位设上限：`fast` ≤15、`standard` ≤40、`deep` ≤80。先按“有语音、OCR 变化、人物变化、视觉弱信号”筛选，再按风险分排序；超出窗口预算属于档位设计，写入处理元数据 `windowBudget`，不是降级。
- `PERCEIVING` 输出视觉弱信号 `visualFlags[]`（`SKIN_EXPOSURE`、`RAPID_MOTION`、`WEAPON_LIKE`），含 `score` 与时间区间；仅作为 `signals.visualFlags` 输入判定，不单独构成结论，可将窗口提升为 `REVIEW` 候选。
- 单轮判定（`judgeRuns=1`）时 `agreement=null`，决策上限为 `REVIEW`，不得输出 `REJECT`。

**验收标准**：

1. 基准集高危召回 ≥ 90%，总体召回 ≥ 85%，误报 ≤ 15%（目标值）。
2. 每条结论都有规则引用与证据；无规则时标记 `UNKNOWN`。
3. 输出 100% 通过 Schema 校验。
4. 相邻窗口重复结论可正确合并，不产生大量碎片。
5. 人工抽检可依据报告独立复核。

### 4.11 FR-10 高质量评估

**描述**：从画面、音频、人物表现、语言表达、制作规范五个维度评分，输出人物级与视频级等级。

**评分维度（默认权重，可按规则包覆盖）**：

| 维度 | 权重 | 主要指标 |
|------|------|----------|
| 画面质量 `visual` | 20% | 清晰度、曝光、噪点、抖动、构图 |
| 音频质量 `audio` | 15% | 响度、噪声、削波、混响、语音占比 |
| 人物表现 `performance` | 25% | 面部可见度、看镜头比例、表情自然度、手势频率与多样性、姿态稳定、人物构图（人脸尺寸） |
| 语言表达 `expression` | 25% | 语速、停顿、口头禅、重复、词汇多样性、逻辑连贯、信息密度 |
| 制作规范 `production` | 15% | 字幕准确性、水印/Logo、剪辑节奏、画面冻结、字幕遮挡 |

**计算规则**：

- 每个指标归一化到 0–100，按维度加权得到维度分。
- 视频级人物表现/语言表达按人物出镜时长与说话时长加权汇总；画面/音频/制作取全局指标。
- 总分 = Σ(维度分 × 权重)，保留一位小数。
- 等级：`A ≥ 85`，`B 70–84.9`，`C 55–69.9`，`D < 55`。
- 每个维度必须给出可读的解释（命中哪些指标、扣分原因），不得只给分数。
- 无人物视频不生成人物级评分，视频级评分降权并标记。
- P0 采用规则化归一化 + 固定阈值，同时输出维度分与总分；P1 用 100–300 条人工评分校准权重与阈值，校准版本随规则包记录。
- 详细指标、归一化函数、阈值、聚合与校准方法见 [scoring-spec.md](scoring-spec.md)。

**验收标准**：

1. 评分公式与权重可配置、可复算。
2. 人物级评分可追溯到窗口级指标。
3. 评分与人工评分相关性达到目标（Spearman ≥ 0.7）。
4. 评分解释中的每个扣分项都能对应具体指标或证据。

### 4.12 FR-11 多轮一致性校准

**描述**：避免信任单次 LLM 打分，通过多次独立判定与投票提升稳定性，并显式报告一致性。

**规则**：

- 默认对每个判定请求执行 3 次独立调用（可配置 1–5 次），温度 0–0.2。
- 每次调用使用相同证据与规则快照，但可打乱证据顺序或使用不同提示词变体，降低位置偏差。
- 对每条候选结论按“类目 + 时间区间重叠”聚合投票：
  - 出现次数 ≥ 2/3 且严重度一致 → 采纳；
  - 仅 1 次出现 → 作为低置信候选，不单独触发 `REJECT`；
  - 严重度不一致 → 取中位数或最高严重度并标记分歧。
- 报告记录 `votes`、`agreement`、每次运行的模型与提示词版本。
- 一致性低于阈值（默认 < 2/3）时，处置建议至少为 `REVIEW`。
- `judgeRuns=1` 时 `agreement` 记为 `null`，决策上限为 `REVIEW`；只有 ≥2 轮判定才允许输出 `REJECT`。
- P1：支持跨模型多 Judge（不同供应商/模型），进一步降低单模型偏差。

**验收标准**：

1. 报告能看到每条结论的投票分布与一致性。
2. 多次运行结果可复现（固定输入、固定版本、温度 0 时差异可解释）。
3. 低一致性结论不会被自动判为通过。
4. 多轮调用成本纳入单任务预算。

### 4.13 FR-12 报告与证据包

**描述**：生成版本化 JSON 报告，包含视频、人物、违规、质量、证据、处理过程与版本信息。

**规则**：

- 报告必须通过 JSON Schema 校验；`schemaVersion` 独立演进。
- 每条违规证据包含：时间区间、转写片段、关键帧对象键、OCR 文本（如有）、规则引用。
- 关键帧保存在对象存储，按留存策略过期；报告只保存对象键，不保存长期 URL；展示证据时通过证据 URL 接口按需生成 15 分钟签名 URL（URL 不落库、不进入报告 payload）。
- 报告包含处理元数据：各阶段耗时/状态、模型版本、提示词版本、规则包版本、Token 用量、模板版本；失败任务不生成报告，错误码在任务查询中返回。
- 支持 `summary`：面向人的 3–5 条要点，不得引入报告之外的新事实。
- P0 输出 JSON；P1 用 Jinja2 + WeasyPrint 生成 HTML/PDF，模板版本写入 `processing.templateVersion`。

**验收标准**：

1. 报告可被下游系统稳定解析，字段缺失有明确默认值。
2. 证据链接在有效期内可访问。
3. 报告能独立回答“为什么得出这个结论”。
4. 同一任务重复获取报告内容一致（幂等）。

### 4.14 FR-13 任务管理与回调

**描述**：提供异步任务接口，支持进度、取消、重试、幂等与 Webhook。

**规则**：

- 创建任务支持 `multipart/form-data`（文件）与 `application/json`（URL/对象存储键）。
- 支持 `Idempotency-Key`，同一 Key 在 24 小时内返回同一任务。
- 任务进度按阶段返回百分比与当前阶段，不以虚假进度代替真实状态。
- 取消：排队中立即取消；执行中在安全检查点终止，保留已完成产物。
- 重试：失败任务可重试；默认从失败阶段继续，无法续跑时全量重跑。
- Webhook：事件 `task.completed`、`task.failed`、`task.partial`；签名头 `X-Signature`（HMAC-SHA256）、`X-Key-Id`、`X-Timestamp`；失败按指数退避重试 5 次；按 `eventId` 幂等。
- 回调地址必须为 HTTPS（开发环境可配置放行 HTTP）。
- 回调密钥按调用方/租户独立；轮换时新旧双密钥重叠 7 天；P0 可单密钥，但必须携带 `X-Key-Id`。

**验收标准**：

1. 重复提交不产生重复任务与重复计费。
2. 取消后不再产生新的模型调用。
3. Webhook 至少一次送达，接收方可按 `eventId` 去重。
4. 任务状态与阶段耗时可在查询接口中看到。

### 4.15 FR-14 规则包管理（P0 最小配置，管理界面 P1）

**描述**：登记规则包与 wgh-rag-system 资源的映射，支持版本与生效时间；P0 内置“通用社区”“电商广告”两个规则包。

**规则**：

- 规则包字段：`rulePackId`、名称、判定窗口 `windowModel`、`windowId`、绑定的 `kbIds`、提示词版本、引用模式、判定次数、阈值、生效时间、状态。
- P0 内置两个规则包：通用社区、电商广告，共用同一条分析管线；教育与医疗金融后续新增规则包。
- 创建任务时指定规则包；未指定使用默认规则包（通用社区）。
- 规则包版本只增不改；历史任务保留创建时的快照。
- 本系统不编辑规则内容，仅登记窗口映射、参数与配置快照；规则包管理界面 P1 提供。

**验收标准**：

1. 切换规则包后，新任务使用新知识库与参数。
2. 历史报告中的规则包版本不被覆盖。
3. 规则包停用后不能用于新任务，历史任务可查。

### 4.16 FR-15 留存、删除与查询导出（留存/删除 P0，查询导出 P1）

**描述**：提供数据生命周期管理、删除与审计；查询筛选与批量导出为 P1。

**规则**：

- 原始视频默认留存 7 天；关键帧默认 30 天；报告默认 180 天；均可配置。
- 提供删除接口，删除后不可恢复；删除操作记审计日志。
- P0 验收以留存清理、删除接口、审计为主。
- P1 提供列表筛选（时间、状态、处置建议、违规类目、严重度、规则包）与 JSON/JSONL 导出。
- 导出中的敏感信息按权限脱敏。

**验收标准**：

1. 过期数据被定时清理，且有清理日志。
2. 删除接口幂等，删除后查询返回不存在。
3. 导出文件可被下游批量导入（P1）。

### 4.17 FR-16 运行治理与成本统计（P0）

**描述**：提供日志、指标、追踪、成本与审计能力。

**规则**：

- 结构化日志包含 `traceId`、`taskId`、`stage`、`durationMs`、`errorCode`；不记录 API Key、完整个人信息。
- 指标：任务数、成功率、各阶段耗时、队列长度、RAG 调用延迟/错误率、LLM Token、单任务成本、失败错误码分布。
- 每个任务记录 Token 用量与估算成本；支持日/周汇总。
- 审计：任务创建、取消、重试、报告访问、规则包变更、数据删除。
- 告警：失败率、队列积压、RAG 错误率、成本超预算。

**验收标准**：

1. 任一失败任务可通过 `traceId` 定位到具体阶段与错误。
2. 成本可按任务、规则包、日期汇总。
3. 日志中不出现明文密钥与完整手机号/身份证号。

### 4.18 FR-17 能力预检与就绪判定（P0）

**描述**：启动与运行时就绪判定必须覆盖全部分析能力，禁止以“降级能力”启动。

**规则**：

- 启动时校验：`ffmpeg`、`ffprobe`、`faster-whisper`（默认 `small` 权重可加载；开启 `ASR_FALLBACK_ENABLED` 时按 `ASR_FALLBACK_MODELS` 顺序尝试）、PaddleOCR、OpenCV、MediaPipe、numpy、WeasyPrint、S3 客户端；`RAG_MODE=wgh` 时校验 `/v1/models` 含目标窗口。
- 深度预检实际实例化 ASR、OCR 并渲染一次 PDF；任一失败则不启动，日志列出缺失项。
- `/readyz` 返回 `checks`、`missing[]`、`details`；`missing` 非空时 HTTP 503；`/healthz` 仅用于进程存活。
- 测试环境可用 `SKIP_CAPABILITY_CHECK=1` 跳过，生产禁止。

**验收标准**：

1. 删除 ffmpeg 或 PaddleOCR 后进程启动失败，错误信息包含缺失项。
2. 运行中任一能力不可用，`/readyz` 在 1 个探测周期内变为 503 并列出缺失项。
3. 生产环境不存在“自动切换 CPU/备用引擎/跳过阶段”的隐式路径。

### 4.19 FR-18 直播拉流切片（P2-A）

**描述**：对 RTSP/HTTP(S) 直播源按固定时长切片，切片落对象存储后作为新视频复用现有分析管线。

**规则**：

- 直播源登记 `streamId`、`url`、`profile`、`rulePackId`、`segmentSeconds`（默认 30 秒，5–300 可配）。
- Scheduler 内 `StreamSupervisor` 顺序拉流切片；单片失败计入 `consecutiveFailures`，连续 3 次失败置 `ERROR` 并停止拉流。
- 成功切片写入 `streams/{streamId}/segments/{seq}.mp4`，创建 `sourceType=stream` 的视频资产与分析任务。
- `POST /api/v1/streams`、`GET /api/v1/streams/{id}`、`GET /api/v1/streams`、`POST /api/v1/streams/{id}/stop`。
- 直播切片不改变阶段语义：任一阶段失败即该切片任务 `FAILED`，不影响其他切片。

**验收标准**：

1. ACTIVE 流持续产出切片与任务，切片序号单调递增。
2. 连续失败达到阈值后状态为 `ERROR`，`lastError` 可查。
3. 切片任务与上传任务共用同一状态机、报告与回调契约。

---

## 5. 判定规则与知识库设计

### 5.1 规则分类

| 类型 | 内容 | 维护方 | 更新频率 |
|------|------|--------|----------|
| 法律法规 | 广告法、未成年人保护、网络安全等 | 法务/合规 | 低 |
| 平台政策 | 社区规范、电商规则、直播规范 | 平台运营 | 中 |
| 行业规范 | 医疗、金融、教育等特殊行业 | 行业专家 | 中 |
| 质量规范 | 画面、音频、表达、制作标准 | 内容运营 | 中 |
| 违禁词/黑名单 | 绝对化用语、辱骂词、敏感词 | 运营/算法 | 高 |
| 正反例 | 已判定案例、边界案例 | 审核团队 | 高 |

### 5.2 在 wgh-rag-system 中的组织方式

- P0 至少建立“视频审核-通用社区”“视频审核-电商广告”两个知识库；教育与医疗金融后续扩展。
- 每个规则文档带结构化元数据（写入文档标题/正文首段，便于检索与引用）：
  - `ruleId`：稳定唯一编号，如 `AD-ABS-001`。
  - `category` / `subCategory`：对应违规类目。
  - `severity`：默认严重度。
  - `platform` / `industry`：适用范围。
  - `version` / `effectiveAt`：版本与生效时间。
  - `examples`：正例、反例、边界例。
- 切分建议：一条规则一个语义块，避免一条规则被切散；违禁词表可单独成块。
- 文档命名包含规则编号与标题，便于引用展示。
- 规则变更通过知识库版本/文件版本管理，保留历史可追溯。

### 5.3 规则包与判定参数

> 检索条数（topK）、Rerank、混合检索、温度等参数由 wgh-rag-system 的聊天窗口配置决定，附件 SDK 不支持在请求中覆盖；本系统只登记窗口与规则包版本。

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `windowModel` | 必填 | 判定窗口，写法 `wgh-window-<windowId>`、纯数字 ID 或窗口名称 |
| `windowId` | 建议记录 | 窗口主键，用于审计与配置快照 |
| `kbIds` | 建议记录 | 窗口绑定的知识库 ID 列表，仅登记，运行时不直接调用 |
| `promptVersion` | 必填 | 本系统侧判定提示词模板版本 |
| `judgeRuns` | 3 | 独立判定次数（每次新建会话） |
| `agreementThreshold` | 0.67 | 低于该值转人工复核 |
| `highConfidenceThreshold` | 0.70 | 高危自动建议拦截阈值 |
| `citationMode` | `SINGLE_PASS` | `SINGLE_PASS` / `TWO_PHASE`（两阶段引用） |
| `maxInputChars` | 12000 | 单次判定输入上限，超出按优先级截断 |
| `timeoutSeconds` | 120 | 单次请求超时；SDK 默认 300 秒 |
| `stream` | `false` | 判定默认非流式，便于稳定解析 JSON |

### 5.4 判定输入构造与规则引用

由于检索发生在 wgh-rag-system 服务端，输入需要同时承担“提供证据”和“触发检索”两个作用。模板（示意）：

```text
【任务】
请从你已绑定的视频审核规则知识库中检索适用条款，并对以下视频片段做违规判定。

【视频片段】
时间：00:42–00:48
场景：室内口播，近景
人物动作：右手食指指向镜头，身体前倾
人物表情：兴奋，高唤醒
语音转写：这是全网最低价，今天不买就亏了
屏幕文字：全网最低价 / 限时秒杀

【检索线索】
绝对化用语、最低价、限时秒杀、价格承诺、虚假宣传

【输出要求】
严格输出 JSON；每条结论必须给出 ruleRefs（ruleId、标题、severity、条款原文摘录）；
没有适用规则时输出 UNKNOWN；不得编造规则或补充视频中不存在的事实。
```

构造原则：

- 原文优先，不做过度摘要；关键句、数字、承诺性表述必须保留。
- 结构化特征用于补充语义，不替代原文；单独列出“检索线索”提升召回。
- 多人物窗口分别构造输入，或合并后标注人物，避免张冠李戴。
- 输入与原始响应落库，支持回放与评估。
- 规则引用由模型输出，系统做格式与一致性校验；引用级别记为 `MODEL_CITED`。
- **两阶段引用模式**：第一阶段要求窗口“仅列出适用规则条款及原文摘录”，返回 `rules`；第二阶段在同一 `session_id` 下提交证据与 `rules`，要求只引用给定规则。该模式用于高风险或需要更强可追溯性的场景。
- 附件 SDK 未暴露检索分块与相似度，因此无法在本系统侧独立核验“模型是否真的检索到了该条款”；需通过两阶段引用、原文摘录校验与人工抽检验证。

### 5.5 判定提示词契约

**系统提示词（配置在聊天窗口）**应明确：

1. 角色：视频内容合规与质量判定助手，可使用已绑定知识库中的规则。
2. 只依据输入的证据与知识库规则判断，不补充外部事实。
3. 必须引用 `ruleId` 与条款原文摘录；无适用规则时输出 `UNKNOWN`。
4. 输出严格 JSON，不输出 Markdown、解释性前后缀。
5. 对不确定内容降低置信度，不得猜测人物身份、动机、未出现的言行。
6. 不进行人格评价、不输出与规则无关的主观判断。
7. 温度、最大历史消息数等由窗口配置控制；建议温度 0–0.2，避免多次判定漂移。

**用户输入（单阶段，每次判定）**建议为 JSON：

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
  "citationMode": "SINGLE_PASS"
}
```

**输出 JSON（单窗口）**：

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
        "segmentRef": "seg_0007",
        "tsMs": 42000
      },
      "explanation": "使用绝对化用语“全网最低价”，且无证明材料。"
    }
  ],
  "noFindingReason": null
}
```

约束：

- `findings` 为空时 `noFindingReason` 必填；有结论时必须至少有一个 `ruleRefs`。
- `ruleRefs` 必须来自窗口知识库；`quote` 必须为条款原文摘录，不得转述或编造。
- 时间必须落在窗口内；人物 ID 必须来自输入。
- 解析失败进入修复重试（最多 2 次）；仍失败则标记 `JUDGE_OUTPUT_INVALID` 并转复核。
- 两阶段模式下，第二阶段的 `ruleRefs.ruleId` 必须属于第一阶段返回的 `rules`。
- 模型不输出对象键；系统按 `segmentRef` + `tsMs` 从原片截取证据帧，回填对象键并写入报告 `evidence.keyframes`。

### 5.6 一致性校准与评估

- 每个窗口独立判定 3 次；每次调用**不传 `session_id`**，由服务端新建会话，避免上下文污染。
- 两阶段模式在同一次运行内复用第一阶段的 `session_id`，不同运行之间不复用。
- 统计 `agreement = 采纳次数 / 有效运行次数`。
- 低一致性、低置信、规则覆盖不足均转 `REVIEW`。
- 保存每次运行的原始响应、`wgh_session_id`、窗口模型名与耗时，支持复现与抽检。
- 建立固定评测集（≥ 300 条，覆盖两个规则包、各违规类目与边界案例），每次规则/窗口配置/提示词变更后回归。
- 评估指标：召回、误报、F1、严重度准确率、一致性、平均时延、估算 Token。
- 附件 SDK 返回的 `usage` 为本地估算值，不用于精确计费；成本统计需标明“估算”。
- 不以单次 LLM 分数作为质量结论；质量评分中的 LLM 主观项必须与客观指标分离展示。

### 5.7 规则更新与责任边界

- 规则更新由业务/法务在 RAG 知识库完成；判定窗口的系统提示词、温度、知识库绑定由 **RAG 管理员**维护，本系统只登记配置快照。
- 若规则变更影响判定，应同步更新规则包版本或切换窗口，并记录变更说明；窗口变更需通知本系统跑回归评测。
- 本系统按任务创建时间快照规则包版本；由于 `/v1/models` 不返回窗口详细配置，需在规则包中人工登记窗口 ID、绑定的知识库、模型名、提示词版本与温度等配置快照。
- 规则更新后可选“回溯复判”，生成对比报告，不覆盖原报告。
- API Key 轮换、窗口停用/重建、知识库重新绑定均视为配置变更，需更新规则包并回归评测集。
- AI 结论是辅助依据；最终违规认定、处罚与申诉由业务与人工负责。
- 报告中固定输出免责声明：`AI 辅助分析结果，不构成最终法律或平台处置结论。`

---

## 6. 输出数据需求

### 6.1 枚举定义

| 字段 | 取值 |
|------|------|
| `decision.result` | `PASS` / `REVIEW` / `REJECT` |
| `violation.severity` | `HIGH` / `MEDIUM` / `LOW` |
| `quality.grade` | `A` / `B` / `C` / `D` |
| `task.status` | `CREATED` / `QUEUED` / `INGESTING` / `PREPROCESSING` / `TRANSCRIBING` / `PERCEIVING` / `RETRIEVING_RULES` / `JUDGING` / `AGGREGATING` / `COMPLETED` / `FAILED` / `CANCELLED` |
| `stage.status` | `PENDING` / `RUNNING` / `SUCCESS` / `FAILED` / `SKIPPED` |

### 6.2 报告 JSON 示例

```json
{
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
      "00:42–00:45 转写与屏幕文字均命中“绝对化用语”规则",
      "人物 p_1 为主要出镜人物，语言表达评分偏低"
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
    "stages": [
      {"name": "INGESTING", "status": "SUCCESS", "durationMs": 3200},
      {"name": "PREPROCESSING", "status": "SUCCESS", "durationMs": 18000},
      {"name": "TRANSCRIBING", "status": "SUCCESS", "durationMs": 42000},
      {"name": "PERCEIVING", "status": "SUCCESS", "durationMs": 88000},
      {"name": "RETRIEVING_RULES", "status": "SUCCESS", "durationMs": 1600},
      {"name": "JUDGING", "status": "SUCCESS", "durationMs": 59000},
      {"name": "AGGREGATING", "status": "SUCCESS", "durationMs": 3200}
    ],
    "modelVersions": {
      "asr": "faster-whisper-small",
      "vision": "mediapipe+opencv",
      "llm": "wgh-window-8",
      "windowConfig": "wgh-window-8@2026-11-20",
      "prompt": "video-judge-v1.2"
    },
    "tokenUsage": {"prompt": 18200, "completion": 2100, "estimated": true},
    "templateVersion": "p1-html-v1"
  },
  "disclaimer": "AI 辅助分析结果，不构成最终法律或平台处置结论。"
}
```

### 6.3 字段说明

| 字段 | 必填 | 说明 |
|------|------|------|
| `schemaVersion` | 是 | 报告结构版本，按需演进 |
| `taskId` / `video.videoId` | 是 | 任务与视频标识 |
| `rulePack` | 是 | 规则包、窗口配置与规则引用快照 |
| `decision` | 是 | 视频级处置建议与摘要 |
| `violations[]` | 是 | 可为空数组 |
| `persons[]` | 否 | 无人物时为空数组并标记原因 |
| `quality` | 是 | 视频级评分；无人物时仍可计算画面/音频/制作 |
| `processing` | 是 | 阶段、耗时、版本、Token |
| `disclaimer` | 是 | 免责声明 |

补充口径：

- `decision.confidence` 取触发决策的结论置信度最大值；`decision.agreement` 取该结论的 `agreement`，单轮判定为 `null`。
- `decision.riskLevel`：存在 `HIGH` → `HIGH`；否则存在 `MEDIUM` → `MEDIUM`；仅 `LOW` → `LOW`；无结论 → `NONE`。
- `violations[].votes`：按轮次顺序的采纳标记（1=采纳，0=未采纳），长度等于有效轮次数；单轮判定为 `[]`。

> 本 Schema 为系统内部基线；若下游已有契约，在接口层增加适配，不改变内部模型与 `schemaVersion` 演进策略。

### 6.4 评分公式

```text
dimensionScore = Σ(indicatorScore_i × indicatorWeight_i)
overallScore   = Σ(dimensionScore_d × dimensionWeight_d) / Σ(dimensionWeight_d)  # 仅可用维度
grade          = A(≥85) / B(70–84.9) / C(55–69.9) / D(<55)
```

- 指标权重与维度权重均放在规则包配置中，报告记录实际使用的权重版本。
- 人物级评分的“人物表现”“语言表达”按该人物的出镜/说话时长计算；视频级按人物加权汇总。
- 缺失指标不按 0 分处理，改为其余指标重新归一化，并记录 `missingIndicators`。
- P0 采用规则化归一化 + 固定阈值，同时输出维度分与总分；P1 积累 100–300 条人工评分后校准权重与阈值，校准版本写入报告。
- 详细指标、归一化函数与阈值见 [scoring-spec.md](scoring-spec.md)。

---

## 7. 非功能需求

| 编号 | 类别 | 要求 |
|------|------|------|
| NFR-01 | 性能 | 5 分钟 1080p 标准档 P95 ≤ 6 分钟；`fast` 档 ≤ 3 分钟；`deep` 档按需 |
| NFR-02 | 吞吐与扩展 | 容量基线日 1000 条、峰值 20 并发；Worker 无状态横向扩展；队列积压可观测；单节点故障不影响已入队任务 |
| NFR-03 | 可靠性 | 任务至少一次执行，业务结果幂等；阶段失败可重试；服务重启后可恢复队列任务 |
| NFR-04 | 可用性 | 核心 API 99.5%；RAG 不可用时任务失败并告警，绝不产生错误通过或部分报告 |
| NFR-05 | 安全 | 全链路 TLS；API Key/Token 放密钥管理；上传文件类型与内容校验；URL 拉取防 SSRF；ffmpeg 子进程隔离与超时 |
| NFR-06 | 隐私 | 不做人脸身份识别、人脸聚类与跨视频人物关联；不存储生物特征模板；原始视频与关键帧按留存策略删除；日志脱敏 |
| NFR-07 | 合规 | 记录模型、提示词、规则包版本；报告带免责声明；支持审计与删除 |
| NFR-08 | 可观测 | 结构化日志、指标、追踪；按 `traceId`/`taskId` 定位；关键指标告警 |
| NFR-09 | 可维护 | 模型/ASR/RAG 客户端均为适配器；配置外置；报告 Schema 版本化 |
| NFR-10 | 成本 | 内部按估算 Token + 算力核算，单任务预算告警并暂停新任务（不降低判定强度）；SDK `usage` 不作账单；对外可按分钟/任务报价；成本可按任务/规则包/日期统计 |
| NFR-11 | 兼容性 | 输入主流容器与编码；输出 JSON 向后兼容，新增字段不破坏旧消费者 |
| NFR-12 | 数据一致性 | 报告、证据、规则快照、模型运行记录在同一事务边界内可关联；删除有级联策略 |

### 7.1 分析档位

| 档位 | 抽帧 | 分辨率 | 特征 | LLM 判定 | 适用 |
|------|------|--------|------|----------|------|
| `fast` | 0.5 fps | 480p | ASR + 人脸/人物 + 基础质量 | 单次 | 大批量初筛 |
| `standard` | 1 fps | 720p | 全量基础特征 + 表情/手势 | 3 次 | 默认 |
| `deep` | 2–5 fps | 原始 | 全量特征 + 细粒度动作 + 两阶段引用 | 3–5 次 | 高风险复核 |

> `fast` 档为单轮判定：`agreement` 为 `null`，决策上限 `REVIEW`，不得输出 `REJECT`。

### 7.2 数据留存默认策略

| 数据 | 默认留存 | 说明 |
|------|----------|------|
| 原始视频 | 7 天 | 可配置；删除后不可恢复 |
| 关键帧/证据图 | 30 天 | 与报告解耦，可单独续期 |
| 分析报告 | 180 天 | 结构化 JSON |
| 模型运行原始输出 | 30 天 | 用于排查与评估，含敏感信息时脱敏 |
| 审计日志 | 365 天 | 不随业务数据删除 |

> 留存周期均可配置；P0 必须提供删除接口、定时过期清理与审计日志。

---

## 8. 系统集成需求

### 8.1 与 wgh-rag-system 的集成（以附件 SDK 为准）

**接入依据**：

- 附件 `README.md`：wgh-rag Python SDK（OpenAI 兼容），说明鉴权、模型映射、会话、错误结构与限制。
- 附件 `wgh_rag_client.py`：仅依赖 Python 标准库的最小客户端，提供 `WghRagClient`、`WghRagError`、`client.chat.create()`、`client.models.list()`。

**接入原则**：

1. 只使用 OpenAI 兼容入口 `/v1`，即 `POST /v1/chat/completions` 与 `GET /v1/models`。
2. 不直接调用 `/api/open/v1/kb/search`、`/api/open/v1/chat/stream`、`/api/open/v1/usage` 等内部开放 API；附件 SDK 未提供这些能力。
3. 规则知识库通过“聊天窗口绑定知识库”生效：调用窗口即由 wgh-rag-system 在服务端完成检索，本系统不直接读取向量库。
4. 判定所需参数（温度、知识库、Rerank、混合检索、最大历史等）全部在窗口配置中维护，客户端不覆盖。

#### 8.1.1 能力映射

| 需求 | 附件能力 | 说明 |
|------|----------|------|
| 规则知识库检索 | 聊天窗口绑定知识库 | 窗口创建时选择知识库；调用 `chat/completions` 时服务端自动检索 |
| 大模型判定 | `POST /v1/chat/completions` | 非流式或流式（SSE） |
| 可用窗口发现 | `GET /v1/models` | 每个“模型”= 一个已启用的聊天窗口，ID 形如 `wgh-window-<id>` |
| 多轮上下文 | `session_id` / `wgh_session_id` | 服务端维护上下文，不重放 `messages` 历史 |
| 用量 | 响应中的 `usage` | 本地估算值，不是真实 Token 计数 |
| 规则原文/相似度 | 不直接暴露 | 由模型在 JSON 中引用，标记 `MODEL_CITED` |
| 多模态图片 | 附件未声明 | 首期不依赖；证据帧仅作为报告证据 |
| 采样参数 | 不支持客户端覆盖 | `temperature` / `top_p` / `max_tokens` 由窗口配置决定 |
| 工具调用 | 不支持透传 | 由窗口配置的 Agent/工具决定 |

#### 8.1.2 鉴权与 scope

- API Key 在 wgh-rag 管理端「开放 API」创建，形如 `wgh_sk_...`。
- SDK 使用请求头 `Authorization: Bearer <API Key>`；服务端也兼容 `X-API-Key`。
- 所需 scope：

| scope | 用途 |
|-------|------|
| `chat:write` | 调用 `/v1/chat/completions` 做判定 |
| `model:read` | 调用 `/v1/models` 校验可用窗口 |

> 附件 SDK 未封装知识库检索与用量接口，因此不需要 `kb:read`、`usage:read`。

#### 8.1.3 配置项

| 环境变量 | 示例 | 说明 |
|----------|------|------|
| `WGH_RAG_BASE_URL` | `http://127.0.0.1:8080/v1` | **必须包含 `/v1`**；不要填 `/api/open/v1` |
| `WGH_RAG_API_KEY` | `wgh_sk_xxx` | 存入密钥管理，不写日志 |
| `WGH_RAG_JUDGE_MODEL` | `wgh-window-8` | 也支持纯数字 `8` 或窗口名称 |
| `WGH_RAG_TIMEOUT_SECONDS` | `120` | SDK 默认 300 秒；按窗口响应时延调整 |
| `WGH_RAG_STREAM` | `false` | 判定默认非流式，便于解析 JSON |
| `WGH_RAG_JUDGE_RUNS` | `3` | 每窗口独立判定次数 |
| `WGH_RAG_CITATION_MODE` | `SINGLE_PASS` | `SINGLE_PASS` / `TWO_PHASE` |
| `WGH_RAG_MAX_INPUT_CHARS` | `12000` | 单次输入上限 |
| `WGH_RAG_MAX_CONCURRENCY` | `4` | 单实例对 RAG 的并发上限 |
| `WGH_RAG_MODEL_CHECK` | `true` | 启动/定时校验窗口是否存在且启用 |

#### 8.1.4 SDK 引入与调用示例

将附件 `wgh_rag_client.py` 原样引入项目（建议路径 `app/integrations/wgh_rag/wgh_rag_client.py`，保留文件头说明），不修改协议行为。

```python
from app.integrations.wgh_rag.wgh_rag_client import WghRagClient, WghRagError

client = WghRagClient(
    api_key=settings.wgh_rag_api_key,
    base_url=settings.wgh_rag_base_url,  # 例如 http://127.0.0.1:8080/v1
    timeout=settings.wgh_rag_timeout_seconds,
)

# 1) 校验可用窗口（需 model:read）
models = client.models.list()

# 2) 单次判定（非流式）
resp = client.chat.create(
    model=settings.wgh_rag_judge_model,  # 例如 wgh-window-8
    messages=[{"role": "user", "content": prompt}],
    stream=False,
)
content = resp["choices"][0]["message"]["content"]
session_id = resp.get("wgh_session_id")  # 两阶段模式复用；单次判定不保存
```

```python
# 3) 流式判定（可选，默认不用于 JSON 判定）
for chunk in client.chat.create(
    model=settings.wgh_rag_judge_model,
    messages=[{"role": "user", "content": prompt}],
    stream=True,
):
    delta = chunk["choices"][0]["delta"].get("content")
    if delta:
        buffer.append(delta)
```

```python
# 4) 两阶段引用：第一阶段列规则，第二阶段在同一会话内判定
phase1 = client.chat.create(
    model=settings.wgh_rag_judge_model,
    messages=[{"role": "user", "content": rule_prompt}],
    stream=False,
)
rules = phase1["choices"][0]["message"]["content"]
sid = phase1.get("wgh_session_id")

phase2 = client.chat.create(
    model=settings.wgh_rag_judge_model,
    messages=[{"role": "user", "content": judge_prompt_with_rules(rules)}],
    stream=False,
    session_id=sid,
)
```

**注意事项**：

- 不要在请求中传 `temperature` / `top_p` / `max_tokens` 期待覆盖窗口配置；服务端会以窗口配置为准。
- 服务端不会重放 `messages` 中的历史；每次调用需把本次判定所需证据放在当前消息中。
- 每次独立判定（投票的一票）**不传 `session_id`**，避免上下文污染；两阶段模式仅在同一票内复用。
- 客户端主动断开不会立即取消服务端生成，可能仍产生用量；不要设置过短的超时。
- `usage` 为估算值，仅用于成本趋势，不作为精确计费依据。

#### 8.1.5 单窗口判定时序

```mermaid
sequenceDiagram
  participant V as 视频分析系统
  participant R as wgh-rag-system
  participant K as 规则知识库
  participant L as 大模型

  V->>V: 构造窗口证据 + 检索线索
  V->>R: POST /v1/chat/completions<br/>model=wgh-window-8, stream=false
  R->>K: 按窗口绑定知识库检索
  K-->>R: 规则分块
  R->>L: 证据 + 规则 + 窗口提示词
  L-->>R: JSON 判定结果
  R-->>V: choices[0].message.content<br/>+ wgh_session_id
  V->>V: 解析 / Schema 校验 / 多轮投票
```

#### 8.1.6 会话、并发与流式策略

- 判定以“窗口 × 人物”为单位，单个视频可能有多个窗口；建议并发调用，但在本系统侧设置信号量（默认 4）与队列，避免触发 429。
- 不同视频、不同窗口、不同投票轮次之间**不复用会话**。
- 两阶段引用模式下，第一阶段与第二阶段复用同一 `session_id`；第二阶段完成后丢弃。
- 默认非流式；仅当单次输出较长或需要进度展示时使用流式。流式分片按 `choices[0].delta.content` 拼接，不能假设一次返回完整 JSON。
- 对 429 使用指数退避 + 抖动；退避期间不占用 Worker 并发槽。
- 长视频按窗口并行；聚合阶段按时间顺序重排，避免并发导致证据乱序。

#### 8.1.7 错误处理与失败语义

`WghRagError` 包含 `status`、`type`、`code`、`message`。映射如下：

| HTTP / type / code | 含义 | 处理 |
|--------------------|------|------|
| 400 / `invalid_request_error` / `invalid_request` | 请求不合法或窗口停用 | 不重试；任务 `FAILED`（`RAG_UNAVAILABLE`）并告警配置问题 |
| 401 / `authentication_error` / `invalid_api_key` | Key 无效 | 不重试；任务 `FAILED` 并告警 |
| 403 / `permission_error` / `insufficient_permissions` | scope 不足 | 不重试；任务 `FAILED` 并告警 |
| 404 / `invalid_request_error` / `model_not_found` | 窗口不存在或名称错误 | 不重试；任务 `FAILED` 并告警 |
| 429 / `rate_limit_error` / `insufficient_quota` | 限流或配额不足 | 退避重试 3 次；仍失败 → 任务 `FAILED`（`RAG_UNAVAILABLE`），暂停新任务并告警 |
| 500 / `api_error` / `internal_error` | 服务内部错误 | 重试 3 次；仍失败 → 任务 `FAILED` |
| 502/504 / `api_error` / `upstream_error` / `timeout` | 上游模型或超时 | 重试 3 次；仍失败 → 任务 `FAILED` |
| 0 / `connection_error` / `unreachable` | 网络不可达 | 重试 3 次；仍失败 → 任务 `FAILED` |
| JSON 解析 / Schema 校验失败 | 输出不可用 | 修复重试 2 次；仍失败 → 任务 `FAILED`（`RAG_OUTPUT_INVALID`） |

**硬性规则**：任何 RAG/LLM 异常都不得自动输出 `PASS`；判定能力不可用时任务失败，不生成报告，也不存在 `degradations` 字段。

#### 8.1.8 规则引用的可验证性

- OpenAI 兼容响应只返回模型生成内容与会话 ID，不返回检索分块、相似度或来源列表。
- 因此 `ruleRefs` 属于**模型自述引用**，报告中标记 `verification=MODEL_CITED`，并注明“未独立核验检索分块”。
- 提升可信度的手段：
  1. 强制输出 `ruleId`、标题与**条款原文摘录**，禁止只给编号。
  2. 使用 `TWO_PHASE` 模式：先列规则，再限定规则做判定。
  3. 保存完整输入、原始响应、窗口模型名、`wgh_session_id` 与时间戳。
  4. 对高风险结论做人工抽检；抽检结果进入评测集。
- 若业务要求“规则引用必须可独立核验”，需在 P1 推动 wgh-rag-system 暴露检索分块与分数；该能力不在附件 SDK 范围内，不作为 P0 依赖。
- 不采用“本地镜像规则库”做引用校验，避免与 RAG 知识库版本不一致。

#### 8.1.9 前置配置清单

1. 在 wgh-rag 管理端创建规则知识库，上传规则文档并完成向量化。
2. 创建“视频判定窗口”：
   - 选择 LLM；
   - 绑定上述知识库；
   - 配置系统提示词（角色、JSON 输出、必须引用规则、无规则输出 `UNKNOWN`）；
   - 温度设为 0–0.2；
   - 最大历史消息数设为 0 或较小值（判定为单轮，避免历史干扰）；
   - 启用窗口，记录窗口 ID/名称。
3. 创建 API Key，授予 `chat:write`、`model:read`。
4. 配置本系统环境变量（见 8.1.3）。
5. 冒烟验证：
   - `client.models.list()` 能看到目标窗口；
   - `client.chat.create()` 返回可解析 JSON；
   - 错误 Key/错误窗口能返回预期错误码。
6. 在规则包中登记窗口 ID、绑定知识库、模型名、提示词版本、温度等配置快照。
7. mock 客户端仅用于单元测试；联调与验收必须使用真实窗口，缺失即启动/阶段失败。
8. 窗口由 RAG 管理员维护；窗口变更需通知本系统更新规则包版本并跑回归。
9. 压测 429 与超时场景，确认退避后仍失败时任务进入 `FAILED` 而非产出部分报告。

#### 8.1.10 与旧版开放 API 的关系

本文早期版本曾考虑 `/api/open/v1/kb/search` + `/api/open/v1/chat/stream` 的直连方案。按本轮要求，**接入以附件 SDK 为准**，上述接口不作为基线：

- 规则检索由窗口绑定知识库自动完成；
- 判定统一走 `/v1/chat/completions`；
- 如后续需要独立核验规则引用或精确用量，可增加可选适配器，但不影响 P0 实现。

### 8.2 本系统对外接口（北向）

| 方法与路径 | 说明 |
|------------|------|
| `POST /api/v1/tasks` | 创建分析任务（文件或 URL），支持 `Idempotency-Key` |
| `GET /api/v1/tasks/{taskId}` | 查询状态、阶段、进度、错误 |
| `GET /api/v1/tasks` | 任务列表与筛选（P1） |
| `GET /api/v1/tasks/{taskId}/report` | 获取 JSON 报告 |
| `POST /api/v1/evidence/url` | 批量刷新证据签名 URL |
| `POST /api/v1/tasks/{taskId}/cancel` | 取消任务 |
| `POST /api/v1/tasks/{taskId}/retry` | 重试失败任务 |
| `GET /api/v1/videos/{videoId}/reports` | 查询同一视频的历史报告 |
| `DELETE /api/v1/videos/{videoId}` | 删除视频与关联数据（按权限） |
| `GET /api/v1/rule-packs` | 规则包列表（P1） |
| `POST /api/v1/rule-packs` | 登记规则包映射（P1） |
| `POST /api/v1/streams` | 登记直播拉流并开始切片（P2-A） |
| `GET /api/v1/streams` / `GET /api/v1/streams/{streamId}` | 直播源与切片状态（P2-A） |
| `POST /api/v1/streams/{streamId}/stop` | 停止直播拉流（P2-A） |
| `GET /healthz` / `GET /readyz` | 存活/就绪探针 |
| `GET /metrics` | Prometheus 指标 |

**鉴权**：北向使用独立 Bearer Token（按调用方发放），与 RAG API Key 分离；支持按 Token 限流与配额。

> 批量提交与任务列表为 P1；P0 只要求单条上传/URL 与单任务查询。

> 本系统报告 Schema 为内部基线；下游已有契约时在接口层加适配，不改变内部模型。

### 8.3 Webhook 契约

```json
{
  "eventId": "evt_01J...",
  "event": "task.completed",
  "taskId": "task_20261130_000001",
  "status": "COMPLETED",
  "decision": "REVIEW",
  "reportUrl": "https://api.example.com/api/v1/tasks/task_20261130_000001/report",
  "occurredAt": "2026-11-30T09:03:35+08:00"
}
```

- 请求头：`X-Signature: sha256=<hmac>`、`X-Key-Id`、`X-Timestamp`，签名内容为原始请求体。
- 接收方返回 2xx 视为成功；非 2xx 按 1s、5s、30s、2min、10min 退避重试。
- 接收方按 `eventId` 幂等；本系统保证至少一次送达。
- 回调密钥按调用方/租户独立；轮换时新旧双密钥重叠 7 天；P0 可单密钥，但协议头预留 `X-Key-Id`。
- Webhook 仅通知分析结果，不创建工单、不执行下架/处罚；处置动作留在业务侧。

---

## 9. 技术方案（仅 Python）

### 9.1 技术栈与框架（仅 Python）

**技术栈约束：本系统仅使用 Python 3.11 实现，禁止引入 Java/JVM/Spring，也不提供 Java 备选方案。**

理由：

- 视频/音频/AI 生态成熟：ffmpeg、OpenCV、MediaPipe、faster-whisper、PaddleOCR、PySceneDetect 均为 Python 优先。
- 与 RAG 系统通过 HTTP 调用 OpenAI 兼容接口，不依赖进程内跨语言调用。
- 异步任务、数据处理与模型适配迭代速度快。

**推荐技术栈**：

| 层 | 选型 |
|----|------|
| Web API | FastAPI + Pydantic + Uvicorn |
| 任务队列 | Dramatiq + Redis；周期任务独立 Scheduler 进程；保留 `TaskQueue` 抽象 |
| 数据库 | PostgreSQL 15；开发环境可用 SQLite |
| 对象存储 | 统一 ObjectStore 抽象：默认本地共享卷 + HMAC 短期签名下载；可选 S3 API（MinIO/OSS/S3）；私有访问、过期校验、前缀删除与留存清理语义一致 |
| 媒体处理 | ffmpeg / ffprobe |
| ASR | faster-whisper（本地）或云 ASR 适配器 |
| 视觉 | OpenCV、MediaPipe（人脸/姿态/手势）、可选人脸检测模型 |
| OCR | PaddleOCR 本地部署（CPU 基线、GPU 可选）；镜像体积敏感时 RapidOCR |
| GPU 调度 | 独立 GPU Worker 池 + 队列路由；一进程一 GPU；CPU 池兜底 |
| 报告模板 | P0 JSON；P1 Jinja2 + WeasyPrint，模板版本化 |
| 规则/LLM | wgh-rag-system OpenAI 兼容 `/v1`（附件 `WghRagClient`） |
| 可观测 | 结构化日志（JSON）、Prometheus 指标、OpenTelemetry 追踪（可选） |

**约束说明**：

- 外部 wgh-rag-system 只通过 HTTP 调用，不在本仓库引入任何 JVM 依赖、构建产物或非 Python 业务代码。
- 基础设施（PostgreSQL、Redis、对象存储）不属于业务代码语言；业务代码、脚本、测试与部署辅助工具均使用 Python。
- CI 只安装 Python 依赖；代码评审需拒绝 Java/JVM/Spring 相关依赖与文件。

### 9.2 模块划分

```text
api/            北向 REST、鉴权、限流、Webhook 管理
orchestrator/   任务状态机、阶段编排、重试、幂等、取消
media/          ffprobe/ffmpeg、转码、场景切分、抽帧、音频提取
perception/     ASR、人物检测跟踪、表情/手势/姿态、质量指标、OCR
knowledge/      规则包、判定输入构造、规则引用解析、窗口配置快照
judge/          LLM 调用、提示词、Schema 校验、多轮投票、决策
report/         聚合、评分、证据包、Schema、导出
integration/    WghRagClient、流式解析、回调、对象存储
storage/        数据库模型、仓储、迁移
observability/  日志、指标、追踪、成本
```

依赖方向：`api → orchestrator → (media/perception/knowledge/judge/report) → integration/storage`；领域模块不反向依赖 API。

### 9.3 可插拔适配器

| 接口 | 职责 | 首版实现 | 可替换 |
|------|------|----------|--------|
| `AsrProvider` | 音频转写、时间戳、置信度 | faster-whisper | 云 ASR |
| `VisionProvider` | 人物/人脸/表情/手势/姿态 | OpenCV + MediaPipe | 商用视觉 API |
| `QualityAnalyzer` | 画面/音频客观指标 | OpenCV + ffmpeg | 第三方质量 SDK |
| `OcrProvider` | 屏幕文字 | PaddleOCR（RapidOCR 备选） | 云 OCR |
| `RagClient` | OpenAI 兼容调用、会话、错误映射 | 附件 `WghRagClient` | 其他 OpenAI 兼容服务 |
| `LlmJudge` | 提示词、Schema 校验、多轮投票 | 基于 `RagClient` | 其他兼容模型 |
| `ObjectStore` | 视频、帧、报告 | 本地共享卷（默认）/ S3 API（MinIO/OSS） | 签名 URL、前缀删除、留存清理 |

所有适配器通过配置选择，输出统一内部 DTO；模型版本写入处理元数据。

### 9.4 部署形态

- 私有化部署；单机 Docker Compose：API、Worker、Scheduler、PostgreSQL、Redis（对象存储默认本地共享卷，可选 MinIO/S3）。
- 生产：API 与 Worker 分离部署；Worker 按 CPU/GPU 分组，独立 GPU Worker 池 + 队列路由，一进程一 GPU；对象存储独立；数据库主备。
- GPU 优先：ASR、视觉模型、OCR 默认使用 GPU（`ASR_DEVICE=auto` 等自动探测）；无 GPU 时以 CPU 执行，能力不减，仅性能下降。
- 启动预检强制全能力就绪；不提供“缺 GPU/缺引擎自动换备用实现”的降级路径。
- Scheduler 独立进程负责留存清理、回调重试、补偿扫描、周期任务与直播切片监督。
- 网络：仅 API 对外；数据库、Redis、对象存储不暴露公网；RAG 通过内网或受控出口访问。
- 证据访问使用 15 分钟 presigned URL；报告只存对象键，提供证据 URL 刷新接口。

### 9.5 性能与成本策略

- 分析分辨率上限 720p；证据截图从原片按时间点截取。
- 场景感知抽帧，静态画面降低抽帧率。
- 判定失败重试优先复用已落盘的模型运行结果，不重复调用 RAG。
- 判定按窗口执行；低风险窗口可降低 `judgeRuns`，但不得跳过规则检索与引用要求。
- Token 预算：单任务按估算 Token + 算力设上限，超出时告警并暂停新任务；不得以降低 `judgeRuns`/窗口数的降级方式继续；对外可按分钟/任务报价。
- 失败重试只重跑失败阶段，不重复 ASR/视觉推理（产物已落盘）。
- 批量任务按优先级排队，交互式任务优先。

### 9.6 技术可行性结论

- 视频解码、ASR、人脸/人体检测、表情/手势、质量指标均有成熟开源方案，P0 可落地。
- 可通过附件 SDK 以 OpenAI 协议调用绑定知识库的窗口，无需在 RAG 侧改代码。
- P0 为纯文本 + 结构化特征判定，对视觉类违规召回有上限，需本地视觉模型与人工复核兜底。
- 主要技术风险在“多人跟踪与人物归属”“LLM 判定稳定性”“规则引用不可独立核验”“规则覆盖度”，需通过置信度、两阶段引用、人工复核与评测集控制，而非追求全自动。
- 结论：技术可行，建议按 P0 → P1 分阶段落地，先保证可追溯与可复核，再提升自动化率。

---

## 10. 数据模型（逻辑）

| 表 | 关键字段 | 说明 |
|----|----------|------|
| `video_asset` | `id`、`tenant_id`、`sha256`、`source_type`、`source_uri`、`storage_key`、`duration_ms`、`width`、`height`、`fps`、`codec`、`has_audio`、`language`、`status`、`expires_at` | 视频资产与去重（租户内唯一） |
| `analysis_task` | `id`、`tenant_id`、`video_id`、`rule_pack_id`、`rule_pack_snapshot`、`profile`、`status`、`current_stage`、`resume_stage`、`progress`、`priority`、`idempotency_key`、`idempotency_request_hash`、`callback_url`、`cancel_requested`、`heartbeat_at`、`transcript_key`、`error_code`、`error_msg`、`started_at`、`finished_at`、`token_in`、`token_out`、`estimated_cost`、`trace_id` | 任务主表与运行快照 |
| `task_stage` | `id`、`task_id`、`stage`、`status`、`attempt`、`started_at`、`finished_at`、`error_code`、`error_msg` | 阶段执行记录 |
| `media_segment` | `id`、`task_id`、`seq`、`start_ms`、`end_ms`、`shot_id`、`keyframe_key`、`asr_text`、`ocr_text`、`metrics_json` | 场景/窗口与特征 |
| `person_track` | `id`、`task_id`、`person_key`、`start_ms`、`end_ms`、`screen_time_ms`、`screen_time_ratio`、`face_visibility_ratio`、`thumbnail_key`、`confidence` | 匿名人物轨迹 |
| `person_observation` | `id`、`task_id`、`person_id`、`segment_id`、`emotion_json`、`gesture_json`、`gaze_json`、`posture_json`、`confidence` | 窗口级人物特征 |
| `rule_pack` | `id`、`name`、`window_model`、`window_id`、`kb_ids`、`version`、`prompt_version`、`citation_mode`、`judge_runs`、`config_json`、`is_default`、`effective_at`、`status` | 规则包映射与窗口配置快照 |
| `rule_citation` | `id`、`task_id`、`segment_id`、`model_run_id`、`rule_id`、`title`、`severity`、`quote`、`verification`、`prompt_version` | 模型引用的规则条款 |
| `model_run` | `id`、`task_id`、`stage`、`provider`、`model`、`prompt_version`、`input_hash`、`output_json`、`latency_ms`、`tokens_in`、`tokens_out`、`status` | 模型调用记录 |
| `finding` | `id`、`task_id`、`person_id`、`category`、`sub_category`、`severity`、`confidence`、`agreement`、`start_ms`、`end_ms`、`evidence_json`、`rule_refs_json`、`explanation`、`decision`、`human_decision`、`human_reason`、`reviewed_at` | 违规结论与人工复核占位 |
| `quality_score` | `id`、`task_id`、`person_id`（可空）、`dimension`、`score`、`grade`、`detail_json` | 评分明细 |
| `report` | `id`、`task_id`、`schema_version`、`template_version`、`payload_json`、`summary`、`generated_at` | 最终报告 |
| `callback_delivery` | `id`、`task_id`、`event_id`、`url`、`status`、`attempts`、`last_error`、`next_retry_at` | 回调投递 |
| `webhook_key` | `id`、`tenant_id`、`key_id`、`secret_encrypted`、`status`、`overlap_until`、`created_at`、`retired_at` | 按租户回调密钥与轮换 |
| `audit_log` | `id`、`actor`、`action`、`resource`、`detail_json`、`created_at` | 审计 |
| `stream_source` | `id`、`tenant_id`、`url`、`profile`、`rule_pack_id`、`segment_seconds`、`status`、`consecutive_failures`、`last_error`、`created_at`、`stopped_at` | 直播源（P2-A） |
| `stream_segment` | `id`、`stream_id`、`seq`、`object_key`、`task_id`、`status`、`started_at`、`finished_at`、`error_msg`、`created_at` | 直播切片与分析任务映射（P2-A） |

约束：

- `video_asset` 在 `(tenant_id, sha256)` 上唯一，禁止跨租户复用视频，避免泄露其他租户的内容存在性。
- `analysis_task` 在 `(tenant_id, idempotency_key)` 上唯一；同一 Key 但 `idempotency_request_hash` 不同 → `409 IDEMPOTENCY_CONFLICT`。
- `analysis_task.rule_pack_snapshot` 保存任务创建时的窗口/权重/阈值快照，规则包后续变更不影响历史任务。
- `finding.person_id`、`quality_score.person_id` 存匿名 `person_key`（如 `p_1`），不存 `person_track.id`；API/DTO 统一暴露为 `personId`。
- `transcript_key` 指向 `tasks/{taskId}/transcript.json`，保存带时间戳的完整转写；`media_segment.asr_text` 仅存窗口文本。
- P0 预置两个规则包：通用社区（默认）、电商广告；两者共用同一分析管线。
- `finding` 与 `rule_citation` 通过 `rule_refs_json` 中的 `ruleId` 关联，删除任务时级联删除。
- 所有表带 `created_at`/`updated_at`；软删除仅用于可恢复数据，原始视频删除为物理删除。

---

## 11. 分期计划

### 11.1 P0：MVP（可演示、可复核）

**交付内容**：

- 视频上传/URL 接入、探测、去重、存储。
- 场景切分、抽帧、音频提取、ASR（faster-whisper `small` 默认，带时间戳；可选兜底链）。
- 人物检测与匿名跟踪（MediaPipe Pose）、出镜统计、面部可见度。
- 基础表情、手势、姿态、视线特征（MediaPipe FaceMesh/Pose）；OCR（PaddleOCR）作为判定输入。
- 画面/音频客观质量指标（OpenCV + numpy）。
- 两个内置规则包：通用社区、电商广告，共用一条分析管线。
- 通过附件 SDK 调用绑定规则知识库的判定窗口（OpenAI 兼容 `/v1/chat/completions`）+ 3 轮一致性投票。
- 人物级/视频级五维评分与等级（同时输出维度分与总分）。
- JSON 报告、HTML/PDF 报告、证据帧、规则引用、处理元数据。
- 任务 API、进度、取消、重试、幂等；启动全能力预检。
- 留存策略、删除接口、审计、指标与成本统计（估算口径）。

**退出标准**：

1. 100 条真实视频端到端跑通（通用社区、电商广告两个规则包均覆盖），成功率 ≥ 98%。
2. 报告 100% 通过 Schema 校验；每条违规有证据与规则引用。
3. 基准集高危召回 ≥ 90%、误报 ≤ 15%（首版基线；纯文本判定的视觉类召回上限需在报告中标注）。
4. RAG 故障时任务明确 `FAILED` 并返回 `RAG_UNAVAILABLE`，无错误 `PASS`，不产出部分报告。
5. 留存清理、删除接口与审计可验证。

### 11.2 P1：增强与运营化

- 说话人分离与人物-语音关联。
- OCR、二维码/联系方式/水印检测。
- 细粒度手势与多人交互分析。
- Webhook、批量提交、JSONL 导出、Jinja2 + WeasyPrint HTML/PDF 报告。
- 规则包管理界面、回溯复判、规则覆盖度报告。
- 跨模型多 Judge、提示词 A/B、评测集回归。
- 查询筛选、看板、告警。
- 人工复核反馈接口（P0 仅保留字段）。

**退出标准**：

1. 批量 1000 条任务稳定运行，Webhook 送达率 ≥ 99%。
2. 规则更新后回溯复判可生成对比报告。
3. 多 Judge 一致性提升，低一致性比例可量化下降。

### 11.3 P2：进阶能力

- 直播/实时流分析（P2-A 已实现：RTSP/HTTP 拉流 → 定长切片 → 复用现有管线）。
- 模型训练/评测平台（P2-B，待确认）。
- 主动学习：人工复核结果回流评测集与规则优化。
- 多租户、配额、细粒度权限。
- 边缘/私有化部署优化与 GPU 资源调度。

---

## 12. 验收标准

### 12.1 功能验收

| 编号 | 验收项 | 通过标准 |
|------|--------|----------|
| AC-01 | 视频接入 | 上传/URL 可用（批量 P1）；非法输入有明确错误 |
| AC-02 | 去重与幂等 | 重复文件/重复请求不重复分析、不重复计费 |
| AC-03 | 分析完整性 | P0 阶段全部执行，失败阶段有记录 |
| AC-04 | 人物分析 | 匿名轨迹、出镜时长、面部可见度、表情/手势汇总可用 |
| AC-05 | 规则引用 | 每次判定有窗口调用记录与规则引用；无规则可识别 |
| AC-06 | 违规判定 | 类目/严重度/置信度/时间/证据齐全；无规则不编造 |
| AC-07 | 一致性 | 记录投票与一致性；低一致性转复核 |
| AC-08 | 质量评分 | 五维分数、总分/等级、解释可复算；权重版本可追溯 |
| AC-09 | 报告 | Schema 校验通过；证据链接有效；版本信息完整 |
| AC-10 | 任务与回调 | 进度、取消、重试、Webhook 签名与幂等可用 |
| AC-11 | 失败语义 | 能力缺失或处理失败时任务 `FAILED` 且错误码明确，不产生错误通过或部分报告 |
| AC-12 | 留存与删除 | 过期清理与删除接口生效，审计可查 |

### 12.2 质量验收

- 评测集：≥ 300 条视频，覆盖通用社区与电商广告两个规则包、11 类违规（含 OTHER）、A/B/C/D 四个质量等级、单人/多人、清晰/模糊、有无音轨。
- 标注：双人独立标注 + 第三人仲裁；记录标注一致性。
- 指标：高危召回、总体召回、误报率、严重度准确率、质量分相关性、判定一致性。
- 报告：按类目、规则包与素材类型分层输出指标，不仅给总体值。
- P0 纯文本判定下，视觉类违规（裸露、暴力、危险动作）需单列召回与上限说明；质量评分需用 100–300 条人工评分校准权重。

### 12.3 性能与安全验收

- 5 分钟 1080p 标准档 P95 ≤ 6 分钟；`fast` 档 ≤ 3 分钟。
- 容量基线：日 1000 条、峰值 20 并发；20 并发任务下无任务丢失，队列与资源指标可观测。
- API Key 不出现在日志、报告、错误信息中。
- 内网 URL、超大文件、伪造 MIME 被拒绝。
- 删除后原始视频不可下载，关联关键帧按策略清理。

---

## 13. 风险与对策

| 风险 | 影响 | 概率 | 对策 |
|------|------|------|------|
| ASR 对方言/口音/背景音乐识别差 | 违规漏判、误判 | 中 | 热词表、VAD、低置信标记、关键片段二次识别、人工复核 |
| 多人跟踪串人/碎片化 | 人物级结论错误 | 中 | 外观+时空约束、轨迹置信度、短轨迹丢弃、人物归属不确定时挂视频级 |
| LLM 幻觉或编造规则 | 结论不可信 | 中 | 强制引用知识库条款与原文摘录、两阶段引用、无规则输出 `UNKNOWN`、多轮投票、评测集回归 |
| LLM 判定不稳定 | 同一视频结论漂移 | 高 | 窗口温度 0–0.2、3 轮投票、一致性阈值、固定窗口/提示词版本 |
| 规则覆盖不足或冲突 | 无法判定 | 中 | 规则元数据、覆盖度检查、冲突检测、低覆盖转复核、规则评测 |
| RAG 服务不可用/限流 | 任务失败或延迟 | 中 | 超时、指数退避、熔断、失败告警、配额与 429 告警 |
| 成本超预期 | 无法规模化 | 中 | 分级档位、抽帧、缓存、Token 预算、按需深度分析 |
| 隐私与合规风险 | 法律与声誉风险 | 低-中 | 不做身份识别、最小化采集、留存与删除、脱敏、授权与审计 |
| 视频编码/容器兼容问题 | 分析失败 | 中 | 转码兜底、明确错误码、兼容性测试集 |
| 附件 SDK 未声明多模态能力 | 关键帧视觉判定不可用 | 中 | P0 仅用文本+结构化特征；证据帧仅作报告证据；P1 再评估多模态扩展 |
| 规则引用无法独立核验 | 引用可信度不足 | 中 | 两阶段引用、强制原文摘录、保存原始响应、高风险抽检；后续需 RAG 暴露检索接口 |
| 客户端断开不取消服务端生成 | 已取消任务仍产生用量 | 中 | 合理设置超时、取消仅作尽力而为、成本统计包含已发生调用 |
| 规则更新导致历史结论不可复现 | 追溯困难 | 中 | 规则包版本快照、窗口配置快照、提示词版本、报告不可变 |
| AI 结论被当作最终处罚依据 | 合规风险 | 低-中 | 报告免责声明、人工复核、处置权限留在业务侧 |

---

## 14. 已确认结论（Q1–Q16）

以下为 2026-11-30 已确认结论，作为 P0 设计与验收基线；后续变更需走版本修订并同步相关章节。

| 编号 | 主题 | 已定结论 | 落地动作 / 同步位置 |
|------|------|----------|---------------------|
| Q1 | 目标平台与业务领域 | **A + B**：首期做“通用社区 + 电商广告”两个规则包，共用一条分析管线；教育与医疗金融后续新增规则包。 | P0 预置两个规则包；规则库与评测集按两域准备（1.5、4.15、10、11.1、12.2） |
| Q2 | 高质量定义与权重 | **A**：采用五维默认权重（画面 20%、音频 15%、人物表现 25%、语言表达 25%、制作 15%），规则包可覆盖；P0 同时输出维度分与总分，积累 100–300 条人工评分后校准。 | 权重版本写入报告与规则包（4.11、6.4、11.1、12.2） |
| Q3 | 语言范围 | **A**：首期仅中文普通话；数据模型保留语言字段，方言/外语放 P1。 | 在 `video_asset.language` 落字段；ASR 与评测集按普通话建设（1.5、4.4、10） |
| Q4 | 时长、日处理量、并发 | **A**：单文件 ≤ 30 分钟、日 1000 条、峰值 20 并发；Worker 水平扩展。 | 写入容量基线与验收（1.5、NFR-02、12.3） |
| Q5 | 部署环境与 GPU | **B**：私有化 + 可选 GPU，CPU 兜底；首期单机 Docker Compose，API 与 Worker 分离。 | 部署方案与压测按此执行（1.5、9.4） |
| Q6 | 留存与删除 | **A**：原始视频 7 天 / 关键帧 30 天 / 报告 180 天，均可配置；删除接口与审计 P0 必备。 | 留存表、删除接口、清理任务与审计（4.16、7.2、11.1、12.3） |
| Q7 | 身份识别边界 | **A**：只做匿名轨迹 `personId`、出镜时长、面部可见度；不做人脸聚类、跨视频人物关联与实名识别。 | 写入边界与隐私要求（1.4、4.5、NFR-06、13） |
| Q8 | 报告 Schema | **A**：文档 1.0 为内部基线，保留 `schemaVersion` 与扩展字段；下游有契约时在接口层加适配。 | 内部模型不随下游变形（6.2、6.3、8.2） |
| Q9 | RAG 资源就绪度 | **B**：部分就绪，按“知识库 + 判定窗口 + API Key”清单推进；未就绪时用 mock 客户端开发，P0 验收必须跑真实窗口。 | 前置配置清单与验收门禁（8.1.9、15） |
| Q10 | 多模态能力 | **A**：P0 纯文本 + 结构化视觉特征；视觉违规由本地模型筛候选，证据帧只进报告；视觉类召回上限写入文档。 | 1.5、4.10、7.1、11.1、12.2、13 |
| Q11 | 人工复核回流 | **P0 只保留字段，P1 开反馈接口**。 | `finding` 预留 `human_decision`/`human_reason`/`reviewed_at`；P1 做接口（10、11.2） |
| Q12 | 成本口径 | **A**：内部按 token + 算力核算，单任务预算告警；SDK `usage` 为估算值、不作账单；对外可按分钟/任务报价。 | NFR-10、8.1.4、9.5、10 `estimated_cost` |
| Q13 | 实时分析 | **A**：只做离线批处理；P2 再评估准实时。 | 1.5、11.3；P0/P1 不引入流式采集 |
| Q14 | 处置边界 | **A**：只输出 `PASS` / `REVIEW` / `REJECT` 与证据；不建工单、不下架。 | 1.4、8.3、13；Webhook 仅通知 |
| Q15 | 规则引用核验 | **A**：接受 `MODEL_CITED` + 原文摘录 + 人工抽检；强核验 P1 推动 RAG 暴露检索分块与分数，不做本地镜像规则库。 | 5.4、8.1.8、13 |
| Q16 | 窗口配置责任 | **A**：RAG 管理员维护窗口；本系统登记窗口 ID、模型、绑定 KB、提示词版本、温度快照；窗口变更需通知跑回归。 | 5.7、8.1.9、10 `rule_pack` |

---

## 15. 下一步

1. 第 14 节 Q1–Q16 已冻结，按结论冻结 P0 范围与验收指标，进入概要设计。
2. 在 wgh-rag-system 中准备规则知识库、判定窗口与 API Key（`chat:write`、`model:read`），用附件 SDK 完成连通性验证。
3. 将附件 `wgh_rag_client.py` 引入项目，封装配置、超时、错误映射与两阶段引用。
4. 输出概要设计与接口设计（任务 API、报告 Schema、RAG 客户端、数据表 DDL）。
5. 搭建 P0 骨架：任务队列、媒体预处理、ASR、RAG 客户端、报告 Schema。
6. 用 20–50 条样本打通端到端，再扩展评测集与质量校准。

---

> 本文档已冻结 Q1–Q16 结论，不包含实现代码。规则条款内容、评分权重具体数值与验收阈值仍需在规则库和评测集上校准后发布。

---

## 16. 扩展能力需求（P1 / P2-B）

本章为 V0.6 新增，全部按“无降级、真实实现、不造数据”口径执行。

### 16.1 FR-19 说话人分离

1. 每个任务在转写阶段必须同时产出说话人分离结果：`speakers[]`（`speakerId`、`speakingMs`、`speakingRatio`、`turnCount`）与逐句 `speaker`、`speakerOverlap`。
2. 选型：`pyannote/speaker-diarization-3.1` 预训练管道，GPU 优先；模型路径、设备、说话人数量范围可配（`DIARIZATION_MODEL`、`DIARIZATION_DEVICE`、`DIARIZATION_MIN/MAX_SPEAKERS`）。
3. 缺少依赖、未配置 `HF_TOKEN`、模型不可用或未产出任何说话人轮次时，任务必须 `FAILED`，错误码 `DIARIZATION_UNAVAILABLE` / `DIARIZATION_FAILED`；不允许跳过或伪造说话人。
4. 只做匿名说话人编号 `SPK_1..n`，不做声纹识别、不关联真实身份。
5. 验收：双人对话样本可分出 ≥ 2 个说话人；报告「说话人」表与转写逐句归属一致；单说话人样本标记为 1 人且不虚构多人。

### 16.2 FR-20 细粒度手势识别

1. 每个分析窗口输出 `gestures[]`：`label`（`VICTORY`/`POINTING`/`OPEN_PALM`/`FIST`/`THUMBS_UP`/`THUMBS_DOWN`/`CALL_ME`/`OK`/`PINCH`/`UNKNOWN`）、`confidence`、`hand`。
2. 选型：MediaPipe Hands，复杂度可配（`GESTURE_MODEL_COMPLEXITY`），在能力预检中完成模型预热。
3. 手势结果进入 `metrics.gestures`，并挂到主人物观察 `gesture.fineGrained`；`performance.gestureActivity` 优先使用明确手势标签统计。
4. 模型不可用或推理失败必须 `FAILED`（`GESTURE_UNAVAILABLE` / `GESTURE_FAILED`），不得静默跳过。
5. 只手势动作识别，不推断意图、情绪或身份。

### 16.3 FR-21 评分人工标注与校准

1. 标注样本只能来自已完成且已有报告的任务；字段：任务、标注人、总分、等级、五维分、备注；同一任务同一标注人唯一。
2. 提供单条新增/覆盖、批量导入（≤500/次，逐条校验）与删除接口；样本来源固定 `MANUAL`。
3. 校准使用真实样本拟合：非负岭回归权重 + 人工等级分位数阈值；最小样本数 `CALIBRATION_MIN_SAMPLES`（默认 10）；样本不足或维度不完整显式失败，不生成占位样本。
4. 校准记录有 `COMPUTED/ACTIVE/ARCHIVED` 状态；仅 `ACTIVE` 生效，同租户同时最多一个生效版本；支持一键停用。
5. 报告必须写明 `quality.scoringMode`（`RULE`/`CALIBRATED`）与 `calibrationId`，`processing` 同步记录，保证可复算。
6. 校准指标（MAE、改善量、Spearman、等级一致率）全部由真实样本计算，不伪造。

### 16.4 FR-22 真实规则包与配套测试样本

1. 交付两个可直接用于判定链路的规则包：
   - `rp_community_v1` 通用社区：赌博诈骗、暴力危险行为、仇恨歧视、隐私泄露、未成年人保护、广告绝对化、虚假信息、站外导流、无资质医疗建议、低质标题党。
   - `rp_ecommerce_v1` 电商广告：绝对化用语、普通商品医疗功效、价格欺诈、无依据数据、虚假代言、违禁商品、未成年人营销、封建迷信、促销规则缺失、侵权山寨。
2. 每条规则必须包含：`ruleId`、标题、类目/子类、严重度、判定条件（关键词/OCR 关键词/时间容差）、阈值（`minConfidence`、`minAgreement`）、判定提示词、法律/规范引用、正例与反例。
3. 规则包通过幂等种子脚本落库（`scripts/seed_rule_packs.py`），任务创建时快照 `config.rules`；判定窗口 payload 必须携带 `rulePack`（包 ID、版本、阈值、全部规则）。
4. 判定结果只接受规则包内存 在的 `ruleId`；引用未知规则或置信度低于规则阈值的结果必须被过滤；`ruleRefs.quote` 必须来自规则引用/提示词原文。
5. 配套测试视频：优先 ffmpeg 合成，覆盖每条规则要素与关键反例，分层覆盖 360p/480p/720p 与 8/10/12 秒；每个样本必须写明覆盖规则与预期结论，清单记录 sha256 与真实时长；不得包含真实人物违规内容。

### 16.5 FR-23 P2-B 评测与训练平台（骨架）

1. 评测集与标注管理：评测集 CRUD-lite、人工标注导入/覆盖/删除、`DEV/TEST` 划分；标注同样只允许引用已完成任务。
2. 离线评测：API 或 CLI 触发，将报告 findings 与人工标注按“类目/子类 + 时间 IoU（默认 0.3）”匹配，计算整体与逐类目 P/R/F1、严重度准确率、匹配样本数；缺报告样本列入 `errors[]`，全部缺失时运行标记 `FAILED`，不计零分、不补指标。
3. 评测报告：Markdown 落对象存储 `eval/{runId}/report.md`，记录配置、指标、失败原因；不生成占位指标。
4. 训练侧只提供可运行的离线入口：校验评测集与样本数、导出 `dataset.jsonl`、写入 `run_manifest.json`，明确 `status=SCAFFOLD_ONLY`、`trainingExecuted=false`、`metrics=null`；不执行训练、不产出任何训练结果。
5. 验收：接口与 CLI 可静态编译通过；空数据集、缺报告、样本不足必须报明确错误；不出现伪造指标或“演示运行结果”。

### 16.6 验收补充

- 报告 Schema `1.2`：新增 `speakers[]`、`quality.scoringMode/calibrationId`、`processing.scoringMode/calibrationId`、逐句 `speaker/speakerOverlap`、`gesture.fineGrained[]`；旧字段保持兼容。
- 新增错误码：`DIARIZATION_UNAVAILABLE/FAILED`、`GESTURE_UNAVAILABLE/FAILED`、`SAMPLE_TASK_NOT_READY`、`CALIBRATION_INSUFFICIENT_SAMPLES`、`EVAL_*`。
- 新增页面：评分校准、评测平台；权限点 `scoring:read/write/calibrate`、`eval:read/manage/run`。
- 全部新增能力在能力预检中可验证；依赖缺失时启动失败而非降级。

### 16.7 明确不做

- 不做人脸聚类、跨视频人物关联、声纹身份识别。
- 不采集或生成任何真实人物的违规影像；测试视频全部为合成内容。
- 不自动编造评分标注、评测标注、评测指标或训练结果。
