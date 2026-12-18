#!/usr/bin/env python3
"""04 · 成本：input_tokens 已含缓存、reasoning 是 output 子集、未知模型返回 None。"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import sys

from agentlens.analytics.cost import compute_cost, usage_of


def main() -> int:
    usage = {"input": 10_000, "output": 2_000, "cache_read": 6_000, "cache_write": 0,
             "reasoning": 800}
    cost, notes = compute_cost(usage, "gpt-4o")
    print("gpt-4o 计费 $%.6f（notes=%s）" % (cost or 0.0, notes))

    # 对照：不知道模型时必须返回 None，而不是 0 —— 「0」会让报表看起来完整、实则漏算
    unknown, notes = compute_cost(usage, "mystery-model-x")
    print("未知模型 ->", unknown, notes)
    assert unknown is None

    # 从 span 属性里抽 usage（同时兼容新旧 cache_write 键）
    attrs = {
        "gen_ai.usage.input_tokens": 500,
        "gen_ai.usage.output_tokens": 100,
        "gen_ai.usage.cache_read.input_tokens": 200,
        "gen_ai.usage.cache_write.input_tokens": 50,
    }
    print("usage_of ->", usage_of(attrs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
