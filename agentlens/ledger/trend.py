"""趋势（C5）：按周期（天）聚合成本，算日环比 / 累计 / 区间均值。

数据来源可以是账本记录的 entries（那些 ts 字段是 epoch 秒），
也可以直接给 (period, cost) 列表。

口径：
  - 一天 = UTC 日（YYYY-MM-DD），不用本地时区 —— 账本要跨机器可复现；
  - 环比 = (今 - 昨) / 昨；昨 = 0 时环比为 None（不是 100%，不是 0）；
  - 输出按日期升序，缺失的日期补 0 并标 `gap: true`（缺口要能看见）。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .nano import amount_str, quantize, to_decimal


def day_of(ts: float) -> str:
    """epoch 秒 → UTC 日字符串。非法值返回空串。"""
    try:
        return datetime.fromtimestamp(float(ts), tz=timezone.utc).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def by_day(entries: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """账目行 → 按日聚合，升序。"""
    buckets: Dict[str, Decimal] = {}
    counts: Dict[str, int] = {}
    for entry in entries:
        day = day_of(entry.get("ts") or 0)
        if not day:
            continue
        buckets[day] = buckets.get(day, Decimal("0")) + to_decimal(entry.get("cost", 0))
        counts[day] = counts.get(day, 0) + 1
    return [{"day": d, "cost": amount_str(quantize(buckets[d])),
             "entries": counts[d]} for d in sorted(buckets)]


def fill_gaps(series: List[Dict[str, Any]], start: Optional[str] = None,
              end: Optional[str] = None) -> List[Dict[str, Any]]:
    """补齐日期区间里没有数据的日子（cost=0, entries=0, gap=True）。"""
    if not series and not (start and end):
        return []
    first = start or series[0]["day"]
    last = end or series[-1]["day"]
    try:
        d0 = datetime.strptime(first, "%Y-%m-%d")
        d1 = datetime.strptime(last, "%Y-%m-%d")
    except ValueError:
        return list(series)
    known = {row["day"]: row for row in series}
    out: List[Dict[str, Any]] = []
    cur = d0
    while cur <= d1:
        key = cur.strftime("%Y-%m-%d")
        row = known.get(key)
        if row is None:
            out.append({"day": key, "cost": "0.000000", "entries": 0, "gap": True})
        else:
            out.append(row)
        cur += timedelta(days=1)
    return out


def day_over_day(series: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """给每条（按日）加 `delta`（较前一日美元差）与 `pct`（环比，None 表示无法算）。"""
    out: List[Dict[str, Any]] = []
    prev: Optional[Decimal] = None
    for row in series:
        cost = to_decimal(row.get("cost", 0))
        item = dict(row)
        if prev is None:
            item["delta"] = "0.000000"
            item["pct"] = None
        else:
            item["delta"] = amount_str(quantize(cost - prev))
            if prev == 0:
                item["pct"] = None
            else:
                item["pct"] = round(float((cost - prev) / prev) * 100.0, 2)
        out.append(item)
        prev = cost
    return out


def aggregate(series: List[Dict[str, Any]]) -> Dict[str, Any]:
    """区间汇总：总成本 / 天数 / 日均 / 最高日 / 最低非零日。"""
    costs = [(r["day"], to_decimal(r.get("cost", 0))) for r in series]
    if not costs:
        return {"total": "0.000000", "days": 0, "mean": "0.000000",
                "peak_day": "", "peak_cost": "0.000000",
                "lowest_day": "", "lowest_cost": "0.000000"}
    total = sum((c for _, c in costs), Decimal("0"))
    peak_day, peak_cost = max(costs, key=lambda x: x[1])
    nonzero = [(d, c) for d, c in costs if c > 0]
    low_day, low_cost = min(nonzero, key=lambda x: x[1]) if nonzero else ("", Decimal("0"))
    days = len(costs)
    return {
        "total": amount_str(quantize(total)),
        "days": days,
        "mean": amount_str(quantize(total / days if days else 0)),
        "peak_day": peak_day, "peak_cost": amount_str(quantize(peak_cost)),
        "lowest_day": low_day, "lowest_cost": amount_str(quantize(low_cost)),
    }


def moving_average(series: List[Dict[str, Any]], window: int = 3) -> List[Dict[str, Any]]:
    """简单移动平均（前 window-1 天没有值 → None，不拿 0 充数）。"""
    out: List[Dict[str, Any]] = []
    costs = [to_decimal(r.get("cost", 0)) for r in series]
    for i, row in enumerate(series):
        item = dict(row)
        if i + 1 < window:
            item["ma"] = None
        else:
            chunk = costs[i - window + 1:i + 1]
            item["ma"] = amount_str(quantize(sum(chunk, Decimal("0")) / window))
        out.append(item)
    return out


def render_series(series: List[Dict[str, Any]]) -> str:
    """纯文本小图：一行一天，用 `#` 数表示相对量（不引第三方画图）。"""
    if not series:
        return "（无数据）"
    top = max((to_decimal(r.get("cost", 0)) for r in series), default=Decimal("0"))
    lines: List[str] = []
    for row in series:
        cost = to_decimal(row.get("cost", 0))
        bars = 0 if top == 0 else int(round(float(cost / top) * 20))
        flag = " gap" if row.get("gap") else ""
        lines.append("%s  %-10s %2d  $%s%s" % (
            row["day"], "█" * bars + "·" * (20 - bars), row.get("entries", 0),
            row.get("cost", "0"), flag))
    return "\n".join(lines)


def previous_day(series: List[Dict[str, Any]], day: str) -> Optional[Dict[str, Any]]:
    """取某天的前一条（用于「今天 vs 昨天」对比）。"""
    index = next((i for i, r in enumerate(series) if r.get("day") == day), None)
    if index is None or index == 0:
        return None
    return series[index - 1]
