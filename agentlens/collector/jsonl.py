"""JSONL 读写：一行一个 span，坏行跳过并计数（不整批丢）。

行首的 BOM 要吞掉：Windows 上记事本存的文件常常带 BOM，
不处理会让第一行的键名变成 '\ufeff{"traceId"'，json.loads 直接炸。
"""
from __future__ import annotations

import json
from typing import Any, Dict, Iterable, Iterator, List, Tuple


def read_jsonl(text: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """返回 (记录列表, 坏行描述)。"""
    records: List[Dict[str, Any]] = []
    bad: List[str] = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.lstrip("\ufeff").strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError as exc:
            bad.append("第 %d 行：%s" % (lineno, exc))
            continue
        if isinstance(obj, dict):
            records.append(obj)
        else:
            bad.append("第 %d 行：不是对象（%s）" % (lineno, type(obj).__name__))
    return records, bad


def write_jsonl(records: Iterable[Dict[str, Any]]) -> str:
    return "\n".join(json.dumps(r, ensure_ascii=False, default=str)
                     for r in records) + ("\n" if records else "")
