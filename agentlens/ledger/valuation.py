"""审计估值：对「没有 token 用量的 span」做三条假设下的成本估算（C4）。

场景：有些 span 只埋了耗时（duration）没埋 token（比如绕过 SDK 的调用、
第三方网关回传不全）。审计问「这条 trace 理论上该花多少」，只能按假设估。

三个档位（假设越松，估得越高 —— 报告里要给出区间而不是单值）：
  low    —— 按输出速度下限（保守）估 output，input 记为 0
  mid    —— 按标称速度估 output，input 按提示词 token 的 1/3 估
  high   —— 按速度上限估 output，input 按 output 同量级估（有上下文/重试的场景）

**这些数字只用于审计，永远不写进账本** —— 账本里每条账目都必须是可证伪的
真实 token。`valuation` 与 `ledger` 是两套东西，别混。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import spanline, textnorm
from .nano import amount_str, quantize, to_decimal
from .pricing import PriceTable

# 输出速度档位，单位 **token / 秒**（不是 k token/ms —— 这里踩过一次：
# 0.05 k-token/ms = 50000 token/s，把 2 秒的调用估成 $1.0 而不是 $0.001。
# 单位换算写错 1000 倍比写错 2 倍更难看出来，所以档位名直接写清 token/s）
SPEED_TPS = {"low": 50.0, "mid": 90.0, "high": 150.0}


def _estimate(tokens: float, model: str, table: PriceTable) -> Dict[str, Any]:
    price, how = table.lookup(model or "")
    if price is None:
        return {"cost": None, "price_source": how}
    # 只有 output token（估值不掺输入）：output 单价
    cost = to_decimal(price.output) * to_decimal(tokens) / to_decimal(1_000_000)
    return {"cost": amount_str(quantize(cost)), "price_source": how}


def value_span(span: Any, table: Optional[PriceTable] = None) -> Dict[str, Any]:
    """对单条 span 做三档估值。span 须有 duration_ms / start_ns / end_ns 之一。"""
    table = table or PriceTable.builtin()
    model = spanline._model_of(span)
    duration_ms = _duration_ms(span)
    result: Dict[str, Any] = {
        "span_id": str(spanline._attr(span, "span_id") or ""),
        "model": textnorm.normalize_model(model),
        "duration_ms": round(duration_ms, 3),
        "estimates": {},
    }
    for level, tps in SPEED_TPS.items():
        tokens = duration_ms / 1000.0 * tps        # ms → s → token（token/s × s）
        est = _estimate(tokens, model, table)
        result["estimates"][level] = {
            "output_tokens": round(tokens, 1),
            "cost": est["cost"],
            "price_source": est["price_source"],
        }
    return result


def value_spans(spans: List[Any], table: Optional[PriceTable] = None
                ) -> Dict[str, Any]:
    """批量估值，返回区间 [low, high] + 明细。"""
    table = table or PriceTable.builtin()
    rows = [value_span(s, table) for s in spans if _duration_ms(s) > 0
            and spanline.usage_mod_operation(s) in spanline.BILLABLE_OPERATIONS]
    low = to_decimal(0)
    high = to_decimal(0)
    for row in rows:
        e = row["estimates"]
        if e["low"]["cost"] is not None:
            low += to_decimal(e["low"]["cost"])
        if e["high"]["cost"] is not None:
            high += to_decimal(e["high"]["cost"])
    return {
        "spans": len(rows),
        "range": {"low": amount_str(quantize(low)), "high": amount_str(quantize(high))},
        "rows": rows,
    }


def _duration_ms(span: Any) -> float:
    """容错取时长：优先 duration_ms，其次 end_ns - start_ns。"""
    if isinstance(span, dict):
        if span.get("duration_ms") is not None:
            try:
                return float(span["duration_ms"])
            except (TypeError, ValueError):
                return 0.0
        start = span.get("start_ns") or 0
        end = span.get("end_ns") or 0
    else:
        dm = getattr(span, "duration_ms", None)
        if dm is not None:
            try:
                return float(dm)
            except (TypeError, ValueError):
                return 0.0
        start = getattr(span, "start_ns", 0) or 0
        end = getattr(span, "end_ns", 0) or 0
    try:
        return max(0.0, (float(end) - float(start)) / 1e6)
    except (TypeError, ValueError):
        return 0.0


def valuation_note(result: Dict[str, Any]) -> str:
    """一句话解释估值口径（写进报告脚注）。"""
    rng = result.get("range") or {}
    return ("估值区间 $%s ~ $%s（%d 条 span，按 50/90/150 token/s 三档输出速度假设，"
            "仅审计用，不入账）" % (rng.get("low", "0"), rng.get("high", "0"),
                                   int(result.get("spans", 0))))
