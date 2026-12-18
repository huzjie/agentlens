"""成本计算：token → 美元。

三个容易算错的地方（都按规范写死，不要凭感觉改）：
  1. **cache_read / cache_write 是 input_tokens 的子集。** 语义约定说
     `gen_ai.usage.input_tokens` SHOULD 包含缓存命中的部分，但 Anthropic 等
     厂商的原始字段是「未缓存 input + cache_read + cache_write」分开报的。
     如果直接抄厂商字段，`input_tokens` 里没有缓存那部分 → 总输入被低估。
     本模块的约定：**input_tokens 视为「全部输入」**，cache_read 只是其中
     打折的部分；计算方式 = (input - cache_read) * 全价 + cache_read * 折扣价
     + cache_write * 写入价。若厂商上报不含缓存（可显式 `input_includes_cache=False`），
     则全部按全价算。
  2. **reasoning 是 output 的子集。** 不要再加一遍。
  3. **只算「已知模型」的价。** 未知模型返回 None 而不是 0 ——
     返回 0 会让成本报表「看起来完整」，实际是漏算。
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Tuple

from ..semconv.attributes import A

# 单价：美元 / 百万 token。来源为各厂公开价目表（2026-12 快照），仅用于量级估算。
# 数字会变，请以自己合同价为准 —— 这就是为什么它可以被 JSON 覆盖。
DEFAULT_PRICES: Dict[str, Dict[str, float]] = {
    # model: {input, output, cache_read, cache_write}
    "gpt-4o": {"input": 2.5, "output": 10.0, "cache_read": 1.25, "cache_write": 2.5},
    "gpt-4o-mini": {"input": 0.15, "output": 0.6, "cache_read": 0.075, "cache_write": 0.15},
    "gpt-4.1": {"input": 2.0, "output": 8.0, "cache_read": 0.5, "cache_write": 2.0},
    "gpt-4.1-mini": {"input": 0.4, "output": 1.6, "cache_read": 0.1, "cache_write": 0.4},
    "o1": {"input": 15.0, "output": 60.0, "cache_read": 7.5, "cache_write": 15.0},
    "o3": {"input": 10.0, "output": 40.0, "cache_read": 2.5, "cache_write": 10.0},
    "o3-mini": {"input": 1.1, "output": 4.4, "cache_read": 0.55, "cache_write": 1.1},
    "claude-sonnet-4": {"input": 3.0, "output": 15.0, "cache_read": 0.3, "cache_write": 3.75},
    "claude-opus-4": {"input": 15.0, "output": 75.0, "cache_read": 1.5, "cache_write": 18.75},
    "claude-haiku-4": {"input": 1.0, "output": 5.0, "cache_read": 0.1, "cache_write": 1.25},
    "claude-sonnet-5": {"input": 3.0, "output": 15.0, "cache_read": 0.3, "cache_write": 3.75},
    "gemini-2.5-pro": {"input": 1.25, "output": 10.0, "cache_read": 0.3125, "cache_write": 1.25},
    "gemini-2.5-flash": {"input": 0.3, "output": 2.5, "cache_read": 0.075, "cache_write": 0.3},
    "deepseek-chat": {"input": 0.27, "output": 1.1, "cache_read": 0.07, "cache_write": 0.27},
    "deepseek-reasoner": {"input": 0.55, "output": 2.19, "cache_read": 0.14, "cache_write": 0.55},
}

_PER_MILLION = 1_000_000.0


def price_table() -> Dict[str, Dict[str, float]]:
    return {k: dict(v) for k, v in DEFAULT_PRICES.items()}


def load_prices(path: Optional[str]) -> Dict[str, Dict[str, float]]:
    """读外部价目表（JSON: {model: {input, output, ...}}），覆盖内置。"""
    table = price_table()
    if not path or not os.path.exists(path):
        return table
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return table
    if isinstance(data, dict):
        for model, entry in data.items():
            if isinstance(entry, dict):
                merged = dict(table.get(model, {}))
                merged.update({str(k): float(v) for k, v in entry.items()
                               if isinstance(v, (int, float))})
                table[model] = merged
    return table


def _lookup(model: str, table: Dict[str, Dict[str, float]]) -> Optional[Dict[str, float]]:
    """精确 → 前缀（版本号与日期后缀）匹配。"""
    if not model:
        return None
    if model in table:
        return table[model]
    for key in sorted(table, key=len, reverse=True):
        if model.startswith(key) or key in model:
            return table[key]
    return None


def _num(attrs: Dict[str, Any], key: str, default: float = 0.0) -> float:
    try:
        return float(attrs.get(key, default) or 0.0)
    except (TypeError, ValueError):
        return default


def usage_of(attrs: Dict[str, Any]) -> Dict[str, float]:
    """把语义约定里的用量属性抽出来（cache_write 新旧键都认）。"""
    cache_write = attrs.get(A.USAGE_CACHE_WRITE_V01)
    if cache_write in (None, ""):
        cache_write = attrs.get(A.USAGE_CACHE_WRITE, 0)
    try:
        cache_write_num = float(cache_write or 0.0)
    except (TypeError, ValueError):
        cache_write_num = 0.0
    return {
        "input": _num(attrs, A.USAGE_INPUT_TOKENS),
        "output": _num(attrs, A.USAGE_OUTPUT_TOKENS),
        "cache_read": _num(attrs, A.USAGE_CACHE_READ),
        "cache_write": cache_write_num,
        "reasoning": _num(attrs, A.USAGE_REASONING),
    }


def compute_cost(usage: Dict[str, float], model: str,
                 table: Optional[Dict[str, Dict[str, float]]] = None,
                 *, input_includes_cache: bool = True) -> Tuple[Optional[float], List[str]]:
    """返回 (美元成本或 None, 备注)。"""
    table = table or DEFAULT_PRICES
    price = _lookup(model or "", table)
    notes: List[str] = []
    if price is None:
        return None, ["未知模型 %r：无单价，未计入成本" % model]
    inp = float(usage.get("input", 0.0) or 0.0)
    out = float(usage.get("output", 0.0) or 0.0)
    cache_read = float(usage.get("cache_read", 0.0) or 0.0)
    cache_write = float(usage.get("cache_write", 0.0) or 0.0)

    # 防御：缓存 token 不能超过总输入，超过就按「全量输入」夹住并告警
    if cache_read + cache_write > inp and inp > 0:
        notes.append("cache token 超过 input_tokens：按比例夹到总输入")
        total_cache = cache_read + cache_write
        scale = inp / total_cache if total_cache else 0.0
        cache_read *= scale
        cache_write *= scale

    if input_includes_cache:
        base_in = max(0.0, inp - cache_read - cache_write)
        cost = (base_in * price.get("input", 0.0)
                + cache_read * price.get("cache_read", price.get("input", 0.0))
                + cache_write * price.get("cache_write", price.get("input", 0.0)))
    else:
        # 厂商上报的 input 不含缓存部分
        cost = (inp * price.get("input", 0.0)
                + cache_read * price.get("cache_read", price.get("input", 0.0))
                + cache_write * price.get("cache_write", price.get("input", 0.0)))
    cost += out * price.get("output", 0.0)
    return cost / _PER_MILLION, notes


def span_cost(span, table: Optional[Dict[str, Dict[str, float]]] = None
              ) -> Tuple[Optional[float], List[str]]:
    """只算模型调用类 span。"""
    if span.operation not in ("chat", "text_completion", "generate_content"):
        return 0.0, []
    model = str(span.attributes.get(A.RESPONSE_MODEL)
                or span.attributes.get(A.REQUEST_MODEL) or "")
    usage = usage_of(span.attributes)
    if usage["input"] == 0 and usage["output"] == 0:
        return 0.0, ["无 token 用量属性，未计成本"]
    return compute_cost(usage, model, table)


def trace_cost(trace, table: Optional[Dict[str, Dict[str, float]]] = None
               ) -> Dict[str, Any]:
    """汇总一条 trace 的成本：按模型分组 + 未知模型告警 + 总美元。"""
    table = table or DEFAULT_PRICES
    total = 0.0
    known = 0
    by_model: Dict[str, Dict[str, Any]] = {}
    notes: List[str] = []
    for span in trace.spans:
        if span.operation not in ("chat", "text_completion", "generate_content"):
            continue
        cost, span_notes = span_cost(span, table)
        notes.extend(span_notes)
        if cost is None:
            continue
        label = str(span.attributes.get(A.RESPONSE_MODEL)
                    or span.attributes.get(A.REQUEST_MODEL) or "unknown")
        usage = usage_of(span.attributes)
        slot = by_model.setdefault(label, {"cost": 0.0, "calls": 0,
                                           "input": 0.0, "output": 0.0})
        slot["cost"] += cost
        slot["calls"] += 1
        slot["input"] += usage["input"]
        slot["output"] += usage["output"]
        total += cost
        known += 1
        notes.extend(span_notes)
    return {"total": total, "calls": known, "by_model": by_model,
            "notes": sorted(set(notes))}


def cache_savings(usage: Dict[str, float], model: str,
                  table: Optional[Dict[str, Dict[str, float]]] = None
                  ) -> Tuple[float, float]:
    """返回 (实际成本, 若无缓存的成本) —— 差值即缓存节省。"""
    table = table or DEFAULT_PRICES
    price = _lookup(model or "", table)
    if price is None:
        return 0.0, 0.0
    inp = float(usage.get("input", 0.0) or 0.0)
    out = float(usage.get("output", 0.0) or 0.0)
    cache_read = float(usage.get("cache_read", 0.0) or 0.0)
    cache_write = float(usage.get("cache_write", 0.0) or 0.0)
    full = (inp * price.get("input", 0.0) + out * price.get("output", 0.0)) / _PER_MILLION
    actual, _ = compute_cost(usage, model, table)
    return actual or 0.0, full
