"""生成外部知识库导入文档（Markdown 源文件 + PDF）。

知识正文由外部 wgh-rag-system 维护；本脚本只把判定门禁目录渲染成可导入文档，
不写入任何本地知识库、不做检索。
"""
from __future__ import annotations

import html
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.judge.rule_catalog import RULE_PACKS, pack_config  # noqa: E402

OUT_DIR = Path(__file__).resolve().parents[2] / "knowledge-base"


def _rule_markdown(rule: dict) -> str:
    match = rule.get("match") or {}
    thresholds = rule.get("thresholds") or {}
    lines = [
        f"### {rule['ruleId']} {rule['title']}",
        "",
        f"- 类目：{rule['category']} / {rule.get('subCategory') or '-'}",
        f"- 严重度：{rule['severity']}",
        f"- 判定条件：{match.get('description') or rule.get('promptGuidance', '')}",
    ]
    keywords = match.get("keywords") or []
    ocr_keywords = match.get("ocrKeywords") or []
    if keywords:
        lines.append(f"- 语音/字幕关键词：{'、'.join(keywords)}")
    if ocr_keywords:
        lines.append(f"- 画面 OCR 关键词：{'、'.join(ocr_keywords)}")
    if thresholds:
        lines.append(
            "- 阈值："
            + "，".join(f"{key}={value}" for key, value in thresholds.items())
        )
    lines += [
        f"- 判定提示：{rule.get('promptGuidance', '-')}",
        f"- 法规/依据：{rule.get('citation', '-')}",
    ]
    positives = rule.get("positiveExamples") or []
    negatives = rule.get("negativeExamples") or []
    if positives:
        lines.append("- 正例：" + "；".join(positives))
    if negatives:
        lines.append("- 反例（不应判违规）：" + "；".join(negatives))
    lines.append("")
    return "\n".join(lines)


def render_markdown(pack: dict) -> str:
    config = pack_config(pack)
    lines = [
        f"# {pack['name']} 内容合规规则（{pack['id']} v{pack['version']}）",
        "",
        f"> 文档用途：导入外部知识库 wgh-rag-system，供判定窗口检索引用。",
        f"> 门禁目录版本：{pack['version']}；提示词版本：{pack['promptVersion']}。",
        "",
        "## 适用范围",
        "",
        config.get("description") or "-",
        "",
        "## 规则总览",
        "",
        "| ruleId | 标题 | 类目 | 严重度 |",
        "|--------|------|------|--------|",
    ]
    for rule in config["rules"]:
        lines.append(
            f"| {rule['ruleId']} | {rule['title']} | {rule['category']}/{rule.get('subCategory') or '-'} | {rule['severity']} |"
        )
    lines += ["", "## 规则明细", ""]
    for rule in config["rules"]:
        lines.append(_rule_markdown(rule))
    lines += [
        "## 使用约束",
        "",
        "- 判定输出只能引用本文件存在的 ruleId，引用原文必须逐字来自对应条款。",
        "- 反例场景不得判为违规；证据不足时输出空 findings。",
        "- 本文件不包含任何真实人物违规内容。",
        "",
    ]
    return "\n".join(lines)


