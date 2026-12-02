# AI 视频人物分析系统 评分规范

| 项目 | 内容 |
|------|------|
| 文档版本 | V1.3 |
| 编制日期 | 2026-11-30 |
| 文档状态 | 已评审，随 P0 实现 |
| 需求基线 | [需求分析文档 V0.8](requirements-analysis.md) |
| 关联设计 | [概要设计 V1.6](design-overview.md)、[接口设计 V1.7](api-design.md)、[详细设计 V1.5](detailed-design.md) |
| 适用范围 | 人物级/视频级高质量评分（P0 规则化，已支持真实标注校准） |

---

## 1. 目的与范围

本规范定义“高质量”评分的指标、归一化、权重、聚合、等级、解释与校准方法，保证：

- 同一输入、同一版本下评分可复算。
- 每个扣分项可追溯到具体指标或证据。
- P0 不依赖人工标注即可运行；P1 可用人工评分校准。
- 数值评分不由单次 LLM 主观打分决定。

不在本规范内：违规判定规则、处置策略、规则知识库内容。

---

## 2. 设计原则

| 原则 | 说明 |
|------|------|
| 确定性 | P0 使用固定公式、固定阈值；同样输入输出稳定 |
| 可解释 | 每个维度、每个指标给出分数与扣分原因 |
| 可配置 | 权重、阈值按规则包版本覆盖；版本写入报告 |
| 缺失可处理 | 缺失指标不按 0 分，按可用权重重新归一化 |
| 分层聚合 | 窗口 → 人物 → 视频，保留中间结果 |
| 人工校准 | P1 用 100–300 条人工评分校准权重/阈值，不引入不可解释模型 |
| 不混用主观分 | LLM 可写点评，但不直接生成数值总分 |

---

## 3. 维度与权重

| 维度 | 代码 | 默认权重 | 说明 |
|------|------|----------|------|
| 画面质量 | `visual` | 20% | 清晰、曝光、对比、噪点、抖动、分辨率、构图 |
| 音频质量 | `audio` | 15% | 响度、削波、信噪比、静音、语音占比 |
| 人物表现 | `performance` | 25% | 面部可见、看镜头、手势、姿态、人物构图 |
| 语言表达 | `expression` | 25% | 语速、口头禅、重复、词汇、停顿、表现力、逻辑 |
| 制作规范 | `production` | 15% | 剪辑节奏、黑场/静帧、字幕、水印 |

- 权重总和为 1；规则包可覆盖，但必须记录 `weightVersion`。
- 权重变更需跑评测集回归，不覆盖历史报告。

---

## 4. 通用归一化规则

### 4.1 基本函数

所有指标先归一化到 `0–100`：

```text
clamp(x, lo, hi) = min(max(x, lo), hi)

higher_better(x, bad, good) =
  clamp((x - bad) / (good - bad) * 100, 0, 100)

lower_better(x, good, bad) =
  clamp((bad - x) / (bad - good) * 100, 0, 100)

band(x, good_lo, good_hi, bad_lo, bad_hi):
  x ∈ [good_lo, good_hi] → 100
  x < good_lo → 线性下降到 bad_lo 的 0
  x > good_hi → 线性下降到 bad_hi 的 0
```

### 4.2 缺失指标

- 缺失指标不按 0 分。
- 维度内按可用指标权重重新归一化：

```text
dimensionScore = Σ(score_i × weight_i) / Σ(weight_i)   # 仅可用指标
```

- 维度可用权重覆盖率 `< 50%` 时，维度分保留但标记 `lowCoverage=true`。
- 维度全部缺失时，维度分为 `null`，总分按剩余维度权重重新归一化。
- 所有维度都缺失时任务失败（`QUALITY_METRICS_MISSING`），不输出 `quality=null` 的报告。

### 4.3 置信度

```text
dimensionConfidence_d = Σ(indicatorConfidence_i × weight_i) / Σ(weight_i)   # 维度内可用指标
coverage = Σ(availableDimensionWeight_d) / Σ(allDimensionWeight_d)          # 0–1
confidence = [Σ(dimensionConfidence_d × dimensionWeight_d) / Σ(dimensionWeight_d)] × coverage
```

- `indicatorConfidence` 来自 ASR/视觉/质量分析器；无置信度时默认 0.8。
- 置信度 `< 0.5` 时，报告标注“评分置信度低”，不单独触发处置。

---

