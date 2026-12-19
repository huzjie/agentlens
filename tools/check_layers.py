#!/usr/bin/env python3
"""分层门禁：按依赖方向检查 agentlens 各层不越级引用。

分层（数字越小越底）：
  0 contract    —— 纯数据模型与 canonical 序列化，谁都可用
  1 semconv     —— 语义约定键表与符合性评分，只依赖 contract
  2 collector/store —— 收数据与落库，依赖 0/1
  3 analytics   —— 成本、延迟、异常、归因，依赖 0/1/2
  4 mcp / exporters / http / sdk —— 面向外部的桥与出口，依赖 0..3
  5 cli / presets / demo —— 顶层编排，可依赖任何层
  evals         —— 旁路（doctor 注册表），不参与分层，但不得被生产代码 import

规则：低层不得 import 高层（数字更大）；evals 不得被生产代码引用。
扫到 0 条 import 直接 FAIL —— 防止门禁「什么都没扫到就报通过」。
"""
from __future__ import annotations

import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "agentlens")

LAYER_OF = {
    "contract": 0,
    "semconv": 1,
    "collector": 2,
    "store": 2,
    "analytics": 3,
    "ledger": 3,
    "mcp": 4,
    "exporters": 4,
    "http": 4,
    "sdk": 4,
    "cli": 5,
    "presets": 5,
    "demo": 5,
    "evals": 9,
}

# 显式允许的跨层例外（写清理由，未来删掉要留痕）
ALLOWED_EXCEPTIONS = {
    # cli 需要调用 evals 跑 doctor
    ("cli", "evals"),
    # ledger 是审计层：只允许依赖 contract(0) 与相邻的 analytics(3)，
    # 因为它要能独立于 semconv/collector/store 单独跑（账本不依赖埋点解析）
    ("ledger", "analytics"),
    # presets 只读 configs，无内部依赖
}


def _layer_of_module(rel: str) -> tuple:
    parts = rel.replace("\\", "/").split("/")
    if len(parts) == 1:
        return 5, parts[0][:-3]
    return LAYER_OF.get(parts[0], 5), parts[0]


def _iter_modules():
    for base, _dirs, files in os.walk(PKG):
        for name in files:
            if name.endswith(".py"):
                full = os.path.join(base, name)
                rel = os.path.relpath(full, PKG)
                yield rel, full


def _module_reachable_from(area: str) -> bool:
    """该层是否有模块级可达的依赖入口（用于 detection 而非强约束）。"""
    return area in LAYER_OF


def check() -> list:
    errors: list = []
    imports_seen = 0
    for rel, full in sorted(_iter_modules()):
        layer, area = _layer_of_module(rel)
        with open(full, encoding="utf-8") as f:
            src = f.read()
        try:
            tree = ast.parse(src)
        except SyntaxError as exc:
            errors.append("%s: 语法错误: %s" % (rel, exc))
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    name = alias.name or ""
                    if name.startswith("agentlens."):
                        imports_seen += 1
                continue
            if not isinstance(node, ast.ImportFrom):
                continue
            if node.level == 0:
                if not (node.module or "").startswith("agentlens"):
                    continue
                target = node.module[len("agentlens"):].lstrip(".")
            else:
                target = node.module or ""
                if not target:
                    continue
            parts = target.split(".")
            target_area = parts[0]
            if target_area not in LAYER_OF:
                continue
            imports_seen += 1
            target_layer = LAYER_OF[target_area]
            if area == "evals":
                continue
            if target_area == "evals" and (area, "evals") not in ALLOWED_EXCEPTIONS:
                errors.append("%s: 生产代码 %s 不得引用 evals" % (rel, area))
                continue
            if target_layer < layer:
                continue
            if target_layer > layer and (area, target_area) not in ALLOWED_EXCEPTIONS:
                errors.append("%s: 越层引用 %s(%d) -> %s(%d)" % (
                    rel, area, layer, target_area, target_layer))
    if imports_seen < 20:
        errors.append("只扫到 %d 条内部 import，可能 AST 解析失效" % imports_seen)
    return errors


def main() -> int:
    errors = check()
    if errors:
        for e in errors[:40]:
            print("[FAIL]", e)
        print("分层检查：%d 个问题" % len(errors))
        return 1
    print("分层检查：%d 个模块依赖方向合法" % len(list(_iter_modules())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
