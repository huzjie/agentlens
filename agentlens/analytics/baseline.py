"""基线：用「已确认正常」的 trace 学出一组阈值，之后新 trace 打分。

为什么要有基线：规则的固定阈值（比如 duration > 5000ms 就是慢）在
不同 agent 上差一个数量级。基线让「异常」是相对于你自己的历史，
而不是相对于拍脑袋的数字。

统计口径：
  - 一次调用的延迟分布只保留 p50 / p95 / max，不存原始样本；
  - 成本只保留 per-call 的中位数与 3 倍中位数阈值（鲁棒）；
  - 序列化成一个 JSON，可以随着库一起提交做「基线漂移」对比。
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, Iterable, List, Optional

from .latency import percentile, summarize_latency
from .cost import span_cost
from ..semconv.attributes import A


@dataclass
class Baseline:
    sample_traces: int = 0
    sample_spans: int = 0
    duration_ms: Dict[str, Dict[str, float]] = field(default_factory=dict)
    cost_per_trace_usd: Dict[str, float] = field(default_factory=dict)
    error_rate: float = 0.0
    tool_failure_rate: Dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2, sort_keys=True)

    @classmethod
    def load(cls, path: str) -> "Baseline":
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})


def learn_baseline(traces: Iterable, price_table: Optional[Dict] = None) -> Baseline:
    """从一组 trace 学基线。"""
    trace_list = list(traces)
    durations: Dict[str, List[float]] = {}
    tool_fail: Dict[str, List[int]] = {}
    costs: List[float] = []
    total_spans = 0
    error_spans = 0

    for trace in trace_list:
        trace_cost = 0.0
        for span in trace.spans:
            total_spans += 1
            op = span.operation or "(none)"
            durations.setdefault(op, []).append(span.duration_ms)
            if span.failed:
                error_spans += 1
            if op == "execute_tool":
                name = str(span.attributes.get(A.TOOL_NAME) or "(unknown)")
                tool_fail.setdefault(name, []).append(1 if span.failed else 0)
            cost, _ = span_cost(span, price_table)
            trace_cost += cost or 0.0
        costs.append(trace_cost)

    baseline = Baseline(sample_traces=len(trace_list), sample_spans=total_spans)
    for op, vals in durations.items():
        summary = summarize_latency(vals)
        baseline.duration_ms[op] = {
            "p50": round(summary["p50"], 3),
            "p95": round(summary["p95"], 3),
            "max": round(summary["max"], 3),
        }
    baseline.error_rate = (error_spans / total_spans) if total_spans else 0.0
    for name, flags in tool_fail.items():
        baseline.tool_failure_rate[name] = round(sum(flags) / len(flags), 4)

    if costs:
        costs_sorted = sorted(costs)
        median = percentile(costs_sorted, 50)
        baseline.cost_per_trace_usd = {
            "median": round(median, 6),
            "p95": round(percentile(costs_sorted, 95), 6),
            "alert_at": round(max(0.01, median * 3.0), 6),
            "samples": len(costs),
        }
    return baseline


def score_against_baseline(trace, baseline: Baseline,
                           price_table: Optional[Dict] = None) -> Dict[str, Any]:
    """给一条 trace 打分：返回 deviations 列表与是否超阈值。"""
    deviations: List[Dict[str, Any]] = []
    # 1) 延迟：单 span 超过基线 p95 * 2 记为偏离；超过 p95 * 4 记为严重
    for span in trace.spans:
        op = span.operation or "(none)"
        base = baseline.duration_ms.get(op)
        if not base:
            continue
        p95 = float(base.get("p95") or 0.0)
        if p95 <= 0:
            continue
        if span.duration_ms > p95 * 4:
            deviations.append({"kind": "latency", "severity": "critical",
                               "operation": op, "span": span.name,
                               "actual_ms": round(span.duration_ms, 2),
                               "baseline_p95_ms": p95})
        elif span.duration_ms > p95 * 2:
            deviations.append({"kind": "latency", "severity": "warn",
                               "operation": op, "span": span.name,
                               "actual_ms": round(span.duration_ms, 2),
                               "baseline_p95_ms": p95})

    # 2) 工具失败率
    for span in trace.spans:
        if span.operation != "execute_tool" or not span.failed:
            continue
        name = str(span.attributes.get(A.TOOL_NAME) or "(unknown)")
        base_rate = baseline.tool_failure_rate.get(name)
        if base_rate is not None and base_rate == 0:
            deviations.append({"kind": "tool-failure", "severity": "warn",
                               "tool": name, "baseline_rate": 0.0})

    # 3) 成本
    total_cost = 0.0
    for span in trace.spans:
        cost, _ = span_cost(span, price_table)
        total_cost += cost or 0.0
    alert_at = float(baseline.cost_per_trace_usd.get("alert_at") or 0.0)
    if alert_at and total_cost > alert_at:
        deviations.append({"kind": "cost", "severity": "warn",
                           "actual_usd": round(total_cost, 6),
                           "alert_at_usd": alert_at})

    return {
        "trace_id": trace.trace_id,
        "total_cost_usd": round(total_cost, 6),
        "deviations": deviations,
        "alert": any(d["severity"] == "critical" for d in deviations) or len(deviations) >= 3,
    }
