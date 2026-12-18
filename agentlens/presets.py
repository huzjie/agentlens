"""配置预设：把「语义约定版本 / 导出策略 / 成本口径」打包成一份可复用的 JSON。

为什么要预设：每个团队对同一份规范的理解不一样（比如「要不要把 prompt 传出去」
「计费按哪家价目表」）。把差异收进预设，代码里就不出现 `if team == ...`。
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

DEFAULT_PRESET_DIR = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "configs")


@dataclass
class Preset:
    name: str
    semconv_repo: str = "open-telemetry/semantic-conventions-genai"
    semconv_version: str = "v0.1.0"
    content_policy: str = "drop"          # drop / hash / allow
    sampled: bool = True
    max_body_bytes: int = 8 * 1024 * 1024
    price_table: str = ""                 # 外部价目表路径（空 = 内置）
    retention_days: int = 30
    grade_threshold: str = "B"            # 低于该等级即视为不合规
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def load(cls, path: str) -> "Preset":
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in known})


def list_presets(directory: Optional[str] = None) -> List[str]:
    directory = directory or DEFAULT_PRESET_DIR
    if not os.path.isdir(directory):
        return []
    return sorted(name for name in os.listdir(directory) if name.endswith(".json"))


def load_presets(directory: Optional[str] = None) -> Dict[str, Preset]:
    directory = directory or DEFAULT_PRESET_DIR
    out: Dict[str, Preset] = {}
    for name in list_presets(directory):
        path = os.path.join(directory, name)
        try:
            out[name[:-5]] = Preset.load(path)
        except (OSError, ValueError, TypeError):
            continue
    return out
