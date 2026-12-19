#!/usr/bin/env python3
"""19 · 对账：我们的账 vs 云厂商账单，四种差异各来一条。

四类差异：matched（在容差内）/ mismatch（超容差）/ missing_right（我们有
对方没有）/ missing_left（对方有我们没有）。最后看 top_diffs 怎么挑最该
先查的那几条。
"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from agentlens.ledger import reconcile


def main() -> int:
    ours = [
        {"trace_id": "t-001", "cost": "1.000000"},
        {"trace_id": "t-002", "cost": "2.000000"},
        {"trace_id": "t-003", "cost": "0.500000"},
    ]
    theirs = [
        {"trace_id": "t-001", "cost": "1.000000"},      # 完全一致
        {"trace_id": "t-002", "cost": "2.600000"},      # 差 0.6（30%）→ mismatch
        {"trace_id": "t-004", "cost": "0.900000"},      # 对方有我们没有 → missing_left
    ]
    result = reconcile.reconcile(ours, theirs)
    print("counts =", result["counts"])
    print("ok =", result["ok"], "· alignment =", reconcile.alignment_rate(result))
    for diff in result["diffs"]:
        print("  [%-7s] %s  left=%s right=%s delta=%s" % (
            diff["severity"], diff["trace_id"], diff["left"],
            diff["right"], diff["delta"]))
    worst = reconcile.top_diffs(result, limit=1)
    print("最该先查（按金额）：", worst[0]["trace_id"], worst[0]["delta"])
    assert result["counts"]["matched"] == 1
    assert result["counts"]["mismatch"] == 1
    assert result["counts"]["missing_right"] == 1
    assert result["counts"]["missing_left"] == 1
    # 四条差异里 missing_left 的 |delta| 最大（0.9），所以 top_diffs 按金额排它第一；
    # 只能查「超容差」那一条时用 kinds 过滤
    assert worst[0]["trace_id"] == "t-004"
    only_mismatch = reconcile.top_diffs(result, limit=1, kinds=["mismatch"])
    assert only_mismatch[0]["trace_id"] == "t-002"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
