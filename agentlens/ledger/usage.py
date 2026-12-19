"""用量（token）抽取：从 span 属性里把 5 个 token 字段解出来，并处理口径陷阱。

三个必须写死的口径（与 agentlens.analytics.cost 一致）：
  1. cache_read / cache_write 是 input 的子集 —— 不是额外输入；
  2. reasoning 是 output 的子集 —— 不再加一遍；
  3. 新旧键名都认：`gen_ai.usage.cache_creation.input_tokens`（旧）与
     `gen_ai.usage.cache_write.input_tokens`（0.1.0 新名）。

返回值统一是 dict：input / output / cache_read / cache_write / reasoning，
外加 `derived` 标记（是否由 output 反推出来）—— 反推值必须能被审计看见。
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

# 直接写字符串而不是 import semconv，避免 ledger 在 check_layers 里被算成
# 依赖 semconv 层（ledger 只允许依赖 contract 层）。
K_INPUT = "gen_ai.usage.input_tokens"
K_OUTPUT = "gen_ai.usage.output_tokens"
K_CACHE_READ = "gen_ai.usage.cache_read.input_tokens"
K_CACHE_WRITE_OLD = "gen_ai.usage.cache_creation.input_tokens"
K_CACHE_WRITE_V01 = "gen_ai.usage.cache_write.input_tokens"
K_REASONING = "gen_ai.usage.reasoning.output_tokens"

# 厂商原始字段（OpenAI usage 风格），用于没有 gen_ai.* 的旧埋点
V_PROMPT = "usage.prompt_tokens"
V_COMPLETION = "usage.completion_tokens"
V_CACHED = "usage.prompt_tokens_details.cached_tokens"
V_REASONING = "usage.completion_tokens_details.reasoning_tokens"


def _num(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _first(attrs: Dict[str, Any], keys: Tuple[str, ...]) -> Optional[float]:
    for key in keys:
        if key in attrs:
            value = _num(attrs.get(key))
            if value is not None:
                return value
    return None


def usage_from_attrs(attrs: Dict[str, Any]) -> Dict[str, Any]:
    """抽用量。缺失 → 0；reasoning 缺省 0（不是加在 output 上）。"""
    input_tokens = _first(attrs, (K_INPUT,)) or 0.0
    output_tokens = _first(attrs, (K_OUTPUT,)) or 0.0
    cache_read = _first(attrs, (K_CACHE_READ,)) or 0.0
    cache_write = _first(attrs, (K_CACHE_WRITE_V01, K_CACHE_WRITE_OLD)) or 0.0
    reasoning = _first(attrs, (K_REASONING,)) or 0.0

    if input_tokens == 0 and output_tokens == 0:
        # 回退到厂商字段（老埋点没有 gen_ai.*）
        vendor_in = _first(attrs, (V_PROMPT,))
        vendor_out = _first(attrs, (V_COMPLETION,))
        if vendor_in is not None:
            input_tokens = vendor_in
        if vendor_out is not None:
            output_tokens = vendor_out
        if not cache_read:
            cache_read = _first(attrs, (V_CACHED,)) or 0.0
        if not reasoning:
            reasoning = _first(attrs, (V_REASONING,)) or 0.0

    return {
        "input": input_tokens,
        "output": output_tokens,
        "cache_read": cache_read,
        "cache_write": cache_write,
        "reasoning": reasoning,
        "derived": False,
    }


def normalize_usage(usage: Dict[str, Any]) -> Dict[str, Any]:
    """补全字段 + 防御负值/缓存超输入。非破坏性（返回新 dict）。"""
    out = {
        "input": max(0.0, float(usage.get("input", 0.0) or 0.0)),
        "output": max(0.0, float(usage.get("output", 0.0) or 0.0)),
        "cache_read": max(0.0, float(usage.get("cache_read", 0.0) or 0.0)),
        "cache_write": max(0.0, float(usage.get("cache_write", 0.0) or 0.0)),
        "reasoning": max(0.0, float(usage.get("reasoning", 0.0) or 0.0)),
        "derived": bool(usage.get("derived", False)),
    }
    total_cache = out["cache_read"] + out["cache_write"]
    if total_cache > out["input"] and total_cache > 0:
        scale = out["input"] / total_cache if total_cache else 0.0
        out["cache_read"] *= scale
        out["cache_write"] *= scale
    # reasoning 是 output 子集
    if out["reasoning"] > out["output"] and out["output"] > 0:
        out["reasoning"] = out["output"]
    return out


def total_billable(usage: Dict[str, Any]) -> float:
    """计费 token 数（缓存单独计价，不重复计进 input）。"""
    u = normalize_usage(usage)
    return u["input"] + u["output"]


def derive_usage_from_duration(duration_ms: float, rate_ktps: float = 0.09
                               ) -> Dict[str, Any]:
    """没有 token 字段时，按「输出速度」反推一个近似 output（并标记 derived）。

    仅用于**审计估值**（例如「这条 trace 理论上花了多少」），绝不用来给出
    可入账的账单数字。rate_ktps 单位：千 token / 毫秒（0.09 ≈ 90 token/s）。
    """
    out = max(0.0, float(duration_ms or 0.0) * max(0.0, float(rate_ktps)))
    return {"input": 0.0, "output": out, "cache_read": 0.0, "cache_write": 0.0,
            "reasoning": 0.0, "derived": True}


def merge_usage(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    """合并两次用量（补报场景）：逐字段相加，derived 取或。"""
    keys = ("input", "output", "cache_read", "cache_write", "reasoning")
    return {k: float(a.get(k, 0.0) or 0.0) + float(b.get(k, 0.0) or 0.0)
            for k in keys} | {"derived": bool(a.get("derived")) or bool(b.get("derived"))}
