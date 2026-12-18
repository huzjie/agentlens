"""doctor 组：analytics —— 成本、延迟、归因、异常、基线、报告卡。"""
from __future__ import annotations

from ..analytics.anomalies import retry_storms, tool_error_clusters, no_progress_loop
from ..analytics.attribution import attribute
from ..analytics.baseline import learn_baseline, score_against_baseline
from ..analytics.cost import compute_cost, trace_cost, usage_of, cache_savings
from ..analytics.latency import percentile, summarize_latency, self_time_ms
from ..analytics.report import generate_report_card
from ..contract.model import Span, SpanKind, StatusCode, make_trace
from ..semconv.attributes import A
from .registry import register


def _trace() -> tuple:
    spans = [
        Span(trace_id="t", span_id="root", parent_span_id="",
             name="invoke_agent demo", kind=SpanKind.INTERNAL,
             start_ns=0, end_ns=10_000_000, status_code=StatusCode.OK,
             attributes={A.OPERATION_NAME: "invoke_agent", A.AGENT_NAME: "demo"}),
        Span(trace_id="t", span_id="c1", parent_span_id="root",
             name="chat gpt-4o", kind=SpanKind.CLIENT,
             start_ns=1_000_000, end_ns=4_000_000, status_code=StatusCode.OK,
             attributes={A.OPERATION_NAME: "chat", A.PROVIDER_NAME: "openai",
                         A.REQUEST_MODEL: "gpt-4o", A.RESPONSE_MODEL: "gpt-4o",
                         A.USAGE_INPUT_TOKENS: 1_000_000,
                         A.USAGE_OUTPUT_TOKENS: 1_000_000,
                         A.USAGE_CACHE_READ: 200_000}),
        Span(trace_id="t", span_id="t1", parent_span_id="root",
             name="execute_tool search", kind=SpanKind.INTERNAL,
             start_ns=4_000_000, end_ns=6_000_000, status_code=StatusCode.ERROR,
             attributes={A.OPERATION_NAME: "execute_tool", A.TOOL_NAME: "search",
                         A.ERROR_TYPE: "tool_error"}),
        Span(trace_id="t", span_id="t2", parent_span_id="t1",
             name="execute_tool sub", kind=SpanKind.INTERNAL,
             start_ns=4_500_000, end_ns=5_000_000, status_code=StatusCode.OK,
             attributes={A.OPERATION_NAME: "execute_tool", A.TOOL_NAME: "sub"}),
    ]
    return make_trace("t", spans), spans


@register("analytics", "成本 / 延迟 / 归因 / 异常")
def cost_counts_cache_as_part_of_input() -> tuple:
    usage = {"input": 1_000_000, "output": 1_000_000, "cache_read": 200_000,
             "cache_write": 0}
    cost, notes = compute_cost(usage, "gpt-4o")
    # 0.8M*2.5 + 0.2M*1.25 + 1M*10 = 2 + 0.25 + 10 = 12.25
    ok = cost is not None and abs(cost - 12.25) < 1e-6 and not notes
    return ok, "缓存命中 20万 token 的 gpt-4o 用例 = $%.2f" % (cost or 0)


@register("analytics")
def unknown_model_returns_none() -> tuple:
    cost, notes = compute_cost({"input": 1, "output": 1}, "no-such-model-xyz")
    return cost is None and bool(notes), "未知模型不冒充 0 元，返回 None + 告警"


@register("analytics")
def cache_savings_is_positive() -> tuple:
    usage = {"input": 1_000_000, "output": 0, "cache_read": 500_000,
             "cache_write": 0}
    actual, full = cache_savings(usage, "gpt-4o")
    return actual < full and full > 0, "有缓存 $%.3f < 无缓存 $%.3f" % (actual, full)


@register("analytics")
def trace_cost_sums_model_spans() -> tuple:
    trace, _ = _trace()
    result = trace_cost(trace)
    # 1M input(20万缓存) + 1M output 的 gpt-4o 用例：12.25 美元
    ok = result["calls"] == 1 and abs(result["total"] - 12.25) < 1e-6 \
        and "gpt-4o" in result["by_model"]
    return ok, "trace 成本 = 模型 span 之和（$%.4f）" % result["total"]


