# ADR-0001：把契约层做成零依赖的独立层

- 状态：已采纳
- 日期：2026-12-18

## 背景

AgentLens 要能吃「任何来源的 span」：OTLP 上报、JSONL 文件、SDK 现造、语料里的样本。
如果 `Span` 模型依赖 semconv（规范版本）或者依赖采集端，那么：

1. 换一版语义约定就得改数据模型；
2. 想只做「内存里算一下成本」也得先把整个采集栈装起来。

## 决策

`agentlens/contract/` 只依赖标准库，放三样东西：`Span` / `Trace` 数据模型、
W3C traceparent 解析、canonical JSON。它**不 import** semconv / collector / store / analytics。

`tools/check_layers.py` 把 contract 编成 0 层：任何其它层都可以依赖它，但它不能依赖任何人。

## 后果

- 好：语料门禁可以直接拿 `corpora/*.json` 造 Span 灌进评分函数，整条链路不启动服务；
- 好：`examples/01` 这种「只想验证 traceparent 解析」的脚本不需要装任何东西；
- 坏：`Span` 不能带「规范里的建议名字」这类派生信息——那属于 semconv 的职责，需要两次调用才能拿到。
