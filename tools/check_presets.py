#!/usr/bin/env python3
"""预设门禁：configs/*.json 必须能被 Preset.load 解析、取值合法、且彼此有区分度。"""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agentlens.presets import Preset, list_presets, DEFAULT_PRESET_DIR  # noqa: E402

POLICIES = {"drop", "hash", "allow"}
GRADES = {"A", "B", "C", "D"}


def main() -> int:
    errors: list = []
    names = list_presets()
    if len(names) < 6:
        errors.append("预设数量 %d < 6，至少要覆盖 default/strict/dev/成本/网关/CI" % len(names))
    seen_policies = set()
    seen_signatures = {}
    for name in names:
        path = os.path.join(DEFAULT_PRESET_DIR, name)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except ValueError as exc:
            errors.append("%s: JSON 解析失败 %s" % (name, exc))
            continue
        try:
            preset = Preset.load(path)
        except (TypeError, ValueError) as exc:
            errors.append("%s: 无法解析为 Preset: %s" % (name, exc))
            continue
        if preset.content_policy not in POLICIES:
            errors.append("%s: content_policy=%r 非法" % (name, preset.content_policy))
        if preset.grade_threshold not in GRADES:
            errors.append("%s: grade_threshold=%r 非法" % (name, preset.grade_threshold))
        if not (1024 <= int(preset.max_body_bytes) <= 64 * 1024 * 1024):
            errors.append("%s: max_body_bytes 越界 %r" % (name, preset.max_body_bytes))
        if not (1 <= int(preset.retention_days) <= 3650):
            errors.append("%s: retention_days 越界 %r" % (name, preset.retention_days))
        if preset.price_table:
            price_path = os.path.join(ROOT, preset.price_table)
            if not os.path.exists(price_path):
                errors.append("%s: price_table 指向的文件不存在: %s" % (name, preset.price_table))
        seen_policies.add(preset.content_policy)
        sig = (preset.content_policy, preset.max_body_bytes, preset.retention_days,
               preset.grade_threshold)
        if sig in seen_signatures:
            errors.append("%s 与 %s 预设取值完全一致，没有区分度" % (name, seen_signatures[sig]))
        seen_signatures[sig] = name
    if seen_policies != POLICIES:
        errors.append("预设没有覆盖全部三种内容策略，当前 %s" % sorted(seen_policies))
    if errors:
        for e in errors:
            print("[FAIL]", e)
        print("预设检查：%d 个问题" % len(errors))
        return 1
    print("预设检查：%d 份预设全部合法且有区分度" % len(names))
    return 0


if __name__ == "__main__":
    sys.exit(main())
