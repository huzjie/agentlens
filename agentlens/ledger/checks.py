"""自检套件（C15）：不是单测，是「装到一台新机器上能不能跑」的体检。

与 tests/ 的区别：
  - tests 验证「逻辑对不对」（每条分支一个断言）；
  - checks 验证「这套账本现在能不能信」（口径一致、哈希链通、金额可复算）。

每个 check 返回 (ok, detail)。`run()` 返回全部结果与通过数。
"""
from __future__ import annotations

import os
import tempfile
from typing import Any, Callable, Dict, List, Tuple

from . import fixtures, hashchain, lockfile, reconcile, report, spanline, summary, trend
from . import ledger as ledger_mod
from .nano import amount_str, quantize, to_decimal
from .pricing import PriceTable

Check = Tuple[str, Callable[[], Tuple[bool, str]]]


def _ok(detail: str) -> Tuple[bool, str]:
    return True, detail


def _fail(detail: str) -> Tuple[bool, str]:
    return False, detail


# ---------------------------------------------------------------------- 检查项

def check_price_table() -> Tuple[bool, str]:
    table = PriceTable.builtin()
    if len(table) < 10:
        return _fail("内置价目表只有 %d 条（应 ≥10）" % len(table))
    price, how = table.lookup("Anthropic/Claude-Sonnet-4@20250514")
    if price is None or how != "exact":
        return _fail("归一化查询失败：%r / %s" % (price, how))
    return _ok("价目表 %d 条，归一化查询命中 exact" % len(table))


def check_no_negative_prices() -> Tuple[bool, str]:
    for row in PriceTable.builtin().rows():
        for key in ("input", "output"):
            if float(row[key]) < 0:
                return _fail("%s 的 %s 为负" % (row["model"], key))
    return _ok("全部单价非负")


def check_decimal_precision() -> Tuple[bool, str]:
    if amount_str(0.1 + 0.2) != "0.300000":
        return _fail("Decimal 序列化异常：%s" % amount_str(0.1 + 0.2))
    if amount_str(0.0000004) != "0.000000":
        return _fail("四舍五入异常：%s" % amount_str(0.0000004))
    return _ok("金额固定 6 位小数，四舍五入正确")


def check_usage_cache_subset() -> Tuple[bool, str]:
    """cache_read 是 input 子集：缓存命中不应让成本超过「全部按全价」。"""
    table = PriceTable.builtin()
    price, _ = table.lookup("gpt-4o")
    cheap, _ = price.unit_cost({"input": 1000, "output": 0, "cache_read": 1000, "cache_write": 0})
    full, _ = price.unit_cost({"input": 1000, "output": 0, "cache_read": 0, "cache_write": 0})
    if cheap >= full:
        return _fail("缓存命中价格未低于全价：%s vs %s" % (cheap, full))
    return _ok("缓存命中成本低于全价（子集口径正确）")


def check_reasoning_subset() -> Tuple[bool, str]:
    """reasoning 是 output 子集：加不加 reasoning 字段，output 计费不应改变。"""
    table = PriceTable.builtin()
    price, _ = table.lookup("o3")
    a, _ = price.unit_cost({"input": 1000, "output": 2000, "reasoning": 0})
    b, _ = price.unit_cost({"input": 1000, "output": 2000, "reasoning": 1500})
    if amount_str(a) != amount_str(b):
        return _fail("reasoning 被重复计费：%s vs %s" % (amount_str(a), amount_str(b)))
    return _ok("reasoning 不重复计费")


def check_unknown_model_none() -> Tuple[bool, str]:
    price, how = PriceTable.builtin().lookup("acme-xl-9")
    if price is not None or how != "none":
        return _fail("未知模型没有返回 none：%r %s" % (price, how))
    return _ok("未知模型返回 None（不静默算 0）")


def check_fixture_entries() -> Tuple[bool, str]:
    entries, rejected = spanline.entries_from_spans(fixtures.demo_ledger_spans())
    if len(entries) != 6:
        return _fail("夹具应产出 6 条账目，实际 %d" % len(entries))
    if not rejected or "未知模型" not in rejected[0]["reason"]:
        return _fail("未知模型没有被拒绝：%r" % rejected)
    return _ok("夹具 6 条入账 + 1 条拒绝（未知模型）")


