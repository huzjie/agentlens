# AgentLens

**把 AI Agent 的链路（trace）变成可读、可算、可评分、可归因的一张图。**

AgentLens 是 OpenTelemetry **GenAI 语义约定**（`gen_ai.*`）的轻量工具链：接收 OTLP JSON，
落进 SQLite，算出 token 成本、延迟分位、异常与瓶颈归因，再按规范给每条 span 打分
（A/B/C/D）。纯标准库，零第三方依赖，`python -m agentlens doctor` 自检 74 项全绿。

> 为什么做它：2026-11 起，OTel GenAI 语义约定从主仓迁到 `semantic-conventions-genai`
> 独立仓库（v0.1.0 于 2026-11-21 发布），`gen_ai.system` 改名 `gen_ai.provider.name`、
> `cache_creation.input_tokens` 改名 `cache_write.input_tokens`，MCP 2026-07-28 也加入了
> SEP-414（traceparent 走 `params._meta`）。**规范还在 Development，埋错的方式却已经稳定**：
> 漏 `operation.name`、用弃用键、Kind 填错、把 prompt 原文直接打进属性。
> AgentLens 干的就是「按规范验收 + 把账算清」。

## 30 秒上手

```bash
git clone https://github.com/huzjie/agentlens && cd agentlens
python -m agentlens doctor            # 自检（74 项）
python -m agentlens demo              # 写入一条富示例 trace
python -m agentlens tree              # 看树
python -m agentlens grade             # 符合性评分
python -m agentlens cost              # 成本汇总
python -m agentlens anomalies         # 异常
python -m agentlens attribute         # 瓶颈归因
python -m agentlens report            # Markdown 报告卡
```

`demo` / `grade` / `cost` 都读写同一个 SQLite（默认 `~/.agentlens/agentlens.db`，可用
`AGENTLENS_DB` 覆盖）。**不装任何依赖，不需要 docker，也不需要起服务。**

## 它解决的四件事

| 场景 | 痛点 | AgentLens 的做法 |
| --- | --- | --- |
| 符合性验收 | 埋点「看起来有数据」，但不符合规范，换后端就崩 | 逐 span 打分：缺 Required 扣 25、缺 Recommended 扣 8、名/ Kind / 弃用键各扣分，给 A/B/C/D 与「最该先修的 3 条」 |
| 成本核算 | 缓存 token 被重复算、reasoning 被加两遍、未知模型按 0 算 | 三种口径写死在代码里：cache 是 input 子集、reasoning 是 output 子集、未知模型返回 `None` 而不是 `0` |
| 故障定位 | 一条 trace 200 个 span，不知道谁慢 | self time（只减**直接**子 span，否则算出负数）+ 瓶颈归因 + 异常检测（重试风暴 / 无进展循环） |
| 敏感内容 | prompt 原文被打进了 span 属性 | `ContentScrubber` 三策略：drop / hash / allow，内容键可被审计出「泄露了多少条」 |

## 核心能力

1. **契约层（`agentlens.contract`）** — 最小的 Span 模型 + W3C traceparent 解析/格式化 + canonical JSON。
2. **语义约定（`agentlens.semconv`）** — `gen_ai.*` 键表集中一处；按操作查 Required/Recommended；打分与修复建议。
3. **采集（`agentlens.collector`）** — OTLP JSON 解码（兼容扁平数组 / 旧 `instrumentationLibrarySpans`）、
   内建 OTLP/HTTP 接收端（`/v1/traces`）、JSONL 读写。
4. **存储（`agentlens.store`）** — SQLite，两版 schema 迁移、按内容 digest 幂等去重、trace 聚合。
5. **分析（`agentlens.analytics`）** — 成本、延迟分位、基线学习、异常、瓶颈归因、报告卡。
6. **MCP（`agentlens.mcp`）** — SEP-414 `_meta` 注入/抽取 + stdio 观察桥（转发不改语义）。
7. **出口（`agentlens.exporters`）** — OTLP / JSONL 导出、内容脱敏、报告卡。
8. **HTTP 看板（`agentlens.http`）** — 索引页 + trace 页 + `/api/*`，trace_id 正则白名单防注入。
9. **SDK（`agentlens.sdk`）** — `Tracer`（contextvars 上下文），四种便捷 span 构造器。
10. **自检（`agentlens.evals`）** — 74 项 doctor 注册表，`python -m agentlens doctor`。

## 今天可复用的一段干货（**直接拿去改**）

**怎么在 MCP 调用里把链路接上、又不把 prompt 泄出去**——四步，20 行：

