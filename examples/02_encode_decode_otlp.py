#!/usr/bin/env python3
"""02 · OTLP JSON 的边界：camelCase 键、十六进制字符串、纳秒是字符串。"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import json
import sys

from agentlens.collector.otlp import decode_payload, encode_payload
from agentlens.demo import demo_spans


def main() -> int:
    spans = demo_spans()
    payload = encode_payload(spans)
    raw = json.dumps(payload, ensure_ascii=False)
    print("OTLP payload 大小：%d bytes" % len(raw))
    resource_spans = payload["resourceSpans"]
    scope_spans = resource_spans[0]["scopeSpans"]
    first = scope_spans[0]["spans"][0]
    print("首个 span 的键：", sorted(first.keys()))
    assert isinstance(first["startTimeUnixNano"], str), "纳秒必须是字符串（uint64）"
    assert isinstance(first["kind"], int), "kind 是整数枚举"
    decoded = decode_payload(payload)
    assert len(decoded) == len(spans)
    print("往返：%d -> %d 条 span" % (len(spans), len(decoded)))
    print("对得上名字：", decoded[0].name == spans[0].name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
