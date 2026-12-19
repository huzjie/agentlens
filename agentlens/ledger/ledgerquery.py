"""账本查询（只读视图）：把几天的账摊平成「周期 × 模型」的矩阵。

用户问题通常是「这个季度每周花在哪个模型上」—— 账本是按周期存的，
需要按维度透视。提供：
  - period_matrix(records, dimension)  → {period: {key: Decimal}}
  - top_per_period(records, n)         → 每个周期最贵的 n 个 key
  - period_delta(records, dimension)   → 相邻周期的变化（找「哪一周涨了」）
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, List, Optional

from .nano import amount_str, quantize, to_decimal


def period_matrix(records: List[Dict[str, Any]], dimension: str = "model"
                  ) -> Dict[str, Dict[str, Decimal]]:
    """{period: {dim: cost}}。某周期没有该维度就不出现该键（不补 0）。"""
    field = {"model": "model", "operation": "operation",
             "provider": "provider"}.get(dimension, dimension)
    out: Dict[str, Dict[str, Decimal]] = {}
    for rec in records:
        period = str((rec.get("meta") or {}).get("period") or "")
        bucket = out.setdefault(period, {})
        for entry in rec.get("entries") or []:
            key = str(entry.get(field) or "(none)")
            bucket[key] = bucket.get(key, Decimal("0")) + to_decimal(entry.get("cost", 0))
    return out


def matrix_as_strings(matrix: Dict[str, Dict[str, Decimal]]
                      ) -> Dict[str, Dict[str, str]]:
    return {period: {k: amount_str(quantize(v)) for k, v in bucket.items()}
            for period, bucket in matrix.items()}


def top_per_period(records: List[Dict[str, Any]], n: int = 3,
                   dimension: str = "model") -> Dict[str, List[Dict[str, Any]]]:
    """每个周期最贵的 n 个维度值。"""
    matrix = period_matrix(records, dimension)
    out: Dict[str, List[Dict[str, Any]]] = {}
    for period, bucket in matrix.items():
        ordered = sorted(bucket.items(), key=lambda kv: kv[1], reverse=True)[:n]
        total = sum(bucket.values(), Decimal("0"))
        out[period] = [{"key": k, "cost": amount_str(quantize(v)),
                        "share": "%.1f%%" % (float(v / total) * 100.0 if total else 0.0)}
                       for k, v in ordered]
    return out


def period_delta(records: List[Dict[str, Any]], dimension: str = "model"
                 ) -> List[Dict[str, Any]]:
    """相邻周期对比：每个 (周期, key) 相对上一周期增减了多少。"""
    matrix = period_matrix(records, dimension)
    periods = sorted(matrix)
    rows: List[Dict[str, Any]] = []
    for i in range(1, len(periods)):
        prev, cur = matrix[periods[i - 1]], matrix[periods[i]]
        for key in sorted(set(prev) | set(cur)):
            p = prev.get(key, Decimal("0"))
            c = cur.get(key, Decimal("0"))
            rows.append({"period": periods[i], "key": key,
                         "prev": amount_str(quantize(p)),
                         "cur": amount_str(quantize(c)),
                         "delta": amount_str(quantize(c - p))})
    return rows


def cumulative_totals(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """按记录顺序的累计合计（画「花了多少了」的台阶图用）。"""
    running = Decimal("0")
    out: List[Dict[str, Any]] = []
    for rec in records:
        period = str((rec.get("meta") or {}).get("period") or "")
        for entry in rec.get("entries") or []:
            running += to_decimal(entry.get("cost", 0))
        out.append({"seq": rec.get("seq"), "period": period,
                    "cumulative": amount_str(quantize(running))})
    return out
