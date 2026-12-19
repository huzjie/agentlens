"""归一与合并（C13）：让「同一份账」在不同时间点算出来是同一个数。

为什么需要 normalization 模块：
  1. 价目表里 `$2.5/1M` 与 `$0.0000025/token` 是同一个价 —— 需要统一到
     「美元/百万 token」这一种单位，否则一混就错 1000 倍；
  2. 同一模型名在不同上报里有大小写/日期/厂商前缀 —— 归一后才能归并；
  3. 两条 entries 描述同一个 (trace_id, span_id)（补报）要合并而不是两条。

归一后的价目行：`{"model", "input", "output", "cache_read", "cache_write",
"context_window"}`，单位统一为 美元/百万 token。
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Tuple

from . import textnorm
from .nano import amount_str, quantize, to_decimal

_UNIT_PER_MILLION = ("million", "1m", "per_million", "usd_per_million")
_UNIT_PER_TOKEN = ("token", "per_token", "1k")


def normalize_price_row(row: Dict[str, Any], unit: str = "million") -> Dict[str, Any]:
    """把一条价目行归一到「美元 / 百万 token」。

    `unit` 描述 **输入数字** 的单位：
      million   —— 已经是 美元/百万 token
      token     —— 美元/token（原值乘 1e6）
    """
    out: Dict[str, Any] = {"model": textnorm.normalize_model(str(row.get("model") or ""))}
    factor = to_decimal("1000000") if unit in _UNIT_PER_TOKEN else to_decimal(1)
    for key in ("input", "output", "cache_read", "cache_write"):
        value = row.get(key)
        out[key] = None if value is None else str(float(to_decimal(value) * factor))
    if row.get("context_window") is not None:
        out["context_window"] = int(row["context_window"])
    return out


def normalize_rows(rows: Iterable[Dict[str, Any]], unit: str = "million"
                   ) -> List[Dict[str, Any]]:
    return [normalize_price_row(r, unit) for r in rows]


def dedupe_entries(entries: Iterable[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """按 (trace_id, span_id) 去重合并；同 key 取「较晚/更完整」的那条。

    判据（简单可解释）：
      - 有 token 的 > 没 token 的（补报比原报完整）；
      - token 更多的 > 更少的（重复上报但补了更多数据）；
      - 其余保持先出现的。
    返回 (合并后的 entries, 统计 {"kept": n, "merged": n})。
    """
    seen: Dict[Tuple[str, str], int] = {}
    out: List[Dict[str, Any]] = []
    total = 0
    for entry in entries:
        total += 1
        key = (str(entry.get("trace_id") or ""), str(entry.get("span_id") or ""))
        if key not in seen:
            seen[key] = len(out)
            out.append(entry)
            continue
        index = seen[key]
        if _completeness(entry) > _completeness(out[index]):
            out[index] = entry
    return out, {"kept": len(out), "merged": max(0, total - len(out))}


def _completeness(entry: Dict[str, Any]) -> float:
    """越完整分越高。"""
    u = entry.get("usage") or {}
    tokens = sum(float(u.get(k, 0) or 0) for k in ("input", "output"))
    has_model = 1.0 if entry.get("model") else 0.0
    has_cost = 1.0 if to_decimal(entry.get("cost", 0)) > 0 else 0.0
    return tokens + has_model + has_cost


def merge_entries(a: List[Dict[str, Any]], b: List[Dict[str, Any]]
                  ) -> List[Dict[str, Any]]:
    """两份 entries 合并去重（保留较完整的那条）。"""
    merged, _stats = dedupe_entries(list(a) + list(b))
    return merged


def canonical_entries(entries: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """规范化（排序 + 固定字段）用于比较 / 写文件。"""
    rows: List[Dict[str, Any]] = []
    for entry in entries:
        rows.append({
            "trace_id": str(entry.get("trace_id") or ""),
            "span_id": str(entry.get("span_id") or ""),
            "operation": str(entry.get("operation") or ""),
            "model": textnorm.normalize_model(str(entry.get("model") or "")),
            "cost": amount_str(quantize(to_decimal(entry.get("cost", 0)))),
        })
    return sorted(rows, key=lambda r: (r["trace_id"], r["span_id"]))


def totals_by(entries: Iterable[Dict[str, Any]], field: str) -> Dict[str, str]:
    """按任意字段汇总金额（Decimal 累加，避免浮点误差）。"""
    buckets: Dict[str, Any] = {}
    for entry in entries:
        key = str(entry.get(field) or "(none)")
        buckets[key] = buckets.get(key, to_decimal(0)) + to_decimal(entry.get("cost", 0))
    return {k: amount_str(quantize(v)) for k, v in sorted(buckets.items())}
