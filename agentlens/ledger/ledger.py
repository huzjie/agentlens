"""账本：把账目行按「关闭的周期」归档成带哈希链的 JSONL。

一个周期 = 一个 close（也允许 open 未关闭的账本：不允许，**只收关闭账本**，
这是审计的基本纪律 —— 未关闭的账本随时可以改，没法审计）。

文件格式（`ledger.jsonl`，一行一条记录）：
    {"seq":0,"ts":"2026-12-01","prev":"000…0","meta":{"period":"2026-12"},
     "entries":[{...账目行...}],"digest":"<64hex>"}
`digest` 覆盖除自身外的全部字段。第 n 条的 `prev` 必须等于第 n-1 条的
`digest`，第一条的 `prev` 是 GENESIS（全 0）。

为什么不用数据库：账本要「拿走就能验」—— 一个文件就能自证，不需要装
任何东西。验链只要 sha256，任何工具都能复算。
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import hashchain
from .errors import LedgerError, LedgerParseError

LEDGER_FILENAME = "ledger.jsonl"
FORMAT_VERSION = "ledger/v1"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_ledger(path: str) -> List[Dict[str, Any]]:
    """读账本文件。空行 / 注释行跳过；非法 JSON 抛 LedgerParseError。"""
    if not os.path.exists(path):
        return []
    records: List[Dict[str, Any]] = []
    with open(path, encoding="utf-8") as f:
        for lineno, raw in enumerate(f, 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            try:
                rec = json.loads(line)
            except ValueError as exc:
                raise LedgerParseError("%s 第 %d 行不是合法 JSON：%s"
                                       % (path, lineno, exc))
            if not isinstance(rec, dict) or "entries" not in rec:
                raise LedgerParseError("%s 第 %d 行不是账本记录" % (path, lineno))
            records.append(rec)
    return records


def write_ledger(path: str, records: List[Dict[str, Any]]) -> None:
    """整文件写回（先写临时文件再 rename，避免写一半把账本写坏）。"""
    if os.path.dirname(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False, sort_keys=True,
                               separators=(",", ":")) + "\n")
    os.replace(tmp, path)


def append_record(path: str, record: Dict[str, Any]) -> None:
    """追加一条（必须已经 seal）。"""
    if not record.get("digest"):
        raise LedgerError("记录未 seal，不能入账本")
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(record, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":")) + "\n")


def next_seq(records: List[Dict[str, Any]]) -> int:
    return len(records)


def head_digest(records: List[Dict[str, Any]]) -> str:
    return str(records[-1].get("digest") or hashchain.GENESIS) if records else hashchain.GENESIS


def close_period(path: str, period: str, entries: List[Dict[str, Any]],
                 *, ts: Optional[str] = None,
                 meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """关闭一个周期：把 entries 归档成一条记录并 seal 后追加。

    幂等性：同一个 period 重复 close 会**追加新记录**而不是覆盖 ——
    账本只增不改（append-only）。调用方用 `has_period` 防重复。
    """
    records = read_ledger(path)
    seq = next_seq(records)
    prev = head_digest(records)
    base_meta = {"period": period, "format": FORMAT_VERSION,
                 "count": len(entries)}
    if meta:
        base_meta.update(meta)
    record = hashchain.build_record(seq, entries, prev=prev,
                                    ts=ts or _now_iso(), meta=base_meta)
    hashchain.seal(record)
    append_record(path, record)
    return record


def has_period(records: List[Dict[str, Any]], period: str) -> bool:
    return any((r.get("meta") or {}).get("period") == period for r in records)


def verify_ledger(path: str) -> Dict[str, Any]:
    """验账本：链完整 + 记录内每条 entry 成本可解析为 Decimal。"""
    try:
        records = read_ledger(path)
    except LedgerParseError as exc:
        return {"ok": False, "count": 0, "errors": [str(exc)], "head": ""}
    report = hashchain.verify_chain(records)
    errors = list(report["errors"])
    for index, rec in enumerate(records):
        for entry in rec.get("entries") or []:
            try:
                float(str(entry.get("cost")))
            except (TypeError, ValueError):
                errors.append("第 %d 条记录 cost 不可解析：%r" % (index, entry.get("cost")))
    report["errors"] = errors
    report["ok"] = not errors
    return report


def ledger_totals(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """跨记录汇总：总成本（Decimal 字符串）+ 条目数 + 模型分布。"""
    from .nano import amount_str, quantize, to_decimal

    total = to_decimal(0)
    by_model: Dict[str, Any] = {}
    by_operation: Dict[str, Any] = {}
    count = 0
    for rec in records:
        for entry in rec.get("entries") or []:
            cost = to_decimal(entry.get("cost", 0))
            total += cost
            count += 1
            model = str(entry.get("model") or "unknown")
            by_model[model] = by_model.get(model, to_decimal(0)) + cost
            op = str(entry.get("operation") or "")
            by_operation[op] = by_operation.get(op, to_decimal(0)) + cost
    return {
        "total": amount_str(quantize(total)),
        "entries": count,
        "by_model": {k: amount_str(quantize(v)) for k, v in sorted(by_model.items())},
        "by_operation": {k: amount_str(quantize(v)) for k, v in sorted(by_operation.items())},
    }


def ledger_runs(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """人读的周期清单：[(seq, period, count, digest 前 8 位)]。"""
    out: List[Dict[str, Any]] = []
    for rec in records:
        meta = rec.get("meta") or {}
        out.append({
            "seq": rec.get("seq"),
            "period": meta.get("period", ""),
            "ts": rec.get("ts", ""),
            "count": len(rec.get("entries") or []),
            "digest": str(rec.get("digest") or "")[:8],
            "prev": str(rec.get("prev") or "")[:8],
        })
    return out


def ledger_path_in(directory: str) -> str:
    return os.path.join(directory, LEDGER_FILENAME)
