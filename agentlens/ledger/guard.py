"""账本门禁（R-CAP / R-RECON / R-NO-USAGE）：CI 里当「钱包护栏」用。

三种闸门（可组合）：
  1. cap      总额上限（--cap 0.2）→ 超了 exit 2
  2. recon    对账一致率下限（--min-alignment 0.95）→ 低于就 exit 3
  3. freshness 账本「最新关闭日」距今不超过 N 天（--max-age 7）→ 过期 exit 4

退出码分开（2/3/4）而不是统一 1 —— CI 里能一眼看出是哪道闸门失败。
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from .nano import amount_str, quantize, to_decimal

EXIT_OK = 0
EXIT_CAP = 2
EXIT_ALIGNMENT = 3
EXIT_STALE = 4


def check_cap(total: Any, cap: Any) -> Dict[str, Any]:
    """总额 ≤ cap（cap ≤ 0 表示不设限）。"""
    t = to_decimal(total)
    c = to_decimal(cap)
    if c <= 0:
        return {"gate": "cap", "ok": True, "detail": "未设上限", "total": amount_str(quantize(t))}
    return {
        "gate": "cap",
        "ok": t <= c,
        "detail": ("总额 $%s 在上限 $%s 内" % (amount_str(quantize(t)), amount_str(quantize(c)))
                   if t <= c else
                   "总额 $%s 超过上限 $%s（超 $%s）" % (
                       amount_str(quantize(t)), amount_str(quantize(c)),
                       amount_str(quantize(t - c)))),
        "total": amount_str(quantize(t)),
        "cap": amount_str(quantize(c)),
    }


def check_alignment(result: Dict[str, Any], minimum: float) -> Dict[str, Any]:
    """对账一致率 ≥ minimum（0~1）。minimum 为 0 表示不设限。"""
    counts = result.get("counts") or {}
    total = sum(counts.values())
    rate = 1.0 if not total else counts.get("matched", 0) / total
    ok = minimum <= 0 or rate >= float(minimum)
    return {
        "gate": "reconcile",
        "ok": ok,
        "alignment": round(rate, 4),
        "detail": "一致率 %.1f%% %s 阈值 %.1f%%" % (
            rate * 100.0, "≥" if ok else "<", float(minimum) * 100.0),
    }


def check_freshness(last_closed_at: str, max_age_days: int = 7) -> Dict[str, Any]:
    """账本最新关闭时间距今 ≤ max_age_days。

    时间戳用 UTC 的 `YYYY-MM-DDTHH:MM:SSZ`（与 lockfile / ledger 一致）。
    max_age_days ≤ 0 表示不检查。
    """
    if max_age_days <= 0:
        return {"gate": "freshness", "ok": True, "detail": "未检查新鲜度"}
    try:
        stamp = datetime.strptime(last_closed_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return {"gate": "freshness", "ok": False,
                "detail": "时间戳解析失败：%r（期望 YYYY-MM-DDTHH:MM:SSZ）" % last_closed_at}
    age = (datetime.now(timezone.utc) - stamp).total_seconds() / 86400.0
    return {
        "gate": "freshness",
        "ok": age <= max_age_days,
        "age_days": round(age, 2),
        "detail": "账本已 %.1f 天未关闭（阈值 %d 天）" % (age, max_age_days),
    }


def evaluate(gates: List[Dict[str, Any]]) -> Dict[str, Any]:
    """汇总多道闸门，返回 exit_code。"""
    failed = [g for g in gates if not g.get("ok")]
    if not failed:
        return {"ok": True, "exit_code": EXIT_OK, "gates": gates,
                "failed": []}
    name = failed[0].get("gate")
    code = {"cap": EXIT_CAP, "reconcile": EXIT_ALIGNMENT,
            "freshness": EXIT_STALE}.get(name, 1)
    return {"ok": False, "exit_code": code, "gates": gates,
            "failed": [g.get("gate") for g in failed]}


def render(gates: List[Dict[str, Any]]) -> str:
    lines = []
    for gate in gates:
        lines.append("%s %-10s %s" % ("✅" if gate.get("ok") else "❌",
                                      gate.get("gate", ""), gate.get("detail", "")))
    return "\n".join(lines)