## 5. 指标定义

### 5.1 画面质量 `visual`（20%）

| 指标 | 来源 | 归一化 | 权重 |
|------|------|--------|------|
| 清晰度 `sharpness` | OpenCV Laplacian 方差 | `higher_better(variance, 20, 100)` | 40% |
| 曝光 `exposure` | OpenCV 过曝/欠曝比例 | `1 - 2×(over+under)` → 0–100 | 35% |
| 对比度 `contrast` | 灰度标准差 / 255 | `higher_better(x, 0.0, 0.25)` | 25% |

- P1 追加噪点、抖动、分辨率、构图权重；P0 只使用上述三项。
- 无人物时不影响画面维度。

### 5.2 音频质量 `audio`（15%）

P0 由 numpy 从 16kHz 单声道 WAV 按窗口计算。

| 指标 | 来源 | 归一化 | 权重 |
|------|------|--------|------|
| 响度 `loudnessDbfs` | numpy RMS → dBFS | `band(x, -23, -16, -30, -6)` | 50% |
| 削波 `clippingRatio` | numpy 峰值比例 | `lower_better(x, 0.0, 0.01)` | 30% |
| 静音比例 `silenceRatio` | numpy 低能量比例 | `band(x, 0.10, 0.30, 0.00, 0.60)` | 20% |

- P1 追加 `snrDb`、`speechRatio`、K-weighting LUFS。
- 无音轨：任务直接 `FAILED`（`NO_AUDIO_STREAM`），不生成评分。

### 5.3 人物表现 `performance`（25%）

P0 由 MediaPipe Pose 检测 + IoU 轨迹计算。

| 指标 | 来源 | 归一化 | 权重 |
|------|------|--------|------|
| 人物在场率 `personPresence` | VisionTracker | 有人的窗口 / 总窗口 | 60% |
| 手势活跃度 `gestureActivity` | Pose 手腕/肩线 | 抬手的观测 / 总观测 | 40% |

- P1 追加 `faceVisibilityRatio`、`toCameraRatio`、`gestureRatePerMin`、`postureStability`、`faceAreaRatio`。
- 已实现细粒度手势：当窗口 `gestures[]`（MediaPipe Hands）存在时，`gestureActivity` 优先按“识别到明确手势标签的观测数 / 总观测数”计算；仅当手势模型无输出时回退到 Pose 手腕/肩线判定，回退原因写入处理信息。
- 全部窗口未检测到人物 → 任务 `FAILED`（`NO_PERSON_DETECTED`）。

### 5.4 语言表达 `expression`（25%）

P0 使用面部几何与视线基础指标；语音文本指标在 P1 接入。

| 指标 | 来源 | 归一化 | 权重 |
|------|------|--------|------|
| 看镜头比例 `gazeOnCamera` | FaceMesh 虹膜/眼角 | `higher_better(x, 0.0, 0.6)` | 50% |
| 表情活跃度 `mouthVariation` | FaceMesh 嘴部开合方差 | `higher_better(x, 0.0, 0.08)` | 20% |
| 基础分 `baseline` | 固定 | 30 分 | 30% |

- P1 追加 `charsPerMin`、`fillerPerMin`、`repetitionRatio`、`typeTokenRatio`、`pauseRatio`、逻辑连接词密度。
- 无面部样本时 `expression=null`，按 4.2 重归一化；不臆造分数。

### 5.5 制作规范 `production`（15%）

| 指标 | 来源 | 归一化 | 权重 |
|------|------|--------|------|
| 分辨率 `resolution` | ffprobe | 短边 / 1080 → clamp | 50% |
| 帧率 `fps` | ffprobe | `higher_better(x, 15, 30)` | 30% |
| 构图 `composition` | 肤色占比偏离度 | 距 8% 越远扣分 | 20% |

- P1 追加剪辑节奏、黑场/静帧、字幕规范、水印/Logo。
- 制作规范不单独触发违规判定，只影响质量分与 `REVIEW` 提示。

---

## 6. 聚合

### 6.1 窗口级

```text
windowIndicatorScore = normalize(indicatorValue)
windowDimensionScore = Σ(windowIndicatorScore_i × weight_i) / Σ(weight_i)
```

### 6.2 人物级

```text
personDimensionScore =
  Σ(windowDimensionScore_w × durationWeight_w) / Σ(durationWeight_w)
```

