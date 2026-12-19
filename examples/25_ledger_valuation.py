#!/usr/bin/env python3
"""25 · 审计估值：没埋 token 的 span，三档假设算个区间（绝不入账）。

假设：输出速度 50 / 90 / 150 token/s。2000 ms 的 gpt-4o 调用 →
  low 100 token、mid 180 token、high 300 token。
注意：这些数字只进报告脚注，**不进账本**（`value_spans` 与 `close_period` 两套）。
"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from agentlens.ledger import fixtures, valuation


def main() -> int:
    spans = [
        fixtures.span("t", "v1", model="gpt-4o", duration_ms=2000),
        fixtures.span("t", "v2", model="claude-sonnet-4", duration_ms=1000),
        fixtures.span("t", "v3", model="acme-xl-9", duration_ms=500),
    ]
    result = valuation.value_spans(spans)
    print(valuation.valuation_note(result))
    for row in result["rows"]:
        e = row["estimates"]
        print("  %s %-18s %6.0fms low=%s mid=%s high=%s"
              % (row["span_id"], row["model"], row["duration_ms"],
                 e["low"]["cost"], e["mid"]["cost"], e["high"]["cost"]))
    assert result["spans"] == 3
    assert float(result["range"]["low"]) < float(result["range"]["high"])
    # 未知模型估不出来（不是 0）
    unknown = [r for r in result["rows"] if r["model"] == "acme-xl-9"][0]
    assert unknown["estimates"]["mid"]["cost"] is None
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
