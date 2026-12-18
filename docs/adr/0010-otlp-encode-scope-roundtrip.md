# ADR-0010：encode_payload 的 scope 缺省用 span 自己的

- 状态：已采纳
- 日期：2026-12-18

## 背景

`decode_payload` 会把 `scopeSpans[].scope.name` 存到 `span.scope`。
而 `encode_payload(spans)` 早期默认 `scope="agentlens"`，于是
「decode → encode → decode」之后 scope 全变成了 `agentlens`，
doctor 的 `encode_then_decode_preserves_span` 报 `scope 'test' != 'agentlens'`。

## 决策

`encode_payload(..., scope: str = "")`：**空串时取 span 自带的 scope**，
span 也没有才回退到 `"agentlens"`；显式传入则覆盖。

## 后果

- 好：导入导出往返无损（scope / resource 都保住）；
- 坏：调用方如果期望「统一 scope」，需要显式传 `scope="xxx"`。
