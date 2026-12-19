#!/usr/bin/env python3
"""一键全量校验：单测 + doctor + 门禁 + 示例。

用法：
  python scripts/verify_all.py --fast     # 跳过耗时的示例部分
  python scripts/verify_all.py            # 全量（含 examples/ 可跑示例）
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FAST_STEPS = [
    ("单元测试", [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"]),
    ("doctor 注册表", [sys.executable, "-m", "agentlens", "doctor"]),
    ("依赖门禁（零第三方）", [sys.executable, "tools/check_deps.py"]),
    ("分层门禁", [sys.executable, "tools/check_layers.py"]),
    ("预设门禁", [sys.executable, "tools/check_presets.py"]),
    ("Schema 门禁", [sys.executable, "tools/check_schema.py"]),
    ("语料门禁", [sys.executable, "tools/check_corpus.py"]),
    ("文档口径门禁", [sys.executable, "tools/check_claims.py"]),
    ("账本自检", [sys.executable, "-m", "agentlens.ledger.checks"]),
    ("账本文档门禁", [sys.executable, "tools/check_ledger_doc.py"]),
]

EXAMPLES_STEP = ("可跑示例", None)


def _run(label: str, argv: list):
    started = time.time()
    proc = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    elapsed = time.time() - started
    ok = proc.returncode == 0
    tail = (proc.stdout or "").strip().splitlines()[-3:]
    return {
        "label": label,
        "ok": ok,
        "elapsed": elapsed,
        "tail": "\n".join(tail),
        "stderr": (proc.stderr or "").strip()[-500:],
    }


def _run_examples():
    ex_dir = os.path.join(ROOT, "examples")
    if not os.path.isdir(ex_dir):
        return {"label": "可跑示例", "ok": True, "elapsed": 0.0,
                "tail": "examples/ 不存在，跳过", "stderr": ""}
    names = sorted(f for f in os.listdir(ex_dir) if f.endswith(".py")
                   and not f.startswith("_"))
    if not names:
        return {"label": "可跑示例", "ok": False, "elapsed": 0.0,
                "tail": "examples/ 为空", "stderr": ""}
    started = time.time()
    bad = []
    for name in names:
        env = dict(os.environ)
        env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
        proc = subprocess.run([sys.executable, os.path.join(ex_dir, name)],
                              cwd=ROOT, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=env, timeout=120)
        if proc.returncode != 0:
            bad.append("%s: %s" % (name, (proc.stderr or proc.stdout or "").strip()[-200:]))
    elapsed = time.time() - started
    return {"label": "可跑示例", "ok": not bad, "elapsed": elapsed,
            "tail": ("%d/%d 个示例通过" % (len(names) - len(bad), len(names))
                     if not bad else "; ".join(bad[:5])),
            "stderr": ""}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="agentlens verify_all")
    parser.add_argument("--fast", action="store_true", help="只跑门禁，不跑示例")
    args = parser.parse_args(argv)

    steps = list(FAST_STEPS)
    results = []
    for label, cmd in steps:
        results.append(_run(label, cmd))
    if not args.fast:
        results.append(_run_examples())

    failed = 0
    for item in results:
        mark = "PASS" if item["ok"] else "FAIL"
        print("[%s] %-22s %.2fs" % (mark, item["label"], item["elapsed"]))
        if not item["ok"]:
            failed += 1
            print("     " + item["tail"].replace("\n", "\n     "))
            if item["stderr"]:
                print("     " + item["stderr"].replace("\n", "\n     "))
    total = len(results)
    print("-" * 44)
    if failed:
        print("verify_all：%d/%d 失败" % (failed, total))
        return 1
    print("verify_all：%d/%d 步骤全部通过" % (total - failed, total))
    return 0


if __name__ == "__main__":
    sys.exit(main())
