"""ledger 的门面：给 CLI / 示例 / 外部程序用的一站式函数。

每个函数只做编排（读 → 算 → 写），不做业务计算 —— 计算都在各子模块，
这样「报告里的数字」和「单测验证的数字」永远是同一套代码算出来的。
"""
from __future__ import annotations

import json
import os
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import audit, export, hashchain, lockfile, reconcile, report, spanline, summary, trend, valuation
from .nano import amount_str, quantize, to_decimal
from .pricing import PriceTable, load_prices


# ---------------------------------------------------------------------- 输入

def load_spans_from_file(path: str) -> List[Any]:
    """读 span 文件：支持 OTLP JSON（扁平数组 / resourceSpans）与 JSONL。

    与 agentlens 的 collector 不同，这里**不依赖** collector 层 ——
    ledger 要能单独跑在「只有 JSONL 导出」的机器上。
    """
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    stripped = text.lstrip("\ufeff \r\n\t")
    spans: List[Any] = []
    if stripped.startswith("[") or stripped.startswith("{"):
        try:
            data = json.loads(text)
            return _spans_from_json(data)
        except ValueError:
            pass        # 可能是 JSONL：逐行解析
    for lineno, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        spans.extend(_spans_from_json(item))
    return spans


def _spans_from_json(data: Any) -> List[Dict[str, Any]]:
    """从任意 JSON 形状里把 span 抽出来（dict 形式）。

    支持三种形状：
      1. OTLP：resourceSpans[].scopeSpans[].spans[]（含旧字段 instrumentationLibrarySpans）
      2. 扁平 OTLP span：traceId / spanId / attributes[].key+value
      3. 账本夹具：trace_id / span_id / attributes{}（下划线字段、属性已是 dict）
    """
    out: List[Dict[str, Any]] = []
    if isinstance(data, list):
        for item in data:
            out.extend(_spans_from_json(item))
        return out
    if not isinstance(data, dict):
        return out
    # 1) resourceSpans[].scopeSpans[].spans[]
    for resource in data.get("resourceSpans") or []:
        for scope in resource.get("scopeSpans") or resource.get("instrumentationLibrarySpans") or []:
            for span in scope.get("spans") or []:
                out.append(_flatten_otlp_span(span, resource, scope))
    # 2) 扁平 span 数组
    if "spans" in data and isinstance(data["spans"], list):
        for span in data["spans"]:
            out.append(_flatten_otlp_span(span, {}, {}))
    if "traceId" in data:
        out.append(_flatten_otlp_span(data, {}, {}))
    # 3) 已经是账本形状（snake_case + attributes 已是 dict）
    if "trace_id" in data and "span_id" in data:
        out.append(_flatten_snake_span(data))
    return out


def _flatten_snake_span(span: Dict[str, Any]) -> Dict[str, Any]:
    """snake_case span → 统一形状。attributes 里若是 OTLP key/value 列表也要转。"""
    attrs = span.get("attributes")
    if isinstance(attrs, list):
        flat: Dict[str, Any] = {}
        for item in attrs:
            if isinstance(item, dict) and "key" in item:
                flat[item["key"]] = _otlp_value(item.get("value"))
        attrs = flat
    if not isinstance(attrs, dict):
        attrs = {}
    return {
        "trace_id": str(span.get("trace_id") or ""),
        "span_id": str(span.get("span_id") or ""),
        "parent_span_id": str(span.get("parent_span_id") or ""),
        "name": str(span.get("name", "")),
        "operation": str(attrs.get("gen_ai.operation.name", "")
                         or span.get("operation", "")),
        "start_ns": int(span.get("start_ns") or span.get("startTimeUnixNano") or 0),
        "end_ns": int(span.get("end_ns") or span.get("endTimeUnixNano") or 0),
        "attributes": attrs,
        "resource": span.get("resource") if isinstance(span.get("resource"), dict) else {},
    }


def _flatten_otlp_span(span: Dict[str, Any], resource: Dict[str, Any],
                       scope: Dict[str, Any]) -> Dict[str, Any]:
    """OTLP span → 账本用的扁平 dict（trace_id / span_id / attributes / start_ns…）。"""
    attrs: Dict[str, Any] = {}
    for item in span.get("attributes") or []:
        if isinstance(item, dict) and "key" in item:
            attrs[item["key"]] = _otlp_value(item.get("value"))
    res_attrs: Dict[str, Any] = {}
    for item in (resource.get("resource") or {}).get("attributes") or []:
        if isinstance(item, dict) and "key" in item:
            res_attrs[item["key"]] = _otlp_value(item.get("value"))
    return {
        "trace_id": str(span.get("traceId") or span.get("trace_id") or ""),
        "span_id": str(span.get("spanId") or span.get("span_id") or ""),
        "parent_span_id": str(span.get("parentSpanId") or span.get("parent_span_id") or ""),
        "name": str(span.get("name", "")),
        "operation": str(attrs.get("gen_ai.operation.name", "") or span.get("operation", "")),
        "start_ns": int(span.get("startTimeUnixNano") or span.get("start_ns") or 0),
        "end_ns": int(span.get("endTimeUnixNano") or span.get("end_ns") or 0),
        "attributes": attrs,
        "resource": res_attrs,
    }


def _otlp_value(value: Any) -> Any:
    if not isinstance(value, dict) or not value:
        return value
    if "stringValue" in value:
        return value["stringValue"]
    if "intValue" in value:
        try:
            return int(value["intValue"])
        except (TypeError, ValueError):
            return value["intValue"]
    if "doubleValue" in value:
        return value["doubleValue"]
    if "boolValue" in value:
        return value["boolValue"]
    return value


