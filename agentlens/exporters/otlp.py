"""导出成 OTLP JSON（ExportTraceServiceRequest）。

与 collector/otlp.py 的 encode_payload 是同一个函数 —— 不要在这里
再写一份编码逻辑，否则「导入导出」不对称（round-trip 必丢字段）。
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from ..collector.otlp import encode_payload
from ..contract.model import Span


def export_otlp(spans: Iterable[Span], *, service: str = "agentlens",
                version: str = "1.0.0",
                resource: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return encode_payload(list(spans), scope="agentlens", version=version,
                          resource=resource)


def export_otlp_json(spans: Iterable[Span], *, indent: int = 2) -> str:
    import json

    return json.dumps(export_otlp(spans), ensure_ascii=False,
                      indent=indent, default=str)
