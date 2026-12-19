"""价目表：模型 → 单价，带精确/基线/通配三级匹配。

数据形状（一条 ModelPrice）：
    {
      "model": "gpt-4o",            # 归一后的模型名
      "input": 2.5,                 # 美元 / 百万 token
      "output": 10.0,
      "cache_read": 1.25,           # 缓存读折扣价（缺省 = input）
      "cache_write": 2.5,           # 缓存写价（缺省 = input）
      "context_window": 128000,     # 上下文窗口（可选，用于超窗审计）
      "source": "内置"               # 来源标注（可选）
    }

匹配顺序（**顺序就是语义**，改顺序要改 ADR）：
  1. 精确：归一后的模型名完全相等；
  2. 基线：去掉 `-v3` / `-latest` 后缀后相等（`model_base`）；
  3. 通配：价目里显式写的 `*` 段（`gpt-4o-*`），只允许尾部通配，不许中间通配。
  4. 都没有 → 返回 None（调用方必须用 `unknown_models` 把这条吐出来）。

为什么「返回 None 而不是兜底 0」：0 会让报表看起来完整，实际漏算，
而且漏算永远不会被发现。未知模型必须一路冒泡到报告里。
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .errors import PriceError
from .textnorm import model_base, normalize_model

_PER_MILLION = 1_000_000.0

# 内置价目：各厂公开价目表 2026-12 快照，单位美元 / 百万 token。
# 数字会变 —— 所以才允许 JSON 覆盖（load_prices / PriceTable.from_json）。
DEFAULT_TABLE: Dict[str, Dict[str, float]] = {
    "gpt-4o": {"input": 2.5, "output": 10.0, "cache_read": 1.25, "cache_write": 2.5, "context_window": 128000},
    "gpt-4o-mini": {"input": 0.15, "output": 0.6, "cache_read": 0.075, "cache_write": 0.15, "context_window": 128000},
    "gpt-4.1": {"input": 2.0, "output": 8.0, "cache_read": 0.5, "cache_write": 2.0, "context_window": 1000000},
    "gpt-4.1-mini": {"input": 0.4, "output": 1.6, "cache_read": 0.1, "cache_write": 0.4, "context_window": 1000000},
    "o1": {"input": 15.0, "output": 60.0, "cache_read": 7.5, "cache_write": 15.0, "context_window": 200000},
    "o3": {"input": 10.0, "output": 40.0, "cache_read": 2.5, "cache_write": 10.0, "context_window": 200000},
    "o3-mini": {"input": 1.1, "output": 4.4, "cache_read": 0.55, "cache_write": 1.1, "context_window": 200000},
    "claude-sonnet-4": {"input": 3.0, "output": 15.0, "cache_read": 0.3, "cache_write": 3.75, "context_window": 200000},
    "claude-opus-4": {"input": 15.0, "output": 75.0, "cache_read": 1.5, "cache_write": 18.75, "context_window": 200000},
    "claude-haiku-4": {"input": 1.0, "output": 5.0, "cache_read": 0.1, "cache_write": 1.25, "context_window": 200000},
    "gemini-2.5-pro": {"input": 1.25, "output": 10.0, "cache_read": 0.3125, "cache_write": 1.25, "context_window": 1000000},
    "gemini-2.5-flash": {"input": 0.3, "output": 2.5, "cache_read": 0.075, "cache_write": 0.3, "context_window": 1000000},
    "deepseek-chat": {"input": 0.27, "output": 1.1, "cache_read": 0.07, "cache_write": 0.27, "context_window": 128000},
    "deepseek-reasoner": {"input": 0.55, "output": 2.19, "cache_read": 0.14, "cache_write": 0.55, "context_window": 128000},
}

_WILDCARD_TAIL_RE = re.compile(r"^[a-z0-9][a-z0-9.\-]*-[a-z0-9.\-]*\*$")


@dataclass
class ModelPrice:
    """一条模型价目。"""

    model: str
    input: float = 0.0
    output: float = 0.0
    cache_read: Optional[float] = None
    cache_write: Optional[float] = None
    context_window: int = 0
    source: str = ""

    def __post_init__(self) -> None:
        # 缺省语义：没写 cache_read/cache_write 就按 input 全价（不是 0）
        if self.cache_read is None:
            self.cache_read = self.input
        if self.cache_write is None:
            self.cache_write = self.input

    @property
    def is_wildcard(self) -> bool:
        return self.model.endswith("*")

    def validate(self) -> List[str]:
        """返回问题列表（空 = 合法）。价格绝不能为负 —— 负价会让成本变成负数。"""
        errs: List[str] = []
        if not self.model:
            errs.append("model 为空")
        for name in ("input", "output", "cache_read", "cache_write"):
            value = getattr(self, name)
            if value is None:
                errs.append("%s 缺失" % name)
            elif float(value) < 0:
                errs.append("%s 为负数：%s" % (name, value))
        return errs

    def unit_cost(self, usage: Dict[str, float], *,
                  input_includes_cache: bool = True) -> Tuple[float, List[str]]:
        """按一条用量算美元。与 agentlens.analytics.cost 同一口径。"""
        notes: List[str] = []
        inp = float(usage.get("input", 0.0) or 0.0)
        out = float(usage.get("output", 0.0) or 0.0)
        cache_read = float(usage.get("cache_read", 0.0) or 0.0)
        cache_write = float(usage.get("cache_write", 0.0) or 0.0)

        # 防御：缓存 token 是 input 的子集；超过就按比例夹住（不产生负成本）
        total_cache = cache_read + cache_write
        if total_cache > inp and total_cache > 0:
            notes.append("cache token 超过 input_tokens：按比例夹到总输入")
            scale = inp / total_cache if total_cache else 0.0
            cache_read *= scale
            cache_write *= scale

        if input_includes_cache:
            base_in = max(0.0, inp - cache_read - cache_write)
            cost = (base_in * self.input
                    + cache_read * self.cache_read
                    + cache_write * self.cache_write)
        else:
            cost = (inp * self.input
                    + cache_read * self.cache_read
                    + cache_write * self.cache_write)
        cost += out * self.output
        return cost / _PER_MILLION, notes

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model": self.model,
            "input": self.input,
            "output": self.output,
            "cache_read": self.cache_read,
            "cache_write": self.cache_write,
            "context_window": self.context_window,
            "source": self.source,
        }


class PriceTable:
    """可查的价目表。构造时把所有条目归一，查询只走 3 步 O(log n)。"""

    def __init__(self, entries: Iterable[ModelPrice]) -> None:
        self._exact: Dict[str, ModelPrice] = {}
        self._base: Dict[str, ModelPrice] = {}
        self._wildcards: List[ModelPrice] = []
        for entry in entries:
            problems = entry.validate()
            if problems:
                raise PriceError("%s：%s" % (entry.model, "；".join(problems)))
            key = normalize_model(entry.model)
            if not key:
                raise PriceError("模型名为空")
            if key.endswith("*"):
                self._wildcards.append(entry)
                continue
            self._exact[key] = entry
            base = model_base(key)
            if base and base != key:
                # 基线只在没被精确条目占用时登记，避免 `gpt-4o` 覆盖自己
                self._base.setdefault(base, entry)
        # 长通配优先（`gpt-4o-*` 比 `gpt-*` 更具体）
        self._wildcards.sort(key=lambda p: len(p.model), reverse=True)

    # ------------------------------------------------------------------ 构造
    @classmethod
    def builtin(cls) -> "PriceTable":
        return cls(_from_dict(DEFAULT_TABLE, "内置"))

    @classmethod
    def from_json(cls, path: str) -> "PriceTable":
        """从 JSON 文件加载（覆盖内置：同模型以文件为准）。"""
        base = _table_dict(cls.builtin())
        if path and os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError) as exc:
                raise PriceError("读取价目表失败 %s：%s" % (path, exc))
            if isinstance(data, dict):
                base.update(_clean_dict(data))
        return cls(_from_dict(base, os.path.basename(path or "内置")))

    # ------------------------------------------------------------------ 查询
    def lookup(self, model: str) -> Tuple[Optional[ModelPrice], str]:
        """返回 (价目或 None, 命中方式: exact / base / wildcard / none)。"""
        if not model:
            return None, "none"
        key = normalize_model(model)
        hit = self._exact.get(key)
        if hit is not None:
            return hit, "exact"
        hit = self._base.get(model_base(key))
        if hit is not None:
            return hit, "base"
        for price in self._wildcards:
            pattern = normalize_model(price.model)
            if _wildcard_match(pattern, key):
                return price, "wildcard"
        return None, "none"

    def price_of(self, model: str) -> Optional[ModelPrice]:
        return self.lookup(model)[0]

    def context_window(self, model: str) -> int:
        price = self.price_of(model)
        return int(price.context_window) if price else 0

    def models(self) -> List[str]:
        return sorted(self._exact)

    def rows(self) -> List[Dict[str, Any]]:
        return [self._exact[k].to_dict() for k in sorted(self._exact)]

    def __len__(self) -> int:
        return len(self._exact) + len(self._wildcards)


def _wildcard_match(pattern: str, key: str) -> bool:
    """`gpt-4o-*` 只匹配同前缀且后面还有片段；`*` 独占（全匹配）。"""
    if pattern == "*":
        return True
    if not pattern.endswith("*"):
        return pattern == key
    prefix = pattern[:-1]
    return key.startswith(prefix) and len(key) > len(prefix)


def _from_dict(table: Dict[str, Dict[str, Any]], source: str) -> List[ModelPrice]:
    out: List[ModelPrice] = []
    for model, row in table.items():
        if not isinstance(row, dict):
            continue
        out.append(ModelPrice(
            model=str(model),
            input=float(row.get("input", 0.0) or 0.0),
            output=float(row.get("output", 0.0) or 0.0),
            cache_read=(float(row["cache_read"])
                        if row.get("cache_read") is not None else None),
            cache_write=(float(row["cache_write"])
                         if row.get("cache_write") is not None else None),
            context_window=int(row.get("context_window", 0) or 0),
            source=str(row.get("source") or source),
        ))
    return out


def _table_dict(table: PriceTable) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for k in table.models():
        p = table.price_of(k)
        if p is not None:
            out[k] = p.to_dict()
    return out


def _clean_dict(data: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for model, row in data.items():
        if isinstance(row, dict):
            merged = {str(k): v for k, v in row.items() if v is not None}
            if merged:
                out[str(model)] = merged
    return out


def parse_prices_argument(text: str) -> Dict[str, Dict[str, Any]]:
    """`--price 'gpt-4o=2.5:10'` → {"gpt-4o": {"input":2.5,"output":10}}。

    只认 `模型=输入:输出`，没有缓存价就按全价。用于临时覆盖单条。
    """
    out: Dict[str, Dict[str, Any]] = {}
    if not text:
        return out
    for chunk in text.split(","):
        chunk = chunk.strip()
        if not chunk or "=" not in chunk:
            raise PriceError("单价覆盖格式应为 模型=输入:输出：%r" % chunk)
        model, _, rest = chunk.partition("=")
        parts = rest.split(":")
        try:
            out[model.strip()] = {"input": float(parts[0]),
                                  "output": float(parts[1]) if len(parts) > 1 else 0.0}
        except (IndexError, ValueError):
            raise PriceError("单价覆盖数字不合法：%r" % chunk)
    return out


def load_prices(path: Optional[str] = None) -> PriceTable:
    """兼容 analytics.cost 的命名：无文件时返回内置表。"""
    if path:
        return PriceTable.from_json(path)
    return PriceTable.builtin()


def default_price_table(path: Optional[str] = None) -> PriceTable:
    return load_prices(path)


def known_model_count(table: Optional[PriceTable] = None) -> int:
    return len(table or PriceTable.builtin())
