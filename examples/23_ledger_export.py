#!/usr/bin/env python3
"""23 · 导出：CSV（Excel 能开）/ FOCUS 风格行 / JSON，三种格式同一份账。

看点：
  - CSV 带 BOM，列是 cost_usd（字符串，6 位小数）；
  - FOCUS 行给 FinOps 工具接（BilledCost/ConsumedQuantity/ChargeCategory）；
  - export_json 保持 entry 原形状（usage 嵌套、cost 字段），导回去还能算。
"""
from __future__ import annotations

import json
import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from agentlens.ledger import export, fixtures, spanline


def main() -> int:
    entries, _ = spanline.entries_from_spans(fixtures.demo_ledger_spans())
    csv_text = export.export_csv(entries)
    lines = [ln for ln in csv_text.lstrip("\ufeff").splitlines() if ln]
    print("CSV 表头：", lines[0])
    print("CSV 行数：", len(lines) - 1, "· 首行：", lines[1][:80])
    assert csv_text.startswith("\ufeff") and len(lines) == 7

    focus = export.to_focus_rows(entries)
    print("FOCUS 首行：", json.dumps(focus[0], ensure_ascii=False))
    assert focus[0]["BillingCurrency"] == "USD"

    data = json.loads(export.export_json(entries))
    print("JSON：%d 条，首条 cost=%s" % (data["count"], data["entries"][0]["cost"]))
    assert data["count"] == 6 and isinstance(data["entries"][0]["cost"], str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
