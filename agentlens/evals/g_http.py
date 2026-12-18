"""doctor 组：http —— OTLP 接收端与看板渲染（真实起线程，真发请求）。"""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request

from ..collector.server import OtlpHttpServer
from ..contract.model import Span, SpanKind, StatusCode
from ..http.server import ViewerServer, render_index, render_trace, summary_payload
from ..store.repo import SpanStore
from .registry import register

_TID = "0af7651916cd43dd8448eb211c80319c"


def _payload() -> dict:
    return {"resourceSpans": [{"scopeSpans": [{"spans": [{
        "traceId": _TID, "spanId": "b7ad6b7169203331", "name": "chat gpt-4o",
        "kind": 3, "startTimeUnixNano": "1", "endTimeUnixNano": "5000000",
        "attributes": [
            {"key": "gen_ai.operation.name", "value": {"stringValue": "chat"}},
            {"key": "gen_ai.provider.name", "value": {"stringValue": "openai"}},
            {"key": "gen_ai.request.model", "value": {"stringValue": "gpt-4o"}},
        ],
    }]}]}]}


def _post(url: str, body: bytes) -> tuple:
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


@register("http", "OTLP 接收端与看板")
def otlp_server_accepts_trace() -> tuple:
    store = SpanStore(":memory:")
    server = OtlpHttpServer("127.0.0.1", 0,
                            sink=lambda spans: store.insert_spans(spans)).start()
    try:
        code, body = _post(server.url, json.dumps(_payload()).encode())
        reply = json.loads(body)
        ok = code == 200 and reply["accepted"] == 1 and store.span_count() == 1
        return ok, "POST /v1/traces -> 200，落库 1 条"
    finally:
        server.stop()
        store.close()


@register("http")
def otlp_server_dedupes_duplicate_post() -> tuple:
    server = OtlpHttpServer("127.0.0.1", 0, sink=lambda spans: None).start()
    try:
        body = json.dumps(_payload()).encode()
        _post(server.url, body)
        _post(server.url, body)
        return server.received == 1 and server.duplicates == 1, \
            "同一 span 重复上报只收 1 条、记 1 条重复"
    finally:
        server.stop()


@register("http")
def otlp_server_rejects_bad_json() -> tuple:
    server = OtlpHttpServer("127.0.0.1", 0, sink=lambda spans: None).start()
    try:
        code, _ = _post(server.url, b"{not json")
        return code == 400, "非法 JSON 返回 400"
    finally:
        server.stop()


@register("http")
def otlp_server_rejects_oversize_body() -> tuple:
    """用裸 socket 发一个声明很大的请求，断言 413 且不会把连接搞炸。"""
    server = OtlpHttpServer("127.0.0.1", 0, sink=lambda spans: None).start()
    try:
        sock = socket.create_connection(("127.0.0.1", server.port), timeout=10)
        header = (b"POST /v1/traces HTTP/1.1\r\nHost: x\r\n"
                  b"Content-Type: application/json\r\n"
                  b"Content-Length: 999999999\r\n\r\n")
        sock.sendall(header)
        # 发一点 body 再停，服务端应先读完（上限内）再回 413
        sock.sendall(b"x" * 1024)
        sock.shutdown(socket.SHUT_WR)
        data = b""
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
        sock.close()
        return b"413" in data.split(b"\r\n", 1)[0], \
            "超大 body 返回 413、连接未被重置"
    finally:
        server.stop()


@register("http")
def viewer_renders_index_and_trace_with_escaping() -> tuple:
    store = SpanStore(":memory:")
    store.insert_spans([
        Span(trace_id=_TID, span_id="b7ad6b7169203331", parent_span_id="",
             name="<script>alert(1)</script>", kind=SpanKind.CLIENT,
             start_ns=1, end_ns=2_000_000, status_code=StatusCode.OK,
             attributes={"gen_ai.operation.name": "chat",
                         "gen_ai.provider.name": "openai",
                         "gen_ai.request.model": "gpt-4o"}),
    ])
    index = render_index(store)
    page = render_trace(store, _TID)
    summary = summary_payload(store)
    store.close()
    ok = page is not None and "<script>alert(1)</script>" not in page \
        and "&lt;script&gt;" in page and _TID[:12] in index \
        and summary["spans"] == 1 and "!" in index
    return ok, "看板渲染成功且 span 名已转义（防 XSS）"


@register("http")
def viewer_server_serves_endpoints() -> tuple:
    store = SpanStore(":memory:")
    store.insert_spans([Span(trace_id=_TID, span_id="b7ad6b7169203331",
                             parent_span_id="", name="chat gpt-4o",
                             kind=SpanKind.CLIENT, start_ns=1, end_ns=2,
                             status_code=StatusCode.OK,
                             attributes={"gen_ai.operation.name": "chat"})])
    server = ViewerServer(store, "127.0.0.1", 0).start()
    try:
        with urllib.request.urlopen(server.url + "/health", timeout=10) as resp:
            health = json.loads(resp.read())
        with urllib.request.urlopen(server.url + "/api/summary", timeout=10) as resp:
            summary = json.loads(resp.read())
        with urllib.request.urlopen(server.url + "/trace/" + _TID, timeout=10) as resp:
            page = resp.read().decode("utf-8")
        ok = health.get("status") == "ok" and summary["spans"] == 1 and \
            "agentlens 报告卡" in page
        return ok, "/health /api/summary /trace/<id> 都可用"
    finally:
        server.stop()
        store.close()
