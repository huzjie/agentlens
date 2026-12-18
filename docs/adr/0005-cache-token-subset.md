# ADR-0005：缓存 token 是输入的子集，未知模型返回 None

- 状态：已采纳
- 日期：2026-12-18

## 背景

厂商字段有三种记法：Anthropic 把「未缓存 input / cache_read / cache_write」分开报；
OpenAI 报 `prompt_tokens` 总量 + `cached_tokens`；OTel 规范说
`gen_ai.usage.input_tokens` SHOULD 包含缓存命中的部分。

如果直接按「分开的三项各自计价再相加」，就会把缓存部分当「额外输入」重复计入；
如果按「input 总量 × 全价」，又把缓存折扣丢了。

## 决策

- **约定 `input_tokens` 是「全部输入」**，`cache_read` / `cache_write` 是它的子集：
  `cost = (input - cache_read - cache_write) * 全价 + cache_read * 折扣价 + cache_write * 写入价`；
- 若厂商上报的 `input` 不含缓存，显式传 `input_includes_cache=False`，此时三项相加；
- 脏数据：`cache_read + cache_write > input` 时按比例夹到总输入并记 note（不产生负成本）；
- **未知模型返回 `None`，不是 `0`**：0 会让报表「看起来完整」而实际漏算。

## 后果

- 好：三种厂商记法都能对上；脏数据不会算出负数；
- 坏：调用方要读懂 `input_includes_cache` 这个开关（已在 docstring 与 docs/cost.md 写明）。
