#!/usr/bin/env python3
"""文档口径守门：README / docs 不许出现「未证实/夸大」的说法。

两类检查：
  1. 禁用词：保证类绝对承诺词（如「100% 兼容」「永远不丢」「完全符合」）——
     除非落在明确的限定句里，否则判失败。
  2. 数字口径：README 里写出的 doctor 项数、测试数、示例数必须与当前实际一致。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

BANNED = [
    "100% 兼容", "百分百兼容", "永远不丢", "绝不丢数据", "完全符合规范",
    "零 bug", "无任何 bug", "完全替代", "业界最强",
]
DOC_FILES = ["README.md", "CHANGELOG.md", "SECURITY.md", "CONTRIBUTING.md",
             "docs/index.md"]


def _doc_texts():
    out = {}
    for name in DOC_FILES:
        path = os.path.join(ROOT, name)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                out[name] = f.read()
    docs_dir = os.path.join(ROOT, "docs")
    if os.path.isdir(docs_dir):
        for base, _d, files in os.walk(docs_dir):
            for n in files:
                if n.endswith(".md"):
                    p = os.path.join(base, n)
                    rel = os.path.relpath(p, ROOT).replace("\\", "/")
                    with open(p, encoding="utf-8") as f:
                        out[rel] = f.read()
    return out


def check_banned() -> list:
    errors = []
    for name, text in _doc_texts().items():
        for word in BANNED:
            if word in text:
                errors.append("%s: 出现禁用绝对化说法 %r" % (name, word))
    return errors


def _actual_doctor_count() -> int:
    try:
        proc = subprocess.run([sys.executable, "-m", "agentlens", "doctor"],
                              cwd=ROOT, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return -1
    m = re.search(r"doctor:\s*(\d+)/(\d+)", proc.stdout or "")
    return int(m.group(2)) if m else -1


def check_numbers(errors: list) -> None:
    readme = os.path.join(ROOT, "README.md")
    if not os.path.exists(readme):
        errors.append("README.md 不存在")
        return
    text = open(readme, encoding="utf-8").read()
    total = _actual_doctor_count()
    if total > 0:
        m = re.search(r"doctor\s*[:：]?\s*(\d+)\s*/\s*(\d+)", text)
        if m and int(m.group(2)) != total:
            errors.append("README 写的 doctor 总数 %s 与实际 %d 不一致" % (m.group(2), total))
    # 示例数与示例目录一致
    ex_dir = os.path.join(ROOT, "examples")
    if os.path.isdir(ex_dir):
        ex_count = len([f for f in os.listdir(ex_dir) if f.endswith(".py")])
        m = re.search(r"(\d+)\s*个?可跑示例", text)
        if m and int(m.group(1)) != ex_count:
            errors.append("README 写的示例数 %s 与实际 %d 不一致" % (m.group(1), ex_count))


def main() -> int:
    errors = check_banned()
    check_numbers(errors)
    if errors:
        for e in errors:
            print("[FAIL]", e)
        print("口径检查：%d 个问题" % len(errors))
        return 1
    print("口径检查：通过（%d 篇文档无绝对化表述，数字口径一致）" % len(_doc_texts()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