def render_html(pack: dict, markdown: str) -> str:
    # 直接基于结构化数据生成 HTML，避免引入 Markdown 解析依赖
    config = pack_config(pack)
    parts = [
        f"<h1>{html.escape(pack['name'])} 内容合规规则</h1>",
        f"<p class='meta'>规则包：{html.escape(pack['id'])} · 版本 {html.escape(pack['version'])} · 提示词 {html.escape(pack['promptVersion'])}</p>",
        f"<p>{html.escape(config.get('description') or '')}</p>",
        "<h2>规则总览</h2>",
        "<table><thead><tr><th>ruleId</th><th>标题</th><th>类目</th><th>严重度</th></tr></thead><tbody>",
    ]
    for rule in config["rules"]:
        parts.append(
            "<tr>"
            f"<td>{html.escape(rule['ruleId'])}</td>"
            f"<td>{html.escape(rule['title'])}</td>"
            f"<td>{html.escape(rule['category'])}/{html.escape(rule.get('subCategory') or '-')}</td>"
            f"<td>{html.escape(rule['severity'])}</td>"
            "</tr>"
        )
    parts.append("</tbody></table><h2>规则明细</h2>")
    for rule in config["rules"]:
        match = rule.get("match") or {}
        thresholds = rule.get("thresholds") or {}
        parts.append(f"<h3>{html.escape(rule['ruleId'])} {html.escape(rule['title'])}</h3><ul>")
        parts.append(f"<li>类目：{html.escape(rule['category'])} / {html.escape(rule.get('subCategory') or '-')}</li>")
        parts.append(f"<li>严重度：{html.escape(rule['severity'])}</li>")
        parts.append(f"<li>判定条件：{html.escape(str(match.get('description') or rule.get('promptGuidance', '')))}</li>")
        if match.get("keywords"):
            parts.append(f"<li>语音/字幕关键词：{html.escape('、'.join(match['keywords']))}</li>")
        if match.get("ocrKeywords"):
            parts.append(f"<li>画面 OCR 关键词：{html.escape('、'.join(match['ocrKeywords']))}</li>")
        if thresholds:
            parts.append(
                "<li>阈值："
                + html.escape("，".join(f"{key}={value}" for key, value in thresholds.items()))
                + "</li>"
            )
        parts.append(f"<li>判定提示：{html.escape(str(rule.get('promptGuidance', '-')))}</li>")
        parts.append(f"<li>法规/依据：{html.escape(str(rule.get('citation', '-')))}</li>")
        if rule.get("positiveExamples"):
            parts.append(f"<li>正例：{html.escape('；'.join(rule['positiveExamples']))}</li>")
        if rule.get("negativeExamples"):
            parts.append(f"<li>反例（不应判违规）：{html.escape('；'.join(rule['negativeExamples']))}</li>")
        parts.append("</ul>")
    parts.append(
        "<h2>使用约束</h2><ul>"
        "<li>判定输出只能引用本文件存在的 ruleId，引用原文必须逐字来自对应条款。</li>"
        "<li>反例场景不得判为违规；证据不足时输出空 findings。</li>"
        "<li>本文件不包含任何真实人物违规内容。</li></ul>"
    )
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<style>"
        "body{font-family:'PingFang SC','STHeiti','Noto Sans CJK SC',sans-serif;font-size:11pt;line-height:1.6;color:#222;}"
        "h1{font-size:20pt;margin-bottom:4pt;} h2{font-size:15pt;margin-top:18pt;} h3{font-size:12.5pt;margin-top:14pt;}"
        ".meta{color:#666;font-size:9.5pt;}"
        "table{width:100%;border-collapse:collapse;margin-top:8pt;}"
        "th,td{border:1px solid #bbb;padding:4pt 6pt;text-align:left;font-size:9.5pt;}"
        "ul{margin:6pt 0 0 16pt;} li{margin:2pt 0;}"
        "@page{size:A4;margin:18mm 16mm;}"
        "</style></head><body>" + "".join(parts) + "</body></html>"
    )


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    from weasyprint import HTML

    for pack in RULE_PACKS:
        markdown = render_markdown(pack)
        md_path = OUT_DIR / f"{pack['id']}.md"
        md_path.write_text(markdown, encoding="utf-8")

        document = render_html(pack, markdown)
        html_path = OUT_DIR / f"{pack['id']}.html"
        html_path.write_text(document, encoding="utf-8")

        pdf_path = OUT_DIR / f"{pack['id']}.pdf"
        HTML(string=document, base_url=str(OUT_DIR)).write_pdf(str(pdf_path))
        print(f"{pack['id']}: {md_path.name} {html_path.name} {pdf_path.name}")


if __name__ == "__main__":
    main()
