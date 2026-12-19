#!/usr/bin/env python3
"""18 · 关账 → 验链 → 篡改必失败：哈希链账本的最小完整走法。

看点：
  - 一条记录 = 一个周期（这里是 2026-12），digest 覆盖除自身外的全部字段；
  - 改一个金额 → verify_ledger 立刻报「内容被改过」；
  - 把 seq 删掉一条 → 报「断号」。
"""
from __future__ import annotations

import os as _os
import sys as _sys
import tempfile

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from agentlens.ledger import fixtures, spanline
from agentlens.ledger import ledger as ledger_mod


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        path = _os.path.join(tmp, "ledger.jsonl")
        entries, rejected = spanline.entries_from_spans(fixtures.demo_ledger_spans())
        record = ledger_mod.close_period(path, "2026-12", entries)
        print("关账：%d 条账目 · digest=%s" % (len(entries), record["digest"][:16]))
        print("拒绝入账：%s" % (rejected[0]["reason"] if rejected else "无"))

        result = ledger_mod.verify_ledger(path)
        print("验链：%s · %d 条记录 · 链头 %s"
              % ("完好" if result["ok"] else "断裂", result["count"],
                 result["head"][:16]))
        assert result["ok"]

        records = ledger_mod.read_ledger(path)
        records[0]["entries"][0]["cost"] = "0.000001"
        ledger_mod.write_ledger(path, records)
        tampered = ledger_mod.verify_ledger(path)
        print("篡改一条金额后：", tampered["errors"][0][:60], "…")
        assert not tampered["ok"], "篡改必须被发现"

        totals = ledger_mod.ledger_totals(ledger_mod.read_ledger(path))
        print("合计（篡改后重算）$%s / %d 条" % (totals["total"], totals["entries"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
