"""瓶颈归因：一条 trace 的时间都花在哪。

两个指标一定要分清：
  - **span 时长**：包含子 span 的总时间。根 span 永远是最长的 —— 用它看
    「谁慢」得到的是「整条都慢」。
  - **self time**（独占时间）：去掉直接子 span 之后真正自己花掉的时间。
    找热点要看 self time，否则永远看到根节点。

成本归因按「span 类型」而不是「谁更靠上」：模型调用与工具调用的钱花法
完全不同，混在一起求和没有指导意义。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .cost import span_cost
from .latency import self_time_ms
from ..semconv.attributes import A


@dataclass
class Bottleneck:
    span_id: str
    name: str
    operation: str
    self_ms: float
    total_ms: float
    share: float          # self_time / trace 总时长
    failed: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "span_id": self.span_id, "name": self.name,
            "operation": self.operation,
            "self_ms": round(self.self_ms, 3),
            "total_ms": round(self.total_ms, 3),
            "share": round(self.share, 4),
            "failed": self.failed,
        }


def attribute(trace, *, top: int = 5,
              price_table: Optional[Dict] = None) -> Dict[str, Any]:
    """返回整条 trace 的归因报告。"""
    total_ns = max(1, trace.end_ns - trace.start_ns)
    rows: List[Bottleneck] = []
    for span in trace.spans:
        self_ms = self_time_ms(span, trace)
        rows.append(Bottleneck(
            span.span_id, span.name, span.operation or "(none)",
            self_ms, span.duration_ms, (self_ms * 1_000_000.0) / total_ns,
            span.failed))

    rows_sorted = sorted(rows, key=lambda b: b.self_ms, reverse=True)
    top_list = [b.to_dict() for b in rows_sorted[:top]]

    # —— 成本归因 ——
    cost_by_operation: Dict[str, float] = {}
    unknown_models: set = set()
    total_cost = 0.0
    for span in trace.spans:
        cost, notes = span_cost(span, price_table)
        cost = cost or 0.0
        key = span.operation or "(none)"
        cost_by_operation[key] = cost_by_operation.get(key, 0.0) + cost
        total_cost += cost
        for note in notes:
            if "未知模型" in note:
                unknown_models.add(str(span.attributes.get(A.REQUEST_MODEL) or ""))

    # —— 时间归因：每个操作的 self time 之和 ——
    self_by_operation: Dict[str, float] = {}
    for row in rows:
        self_by_operation[row.operation] = self_by_operation.get(row.operation, 0.0) + row.self_ms

    slowest_op = max(self_by_operation.items(), key=lambda kv: kv[1], default=("", 0.0))
    hottest = rows_sorted[0] if rows_sorted else None

    # 一句话结论（给人看的）
    headline = "无显著瓶颈"
    if hottest is not None:
        headline = "主要耗时在 %s（%.1f%%），操作 %s" % (
            hottest.name or hottest.operation,
            hottest.share * 100.0, hottest.operation)

    return {
        "trace_id": trace.trace_id,
        "duration_ms": round(trace.duration_ms, 3),
        "span_count": len(trace.spans),
        "bottlenecks": top_list,
        "headline": headline,
        "self_time_by_operation": {k: round(v, 3) for k, v in
                                   sorted(self_by_operation.items(),
                                          key=lambda kv: -kv[1])},
        "slowest_operation": {"operation": slowest_op[0],
                              "self_ms": round(slowest_op[1], 3)} if slowest_op[0] else {},
        "cost_usd": round(total_cost, 6),
        "cost_by_operation": {k: round(v, 6) for k, v in
                              sorted(cost_by_operation.items(),
                                     key=lambda kv: -kv[1]) if v > 0},
        "unknown_models": sorted(m for m in unknown_models if m),
    }
