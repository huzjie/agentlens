"""符合性评分：把「一堆埋点」压成可比较的等级 + 可修的清单。

评分口径（100 分制）：
  - 每条 span 从 100 分起扣：缺一个 Required 扣 25、缺一个 Recommended 扣 8、
    span 名不符合 SHOULD 扣 6、Kind 不符合建议扣 4、用已弃用键扣 3。
  - 等级：A ≥ 95 / B ≥ 80 / C ≥ 60 / D < 60
  - 一个 trace 的等级 = 权重平均（span 越深越不「重」，根 span 权重 3、其余 1）
    —— 根 span 决定整条 trace 能不能被正确归属，它错了一条链就散了。

为什么要评分而不是只报错：埋点规范是「渐进收紧」的，团队需要先看到
当前在 B 级、缺口集中在哪几条属性，再决定先补哪个。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .attributes import A, DEPRECATED_KEYS, operation_of, span_name_for
from .requirements import Requirement, requirements_for

# 扣分权重（可调，但改它就要同步 ADR-004）
W_MISSING_REQUIRED = 25
W_MISSING_RECOMMENDED = 8
W_NAME = 6
W_KIND = 4
W_DEPRECATED = 3


@dataclass
class Finding:
    """单条 span 的一条符合性问题。severity: required / recommended / style。"""

    kind: str
    detail: str
    severity: str = "required"

    def to_dict(self) -> Dict[str, str]:
        return {"kind": self.kind, "severity": self.severity, "detail": self.detail}


@dataclass
class Grade:
    """单条 span 的评分结果。"""

    score: float
    grade: str
    operation: str
    span_name: str
    findings: List[Finding] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not any(f.severity == "required" for f in self.findings)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "score": round(self.score, 2),
            "grade": self.grade,
            "operation": self.operation,
            "span_name": self.span_name,
            "findings": [f.to_dict() for f in self.findings],
        }


def grade_of(score: float) -> str:
    if score >= 95:
        return "A"
    if score >= 80:
        return "B"
    if score >= 60:
        return "C"
    return "D"


def grade_span(span, *, skip_name_check: bool = False) -> Grade:
    """对一条 span 评分。

    skip_name_check：用于「上游只给属性没给规范名」的场景（如自研埋点），
    跳过 SHOULD 名称扣分，但仍然检查 Required。
    """
    op = operation_of(span)
    req = requirements_for(op)
    findings: List[Finding] = []
    score = 100.0

    # —— Required ——
    missing_req = req.missing_required(span.attributes)
    for key in missing_req:
        findings.append(Finding("missing-required", "缺少必填属性 %s" % key, "required"))
        score -= W_MISSING_REQUIRED

    # —— Recommended ——
    missing_rec = req.missing_recommended(span.attributes)
    for key in missing_rec:
        findings.append(Finding("missing-recommended", "建议补全属性 %s" % key, "recommended"))
        score -= W_MISSING_RECOMMENDED

    # —— 弃用键 ——
    deprecated = [k for k in DEPRECATED_KEYS if k in span.attributes]
    if deprecated and req.operation not in ("",):
        for key in deprecated:
            findings.append(Finding(
                "deprecated-key", "%s 已弃用，请改用 %s" % (key, DEPRECATED_KEYS[key]), "style"))
            score -= W_DEPRECATED

    # —— span 名（SHOULD）——
    if not skip_name_check and req.span_name_hint:
        expected = _expected_name(req.operation, req.span_name_hint, span.attributes)
        if span.name and not _name_ok(span.name, expected):
            findings.append(Finding(
                "span-name", "span 名建议为 %r，实际为 %r" % (expected, span.name), "style"))
            score -= W_NAME

    # —— Kind ——
    if not skip_name_check and req.suggested_kind:
        kind = span.kind.value if hasattr(span.kind, "value") else str(span.kind)
        if kind != req.suggested_kind and req.operation:
            findings.append(Finding(
                "span-kind", "建议 Kind=%s，实际为 %s" % (req.suggested_kind, kind), "style"))
            score -= W_KIND

    score = max(0.0, min(100.0, score))
    return Grade(score, grade_of(score), req.operation, span.name, findings)


def _expected_name(operation: str, hint: str, attributes: Dict[str, Any]) -> str:
    """把模板里的占位符换成实际值。"""
    out = hint
    for key, value in attributes.items():
        token = "{%s}" % key
        if token in out and value not in (None, ""):
            out = out.replace(token, str(value))
    return out


def _name_ok(actual: str, expected: str) -> bool:
    """宽容比较：允许 "span 名 = {op} {target}" 的前缀部分一致。

    规范是 SHOULD 不是 MUST；我们只要求「以期望名字开头」，避免因为
    额外的后缀（如 `execute_tool search sqlite`）就判失败。
    """
    actual_norm = actual.strip().lower()
    expected_norm = expected.strip().lower()
    if not expected_norm:
        return True
    return actual_norm == expected_norm or actual_norm.startswith(expected_norm)


def grade_spans(spans: Iterable, *, skip_name_check: bool = False) -> Dict[str, Any]:
    """对一组 span 做汇总评分，返回可序列化的报告。"""
    items = list(spans)
    if not items:
        return {"total": 0, "average": 0.0, "grade": "A",
                "by_grade": {}, "by_operation": {}, "findings": [],
                "worst": []}
    grades: List[Grade] = [grade_span(s, skip_name_check=skip_name_check) for s in items]
    avg = sum(g.score for g in grades) / len(grades)

    counts = Counter(g.grade for g in grades)
    ops: Dict[str, Dict[str, Any]] = {}
    for g in grades:
        slot = ops.setdefault(g.operation or "(unknown)",
                              {"count": 0, "score": 0.0, "worst": None})
        slot["count"] += 1
        slot["score"] += g.score
        if slot["worst"] is None or g.score < slot["worst"]:
            slot["worst"] = g.score
    for slot in ops.values():
        slot["score"] = round(slot["score"] / slot["count"], 2)
        slot["worst"] = round(slot["worst"], 2)

    # 最该先修的三条：按分数升序取前 3
    worst = sorted(grades, key=lambda g: g.score)[:3]
    findings = [f.to_dict() for g in grades for f in g.findings]
    return {
        "total": len(items),
        "average": round(avg, 2),
        "grade": grade_of(avg),
        "by_grade": dict(counts),
        "by_operation": ops,
        "findings": findings,
        "worst": [{"span_name": g.span_name, "score": round(g.score, 2),
                   "grade": g.grade,
                   "findings": [f.to_dict() for f in g.findings]}
                  for g in worst if g.findings],
    }


def summarize(report: Dict[str, Any]) -> str:
    """把评分报告压成一行（CLI 输出用）。"""
    if not report.get("total"):
        return "没有可评分的 span"
    parts = ["平均 %.1f / %s 级" % (report["average"], report["grade"]),
             "%d 条 span" % report["total"]]
    by_grade = report.get("by_grade") or {}
    if by_grade:
        parts.append(" / ".join("%s:%d" % (k, by_grade[k])
                                for k in sorted(by_grade)))
    return "，".join(parts)