def check_totals_add_up() -> Tuple[bool, str]:
    entries, _ = spanline.entries_from_spans(fixtures.demo_ledger_spans())
    total = sum((to_decimal(e["cost"]) for e in entries), to_decimal(0))
    if amount_str(total) != "0.164770":
        return _fail("夹具合计应为 0.164770，实际 %s" % amount_str(total))
    return _ok("夹具合计 $0.164770 与手算一致")


def check_hashchain_roundtrip() -> Tuple[bool, str]:
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "ledger.jsonl")
        entries, _ = spanline.entries_from_spans(fixtures.demo_ledger_spans())
        ledger_mod.close_period(path, "2026-12", entries)
        result = ledger_mod.verify_ledger(path)
        if not result["ok"] or result["count"] != 1:
            return _fail("哈希链校验失败：%r" % result["errors"])
        # 篡改检测
        records = ledger_mod.read_ledger(path)
        records[0]["entries"][0]["cost"] = "999.000000"
        ledger_mod.write_ledger(path, records)
        if ledger_mod.verify_ledger(path)["ok"]:
            return _fail("篡改账目后链仍然通过")
    return _ok("账本关账→验链→篡改后必失败")


def check_lock_roundtrip() -> Tuple[bool, str]:
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "cost.lock.json")
        summary_obj = {"entries": 6, "total": "0.164770", "by_model": {}}
        lock = lockfile.build_lock("2026-12", summary_obj, ledger_head="0" * 64,
                                   rules_digest_value="abc")
        lockfile.save_lock(path, lock)
        loaded = lockfile.load_lock(path)
        ok, msg = lockfile.verify_lock(loaded)
        if not ok:
            return _fail("锁文件校验失败：%s" % msg)
        loaded["total"] = "9.999999"
        if lockfile.verify_lock(loaded)[0]:
            return _fail("改总额后锁仍然通过")
    return _ok("锁文件写入→读回→篡改后必失败")


def check_reconcile() -> Tuple[bool, str]:
    left = [{"trace_id": "t1", "cost": "1.000000"},
            {"trace_id": "t2", "cost": "0.500000"}]
    right = [{"trace_id": "t1", "cost": "1.000000"},
             {"trace_id": "t3", "cost": "0.200000"}]
    result = reconcile.reconcile(left, right)
    if result["counts"].get("matched") != 1:
        return _fail("对账 matched 数不对：%r" % result["counts"])
    if result["counts"].get("missing_right") != 1:
        return _fail("对账 missing_right 数不对：%r" % result["counts"])
    if result["counts"].get("missing_left") != 1:
        return _fail("对账 missing_left 数不对：%r" % result["counts"])
    return _ok("对账：1 matched / 1 missing_right / 1 missing_left")


def check_trend_fill_gaps() -> Tuple[bool, str]:
    series = trend.by_day([{"ts": 1734500000, "cost": "1.000000"},
                           {"ts": 1734672800, "cost": "2.000000"}])
    filled = trend.fill_gaps(series)
    if len(filled) != 3 or not any(r.get("gap") for r in filled):
        return _fail("补缺口不对：%d 天 / %r" % (len(filled), filled))
    return _ok("趋势补缺口正确（2 条数据 → 3 天，含 1 个 gap）")


def check_report_renders() -> Tuple[bool, str]:
    text = report.render_report({
        "entries": 2, "total": "0.100000",
        "by_model": {"gpt-4o": {"entries": 2, "cost": "0.100000"}},
        "by_operation": {"chat": "0.100000"}},
        trend=[{"day": "2026-12-01", "cost": "0.100000", "entries": 2}])
    for needle in ("按模型", "按操作", "趋势", "审计发现"):
        if needle not in text:
            return _fail("报告缺少小节：%s" % needle)
    return _ok("报告 4 个小节齐全")


