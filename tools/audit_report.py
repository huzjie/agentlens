#!/usr/bin/env python3
"""审计报告：统计仓库规模与质量面，输出 Markdown（写 docs/audit.md 或打印）。

指标：模块数、代码行数、文档数/行数、示例数、doctor 项数、单测数、预设数、
语料条数、ADR 数、零依赖确认。
"""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

EXCLUDE_DIRS = {"__pycache__", ".git", ".pytest_cache", ".mypy_cache", "build", "dist"}


def _walk_files():
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
        for name in files:
            if name.endswith(".pyc"):
                continue
            yield os.path.join(base, name)


def _lines(path: str) -> int:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


def _count(directory: str, suffix: str) -> int:
    full = os.path.join(ROOT, directory)
    if not os.path.isdir(full):
        return 0
    return len([f for f in os.listdir(full) if f.endswith(suffix)])


def collect() -> dict:
    files = list(_walk_files())
    py_files = [f for f in files if f.endswith(".py")]
    md_files = [f for f in files if f.endswith(".md")]
    json_files = [f for f in files if f.endswith(".json")]
    yml_files = [f for f in files if f.endswith((".yml", ".yaml"))]
    corpus_cases = 0
    cdir = os.path.join(ROOT, "corpora")
    if os.path.isdir(cdir):
        for name in os.listdir(cdir):
            if name.endswith(".json"):
                try:
                    with open(os.path.join(cdir, name), encoding="utf-8") as f:
                        corpus_cases += len(json.load(f).get("cases", []))
                except (OSError, ValueError):
                    pass
    tests = 0
    tdir = os.path.join(ROOT, "tests")
    if os.path.isdir(tdir):
        for name in os.listdir(tdir):
            if name.startswith("test_") and name.endswith(".py"):
                text = open(os.path.join(tdir, name), encoding="utf-8", errors="replace").read()
                tests += text.count("    def test_")
    metrics = {
        "files_total": len(files),
        "files_python": len(py_files),
        "files_markdown": len(md_files),
        "files_json": len(json_files),
        "files_yaml": len(yml_files),
        "python_loc": sum(_lines(f) for f in py_files),
        "markdown_loc": sum(_lines(f) for f in md_files),
        "examples": _count("examples", ".py"),
        "presets": _count("configs", ".json"),
        "schemas": _count("schemas", ".json"),
        "adrs": _count(os.path.join("docs", "adr"), ".md"),
        "corpus_cases": corpus_cases,
        "unit_tests": tests,
    }
    try:
        from agentlens.evals.registry import load_all, run_doctor

        load_all()
        results = run_doctor()
        metrics["doctor_total"] = len(results)
        metrics["doctor_passed"] = sum(1 for r in results if r.get("ok"))
    except Exception:  # noqa: BLE001
        metrics["doctor_total"] = 0
        metrics["doctor_passed"] = 0
    return metrics


def render(m: dict) -> str:
    lines = [
        "# AgentLens 仓库审计报告",
        "",
        "> 由 `tools/audit_report.py` 自动生成；数字随仓库变化，不要手改。",
        "",
        "| 指标 | 数值 |",
        "| --- | --- |",
        "| 文件总数 | %d |" % m["files_total"],
        "| Python 文件 | %d |" % m["files_python"],
        "| 文档文件 (.md) | %d |" % m["files_markdown"],
        "| JSON 文件 | %d |" % m["files_json"],
        "| YAML 文件 | %d |" % m["files_yaml"],
        "| Python 代码行 | %d |" % m["python_loc"],
        "| 文档行数 | %d |" % m["markdown_loc"],
        "| 可跑示例 | %d |" % m["examples"],
        "| 配置预设 | %d |" % m["presets"],
        "| JSON Schema | %d |" % m["schemas"],
        "| ADR | %d |" % m["adrs"],
        "| 语料反例 | %d |" % m["corpus_cases"],
        "| 单元测试 | %d |" % m["unit_tests"],
        "| doctor 通过/总数 | %d/%d |" % (m["doctor_passed"], m["doctor_total"]),
        "",
    ]
    return "\n".join(lines)


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="agentlens audit report")
    parser.add_argument("--write", action="store_true", help="写入 docs/audit.md")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)
    metrics = collect()
    if args.json:
        print(json.dumps(metrics, ensure_ascii=False, indent=2))
        return 0
    text = render(metrics)
    if args.write:
        out = os.path.join(ROOT, "docs", "audit.md")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)
        print("已写入", out)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
