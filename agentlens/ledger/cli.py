"""ledger 命令行（`python -m agentlens ledger <cmd>`）。

命令：
  summary   一条 trace 的成本拆解
  cost      按模型/操作汇总
  close     关闭周期（生成一条哈希链记录）
  verify    验账本哈希链
  list      账本里的周期清单
  totals    跨记录合计
  lock      写锁文件
  verify-lock  验锁文件
  diff      两份锁的差异
  reconcile 两列账对账
  trend     按日趋势
  audit     超窗/超量/钱包检查
  value     无 token span 的审计估值
  export    导出 CSV / JSON / FOCUS
  report    Markdown 报告
  prices    价目表清单
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from decimal import Decimal
from typing import Any, Dict, List, Optional

from . import (api, audit, cache as cache_mod, export, flow, guard, ledgerquery,
               lockfile, normalize as norm_mod, pricing,
               reconcile, report as report_mod,
               spanline, summary as summary_mod, trend as trend_mod, valuation)
from . import ledger as ledger_mod
from .nano import amount_str, format_usd, format_usd_short, to_decimal
from .pricing import PriceTable, load_prices, parse_prices_argument


def _print_json(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def _want_json(args) -> bool:
    """`--json` 既可写在子命令前也可写在子命令后（argparse 不认父级 flag 放后面）。"""
    return bool(getattr(args, "json", False)) or os.environ.get("AGENTLENS_JSON") == "1"


def _table(args) -> PriceTable:
    table = load_prices(getattr(args, "prices", None))
    override = getattr(args, "price", None)
    if override:
        extra = parse_prices_argument(override)
        base = {r["model"]: {k: v for k, v in r.items() if k != "model"}
                for r in table.rows()}
        base.update(extra)
        table = PriceTable(pricing._from_dict(base, "override"))
    return table


def _entries(args) -> List[Dict[str, Any]]:
    """从 --spans 或 --ledger 读 entries。"""
    entries: List[Dict[str, Any]] = []
    if getattr(args, "ledger", None):
        records = ledger_mod.read_ledger(args.ledger)
        for rec in records:
            entries.extend(rec.get("entries") or [])
    if getattr(args, "spans", None):
        got, _rej = api.entries_from_file(args.spans, _table(args))
        entries.extend(got)
    return entries


# ---------------------------------------------------------------------- 子命令

def cmd_prices(args) -> int:
    table = _table(args)
    rows = table.rows()
    if _want_json(args):
        _print_json({"models": rows, "count": len(rows)})
        return 0
    for row in rows:
        print("%-20s in=%-8s out=%-8s cache_read=%-8s cache_write=%-8s window=%s" % (
            row["model"], row["input"], row["output"], row["cache_read"],
            row["cache_write"], row["context_window"]))
    print("共 %d 个模型" % len(rows))
    return 0


def cmd_summary(args) -> int:
    table = _table(args)
    spans = api.load_spans_from_file(args.spans)
    trace_id = args.trace or ""
    if trace_id:
        spans = [s for s in spans
                 if (s.get("trace_id") if isinstance(s, dict) else getattr(s, "trace_id", "")) == trace_id]
    groups = summary_mod.summarize_spans(spans, table)
    if _want_json(args):
        _print_json(groups)
        return 0
    for tid, item in groups["traces"].items():
        print("trace %s · %d 条账目 · $%s" % (tid, item["entries"], item["total"]))
        for model, slot in item["by_model"].items():
            print("   %-18s %d 次  $%s  (in=%d out=%d cache_read=%d)" % (
                model, slot["entries"], slot["cost"], slot["input"],
                slot["output"], slot["cache_read"]))
        for rej in item["rejected"]:
            print("   ! %s: %s" % (rej["span_id"], rej["reason"]))
    print("合计 $%s（%d 条 trace）" % (groups["total"], groups["trace_count"]))
    return 0


def cmd_cost(args) -> int:
    entries = _entries(args)
    table = _table(args)
    if args.dimension == "model":
        rows = summary_mod.cost_by_model(entries)
        rows = {k: {"entries": v["entries"], "cost": v["cost"],
                    "share": audit.cost_share(entries).get(k, "")}
                for k, v in rows.items()}
    else:
        rows = summary_mod.cost_by_dimension(entries, args.dimension)
    total = amount_str(sum((to_decimal(e.get("cost", 0)) for e in entries), Decimal("0")))
    if _want_json(args):
        _print_json({"dimension": args.dimension, "rows": rows, "total": total})
        return 0
    print("按 %s：" % args.dimension)
    for key, slot in rows.items():
        print("  %-22s %-10s $%-12s %s 次" % (key, slot.get("share", ""),
                                              slot.get("cost", "0"),
                                              slot.get("entries", 0)))
    print("合计 $%s（%d 条账目）" % (total, len(entries)))
    return 0


def cmd_close(args) -> int:
    table = _table(args)
    try:
        result = api.close_from_file(args.spans, args.ledger, args.period, table)
    except ledger_mod.LedgerError as exc:
        print("❌ %s" % exc, file=sys.stderr)
        return 1
    lock = result["lock"]
    lockfile.save_lock(args.lock or os.path.join(os.path.dirname(args.ledger)
                                                 or ".", lockfile.LOCK_FILENAME), lock)
    if _want_json(args):
        _print_json({"record": result["record"], "lock": lock,
                     "summary": result["summary"], "rejected": len(result["rejected"])})
        return 0
    print("已关账 period=%s · %d 条账目 · $%s" % (
        args.period, result["summary"]["entries"], result["summary"]["total"]))
    print("记录 digest = %s（seq=%d）" % (result["record"]["digest"][:16],
                                       result["record"]["seq"]))
    print(lockfile.lock_summary(lock))
    return 0


def cmd_verify(args) -> int:
    result = ledger_mod.verify_ledger(args.ledger)
    if _want_json(args):
        _print_json(result)
        return 0 if result["ok"] else 1
    if result["ok"]:
        print("✅ 账本链完好：%d 条记录 · 链头 %s" % (result["count"],
                                               result["head"][:16]))
        return 0
    print("❌ 账本链校验失败：")
    for err in result["errors"]:
        print("   - %s" % err)
    return 1


def cmd_list(args) -> int:
    records = ledger_mod.read_ledger(args.ledger)
    runs = ledger_mod.ledger_runs(records)
    if _want_json(args):
        _print_json(runs)
        return 0
    if not runs:
        print("（账本为空）")
        return 0
    for row in runs:
        print("%3s  %-14s %4d 条  digest=%s  prev=%s" % (
            row["seq"], row["period"], row["count"], row["digest"], row["prev"]))
    return 0


def cmd_totals(args) -> int:
    records = ledger_mod.read_ledger(args.ledger)
    totals = ledger_mod.ledger_totals(records)
    if _want_json(args):
        _print_json(totals)
        return 0
    print("合计 $%s · %d 条账目" % (totals["total"], totals["entries"]))
    for model, cost in totals["by_model"].items():
        print("   %-20s $%s" % (model, cost))
    return 0


def cmd_lock(args) -> int:
    entries = _entries(args)
    table = _table(args)
    summary = api._summarize_entries(entries)
    lock = lockfile.build_lock(args.period, summary,
                               ledger_head=args.ledger_head or "0" * 64,
                               rules_digest_value=lockfile.rules_digest(table))
    out = args.lock or lockfile.LOCK_FILENAME
    lockfile.save_lock(out, lock)
    if _want_json(args):
        _print_json(lock)
        return 0
    print("锁已写入 %s" % out)
    print(lockfile.lock_summary(lock))
    return 0


def cmd_verify_lock(args) -> int:
    lock = lockfile.load_lock(args.lock)
    ok, msg = lockfile.verify_lock(lock)
    if _want_json(args):
        _print_json({"ok": ok, "detail": msg, "lock": lock})
        return 0 if ok else 1
    print(("✅ " if ok else "❌ ") + lockfile.lock_summary(lock))
    return 0 if ok else 1


def cmd_diff(args) -> int:
    old = lockfile.load_lock(args.old)
    new = lockfile.load_lock(args.new)
    result = lockfile.diff_locks(old, new)
    if _want_json(args):
        _print_json(result)
        return 0
    print("period %s → %s" % (result["period_old"], result["period_new"]))
    print("规则一致：%s" % ("是" if result["same_rules"] else "否（价目表变了）"))
    print("账目数变化：%+d" % result["entries_delta"])
    print("总额变化：$%s" % result["total_delta"])
    if result["models_added"]:
        print("新增模型：%s" % ", ".join(result["models_added"]))
    if result["models_removed"]:
        print("消失模型：%s" % ", ".join(result["models_removed"]))
    for row in result["models_changed"]:
        print("  %-20s %s → %s（%s）" % (row["model"], row["old"], row["new"],
                                        row["delta"]))
    return 0


def cmd_reconcile(args) -> int:
    result = api.reconcile_files(args.left, args.right,
                                 abs_tol=args.abs_tol, rel_tol=args.rel_tol)
    if _want_json(args):
        _print_json(result)
        return 0
    counts = result["counts"]
    print("一致 %d · 差异(错) %d · 漏报 %d" % (
        counts.get("matched", 0), counts.get("mismatch", 0),
        counts.get("missing_right", 0) + counts.get("missing_left", 0)))
    for diff in result["diffs"]:
        if diff["kind"] != "matched":
            print("  [%s] %s left=%s right=%s delta=%s" % (
                diff["severity"], diff["trace_id"], diff["left"],
                diff["right"], diff["delta"]))
    return 0 if result["ok"] else 1


def cmd_trend(args) -> int:
    entries = _entries(args)
    series = trend_mod.by_day(entries)
    if args.gap:
        series = trend_mod.fill_gaps(series)
    series = trend_mod.day_over_day(series)
    if _want_json(args):
        _print_json({"series": series, "summary": trend_mod.aggregate(series)})
        return 0
    print(trend_mod.render_series(series))
    agg = trend_mod.aggregate(series)
    print("合计 $%s · %d 天 · 日均 $%s · 峰值 %s $%s" % (
        agg["total"], agg["days"], agg["mean"], agg["peak_day"], agg["peak_cost"]))
    return 0


def cmd_audit(args) -> int:
    entries = _entries(args)
    table = _table(args)
    result = api.run_audit(entries, table, cap=args.cap or 0)
    if _want_json(args):
        _print_json(result)
        return 0
    for finding in result["audit"]["findings"]:
        print("[%s] %s (%s) %s" % (finding["severity"], finding["rule"],
                                   finding.get("span_id") or finding.get("trace_id"),
                                   finding["detail"]))
    print("审计：%d 项发现 · 钱包：%s" % (len(result["audit"]["findings"]),
                                       result["wallet"]["detail"]))
    print("总额 $%s" % result["total"])
    return 0 if result["audit"]["ok"] and result["wallet"]["ok"] else 1


def cmd_value(args) -> int:
    table = _table(args)
    spans = api.load_spans_from_file(args.spans)
    # 只估「没有 token 的模型调用 span」
    missing: List[Any] = []
    for span in spans:
        attrs = spanline._attrs(span)
        has_tokens = any(k.endswith("usage.input_tokens") for k in attrs)
        if not has_tokens:
            missing.append(span)
    result = valuation.value_spans(missing, table)
    result["note"] = valuation.valuation_note(result)
    if _want_json(args):
        _print_json(result)
        return 0
    print(result["note"])
    for row in result["rows"]:
        print("  %s %-18s %8.1fms low=$%s mid=$%s high=$%s" % (
            row["span_id"][-8:], row["model"], row["duration_ms"],
            row["estimates"]["low"]["cost"], row["estimates"]["mid"]["cost"],
            row["estimates"]["high"]["cost"]))
    return 0


def cmd_export(args) -> int:
    entries = _entries(args)
    fmt = args.format
    if fmt == "csv":
        text = export.export_csv(entries)
    elif fmt == "focus":
        text = export.export_focus_csv(entries, args.account)
    else:
        text = export.export_json(entries)
    if args.out:
        export.write_text(args.out, text)
        print("已写入 %s（%d 条账目）" % (args.out, len(entries)))
    else:
        sys.stdout.write(text)
    return 0


def cmd_report(args) -> int:
    entries = _entries(args)
    table = _table(args)
    series = trend_mod.by_day(entries)
    summary = summary_mod.cost_by_model(entries)
    total = sum((to_decimal(v["cost"]) for v in summary.values()), Decimal("0"))
    by_op: Dict[str, Any] = {}
    for entry in entries:
        op = str(entry.get("operation") or "")
        by_op[op] = amount_str((to_decimal(by_op.get(op, 0)) + to_decimal(entry.get("cost", 0))))
    findings: List[Dict[str, Any]] = []
    audit_result = api.run_audit(entries, table, cap=args.cap or 0)
    findings = audit_result["audit"]["findings"]
    val = None
    if args.value and args.spans:
        spans = api.load_spans_from_file(args.spans)
        val = valuation.value_spans(spans, table)
        val["note"] = valuation.valuation_note(val)
    text = report_mod.render_report(
        {"entries": len(entries), "total": amount_str(total),
         "by_model": summary, "by_operation": by_op},
        title=args.title, trend=series, findings=findings, valuation=val,
        lock=args.lock_block or None)
    if args.out:
        export.write_text(args.out, text)
        print("报告已写入 %s" % args.out)
    else:
        sys.stdout.write(text)
    return 0



def cmd_matrix(args) -> int:
    records = ledger_mod.read_ledger(args.ledger)
    matrix = ledgerquery.period_matrix(records, args.dimension)
    if _want_json(args):
        _print_json({"dimension": args.dimension,
                     "matrix": ledgerquery.matrix_as_strings(matrix),
                     "top": ledgerquery.top_per_period(records, 3, args.dimension),
                     "delta": ledgerquery.period_delta(records, args.dimension)})
        return 0
    keys = sorted({k for bucket in matrix.values() for k in bucket})
    head = "period".ljust(14) + "".join(k[:16].rjust(18) for k in keys)
    print(head)
    for period in sorted(matrix):
        row = period.ljust(14)
        for k in keys:
            row += ("$" + amount_str(matrix[period].get(k, 0))).rjust(18)
        print(row)
    for row in ledgerquery.period_delta(records, args.dimension):
        print("  %s vs 上一期：%-18s %s (%s)" % (row["period"], row["key"],
                                               row["delta"], row["cur"]))
    return 0


def cmd_gate(args) -> int:
    gates: List[Dict[str, Any]] = []
    entries = _entries(args)
    total = sum((to_decimal(e.get("cost", 0)) for e in entries), Decimal("0"))
    if args.cap:
        gates.append(guard.check_cap(total, args.cap))
    if args.min_alignment and str(args.min_alignment) not in ("0", "0.0", ""):
        # 一致率是「对账」的结果，不是总额的属性 —— 不给两列账就不该静默通过，
        # 否则这条门禁等于永远绿灯（2026-12-19 自测时真实遇到过：参数默认 "0"
        # 被字面量判定为「有设阈值」）。
        left = args.left or args.spans
        right = args.right
        if not (left and right):
            print("❌ gate: --min-alignment 需要同时给 --left 与 --right 两个文件",
                  file=sys.stderr)
            return 1
        result = api.reconcile_files(left, right)
        gates.append(guard.check_alignment(result, float(args.min_alignment)))
    if args.max_age:
        records = ledger_mod.read_ledger(args.ledger)
        last = records[-1].get("ts", "") if records else ""
        gates.append(guard.check_freshness(last, int(args.max_age)))
    verdict = guard.evaluate(gates)
    if _want_json(args):
        _print_json(verdict)
    else:
        print(guard.render(gates))
    return int(verdict["exit_code"])



def cmd_flow(args) -> int:
    result = flow.run_flow(args.spans, args.outdir, args.period,
                           prices_path=getattr(args, "prices", None),
                           invoices_path=args.invoices,
                           cap=args.cap or 0)
    if _want_json(args):
        _print_json(result)
    else:
        print(flow.flow_line(result))
    return 0 if result["audit_ok"] and result["wallet_ok"] else 1



def cmd_cache(args) -> int:
    table = _table(args)
    result = cache_mod.cache_roi(args.model, args.prefix, args.calls, table)
    if _want_json(args):
        _print_json(result)
        return 0
    print(cache_mod.render_roi(result))
    if result.get("ok"):
        print("  %s" % result["detail"])
    return 0 if result.get("ok") else 1


def cmd_normalize(args) -> int:
    with open(args.in_file, encoding="utf-8") as f:
        data = json.load(f)
    rows = data.get("entries") if isinstance(data, dict) else data
    entries, stats = norm_mod.dedupe_entries(rows or [])
    if args.json:
        _print_json({"entries": entries, "stats": stats,
                     "totals": norm_mod.totals_by(entries, "model")})
        return 0
    print("去重合并：%d 条 → %d 条（合并 %d）" % (stats["kept"] + stats["merged"],
                                          stats["kept"], stats["merged"]))
    for model, cost in norm_mod.totals_by(entries, "model").items():
        print("  %-20s $%s" % (model, cost))
    return 0


# ---------------------------------------------------------------------- 入口

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="agentlens ledger",
                                 description="agentlens 成本审计账本")
    ap.add_argument("--prices", default=None, help="价目表 JSON 路径")
    ap.add_argument("--price", default=None, help="临时单价覆盖 模型=输入:输出")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--prices", default=None)
    common.add_argument("--price", default=None)
    common.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("prices", help="列出价目表", parents=[common])
    p.set_defaults(func=cmd_prices)

    p = sub.add_parser("summary", help="一条 trace 的成本拆解", parents=[common])
    p.add_argument("--spans", required=True)
    p.add_argument("--trace", default="")
    p.set_defaults(func=cmd_summary)

    p = sub.add_parser("cost", help="按维度汇总", parents=[common])
    p.add_argument("--spans", default="")
    p.add_argument("--ledger", default="")
    p.add_argument("--dimension", default="model",
                   choices=["model", "operation", "provider", "trace"])
    p.set_defaults(func=cmd_cost)

    p = sub.add_parser("close", help="关闭周期，写入哈希链", parents=[common])
    p.add_argument("--spans", required=True)
    p.add_argument("--ledger", required=True)
    p.add_argument("--period", required=True)
    p.add_argument("--lock", default="")
    p.set_defaults(func=cmd_close)

    p = sub.add_parser("verify", help="验账本哈希链", parents=[common])
    p.add_argument("--ledger", required=True)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("list", help="账本周期清单", parents=[common])
    p.add_argument("--ledger", required=True)
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("totals", help="跨记录合计", parents=[common])
    p.add_argument("--ledger", required=True)
    p.set_defaults(func=cmd_totals)

    p = sub.add_parser("lock", help="写锁文件", parents=[common])
    p.add_argument("--spans", default="")
    p.add_argument("--ledger", default="")
    p.add_argument("--period", required=True)
    p.add_argument("--lock", default="")
    p.add_argument("--ledger-head", default="")
    p.set_defaults(func=cmd_lock)

    p = sub.add_parser("verify-lock", help="验锁文件", parents=[common])
    p.add_argument("--lock", required=True)
    p.set_defaults(func=cmd_verify_lock)

    p = sub.add_parser("diff", help="两份锁的差异", parents=[common])
    p.add_argument("--old", required=True)
    p.add_argument("--new", required=True)
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("reconcile", help="两列账对账", parents=[common])
    p.add_argument("--left", required=True)
    p.add_argument("--right", required=True)
    p.add_argument("--abs-tol", default="0.000001")
    p.add_argument("--rel-tol", default="0.005")
    p.set_defaults(func=cmd_reconcile)

    p = sub.add_parser("trend", help="按日趋势", parents=[common])
    p.add_argument("--spans", default="")
    p.add_argument("--ledger", default="")
    p.add_argument("--gap", action="store_true")
    p.set_defaults(func=cmd_trend)

    p = sub.add_parser("audit", help="审计 + 钱包", parents=[common])
    p.add_argument("--spans", default="")
    p.add_argument("--ledger", default="")
    p.add_argument("--cap", default="0")
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("value", help="无 token span 的估值", parents=[common])
    p.add_argument("--spans", required=True)
    p.set_defaults(func=cmd_value)

    p = sub.add_parser("export", help="导出 CSV / JSON / FOCUS", parents=[common])
    p.add_argument("--spans", default="")
    p.add_argument("--ledger", default="")
    p.add_argument("--format", default="csv", choices=["csv", "json", "focus"])
    p.add_argument("--out", default="")
    p.add_argument("--account", default="agentlens")
    p.set_defaults(func=cmd_export)


    p = sub.add_parser("matrix", help="周期 x 维度 矩阵", parents=[common])
    p.add_argument("--ledger", required=True)
    p.add_argument("--dimension", default="model",
                   choices=["model", "operation", "provider"])
    p.set_defaults(func=cmd_matrix)

    p = sub.add_parser("gate", help="钱包/对账/新鲜度门禁", parents=[common])
    p.add_argument("--spans", default="")
    p.add_argument("--ledger", default="")
    p.add_argument("--left", default="")
    p.add_argument("--right", default="")
    p.add_argument("--cap", default="0")
    p.add_argument("--min-alignment", default="0")
    p.add_argument("--max-age", default="0")
    p.set_defaults(func=cmd_gate)

    p = sub.add_parser("version", help="ledger 版本", parents=[common])

    p = sub.add_parser("flow", help="一站式：关账+锁+报告+导出+对账", parents=[common])
    p.add_argument("--spans", required=True)
    p.add_argument("--outdir", required=True)
    p.add_argument("--period", required=True)
    p.add_argument("--invoices", default="")
    p.add_argument("--cap", default="0")
    p.set_defaults(func=cmd_flow)

    p = sub.add_parser("cache", help="缓存 ROI / 盈亏平衡", parents=[common])
    p.add_argument("--model", required=True)
    p.add_argument("--prefix", required=True)
    p.add_argument("--calls", type=int, default=100)
    p.set_defaults(func=cmd_cache)

    p = sub.add_parser("normalize", help="entries 去重合并", parents=[common])
    p.add_argument("--in-file", required=True)
    p.set_defaults(func=cmd_normalize)
    p = sub.add_parser("report", help="Markdown 报告", parents=[common])
    p.add_argument("--spans", default="")
    p.add_argument("--ledger", default="")
    p.add_argument("--out", default="")
    p.add_argument("--title", default="AI 成本报告")
    p.add_argument("--cap", default="0")
    p.add_argument("--value", action="store_true")
    p.add_argument("--lock-block", action="store_true")
    p.set_defaults(func=cmd_report)
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "spans", ""):
        if hasattr(args, "spans"):
            args.spans = ""
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
