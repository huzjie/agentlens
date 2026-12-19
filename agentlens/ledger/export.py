"""导出（C10）：把账本行 / 汇总导出成 CSV、JSON、FOCUS 风格行。

FOCUS（FinOps Open Cost and Usage Specification）是云成本领域的通用
数据模型。这里只映射最核心的 6 列，足够让 Excel / BI 接：
  BillingAccountId / ChargePeriodStart / ChargePeriodEnd / ServiceName /
  ConsumedQuantity / BilledCost / ChargeCategory

约定：
  - CSV 用 UTF-8 BOM（Excel 打开中文不乱码）；
  - 金额字段以字符串输出（6 位小数），不让 Excel 再浮点一遍；
  - 行顺序稳定（按 trace_id + span_id），可 diff。
"""
from __future__ import annotations

import csv
import io
import json
from typing import Any, Dict, Iterable, List, Optional

from .nano import amount_str, to_decimal

CSV_FIELDS = ("trace_id", "span_id", "ts", "operation", "model", "provider",
              "input_tokens", "output_tokens", "cache_read", "cache_write",
              "reasoning", "cost_usd", "price_source")

FOCUS_FIELDS = ("BillingAccountId", "ChargePeriodStart", "ChargePeriodEnd",
                "ServiceName", "ConsumedQuantity", "ConsumedUnit",
                "BilledCost", "BillingCurrency", "ChargeCategory", "ChargeDescription")


def _row(entry: Dict[str, Any]) -> Dict[str, Any]:
    usage = entry.get("usage") or {}
    return {
        "trace_id": entry.get("trace_id", ""),
        "span_id": entry.get("span_id", ""),
        "ts": entry.get("ts", 0),
        "operation": entry.get("operation", ""),
        "model": entry.get("model", ""),
        "provider": entry.get("provider", ""),
        "input_tokens": usage.get("input", 0),
        "output_tokens": usage.get("output", 0),
        "cache_read": usage.get("cache_read", 0),
        "cache_write": usage.get("cache_write", 0),
        "reasoning": usage.get("reasoning", 0),
        "cost_usd": entry.get("cost", "0.000000"),
        "price_source": entry.get("price_source", ""),
    }


def export_csv(entries: Iterable[Dict[str, Any]], *, bom: bool = True) -> str:
    """账目行 → CSV 文本。"""
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=list(CSV_FIELDS), extrasaction="ignore")
    writer.writeheader()
    rows = sorted(entries, key=lambda e: (str(e.get("trace_id", "")),
                                          str(e.get("span_id", ""))))
    for entry in rows:
        writer.writerow(_row(entry))
    text = buf.getvalue()
    return ("\ufeff" + text) if bom else text


def export_json(entries: Iterable[Dict[str, Any]]) -> str:
    """账目行 → 美化 JSON（金额是字符串，已经不会有浮点误差）。

    与账本里的 entry 结构保持**同一形状**（usage 嵌套、cost 字段名），
    而不是摊平成 CSV 那种列 —— 这样导出再 `ledger normalize` / 再对账
    都是同一套读法，不会因为「列名变了」而读不到金额。
    （2026-12-19 踩过：导出摊平后 normalize 读不到 cost → 汇总全 0。）
    """
    rows = sorted(
        ({k: e.get(k) for k in ("trace_id", "span_id", "ts", "operation",
                                "model", "provider", "usage", "cost",
                                "price_source") if k in e}
         for e in entries),
        key=lambda r: (str(r.get("trace_id", "")), str(r.get("span_id", ""))))
    return json.dumps({"entries": rows, "count": len(rows)},
                      ensure_ascii=False, indent=2)


def to_focus_rows(entries: Iterable[Dict[str, Any]],
                  account_id: str = "agentlens") -> List[Dict[str, Any]]:
    """账目行 → FOCUS 风格行。"""
    rows: List[Dict[str, Any]] = []
    for entry in entries:
        usage = entry.get("usage") or {}
        tokens = int(usage.get("input", 0) or 0) + int(usage.get("output", 0) or 0)
        ts = float(entry.get("ts", 0) or 0)
        rows.append({
            "BillingAccountId": account_id,
            "ChargePeriodStart": ts,
            "ChargePeriodEnd": ts,
            "ServiceName": "AI Model Inference",
            "ConsumedQuantity": tokens,
            "ConsumedUnit": "token",
            "BilledCost": str(entry.get("cost", "0.000000")),
            "BillingCurrency": "USD",
            "ChargeCategory": "Usage",
            "ChargeDescription": "%s / %s" % (entry.get("model", ""),
                                              entry.get("operation", "")),
        })
    return rows


def export_focus_csv(entries: Iterable[Dict[str, Any]],
                     account_id: str = "agentlens") -> str:
    """FOCUS 风格 CSV（BOM，Excel 可直接开）。"""
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=list(FOCUS_FIELDS), extrasaction="ignore")
    writer.writeheader()
    for row in to_focus_rows(entries, account_id):
        writer.writerow(row)
    return "\ufeff" + buf.getvalue()


def write_text(path: str, text: str) -> None:
    import os
    if os.path.dirname(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def totals_line(entries: Iterable[Dict[str, Any]]) -> str:
    total = sum((to_decimal(e.get("cost", 0)) for e in entries), to_decimal(0))
    count = len(list(entries))
    return "共 %d 条账目，合计 $%s" % (count, amount_str(total))
