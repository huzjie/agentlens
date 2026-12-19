"""生成 ledger 的使用示例（C14）：把「真跑一遍」的结果写进 docs/ledger.md。

为什么要生成而不是手写：手写的示例数字会和代码一起腐烂（价目表一改、
算法一改，文档里的 `$0.022950` 就是假的）。这里用 fixtures 真算，
把结果写进文档，再 `--check` 看文档有没有过期。

输出是一段 Markdown，贴在 docs/ledger.md 的「示例输出」小节。
"""
from __future__ import annotations

import os
from typing import Any, Dict, List

from . import fixtures, spanline, summary
from .nano import amount_str, format_usd_short
from .pricing import PriceTable

BEGIN = "<!-- ledger-demo:start -->"
END = "<!-- ledger-demo:end -->"


def build_demo_markdown() -> str:
    """用 fixtures 真算一遍，渲染成 Markdown。"""
    table = PriceTable.builtin()
    spans = fixtures.demo_ledger_spans()
    entries, rejected = spanline.entries_from_spans(spans, table)
    result = summary.summarize_spans(spans, table)

    lines: List[str] = [BEGIN, ""]
    lines.append("### 示例输出（由 `agentlens/ledger/readme_gen.py` 生成）")
    lines.append("")
    lines.append("| 模型 | 账目数 | 成本 |")
    lines.append("|---|---|---|")
    seen: Dict[str, Dict[str, Any]] = {}
    by_model = summary.cost_by_model(entries)
    for model, slot in sorted(by_model.items()):
        lines.append("| %s | %d | $%s |" % (model, slot["entries"], slot["cost"]))
    lines.append("")
    lines.append("- 合计 **$%s**（%d 条账目，%d 条 trace）"
                 % (result["total"], len(entries), result["trace_count"]))
    lines.append("- 未入账（拒绝）：%d 条 — %s"
                 % (len(rejected), "; ".join(r["reason"] for r in rejected)))
    lines.append("")
    lines.append(END)
    return "\n".join(lines) + "\n"


def write_demo_block(path: str) -> None:
    """把 demo 块写入指定 Markdown 文件（替换标记间的旧块）。"""
    block = build_demo_markdown()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            text = f.read()
    else:
        text = ""
    if BEGIN in text and END in text:
        head = text.split(BEGIN)[0]
        tail = text.split(END, 1)[1]
        text = head + block + tail.lstrip("\n")
    else:
        text = text.rstrip() + "\n\n" + block
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def is_up_to_date(path: str) -> bool:
    """文档里的块是否与当前代码算出来的一致。"""
    if not os.path.exists(path):
        return False
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if BEGIN not in text or END not in text:
        return False
    current = text.split(BEGIN, 1)[1].split(END, 1)[0].strip()
    expected = build_demo_markdown().split(BEGIN, 1)[1].split(END, 1)[0].strip()
    return current == expected


if __name__ == "__main__":
    import sys

    target = sys.argv[1] if len(sys.argv) > 1 else ""
    if not target:
        print(build_demo_markdown())
    elif "--check" in sys.argv:
        print("一致" if is_up_to_date(target) else "过期（需重新生成）")
    else:
        write_demo_block(target)
        print("已写入 %s" % target)
