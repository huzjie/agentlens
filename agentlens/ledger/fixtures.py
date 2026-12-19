"""示例数据：一条「像真账本」的多模型 trace（账本层自己的夹具）。

与 agentlens.demo 是两条线：demo 给 `grade` / `anomalies` 用（缺属性、
重试风暴），这里给 `ledger` 用 —— 重点是**钱**：不同模型、缓存命中、
reasoning token、缺 token 的工具调用、未知模型（必须被拒绝入账）。

刻意保留了「不完美」：
  - 第二条 chat span 缺 `gen_ai.usage.cache_read` → 成本按全价（缓存没命中）
  - 第三条是 `generate_content`（Gemini）
  - 第四条是未知模型 `acme-xl-9` → 不入账，进 rejected
  - 第五条 `execute_tool` → 非模型调用，不计成本
"""
from __future__ import annotations

from typing import Any, Dict, List

TID = "7a2e4c9d1b8f3a6e5c0d2b7f4a1e9c3d"
TID2 = "7a2e4c9d1b8f3a6e5c0d2b7f4a1e9c3e"


def span(trace_id: str, span_id: str, *, model: str = "", op: str = "chat",
         input_tokens: int = 0, output_tokens: int = 0, cache_read: int = 0,
         cache_write: int = 0, reasoning: int = 0, start_ms: int = 0,
         duration_ms: int = 0, provider: str = "openai",
         response_model: str = "") -> Dict[str, Any]:
    """造一条最小可用 span（dict 形式，直接喂 ledger）。"""
    attrs: Dict[str, Any] = {"gen_ai.operation.name": op}
    if provider:
        attrs["gen_ai.provider.name"] = provider
    if model:
        attrs["gen_ai.request.model"] = model
    if response_model:
        attrs["gen_ai.response.model"] = response_model
    if input_tokens:
        attrs["gen_ai.usage.input_tokens"] = input_tokens
    if output_tokens:
        attrs["gen_ai.usage.output_tokens"] = output_tokens
    if cache_read:
        attrs["gen_ai.usage.cache_read.input_tokens"] = cache_read
    if cache_write:
        attrs["gen_ai.usage.cache_write.input_tokens"] = cache_write
    if reasoning:
        attrs["gen_ai.usage.reasoning.output_tokens"] = reasoning
    return {
        "trace_id": trace_id,
        "span_id": span_id,
        "parent_span_id": "",
        "name": "%s %s" % (op, model or "tool"),
        "operation": op,
        "start_ns": start_ms * 1_000_000,
        "end_ns": (start_ms + duration_ms) * 1_000_000,
        "attributes": attrs,
        "resource": {"service.name": "ledger-demo"},
    }


def demo_ledger_spans() -> List[Dict[str, Any]]:
    """两天的账目样本（含跨日，趋势图才有东西看）。"""
    day1 = 1734500000_000          # 2024-12-18 04:13 UTC（秒级 epoch 的 ms 倍）
    day2 = 1734600000_000
    spans: List[Dict[str, Any]] = []

    # 第一天：gpt-4o chat，带缓存命中
    spans.append(span(TID, "led0000000000001", model="gpt-4o", op="chat",
                      input_tokens=12000, output_tokens=420, cache_read=9000,
                      cache_write=500, duration_ms=320, start_ms=day1,
                      response_model="gpt-4o-2024-08-06"))
    # 第一天：claude 写缓存
    spans.append(span(TID, "led0000000000002", model="claude-sonnet-4",
                      op="chat", provider="anthropic", input_tokens=8000,
                      output_tokens=900, cache_read=6000, cache_write=1500,
                      duration_ms=410, start_ms=day1 + 400))
    # 第一天：gemini generate_content
    spans.append(span(TID, "led0000000000003", model="gemini-2.5-flash",
                      op="generate_content", provider="google",
                      input_tokens=5000, output_tokens=1200, duration_ms=180,
                      start_ms=day1 + 900))
    # 第一天：reasoning 模型（reasoning 是 output 子集）
    spans.append(span(TID, "led0000000000004", model="o3", op="chat",
                      input_tokens=3000, output_tokens=2000, reasoning=1500,
                      duration_ms=2500, start_ms=day1 + 1200))
    # 第一天：未知模型（必须被拒绝入账）
    spans.append(span(TID, "led0000000000005", model="acme-xl-9", op="chat",
                      input_tokens=1000, output_tokens=500, duration_ms=300,
                      start_ms=day1 + 2000))
    # 第一天：工具调用（不参与计费）
    spans.append(span(TID, "led0000000000006", op="execute_tool",
                      duration_ms=80, start_ms=day1 + 2400, provider=""))

    # 第二天：gpt-4o-mini 便宜模型 + 一个 long-context
    spans.append(span(TID2, "led0000000000007", model="gpt-4o-mini", op="chat",
                      input_tokens=21000, output_tokens=800, cache_read=15000,
                      duration_ms=210, start_ms=day2))
    spans.append(span(TID2, "led0000000000008", model="deepseek-chat", op="chat",
                      provider="deepseek", input_tokens=6000, output_tokens=700,
                      duration_ms=260, start_ms=day2 + 300))
    return spans


def demo_entries() -> List[Dict[str, Any]]:
    """把 demo_ledger_spans 直接转成账目行（给对账示例当「我算的」）。"""
    from . import spanline
    from .pricing import PriceTable

    entries, _rej = spanline.entries_from_spans(demo_ledger_spans(),
                                                PriceTable.builtin())
    return entries
