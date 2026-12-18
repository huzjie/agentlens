# ADR-0002：Span 的 kind / status_code 允许缺省，并在 post_init 归一化

- 状态：已采纳
- 日期：2026-12-18

## 背景

`Span` 有 13 个字段（trace_id / span_id / parent_span_id / name / kind / start_ns /
end_ns / status_code / status_message / attributes / events / resource / scope）。
按位置构造时，**第 8 个 `status_code` 最容易被漏掉**，后面的 `status_message` 就会收到
一个 dict，错误在很远的地方才炸出来（我们真实踩过：`status_message` 变成了 `{'gen_ai...'}`）。

## 决策

- `kind` 与 `status_code` 的类型声明为 `Optional`，`__post_init__` 里归一化：
  `None` → 默认值（`SpanKind.INTERNAL` / `StatusCode.UNSET`）；
- 同时允许传字符串（`"client"` / `"error"`），在 `__post_init__` 里转成枚举；
- 单测与示例**一律用关键字参数**构造 Span（`Span(trace_id=..., span_id=..., ...)`）；
- 语料文件里的 span 用「name/kind/attributes」三段式，由 `tools/check_corpus.py` 负责装配。

## 后果

- 好：脏数据（少字段、字符串枚举）不会在构造期就抛异常，评分阶段才暴露问题——符合
  「先让数据能进来，再在评分里挑毛病」的总体策略；
- 坏：位置参数的误用不再立刻报错，依赖 lint/评审去约束。已在 CONTRIBUTING 写明「禁止位置构造」。
