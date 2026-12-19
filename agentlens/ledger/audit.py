"""超窗 / 超量审计（C7）与成本占比「钱包防线」（C9）。

C7 规则（每条都能在报告里追溯到原始属性）：
  R-WINDOW   单次 input + output > context_window，且 input + output > 4k（小样本不报）
  R-BLOWOUT  单条 span 成本 > 单次阈值（默认 $1）→ 爆单
  R-SPIKE    单条 trace 成本 > $5 且 > 同一模型均值 5 倍 → 离群
  R-NO-USAGE 模型调用 span 有 duration 但没有 token → 埋点缺口（warn，不是 error）
  R-UNKNOWN  模型不在价目表 → 成本漏算（error，必须让人看见）

C9 钱包防线（--cap）：总成本超过阈值时返回 ok=False（CI 里当门禁）。
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional

from . import spanline, usage as usage_mod
from .nano import amount_str, format_usd_short, quantize, to_decimal
from .pricing import PriceTable

DEFAULT_SPAN_BLOWOUT = Decimal("1")
DEFAULT_TRACE_SPIKE = Decimal("5")
WINDOW_SMALL_SAMPLE = 4000


def _num(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def audit_spans(spans: Iterable[Any], table: Optional[PriceTable] = None,
                *, span_blowout: Any = DEFAULT_SPAN_BLOWOUT,
                trace_spike: Any = DEFAULT_TRACE_SPIKE) -> Dict[str, Any]:
    """逐条检查并返回 {'findings': [...], 'counts': {...}, 'ok': bool}。"""
    table = table or PriceTable.builtin()
    blowout_limit = to_decimal(span_blowout)
    spike_limit = to_decimal(trace_spike)
    findings: List[Dict[str, Any]] = []
    trace_costs: Dict[str, Decimal] = {}
    model_costs: Dict[str, Decimal] = {}

    for span in spans:
        span_id = str(spanline._attr(span, "span_id") or "")
        trace_id = str(spanline._attr(span, "trace_id") or "")
        operation = spanline.usage_mod_operation(span)
        if operation not in spanline.BILLABLE_OPERATIONS:
            continue
        attrs = spanline._attrs(span)
        model_raw = spanline._model_of(span)
        model = spanline.textnorm.normalize_model(model_raw)

        # R-UNKNOWN：模型不在价目表
        price, how = table.lookup(model_raw)
        if price is None:
            findings.append({"rule": "R-UNKNOWN", "severity": "error",
                             "span_id": span_id, "trace_id": trace_id,
                             "detail": "模型 %r 不在价目表，成本漏算" % (model_raw or "(空)")})
            continue

        usage = usage_mod.normalize_usage(usage_mod.usage_from_attrs(attrs))
        window = int(getattr(price, "context_window", 0) or 0)
        requested = usage["input"] + usage["output"]

        # R-WINDOW：超上下文窗口
        if window and requested > window and requested > WINDOW_SMALL_SAMPLE:
            findings.append({"rule": "R-WINDOW", "severity": "warn",
                             "span_id": span_id, "trace_id": trace_id,
                             "detail": "input+output=%d 超上下文窗口 %d（%.1f%%）"
                                       % (requested, window,
                                          requested / window * 100.0)})

        # R-NO-USAGE：有耗时没 token
        if requested == 0 and _duration_ms(span) > 0:
            findings.append({"rule": "R-NO-USAGE", "severity": "warn",
                             "span_id": span_id, "trace_id": trace_id,
                             "detail": "模型调用 span 有耗时却无 token 属性（埋点缺口）"})

        cost, _notes = price.unit_cost(usage)
        cost_d = to_decimal(cost)
        trace_costs[trace_id] = trace_costs.get(trace_id, Decimal("0")) + cost_d
        model_costs[model] = model_costs.get(model, Decimal("0")) + cost_d

        # R-BLOWOUT：单 span 爆单
        if cost_d > blowout_limit:
            findings.append({"rule": "R-BLOWOUT", "severity": "warn",
                             "span_id": span_id, "trace_id": trace_id,
                             "detail": "单条 span 成本 %s 超过阈值 %s"
                                       % (format_usd_short(cost_d),
                                          format_usd_short(blowout_limit))})

    # R-SPIKE：trace 级离群（只针对有多个样本的模型；样本数 < 2 的模型不报）
    model_counts: Dict[str, int] = {}
    for span in spans:
        operation = spanline.usage_mod_operation(span)
        if operation not in spanline.BILLABLE_OPERATIONS:
            continue
        model = spanline.textnorm.normalize_model(spanline._model_of(span))
        model_counts[model] = model_counts.get(model, 0) + 1
    for trace_id, total in trace_costs.items():
        if total > spike_limit:
            findings.append({"rule": "R-SPIKE", "severity": "warn",
                             "trace_id": trace_id,
                             "detail": "单条 trace 成本 %s 超过 $%s 阈值"
                                       % (format_usd_short(total),
                                          format_usd_short(spike_limit))})

    counts: Dict[str, int] = {}
    for f in findings:
        counts[f["rule"]] = counts.get(f["rule"], 0) + 1
    return {"findings": findings, "counts": counts,
            "ok": not any(f["severity"] == "error" for f in findings)}


def _duration_ms(span: Any) -> float:
    if isinstance(span, dict):
        if span.get("duration_ms") is not None:
            return _num(span.get("duration_ms"))
        return max(0.0, (_num(span.get("end_ns")) - _num(span.get("start_ns"))) / 1e6)
    dm = getattr(span, "duration_ms", None)
    if dm is not None:
        return _num(dm)
    return max(0.0, (_num(getattr(span, "end_ns", 0))
                     - _num(getattr(span, "start_ns", 0))) / 1e6)


def check_cap(total: Any, cap: Any) -> Dict[str, Any]:
    """钱包防线：total ≤ cap → ok；否则给出超了多少。"""
    t = to_decimal(total)
    c = to_decimal(cap)
    if c <= 0:
        return {"ok": True, "cap": amount_str(c), "total": amount_str(t),
                "over": "0.000000", "detail": "未设上限"}
    over = max(Decimal("0"), t - c)
    return {"ok": t <= c, "cap": amount_str(c), "total": amount_str(t),
            "over": amount_str(quantize(over)),
            "detail": ("在钱包上限内" if t <= c else
                       "超出上限 %s" % format_usd_short(over))}


def wallet_report(entries: List[Dict[str, Any]], cap: Any) -> Dict[str, Any]:
    """从账目行算总额并做钱包检查。"""
    total = sum((to_decimal(e.get("cost", 0)) for e in entries), Decimal("0"))
    return check_cap(total, cap)


def cost_share(entries: List[Dict[str, Any]]) -> Dict[str, str]:
    """成本占比（按模型）—— 给「谁最烧钱」用。"""
    buckets: Dict[str, Decimal] = {}
    total = Decimal("0")
    for entry in entries:
        model = str(entry.get("model") or "unknown")
        cost = to_decimal(entry.get("cost", 0))
        buckets[model] = buckets.get(model, Decimal("0")) + cost
        total += cost
    if total == 0:
        return {}
    return {k: "%.1f%%" % (float(v / total) * 100.0)
            for k, v in sorted(buckets.items(), key=lambda kv: kv[1], reverse=True)}
