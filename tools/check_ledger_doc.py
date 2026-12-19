#!/usr/bin/env python3
"""账本文档一致性门禁：docs/ledger.md 的示例块必须与代码当前结果一致。

`readme_gen` 会把 fixtures 真算一遍写进 `<!-- ledger-demo:start -->` 块；
这里只做 check（不写），失败说明「改了价目表/算法但没重新生成文档」。
"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

DOC = os.path.join(ROOT, "docs", "ledger.md")


def main() -> int:
    from agentlens.ledger import readme_gen

    if not os.path.exists(DOC):
        print("FAIL docs/ledger.md 不存在")
        return 1
    if readme_gen.is_up_to_date(DOC):
        print("ledger 文档检查：示例块与代码一致")
        return 0
    print("FAIL docs/ledger.md 的示例块已过期 —— 跑 "
          "`python -m agentlens.ledger.readme_gen docs/ledger.md` 重新生成")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
