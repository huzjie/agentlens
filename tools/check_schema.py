#!/usr/bin/env python3
"""Schema 门禁：校验 schemas/*.json 合法，且真实数据满足 schema 的必填/类型约束。

零第三方依赖：只用 json + 一个小型 JS 子集校验器（type/required/pattern/
minimum/maximum/minLength/nullable/properties/items/$ref/enum）。
"""
from __future__ import annotations

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

SCHEMA_DIR = os.path.join(ROOT, "schemas")


def _load(name: str) -> dict:
    with open(os.path.join(SCHEMA_DIR, name), encoding="utf-8") as f:
        return json.load(f)


def _type_ok(value, spec) -> bool:
    types = spec.get("type")
    if types is None:
        return True
    if isinstance(types, str):
        types = [types]
    for t in types:
        if t == "object" and isinstance(value, dict):
            return True
        if t == "array" and isinstance(value, list):
            return True
        if t == "string" and isinstance(value, str):
            return True
        if t == "boolean" and isinstance(value, bool):
            return True
        if t == "integer" and isinstance(value, int) and not isinstance(value, bool):
            return True
        if t == "number" and isinstance(value, (int, float)) and not isinstance(value, bool):
            return True
        if t == "null" and value is None:
            return True
    return False


class SchemaError(Exception):
    pass


def _validate(value, spec, path: str, root: dict, errors: list) -> None:
    if isinstance(spec, dict) and "$ref" in spec:
        ref = spec["$ref"]
        target = _load(ref) if ref.endswith(".json") and os.path.exists(
            os.path.join(SCHEMA_DIR, ref)) else root
        _validate(value, target, path, root, errors)
        return
    if not _type_ok(value, spec):
        errors.append("%s: 类型不符，期望 %s" % (path, spec.get("type")))
        return
    if value is None:
        return
    if isinstance(value, str):
        pattern = spec.get("pattern")
        if pattern and not re.search(pattern, value):
            errors.append("%s: 不匹配 %s" % (path, pattern))
        if "minLength" in spec and len(value) < spec["minLength"]:
            errors.append("%s: 长度不足 %d" % (path, spec["minLength"]))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in spec and value < spec["minimum"]:
            errors.append("%s: %s < minimum %s" % (path, value, spec["minimum"]))
        if "maximum" in spec and value > spec["maximum"]:
            errors.append("%s: %s > maximum %s" % (path, value, spec["maximum"]))
    if "enum" in spec and value not in spec["enum"]:
        errors.append("%s: %r 不在枚举 %s" % (path, value, spec["enum"]))
    if isinstance(value, dict):
        for key in spec.get("required", []):
            if key not in value:
                errors.append("%s: 缺少必填字段 %s" % (path, key))
        for key, sub in (spec.get("properties") or {}).items():
            if key in value:
                _validate(value[key], sub, "%s.%s" % (path, key), root, errors)
    if isinstance(value, list) and isinstance(spec.get("items"), dict):
        for i, item in enumerate(value):
            _validate(item, spec["items"], "%s[%d]" % (path, i), root, errors)


def _check_span_payload() -> list:
    """用一条真实 demo span 做导出 → schema 校验。"""
    from agentlens.collector.otlp import encode_payload
    from agentlens.demo import demo_spans

    errors: list = []
    payload = encode_payload(demo_spans())
    schema = _load("otlp_traces_payload.schema.json")
    _validate(payload, schema, "payload", schema, errors)
    span_schema = _load("otlp_span.schema.json")
    for rs in payload.get("resourceSpans", []):
        for ss in rs.get("scopeSpans", []):
            for span in ss.get("spans", []):
                _validate(span, span_schema, "payload.span", span_schema, errors)
    return errors


def _check_presets() -> list:
    errors: list = []
    schema = _load("preset.schema.json")
    directory = os.path.join(ROOT, "configs")
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".json"):
            continue
        with open(os.path.join(directory, name), encoding="utf-8") as f:
            data = json.load(f)
        _validate(data, schema, name, schema, errors)
    return errors


def _check_report_shape() -> list:
    """用 demo trace 走一遍 report 形状检查。"""
    from agentlens.analytics.attribution import attribute
    from agentlens.analytics.anomalies import anomalies_report
    from agentlens.analytics.cost import trace_cost
    from agentlens.contract.model import make_trace
    from agentlens.demo import demo_spans
    from agentlens.semconv.conformance import grade_spans

    errors: list = []
    spans = demo_spans()
    trace = make_trace("0" * 32, spans)
    report = {
        "trace_id": trace.trace_id,
        "spans": len(trace.spans),
        "duration_ms": trace.duration_ms,
        "cost": trace_cost(trace),
        "grade": {k: v for k, v in grade_spans(trace.spans).items() if k != "findings"},
        "anomalies": anomalies_report(spans)["anomalies"],
        "attribution": attribute(trace),
    }
    schema = _load("trace_report.schema.json")
    _validate(report, schema, "report", schema, errors)
    return errors


def main() -> int:
    errors: list = []
    for name in sorted(os.listdir(SCHEMA_DIR)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(SCHEMA_DIR, name), encoding="utf-8") as f:
                json.load(f)
        except ValueError as exc:
            errors.append("%s: JSON 解析失败: %s" % (name, exc))
    errors.extend(_check_span_payload())
    errors.extend(_check_presets())
    errors.extend(_check_report_shape())
    if errors:
        for e in errors[:40]:
            print("[FAIL]", e)
        print("schema 检查：%d 个问题" % len(errors))
        return 1
    print("schema 检查：全部通过（%d 个 schema）" % len(
        [n for n in os.listdir(SCHEMA_DIR) if n.endswith(".json")]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
