# ADR-0009：去重键用内容 digest，不是 (trace_id, span_id)

- 状态：已采纳
- 日期：2026-12-18

## 背景

同一 span 可能被上报两次：第一次只有基础属性，第二次补上了 token 数（很多探针是
「先宣布开始，结束时补终点与用量」）。如果按 `(trace_id, span_id)` 做主键去重，
第二次上报会被静默丢弃——**补全的数据进不来**，成本就永远是 0。

## 决策

- 写入前对整条 span 做 `canonical_span_json` → sha256 → `digest`；
- `ux_spans_digest` 唯一索引保证同一 digest 只存一行（重复上报直接计入 `duplicate`）；
- 若 digest 变了但 `(trace_id, span_id)` 已有记录 → **UPDATE** 成新的那一条（仍是一行）；
- `insert_spans()` 返回 `(新增数, 重复数)`，`imports` 表记录来源与时间。

## 后果

- 好：补报会变成「更新」，不会出现同 id 两行；
- 好：重复上报幂等，可以放心让客户端重试；
- 坏：digest 对「属性顺序」敏感，所以写入前必须过一遍 canonical 序列化（`canonical_json` 已按 key 排序）。