```python
from agentlens.contract import TraceContext
from agentlens.mcp.propagate import inject, extract          # SEP-414: params._meta
from agentlens.exporters.scrubber import scrub_spans         # 内容脱敏
from agentlens.semconv.attributes import A                   # 键名集中一处

# 1) 出站：把当前上下文写进 JSON-RPC 的 params._meta（键名不加 DNS 前缀）
msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
       "params": {"name": "search_docs", "arguments": {"q": "otel"}}}
ctx = TraceContext(trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
                   span_id="00f067aa0ba902b7", flags=1)
msg = inject(msg, ctx)                    # -> msg["params"]["_meta"]["traceparent"]

# 2) 入站：从 _meta 取回上下文，把父 span 接上（取不到就开新 trace，不猜）
incoming = extract(msg)

# 3) 出口前：内容型属性（input.messages / system_instructions / tool.arguments…）过一遍脱敏
spans = scrub_spans(spans, policy="hash")   # drop=丢、hash=留指纹、allow=放行

# 4) 键名只用常量，不写字符串字面量 —— 规范改名时只改 attributes.py 一处
attrs = {A.OPERATION_NAME: "execute_tool", A.TOOL_NAME: "search_docs"}
```

**四个坑，按踩到的频率排**（都写在 `docs/adr/`，可复现）：

- `version=00` 的 traceparent 必须**恰好 4 段**，多一段就是非法值——但 `version>00` 允许追加字段，
  别用同一个 `len(parts)==4` 一刀切（`docs/adr/0003`）。
- 缓存 token 是 `input_tokens` 的**子集**，不是「额外的输入」；直抄厂商字段会让总输入被低估（`docs/adr/0005`）。
- 孤儿 span（父 id 指向不存在）**不要**挂到根上——挂了会把「断链」伪装成「正常」，评分就永远发现不了（`docs/adr/0007`）。
- HTTP 返回 413 之前**必须先把 body 读完**，否则 Windows 上会 `WinError 10053` 连接被重置（`docs/adr/0008`）。

## 验证结果（当前仓库实测）

- 单元测试：**189 条全过**（`python -m unittest discover -s tests -q`）
- doctor 自检：**74/74**（`python -m agentlens doctor`）
- 门禁：依赖（零第三方）/ 分层 / 预设 / Schema / 语料（40 条反例）/ 文档口径 —— 全过
- 可跑示例：**16 个**（`examples/`，含 2 个起服务/起进程的 `_selftest`，跑完即退）
- 配置预设：**8 份**（`configs/*.json`，覆盖 drop/hash/allow 三种内容策略）
- 语料反例：**40 条**（`corpora/*.json`）
- ADR：**12 篇**（`docs/adr/`，只写这次真踩过的决策）

当前仓库（自动生成，见 `docs/audit.md`）：

| 指标 | 数值 |
| --- | --- |
| 文件总数 | 146 |
| Python 模块 | 53 个（另有 16 个示例脚本、5 个单测模块） |
| Python 代码行 | 约 8800 |
| 文档 (.md) | 25 篇 |
| JSON Schema | 4 |
| 门禁/运维脚本 | 7 |

```bash
python scripts/verify_all.py --fast   # 门禁 + doctor + 单测
python scripts/verify_all.py          # 再加 16 个示例
python tools/healthcheck.py           # 部署后体检（5 项探针）
python tools/audit_report.py --write  # 重新生成 docs/audit.md
```

## 项目结构

```
agentlens/            # 包本体（54 个模块，纯标准库）
  contract/           # 0 层：Span 模型、traceparent、canonical JSON
  semconv/            # 1 层：gen_ai.* 键表、Required/Recommended、评分
  collector/          # 2 层：OTLP 解码、OTLP/HTTP 接收端、JSONL
  store/              # 2 层：SQLite 仓储、schema 迁移
  analytics/          # 3 层：成本、延迟、基线、异常、归因、报告卡
  mcp/                # 4 层：SEP-414 透传、stdio 观察桥
  exporters/          # 4 层：OTLP/JSONL 导出、内容脱敏
  http/               # 4 层：看板服务
  sdk/                # 4 层：Tracer
  evals/              # 旁路：doctor 注册表（74 项）
  cli.py  presets.py  demo.py
configs/              # 8 份预设 + 合同价目表
corpora/              # 40 条埋点反例
schemas/              # 4 个 JSON Schema
examples/             # 16 个可跑示例
docs/                 # 架构、使用、FAQ、ADR
tools/                # 7 个门禁/体检/审计脚本
scripts/ verify_all.py
deploy/               # docker / compose / k8s / systemd / nginx
.github/workflows/    # ci / nightly / release
```

## 文档索引

- `docs/architecture.md` — 六层模型与依赖方向（门禁怎么卡的）
- `docs/semconv.md` — `gen_ai.*` 键与操作表、评分口径、迁移对照
- `docs/cost.md` — 成本三口径与价目表覆盖
- `docs/mcp.md` — SEP-414 透传与 stdio 桥
- `docs/cli.md` — 16 个子命令
- `docs/deploy.md` — 部署（容器 / systemd / nginx）
- `docs/faq.md` — 常见问题
- `docs/adr/` — 12 篇决策记录（踩坑即记录）
- `CHANGELOG.md` / `SECURITY.md` / `CONTRIBUTING.md`

## 许可

MIT —— 见 `LICENSE`。