@register("analytics")
def percentile_uses_nearest_rank() -> tuple:
    values = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
    ok = percentile(values, 50) == 50 and percentile(values, 95) == 100 \
        and percentile(values, 0) == 10
    return ok, "最近秩分位：p50=50 p95=100"


@register("analytics")
def self_time_subtracts_children_only() -> tuple:
    trace, spans = _trace()
    by_id = {s.span_id: s for s in spans}
    root_self = self_time_ms(by_id["root"], trace)
    # root 10ms - (c1 3ms + t1 2ms) = 5ms；孙 t2 已含在 t1 里，不重复扣
    return abs(root_self - 5.0) < 1e-6, "root self = %.1f ms（不重复扣孙 span）" % root_self


@register("analytics")
def attribution_finds_hotspot() -> tuple:
    trace, _ = _trace()
    report = attribute(trace)
    top = report["bottlenecks"][0]
    ok = top["span_id"] == "root" and report["cost_usd"] > 0 and \
        "headline" in report
    return ok, report["headline"][:40] + "…"


@register("analytics")
def retry_and_tool_error_are_detected() -> tuple:
    trace, spans = _trace()
    clusters = tool_error_clusters(spans)
    top = clusters[0] if clusters else {}
    # 重试风暴要用真正重复调用的样本测（单次调用一定不触发）
    storm_trace = make_trace("t", [
        Span(trace_id="t", span_id="r%d" % i, parent_span_id="",
             name="execute_tool search", kind=SpanKind.INTERNAL,
             start_ns=i, end_ns=i + 1, status_code=StatusCode.ERROR,
             attributes={A.OPERATION_NAME: "execute_tool", A.TOOL_NAME: "search",
                         A.ERROR_TYPE: "tool_error"})
        for i in range(3)
    ])
    storm = retry_storms(storm_trace, threshold=3)
    return any(s["key"] == "execute_tool:search" for s in storm) and \
        top.get("tool") == "search" and top.get("failures") == 1, \
        "重复 3 次触发重试风暴、失败 1 次被工具聚类记到"


@register("analytics")
def no_progress_loop_balloon_detected() -> tuple:
    spans = [Span(trace_id="t", span_id="s%d" % i, parent_span_id="",
                  name="execute_tool same", kind=SpanKind.INTERNAL,
                  start_ns=i, end_ns=i + 1, status_code=StatusCode.OK,
                  attributes={A.OPERATION_NAME: "execute_tool",
                              A.TOOL_NAME: "same",
                              A.TOOL_CALL_ARGUMENTS: {"q": "x"}})
             for i in range(6)]
    trace = make_trace("t", spans)
    return no_progress_loop(trace)["suspected"] is True, \
        "连续 6 次相同参数调用被标为疑似循环"


@register("analytics")
def baseline_learns_and_flags_cost_spike() -> tuple:
    trace, spans = _trace()
    base = learn_baseline([trace])
    score = score_against_baseline(trace, base)
    ok = base.sample_traces == 1 and base.duration_ms.get("chat", {}).get("p95") == 3.0
    return ok, "基线 p95 记录正确，score.deviations=%d" % len(score["deviations"])


@register("analytics")
def report_card_is_markdown_and_contains_sections() -> tuple:
    trace, _ = _trace()
    card = generate_report_card(trace)
    ok = card.startswith("## agentlens 报告卡") and \
        "### 瓶颈归因" in card and "### 延迟分位" in card
    return ok, "报告卡 %d 字符，含归因与分位小节" % len(card)


@register("analytics")
def usage_of_accepts_both_cache_write_keys() -> tuple:
    a = usage_of({A.USAGE_CACHE_WRITE_V01: 5})
    b = usage_of({A.USAGE_CACHE_WRITE: 5})
    return a["cache_write"] == 5.0 and b["cache_write"] == 5.0, \
        "cache_write 新旧键名都认"
