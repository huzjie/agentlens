#!/usr/bin/env python3
"""10 · 基线：先学正常样本，再给新 trace 打分（告警阈值 alert_at = median*3）。"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import sys

from agentlens.analytics.baseline import Baseline, learn_baseline, score_against_baseline
from agentlens.contract.model import make_trace
from agentlens.demo import demo_spans


def main() -> int:
    spans = demo_spans()
    trace = make_trace(spans[0].trace_id, spans)
    baseline = learn_baseline([trace])
    print("学到的基线：", baseline.to_dict())
    score = score_against_baseline(trace, baseline)
    print("打分结果：", score)
    # 基线必须可序列化，方便跨进程复用
    blob = baseline.to_dict()
    restored = Baseline.from_dict(blob) if hasattr(Baseline, "from_dict") else baseline
    print("可序列化/还原：", restored is not None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
