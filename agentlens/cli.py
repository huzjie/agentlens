"""agentlens 命令行入口。

子命令（`python -m agentlens <cmd>`）：
  ingest    导入 JSONL / OTLP JSON 到库
  spans     列出 span（可按操作/服务过滤）
  traces    列出 trace
  tree      打印一条 trace 的缩进树
  grade     语义约定符合性评分
  cost      成本汇总
  latency   延迟分位
  anomalies 异常清单
  attribute 瓶颈归因
  report    生成报告卡（Markdown）
  card      同 report（别名，给习惯用 card 的人）
  baseline  学基线 / 用基线打分
  serve     OTLP 接收端（--with-viewer 时同时起看板）
  view      只看板
  doctor    自检套件（注册表驱动）
  demo      造一条富示例 trace 并落库（--view 起看板）
  ledger    成本审计账本（close / verify / reconcile / lock / trend / export …）
  version   版本
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import unicodedata
from typing import Any, Dict, List, Optional

from . import __version__
from .analytics.anomalies import (anomalies_report, detect_anomalies,
                                  retry_storms, tool_error_clusters)
from .analytics.attribution import attribute
from .analytics.baseline import Baseline, learn_baseline, score_against_baseline
from .analytics.cost import load_prices, trace_cost
from .analytics.latency import latency_by_operation, longest_first, summarize_latency
from .analytics.report import generate_report_card
from .collector.jsonl import read_jsonl
from .collector.otlp import decode_payload
from .collector.server import OtlpHttpServer
from .contract.model import Span
from .evals.registry import run_doctor
from .exporters.jsonl import import_jsonl
from .exporters.scrubber import ContentScrubber, scrub_spans
from .http.server import ViewerServer, summary_payload
from .semconv.conformance import grade_spans, summarize as summarize_grade
from .store.repo import SpanStore, list_trace_ids

DEFAULT_DB = os.path.join(os.path.expanduser("~"), ".agentlens", "agentlens.db")


# ---------------------------------------------------------------------- 工具

def _open_store(args) -> SpanStore:
    return SpanStore(args.db)


def _print_json(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def _load_price_table(args) -> Dict[str, Any]:
    return load_prices(getattr(args, "prices", None))


def _read_text(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    with open(path, encoding="utf-8") as f:
        return f.read()


def _spans_from_file(path: str) -> tuple:
    """根据文件内容自动判别 JSONL / OTLP JSON。返回 (spans, bad_lines)。"""
    text = _read_text(path)
    stripped = text.lstrip("\ufeff \r\n\t")
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
        except ValueError:
            obj = None
        if isinstance(obj, dict) and "resourceSpans" in obj:
            try:
                return decode_payload(obj), []
            except Exception as exc:      # noqa: BLE001
                return [], ["decode: %s" % exc]
        if isinstance(obj, dict) and ("spanId" in obj or "traceId" in obj):
            return [Span.from_dict(obj)], []
        if isinstance(obj, list):
            return decode_payload(obj), []
    return import_jsonl(text)


def _display_width(text: str) -> int:
    """终端显示宽度：CJK 字符占 2 列。不这么算中文列一定错位。"""
    width = 0
    for ch in str(text):
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return width


def _pad(text: str, width: int) -> str:
    return str(text) + " " * max(0, width - _display_width(str(text)))


def _format_table(rows: List[List[str]], headers: List[str]) -> str:
    widths = [_display_width(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            if i < len(widths):
                widths[i] = max(widths[i], _display_width(str(cell)))
    lines = ["  ".join(_pad(h, w) for h, w in zip(headers, widths)),
             "  ".join("-" * w for w in widths)]
    for row in rows:
        lines.append("  ".join(_pad(str(c), w) for c, w in zip(row, widths)))
    return "\n".join(lines)


# ---------------------------------------------------------------------- 子命令

def cmd_ingest(args) -> int:
    store = _open_store(args)
    total_new = total_dup = 0
    files = args.files
    for path in files:
        spans, bad = _spans_from_file(path)
        new, dup = store.insert_spans(spans, source=path)
        total_new += new
        total_dup += dup
        print("%-40s 新增 %5d  重复 %5d  坏行 %d" % (
            os.path.basename(path) if path != "-" else "<stdin>",
            new, dup, len(bad)))
    store.close()
    print("合计：新增 %d 条，重复 %d 条" % (total_new, total_dup))
    return 0


def cmd_spans(args) -> int:
    store = _open_store(args)
    spans = store.all_spans(operation=args.operation, service=args.service,
                            trace_id=args.trace or "")
    store.close()
    rows = [[s.trace_id[:10], s.operation or "-", s.name,
             "%.1f" % s.duration_ms, "ERR" if s.failed else "ok"]
            for s in spans[: args.limit]]
    if not rows:
        print("(没有 span)")
        return 0
    print(_format_table(rows, ["trace", "operation", "name", "ms", "status"]))
    if len(spans) > args.limit:
        print("… 共 %d 条，仅显示前 %d 条" % (len(spans), args.limit))
    return 0


def cmd_traces(args) -> int:
    store = _open_store(args)
    rows = store.list_traces(limit=args.limit, service=args.service)
    store.close()
    if not rows:
        print("(库里还没有 trace)")
        return 0
    table = []
    for row in rows:
        table.append([row["trace_id"][:12], "%.1f" % ((row["end_ns"] - row["start_ns"]) / 1e6),
                      str(row["span_count"]), str(row.get("error_spans") or 0),
                      row.get("service") or "-"])
    print(_format_table(table, ["trace", "ms", "spans", "errors", "service"]))
    return 0


def cmd_tree(args) -> int:
    store = _open_store(args)
    tid = args.trace or (list_trace_ids(store, 1) or [""])[0]
    trace = store.get_trace(tid) if tid else None
    store.close()
    if trace is None:
        print("找不到 trace：%r" % tid)
        return 1
    print("trace %s  %.2f ms  %d spans" % (
        trace.trace_id, trace.duration_ms, len(trace.spans)))
    print(trace.ascii_tree())
    return 0


def cmd_grade(args) -> int:
    store = _open_store(args)
    spans = store.all_spans(trace_id=args.trace or "")
    store.close()
    if not spans:
        print("(没有 span 可评分)")
        return 0
    report = grade_spans(spans, skip_name_check=args.skip_name)
    print(_format_table(
        [[op, str(info["count"]), "%.1f" % info["score"], "%.1f" % info["worst"]]
         for op, info in report["by_operation"].items()],
        ["operation", "count", "avg", "worst"]))
    print()
    print("平均 %.2f / %s 级，共 %d 条 span" % (
        report["average"], report["grade"], report["total"]))
    print("等级分布：%s" % json.dumps(report["by_grade"], ensure_ascii=False))
    if report["findings"]:
        print("\n最该先修的问题：")
        for f in report["findings"][:12]:
            print("  [%10s] %s" % (f["severity"], f["detail"]))
    return 0


def cmd_cost(args) -> int:
    store = _open_store(args)
    traces = list(store.iter_traces(trace_id=args.trace or ""))
    store.close()
    prices = _load_price_table(args)
    grand = 0.0
    by_model: Dict[str, Dict[str, Any]] = {}
    notes: List[str] = []
    for trace in traces:
        result = trace_cost(trace, prices)
        grand += result["total"]
        notes.extend(result["notes"])
        for model, slot in result["by_model"].items():
            acc = by_model.setdefault(model, {"cost": 0.0, "calls": 0,
                                              "input": 0.0, "output": 0.0})
            acc["cost"] += slot["cost"]
            acc["calls"] += slot["calls"]
            acc["input"] += slot["input"]
            acc["output"] += slot["output"]
    if not traces:
        print("(库里还没有 trace)")
        return 0
    print(_format_table(
        [[model, str(int(s["calls"])), str(int(s["input"])), str(int(s["output"])),
          "%.6f" % s["cost"]] for model, s in sorted(by_model.items())],
        ["model", "calls", "input_tok", "output_tok", "usd"]))
    print()
    print("合计成本 $%.6f（%d 条 trace）" % (grand, len(traces)))
    for note in sorted(set(notes)):
        print("  注：%s" % note)
    return 0


def cmd_latency(args) -> int:
    store = _open_store(args)
    spans = store.all_spans(trace_id=args.trace or "")
    store.close()
    if not spans:
        print("(没有 span)")
        return 0
    overall = summarize_latency([s.duration_ms for s in spans])
    print("overall: n=%d p50=%.1f p95=%.1f p99=%.1f max=%.1f mean=%.1f ms" % (
        overall["count"], overall["p50"], overall["p95"], overall["p99"],
        overall["max"], overall["mean"]))
    print()
    rows = []
    for op, stats in latency_by_operation(spans).items():
        rows.append([op, str(stats["count"]), "%.1f" % stats["p50"],
                     "%.1f" % stats["p95"], "%.1f" % stats["max"]])
    print(_format_table(rows, ["operation", "n", "p50", "p95", "max"]))
    print()
    print("最慢的 span：")
    for row in longest_first(spans, 5):
        print("  %8.1f ms  %-28s %s" % (row["duration_ms"], row["name"],
                                        "ERR" if row["failed"] else ""))
    return 0


def cmd_anomalies(args) -> int:
    store = _open_store(args)
    spans = store.all_spans(trace_id=args.trace or "")
    store.close()
    report = anomalies_report(spans)
    if not report["anomalies"]:
        print("未发现异常")
        return 0
    for item in report["anomalies"]:
        print(json.dumps(item, ensure_ascii=False))
    print()
    print("共 %d 条异常" % len(report["anomalies"]))
    if args.exit_code and report["anomalies"]:
        return 2
    return 0


def cmd_attribute(args) -> int:
    store = _open_store(args)
    tid = args.trace or (list_trace_ids(store, 1) or [""])[0]
    trace = store.get_trace(tid) if tid else None
    store.close()
    if trace is None:
        print("找不到 trace：%r" % tid)
        return 1
    report = attribute(trace, price_table=_load_price_table(args))
    print(report["headline"])
    print()
    print(_format_table(
        [[b["operation"], "%.1f" % b["self_ms"], "%.1f" % b["total_ms"],
          "%.1f%%" % (b["share"] * 100), "是" if b["failed"] else "否"]
         for b in report["bottlenecks"]],
        ["operation", "self ms", "total ms", "share", "failed"]))
    print()
    print("成本 $%.6f" % report["cost_usd"])
    return 0


def cmd_report(args) -> int:
    store = _open_store(args)
    tid = args.trace or (list_trace_ids(store, 1) or [""])[0]
    trace = store.get_trace(tid) if tid else None
    store.close()
    if trace is None:
        print("找不到 trace：%r" % tid)
        return 1
    card = generate_report_card(trace, price_table=_load_price_table(args))
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(card)
        print("已写入 %s" % args.output)
    else:
        print(card)
    return 0


def cmd_baseline(args) -> int:
    store = _open_store(args)
    traces = list(store.iter_traces())
    store.close()
    prices = _load_price_table(args)
    if args.action == "learn":
        base = learn_baseline(traces, prices)
        base.save(args.file)
        print("已从 %d 条 trace 学出基线 -> %s" % (base.sample_traces, args.file))
        print(json.dumps(base.to_dict(), ensure_ascii=False, indent=2)[:1200])
        return 0
    if not os.path.exists(args.file):
        print("基线文件不存在：%s（先跑 baseline learn）" % args.file)
        return 1
    base = Baseline.load(args.file)
    flagged = 0
    for trace in traces:
        score = score_against_baseline(trace, base, prices)
        if score["deviations"]:
            flagged += 1
            print("%s  %s  %s" % (trace.trace_id[:12], score["total_cost_usd"],
                                  "; ".join("%s/%s" % (d["kind"], d["severity"])
                                            for d in score["deviations"])))
    print("共 %d 条 trace，%d 条有偏离" % (len(traces), flagged))
    return 0


def cmd_serve(args) -> int:
    store = _open_store(args)
    otlp = OtlpHttpServer(args.host, args.port,
                          sink=lambda spans: store.insert_spans(spans, source="otlp-http"),
                          verbose=args.verbose).start()
    print("OTLP 接收端：%s" % otlp.url)
    viewer = None
    if args.with_viewer or args.viewer_port:
        viewer = ViewerServer(store, args.host,
                              args.viewer_port or args.port + 4469).start()
        print("看板：%s" % viewer.url)
    if args.background:
        return 0
    print("按 Ctrl+C 退出")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        otlp.stop()
        if viewer:
            viewer.stop()
        store.close()
    return 0


def cmd_view(args) -> int:
    store = _open_store(args)
    viewer = ViewerServer(store, args.host, args.port).start()
    print("看板：%s" % viewer.url)
    if args.background:
        return 0
    print("按 Ctrl+C 退出")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        viewer.stop()
        store.close()
    return 0


def cmd_doctor(args) -> int:
    results = run_doctor(args.group or "")
    if not results:
        print("FAIL 注册表为空：没有找到任何检查项")
        return 1
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for row in results:
        groups.setdefault(row["group"], []).append(row)
    passed = sum(1 for r in results if r["ok"])
    for name in sorted(groups):
        rows = groups[name]
        ok_n = sum(1 for r in rows if r["ok"])
        print("== %s  %d/%d ==" % (name, ok_n, len(rows)))
        for r in rows:
            mark = "PASS" if r["ok"] else "FAIL"
            print("  [%s] %-42s %s" % (mark, r["name"], r["detail"]))
    print()
    print("doctor: %d/%d 项通过" % (passed, len(results)))
    return 0 if passed == len(results) else 1


def cmd_demo(args) -> int:
    from .demo import demo_spans

    store = _open_store(args)
    spans = demo_spans()
    new, dup = store.insert_spans(spans, source="demo")
    tid = spans[0].trace_id
    store.close()
    print("已写入示例 trace %s：新增 %d 条，重复 %d 条" % (tid, new, dup))
    print("跑 `python -m agentlens tree %s --db %s` 看树状图" % (tid[:12], args.db))
    if args.view:
        store = _open_store(args)
        viewer = ViewerServer(store, args.host, args.port).start()
        print("看板：%s" % viewer.url)
        print("空闲 60 秒后退出（Ctrl+C 立即退出）")
        try:
            time.sleep(60)
        except KeyboardInterrupt:
            pass
        finally:
            viewer.stop()
            store.close()
    return 0


def cmd_version(args) -> int:
    print("agentlens %s" % __version__)
    return 0


# ---------------------------------------------------------------------- 入口

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="agentlens",
        description="OpenTelemetry GenAI 语义约定的符合性校验 / 采集 / 成本分析 / 归因工具")
    ap.add_argument("--version", action="version", version="agentlens " + __version__)
    sub = ap.add_subparsers(dest="cmd")

    def add_db(p: argparse.ArgumentParser) -> argparse.ArgumentParser:
        p.add_argument("--db", default=os.environ.get("AGENTLENS_DB", DEFAULT_DB),
                       help="SQLite 库路径（默认 ~/.agentlens/agentlens.db）")
        p.add_argument("--prices", default=None, help="自定义价目表 JSON")
        return p

    p = add_db(sub.add_parser("ingest", help="导入 JSONL / OTLP JSON 到库"))
    p.add_argument("files", nargs="+")
    p.set_defaults(func=cmd_ingest)

    p = add_db(sub.add_parser("spans", help="列出 span"))
    p.add_argument("--operation", default="")
    p.add_argument("--service", default="")
    p.add_argument("--trace", default="")
    p.add_argument("--limit", type=int, default=40)
    p.set_defaults(func=cmd_spans)

    p = add_db(sub.add_parser("traces", help="列出 trace"))
    p.add_argument("--service", default="")
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(func=cmd_traces)

    p = add_db(sub.add_parser("tree", help="打印一条 trace 的树状图"))
    p.add_argument("trace", nargs="?", default="", help="trace id（缺省取最新）")
    p.set_defaults(func=cmd_tree)

    p = add_db(sub.add_parser("grade", help="语义约定符合性评分"))
    p.add_argument("--trace", default="")
    p.add_argument("--skip-name", action="store_true", help="跳过 SHOULD 名称检查")
    p.set_defaults(func=cmd_grade)

    p = add_db(sub.add_parser("cost", help="成本汇总"))
    p.add_argument("--trace", default="")
    p.set_defaults(func=cmd_cost)

    p = add_db(sub.add_parser("latency", help="延迟分位"))
    p.add_argument("--trace", default="")
    p.set_defaults(func=cmd_latency)

    p = add_db(sub.add_parser("anomalies", help="异常清单"))
    p.add_argument("--trace", default="")
    p.add_argument("--exit-code", action="store_true", help="有异常时退出码 2")
    p.set_defaults(func=cmd_anomalies)

    p = add_db(sub.add_parser("attribute", help="瓶颈归因"))
    p.add_argument("trace", nargs="?", default="")
    p.set_defaults(func=cmd_attribute)

    p = add_db(sub.add_parser("report", help="生成 Markdown 报告卡"))
    p.add_argument("trace", nargs="?", default="")
    p.add_argument("-o", "--output", default="")
    p.set_defaults(func=cmd_report)

    p = add_db(sub.add_parser("card", help="report 的别名"))
    p.add_argument("trace", nargs="?", default="")
    p.add_argument("-o", "--output", default="")
    p.set_defaults(func=cmd_report)

    p = add_db(sub.add_parser("baseline", help="学基线 / 用基线打分"))
    p.add_argument("action", choices=["learn", "check"])
    p.add_argument("--file", default=os.path.join(os.path.expanduser("~"),
                                                  ".agentlens", "baseline.json"))
    p.set_defaults(func=cmd_baseline)

    p = add_db(sub.add_parser("serve", help="起 OTLP 接收端（可选同时起看板）"))
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=4318)
    p.add_argument("--with-viewer", action="store_true")
    p.add_argument("--viewer-port", type=int, default=0)
    p.add_argument("--verbose", action="store_true")
    p.add_argument("--background", action="store_true",
                   help="不阻塞（测试/脚本用）")
    p.set_defaults(func=cmd_serve)

    p = add_db(sub.add_parser("view", help="起看板"))
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--background", action="store_true")
    p.set_defaults(func=cmd_view)

    p = add_db(sub.add_parser("doctor", help="自检套件"))
    p.add_argument("--group", default="")
    p.set_defaults(func=cmd_doctor)

    p = add_db(sub.add_parser("demo", help="写入一条富示例 trace"))
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--view", action="store_true")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("ledger", help="成本审计账本（子命令见 python -m agentlens ledger -h）",
                       add_help=False)
    p.add_argument("ledger_args", nargs=argparse.REMAINDER,
                   help="ledger 子命令及其参数")
    p.set_defaults(func=cmd_ledger)

    p = sub.add_parser("version", help="版本")
    p.set_defaults(func=cmd_version)
    return ap


def cmd_ledger(args) -> int:
    """把 `ledger ...` 整段转交给 ledger 自己的解析器。

    为什么不把 ledger 的子命令平铺进主 parser：两边的 `cost` / `report`
    / `audit` 同名不同参，合在一起会互相抢 flag。分仓入口最省心。
    """
    from .ledger import cli as ledger_cli

    argv = list(getattr(args, "ledger_args", []) or [])
    if not argv or argv[0] in ("-h", "--help", "help"):
        ledger_cli.build_parser().print_help()
        return 0
    return int(ledger_cli.main(argv) or 0)


def main(argv: Optional[List[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    try:
        return int(args.func(args) or 0)
    except BrokenPipeError:
        return 0
    except SystemExit as exc:
        # 子命令（如 `ledger`）自己解析参数时可能 SystemExit(0/2)，透传退出码
        code = exc.code
        return code if isinstance(code, int) else (0 if code in (None, "") else 1)
    except FileNotFoundError as exc:
        print("找不到文件：%s" % exc)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
