# ADR-0014：模型名归一 + 三级匹配 + 未知模型返回 None

- 状态：已采纳
- 日期：2026-12-19
- 影响：`agentlens/ledger/textnorm.py`、`agentlens/ledger/pricing.py`

## 背景

价目表挂在「模型名」上，而同一个模型在不同 SDK 上报时有十几种写法：
`claude-sonnet-4-20250514` / `claude-sonnet-4@20250514` /
`Anthropic/Claude-Sonnet-4` / `openai/gpt-4o-2024-08-06` / `GPT-4O`。
按原样匹配就「找不到模型」→ 成本静默变 0。这是账本最危险的一类失败：
不报错，只是少算钱。

## 决策

1. **归一**（`textnorm.normalize_model`）：NFKC → 小写 → 去一层厂商前缀 →
   `@ : _` 变 `-` → 去尾部日期后缀（`-20240514` / `-2024-08-06`）。
2. **三级匹配**（顺序就是语义）：
   1. `exact`：归一后相等；
   2. `base`：去掉 `-vN` / `-latest` 后相等（`model_base`）；
   3. `wildcard`：价目里显式写 `gpt-4o-*`，**只允许尾部通配**。
3. **未知模型返回 `None`，不是 0**。调用方（`spanline`）必须把它放进
   `rejected` 并带 `reason`；`audit` 用 `R-UNKNOWN` 报 error。
4. **不猜别名**：`gpt-4o` 与 `gpt-4o-mini` 是两条价目，绝不互相折叠。

## 后果

- 好处：`Anthropic/Claude-Sonnet-4@20250514` 能命中 `claude-sonnet-4`
  （`checks.price_table` 锁死这一点）。
- 代价：归一之后「不同日期版本」共享同一价目 —— 价目表里要自己加新条目
  覆盖（`PriceTable.from_json`）。
- 反例：`gpt-4` 不会被 `gpt-4o-*` 的通配误命中（`test_wildcard_match_only_tail`）。
