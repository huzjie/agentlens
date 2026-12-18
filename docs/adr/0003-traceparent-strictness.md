# ADR-0003：traceparent 的严格度分层

- 状态：已采纳
- 日期：2026-12-18

## 背景

W3C trace context 规范里，`version=00` 的 traceparent 必须恰好 4 段；而 `version>00`
（未来的版本）在规范里是允许在后面追加字段的——解析器**必须容忍**它不认识的额外字段。

我们一开始写成「段数 != 4 一律拒绝」，结果把「未来版本的合法值」也拒了（doctor 的
`rejects_bad_traceparents` 在第 7 条用例上挂了）。

## 决策

`parse_traceparent` 的顺序改成：

1. 先取 `version = parts[0]`，校验是 2 位 hex、且不是 `ff`（规范禁止）；
2. **只在 version == "00" 时**要求 `len(parts) == 4`；
3. `trace_id` 必须 32 位 hex 且非全零；`parent_id` 16 位 hex 且非全零；`flags` 2 位 hex；
4. 任何不合法一律抛 `TraceContextError`——**不做「差不多能用」的兼容**，否则 trace 会挂到错误的父节点上。

## 后果

- 好：合法输入 100% 解析；非法输入 100% 拒绝，可预测；
- 坏：`version > 00` 时后面追加的字段我们看不懂，只能丢弃（规范允许）。
