#!/usr/bin/env python3
"""20 · 锁文件：把「这期账是用哪版价目表算的」冻住，再 diff 两期找变化。

看点：
  - lock_digest 覆盖全部字段 → 手改一个总数就验不过；
  - rules_digest 覆盖价目表 → 换了价目表，旧锁立刻「规则不一致」。
"""
from __future__ import annotations

import os as _os
import sys as _sys
import tempfile

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from agentlens.ledger import fixtures, lockfile, spanline
from agentlens.ledger.pricing import PriceTable


def main() -> int:
    table = PriceTable.builtin()
    entries, _ = spanline.entries_from_spans(fixtures.demo_ledger_spans(), table)
    total = sum(float(e["cost"]) for e in entries)
    from agentlens.ledger import api

    summary = api._summarize_entries(entries)
    lock = lockfile.build_lock(
        "2026-12", {"entries": summary["entries"], "total": summary["total"],
                    "by_model": summary["by_model"]},
        ledger_head="0" * 64,
        rules_digest_value=lockfile.rules_digest(table))
    print(lockfile.lock_summary(lock))

    with tempfile.TemporaryDirectory() as tmp:
        path = _os.path.join(tmp, "cost.lock.json")
        lockfile.save_lock(path, lock)
        loaded = lockfile.load_lock(path)
        assert lockfile.verify_lock(loaded)[0]

        loaded["total"] = "0.000000"
        ok, msg = lockfile.verify_lock(loaded)
        print("手改 total 后：", msg)
        assert not ok

    old = lockfile.build_lock("2026-11", {"entries": 4, "total": "0.100000",
                                          "by_model": {"gpt-4o": "0.100000"}},
                              ledger_head="0" * 64, rules_digest_value="r-old")
    diff = lockfile.diff_locks(old, lock)
    print("两期差异：总额 %s · 账目 %+d · 规则一致=%s"
          % (diff["total_delta"], diff["entries_delta"], diff["same_rules"]))
    print("新增模型：", ", ".join(diff["models_added"]))
    assert diff["entries_delta"] > 0
    assert "o3" in diff["models_added"]
    print("（合计 float 校验：%.6f）" % total)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
