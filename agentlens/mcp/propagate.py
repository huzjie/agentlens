"""MCP `_meta` 上的 trace 上下文透传（SEP-414）。

为什么不放 HTTP header：MCP 有 stdio 与 Streamable HTTP 两种传输，
header 只在后一种存在；而 JSON-RPC 的 `params._meta` 两种都有、且
stdio 桥原样转发就能带到子进程 —— 跨进程不依赖网络栈。

三个键**不加 DNS 前缀**（traceparent / tracestate / baggage）是 SEP-414
的规定：「让跨 SDK / 网关的分布式追踪能相关起来」。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..contract.trace_context import (
    TraceContext, parse_meta, META_BAGGAGE, META_TRACEPARENT, META_TRACESTATE,
    clamp_tracestate,
)
from ..contract.errors import TraceContextError

_TRACE_KEYS = (META_TRACEPARENT, META_TRACESTATE, META_BAGGAGE)


def _params_of(message: Any) -> Optional[Dict[str, Any]]:
    if isinstance(message, dict):
        params = message.get("params")
        if isinstance(params, dict):
            return params
        # 有些 SDK 把 _meta 挂在顶层（非 JSON-RPC 的轻量协议）
        meta = message.get("_meta")
        if isinstance(meta, dict):
            return message
    return None


def inject(message: Dict[str, Any], context: TraceContext) -> Dict[str, Any]:
    """把 trace 上下文写进消息的 params._meta，返回同一个对象（就地修改）。

    注意：**baggage 可能泄露到第三方服务**。TypeScript SDK 的建议是只注册
    W3CTraceContextPropagator —— 所以我们只在 context.baggage 明确非空时写入，
    且不在 trace 上下文里自动塞任何用户标识。
    """
    params = _params_of(message)
    if params is None:
        message.setdefault("params", {})
        params = message["params"]
    meta = params.get("_meta")
    if not isinstance(meta, dict):
        meta = {}
        params["_meta"] = meta
    meta[META_TRACEPARENT] = context.to_traceparent()
    if context.tracestate:
        meta[META_TRACESTATE] = clamp_tracestate(context.tracestate)
    if context.baggage:
        meta[META_BAGGAGE] = context.baggage
    return message


def extract(message: Dict[str, Any]) -> Optional[TraceContext]:
    """从入站消息的 params._meta 取 TraceContext；没有/非法返回 None。"""
    params = _params_of(message)
    if params is None:
        return None
    meta = params.get("_meta")
    if not isinstance(meta, dict):
        return None
    try:
        return parse_meta(meta)
    except TraceContextError:
        return None


def strip(message: Dict[str, Any]) -> Dict[str, Any]:
    """移除 trace 上下文（用于「不要透传给不可信第三方」的场景）。"""
    params = _params_of(message)
    if params is not None:
        meta = params.get("_meta")
        if isinstance(meta, dict):
            for key in _TRACE_KEYS:
                meta.pop(key, None)
    return message


def has_trace(message: Dict[str, Any]) -> bool:
    params = _params_of(message)
    if params is None:
        return False
    meta = params.get("_meta")
    return isinstance(meta, dict) and bool(meta.get(META_TRACEPARENT))


def sanitize_for_export(message: Dict[str, Any]) -> Dict[str, Any]:
    """返回一份去掉 trace 上下文的副本（不改原对象）。"""
    import copy

    clone = copy.deepcopy(message)
    return strip(clone)
