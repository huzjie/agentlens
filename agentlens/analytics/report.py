"""报告卡：把一条 trace 的所有分析结果压成一张 Markdown（可粘到 PR / 群聊）。"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .attribution import attribute
from .cost import trace_cost
from .latency import longest_first, latency_by_operation
from .anomalies import retry_storms, no_progress_loop, tool_error_clusters
from ..semconv.conformance import grade_spans, summarize
from ..semconv.attributes import A


def generate_report_card(trace, *, price_table: Optional[Dict] = None,
                         grade: Optional[Dict[str, Any]] = None) -> str:
    """生成一条 trace 的 Markdown 报告卡。

    grade: 可传入外部算好的符合性评分（形如 grade_spans 的返回）。
    """
    grade = grade or grade_spans(trace.spans)
    cost = trace_cost(trace, price_table)
    attr = attribute(trace, price_table=price_table)
    lat = latency_by_operation(trace.spans)
    storms = retry_storms(trace)
    loop = no_progress_loop(trace)
    tools = tool_error_clusters(trace.spans)

    root = trace.root
    lines: List[str] = []
    lines.append("## agentlens 报告卡 · `%s`" % trace.trace_id)
    lines.append("")
    lines.append("| 项 | 值 |")
    lines.append("|---|---|")
    lines.append("| 根 span | `%s` |" % ((root.name if root else "") or "(无根)"))
    lines.append("| 总时长 | %.2f ms |" % trace.duration_ms)
    lines.append("| span 数 | %d |" % len(trace.spans))
    lines.append("| 服务 | %s |" % (", ".join(trace.services) or "-"))
    lines.append("| 成本 | $%.6f |" % cost["total"])
    lines.append("| 模型 | %s |" % (", ".join(sorted(cost["by_model"])) or "-"))
    lines.append("| 符合性 | %s |" % summarize(grade))
    lines.append("")

    lines.append("### 瓶颈归因")
    lines.append("")
    lines.append("> %s" % attr["headline"])
    lines.append("")
    lines.append("| span | 操作 | self ms | 占比 | 失败 |")
    lines.append("|---|---|---|---|---|")
    for b in attr["bottlenecks"]:
        lines.append("| %s | %s | %.1f | %.1f%% | %s |" % (
            b["name"], b["operation"], b["self_ms"], b["share"] * 100,
            "是" if b["failed"] else "否"))
    lines.append("")

    lines.append("### 延迟分位（ms）")
    lines.append("")
    lines.append("| 操作 | n | p50 | p95 | max |")
    lines.append("|---|---|---|---|---|")
    for op, stats in lat.items():
        lines.append("| %s | %d | %.1f | %.1f | %.1f |" % (
            op, stats["count"], stats["p50"], stats["p95"], stats["max"]))
    lines.append("")

    problems: List[str] = []
    if storms:
        problems.append("- 重试风暴：%s" % ", ".join(
            "%s×%d" % (s["key"], s["count"]) for s in storms))
    if loop["suspected"]:
        problems.append("- 疑似无进展循环：最长重复 %d 次" % loop["longest_repeat"])
    for tool in tools:
        if tool["failures"]:
            problems.append("- 工具 `%s` 失败 %d/%d（%.0f%%）" % (
                tool["tool"], tool["failures"], tool["calls"],
                tool["failure_rate"] * 100))
    if problems:
        lines.append("### 异常")
        lines.append("")
        lines.extend(problems)
        lines.append("")

    if grade.get("findings"):
        lines.append("### 符合性缺口（前 5）")
        lines.append("")
        for finding in grade["findings"][:5]:
            lines.append("- [%s] %s" % (finding["severity"], finding["detail"]))
        lines.append("")

    if cost.get("notes"):
        lines.append("> 注：%s" % "；".join(cost["notes"]))
        lines.append("")
    lines.append("_生成于 %s · agentlens_" % datetime.now(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"))
    return "\n".join(lines) + "\n"