def check_entry_shape() -> Tuple[bool, str]:
    entries, _ = spanline.entries_from_spans(fixtures.demo_ledger_spans())
    required = ("trace_id", "span_id", "operation", "model", "usage", "cost")
    for entry in entries:
        for key in required:
            if key not in entry:
                return _fail("entry 缺字段 %s" % key)
        if not isinstance(entry["cost"], str):
            return _fail("cost 不是字符串")
    return _ok("账目行字段齐全，cost 为字符串（Decimal 序列化）")


def check_normalize_price() -> Tuple[bool, str]:
    from . import normalize as norm_mod
    row = norm_mod.normalize_price_row({"model": "OpenAI/GPT-4O-2024-08-06",
                                        "input": 0.0000025}, unit="token")
    if row["model"] != "gpt-4o":
        return _fail("归一模型名不对：%s" % row["model"])
    if amount_str(to_decimal(row["input"])) != "2.500000":
        return _fail("单价归一不对：%s" % row["input"])
    return _ok("单价归一：token 单位 → 百万 token，模型名归一")


def check_cache_roi() -> Tuple[bool, str]:
    from . import cache as cache_mod
    result = cache_mod.cache_roi("gpt-4o", 100000, 100)
    if not result.get("ok") or to_decimal(result["saving"]) <= 0:
        return _fail("缓存 ROI 计算异常：%r" % result)
    return _ok("缓存 ROI：%s" % result["detail"])


def check_audit_rules() -> Tuple[bool, str]:
    from . import audit
    spans = fixtures.demo_ledger_spans() + [
        spanline_entry_to_span({"span_id": "u1", "trace_id": "t9"}, "acme-unknown", 1000),
    ]
    result = audit.audit_spans(spans)
    rules = result["counts"]
    if "R-UNKNOWN" not in rules:
        return _fail("未知模型未触发 R-UNKNOWN：%r" % rules)
    return _ok("审计规则触发正常：%r" % rules)


def spanline_entry_to_span(entry: Dict[str, Any], model: str, cost: int) -> Dict[str, Any]:
    return {"trace_id": entry["trace_id"], "span_id": entry["span_id"],
            "operation": "chat", "duration_ms": 100,
            "attributes": {"gen_ai.operation.name": "chat",
                           "gen_ai.request.model": model,
                           "gen_ai.usage.input_tokens": cost,
                           "gen_ai.usage.output_tokens": 0}}


CHECKS: List[Check] = [
    ("price_table", check_price_table),
    ("no_negative_prices", check_no_negative_prices),
    ("decimal_precision", check_decimal_precision),
    ("usage_cache_subset", check_usage_cache_subset),
    ("reasoning_subset", check_reasoning_subset),
    ("unknown_model_none", check_unknown_model_none),
    ("fixture_entries", check_fixture_entries),
    ("totals_add_up", check_totals_add_up),
    ("hashchain_roundtrip", check_hashchain_roundtrip),
    ("lock_roundtrip", check_lock_roundtrip),
    ("reconcile", check_reconcile),
    ("trend_fill_gaps", check_trend_fill_gaps),
    ("report_renders", check_report_renders),
    ("entry_shape", check_entry_shape),
    ("normalize_price", check_normalize_price),
    ("cache_roi", check_cache_roi),
    ("audit_rules", check_audit_rules),
]


def run() -> Dict[str, Any]:
    """跑全部检查，返回 {'results': [{name, ok, detail}], 'passed', 'total', 'ok'}。"""
    results: List[Dict[str, Any]] = []
    passed = 0
    for name, fn in CHECKS:
        try:
            ok, detail = fn()
        except Exception as exc:            # noqa: BLE001
            ok, detail = False, "异常：%r" % exc
        results.append({"name": name, "ok": bool(ok), "detail": str(detail)})
        passed += 1 if ok else 0
    return {"results": results, "passed": passed, "total": len(CHECKS),
            "ok": passed == len(CHECKS),
            "summary": "ledger doctor: %d/%d 项通过" % (passed, len(CHECKS))}


if __name__ == "__main__":
    report_obj = run()
    for item in report_obj["results"]:
        print("[%s] %-22s %s" % ("PASS" if item["ok"] else "FAIL",
                                 item["name"], item["detail"]))
    print(report_obj["summary"])
    raise SystemExit(0 if report_obj["ok"] else 1)
