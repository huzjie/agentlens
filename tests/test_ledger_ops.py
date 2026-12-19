from __future__ import annotations

import json
import unittest

from agentlens.ledger import (audit, cache as cache_mod, export, fixtures,
                              guard, ledgerquery, normalize as norm_mod,
                              reconcile, spanline, trend, valuation)
from agentlens.ledger.pricing import ModelPrice, PriceTable


class TestReconcile(unittest.TestCase):
    def test_matched_within_tolerance(self):
        result = reconcile.reconcile(
            [{"trace_id": "t1", "cost": "1.000000"}],
            [{"trace_id": "t1", "cost": "1.000001"}])
        self.assertEqual(result["counts"].get("matched"), 1)

    def test_mismatch_over_tolerance(self):
        result = reconcile.reconcile(
            [{"trace_id": "t1", "cost": "1.000000"}],
            [{"trace_id": "t1", "cost": "2.000000"}])
        self.assertEqual(result["counts"].get("mismatch"), 1)
        self.assertFalse(result["ok"])

    def test_missing_sides(self):
        result = reconcile.reconcile(
            [{"trace_id": "t1", "cost": "1.000000"}],
            [{"trace_id": "t2", "cost": "1.000000"}])
        self.assertEqual(result["counts"].get("missing_right"), 1)
        self.assertEqual(result["counts"].get("missing_left"), 1)

    def test_sum_by_trace(self):
        result = reconcile.reconcile(
            [{"trace_id": "t1", "cost": "0.500000"},
             {"trace_id": "t1", "cost": "0.500000"}],
            [{"trace_id": "t1", "cost": "1.000000"}])
        self.assertEqual(result["counts"].get("matched"), 1)

    def test_alignment_rate(self):
        result = reconcile.reconcile(
            [{"trace_id": "t1", "cost": "1.000000"}],
            [{"trace_id": "t1", "cost": "1.000000"}])
        self.assertEqual(reconcile.alignment_rate(result), 1.0)

    def test_top_diffs_sorted(self):
        # t1 差 1 美元（比例 50%），t2 差 8 美元（比例 88.9%）
        # 两种排序都指向 t2 —— 「按金额」与「按比例」此时结论一致
        result = reconcile.reconcile(
            [{"trace_id": "t1", "cost": "1.000000"},
             {"trace_id": "t2", "cost": "9.000000"}],
            [{"trace_id": "t1", "cost": "2.000000"},
             {"trace_id": "t2", "cost": "1.000000"}])
        by_amount = reconcile.top_diffs(result, limit=1)
        self.assertEqual(by_amount[0]["trace_id"], "t2")
        by_ratio = reconcile.top_diffs(result, limit=1, by="ratio")
        self.assertEqual(by_ratio[0]["trace_id"], "t2")

    def test_top_diffs_ratio_can_differ(self):
        # t1 差 0.50/1.00（50%）；t2 差 1.00/100.00（1%）
        # 按金额 t2 在前，按比例 t1 在前
        result = reconcile.reconcile(
            [{"trace_id": "t1", "cost": "1.000000"},
             {"trace_id": "t2", "cost": "100.000000"}],
            [{"trace_id": "t1", "cost": "1.500000"},
             {"trace_id": "t2", "cost": "101.000000"}])
        self.assertEqual(reconcile.top_diffs(result, limit=1)[0]["trace_id"], "t2")
        self.assertEqual(reconcile.top_diffs(result, limit=1, by="ratio")[0]["trace_id"], "t1")


