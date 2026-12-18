#!/usr/bin/env python3
"""15 · 看板 HTTP 服务自检：起服务 → 拉接口 → 关服务，不留常驻进程。

演示 http/server.py 的 ViewerServer：/health、/api/summary、/api/traces、
以及 trace_id 注入防护（非法 id 返回 400）。
"""
from __future__ import annotations

import json
import os as _os
import socket
import sys as _sys
import tempfile
import threading
import urllib.request

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import sys

from agentlens.demo import demo_spans
from agentlens.http.server import ViewerServer
from agentlens.store.repo import SpanStore


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def main() -> int:
    fd, db_path = tempfile.mkstemp(suffix=".db")
    _os.close(fd)
    store = SpanStore(db_path)
    store.insert_spans(demo_spans())
    port = _free_port()
    server = ViewerServer(store, host="127.0.0.1", port=port)
    server.start()
    try:
        def get(path: str):
            url = "http://127.0.0.1:%d%s" % (port, path)
            with urllib.request.urlopen(url, timeout=10) as resp:
                return resp.status, resp.read().decode("utf-8")

        code, body = get("/health")
        print("/health ->", code, body.strip())
        code, body = get("/api/summary")
        summary = json.loads(body)
        print("/api/summary -> traces=%s spans=%s"
              % (summary.get("traces"), summary.get("spans")))
        assert summary.get("spans", 0) >= 8
        code, body = get("/api/traces")
        print("/api/traces -> %d 条" % len(json.loads(body)))
        trace_id = demo_spans()[0].trace_id
        code, body = get("/api/trace/%s" % trace_id)
        print("/api/trace/<id> ->", code, "字节", len(body))
        assert code == 200
        try:
            get("/api/trace/%3Cscript%3Ealert(1)%3C%2Fscript%3E")
            print("非法 trace_id 未被拒绝？")
            return 1
        except urllib.error.HTTPError as exc:
            print("非法 trace_id ->", exc.code, "（正确拒绝）")
    finally:
        server.stop() if hasattr(server, "stop") else None
        store.close()
        try:
            _os.remove(db_path)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
