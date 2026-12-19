#!/usr/bin/env python3
"""26 · 一站式 flow：一份 span JSON 进去，整套产物出来。

    ledger.jsonl / cost.lock.json / entries.csv / entries.json
    report.md / audit.json / flow_summary.json

再跑一次同一 period → 关账=否（幂等，不重复追加）。
"""
from __future__ import annotations

import json
import os as _os
import sys as _sys
import tempfile

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from agentlens.ledger import fixtures, flow


def main() -> int:
    spans_path = _os.path.join(_ROOT, "data", "ledger", "demo_spans.json")
    if not _os.path.exists(spans_path):
        # 没生成过就现场写一份
        _os.makedirs(_os.path.dirname(spans_path), exist_ok=True)
        with open(spans_path, "w", encoding="utf-8") as f:
            json.dump(fixtures.demo_ledger_spans(), f, ensure_ascii=False)

    with tempfile.TemporaryDirectory() as tmp:
        out = _os.path.join(tmp, "out")
        first = flow.run_flow(spans_path, out, "2026-12")
        print(flow.flow_line(first))
        print("产物：", ", ".join(first["files"]))
        assert first["closed"] is True
        assert first["total"] == "0.164770"

        second = flow.run_flow(spans_path, out, "2026-12")
        print("再跑一次：关账 =", second["closed"], "（幂等）")
        assert second["closed"] is False
        assert second["ledger_head"] == first["ledger_head"]

        with open(_os.path.join(out, "report.md"), encoding="utf-8") as f:
            text = f.read()
        print("报告首行：", text.splitlines()[0])
        assert "按模型" in text and "趋势" in text
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
