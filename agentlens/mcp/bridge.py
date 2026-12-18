"""MCP stdio 桥：转发 JSON-RPC 行，**顺手把每一行解码成 span**。

为什么要有桥：Claude Desktop / IDE 这类客户端只会说 stdio 的 MCP。
想看它们的 trace，最省事的办法是在中间放一个 stdio 桥：
  stdin(父进程) -> 桥 -> 子进程(MCP server) -> 桥 -> stdout(父进程)
桥不改消息语义（原样转发，**保留 `params._meta`**），只观察；
观察到的内容落成 JSONL（可选），再用 `agentlens ingest` 进库。

三条铁律：
  1. **stdout 只有协议帧**。日志一律走 stderr，否则客户端会被非 JSON 行噎死。
  2. **桥不吞行**：上下行都原样透传，哪怕解析失败。
  3. 请求 id → 发起时间 的表用来算 `tools/call` 的往返延迟；请求 id 是
     JSON-RPC 的数字/字符串，**转成字符串做键**（不能直接当 dict 键，
     类型混用会查不到）。

stdio 桥的观测粒度是「请求-响应」：一个请求对应一条 CLIENT span，
响应回来时结束它。SERVER 侧的那条由服务端自己的埋点产出（见 observe.py）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional, TextIO

from ..contract.model import Span, SpanKind, StatusCode
from ..contract.trace_context import TraceContext, new_span_id, new_trace_id
from ..semconv.attributes import A
from .propagate import extract, inject

# 这些方法带 target（tool / resource / prompt 名）：(参数键, 是否工具调用)
_TARGETED = {
    "tools/call": ("name", True),
    "tools/list": ("", False),
    "resources/read": ("uri", False),
    "prompts/get": ("name", False),
}


def target_of(message: Dict[str, Any]) -> str:
    method = str(message.get("method", ""))
    spec = _TARGETED.get(method)
    if not spec or not spec[0]:
        return ""
    params = message.get("params") or {}
    return str(params.get(spec[0], "") or "")


def _operation_of(method: str) -> str:
    return "execute_tool" if method == "tools/call" else ""


def _span_name(method: str, msg: Dict[str, Any]) -> str:
    target = target_of(msg)
    return "%s %s" % (method, target) if target else str(method)


def _classify_rpc_error(code: Any) -> str:
    """把 JSON-RPC 错误码映射成低基数的 error.type（规范要求低基数）。"""
    try:
        n = int(code)
    except (TypeError, ValueError):
        return "jsonrpc_error"
    if n == -32601:
        return "method_not_found"
    if n == -32602:
        return "invalid_params"
    if n == -32001:
        return "unknown_tool"
    if n == -32603:
        return "internal_error"
    return "jsonrpc_%d" % n if n < 0 else "jsonrpc_error"


def _parse(text: str) -> Optional[Dict[str, Any]]:
    try:
        obj = json.loads(text)
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


class McpStdioBridge:
    """把「父进程 ↔ 子进程」的 stdio 转发变成可观察的。

    observe: 回调 `observe(direction, message, spans)`；direction 是 "c2s"/"s2c"。
    """

    def __init__(self, command: List[str], *, service: str = "mcp-bridge",
                 observe: Optional[Callable[[str, Dict[str, Any], List[Span]], None]] = None,
                 cwd: Optional[str] = None,
                 env: Optional[Dict[str, str]] = None,
                 root_context: Optional[TraceContext] = None) -> None:
        self.command = list(command)
        self.service = service
        self.observe = observe
        self.cwd = cwd
        self.env = env
        self.root_context = root_context
        self._proc: Optional[subprocess.Popen] = None
        self._pending: Dict[str, Span] = {}          # 请求 id -> span
        self._outbound_ctx: Dict[str, TraceContext] = {}

    # ------------------------------------------------------------------ 运行
    def run(self, stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout,
            stderr: TextIO = sys.stderr) -> int:
        """阻塞运行直到子进程退出。返回子进程退出码。"""
        kwargs: Dict[str, Any] = {
            "stdin": subprocess.PIPE, "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE, "cwd": self.cwd, "text": True,
            "encoding": "utf-8", "errors": "replace", "bufsize": 1,
        }
        if self.env:
            kwargs["env"] = {**os.environ, **self.env}
        self._proc = subprocess.Popen(self.command, **kwargs)

        t_out = threading.Thread(target=self._pump_child, args=(stdout,),
                                 daemon=True)
        t_err = threading.Thread(target=self._pump_stderr, args=(stderr,),
                                 daemon=True)
        t_out.start()
        t_err.start()

        try:
            for line in stdin:
                self._forward(line)
        except KeyboardInterrupt:
            pass
        finally:
            try:
                if self._proc.stdin:
                    self._proc.stdin.close()
            except (OSError, ValueError):
                pass
        try:
            self._proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self._proc.kill()
        return self._proc.returncode if self._proc.returncode is not None else 1

    def _forward(self, line: str) -> None:
        text = line.rstrip("\r\n")
        if not text.strip():
            return
        msg = _parse(text)
        if msg is not None:
            self._observe_client_to_server(msg)
        if self._proc is not None and self._proc.stdin is not None:
            try:
                self._proc.stdin.write(text + "\n")
                self._proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                pass

    def _pump_child(self, stdout: TextIO) -> None:
        assert self._proc is not None
        for line in self._proc.stdout or []:
            msg = _parse(line.rstrip("\r\n"))
            if msg is not None:
                self._observe_server_to_client(msg)
            try:
                stdout.write(line)
                stdout.flush()
            except (BrokenPipeError, OSError, ValueError):
                break

    def _pump_stderr(self, stderr: TextIO) -> None:
        for line in self._proc.stderr or []:
            try:
                stderr.write(line)
                stderr.flush()
            except (BrokenPipeError, OSError, ValueError):
                break

    # ------------------------------------------------------------------ 观察
    def _emit(self, direction: str, message: Dict[str, Any],
              spans: List[Span]) -> None:
        if self.observe is None:
            return
        try:
            self.observe(direction, message, spans)
        except Exception:      # noqa: BLE001 - 回调失败不能影响转发
            pass

    def _observe_client_to_server(self, msg: Dict[str, Any]) -> None:
        method = msg.get("method")
        req_id = msg.get("id")
        spans: List[Span] = []
        if method and req_id is not None:
            key = str(req_id)
            ctx_in = extract(msg)
            base = ctx_in or (self.root_context.with_span()
                              if self.root_context else
                              TraceContext(new_trace_id(), new_span_id()))
            # 父级：`_meta` 里给的调用方 span，或环境父的 span，或根（空）
            parent_id = ctx_in.span_id if ctx_in is not None else ""
            span = Span(trace_id=base.trace_id, span_id=new_span_id(),
                        parent_span_id=parent_id,
                        name=_span_name(method, msg), kind=SpanKind.CLIENT,
                        start_ns=time.time_ns(),
                        attributes={"mcp.method.name": str(method),
                                    A.OPERATION_NAME: _operation_of(method)})
            target = target_of(msg)
            if target and method == "tools/call":
                span.attributes[A.TOOL_NAME] = target
            if msg.get("jsonrpc"):
                span.attributes["jsonrpc.version"] = str(msg["jsonrpc"])
            self._pending[key] = span
            self._outbound_ctx[key] = TraceContext(
                span.trace_id, span.span_id, 1)
            spans.append(span)
        self._emit("c2s", msg, spans)

    def _observe_server_to_client(self, msg: Dict[str, Any]) -> None:
        spans: List[Span] = []
        if "result" in msg or "error" in msg:
            req_id = msg.get("id")
            key = str(req_id) if req_id is not None else ""
            span = self._pending.pop(key, None)
            if span is not None:
                span.end_ns = time.time_ns()
                self._finish_response(span, msg)
                spans.append(span)
            self._outbound_ctx.pop(key, None)
        self._emit("s2c", msg, spans)

    def _finish_response(self, span: Span, msg: Dict[str, Any]) -> None:
        if "error" in msg and msg["error"] is not None:
            err = msg["error"] if isinstance(msg["error"], dict) else {}
            span.status_code = StatusCode.ERROR
            span.attributes[A.ERROR_TYPE] = _classify_rpc_error(
                err.get("code", "jsonrpc_error"))
            span.status_message = str(err.get("message", "") or "")
            return
        result = msg.get("result")
        if isinstance(result, dict):
            if result.get("isError"):
                span.status_code = StatusCode.ERROR
                span.attributes[A.ERROR_TYPE] = "tool_error"
                return
            meta = result.get("_meta")
            if isinstance(meta, dict):
                info = meta.get("io.modelcontextprotocol/serverInfo")
                if isinstance(info, dict) and info.get("name"):
                    span.attributes["mcp.server.name"] = str(info["name"])
        span.status_code = StatusCode.OK

    # ------------------------------------------------------------------ 工具
    def child_meta_for(self, key: str) -> Optional[Dict[str, str]]:
        """某请求应注入给子进程的 `_meta`（出站注入用）。"""
        ctx = self._outbound_ctx.get(key)
        return ctx.to_meta() if ctx else None

    def outgoing(self, message: Dict[str, Any]) -> Dict[str, Any]:
        """给 message 注入本桥为它生成的出站上下文（如果已有）。"""
        key = str(message.get("id"))
        ctx = self._outbound_ctx.get(key)
        if ctx is None:
            return message
        return inject(message, ctx)
