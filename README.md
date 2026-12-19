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

**账本第一课：把「钱」从报告字段升级成账目记录**——45 行，四件事：

```python
from decimal import Decimal, ROUND_HALF_UP
from agentlens.ledger.pricing import PriceTable
from agentlens.ledger import hashchain, spanline, lockfile

# 1) 金额只用 Decimal，6 位小数，字符串出（JSON number 出到别的语言又变回 float）
tab = PriceTable.builtin()
price, how = tab.lookup("Anthropic/Claude-Sonnet-4@20250514")   # 归一后 exact 命中
cost, notes = price.unit_cost({"input": 12000, "output": 420,
                               "cache_read": 9000, "cache_write": 500})
amount = format(cost.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP), "f")

# 2) 哈希链：digest 排除自己再算；第 n 条 prev = 第 n-1 条 digest
rec = hashchain.build_record(0, entries, prev=hashchain.GENESIS)
hashchain.seal(rec)                       # rec["digest"] = sha256(canonical(rec - digest))
assert hashchain.verify_chain([rec])["ok"]  # 改一个字节就 False

# 3) 锁：锁周期 + 带规则指纹（换价目表旧锁即失效）
lock = lockfile.build_lock("2026-12", {"entries": 6, "total": amount},
                           ledger_head=rec["digest"],
                           rules_digest_value=lockfile.rules_digest(tab))

# 4) 未知模型不静默算 0：返回 None / rejected，带 reason 进报告
entry = spanline.entry_from_span(span, tab)
if not entry.ok:
    print("不入账：", entry.reason)       # 未知模型 'acme-xl-9'（价目表无此模型）
```

**四个坑，按踩到的频率排**（都写在 `docs/adr/`，可复现）：

- `version=00` 的 traceparent 必须**恰好 4 段**，多一段就是非法值——但 `version>00` 允许追加字段，
  别用同一个 `len(parts)==4` 一刀切（`docs/adr/0003`）。
- 缓存 token 是 `input_tokens` 的**子集**，不是「额外的输入」；直抄厂商字段会让总输入被低估（`docs/adr/0005`）。
- 孤儿 span（父 id 指向不存在）**不要**挂到根上——挂了会把「断链」伪装成「正常」，评分就永远发现不了（`docs/adr/0007`）。
- HTTP 返回 413 之前**必须先把 body 读完**，否则 Windows 上会 `WinError 10053` 连接被重置（`docs/adr/0008`）。
- **单位换算写错 1000 倍比写错 2 倍更难看出来**：估值最初写成 `0.05 k-token/ms` = 5 万 token/s，
  2 秒的调用估成 `$1.0`（真实 `$0.001`）。档位名直接写 `_TPS`，并在 docstring 里留反面教材（`docs/adr/0018`）。

---

## 成本审计账本（`agentlens ledger`）

2026-12-19 新增：`analytics.cost` 的「账本口径」版本 —— **把 AI 成本做成一本能验的账**。
22 个模块（`agentlens/ledger/`）、21 个子命令、17 项自检、7 篇 ADR、87 条单测。
只依赖 `contract` 层（零第三方），一台只有 JSONL 的机器也能验账本。

```bash
python -m agentlens ledger prices                    # 14 个内置模型价目
python -m agentlens ledger summary --spans data/ledger/demo_spans.json   # 一条 trace 拆解
python -m agentlens ledger close --spans ... --ledger ledger.jsonl --period 2026-12
python -m agentlens ledger verify --ledger ledger.jsonl      # 哈希链验账
python -m agentlens ledger reconcile --left ours.json --right invoices.json
python -m agentlens ledger lock --period 2026-12 --lock cost.lock.json
python -m agentlens ledger flow --spans ... --outdir out --period 2026-12   # 一站式
```

| 问题 | 做法 |
| --- | --- |
| 金额精度 | `Decimal`，6 位小数，字符串序列化（不用 float / JSON number） |
| 模型名对不上 | 归一（厂商前缀 / 日期 / `@`）→ 精确 / 基线 / 尾部通配三级匹配 |
| 能不能复验 | 哈希链：`digest` 排除自己再算，`prev` 串起来，改一个字节就 `verify` 失败 |
| 这期账用的是哪版价 | 锁文件带 `rules_digest`（价目表指纹），换价目旧锁失效 |
| 对得上吗 | 四类差异（matched/mismatch/missing_*）+ 双容差（1µ$ 或 0.5%）+ 一致率 |
| 有没有超 | `gate`：钱包上限 / 对账一致率 / 账本新鲜度 → 退出码 2/3/4 |

**三条铁律**（docs/ledger.md 有完整版）：

1. 未知模型返回 `None` 而不是 `0` —— 0 让报表「看起来完整」，实际漏算；
2. `cache_read` / `cache_write` 是 `input` 子集，`reasoning` 是 `output` 子集；
3. 估值（无 token span 的三档假设）只出区间，**永不入账**。

完整说明见 `docs/ledger.md`，决策记录 `docs/adr/0013`~`0019`。

## 验证结果（当前仓库实测）

- 单元测试：**276 条全过**（`python -m unittest discover -s tests -q`）
- doctor 自检：**74/74**（`python -m agentlens doctor`）
- 账本自检：**17/17**（`python -m agentlens.ledger.checks`）
- 门禁：依赖（零第三方）/ 分层 / 预设 / Schema / 语料（40 条反例）/ 文档口径 / 账本文档 —— 全过
- 可跑示例：**26 个**（`examples/`，含 2 个起服务/起进程的 `_selftest`，跑完即退）
- 配置预设：**8 份**（`configs/*.json`，覆盖 drop/hash/allow 三种内容策略）
- 语料反例：**40 条**（`corpora/*.json`）
- ADR：**19 篇**（`docs/adr/`，只写这次真踩过的决策）

当前仓库（自动生成，见 `docs/audit.md`）：

| 指标 | 数值 |
| --- | --- |
| 文件总数 | 207 |
| Python 模块 | 104 个（另有 26 个示例脚本、5 个单测模块） |
| Python 代码行 | 约 13700 |
| 文档 (.md) | 35 篇 |
| JSON Schema | 4 |
| 门禁/运维脚本 | 8 |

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
  ledger/             # 3 层：账本（哈希链 / 锁 / 对账 / 审计 / 导出 / 报告）12 模块
  mcp/                # 4 层：SEP-414 透传、stdio 观察桥
  exporters/          # 4 层：OTLP/JSONL 导出、内容脱敏
  http/               # 4 层：看板服务
  sdk/                # 4 层：Tracer
  evals/              # 旁路：doctor 注册表（74 项）
  cli.py  presets.py  demo.py
configs/              # 8 份预设 + 合同价目表 + configs/ledger/ 账本预设
corpora/              # 40 条埋点反例
schemas/              # 4 个 JSON Schema
examples/             # 26 个可跑示例
docs/                 # 架构、使用、FAQ、ADR（含 docs/ledger.md）
tools/                # 8 个门禁/体检/审计脚本（含 check_ledger_doc）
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
