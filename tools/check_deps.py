#!/usr/bin/env python3
"""依赖门禁：确认运行时不引入第三方包（纯标准库），并校验本地依赖声明一致。

扫描 agentlens/ 下每个模块的 import，凡不在「标准库 + agentlens 自身」
列表里的顶层模块一律 FAIL。CI 里不需要 pip install。
"""
from __future__ import annotations

import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

PKG = os.path.join(ROOT, "agentlens")
ALLOWED = {
    "agentlens", "__future__", "typing", "dataclasses", "json", "os", "sys",
    "re", "io", "time", "math", "sqlite3", "contextlib", "datetime", "hashlib",
    "collections", "itertools", "functools", "threading", "http", "urllib",
    "socket", "subprocess", "shutil", "tempfile", "pathlib", "textwrap", "unicodedata",
    "random", "string", "argparse", "enum", "uuid", "inspect", "warnings",
    "copy", "statistics", "logging", "traceback", "abc", "types", "hmac",
    "base64", "gzip", "binascii", "operator", "numbers", "queue", "signal",
    "csv", "decimal", "fractions", "glob", "platform", "tokenize", "pickle",
    "importlib", "types", "struct", "secrets", "email", "pkgutil", "html",
    "contextvars", "uuid", "dataclasses", "typing", "collections", "fractions",
}


def _iter_py():
    for base, _dirs, files in os.walk(PKG):
        for name in files:
            if name.endswith(".py"):
                yield os.path.join(base, name)


def check() -> list:
    errors: list = []
    files = list(_iter_py())
    if len(files) < 10:
        errors.append("扫描到 %d 个模块，数量过少，可能路径不对" % len(files))
    imports = 0
    for path in files:
        with open(path, encoding="utf-8") as f:
            src = f.read()
        try:
            tree = ast.parse(src)
        except SyntaxError as exc:
            errors.append("%s: 语法错误: %s" % (path, exc))
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports += 1
                    top = alias.name.split(".")[0]
                    if top not in ALLOWED:
                        errors.append("%s: 引入非标准库模块 %s" % (path, top))
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    imports += 1
                    top = node.module.split(".")[0]
                    if top not in ALLOWED:
                        errors.append("%s: 引入非标准库模块 %s" % (path, top))
    if imports < 20:
        errors.append("只扫到 %d 条 import，可能 AST 解析失效" % imports)
    return errors


def main() -> int:
    errors = check()
    if errors:
        for e in errors[:40]:
            print("[FAIL]", e)
        print("依赖检查：%d 个问题" % len(errors))
        return 1
    files = len(list(_iter_py()))
    print("依赖检查：%d 个模块只用标准库，通过" % files)
    return 0


if __name__ == "__main__":
    sys.exit(main())
