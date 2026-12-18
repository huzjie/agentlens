#!/usr/bin/env python3
"""13 · MCP SEP-414：traceparent 放在 params._meta（键名不带 DNS 前缀）。"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import sys

from agentlens.contract import TraceContext
from agentlens.mcp.propagate import extract, has_trace, inject, strip


def main() -> int:
    ctx = TraceContext.new() if hasattr(TraceContext, "new") else TraceContext(
        trace_id="4bf92f3577b34da6a3ce929d0e0e4736", span_id="00f067aa0ba902b7")
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": "search", "arguments": {"q": "otel"}}}
    injected = inject(message, ctx)
    meta = injected["params"]["_meta"]
    print("注入后 _meta 键：", sorted(meta.keys()))
    assert "traceparent" in meta and "traceparent" not in message["params"]
    print("有 trace：", has_trace(injected))
    back = extract(injected)
    print("取回的 trace_id：", back.trace_id if back else None)
    stripped = strip(injected)
    print("strip 后还有 trace吗：", has_trace(stripped))
    return 0


if __name__ == "__main__":
    sys.exit(main())