# ---------------------------------------------------------------------- 处理

def entries_from_file(path: str, table: Optional[PriceTable] = None
                      ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """文件 → (entries, rejected)。"""
    spans = load_spans_from_file(path)
    return spanline.entries_from_spans(spans, table or PriceTable.builtin())


def close_from_file(path: str, ledger_path: str, period: str,
                    table: Optional[PriceTable] = None,
                    rules_seed: str = "") -> Dict[str, Any]:
    """把一份 span 文件关进账本，返回 {record, lock, summary}。

    幂等：同一个 period 已关闭时抛出 LedgerError（append-only，不覆盖）。
    """
    from . import ledger as ledger_mod

    records = ledger_mod.read_ledger(ledger_path)
    if ledger_mod.has_period(records, period):
        raise ledger_mod.LedgerError("周期 %s 已关闭，不能重复关账" % period)
    entries, rejected = entries_from_file(path, table)
    record = ledger_mod.close_period(ledger_path, period, entries,
                                     meta={"rejected": len(rejected)})
    summary_obj = _summarize_entries(entries)
    lock = lockfile.build_lock(
        period, {"entries": summary_obj["entries"], "total": summary_obj["total"],
                 "by_model": summary_obj["by_model"]},
        ledger_head=record["digest"],
        rules_digest_value=lockfile.rules_digest(table or PriceTable.builtin(),
                                                 rules_seed))
    return {"record": record, "lock": lock, "summary": summary_obj,
            "rejected": rejected}


def _summarize_entries(entries: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = sum((to_decimal(e.get("cost", 0)) for e in entries), Decimal("0"))
    by_model: Dict[str, Any] = {}
    by_operation: Dict[str, Any] = {}
    for entry in entries:
        cost = to_decimal(entry.get("cost", 0))
        model = str(entry.get("model") or "unknown")
        op = str(entry.get("operation") or "")
        by_model[model] = {"entries": (by_model.get(model) or {}).get("entries", 0) + 1,
                           "cost": amount_str((to_decimal((by_model.get(model) or {}).get("cost", 0)) + cost))}
        by_operation[op] = amount_str((to_decimal(by_operation.get(op, 0)) + cost))
    return {"entries": len(entries), "total": amount_str(quantize(total)),
            "by_model": dict(sorted(by_model.items())),
            "by_operation": dict(sorted(by_operation.items()))}


def run_audit(entries: List[Dict[str, Any]], table: Optional[PriceTable] = None,
              *, cap: Any = 0) -> Dict[str, Any]:
    """一次把审计 + 钱包 + 估值全跑完（CLI `ledger audit` 用）。"""
    table = table or PriceTable.builtin()
    spans = [_entry_to_span(e) for e in entries]
    audit_result = audit.audit_spans(spans, table)
    total = sum((to_decimal(e.get("cost", 0)) for e in entries), Decimal("0"))
    wallet = audit.check_cap(total, cap) if to_decimal(cap) > 0 else {
        "ok": True, "cap": "0.000000", "total": amount_str(quantize(total)),
        "over": "0.000000", "detail": "未设上限"}
    return {"audit": audit_result, "wallet": wallet,
            "total": amount_str(quantize(total)),
            "entries": len(entries)}


def _entry_to_span(entry: Dict[str, Any]) -> Dict[str, Any]:
    """账目行 → 最小 span dict（审计只需要这几个字段）。"""
    u = entry.get("usage") or {}
    attrs = {
        "gen_ai.operation.name": entry.get("operation", ""),
        "gen_ai.request.model": entry.get("model_raw") or entry.get("model", ""),
        "gen_ai.usage.input_tokens": u.get("input", 0),
        "gen_ai.usage.output_tokens": u.get("output", 0),
        "gen_ai.usage.cache_read.input_tokens": u.get("cache_read", 0),
        "gen_ai.usage.cache_write.input_tokens": u.get("cache_write", 0),
        "gen_ai.usage.reasoning.output_tokens": u.get("reasoning", 0),
    }
    return {"trace_id": entry.get("trace_id", ""), "span_id": entry.get("span_id", ""),
            "operation": entry.get("operation", ""), "start_ns": 0, "end_ns": 0,
            "attributes": attrs}


def reconcile_files(left_path: str, right_path: str, *,
                    abs_tol: Any = "0.000001", rel_tol: Any = "0.005"
                    ) -> Dict[str, Any]:
    """两个账目文件对账（文件内容：entries 的 JSON 数组或 {"entries": [...]}）。"""
    def _load(path: str) -> List[Dict[str, Any]]:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return list(data.get("entries") or [])
        return list(data or [])

    return reconcile.reconcile(_load(left_path), _load(right_path),
                               abs_tol=abs_tol, rel_tol=rel_tol)


def lock_line(lock: Dict[str, Any]) -> str:
    return lockfile.lock_summary(lock)


def ledger_summary_line(path: str) -> str:
    """账本文件一行状态（CLI `ledger list` 用）。"""
    from . import ledger as ledger_mod
    result = ledger_mod.verify_ledger(path)
    totals = ledger_mod.ledger_totals(ledger_mod.read_ledger(path))
    return "账本 %s：%d 条记录 · %d 条账目 · 合计 $%s · 链%s" % (
        os.path.basename(path), result["count"], totals["entries"],
        totals["total"], "完好" if result["ok"] else "**断裂**")
