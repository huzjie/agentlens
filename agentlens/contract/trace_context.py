"""W3C Trace Context 与 MCP `_meta` 透传。

规范：https://www.w3.org/TR/trace-context/
traceparent = version "-" trace-id "-" parent-id "-" trace-flags
  version   2 位十六进制，当前为 00（ff 非法）
  trace-id  32 位十六进制，不能全 0
  parent-id 16 位十六进制，不能全 0
  flags     2 位十六进制，bit 0 = sampled

重要：在 MCP 场景里 trace 上下文放在 JSON-RPC `params._meta` 里，
而不是 HTTP header —— 因为 stdio / Streamable HTTP 都能带 `_meta`，
而 HTTP header 在 stdio 传输上根本不存在。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from .errors import TraceContextError

# 低层级 MCP 透传用的固定键。SEP-414 规定这三个键**不加 DNS 前缀**，
# 以便跨 SDK / 网关做同名关联。
META_TRACEPARENT = "traceparent"
META_TRACESTATE = "tracestate"
META_BAGGAGE = "baggage"
_TRACE_KEYS = (META_TRACEPARENT, META_TRACESTATE, META_BAGGAGE)

_HEX32 = re.compile(r"^[0-9a-f]{32}$")
_HEX16 = re.compile(r"^[0-9a-f]{16}$")
_HEX2 = re.compile(r"^[0-9a-f]{2}$")
_ZERO_32 = "0" * 32
_ZERO_16 = "0" * 16


def new_trace_id() -> str:
    return os.urandom(16).hex()


def new_span_id() -> str:
    return os.urandom(8).hex()


@dataclass
class TraceContext:
    trace_id: str
    span_id: str
    flags: int = 1
    tracestate: str = ""
    baggage: str = ""

    @property
    def sampled(self) -> bool:
        return bool(self.flags & 0x01)

    def with_span(self, span_id: Optional[str] = None) -> "TraceContext":
        """生成一个子 span 的上下文（同一 trace、新 span id）。"""
        return TraceContext(self.trace_id, span_id or new_span_id(),
                            self.flags, self.tracestate, self.baggage)

    def to_meta(self) -> Dict[str, str]:
        """写入 MCP `params._meta` 的三元组。"""
        out = {META_TRACEPARENT: self.to_traceparent()}
        if self.tracestate:
            out[META_TRACESTATE] = self.tracestate
        if self.baggage:
            out[META_BAGGAGE] = self.baggage
        return out

    def to_traceparent(self) -> str:
        return format_traceparent(self.trace_id, self.span_id, self.flags)

    def to_headers(self) -> Dict[str, str]:
        """标准的 HTTP 传播头。"""
        out = {"traceparent": self.to_traceparent()}
        if self.tracestate:
            out["tracestate"] = self.tracestate
        if self.baggage:
            out["baggage"] = self.baggage
        return out


def format_traceparent(trace_id: str, span_id: str, flags: int = 1) -> str:
    _require_id(trace_id, 32)
    _require_id(span_id, 16)
    if not 0 <= flags <= 255:
        raise TraceContextError("trace-flags 越界：%r" % flags)
    return "00-%s-%s-%02x" % (trace_id, span_id, flags)


def _require_id(val: str, n: int) -> None:
    pattern = _HEX32 if n == 32 else _HEX16
    if not isinstance(val, str) or not pattern.match(val):
        raise TraceContextError("id 必须是 %d 位小写十六进制：%r" % (n, val))
    if val == ("0" * n):
        raise TraceContextError("id 不能全 0")


def parse_traceparent(value: str) -> Tuple[str, str, int]:
    """解析 traceparent，返回 (trace_id, span_id, flags)。

    兼容 futures（version > 00 时后面可以多出字段，但前 4 段必须合法）。
    任何非法输入都抛 TraceContextError —— 分布式上下文里「差不多能用」
    比直接拒绝更危险，会把 trace 挂到错误的父节点上。
    """
    if not isinstance(value, str) or not value:
        raise TraceContextError("traceparent 为空")
    parts = value.strip().split("-")
    if len(parts) < 4:
        raise TraceContextError("traceparent 段数不足：%r" % value)
    version = parts[0]
    if not _HEX2.match(version):
        raise TraceContextError("version 非法：%r" % version)
    if version == "ff":
        raise TraceContextError("version=ff 被规范禁止")
    if version == "00" and (len(parts) != 4 or "-" in parts[3]):
        raise TraceContextError("version=00 时必须恰好 4 段")
    trace_id, parent_id, flags_hex = parts[1], parts[2], parts[3]
    if not _HEX32.match(trace_id) or trace_id == _ZERO_32:
        raise TraceContextError("trace-id 非法：%r" % trace_id)
    if not _HEX16.match(parent_id) or parent_id == _ZERO_16:
        raise TraceContextError("parent-id 非法：%r" % parent_id)
    if not _HEX2.match(flags_hex):
        raise TraceContextError("trace-flags 非法：%r" % flags_hex)
    return trace_id, parent_id, int(flags_hex, 16)


def parse_meta(meta: Optional[Dict[str, str]]) -> Optional[TraceContext]:
    """从 MCP `_meta` 里取 TraceContext；没有 traceparent 则返回 None。"""
    meta = meta or {}
    tp = meta.get(META_TRACEPARENT)
    if not tp:
        return None
    trace_id, parent_id, flags = parse_traceparent(tp)
    return TraceContext(trace_id, parent_id, flags,
                        str(meta.get(META_TRACESTATE, "") or ""),
                        str(meta.get(META_BAGGAGE, "") or ""))


def extract_meta(meta: Optional[Dict[str, str]]) -> Optional[TraceContext]:
    """同 parse_meta，但容忍非法值（返回 None 而不是抛）。"""
    try:
        return parse_meta(meta)
    except TraceContextError:
        return None


def clamp_tracestate(value: str, limit: int = 512) -> str:
    """tracestate 过长时按逗号从右往左截，保留最近的（规范建议上限 512 字节）。"""
    text = (value or "").strip()
    if len(text) <= limit:
        return text
    items = [p.strip() for p in text.split(",") if p.strip()]
    kept = []
    total = 0
    for item in reversed(items):
        extra = len(item) + (1 if kept else 0)
        if total + extra > limit:
            break
        kept.append(item)
        total += extra
    kept.reverse()
    return ",".join(kept)
