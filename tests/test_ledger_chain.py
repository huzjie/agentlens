from __future__ import annotations

import os
import tempfile
import unittest

from agentlens.ledger import fixtures, hashchain, spanline
from agentlens.ledger import ledger as ledger_mod
from agentlens.ledger.errors import LedgerParseError
from agentlens.ledger.lockfile import (build_lock, compute_lock_digest,
                                       diff_locks, load_lock, save_lock,
                                       verify_lock)
from agentlens.ledger.pricing import PriceTable


class TestSpanLine(unittest.TestCase):
    def test_entry_from_fixture_span(self):
        span = fixtures.demo_ledger_spans()[0]
        result = spanline.entry_from_span(span, PriceTable.builtin())
        self.assertTrue(result.ok)
        self.assertEqual(result.entry["model"], "gpt-4o")
        self.assertEqual(result.entry["operation"], "chat")
        self.assertEqual(result.entry["cost"], "0.022950")

    def test_non_billable_operation_ignored(self):
        span = fixtures.span("t", "s", op="execute_tool", input_tokens=100)
        result = spanline.entry_from_span(span)
        self.assertFalse(result.ok)
        self.assertFalse(result.billable)

    def test_unknown_model_rejected_billable(self):
        span = fixtures.span("t", "s", model="acme-xl-9", input_tokens=100)
        result = spanline.entry_from_span(span)
        self.assertFalse(result.ok)
        self.assertTrue(result.billable)
        self.assertIn("未知模型", result.reason)

    def test_no_usage_rejected(self):
        span = fixtures.span("t", "s", model="gpt-4o", input_tokens=0, output_tokens=0)
        result = spanline.entry_from_span(span)
        self.assertFalse(result.ok)

    def test_missing_ids_rejected(self):
        result = spanline.entry_from_span({"attributes": {}})
        self.assertFalse(result.ok)

    def test_entry_cost_is_string(self):
        entry = spanline.entry_from_span(fixtures.demo_ledger_spans()[1]).entry
        self.assertIsInstance(entry["cost"], str)

    def test_entries_from_spans_counts(self):
        entries, rejected = spanline.entries_from_spans(fixtures.demo_ledger_spans())
        self.assertEqual(len(entries), 6)
        self.assertEqual(len(rejected), 1)


class TestHashChain(unittest.TestCase):
    def test_seal_and_verify(self):
        rec = hashchain.build_record(0, [{"a": 1}], ts="2026-12-19T00:00:00Z")
        hashchain.seal(rec)
        ok, msg = hashchain.verify_record(rec)
        self.assertTrue(ok)
        self.assertEqual(len(rec["digest"]), 64)

    def test_tamper_detected(self):
        rec = hashchain.build_record(0, [{"a": 1}])
        hashchain.seal(rec)
        rec["entries"][0]["a"] = 2
        ok, _ = hashchain.verify_record(rec)
        self.assertFalse(ok)

    def test_chain_links(self):
        r0 = hashchain.seal(hashchain.build_record(0, [{"x": 1}]))
        r1 = hashchain.seal(hashchain.build_record(1, [{"x": 2}], prev=r0["digest"]))
        result = hashchain.verify_chain([r0, r1])
        self.assertTrue(result["ok"])
        self.assertEqual(result["head"], r1["digest"])

    def test_chain_broken_prev(self):
        r0 = hashchain.seal(hashchain.build_record(0, [{"x": 1}]))
        r1 = hashchain.seal(hashchain.build_record(1, [{"x": 2}], prev="0" * 64))
        result = hashchain.verify_chain([r0, r1])
        self.assertFalse(result["ok"])

    def test_chain_dup_seq_detected(self):
        r0 = hashchain.seal(hashchain.build_record(0, [{"x": 1}]))
        r1 = hashchain.seal(hashchain.build_record(0, [{"x": 2}], prev=r0["digest"]))
        self.assertFalse(hashchain.verify_chain([r0, r1])["ok"])


