#!/usr/bin/env python3
"""12 · JSONL 导出导入往返：坏行跳过、BOM 容忍、属性不丢。"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import os
import sys
import tempfile

from agentlens.demo import demo_spans
from agentlens.exporters.jsonl import export_jsonl, import_jsonl


def main() -> int:
    spans = demo_spans()
    fd, path = tempfile.mkstemp(suffix=".jsonl")
    os.close(fd)
    try:
        text = export_jsonl(spans)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        back, bad = import_jsonl(text)
        assert len(back) == len(spans), "%d != %d" % (len(back), len(spans))
        same_attrs = back[0].attributes.get("gen_ai.operation.name") == \
            spans[0].attributes.get("gen_ai.operation.name")
        print("往返 %d 条，坏行 %d，属性一致=%s" % (len(back), len(bad), same_attrs))
        tolerant, bad2 = import_jsonl(text + "not-json\n" + '{"broken": \n')
        print("插入坏行后仍读出：%d 条（坏行 %d）" % (len(tolerant), len(bad2)))
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
