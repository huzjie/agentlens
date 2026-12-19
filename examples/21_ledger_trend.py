#!/usr/bin/env python3
"""21 · 趋势：按日聚合 → 补缺口 → 环比 → 移动平均。

数据是 4 天里缺了 1 天（gap 要被标出来，不能拿 0 充数）。
"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from agentlens.ledger import trend


def main() -> int:
    # 2024-12-18 00:00 UTC / 19 日 / 21 日（20 日缺）
    entries = [
        {"ts": 1734480000 + 3600, "cost": "0.500000"},
        {"ts": 1734480000 + 7200, "cost": "0.250000"},
        {"ts": 1734566400, "cost": "1.000000"},
        {"ts": 1734739200, "cost": "2.000000"},
    ]
    series = trend.by_day(entries)
    series = trend.day_over_day(trend.fill_gaps(series))
    print(trend.render_series(series))
    agg = trend.aggregate(series)
    print("合计 $%s · %d 天 · 日均 $%s · 峰值 %s $%s"
          % (agg["total"], agg["days"], agg["mean"], agg["peak_day"], agg["peak_cost"]))
    for row in series:
        if row.get("gap"):
            print("缺口日：", row["day"])
            assert row["cost"] == "0.000000"
    assert len(series) == 4
    ma = trend.moving_average(series, window=3)
    assert ma[1]["ma"] is None and ma[3]["ma"] is not None
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
