#!/usr/bin/env python3
"""22 · 审计与钱包防线：超窗 / 爆单 / 无 token / 未知模型 / 超上限。

每条规则都由真实 span 属性触发（不是造的假数据）。
"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from agentlens.ledger import audit, fixtures


def main() -> int:
    spans = [
        # 超窗：gpt-4o window 128000，input+output 210000
        fixtures.span("t", "s-window", model="gpt-4o", input_tokens=210000,
                      output_tokens=0),
        # 爆单：1M input × $2.5/1M = $2.50 > 默认 $1 阈值
        fixtures.span("t", "s-blowout", model="gpt-4o", input_tokens=1_000_000,
                      output_tokens=100),
        # 有耗时没 token
        fixtures.span("t", "s-nousage", model="gpt-4o", duration_ms=300),
        # 未知模型
        fixtures.span("t", "s-unknown", model="acme-xl-9", input_tokens=500),
    ]
    result = audit.audit_spans(spans)
    for finding in result["findings"]:
        print("[%s] %-12s %s" % (finding["severity"], finding["rule"],
                                 finding["detail"]))
    print("counts =", result["counts"])
    for rule in ("R-WINDOW", "R-BLOWOUT", "R-NO-USAGE", "R-UNKNOWN"):
        assert rule in result["counts"], rule

    wallet = audit.check_cap("2.5", "2.0")
    print("钱包：", wallet["detail"], "· over =", wallet["over"])
    assert not wallet["ok"] and wallet["over"] == "0.500000"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
