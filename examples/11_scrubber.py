#!/usr/bin/env python3
"""11 · 内容脱敏：drop / hash / allow 三策略 + 不误伤 gen_ai.* 结构化属性。"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import sys

from agentlens.demo import demo_spans
from agentlens.exporters.scrubber import ContentScrubber, count_content_keys, scrub_spans


def main() -> int:
    spans = demo_spans()
    print("内容键总数（脱敏前）：", count_content_keys(spans))
    for policy in ("drop", "hash", "allow"):
        out = scrub_spans(spans, policy)
        # 结构化键必须原样保留
        assert out[0].attributes.get("gen_ai.operation.name") == "invoke_agent"
        left = count_content_keys(out)
        print("policy=%-5s 剩余内容键=%d" % (policy, left))
    return 0


if __name__ == "__main__":
    sys.exit(main())
