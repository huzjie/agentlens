"""缓存优化器（C12）：算「缓存能省多少、值不值得开」。

缓存生效的三个前提（缺一不可，全是可测的）：
  1. 命中率：cache_read / input；
  2. 折扣：cache_read 单价 vs input 单价（比如 0.1×）；
  3. 写入成本：cache_write 单价通常 ≥ input（第一次写入要多付一点）。

题目：「把一个 10 万 token 的 system prompt 缓存起来，100 次调用能省多少？」
  不缓存：100 × 100000 × input_price
  缓存：  1 × 100000 × cache_write_price + 99 × 100000 × cache_read_price
  节省：  (不缓存 - 缓存) —— 正数才值得开，负数就是「缓存写太贵，别开」。

结论里必须给出「盈亏平衡点」：要调用几次才回本
  N* = cache_write_price / (input_price - cache_read_price)
  低于这个次数缓存反而更贵。
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, Optional

from .nano import amount_str, format_usd_short, quantize, to_decimal
from .pricing import PriceTable


def _per_million(tokens: Any, price: Any) -> Decimal:
    return to_decimal(tokens) * to_decimal(price) / Decimal("1000000")


def break_even_calls(price, *, prefix_tokens: Any) -> Optional[Decimal]:
    """盈亏平衡调用次数（低于它开缓存不划算）。除零返回 None。"""
    input_p = to_decimal(price.input)
    read_p = to_decimal(price.cache_read)
    write_p = to_decimal(price.cache_write)
    gap = input_p - read_p
    if gap <= 0:
        return None
    return write_p / gap


def cache_roi(model: str, prefix_tokens: Any, calls: int,
              table: Optional[PriceTable] = None) -> Dict[str, Any]:
    """对比「不缓存」与「缓存」两种账单。"""
    table = table or PriceTable.builtin()
    price, how = table.lookup(model)
    if price is None:
        return {"model": model, "ok": False,
                "detail": "未知模型 %r（价目表无此价）" % model}
    calls = int(calls or 0)
    prefix = to_decimal(prefix_tokens)
    n_calls = max(0, calls - 1)

    without = _per_million(prefix * calls, price.input)
    with_cache = (_per_million(prefix, price.cache_write)
                  + _per_million(prefix * n_calls, price.cache_read))
    saving = without - with_cache
    ratio = float(saving / without) if without else 0.0
    be = break_even_calls(price, prefix_tokens=prefix)
    return {
        "model": price.model,
        "ok": True,
        "calls": calls,
        "prefix_tokens": int(prefix),
        "cost_without_cache": amount_str(quantize(without)),
        "cost_with_cache": amount_str(quantize(with_cache)),
        "saving": amount_str(quantize(saving)),
        "saving_ratio": round(ratio, 4),
        "break_even_calls": (float(be) if be is not None else None),
        "worth_it": saving > 0 and (be is None or calls >= be),
        "detail": ("开缓存可省 %s（%.1f%%），第 %.0f 次调用起回本" % (
            format_usd_short(saving), ratio * 100.0,
            float(be) if be is not None else 0.0))
        if saving > 0 else "开缓存反而更贵（prefix 太短或调用次数太少）",
    }


def multi_model_roi(cases: list, table: Optional[PriceTable] = None) -> Dict[str, Any]:
    """批量对比（cases: [(model, prefix_tokens, calls)]）。"""
    table = table or PriceTable.builtin()
    rows = [cache_roi(m, p, c, table) for m, p, c in cases]
    total_saving = sum(to_decimal(r.get("saving", 0)) for r in rows if r.get("ok"))
    return {"rows": rows, "total_saving": amount_str(quantize(total_saving)),
            "count": len(rows)}


def render_roi(result: Dict[str, Any]) -> str:
    if not result.get("ok"):
        return "缓存 ROI：%s" % result.get("detail", "无法计算")
    return ("缓存 ROI %s：%d 次 × %d token 前缀 → 不缓存 %s / 缓存 %s / 省 %s"
            % (result["model"], result["calls"], result["prefix_tokens"],
               format_usd_short(result["cost_without_cache"]),
               format_usd_short(result["cost_with_cache"]),
               format_usd_short(result["saving"])))
