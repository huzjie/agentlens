#!/usr/bin/env python3
"""17 · 账本第一课：钱必须是 Decimal，模型名必须归一。

跑通两件事：
  1. `Anthropic/Claude-Sonnet-4@20250514` 这种带厂商前缀 + 日期后缀的名字
     能查到价目表（不然成本静默变 0）；
  2. 0.1 + 0.2 在 Decimal 下等于 0.3（float 下不是）。
"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from agentlens.ledger.nano import amount_str, to_decimal
from agentlens.ledger.pricing import PriceTable
from agentlens.ledger.textnorm import normalize_model


def main() -> int:
    table = PriceTable.builtin()
    for raw in ("Anthropic/Claude-Sonnet-4@20250514", "openai/gpt-4o-2024-08-06",
                "gpt-4o-mini", "acme-xl-9"):
        price, how = table.lookup(raw)
        print("%-42s → %-22s %-8s %s" % (
            raw, normalize_model(raw), how,
            ("in=$%s/1M" % price.input) if price else "未命中（成本不可算）"))
        if raw == "acme-xl-9":
            assert price is None and how == "none"
    assert amount_str(to_decimal("0.1") + to_decimal("0.2")) == "0.300000"
    print("Decimal: 0.1 + 0.2 =", amount_str(to_decimal("0.1") + to_decimal("0.2")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
