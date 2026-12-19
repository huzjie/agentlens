"""一站式编排（C11）：`ledger flow` —— 一份 span JSON 进去，一整套产物出来。

产物：
    <outdir>/
      ledger.jsonl         哈希链账本（close 后追加）
      cost.lock.json       锁文件
      entries.csv          账目行 CSV
      entries.json         账目行 JSON
      report.md            Markdown 报告
      reconcile.json       对账结果（给了 invoices 才有）
      audit.json           审计发现
      flow_summary.json    本次 flow 的元信息（period / digest / 总数）

为什么要有 flow：CI 里不想记 8 个命令的顺序与参数；一条命令 + 一个目录
就产出全部可交付物。每一步都是幂等的（同 period 已关账会跳过 close）。
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

from . import api, audit, export, lockfile, reconcile, report as report_mod
from . import ledger as ledger_mod
from . import summary as summary_mod, trend as trend_mod, valuation
from .nano import amount_str, quantize, to_decimal
from .pricing import PriceTable, load_prices


def run_flow(spans_path: str, outdir: str, period: str, *,
             prices_path: Optional[str] = None,
             invoices_path: Optional[str] = None,
             cap: Any = 0, skip_close: bool = False) -> Dict[str, Any]:
    """执行完整 flow，返回 summary dict（同时写 flow_summary.json）。"""
    os.makedirs(outdir, exist_ok=True)
    table = load_prices(prices_path)
    ledger_path = os.path.join(outdir, ledger_mod.LEDGER_FILENAME)
    lock_path = os.path.join(outdir, lockfile.LOCK_FILENAME)

    entries, rejected = api.entries_from_file(spans_path, table)
    total = sum((to_decimal(e.get("cost", 0)) for e in entries), quantize(0))

    # 1) 关账（同周期已关账则跳过 —— 幂等）
    records = ledger_mod.read_ledger(ledger_path)
    closed = False
    record: Optional[Dict[str, Any]] = None
    if not skip_close and not ledger_mod.has_period(records, period):
        record = ledger_mod.close_period(ledger_path, period, entries,
                                         meta={"rejected": len(rejected),
                                               "flow": "ledger flow"})
        closed = True
        records = ledger_mod.read_ledger(ledger_path)

    # 2) 锁
    lock = lockfile.build_lock(
        period, api._summarize_entries(entries),
        ledger_head=(record or (records[-1] if records else {})).get("digest", "0" * 64),
        rules_digest_value=lockfile.rules_digest(table))
    lockfile.save_lock(lock_path, lock)

    # 3) 导出
    export.write_text(os.path.join(outdir, "entries.csv"), export.export_csv(entries))
    export.write_text(os.path.join(outdir, "entries.json"), export.export_json(entries))

    # 4) 报告
    summary = api._summarize_entries(entries)
    series = trend_mod.day_over_day(trend_mod.by_day(entries))
    audit_result = api.run_audit(entries, table, cap=cap)
    val = None
    if entries and any(not (e.get("usage") or {}).get("input") for e in entries):
        val = valuation.value_spans(
            [s for s in api.load_spans_from_file(spans_path)
             if not (s.get("attributes") or {}).get("gen_ai.usage.input_tokens")], table)
        val["note"] = valuation.valuation_note(val)
    text = report_mod.render_report(
        {"entries": summary["entries"], "total": summary["total"],
         "by_model": {k: {"entries": v["entries"], "cost": v["cost"]}
                      for k, v in summary["by_model"].items()},
         "by_operation": summary["by_operation"]},
        title="AI 成本报告 · %s" % period, trend=series,
        findings=audit_result["audit"]["findings"], valuation=val,
        lock=lock)
    export.write_text(os.path.join(outdir, "report.md"), text)

    # 5) 对账（可选）
    rec_result = None
    if invoices_path:
        rec_result = api.reconcile_files(
            os.path.join(outdir, "entries.json"), invoices_path)
        export.write_text(os.path.join(outdir, "reconcile.json"),
                          json.dumps(rec_result, ensure_ascii=False, indent=2))

    # 6) 审计
    export.write_text(os.path.join(outdir, "audit.json"),
                      json.dumps(audit_result, ensure_ascii=False, indent=2))

    summary_out = {
        "period": period,
        "entries": summary["entries"],
        "total": summary["total"],
        "closed": closed,
        "ledger_head": lock.get("ledger_head", ""),
        "lock_digest": lock.get("lock_digest", ""),
        "rejected": len(rejected),
        "reconciled": bool(rec_result),
        "reconcile_error_count": (rec_result or {}).get("error_count", 0),
        "audit_ok": audit_result["audit"]["ok"],
        "wallet_ok": audit_result["wallet"]["ok"],
        "files": sorted(os.listdir(outdir)),
    }
    export.write_text(os.path.join(outdir, "flow_summary.json"),
                      json.dumps(summary_out, ensure_ascii=False, indent=2))
    return summary_out


def flow_line(summary: Dict[str, Any]) -> str:
    """一行摘要（CLI 输出）。"""
    return ("flow %s：%d 条账目 · $%s · 关账=%s · 链头=%s · 文件 %d 个" % (
        summary.get("period", ""), summary.get("entries", 0),
        summary.get("total", "0"), "是" if summary.get("closed") else "否(已关)",
        str(summary.get("ledger_head", ""))[:12], len(summary.get("files", []))))
