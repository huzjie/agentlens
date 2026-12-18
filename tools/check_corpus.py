#!/usr/bin/env python3
"""语料一致性门禁：把 corpora/*.json 的每条反例灌进符合性引擎，核对期望。

退出码 0 = 全部通过；1 = 有失败条目（打印明细）。
"""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agentlens.contract.model import Span, SpanKind, StatusCode  # noqa: E402
from agentlens.semconv.conformance import grade_span  # noqa: E402


def _kind(name: str) -> SpanKind:
    try:
        return SpanKind(name)
    except ValueError:
        return SpanKind.UNSPECIFIED


def load_corpus(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def check_case(case: dict) -> list:
    spec = case.get("span") or {}
    span = Span(
        trace_id="0" * 32,
        span_id="1" * 16,
        parent_span_id="",
        name=spec.get("name", ""),
        kind=_kind(spec.get("kind", "internal")),
        start_ns=1,
        end_ns=2,
        status_code=StatusCode.OK,
        attributes=spec.get("attributes", {}),
    )
    result = grade_span(span)
    errors = []
    expect_grade = case.get("expect_grade")
    if expect_grade and result.grade != expect_grade:
        errors.append("等级期望 %s，实际 %s（score=%.2f）" % (
            expect_grade, result.grade, result.score))
    expect_min = case.get("expect_min_score")
    if expect_min is not None and result.score < expect_min:
        errors.append("最低分期望 %s，实际 %.2f" % (expect_min, result.score))
    expect_finding = case.get("expect_finding")
    if expect_finding and not any(f.kind == expect_finding for f in result.findings):
        errors.append("期望问题类型 %s，实际 %s" % (
            expect_finding, [f.kind for f in result.findings]))
    return errors


def main(argv=None) -> int:
    corpus_dir = os.path.join(ROOT, "corpora")
    files = sorted(f for f in os.listdir(corpus_dir) if f.endswith(".json"))
    if len(files) < 1:
        print("[FAIL] corpora/ 下没有语料文件")
        return 1
    total = 0
    failed = 0
    for filename in files:
        data = load_corpus(os.path.join(corpus_dir, filename))
        cases = data.get("cases") or []
        if not cases:
            print("[FAIL] %s 没有 cases" % filename)
            return 1
        for case in cases:
            total += 1
            errors = check_case(case)
            if errors:
                failed += 1
                print("[FAIL] %s / %s: %s" % (filename, case.get("id"), "; ".join(errors)))
    if failed:
        print("语料检查：%d/%d 失败" % (failed, total))
        return 1
    print("语料检查：%d 条全部通过（%d 个语料文件）" % (total, len(files)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
