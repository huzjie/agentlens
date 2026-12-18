#!/usr/bin/env python3
"""16 · SDK Tracer：用上下文管理器产出符合语义约定的 span 树。

演示 tracer.agent(...) / tracer.chat(...) / tracer.tool(...) 嵌套与
异常路径（异常 span 自动标 ERROR 并写 error.type）。
"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import sys

from agentlens.contract.model import make_trace
from agentlens.sdk.tracer import Tracer
from agentlens.semconv.conformance import grade_spans


def main() -> int:
    tracer = Tracer(service="demo-agent", provider="openai",
                    conversation_id="conv_demo")
    with tracer.trace():
        with tracer.agent("planner", agent_id="agent_01"):
            with tracer.chat("gpt-4o", input_tokens=1200, output_tokens=300):
                pass
            with tracer.tool("search_docs", call_id="call_01"):
                pass
            try:
                with tracer.tool("flaky_lookup", call_id="call_02"):
                    raise TimeoutError("lookup timed out")
            except TimeoutError:
                pass

    spans = tracer.spans()
    print("产出 span 数：", len(spans))
    for span in spans:
        print("  %-28s %-14s %s" % (span.name, span.operation, span.status_code.value))
    trace = make_trace(spans[0].trace_id, spans)
    report = grade_spans(trace.spans)
    print("整体等级：%s（平均 %.1f）" % (report["grade"], report["average"]))
    error_spans = [s for s in spans if s.failed]
    print("失败 span：", [s.name for s in error_spans])
    assert error_spans, "异常路径应产出 ERROR span"
    return 0


if __name__ == "__main__":
    sys.exit(main())
