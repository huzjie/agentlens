#!/usr/bin/env python3
"""08 · 报告卡：一条 trace 的人读版 Markdown（可直接贴进工单）。"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import sys

from agentlens.analytics.report import generate_report_card
from agentlens.contract.model import make_trace
from agentlens.demo import demo_spans


def main() -> int:
    spans = demo_spans()
    trace = make_trace(spans[0].trace_id, spans)
    card = generate_report_card(trace)
    print(card)
    return 0


if __name__ == "__main__":
    sys.exit(main())