class TestTrend(unittest.TestCase):
    def test_by_day_aggregates(self):
        rows = trend.by_day([{"ts": 1734500000, "cost": "1.000000"},
                             {"ts": 1734500100, "cost": "0.500000"}])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["cost"], "1.500000")
        self.assertEqual(rows[0]["entries"], 2)

    def test_fill_gaps_marks_gap(self):
        rows = trend.fill_gaps(trend.by_day(
            [{"ts": 1734500000, "cost": "1.000000"},
             {"ts": 1734672800, "cost": "2.000000"}]))
        self.assertEqual(len(rows), 3)
        self.assertTrue(any(r.get("gap") for r in rows))

    def test_day_over_day_pct(self):
        series = trend.day_over_day([{"day": "a", "cost": "1.000000"},
                                     {"day": "b", "cost": "2.000000"}])
        self.assertIsNone(series[0]["pct"])
        self.assertEqual(series[1]["pct"], 100.0)

    def test_day_over_day_zero_prev(self):
        series = trend.day_over_day([{"day": "a", "cost": "0.000000"},
                                     {"day": "b", "cost": "2.000000"}])
        self.assertIsNone(series[1]["pct"])

    def test_aggregate(self):
        agg = trend.aggregate([{"day": "a", "cost": "1.000000"},
                               {"day": "b", "cost": "3.000000"}])
        self.assertEqual(agg["total"], "4.000000")
        self.assertEqual(agg["days"], 2)
        self.assertEqual(agg["mean"], "2.000000")
        self.assertEqual(agg["peak_day"], "b")

    def test_moving_average_none_for_short_window(self):
        rows = trend.moving_average([{"day": "a", "cost": "1.000000"},
                                     {"day": "b", "cost": "2.000000"},
                                     {"day": "c", "cost": "3.000000"}], window=3)
        self.assertIsNone(rows[0]["ma"])
        self.assertEqual(rows[2]["ma"], "2.000000")


class TestAudit(unittest.TestCase):
    def test_unknown_model_finding(self):
        spans = [fixtures.span("t", "s", model="acme-xl-9", input_tokens=100)]
        result = audit.audit_spans(spans)
        self.assertEqual(result["counts"].get("R-UNKNOWN"), 1)
        self.assertFalse(result["ok"])

    def test_window_finding(self):
        span = fixtures.span("t", "s", model="gpt-4o", input_tokens=200000,
                             output_tokens=1000)
        result = audit.audit_spans([span])
        self.assertIn("R-WINDOW", result["counts"])

    def test_blowout_finding(self):
        span = fixtures.span("t", "s", model="gpt-4o", input_tokens=1_000_000,
                             output_tokens=1000)
        result = audit.audit_spans([span], span_blowout="0.001")
        self.assertIn("R-BLOWOUT", result["counts"])

    def test_no_usage_finding(self):
        span = fixtures.span("t", "s", model="gpt-4o", duration_ms=100)
        result = audit.audit_spans([span])
        self.assertIn("R-NO-USAGE", result["counts"])

    def test_cap(self):
        self.assertTrue(audit.check_cap("0.5", "1.0")["ok"])
        bad = audit.check_cap("1.5", "1.0")
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["over"], "0.500000")

    def test_cap_disabled(self):
        self.assertTrue(audit.check_cap("100", "0")["ok"])


class TestValuation(unittest.TestCase):
    def test_valuation_range(self):
        spans = [fixtures.span("t", "s", model="gpt-4o", duration_ms=2000)]
        result = valuation.value_spans(spans)
        self.assertEqual(result["spans"], 1)
        self.assertLess(result["range"]["low"], result["range"]["high"])

    def test_unknown_model_valuation_none(self):
        spans = [fixtures.span("t", "s", model="acme-xl-9", duration_ms=1000)]
        result = valuation.value_spans(spans)
        self.assertIsNone(result["rows"][0]["estimates"]["low"]["cost"])

    def test_note_mentions_range(self):
        result = valuation.value_spans([fixtures.span("t", "s", model="gpt-4o",
                                                      duration_ms=1000)])
        self.assertIn("$", valuation.valuation_note(result))


class TestExport(unittest.TestCase):
    def test_csv_has_bom_and_header(self):
        entries, _ = spanline.entries_from_spans(fixtures.demo_ledger_spans())
        text = export.export_csv(entries)
        self.assertTrue(text.startswith("\ufeff"))
        self.assertIn("cost_usd", text)

    def test_json_roundtrip(self):
        entries, _ = spanline.entries_from_spans(fixtures.demo_ledger_spans())
        data = json.loads(export.export_json(entries))
        self.assertEqual(data["count"], 6)

    def test_focus_rows(self):
        entries, _ = spanline.entries_from_spans(fixtures.demo_ledger_spans())
        rows = export.to_focus_rows(entries)
        self.assertEqual(rows[0]["BillingCurrency"], "USD")
        self.assertTrue(all(r["BilledCost"] for r in rows))


