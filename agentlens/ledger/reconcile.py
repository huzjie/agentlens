"""对账：把「我们算的」跟「别人报的」比，按严重度分级。

输入两列账目行（同结构：trace_id + cost，其他字段可少），按 trace_id 配对：
  - matched：都有，差额在容差内；
  - missing_right：我们有、对方没有（可能是漏报，也可能是我们多算）；
  - missing_left：对方有、我们没有（漏采 / 模型不匹配）；
  - mismatch：两边都有但差额超容差。

容差（默认）：绝对 1e-6 美元（1 微美元），或相对 0.5%。两条任一满足即算一致。
容差可传参 —— 财务口径上「几分钱以内不算差异」要能改，写在代码里就死了。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .nano import amount_str, to_decimal


@dataclass
class Diff:
    """一条对账差异。severity: info / warn / error。"""

    trace_id: str
    kind: str               # matched / missing_right / missing_left / mismatch
    left: Optional[str] = None
    right: Optional[str] = None
    delta: str = "0.000000"
    severity: str = "info"

    def to_dict(self) -> Dict[str, Any]:
        return {"trace_id": self.trace_id, "kind": self.kind,
                "left": self.left, "right": self.right,
                "delta": self.delta, "severity": self.severity}


def _index(rows: Iterable[Dict[str, Any]]) -> Dict[str, Decimal]:
    """按 trace_id 合并（同 trace 多条取和）。"""
    out: Dict[str, Decimal] = {}
    for row in rows:
        key = str(row.get("trace_id") or "")
        if not key:
            continue
        out[key] = out.get(key, Decimal("0")) + to_decimal(row.get("cost", 0))
    return out


def within_tolerance(left: Decimal, right: Decimal, *, abs_tol: Decimal,
                     rel_tol: Decimal) -> bool:
    delta = abs(left - right)
    if delta <= abs_tol:
        return True
    base = max(abs(left), abs(right))
    if base == 0:
        return delta == 0
    return (delta / base) <= rel_tol


def reconcile(left_rows: Iterable[Dict[str, Any]],
              right_rows: Iterable[Dict[str, Any]], *,
              abs_tol: Any = Decimal("0.000001"),
              rel_tol: Any = Decimal("0.005")) -> Dict[str, Any]:
    """对账。返回 {'diffs':[...], 'by_kind':{...}, 'counts':{...}} 字典。"""
    abs_tol_d = to_decimal(abs_tol)
    rel_tol_d = to_decimal(rel_tol)
    left = _index(left_rows)
    right = _index(right_rows)
    diffs: List[Diff] = []

    for trace_id in sorted(set(left) | set(right)):
        lt = left.get(trace_id)
        rt = right.get(trace_id)
        if lt is not None and rt is not None:
            if within_tolerance(lt, rt, abs_tol=abs_tol_d, rel_tol=rel_tol_d):
                diffs.append(Diff(trace_id, "matched", amount_str(lt),
                                  amount_str(rt), amount_str(rt - lt), "info"))
            else:
                diffs.append(Diff(trace_id, "mismatch", amount_str(lt),
                                  amount_str(rt), amount_str(rt - lt), "error"))
        elif lt is not None:
            diffs.append(Diff(trace_id, "missing_right", amount_str(lt), None,
                              amount_str(-lt), "warn"))
        else:
            diffs.append(Diff(trace_id, "missing_left", None, amount_str(rt),
                              amount_str(rt), "warn"))
    return summarize_diffs(diffs)


def summarize_diffs(diffs: List[Diff]) -> Dict[str, Any]:
    counts: Dict[str, int] = {}
    for diff in diffs:
        counts[diff.kind] = counts.get(diff.kind, 0) + 1
    by_kind: Dict[str, List[Dict[str, Any]]] = {}
    for diff in diffs:
        by_kind.setdefault(diff.kind, []).append(diff.to_dict())
    errors = [d for d in diffs if d.severity == "error"]
    warns = [d for d in diffs if d.severity == "warn"]
    return {
        "diffs": [d.to_dict() for d in diffs],
        "by_kind": by_kind,
        "counts": counts,
        "error_count": len(errors),
        "warn_count": len(warns),
        "ok": not errors,
    }


def top_diffs(result: Dict[str, Any], limit: int = 5,
              kinds: Optional[Iterable[str]] = None,
              *, by: str = "delta") -> List[Dict[str, Any]]:
    """取最值得看的几条差异（默认按 |delta| 排序，缺额大的排前面）。

    `by="ratio"` 可按相对比例排 —— 一条 0.01 的差在 0.01 的账单里是 100%，
    金额排序会把它排到最后，但财务上它反而是「全错」的那条。
    """
    allowed = set(kinds or ("mismatch", "missing_right", "missing_left"))
    rows = [d for d in result.get("diffs", []) if d.get("kind") in allowed]

    def _ratio(d: Dict[str, Any]) -> float:
        left = to_decimal(d.get("left") or 0)
        right = to_decimal(d.get("right") or 0)
        base = max(abs(left), abs(right))
        return 0.0 if base == 0 else float(abs(to_decimal(d.get("delta", 0))) / base)

    if by == "ratio":
        rows.sort(key=_ratio, reverse=True)
    else:
        rows.sort(key=lambda d: abs(to_decimal(d.get("delta", 0))), reverse=True)
    return rows[:limit]


def alignment_rate(result: Dict[str, Any]) -> float:
    """一致率（matched / 全部），0.0~1.0。用来做门禁阈值。"""
    counts = result.get("counts") or {}
    total = sum(counts.values())
    if not total:
        return 1.0
    return counts.get("matched", 0) / total
