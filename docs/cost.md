# 成本：三个口径写死在代码里

成本是最容易「算出来看着对、其实错」的地方。AgentLens 把三条口径**写死在 `analytics/cost.py`**，
并且被单测锁住：

1. `cache_read` / `cache_write` 是 `input_tokens` 的**子集**。
   `gen_ai.usage.input_tokens` 按规范 SHOULD 包含缓存命中的部分。
   计算式：`(input - cache_read - cache_write) * 全价 + cache_read * 折扣价 + cache_write * 写入价 + output * 输出价`。
   如果厂商上报的 `input` 不含缓存，可显式传 `input_includes_cache=False`。
2. `reasoning` 是 `output` 的**子集**，不再加一遍。
3. **未知模型返回 `None`，不是 `0`**。返回 0 会让报表「看起来完整」，实际漏算。

## 价目表

内置 `DEFAULT_PRICES`（美元 / 百万 token，2026-12 快照）覆盖 gpt-4o / gpt-4.1 / o1 / o3 /
claude-sonnet-4 / claude-opus-4 / claude-haiku-4 / gemini-2.5-* / deepseek-*。

要按合同价改，别改代码——给一份 JSON：

```json
{
  "gpt-4o": {"input": 2.2, "output": 8.8, "cache_read": 1.1, "cache_write": 2.2}
}
```

```bash
python -m agentlens cost --prices configs/prices/contract-2026.json
```

`configs/cost-audit.json` 预设里就指向了 `configs/prices/contract-2026.json`。

## 边界行为

- **缓存 token 超过总输入**（脏数据）→ 按比例夹住并记 note，不会算出负成本。
- **只统计模型类操作**（`chat` / `text_completion` / `generate_content`）：
  早期版本把所有带 `usage` 的 span 都当模型调用计费，`calls` 会虚高（这是 ADR-0006 的由来）。
- **无 token 用量的 span** → 记 note「无 token 用量属性，未计成本」，不报错。
- `trace_cost()` 返回：`total / calls / by_model / notes`。

## 缓存节省

`cache_savings(usage, model)` 返回 `(实际成本, 若无缓存的成本)`，差值即缓存节省。用它来回答
「这个 prompt 缓存到底省了多少钱」。

## 常见误算对照

| 误算 | 后果 | AgentLens |
| --- | --- | --- |
| 把 cache_read 当额外输入加上去 | 总输入被高估 ~2 倍 | 当子集，只按折扣算 |
| 把 reasoning 再加到 output 上 | output 翻倍 | 当子集，忽略 |
| 未知模型按 0 计 | 总成本偏低，漏掉新模型 | 返回 None + note |
| 把 `execute_tool` 也算 token | calls 虚高 | 按 operation 过滤 |
