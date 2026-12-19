#!/usr/bin/env python3
"""24 · 缓存 ROI：10 万 token 前缀缓存 100 次，到底省多少 / 几次回本。

算法（与 cache.py 一致）：
  不缓存 = 100 × 100000 × 2.5/1M = $25
  缓存   = 1 × 100000 × 2.5/1M（写） + 99 × 100000 × 1.25/1M（读） = $12.625
  盈亏平衡点 N* = write / (input − read) = 2.5 / 1.25 = 2 次
"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from agentlens.ledger import cache as cache_mod


def main() -> int:
    for calls in (1, 2, 5, 100):
        r = cache_mod.cache_roi("gpt-4o", 100000, calls)
        print("calls=%-4d 不缓存 %-10s 缓存 %-10s 省 %-10s 值得开=%s"
              % (calls, r["cost_without_cache"], r["cost_with_cache"],
                 r["saving"], r["worth_it"]))
    r = cache_mod.cache_roi("gpt-4o", 100000, 100)
    assert r["cost_without_cache"] == "25.000000"
    assert r["cost_with_cache"] == "12.625000"
    assert r["saving"] == "12.375000"
    assert r["break_even_calls"] == 2.0
    assert r["worth_it"] is True
    assert not cache_mod.cache_roi("gpt-4o", 100000, 1)["worth_it"]
    print(cache_mod.render_roi(r))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
