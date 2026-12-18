"""延迟分析：分位数 + 关键路径前 N 名。

分位数用 **最近秩**（nearest-rank）而不是插值 —— 采样数据上插值出来的
p95 是编的，实际观测到的最大值才真实。样本很少时（< 20）p99 会等于最大值，
这是事实，不要为了让图好看而改。
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional, Sequence


def percentile(values: Sequence[float], q: float) -> float:
    """最近秩分位（q ∈ [0, 100]）。"""
    if not values:
        return 0.0
    ordered = sorted(float(v) for v in values)
    if q <= 0:
        return ordered[0]
    if q >= 100:
        return ordered[-1]
    rank = int(math.ceil(q / 100.0 * len(ordered)))
    rank = max(0, min(len(ordered) - 1, rank - 1))
    return ordered[rank]


def summarize_latency(durations_ms: Iterable[float]) -> Dict[str, Any]:
    """均值 / p50 / p90 / p95 / p99 / min / max。"""
    values = [float(v) for v in durations_ms]
    if not values:
        return {"count": 0, "mean": 0.0, "p50": 0.0, "p90": 0.0,
                "p95": 0.0, "p99": 0.0, "min": 0.0, "max": 0.0}
    return {
        "count": len(values),
        "mean": sum(values) / len(values),
        "p50": percentile(values, 50),
        "p90": percentile(values, 90),
        "p95": percentile(values, 95),
        "p99": percentile(values, 99),
        "min": min(values),
        "max": max(values),
    }


def longest_first(spans: Iterable, limit: int = 10) -> List[Dict[str, Any]]:
    """按耗时降序取前 N 条 span（展示用）。"""
    items = sorted(spans, key=lambda s: s.duration_ns, reverse=True)[:limit]
    return [{
        "span_id": s.span_id,
        "trace_id": s.trace_id,
        "name": s.name,
        "operation": s.operation,
        "duration_ms": round(s.duration_ms, 3),
        "failed": s.failed,
        "service": s.service,
    } for s in items]


def latency_by_operation(spans: Iterable) -> Dict[str, Dict[str, Any]]:
    """按操作名分组的分位统计。"""
    buckets: Dict[str, List[float]] = {}
    for span in spans:
        buckets.setdefault(span.operation or "(none)", []).append(span.duration_ms)
    return {op: summarize_latency(vals) for op, vals in sorted(buckets.items())}


def self_time_ms(span, trace) -> float:
    """span 的 self time（独占时间）= 它自己的时长 - 直接子 span 时长之和。

    用直接子 span 而不是全部后代：孙 span 的时间已经包含在子 span 里，
    重复扣会算出负数。
    """
    index = {s.span_id: s for s in trace.spans}
    children_total = 0
    for sid in trace.children.get(span.span_id, []):
        child = index.get(sid)
        if child is not None:
            children_total += child.duration_ns
    return max(0, span.duration_ns - children_total) / 1_000_000.0
