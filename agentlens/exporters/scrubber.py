"""内容擦除：把「内容型（Opt-In）属性」换成不可逆的哈希或直接删掉。

语义约定里，`gen_ai.input.messages` / `output.messages` / `system_instructions`
/ 工具参数 / 工具结果都是 **Opt-In**（默认不采集，可能含个人数据）。
但现实中大量埋点（尤其 AI SDK 的默认行为）把它们带了出来。

这里做的是「出口守卫」：在导出到基础设施后端前过一遍 scrubber。
  - policy = "drop"    ：删掉所有内容型属性（默认，推荐用于基础设施后端）
  - policy = "hash"    ：替换成 sha256 前 16 位（可做「同一 prompt 是否重复」
                          分析，但不可逆）
  - policy = "allow"   ：不处理（仅限调试 / 已确认合规的评测库）

关键设计：**按属性能删的，删；按事件能删的，删**。GenAI 的 input/output
有时在 span 的 events 里（gen_ai.client.inference.operation.details），
两处都得过。
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..semconv.attributes import CONTENT_KEYS
from ..contract.model import Span

DEFAULT_POLICY = "drop"

# 这些 event 名属于「推理详情」，携带 input/output 内容
_CONTENT_EVENTS = frozenset({
    "gen_ai.client.inference.operation.details",
    "gen_ai.request.details",
})


@dataclass
class ContentScrubber:
    policy: str = DEFAULT_POLICY
    extra_keys: Tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if self.policy not in ("drop", "hash", "allow"):
            raise ValueError("policy 必须是 drop/hash/allow：%r" % self.policy)

    @property
    def keys(self) -> frozenset:
        return CONTENT_KEYS | frozenset(self.extra_keys)

    def clean_value(self, value: Any) -> Any:
        if self.policy == "allow":
            return value
        if self.policy == "hash":
            import json

            raw = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
            return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
        return None     # drop

    def scrub(self, span: Span) -> Span:
        attrs = span.attributes
        for key in list(attrs.keys()):
            if key in self.keys:
                if self.policy == "drop":
                    attrs.pop(key, None)
                else:
                    attrs[key] = self.clean_value(attrs[key])
        events: List[Dict[str, Any]] = []
        for event in span.events or []:
            if not isinstance(event, dict):
                continue
            if event.get("name") in _CONTENT_EVENTS:
                if self.policy == "drop":
                    continue
                event = dict(event)
                eattrs = dict(event.get("attributes") or {})
                for key in list(eattrs.keys()):
                    if key in self.keys:
                        eattrs[key] = self.clean_value(eattrs[key])
                event["attributes"] = eattrs
            events.append(event)
        span.events = events
        return span


def scrub_spans(spans: Iterable[Span], policy: str = DEFAULT_POLICY,
                extra_keys: Tuple[str, ...] = ()) -> List[Span]:
    scrubber = ContentScrubber(policy, extra_keys)
    return [scrubber.scrub(span) for span in spans]


def count_content_keys(spans: Iterable[Span]) -> int:
    """统计多少条 span 带着内容型属性（用于「你的埋点泄露了内容吗」检查）。"""
    n = 0
    for span in spans:
        if any(k in span.attributes for k in CONTENT_KEYS):
            n += 1
        if any(isinstance(e, dict) and e.get("name") in _CONTENT_EVENTS
               for e in span.events or []):
            n += 1
    return n
