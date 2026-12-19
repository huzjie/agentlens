"""文本归一口径：把「同一句话的不同写法」折叠成同一个哈希。

为什么需要：厂商价目表的分档 / 上下文窗口 / 缓存倍率经常挂在「模型名」上，
而同一个模型在不同 SDK 上报时名字有十几种写法：
  claude-sonnet-4-20250514 / claude-sonnet-4@20250514 / Anthropic/Claude-Sonnet-4
  gpt-4o-2024-08-06 / GPT-4O / OpenAI/gpt-4o-2024-08-06
如果按原样匹配，价目表就会「找不到模型」→ 成本静默变 0。

约定（与 agentlens 的约定一致，全部可测）：
  1. 全角 → 半角（NFKC），小写化，去掉首尾空白；
  2. 去掉厂商前缀 `anthropic/` `openai/` `models/` `google/` 之类（只去一层）；
  3. 把 `@`、`:`、`_` 统一成 `-`；
  4. 压缩连续 `-`，去首尾 `-`；
  5. 去掉尾部日期后缀 `-20240514` / `-2024-08-06`（仅当末尾 8 位或 10 位像日期）。
  不做的事：不猜别名。`gpt-4o` 与 `gpt-4o-mini` 是两条价目，绝不互相折叠。
"""
from __future__ import annotations

import re
import unicodedata
from typing import Optional

_VENDOR_PREFIXES = (
    "anthropic/", "openai/", "google/", "meta/", "mistral/", "azure/",
    "bedrock/", "vertex/", "models/", "model/", "deepseek/", "qwen/",
)

_SEP_RE = re.compile(r"[@:_]+")
_DASH_RUN_RE = re.compile(r"-{2,}")
_DATE_TAIL_RE = re.compile(r"-(?:\d{8}|\d{4}-\d{2}-\d{2}|\d{4}-\d{2})$")


def strip_vendor(name: str) -> str:
    """去掉一层厂商前缀（大小写不敏感）。"""
    text = name.strip()
    low = text.lower()
    for prefix in _VENDOR_PREFIXES:
        if low.startswith(prefix):
            return text[len(prefix):].strip()
    return text


def strip_date_suffix(name: str) -> str:
    """去掉尾部日期后缀（`-20240514` / `-2024-08-06` / `-2024-08`）。"""
    return _DATE_TAIL_RE.sub("", name)


def normalize_model(name: str) -> str:
    """模型名归一键：`Anthropic/Claude-Sonnet-4@20250514` → `claude-sonnet-4`。"""
    if not name:
        return ""
    text = unicodedata.normalize("NFKC", str(name)).strip().lower()
    text = strip_vendor(text)
    text = _SEP_RE.sub("-", text)
    text = _DASH_RUN_RE.sub("-", text).strip("-")
    text = strip_date_suffix(text)
    text = _DASH_RUN_RE.sub("-", text).strip("-")
    return text


def model_base(name: str) -> str:
    """更激进的基线：再去掉尾部 `-vN` / `-latest` / `-preview` 之类的标签。

    只用于「找不到精确定价时」的降级匹配，优先级低于 normalize_model。
    """
    text = normalize_model(name)
    text = re.sub(r"-(?:v\d+(?:\.\d+)?|latest|preview|exp|beta|0409|0429)$", "", text)
    return text.strip("-")


def is_same_model(a: str, b: str) -> bool:
    """两个模型名是否指同一个模型（归一后相等）。"""
    na, nb = normalize_model(a), normalize_model(b)
    return bool(na) and na == nb


def operation_letter(op: str) -> str:
    """操作名转单字母码（`chat` → `C`）。未知返回 `?`，不静默当 chat。

    为什么不直接哈希 op 本身：单字母在锁文件里比 `chat` 省 75% 字节，
    且 `C/R/E/G` 与报告里的图例一一对应，人读锁文件也能猜出是哪种操作。
    """
    table = {
        "chat": "C",
        "text_completion": "R",
        "embeddings": "E",
        "embed": "E",
        "generate_content": "G",
        "summarization": "S",
        "tool_call": "T",
    }
    return table.get((op or "").strip().lower(), "?")


def normalize_op(op: str) -> str:
    """归一操作名：空 → `chat`；`embed` → `embeddings`；小写。

    注意：`tool_call` 不归到 `chat`——两者计价口径不同（工具调用没有
    output token），合并会让成本虚高。
    """
    text = (op or "").strip().lower()
    if not text:
        return "chat"
    if text == "embed":
        return "embeddings"
    return text


def optional_str(value) -> Optional[str]:
    """None / 空白 → None；其余转成去空白字符串。"""
    if value is None:
        return None
    text = str(value).strip()
    return text or None
