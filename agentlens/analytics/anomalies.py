"""异常检测：重试风暴、工具错误聚类、无进展循环。

这些规则的共同点是「单条 span 都正常，连起来才有问题」——
所以必须在 trace 的树结构上看，而不是对每条 span 独立判定。
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, List

from ..semconv.attributes import A


def retry_storms(trace, *, threshold: int = 3) -> List[Dict[str, Any]]:
    """同一 (operation, 工具名/模型) 在一条 trace 里重复 ≥ threshold 次。"""
    counts: Counter = Counter()
    for span in trace.spans:
        key = span.operation or "(none)"
        if span.operation == "execute_tool":
            key = "execute_tool:" + str(span.attributes.get(A.TOOL_NAME) or "(unknown)")
        elif span.operation in ("chat", "text_completion", "generate_content"):
            key = span.operation + ":" + str(span.attributes.get(A.REQUEST_MODEL) or "(unknown)")
        counts[key] += 1
    out: List[Dict[str, Any]] = []
    for key, n in counts.items():
        if n >= threshold:
            out.append({"kind": "retry-storm", "key": key, "count": n,
                        "trace_id": trace.trace_id, "threshold": threshold})
    return sorted(out, key=lambda d: -d["count"])


def tool_error_clusters(spans: List) -> List[Dict[str, Any]]:
    """按工具名聚合失败情况，找出「失败最多/失败率最高」的工具。"""
    total: Counter = Counter()
    failed: Counter = Counter()
    error_types: Dict[str, Counter] = defaultdict(Counter)
    for span in spans:
        if span.operation != "execute_tool":
            continue
        name = str(span.attributes.get(A.TOOL_NAME) or "(unknown)")
        total[name] += 1
        if span.failed:
            failed[name] += 1
            error_types[name][span.error_type or "(no error.type)"] += 1
    out: List[Dict[str, Any]] = []
    for name, n in total.items():
        f = failed.get(name, 0)
        out.append({"tool": name, "calls": n, "failures": f,
                    "failure_rate": round(f / n, 4) if n else 0.0,
                    "error_types": dict(error_types.get(name, {}))})
    return sorted(out, key=lambda d: (-d["failure_rate"], -d["failures"]))


def slow_spans(spans: List, *, min_ms: float = 0.0, limit: int = 20) -> List[Dict[str, Any]]:
    """耗时最长的 span（>= min_ms）。"""
    picked = [s for s in spans if s.duration_ms >= min_ms]
    picked.sort(key=lambda s: s.duration_ms, reverse=True)
    return [{
        "span": s.name, "operation": s.operation,
        "duration_ms": round(s.duration_ms, 2),
        "trace_id": s.trace_id, "failed": s.failed,
    } for s in picked[:limit]]


def error_breakdown(spans: List) -> Dict[str, Any]:
    """把失败 span 按 error.type 与 operation 两个维度拆开。"""
    by_type: Counter = Counter()
    by_operation: Counter = Counter()
    failed = 0
    for span in spans:
        if not span.failed:
            continue
        failed += 1
        by_type[span.error_type or "(no error.type)"] += 1
        by_operation[span.operation or "(none)"] += 1
    return {"failed_spans": failed,
            "by_error_type": dict(by_type.most_common()),
            "by_operation": dict(by_operation.most_common())}


def no_progress_loop(trace, *, max_repeat: int = 5) -> Dict[str, Any]:
    """连续重复相同「工具 + 参数」—— 几乎是 agent 卡在循环里的信号。

    参数用 `gen_ai.tool.call.arguments` 的规范化 JSON；厂商没上报参数时
    退回「工具名」—— 那种情况下误报率更高，所以只在 ≥ max_repeat 时报告。
    """
    from ..contract.canonical import canonical_json

    sequence: List[str] = []
    for span in sorted(trace.spans, key=lambda s: s.start_ns):
        if span.operation != "execute_tool":
            continue
        args = span.attributes.get(A.TOOL_CALL_ARGUMENTS)
        sig = "%s(%s)" % (span.attributes.get(A.TOOL_NAME) or "?",
                          canonical_json(args) if args is not None else "")
        sequence.append(sig)
    longest = 0
    current = 0
    prev = None
    for sig in sequence:
        if sig == prev:
            current += 1
        else:
            current = 1
        longest = max(longest, current)
        prev = sig
    return {"trace_id": trace.trace_id, "longest_repeat": longest,
            "suspected": longest >= max_repeat, "calls": len(sequence)}


def detect_anomalies(spans: List, *, retry_threshold: int = 3) -> List[Dict[str, Any]]:
    """合并成一条列表里（给 CLI `anomalies` 用）。"""
    by_trace: Dict[str, List] = defaultdict(list)
    for span in spans:
        by_trace[span.trace_id].append(span)
    out: List[Dict[str, Any]] = []
    for tid, items in by_trace.items():
        from ..contract.model import make_trace

        trace = make_trace(tid, items)
        out.extend(retry_storms(trace, threshold=retry_threshold))
        loop = no_progress_loop(trace)
        if loop["suspected"]:
            out.append({"kind": "no-progress-loop", "trace_id": tid,
                        "longest_repeat": loop["longest_repeat"]})
    out.extend({"kind": "tool-failure", "tool": c["tool"],
                "failure_rate": c["failure_rate"], "failures": c["failures"]}
               for c in tool_error_clusters(spans) if c["failures"] > 0)
    return out


def anomalies_report(spans: List, *, retry_threshold: int = 3) -> Dict[str, Any]:
    """异常总表：合并 + 错误拆解 + 慢 span。"""
    items = detect_anomalies(spans, retry_threshold=retry_threshold)
    return {
        "anomalies": items,
        "count": len(items),
        "errors": error_breakdown(spans),
        "slow": slow_spans(spans, min_ms=0.0, limit=10),
    }