class TestLedgerFile(unittest.TestCase):
    def test_close_and_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ledger.jsonl")
            entries, _ = spanline.entries_from_spans(fixtures.demo_ledger_spans())
            ledger_mod.close_period(path, "2026-12", entries)
            result = ledger_mod.verify_ledger(path)
            self.assertTrue(result["ok"])
            self.assertEqual(result["count"], 1)

    def test_has_period_blocks_double_close(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ledger.jsonl")
            entries, _ = spanline.entries_from_spans(fixtures.demo_ledger_spans())
            ledger_mod.close_period(path, "2026-12", entries)
            records = ledger_mod.read_ledger(path)
            self.assertTrue(ledger_mod.has_period(records, "2026-12"))
            self.assertFalse(ledger_mod.has_period(records, "2027-01"))

    def test_tamper_ledger_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ledger.jsonl")
            entries, _ = spanline.entries_from_spans(fixtures.demo_ledger_spans())
            ledger_mod.close_period(path, "2026-12", entries)
            records = ledger_mod.read_ledger(path)
            records[0]["entries"][0]["cost"] = "999.000000"
            ledger_mod.write_ledger(path, records)
            self.assertFalse(ledger_mod.verify_ledger(path)["ok"])

    def test_ledger_totals(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ledger.jsonl")
            entries, _ = spanline.entries_from_spans(fixtures.demo_ledger_spans())
            ledger_mod.close_period(path, "2026-12", entries)
            totals = ledger_mod.ledger_totals(ledger_mod.read_ledger(path))
            self.assertEqual(totals["total"], "0.164770")
            self.assertEqual(totals["entries"], 6)

    def test_parse_error_on_garbage(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ledger.jsonl")
            with open(path, "w", encoding="utf-8") as f:
                f.write("not json\n")
            with self.assertRaises(LedgerParseError):
                ledger_mod.read_ledger(path)

    def test_ledger_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ledger.jsonl")
            entries, _ = spanline.entries_from_spans(fixtures.demo_ledger_spans())
            ledger_mod.close_period(path, "2026-12", entries)
            runs = ledger_mod.ledger_runs(ledger_mod.read_ledger(path))
            self.assertEqual(runs[0]["period"], "2026-12")
            self.assertEqual(runs[0]["count"], 6)


class TestLockFile(unittest.TestCase):
    def test_build_verify(self):
        lock = build_lock("2026-12", {"entries": 6, "total": "0.164770"},
                          ledger_head="0" * 64, rules_digest_value="abc")
        ok, msg = verify_lock(lock)
        self.assertTrue(ok, msg)

    def test_tamper_detected(self):
        lock = build_lock("2026-12", {"entries": 6, "total": "0.164770"},
                          ledger_head="0" * 64, rules_digest_value="abc")
        lock["period"] = "2027-01"
        self.assertFalse(verify_lock(lock)[0])

    def test_save_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "cost.lock.json")
            lock = build_lock("2026-12", {"entries": 6, "total": "0.164770"},
                              ledger_head="0" * 64, rules_digest_value="abc")
            save_lock(path, lock)
            loaded = load_lock(path)
            self.assertTrue(verify_lock(loaded)[0])

    def test_diff_detects_changes(self):
        old = build_lock("2026-11", {"entries": 5, "total": "1.000000",
                                     "by_model": {"gpt-4o": "1.000000"}},
                         ledger_head="0" * 64, rules_digest_value="r1")
        new = build_lock("2026-12", {"entries": 6, "total": "1.500000",
                                     "by_model": {"gpt-4o": "1.200000",
                                                  "o3": "0.300000"}},
                         ledger_head="0" * 64, rules_digest_value="r2")
        diff = diff_locks(old, new)
        self.assertFalse(diff["same_rules"])
        self.assertEqual(diff["entries_delta"], 1)
        self.assertEqual(diff["total_delta"], "0.500000")
        self.assertIn("o3", diff["models_added"])
        self.assertEqual(diff["models_changed"][0]["delta"], "0.200000")

    def test_compute_lock_digest_stable(self):
        lock = build_lock("2026-12", {"entries": 6, "total": "0.164770"},
                          ledger_head="0" * 64, rules_digest_value="abc")
        self.assertEqual(compute_lock_digest(lock), lock["lock_digest"])


if __name__ == "__main__":
    unittest.main()
