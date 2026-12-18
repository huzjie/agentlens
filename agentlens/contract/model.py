"""Span / Trace 数据模型与父子关系重建。

内部模型对齐 OTLP 的字段名（traceId / spanId / parentSpanId / startTimeUnixNano），
只用统一小写十六进制、纳秒整数时间戳 —— 与 JSON 的 camelCase 一致，
不引入「内部一套、线上一套」的转换层。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Iterable, List, Optional, Tuple


class SpanKind(str, Enum):
    """与 OTLP SpanKind 枚举一致（数值可互换）。"""

    UNSPECIFIED = "unspecified"
    INTERNAL = "internal"
    SERVER = "server"
    CLIENT = "client"
    PRODUCER = "producer"
    CONSUMER = "consumer"

    @classmethod
    def from_otlp(cls, value: Any) -> "SpanKind":
        if isinstance(value, cls):
            return value
        if isinstance(value, int):
            return {0: cls.UNSPECIFIED, 1: cls.INTERNAL, 2: cls.SERVER,
                    3: cls.CLIENT, 4: cls.PRODUCER, 5: cls.CONSUMER}.get(value, cls.UNSPECIFIED)
        text = str(value or "").strip().lower()
        for item in cls:
            if item.value == text or item.name.lower() == text:
                return item
        return cls.UNSPECIFIED

    def to_otlp(self) -> int:
        return {"unspecified": 0, "internal": 1, "server": 2, "client": 3,
                "producer": 4, "consumer": 5}[self.value]


class StatusCode(str, Enum):
    UNSET = "unset"
    OK = "ok"
    ERROR = "error"

    @classmethod
    def from_otlp(cls, value: Any) -> "StatusCode":
        if isinstance(value, cls):
            return value
        if isinstance(value, int):
            return {0: cls.UNSET, 1: cls.OK, 2: cls.ERROR}.get(value, cls.UNSET)
        text = str(value or "").strip().lower()
        for item in cls:
            if item.value == text:
                return item
        return cls.UNSET

    def to_otlp(self) -> int:
        return {"unset": 0, "ok": 1, "error": 2}[self.value]


@dataclass
class Span:
    """一个 OTLP span 的扁平表示。descriptive 是 ORM 式的描述性字段。

    `kind` / `status_code` 写成 Optional——本意是「字符串或枚举都接受」。
    这不是偷懒，而是因为**用位置参数构造时很容易漏传 status_code**：
    一旦把它误传成 attributes，整条 span 的属性就错位了（13 个位置参数，
    排第 8 的 status_code 是最常被忘的那个）。用 None 兜底 + 归一化，
    比在 30 处调用点里逐个查参数顺序可靠得多。
    """

    trace_id: str
    span_id: str
    parent_span_id: str = ""
    name: str = ""
    kind: Optional[SpanKind] = SpanKind.INTERNAL
    start_ns: int = 0
    end_ns: int = 0
    status_code: Optional[StatusCode] = StatusCode.UNSET
    status_message: str = ""
    attributes: Dict[str, Any] = field(default_factory=dict)
    events: List[Dict[str, Any]] = field(default_factory=list)
    resource: Dict[str, Any] = field(default_factory=dict)
    scope: str = ""

    def __post_init__(self) -> None:
        self.kind = SpanKind.from_otlp(self.kind) if self.kind is not None else SpanKind.INTERNAL
        if self.status_code is None:
            self.status_code = StatusCode.UNSET
        elif not isinstance(self.status_code, StatusCode):
            self.status_code = StatusCode.from_otlp(self.status_code)
        if self.attributes is None:
            self.attributes = {}
        if self.events is None:
            self.events = []
        if self.resource is None:
            self.resource = {}

    # ---- 计算属性 ----
    @property
    def duration_ns(self) -> int:
        return max(0, self.end_ns - self.start_ns)

    @property
    def duration_ms(self) -> float:
        return self.duration_ns / 1_000_000.0

    @property
    def operation(self) -> str:
        return str(self.attributes.get("gen_ai.operation.name", "") or "")

    @property
    def is_root(self) -> bool:
        return not self.parent_span_id

    @property
    def failed(self) -> bool:
        return self.status_code is StatusCode.ERROR or "error.type" in self.attributes

    @property
    def error_type(self) -> str:
        return str(self.attributes.get("error.type", "") or "")

    @property
    def service(self) -> str:
        return str(self.resource.get("service.name", "") or "")

    # ---- 序列化 ----
    def to_dict(self) -> Dict[str, Any]:
        return {
            "traceId": self.trace_id,
            "spanId": self.span_id,
            "parentSpanId": self.parent_span_id,
            "name": self.name,
            "kind": self.kind.value,
            "startTimeUnixNano": self.start_ns,
            "endTimeUnixNano": self.end_ns,
            "status": {"code": self.status_code.value, "message": self.status_message},
            "attributes": {k: _plain(v) for k, v in self.attributes.items()},
            "events": self.events,
            "resource": dict(self.resource),
            "scope": self.scope,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Span":
        return cls(
            trace_id=str(data.get("traceId", "")),
            span_id=str(data.get("spanId", "")),
            parent_span_id=str(data.get("parentSpanId", "") or ""),
            name=str(data.get("name", "")),
            kind=SpanKind.from_otlp(data.get("kind", "internal")),
            start_ns=int(data.get("startTimeUnixNano", 0) or 0),
            end_ns=int(data.get("endTimeUnixNano", 0) or 0),
            status_code=StatusCode.from_otlp(
                (data.get("status") or {}).get("code", "unset")
                if isinstance(data.get("status"), dict) else data.get("status", "unset")),
            status_message=str((data.get("status") or {}).get("message", "")
                               if isinstance(data.get("status"), dict) else ""),
            attributes=dict(data.get("attributes") or {}),
            events=list(data.get("events") or []),
            resource=dict(data.get("resource") or {}),
            scope=str(data.get("scope", "")),
        )


def _plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


@dataclass
class Trace:
    """一条 trace：按 trace_id 聚合的 span 集合 + 重建好的父子关系。"""

    trace_id: str
    spans: List[Span]
    roots: List[Span] = field(default_factory=list)
    children: Dict[str, List[str]] = field(default_factory=dict)
    orphans: List[str] = field(default_factory=list)

    @property
    def start_ns(self) -> int:
        return min((s.start_ns for s in self.spans), default=0)

    @property
    def end_ns(self) -> int:
        return max((s.end_ns for s in self.spans), default=0)

    @property
    def duration_ms(self) -> float:
        return max(0, self.end_ns - self.start_ns) / 1_000_000.0

    @property
    def root(self) -> Optional[Span]:
        if not self.roots:
            return None
        # 根 Span 可能不止一个（多入口），取最早开始的
        return min(self.roots, key=lambda s: s.start_ns)

    @property
    def services(self) -> List[str]:
        return sorted({s.service for s in self.spans if s.service})

    def descendants(self, span_id: str) -> List[Span]:
        index = {s.span_id: s for s in self.spans}
        out: List[Span] = []
        stack = list(self.children.get(span_id, []))
        while stack:
            sid = stack.pop()
            span = index.get(sid)
            if span is None:
                continue
            out.append(span)
            stack.extend(self.children.get(sid, []))
        return out

    def ascii_tree(self) -> str:
        """把 trace 画成缩进树（CLI `tree` 子命令用）。"""
        index = {s.span_id: s for s in self.spans}
        lines: List[str] = []

        def walk(span: Span, depth: int) -> None:
            pad = "  " * depth
            label = "%s %s" % (span.name or "(unnamed)", _dur(span.duration_ms))
            if span.failed:
                label += " [ERR]"
            lines.append(pad + label)
            kids = sorted(self.children.get(span.span_id, []),
                          key=lambda i: index[i].start_ns if i in index else 0)
            for kid in kids:
                if kid in index:
                    walk(index[kid], depth + 1)

        for root in sorted(self.roots, key=lambda s: s.start_ns):
            walk(root, 0)
        return "\n".join(lines) or "(empty trace)"


def _dur(ms: float) -> str:
    if ms >= 1000:
        return "%.2fs" % (ms / 1000.0)
    return "%.1fms" % ms


def build_hierarchy(spans: Iterable[Span]) -> Tuple[List[Span], Dict[str, List[str]], List[str]]:
    """重建 parent -> children 关系。

    孤儿规则：parent_span_id 指向不存在的 span，视为孤儿并记进 orphans；
    在 `Trace` 视图里孤儿**不会**被挂成根 —— 它们属于缺失的上游，
    算成根会把「上游丢失」伪装成「独立入口」。
    """
    items = list(spans)
    ids = {s.span_id for s in items}
    children: Dict[str, List[str]] = {}
    roots: List[Span] = []
    orphans: List[str] = []
    for s in items:
        if not s.parent_span_id:
            roots.append(s)
        elif s.parent_span_id in ids:
            children.setdefault(s.parent_span_id, []).append(s.span_id)
        else:
            orphans.append(s.span_id)
    return roots, children, orphans


def make_trace(trace_id: str, spans: Iterable[Span]) -> Trace:
    items = list(spans)
    roots, children, orphans = build_hierarchy(items)
    return Trace(trace_id, items, roots, children, orphans)
