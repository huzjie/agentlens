# 架构：六层模型与依赖方向

AgentLens 的模块依赖是**单向**的：数字小的层可以被数字大的层引用，反过来不行。
这条规则不是写在文档里靠自觉，而是 `tools/check_layers.py` 用 AST 扫出来的（扫到 0 条 import 直接 FAIL）。

```
 0  contract        纯数据模型 / traceparent / canonical JSON
 1  semconv         gen_ai.* 键表 / Required-Recommended / 符合性评分
 2  collector        OTLP 解码 / OTLP·HTTP 接收端 / JSONL 读写
 2  store            SQLite 仓储 / schema 迁移 / 幂等去重
 3  analytics        成本 / 延迟 / 基线 / 异常 / 瓶颈归因 / 报告卡
 4  mcp / exporters / http / sdk    外部接口：桥、出口、看板、SDK
 5  cli / presets / demo            顶层编排
 -- evals            旁路：doctor 注册表（生产代码不得引用）
```

## 为什么这么切

- **contract 不能依赖任何东西**。一旦它 import 了 semconv，循环依赖就开始了，而且 `Span`
  这个基础类型会被「规范版本」污染——换一个 semconv 版本就得改数据模型。
- **semconv 只依赖 contract**。它是一张「键表 + 规则表 + 打分函数」，应该能脱离采集端单独跑
  （语料门禁 `tools/check_corpus.py` 就是这么干的：直接拿 corpora 的 span 灌进 `grade_span`）。
- **collector 与 store 并列在第 2 层**。采集只管「把线上格式变成 Span」，存储只管「把 Span 落库」，
  两者互不引用——这点很关键：`collector` 不 import `store`，所以可以只解码不落库（内存分析）；
  反过来 `store` 也不 import `collector`，所以可以拿任意来源的 Span 落库（比如 JSONL 导入）。
- **analytics 在第 3 层**，可以读 Span 和库，但绝不能主动去「发起采集」——分析不应该有副作用。
- **第 4 层是「外面」**：mcp（对外协议桥）、exporters（对外格式）、http（对外服务）、sdk（对外 API）。
  它们可以依赖下面所有层，但彼此之间**不互相依赖**（比如 http 不 import sdk）。
- **第 5 层是编排**：cli / presets / demo，是唯一被允许「什么都调」的地方。
- **evals 是旁路**。doctor 的注册表需要 import 所有层来做断言；如果让它进分层，就会形成
  「低层 → evals → 低层」的环，所以把它放在 9 层且**禁止生产代码引用**（只有 cli 跑 doctor 时例外）。

## 门禁怎么卡的

`tools/check_layers.py` 做三件事：

1. 解析 `agentlens/**/*.py` 的 `ast.ImportFrom`，把模块路径映射到层号；
2. 如果 `目标层号 > 当前层号`（越级）且不在 `ALLOWED_EXCEPTIONS` 里 → 记一条错误；
3. 生产代码引用 `evals` → 记一条错误（除 cli）；
4. 如果总共扫到的内部 import 少于 20 条 → 直接 FAIL（防止 AST 解析失效导致「什么都没扫到却报通过」）。

这个「扫到 0 条就 FAIL」的保险是踩坑后加的：早期版本有次因为模块全成了相对导入，
门禁一条都没扫到，静默通过了。

## 数据流

```
OTLP JSON ──▶ collector.otlp.decode ──▶ store.repo.insert（按 digest 去重）
                                              │
agentlens demo / SDK Tracer ──▶ Span ─────────┤
                                              ▼
              analytics.cost / latency / anomalies / attribution
                                              │
                          semconv.conformance.grade_span
                                              ▼
                    cli 输出 / report 卡片 / http 看板 / JSONL·OTLP 导出
```

## 目录约定

| 目录 | 内容 | 门禁 |
| --- | --- | --- |
| `agentlens/` | 包本体，54 个模块 | 依赖、分层 |
| `configs/` | 8 份预设 + 合同价目表 | `tools/check_presets.py` |
| `corpora/` | 40 条埋点反例 | `tools/check_corpus.py` |
| `schemas/` | 4 个 JSON Schema | `tools/check_schema.py` |
| `examples/` | 16 个可跑示例 | `scripts/verify_all.py`（非 fast） |
| `tools/` | 门禁、体检、审计 | 自身就是被 CI 跑的 |
| `deploy/` | 容器 / systemd / nginx | 人工审阅 |
