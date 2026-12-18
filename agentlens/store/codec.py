"""属性编解码：OTLP 给的是嵌套结构，SQLite 存的是 JSON 文本。

  - `canonical_span_json` 用于**去重键**：同一条 span 在两次上报里
    只有属性键顺序可能不同，必须规范化后再哈希，否则永远判重失败。
  - `decode_attrs` 要处理旧数据里没有 JSON 的裸字符串（宽容读）。
"""
from __future__ import annotations

import json
from typing import Any, Dict

from ..contract.canonical import canonical_json, content_hash


def encode_attrs(attrs: Dict[str, Any]) -> str:
    return canonical_json(attrs or {})


def decode_attrs(text: Any) -> Dict[str, Any]:
    if isinstance(text, dict):
        return dict(text)
    if not text:
        return {}
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def canonical_span_json(span) -> str:
    """用于去重的规范化表示：值相同、键序无关。"""
    return content_hash(span.to_dict())
