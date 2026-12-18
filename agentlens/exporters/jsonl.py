"""JSONL 导出 / 导入。

导出格式：一行一个 span（扁平 dict，键与 OTLP JSON 一致，见 Span.to_dict）。
导入时容忍 OTLP 的 resourceSpans 结构——一行一个 payload 也行。
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Iterable, Optional, Tuple

from ..collector.jsonl import read_jsonl
from ..collector.otlp import decode_payload
from ..contract.model import Span


def export_jsonl(spans: Iterable[Span]) -> str:
    lines: List[str] = []
    for span in spans:
        lines.append(json.dumps(span.to_dict(), ensure_ascii=False, default=str))
    return "\n".join(lines) + ("\n" if lines else "")


def import_jsonl(text: str) -> Tuple[List[Span], List[str]]:
    """读 JSONL 文本 -> Span 列表 + 坏行描述。"""
    records, bad = read_jsonl(text)
    spans: List[Span] = []
    for rec in records:
        try:
            if "resourceSpans" in rec or "spanId" in rec or "traceId" in rec:
                spans.extend(decode_payload(rec))
            else:
                spans.append(Span.from_dict(rec))
        except Exception as exc:      # noqa: BLE001
            bad.append("解码失败：%s" % exc)
    return spans, bad
