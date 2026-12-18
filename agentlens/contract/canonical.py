"""规范化 JSON 与内容哈希。

摘要必须与键顺序、空白、平台无关，否则同一份数据在两台机器上会算出不同的指纹。
"""
from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_json(obj: Any) -> str:
    """按键排序、紧凑分隔符、保留 UTF-8 的规范化 JSON。"""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, default=str)


def content_hash(obj: Any) -> str:
    """对象的内容寻址哈希（sha256 十六进制）。"""
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()