- `visual`/`performance` 用出镜时长加权；`expression` 用说话时长加权。
- 无语音时 `expression` 缺失；无人物时 `performance` 缺失。
- 人物权重（用于视频级聚合）：

```text
personWeight = 0.6 × screenTimeRatio + 0.4 × speechTimeRatio
```

### 6.3 视频级

```text
videoVisual      = 全局画面指标
videoAudio       = 全局音频指标
videoProduction  = 全局制作指标
videoPerformance = Σ(personPerformance × personWeight) / Σ(personWeight)
videoExpression  = Σ(personExpression  × personWeight) / Σ(personWeight)

overallScore = Σ(videoDimensionScore_d × dimensionWeight_d) / Σ(dimensionWeight_d)  # 仅可用维度
```

- 缺失维度按 4.2 重新归一化。
- 结果保留一位小数。

### 6.4 等级

| 等级 | 分数 |
|------|------|
| A | ≥ 85.0 |
| B | 70.0–84.9 |
| C | 55.0–69.9 |
| D | < 55.0 |

- 等级只表示内容质量，不直接等于违规结论。
- 规则包可配置“D 级转 `REVIEW`”，但不得把质量分当作违规证据。

---

## 7. 解释与报告

### 7.1 报告字段

```json
{
  "score": 75.5,
  "grade": "B",
  "dimensions": {
    "visual": 80,
    "audio": 75,
    "performance": 74,
    "expression": 72,
    "production": 78
  },
  "comment": "画面清晰、曝光正常；语速偏快，口头禅较多；手势自然但变化偏少。",
  "confidence": 0.74,
  "missingIndicators": ["subtitle", "watermark"],
  "topDeductions": [
    {"dimension": "expression", "indicator": "gazeOnCamera", "pointsLost": 8.2, "reason": "看镜头比例偏低"},
    {"dimension": "performance", "indicator": "gestureActivity", "pointsLost": 5.1, "reason": "手势活跃度偏低"}
  ],
  "weightVersion": "v1.0",
  "scoringVersion": "p0-rule-v1"
}
```

- 报告至少输出 `score`、`grade`、`dimensions`、`comment`。
- `confidence`、`missingIndicators`、`topDeductions`、`weightVersion` 为可追溯字段；P0 写入 `quality_score.detail_json`，公开 Schema 可逐步暴露。
- `comment` 只描述报告已有事实，不引入新结论。

### 7.2 解释规则

- 每个维度最多列 3 个主要扣分项，按 `pointsLost` 降序。
- `pointsLost` 表示该指标使**维度分**下降的点数（维度尺度 0–100），不是总分损失；折算到总分 = `pointsLost × dimensionWeight`。
- 缺失指标不计入扣分，但列入 `missingIndicators`。
- 维度分低但置信度低时，评语需标注“置信度低”。
- 不输出“这个人物不好”等主观判断，只输出指标与影响。

---

## 8. 校准（已实现，真实标注驱动）

### 8.1 数据来源与约束

- 样本只能来自**已完成且报告已生成**的任务，由人工在「评分校准」页或 `POST /api/v1/scoring/samples` 录入；系统不生成任何样本。
- 每条样本：`taskId`、`evaluator`、`overallScore`（0–100）、可选 `grade`（A/B/C/D）、五个维度分（0–100，可缺省但缺省维度不参与拟合）。
- 同一 `(tenantId, taskId, evaluator)` 唯一；重复提交为覆盖更新。
- 维度键固定为 `picture`、`audio`、`performance`、`language`、`production`，与报告五维一一对应。
- 最小样本数 `CALIBRATION_MIN_SAMPLES`（默认 10）；不足或全部样本维度不完整时显式失败 `CALIBRATION_INSUFFICIENT_SAMPLES`，`details` 返回 `required/received/complete/missingDimensions`。

### 8.2 拟合算法（`app/report/calibration.py`）

1. 仅保留五维齐全的样本；`X` 为五维分，`y` 为人工总分。
2. 带截距的最小二乘 + 岭正则（`λ=1e-3`，截距不正则）：`β = (XᵀX + λI)⁻¹Xᵀy`。
3. 维度权重取 `max(β_i, 0)` 并归一化为和 1；若全为 0 则退回默认权重并记录。
4. 截距重估为 `mean(y − Xw)`；预测分 `clip(intercept + Xw, 0, 100)`。
5. 等级阈值按人工等级分布取预测分分位数（A/B/C 依次从高到低，且保证严格递减至少 1 分）；无等级标注时使用默认阈值 `GRADE_THRESHOLDS`，并在 `method` 标注 `ridge-nnls+default-thresholds`。
6. 产出 `CalibrationConfig`：`weights`、`thresholds`、`intercept`、`method`，落库到 `calibration_run.config_json`。

