from __future__ import annotations

from typing import Any

from jinja2 import Environment, select_autoescape

_TEMPLATE = """
<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>视频分析报告 {{ report.taskId }}</title>
<style>
  body { font-family: "PingFang SC", "Noto Sans CJK SC", sans-serif; color: #1f2933; margin: 32px; }
  h1 { font-size: 24px; margin-bottom: 4px; }
  h2 { font-size: 18px; margin-top: 28px; border-left: 4px solid #2563eb; padding-left: 8px; }
  table { width: 100%; border-collapse: collapse; margin-top: 8px; }
  th, td { border: 1px solid #d9e2ec; padding: 8px; text-align: left; font-size: 13px; }
  th { background: #f0f4f8; }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 10px; background: #e0e7ff; }
  .muted { color: #627d98; font-size: 12px; }
</style>
</head>
<body>
  <h1>视频人物分析报告</h1>
  <div class="muted">任务 {{ report.taskId }} · 规则包 {{ report.rulePack.rulePackId }}@{{ report.rulePack.version }}</div>

  <h2>结论</h2>
  <p><span class="badge">{{ report.decision.result }}</span>
     风险 {{ report.decision.riskLevel }} · 置信度 {{ report.decision.confidence }}
     {{ report.decision.summary }}</p>

  <h2>质量评分</h2>
  <p>总分 {{ report.quality.score }}（{{ report.quality.grade or "无" }}），置信度 {{ report.quality.confidence }}
     · 评分模式 {{ report.quality.scoringMode }}{% if report.quality.calibrationId %}（校准 {{ report.quality.calibrationId }}）{% endif %}</p>
  <table>
    <tr><th>维度</th><th>得分</th></tr>
    {% for name, score in report.quality.dimensions.items() %}
    <tr><td>{{ name }}</td><td>{{ score }}</td></tr>
    {% endfor %}
  </table>

  <h2>说话人</h2>
  {% if report.speakers %}
  <table>
    <tr><th>说话人</th><th>发言时长</th><th>发言占比</th><th>片段数</th></tr>
    {% for item in report.speakers %}
    <tr>
      <td>{{ item.speakerId }}</td>
      <td>{{ item.speakingMs }} ms</td>
      <td>{{ "%.1f"|format(item.speakingRatio * 100) }}%</td>
      <td>{{ item.turnCount }}</td>
    </tr>
    {% endfor %}
  </table>
  {% else %}
  <p>无说话人分离结果。</p>
  {% endif %}

  <h2>违规结论</h2>
  {% if report.violations %}
  <table>
    <tr><th>类别</th><th>严重度</th><th>时间</th><th>说明</th></tr>
    {% for item in report.violations %}
    <tr>
      <td>{{ item.category }}{% if item.subCategory %} / {{ item.subCategory }}{% endif %}</td>
      <td>{{ item.severity }}</td>
      <td>{{ item.startMs }}–{{ item.endMs }} ms</td>
      <td>{{ item.explanation }}</td>
    </tr>
    {% endfor %}
  </table>
  {% else %}
  <p>未命中违规规则。</p>
  {% endif %}

  <h2>人物</h2>
  {% if report.persons %}
  <table>
    <tr><th>人物</th><th>出镜</th><th>出镜占比</th><th>面部可见</th></tr>
    {% for item in report.persons %}
    <tr>
      <td>{{ item.personId }}</td>
      <td>{{ item.screenTimeMs }} ms</td>
      <td>{{ "%.1f"|format(item.screenTimeRatio * 100) }}%</td>
      <td>{{ "%.1f"|format(item.faceVisibilityRatio * 100) }}%</td>
    </tr>
    {% endfor %}
  </table>
  {% else %}
  <p>无人物轨迹。</p>
  {% endif %}

  <h2>处理信息</h2>
  <p class="muted">模板 {{ report.processing.templateVersion }} · 规则版本 {{ report.rulePack.version }} · 评分 {{ report.processing.scoringMode }}</p>
  <p class="muted">Token {{ report.processing.tokens.in }} / {{ report.processing.tokens.out }} · 估算成本 {{ report.processing.estimatedCost }}</p>
  <p class="muted">生成于 {{ report.processing.generatedAt }}</p>
  <p class="muted">{{ report.disclaimer }}</p>
</body>
</html>
"""


def render_html(report: dict[str, Any]) -> str:
    env = Environment(autoescape=select_autoescape(["html", "xml"]))
    return env.from_string(_TEMPLATE).render(report=report)


def render_pdf(html: str) -> bytes:
    from weasyprint import HTML  # type: ignore

    return HTML(string=html).write_pdf()
