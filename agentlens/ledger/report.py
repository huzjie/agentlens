"""Markdown 成本报告（C8）：一张给经理看的「这个月 AI 花了多少」。

结构（固定 5 节，便于 diff 与自动化解析）：
  1. 总额与账条目数
  2. 按模型（谁最烧钱 + 占比）
  3. 按操作（chat / completion / embedding）
  4. 趋势（按日，纯文本条形图）
  5. 审计发现（R-*）+ 未知模型 + 估值区间（如有）

所有数字都来自 ledger 各模块，报告层不做任何计算 —— 这样报告里的
每个数字都能在验证脚本里被重算。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .nano import amount_str, format_usd_short, quantize, to_decimal


def _bar(part: Any, total: Any, width: int = 18) -> str:
    t = to_decimal(total)
    if t == 0:
        return "·" * width
    n = int(round(float(to_decimal(part) / t) * width))
    return "█" * max(0, min(width, n)) + "·" * (width - max(0, min(width, n)))


def render_report(summary: Dict[str, Any], *, title: str = "AI 成本报告",
                  trend: Optional[List[Dict[str, Any]]] = None,
                  findings: Optional[List[Dict[str, Any]]] = None,
                  valuation: Optional[Dict[str, Any]] = None,
                  lock: Optional[Dict[str, Any]] = None) -> str:
    """生成 Markdown 报告。summary 来自 summary/cost 汇总；trend 来自 trend.by_day。"""
    total = summary.get("total", "0.000000")
    entries = int(summary.get("entries", 0) or 0)
    by_model = summary.get("by_model") or {}
    by_op = summary.get("by_operation") or {}

    lines: List[str] = []
    lines.append("# %s" % title)
    lines.append("")
    lines.append("| 项 | 值 |")
    lines.append("|---|---|")
    lines.append("| 账目数 | %d |" % entries)
    lines.append("| 总额 | $%s |" % amount_str(total))
    if lock:
        lines.append("| 账本链头 | `%s` |" % str(lock.get("ledger_head", ""))[:12])
        lines.append("| 规则指纹 | `%s` |" % str(lock.get("rules_digest", ""))[:12])
    lines.append("")

    lines.append("## 按模型")
    lines.append("")
    lines.append("| 模型 | 账目 | 成本 | 占比 | 占比条 |")
    lines.append("|---|---|---|---|---|")
    for model, slot in sorted(by_model.items(),
                              key=lambda kv: to_decimal(kv[1].get("cost") if isinstance(kv[1], dict) else kv[1]),
                              reverse=True):
        cost = slot.get("cost") if isinstance(slot, dict) else slot
        count = slot.get("entries", 0) if isinstance(slot, dict) else 0
        lines.append("| %s | %s | $%s | %s | %s |" % (
            model, count, amount_str(cost),
            _pct_str(cost, total), _bar(cost, total)))
    lines.append("")

    lines.append("## 按操作")
    lines.append("")
    lines.append("| 操作 | 成本 | 占比 |")
    lines.append("|---|---|---|")
    for op, cost in sorted(by_op.items(), key=lambda kv: to_decimal(kv[1]), reverse=True):
        lines.append("| %s | $%s | %s |" % (op, amount_str(cost),
                                           _pct_str(cost, total)))
    lines.append("")

    lines.append("## 趋势（按日）")
    lines.append("")
    if trend:
        top = max((to_decimal(r.get("cost", 0)) for r in trend), default=to_decimal(0))
        lines.append("| 日期 | 成本 | 账目 | 条形 |")
        lines.append("|---|---|---|---|")
        for row in trend:
            lines.append("| %s | $%s%s | %s | %s |" % (
                row.get("day", ""), amount_str(row.get("cost", 0)),
                " (gap)" if row.get("gap") else "",
                row.get("entries", 0), _bar(row.get("cost", 0), top)))
    else:
        lines.append("（无趋势数据）")
    lines.append("")

    lines.append("## 审计发现")
    lines.append("")
    if findings:
        for f in findings:
            lines.append("- **[%s] %s** — %s" % (f.get("severity", "warn"),
                                                f.get("rule", ""),
                                                f.get("detail", "")))
    else:
        lines.append("（无异常）")
    lines.append("")
    if valuation:
        lines.append("> %s" % valuation.get("note", ""))
        lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("_agentledger · 金额为 Decimal 6 位小数，账本哈希链可独立复验_")
    lines.append("")
    return "\n".join(lines)


def _pct_str(part: Any, total: Any) -> str:
    t = to_decimal(total)
    if t == 0:
        return "0.0%"
    return "%.1f%%" % (float(to_decimal(part) / t) * 100.0)


def render_lock_line(lock: Dict[str, Any]) -> str:
    return "锁 · period=%s · entries=%s · total=$%s" % (
        lock.get("period", ""), lock.get("entries", 0), lock.get("total", "0"))
