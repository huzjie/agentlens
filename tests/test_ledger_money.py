from __future__ import annotations

import unittest
from decimal import Decimal

from agentlens.ledger import nano, textnorm, usage as usage_mod
from agentlens.ledger.pricing import (ModelPrice, PriceTable, PriceError,
                                      parse_prices_argument)


class TestTextNorm(unittest.TestCase):
    def test_normalize_model_vendor_prefix(self):
        self.assertEqual(textnorm.normalize_model("anthropic/claude-sonnet-4"),
                         "claude-sonnet-4")
        self.assertEqual(textnorm.normalize_model("OPENAI/gpt-4o"),
                         "gpt-4o")

    def test_normalize_model_at_date_suffix(self):
        self.assertEqual(textnorm.normalize_model("claude-sonnet-4@20250514"),
                         "claude-sonnet-4")
        self.assertEqual(textnorm.normalize_model("gpt-4o-2024-08-06"),
                         "gpt-4o")

    def test_normalize_does_not_merge_variants(self):
        self.assertNotEqual(textnorm.normalize_model("gpt-4o-mini"),
                            textnorm.normalize_model("gpt-4o"))

    def test_separators_collapse(self):
        self.assertEqual(textnorm.normalize_model("GPT_4O"), "gpt-4o")
        self.assertEqual(textnorm.normalize_model("gpt::4o"), "gpt-4o")

    def test_model_base_strips_version_tags(self):
        self.assertEqual(textnorm.model_base("claude-sonnet-4-v2"), "claude-sonnet-4")
        self.assertEqual(textnorm.model_base("gpt-4o-latest"), "gpt-4o")

    def test_normalize_op(self):
        self.assertEqual(textnorm.normalize_op("chat"), "chat")
        self.assertEqual(textnorm.normalize_op("embed"), "embeddings")
        self.assertEqual(textnorm.normalize_op(""), "chat")
        self.assertEqual(textnorm.normalize_op("tool_call"), "tool_call")
        self.assertNotEqual(textnorm.normalize_op("tool_call"), "chat")

    def test_operation_letter_unknown(self):
        self.assertEqual(textnorm.operation_letter("chat"), "C")
        self.assertEqual(textnorm.operation_letter("nope"), "?")


class TestNano(unittest.TestCase):
    def test_to_decimal_various(self):
        self.assertEqual(nano.to_decimal("1.5"), Decimal("1.5"))
        self.assertEqual(nano.to_decimal("bad"), Decimal("0"))
        self.assertEqual(nano.to_decimal(None), Decimal("0"))

    def test_amount_str_rounding_half_up(self):
        self.assertEqual(nano.amount_str("0.0000005"), "0.000001")
        self.assertEqual(nano.amount_str("0.0000004"), "0.000000")

    def test_pct(self):
        self.assertEqual(nano.pct("1", "4"), "25.0%")
        self.assertEqual(nano.pct("1", "0"), "0.0%")
        self.assertEqual(nano.pct("0", "5"), "0.0%")

    def test_format_usd(self):
        self.assertEqual(nano.format_usd("0.1"), "$0.100000")
        self.assertTrue(nano.format_usd_short("0.000123").startswith("$0.0001"))


class TestUsage(unittest.TestCase):
    def test_cache_write_new_key(self):
        u = usage_mod.usage_from_attrs({
            "gen_ai.usage.input_tokens": 100,
            "gen_ai.usage.cache_write.input_tokens": 30,
        })
        self.assertEqual(u["cache_write"], 30)

    def test_cache_write_old_key(self):
        u = usage_mod.usage_from_attrs({
            "gen_ai.usage.input_tokens": 100,
            "gen_ai.usage.cache_creation.input_tokens": 25,
        })
        self.assertEqual(u["cache_write"], 25)

    def test_vendor_fallback(self):
        u = usage_mod.usage_from_attrs({"usage.prompt_tokens": 900,
                                        "usage.completion_tokens": 100})
        self.assertEqual(u["input"], 900)
        self.assertEqual(u["output"], 100)

    def test_reasoning_not_added_to_output(self):
        u = usage_mod.normalize_usage({"input": 100, "output": 50, "reasoning": 80})
        self.assertEqual(u["output"], 50)
        self.assertEqual(u["reasoning"], 50)   # 夹到 output 上界

    def test_negative_clamped(self):
        u = usage_mod.normalize_usage({"input": -5, "output": -1, "cache_read": 0})
        self.assertEqual(u["input"], 0)
        self.assertEqual(u["output"], 0)

    def test_merge_usage(self):
        merged = usage_mod.merge_usage({"input": 1, "output": 2}, {"input": 3, "output": 4})
        self.assertEqual(merged["input"], 4)
        self.assertEqual(merged["output"], 6)


class TestPricing(unittest.TestCase):
    def test_builtin_lookup_exact(self):
        table = PriceTable.builtin()
        price, how = table.lookup("gpt-4o")
        self.assertEqual(how, "exact")
        self.assertEqual(price.input, 2.5)

    def test_lookup_base_fallback(self):
        table = PriceTable.builtin()
        price, how = table.lookup("claude-sonnet-4-20250514")
        self.assertIsNotNone(price)
        self.assertIn(how, ("exact", "base"))

    def test_lookup_none_for_unknown(self):
        table = PriceTable.builtin()
        price, how = table.lookup("acme-xl-9")
        self.assertIsNone(price)
        self.assertEqual(how, "none")

    def test_wildcard_match_only_tail(self):
        table = PriceTable([ModelPrice(model="gpt-4o-*", input=1, output=2)])
        self.assertIsNotNone(table.lookup("gpt-4o-mini-preview")[0])
        self.assertIsNone(table.lookup("gpt-4")[0])

    def test_negative_price_rejected(self):
        with self.assertRaises(PriceError):
            PriceTable([ModelPrice(model="x", input=-1, output=1)])

    def test_unit_cost_cache_subset(self):
        price = ModelPrice(model="m", input=2.0, output=10.0,
                           cache_read=1.0, cache_write=2.0)
        # 1000 input 全部走缓存读：应比全价便宜
        cheap, _ = price.unit_cost({"input": 1000, "output": 0, "cache_read": 1000})
        full, _ = price.unit_cost({"input": 1000, "output": 0})
        self.assertLess(cheap, full)

    def test_unit_cost_cache_exceeds_input_clamped(self):
        price = ModelPrice(model="m", input=2.0, output=10.0,
                           cache_read=1.0, cache_write=2.0)
        cost, notes = price.unit_cost({"input": 100, "output": 0, "cache_read": 500})
        self.assertTrue(notes)
        self.assertGreaterEqual(cost, 0)

    def test_parse_prices_argument(self):
        parsed = parse_prices_argument("gpt-4o=2.5:10,o3=3")
        self.assertEqual(parsed["gpt-4o"]["input"], 2.5)
        self.assertEqual(parsed["o3"]["output"], 0.0)

    def test_parse_prices_argument_bad(self):
        with self.assertRaises(PriceError):
            parse_prices_argument("nonsense")

    def test_cache_defaults_to_input_price(self):
        price = ModelPrice(model="m", input=3.0, output=6.0)
        self.assertEqual(price.cache_read, 3.0)
        self.assertEqual(price.cache_write, 3.0)


if __name__ == "__main__":
    unittest.main()
