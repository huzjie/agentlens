"""把一条 span 变成「账本行」（entry）——唯一的转换点。

一条 entry（dict，字段顺序固定，便于 diff）：
    {
      "trace_id": "...", "span_id": "...",
      "ts": 1734500000.123,           # 秒（float，便于人读）；但排序用 start_ns
      "operation": "chat",
      "model": "gpt-4o",              # 归一后的模型名（价目表键）
      "provider": "openai",
      "usage": {"input": 1200, "output": 300, "cache_read": 0,
                "cache_write": 0, "reasoning": 0},
      "cost": "0.004800",             # Decimal 序列化成字符串
      "price_source": "exact"         # exact / base / wildcard / none
    }

不变量（不满足就不给行，返回 (None, reason)）：
  - trace_id / span_id 非空；
  - operation 是**模型调用类**（chat / text_completion / generate_content），
    工具调用、检索、嵌入不计入模型成本（它们没有 token 价）；
  - 成本算得出来（价目表命中）；未知模型不进账，单独进 unknown 清单。
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from . import textnorm, usage as usage_mod
from .pricing import ModelPrice, PriceTable

# 只给模型调用计费。与语义约定的 gen_ai.operation.name 取值对齐。
BILLABLE_OPERATIONS = ("chat", "text_completion", "generate_content")

K_REQUEST_MODEL = "gen_ai.request.model"
K_RESPONSE_MODEL = "gen_ai.response.model"
K_PROVIDER = "gen_ai.provider.name"
K_PROVIDER_OLD = "gen_ai.system"


@dataclass
class EntryResult:
    """转换结果：要么 entry，要么 reason（两者互斥）。"""

    entry: Optional[Dict[str, Any]] = None
    reason: str = ""
    billable: bool = True

    @property
    def ok(self) -> bool:
        return self.entry is not None


def entry_from_span(span: Any, table: Optional[PriceTable] = None,
                    *, input_includes_cache: bool = True
                    ) -> EntryResult:
    """把 span 转成账本行。`span` 可以是 Span 对象或 dict。"""
    table = table or PriceTable.builtin()
    trace_id = _attr(span, "trace_id")
    span_id = _attr(span, "span_id")
    if not trace_id or not span_id:
        return EntryResult(reason="缺少 trace_id / span_id", billable=False)

    operation = usage_mod_operation(span)
    if operation not in BILLABLE_OPERATIONS:
        return EntryResult(reason="operation=%s 非模型调用，不计成本" % operation,
                           billable=False)

    model_raw = _model_of(span)
    if not model_raw:
        return EntryResult(reason="没有 gen_ai.request.model / response.model",
                           billable=True)
    price, how = table.lookup(model_raw)
    if price is None:
        return EntryResult(reason="未知模型 %r（价目表无此模型）" % model_raw,
                           billable=True)

    attrs = _attrs(span)
    usage = usage_mod.normalize_usage(usage_mod.usage_from_attrs(attrs))
    if usage["input"] == 0 and usage["output"] == 0:
        return EntryResult(reason="无 token 用量，未计成本", billable=True)

    cost_dec, notes = price.unit_cost(usage, input_includes_cache=input_includes_cache)
    start_ns = int(_attr(span, "start_ns") or 0)
    entry: Dict[str, Any] = {
        "trace_id": str(trace_id),
        "span_id": str(span_id),
        "ts": round(start_ns / 1e9, 3) if start_ns else 0.0,
        "operation": operation,
        "model": textnorm.normalize_model(model_raw),
        "model_raw": str(model_raw),
        "provider": _provider_of(span),
        "usage": {k: _round_int(usage[k]) for k in
                  ("input", "output", "cache_read", "cache_write", "reasoning")},
        "cost": _amount_str(cost_dec),
        "price_source": how,
    }
    if notes:
        entry["notes"] = list(notes)
    return EntryResult(entry=entry)


def usage_mod_operation(span: Any) -> str:
    """span 的 operation：优先 attributes 里的 gen_ai.operation.name，再看 span.operation。"""
    attrs = _attrs(span)
    raw = attrs.get("gen_ai.operation.name") or _attr(span, "operation") or ""
    return textnorm.normalize_op(str(raw))


def _model_of(span: Any) -> str:
    attrs = _attrs(span)
    for key in (K_RESPONSE_MODEL, K_REQUEST_MODEL):
        value = attrs.get(key)
        if value:
            return str(value)
    # 兼容旧字段 / 小写写法
    for key in ("model", "gen_ai.model"):
        value = attrs.get(key)
        if value:
            return str(value)
    return ""


def _provider_of(span: Any) -> str:
    attrs = _attrs(span)
    value = attrs.get(K_PROVIDER) or attrs.get(K_PROVIDER_OLD) or ""
    return str(value).strip().lower()


def _attrs(span: Any) -> Dict[str, Any]:
    if isinstance(span, dict):
        attrs = span.get("attributes") or span.get("attrs") or {}
        # 兼容把属性直接摊平在 dict 上的写法（JSONL 导入时常见）
        merged = {k: v for k, v in span.items()
                  if isinstance(k, str) and (k.startswith("gen_ai.") or k.startswith("usage."))}
        merged.update(attrs if isinstance(attrs, dict) else {})
        return merged
    return dict(getattr(span, "attributes", {}) or {})


def _attr(span: Any, name: str) -> Any:
    if isinstance(span, dict):
        return span.get(name)
    return getattr(span, name, None)


def _round_int(value: Any) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return 0


def _amount_str(amount: Any) -> str:
    from .nano import amount_str
    return amount_str(Decimal(str(amount)))


def entries_from_spans(spans: List[Any], table: Optional[PriceTable] = None
                       ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """批量转换：返回 (entries, rejected)。rejected 每条含 span_id + reason。"""
    table = table or PriceTable.builtin()
    entries: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    for span in spans:
        result = entry_from_span(span, table)
        if result.ok:
            entries.append(result.entry)
        elif result.billable:
            rejected.append({"span_id": str(_attr(span, "span_id") or ""),
                             "trace_id": str(_attr(span, "trace_id") or ""),
                             "reason": result.reason})
    return entries, rejected
