#!/usr/bin/env python3
"""14 · MCP stdio 桥自检：起一个假 MCP 服务，经桥转发，看它有没有产出 span。

自检脚本，跑完即退出，不会常驻。
"""
from __future__ import annotations

import io as _io
import json
import os as _os
import subprocess
import sys as _sys
import sys
import tempfile
import threading

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from agentlens.mcp.bridge import McpStdioBridge

FAKE_SERVER = r'''
import json, sys
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        msg = json.loads(line)
    except ValueError:
        continue
    method = msg.get("method", "")
    if method == "initialize":
        out = {"jsonrpc": "2.0", "id": msg.get("id"),
               "result": {"protocolVersion": "2026-07-28"}}
    elif method == "tools/list":
        out = {"jsonrpc": "2.0", "id": msg.get("id"),
               "result": {"tools": [{"name": "search_docs"}]}}
    elif method == "tools/call":
        out = {"jsonrpc": "2.0", "id": msg.get("id"),
               "result": {"content": [{"type": "text", "text": "ok"}]}}
    else:
        out = {"jsonrpc": "2.0", "id": msg.get("id"),
               "error": {"code": -32601, "message": "method not found"}}
    sys.stdout.write(json.dumps(out) + "\n")
    sys.stdout.flush()
'''


def main() -> int:
    fd, server_path = tempfile.mkstemp(suffix=".py")
    os_close = _os.close
    os_close(fd)
    try:
        with open(server_path, "w", encoding="utf-8") as f:
            f.write(FAKE_SERVER)
        collected = []

        def observe(direction, message, spans):
            for span in spans:
                collected.append((direction, message.get("method"), span))

        bridge = McpStdioBridge([_sys.executable, server_path], observe=observe)
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "search_docs", "arguments": {"q": "otel"}}},
        ]
        stdin_text = "\n".join(json.dumps(r) for r in requests) + "\n"
        out = _io.StringIO()
        err = _io.StringIO()
        code = bridge.run(stdin=_io.StringIO(stdin_text), stdout=out, stderr=err)
        spans = [s for _d, _m, s in collected]
        print("子进程退出码：", code)
        print("产出 span 数：", len(spans))
        for span in spans:
            print("  -", span.name, "| kind=%s" % span.kind.value,
                  "| op=%s" % span.operation)
            assert span.trace_id
        assert len(spans) >= 1, "桥没有产出任何 span"
    finally:
        try:
            _os.remove(server_path)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
