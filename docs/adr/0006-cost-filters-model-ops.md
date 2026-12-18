# ADR-0006：成本只统计模型类操作

- 状态：已采纳
- 日期：2026-12-18

## 背景

`trace_cost()` 早期遍历 `trace.spans` 的**所有** span，谁带 `usage.*` 就按模型调用计费。
结果 demo 里 8 条 span 被算成 `calls=4`（多算了 `invoke_agent` 与 `execute_tool`）——
doctor 的 `trace_cost_sums_model_spans` 直接失败（$0.0000）。

## 决策

`trace_cost()` 与 `span_cost()` 都只处理
`chat` / `text_completion` / `generate_content` 三种操作。

`usage_of()` 仍然对任何 attrs 抽取用量（不判断操作），因为它是纯函数、没有副作用。

## 后果

- 好：`calls` 等于「真实的模型调用次数」；
- 坏：如果将来出现新的模型类操作（比如 `audio_transcription`），要在这里补进白名单——
  所以白名单放在 `cost.py` 顶部一个元组里，改一处即可；
- 连带修复：`trace_cost` 在 `span_cost` 返回 `None` 时**必须先 extend notes**，
  否则「未知模型」的提示会丢（这也是这一轮单测暴露出来的）。