说明：该实现是**非负线性校准**，不引入黑盒模型；LLM 不参与评分或校准。

### 8.3 校准指标

| 指标 | 定义 |
|------|------|
| `sampleCount` | 参与拟合的完整样本数 |
| `skippedIncomplete` | 维度不全被跳过的样本数 |
| `baselineMae` | 默认权重预测与人工总分的 MAE |
| `calibratedMae` | 校准后预测与人工总分的 MAE |
| `maeImprovement` | `baselineMae − calibratedMae` |
| `spearman` | 校准后预测与人工总分的 Spearman 秩相关 |
| `gradeAgreement` | 校准后等级与人工等级的一致率（无人工等级时为 `null`） |
| `humanGradeCount` | 提供等级标注的样本数 |

指标全部由真实样本计算，不设占位值；样本不足直接失败，不返回“示例指标”。

### 8.4 生效与复算

- 计算仅生成 `COMPUTED` 记录；`POST /scoring/calibrations/{id}/activate`（`admin`）后才生效，同租户旧版本转 `ARCHIVED`。
- 聚合阶段按租户读取 `ACTIVE` 校准；报告写入 `quality.scoringMode=CALIBRATED`、`quality.calibrationId` 与 `processing.scoringMode/calibrationId`。
- 未启用校准或任务粒度不满足 `config.applies(dimensions)` 时，使用默认权重，报告标记 `scoringMode=RULE`。
- 历史报告不重算；校验时以报告内 `calibrationId` 复现当时配置。

### 8.5 版本

| 版本字段 | 说明 |
|----------|------|
| `scoringVersion` | 规则/公式版本，如 `p0-rule-v1` |
| `weightVersion` | 默认权重版本，如 `v1.0` |
| `calibrationId` | 校准运行 ID（报告内），取代静态 `calibrationVersion` |
| `method` | `ridge-nnls+quantile` / `ridge-nnls+default-thresholds` |

- 版本写入报告与 `quality_score` 明细；历史报告不重算。

---

## 9. 与违规判定、处置的关系

- 质量评分与违规判定相互独立：质量高不代表不违规，质量低也不代表违规。
- 质量等级 `D` 可按规则包配置转 `REVIEW`，作为人工复核提示。
- 违规判定优先于质量分；`REJECT` 不因质量高而改变。
- 质量分不进入规则引用，不作为违规证据。

---

## 10. 变更记录

| 版本 | 日期 | 说明 |
|------|------|------|
| V1.0 | 2026-11-30 | 首版：五维指标、归一化、聚合、等级、解释与 P1 校准 |
| V1.1 | 2026-11-30 | 评审修订：总分按可用维度重归一化、置信度改为维度级加权、明确 `pointsLost` 口径、同步文档版本引用 |
| V1.2 | 2026-11-30 | 对齐无降级实现：五维 P0 指标改为 OpenCV/MediaPipe/numpy 可计算项；维度全缺失即 `QUALITY_METRICS_MISSING`；无音轨/无人物为任务失败；同步版本引用 |
| V1.3 | 2026-11-30 | 校准落地为真实标注驱动：新增样本模型与 API、非负岭回归权重拟合、分位数等级阈值、MAE/Spearman/等级一致率指标、ACTIVE 生效与报告 `scoringMode`/`calibrationId`；补充细粒度手势对 `gestureActivity` 的影响 |

---

## 附录 A：计算示例

```text
visual      = 80
audio       = 75
performance = 74
expression  = 72
production  = 78

overall = 80×0.20 + 75×0.15 + 74×0.25 + 72×0.25 + 78×0.15
        = 16.00 + 11.25 + 18.50 + 18.00 + 11.70
        = 75.45
        → 75.5（B）
```

## 附录 B：缺失指标示例

```text
audio 缺失，剩余权重 = 0.20 + 0.25 + 0.25 + 0.15 = 0.85
overall = (visual×0.20 + performance×0.25 + expression×0.25 + production×0.15) / 0.85
```

- 报告仍输出 `audio: null`，并列入 `missingIndicators`。
