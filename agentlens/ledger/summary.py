"""单条 trace 的成本拆解（C3）。

输出结构（可直接 JSON 序列化，也可以渲染成报告）：
    {
      "trace_id": "...",
      "total": "0.004800",
      "entries": 2,
      "by_model": {"gpt-4o": {"entries":1, "cost":"0.004800",
                              "input":1200, "output":300}},
      "by_operation": {"chat": "0.004800"},
      "by_prompt": {...},           # 可选：prompt_name 属性分组
      "unknown_models": [],
      "rejected": [{"span_id":…, "reason":…}],
      "derived": false              # 是否出现过反推用量
    }
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import spanline
from .nano import amount_str, quantize, to_decimal
from .pricing import PriceTable


def _empty() -> Dict[str, Any]:
    return {"trace_id": "", "total": "0.000000", "entries": 0,
            "by_model": {}, "by_operation": {}, "unknown_models": [],
            "rejected": [], "derived": False}


def summarize_trace(trace_id: str, spans: List[Any],
                    table: Optional[PriceTable] = None) -> Dict[str, Any]:
    """一条 trace 的成本拆解。spans 是 Span 对象列表（或 dict 列表）。"""
    table = table or PriceTable.builtin()
    out = _empty()
    out["trace_id"] = trace_id
    entries, rejected = spanline.entries_from_spans(spans, table)
    out["rejected"] = rejected
    total = to_decimal(0)
    for entry in entries:
        cost = to_decimal(entry["cost"])
        total += cost
        model = entry["model"]
        slot = out["by_model"].setdefault(
            model, {"entries": 0, "cost": to_decimal(0),
                    "input": 0, "output": 0, "cache_read": 0})
        slot["entries"] += 1
        slot["cost"] = slot["cost"] + cost
        usage = entry.get("usage") or {}
        slot["input"] += int(usage.get("input", 0) or 0)
        slot["output"] += int(usage.get("output", 0) or 0)
        slot["cache_read"] += int(usage.get("cache_read", 0) or 0)
        op = entry["operation"]
        out["by_operation"][op] = out["by_operation"].get(op, to_decimal(0)) + cost
    out["total"] = amount_str(quantize(total))
    out["entries"] = len(entries)
    out["by_model"] = {
        k: {"entries": v["entries"], "cost": amount_str(quantize(v["cost"])),
            "input": v["input"], "output": v["output"],
            "cache_read": v["cache_read"]}
        for k, v in sorted(out["by_model"].items())
    }
    out["by_operation"] = {k: amount_str(quantize(v))
                           for k, v in sorted(out["by_operation"].items())}
    out["unknown_models"] = sorted({r["reason"] for r in rejected
                                    if "未知模型" in r.get("reason", "")})
    out["derived"] = any(b.get("derived") for b in out["by_model"].values())
    return out


def summarize_spans(spans: List[Any], table: Optional[PriceTable] = None) -> Dict[str, Any]:
    """批量汇总（按 trace_id 分组）。返回 {'traces': {trace_id: 摘要}, 'total': …}。"""
    groups: Dict[str, List[Any]] = {}
    for span in spans:
        tid = span.get("trace_id") if isinstance(span, dict) else getattr(span, "trace_id", "")
        groups.setdefault(str(tid or ""), []).append(span)
    traces = {tid: summarize_trace(tid, items, table) for tid, items in sorted(groups.items())}
    total = to_decimal(0)
    for summary in traces.values():
        total += to_decimal(summary["total"])
    return {"traces": traces, "total": amount_str(quantize(total)),
            "trace_count": len(traces)}


def cost_by_model(entries: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """按模型汇总（entries 直接给，跳过 span 解析）。"""
    out: Dict[str, Dict[str, Any]] = {}
    for entry in entries:
        model = str(entry.get("model") or "unknown")
        slot = out.setdefault(model, {"entries": 0, "cost": to_decimal(0),
                                      "input": 0, "output": 0, "cache_read": 0})
        slot["entries"] += 1
        slot["cost"] = slot["cost"] + to_decimal(entry.get("cost", 0))
        u = entry.get("usage") or {}
        slot["input"] += int(u.get("input", 0) or 0)
        slot["output"] += int(u.get("output", 0) or 0)
        slot["cache_read"] += int(u.get("cache_read", 0) or 0)
    return {
        k: {"entries": v["entries"], "cost": amount_str(quantize(v["cost"])),
            "input": v["input"], "output": v["output"], "cache_read": v["cache_read"]}
        for k, v in sorted(out.items())
    }


def cost_by_dimension(entries: List[Dict[str, Any]], dimension: str
                      ) -> Dict[str, Dict[str, Any]]:
    """任意维度分组（trace_id / operation / model / provider）。"""
    field = {"trace": "trace_id", "operation": "operation",
             "model": "model", "provider": "provider"}.get(dimension, dimension)
    out: Dict[str, Dict[str, Any]] = {}
    for entry in entries:
        key = str(entry.get(field) or "(none)")
        slot = out.setdefault(key, {"entries": 0, "cost": to_decimal(0),
                                    "tokens": 0})
        slot["entries"] += 1
        slot["cost"] = slot["cost"] + to_decimal(entry.get("cost", 0))
        u = entry.get("usage") or {}
        slot["tokens"] += int(u.get("input", 0) or 0) + int(u.get("output", 0) or 0)
    return {
        k: {"entries": v["entries"], "cost": amount_str(quantize(v["cost"])),
            "tokens": v["tokens"]}
        for k, v in sorted(out.items(), key=lambda kv: str(kv[0]))
    }


def top_expensive(entries: List[Dict[str, Any]], limit: int = 10) -> List[Dict[str, Any]]:
    """最贵的 N 条账目行（按 cost 倒序）。"""
    ordered = sorted(entries, key=lambda e: to_decimal(e.get("cost", 0)), reverse=True)
    return ordered[:limit] if limit and limit > 0 else ordered