class TestNormalizeAndCache(unittest.TestCase):
    def test_dedupe_entries_keeps_more_complete(self):
        a = [{"trace_id": "t", "span_id": "s", "cost": "0.000000",
              "usage": {"input": 0, "output": 0}, "model": ""}]
        b = [{"trace_id": "t", "span_id": "s", "cost": "0.100000",
              "usage": {"input": 100, "output": 20}, "model": "gpt-4o"}]
        merged, stats = norm_mod.dedupe_entries(a + b)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["cost"], "0.100000")
        self.assertEqual(stats["merged"], 1)

    def test_normalize_price_token_unit(self):
        row = norm_mod.normalize_price_row({"model": "OPENAI/GPT-4O",
                                            "input": 0.0000025}, unit="token")
        self.assertEqual(row["model"], "gpt-4o")
        self.assertAlmostEqual(float(row["input"]), 2.5, places=6)

    def test_cache_roi_worth_it(self):
        result = cache_mod.cache_roi("gpt-4o", 100000, 100)
        self.assertTrue(result["ok"])
        self.assertTrue(result["worth_it"])
        self.assertGreater(float(result["saving"]), 0)

    def test_cache_roi_one_call_not_worth(self):
        result = cache_mod.cache_roi("gpt-4o", 100000, 1)
        self.assertFalse(result["worth_it"])

    def test_cache_roi_unknown_model(self):
        result = cache_mod.cache_roi("nope", 1000, 10)
        self.assertFalse(result["ok"])

    def test_cache_roi_saving_matches_wiki_example(self):
        # 10 万 token 前缀 × 100 次 gpt-4o（input 2.5 / cache_read 1.25 / cache_write 2.5）
        # 不缓存 100*100000*2.5/1e6 = $25；缓存 1*100000*2.5/1e6 + 99*100000*1.25/1e6 = $12.625
        result = cache_mod.cache_roi("gpt-4o", 100000, 100)
        self.assertEqual(result["cost_without_cache"], "25.000000")
        self.assertEqual(result["cost_with_cache"], "12.625000")
        self.assertEqual(result["saving"], "12.375000")


class TestGuard(unittest.TestCase):
    def test_cap_gate(self):
        gate = guard.check_cap("1.0", "0.5")
        self.assertFalse(gate["ok"])

    def test_alignment_gate(self):
        result = reconcile.reconcile([{"trace_id": "t1", "cost": "1"}],
                                     [{"trace_id": "t1", "cost": "9"}])
        gate = guard.check_alignment(result, 0.9)
        self.assertFalse(gate["ok"])

    def test_freshness_gate_old(self):
        gate = guard.check_freshness("2020-01-01T00:00:00Z", 7)
        self.assertFalse(gate["ok"])

    def test_freshness_gate_bad_format(self):
        gate = guard.check_freshness("not-a-date", 7)
        self.assertFalse(gate["ok"])

    def test_evaluate_exit_codes(self):
        verdict = guard.evaluate([guard.check_cap("1", "0.5")])
        self.assertEqual(verdict["exit_code"], guard.EXIT_CAP)
        verdict2 = guard.evaluate([guard.check_cap("0.1", "0.5")])
        self.assertEqual(verdict2["exit_code"], guard.EXIT_OK)


class TestLedgerQuery(unittest.TestCase):
    def test_period_matrix(self):
        records = [{"meta": {"period": "2026-11"},
                    "entries": [{"model": "gpt-4o", "cost": "1.000000"}]},
                   {"meta": {"period": "2026-12"},
                    "entries": [{"model": "gpt-4o", "cost": "2.000000"},
                                {"model": "o3", "cost": "0.500000"}]}]
        matrix = ledgerquery.period_matrix(records)
        self.assertEqual(len(matrix), 2)
        delta = ledgerquery.period_delta(records)
        self.assertTrue(any(r["key"] == "o3" for r in delta))


if __name__ == "__main__":
    unittest.main()
