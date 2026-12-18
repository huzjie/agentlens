#!/usr/bin/env python3
"""01 · traceparent 的最高频坑：w3c 格式的版本位与分段。

目标：写出合法的 traceparent，再从字符串解析回 (trace_id, span_id, flags)。
另附两个陷阱对照：version=ff 被禁止；version=00 必须恰好 4 段。
"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import sys

from agentlens.contract import format_traceparent, parse_traceparent
from agentlens.contract.errors import TraceContextError


def main() -> int:
    trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    span_id = "00f067aa0ba902b7"
    header = format_traceparent(trace_id, span_id, 0x01)
    print("traceparent =", header)

    tid, sid, flags = parse_traceparent(header)
    assert tid == trace_id and sid == span_id and flags == 1
    print("解析回来：trace_id=%s span_id=%s flags=%d sampled=%s"
          % (tid, sid, flags, bool(flags & 0x01)))

    for bad in ("ff-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
                "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01-extra"):
        try:
            parse_traceparent(bad)
            print("意外通过：", bad)
            return 1
        except TraceContextError as exc:
            print("正确拒绝 [%s] -> %s" % (bad[:2], exc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
