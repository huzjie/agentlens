"""OTLP HTTP 接收端（/v1/traces）。

只做一件有价值的事：把 OTLP 请求体解成 span，**去重后**交给 sink。
不加鉴权、不加 TLS —— 它在你自己的内网里、只读单机，暴露面越小越好。
（要上公网请套在 nginx 后面，deploy/nginx 已给好反代配置。）

两个 Windows 相关的细节写在这里（血泪）：
  - 返 413 之前要把 body 读完再关连接，否则客户端 WinError 10053；
  - ThreadingHTTPServer 每请求一线程，共享的 SQLite 连接必须
    check_same_thread=False + 显式事务。
"""
from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Dict, List, Optional, Tuple

from .otlp import decode_payload
from ..contract.model import Span

MAX_BODY = 8 * 1024 * 1024  # 8MB：一条 200-span 的 trace JSON 大约 1-2MB


class OtlpHttpServer:
    """接收 OTLP/JSON traces 的最小 HTTP 服务。

    sink: 接受 List[Span] 的可调用对象；返回值忽略（失败不影响 200，
    因为 OTLP 规范里 200 表示「已接收」，重试由客户端决定）。
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 4318,
                 sink: Optional[Callable[[List[Span]], None]] = None,
                 *, verbose: bool = False) -> None:
        self.host = host
        self.port = port
        self.sink = sink or (lambda spans: None)
        self.verbose = verbose
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.received: int = 0
        self.duplicates: int = 0
        self._seen: set = set()
        self._lock = threading.Lock()

    # ---- 生命周期 ----
    def start(self) -> "OtlpHttpServer":
        handler = _make_handler(self)
        self._server = ThreadingHTTPServer((self.host, self.port), handler)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]   # 传 0 时取系统分配端口
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        daemon=True, name="agentlens-otlp")
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    @property
    def url(self) -> str:
        return "http://%s:%d/v1/traces" % (self.host, self.port)

    # ---- 处理 ----
    def ingest(self, payload: Dict) -> Tuple[int, int]:
        """返回 (接收条数, 去重条数)。"""
        spans = decode_payload(payload)
        fresh: List[Span] = []
        dup = 0
        with self._lock:
            for span in spans:
                key = (span.trace_id, span.span_id)
                if key in self._seen:
                    dup += 1
                    continue
                self._seen.add(key)
                fresh.append(span)
            self.received += len(fresh)
            self.duplicates += dup
        if fresh:
            try:
                self.sink(fresh)
            except Exception:   # noqa: BLE001 - sink 抛错不该把 HTTP 变成 500
                if self.verbose:
                    import traceback
                    traceback.print_exc()
        return len(fresh), dup


def _make_handler(owner: OtlpHttpServer):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args) -> None:   # 静默
            if owner.verbose:
                super().log_message(fmt, *args)

        def _read_body(self, length: int) -> bytes:
            """读完整个 body；即使要返 413 也先读完再关连接。"""
            remaining = length
            chunks = []
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, 65536))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            return b"".join(chunks)

        def _respond(self, code: int, body: bytes, ctype: str = "application/json",
                     close: bool = False) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            if close:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, socket.error):
                pass

        def do_GET(self) -> None:      # noqa: N802
            if self.path in ("/health", "/healthz"):
                body = json.dumps({"status": "ok",
                                   "received": owner.received,
                                   "duplicates": owner.duplicates}).encode()
                self._respond(200, body)
            else:
                self._respond(404, b'{"error":"not found"}')

        def do_POST(self) -> None:     # noqa: N802
            path = self.path.split("?", 1)[0]
            if path not in ("/v1/traces", "/traces"):
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self._read_body(length)
                self._respond(404, b'{"error":"not found"}')
                return

            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                # ⚠️ 先读完再拒绝，否则 Windows 上对端在写 body 时收到 FIN
                self._read_body(length)
                self._respond(413, b'{"error":"payload too large"}', close=True)
                return
            if length <= 0:
                self._respond(400, b'{"error":"empty body"}')
                return
            body = self._read_body(length)
            try:
                payload = json.loads(body.decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as exc:
                self._respond(400, json.dumps(
                    {"error": "invalid json: %s" % exc}).encode())
                return
            try:
                fresh, dup = owner.ingest(payload)
            except Exception as exc:    # noqa: BLE001
                self._respond(400, json.dumps(
                    {"error": "decode failed: %s" % exc}).encode())
                return
            self._respond(200, json.dumps(
                {"accepted": fresh, "duplicates": dup}).encode())

    return Handler
