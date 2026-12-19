"""锁文件（`cost.lock.json`）：把「这一期账是怎么算出来的」冻住。

锁的粒度不是「一条账目」，是「一组账目」—— 也就是一个周期（按天/按月）。
粒度选择的原因：一条一条锁会让锁文件变成账本副本；按周期锁才能
回答「这个月的账是用哪版价目表、哪版规则算的」。所以锁文件长这样：

    {
      "lock_version": 1,
      "period": "2026-12",
      "entries": 42,
      "total": "1.234567",
      "models": {"gpt-4o": {"entries": 10, "cost": "0.500000"}},
      "rules_digest": "<sha256 of price table + rules seed>",
      "ledger_head": "<账本链头>",
      "sealed_at": "2026-12-19T05:00:00Z",
      "lock_digest": "<sha256 of everything above>"
    }

`lock_digest` 覆盖全部字段 → 改一个数字就验不过。
`rules_digest` 覆盖价目表 + 规则种子 → 换价目表后旧锁会「不兼容」。
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from . import hashchain
from .errors import LockError
from .nano import amount_str, quantize, to_decimal

LOCK_VERSION = 1
LOCK_FILENAME = "cost.lock.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def rules_digest(price_table, rules_seed: str = "") -> str:
    """规则指纹：价目表全量 + 规则种子 → 一个 sha256。

    价目表用 `rows()`（归一后的精确条目），排序后序列化，避免字典顺序抖动。
    """
    payload = {
        "prices": price_table.rows() if hasattr(price_table, "rows") else [],
        "rules_seed": rules_seed or "",
    }
    return hashchain.content_hash(payload)


def build_lock(period: str, summary: Dict[str, Any], *, ledger_head: str,
               rules_digest_value: str, sealed_at: Optional[str] = None
               ) -> Dict[str, Any]:
    """从一份汇总（ledger_totals 或 cost 汇总）构造锁。"""
    lock: Dict[str, Any] = {
        "lock_version": LOCK_VERSION,
        "period": period,
        "entries": int(summary.get("entries", 0)),
        "total": amount_str(quantize(summary.get("total", 0))),
        "models": summary.get("by_model", {}),
        "ledger_head": ledger_head or hashchain.GENESIS,
        "rules_digest": rules_digest_value,
        "sealed_at": sealed_at or _now_iso(),
    }
    lock["lock_digest"] = compute_lock_digest(lock)
    return lock


def compute_lock_digest(lock: Dict[str, Any]) -> str:
    payload = {k: v for k, v in lock.items() if k != "lock_digest"}
    return hashchain.content_hash(payload)


def verify_lock(lock: Dict[str, Any]) -> Tuple[bool, str]:
    if not isinstance(lock, dict) or "lock_digest" not in lock:
        return False, "不是合法锁文件（缺 lock_digest）"
    declared = str(lock.get("lock_digest") or "")
    actual = compute_lock_digest(lock)
    if declared != actual:
        return False, "lock_digest 不匹配：文件被改过或手写错误"
    return True, "ok"


def save_lock(path: str, lock: Dict[str, Any]) -> None:
    if os.path.dirname(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(lock, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")


def load_lock(path: str) -> Dict[str, Any]:
    if not os.path.exists(path):
        raise LockError("锁文件不存在：%s" % path)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        raise LockError("锁文件读不了 %s：%s" % (path, exc))
    if not isinstance(data, dict):
        raise LockError("锁文件不是对象：%s" % path)
    return data


def diff_locks(old: Dict[str, Any], new: Dict[str, Any]) -> Dict[str, Any]:
    """两份锁的差异（`ledger diff` 的核心）。

    返回：
      {
        "same_rules": bool,          # 规则（价目表）是否一致
        "entries_delta": int,
        "total_delta": "0.012345",   # new - old
        "models_added": [...],
        "models_removed": [...],
        "models_changed": [{"model":…, "old":…, "new":…, "delta":…}],
      }
    """
    same_rules = old.get("rules_digest") == new.get("rules_digest")
    old_total = to_decimal(old.get("total", 0))
    new_total = to_decimal(new.get("total", 0))
    old_models = old.get("models") or {}
    new_models = new.get("models") or {}
    changed: List[Dict[str, Any]] = []
    for model in sorted(set(old_models) & set(new_models)):
        o = to_decimal(old_models[model])
        n = to_decimal(new_models[model])
        if o != n:
            changed.append({"model": model, "old": amount_str(o),
                            "new": amount_str(n), "delta": amount_str(n - o)})
    return {
        "same_rules": same_rules,
        "period_old": old.get("period", ""),
        "period_new": new.get("period", ""),
        "entries_delta": int(new.get("entries", 0)) - int(old.get("entries", 0)),
        "total_delta": amount_str(new_total - old_total),
        "models_added": sorted(set(new_models) - set(old_models)),
        "models_removed": sorted(set(old_models) - set(new_models)),
        "models_changed": changed,
    }


def lock_summary(lock: Dict[str, Any]) -> str:
    """一行摘要（CLI 输出用）。"""
    ok, msg = verify_lock(lock)
    return "%s · period=%s · entries=%s · total=$%s · rules=%s · %s" % (
        "锁" if ok else "锁(异常)", lock.get("period", ""),
        lock.get("entries", 0), lock.get("total", "0"),
        str(lock.get("rules_digest", ""))[:8], msg)
