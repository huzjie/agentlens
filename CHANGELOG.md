# 更新日志

格式参照 Keep a Changelog，版本号用语义化版本。

## 1.1.0 — 2026-12-19

成本审计账本（`agentlens ledger`）：把「算出来的成本」变成「能验的账」。
新增 22 个模块、21 个子命令、17 项账本自检、10 个示例、87 条单测、7 篇 ADR。

### 新增

- **账本层 `agentlens/ledger/`**（22 模块，只依赖 contract）：
  `nano`（Decimal 金额）、`textnorm`（模型名归一）、`pricing`（价目表三级匹配）、
  `usage`（5 个 token 字段 + 口径）、`spanline`（span → 账目行）、
  `hashchain`（sha256 链）、`ledger`（周期归档 JSONL，只增不改）、
  `lockfile`（周期锁 + rules_digest）、`reconcile`（四类差异 + 双容差）、
  `audit`（R-* 规则 + 钱包上限）、`trend`（按日 / 补缺口 / 环比）、
  `valuation`（无 token 三档区间，不入账）、`export`（CSV/FOCUS/JSON）、
  `report`（Markdown 四节）、`guard`（CI 门禁 exit 2/3/4）、`ledgerquery`（周期矩阵）、
  `cache`（缓存 ROI / 盈亏平衡）、`normalize`（单价单位归一 / 去重合并）、
  `flow`（一站式）、`checks`（17 项自检）、`cli`（21 子命令）。
- **CLI**：`agentlens ledger <子命令>`（`prices / summary / cost / close / verify /
  list / totals / lock / verify-lock / diff / reconcile / trend / audit / value /
  export / report / matrix / gate / cache / normalize / flow`）。
- **夹具**：`data/ledger/demo_spans.json`（8 条 span，含未知模型与工具调用）。
- **文档**：`docs/ledger.md`（可复用思路 + 示例块由 `readme_gen` 真算生成）。
- **ADR**：0013 金额用 Decimal 序列化成字符串 / 0014 模型名归一 + 三级匹配 /
  0015 哈希链账本 / 0016 周期锁 + rules_digest / 0017 对账双容差 /
  0018 估值只出区间 + 单位换算的坑 / 0019 ledger 分层与 CLI flag 分仓。
- **门禁**：`tools/check_ledger_doc.py`（账本文档一致性）、`check_layers` 加 ledger 层号。
- **预设**：`configs/ledger/` 6 份（default / monthly-cap / ci-gate / contract-prices /
  prepaid-po / dry-run）+ 合同价目示例。

### 修复（写账本时真实踩到）

- `ledger` 估值单位写成 `k-token/ms`（0.05 = 50,000 token/s），2 秒调用估成 $1.0
  （真实 $0.001）→ 改为 `SPEED_TPS`（token/s），错误写法留在 ADR-0018 当反面教材。
- `export_json` 摊平 `cost_usd` 列后 `normalize` 读不到 `cost` → 汇总全 0；
  改成保持 entry 原形状（`usage` 嵌套、`cost` 字段）。
- argparse 的 `--json` 写在子命令后面报 unrecognized → 全局 flag 用 `parents=[common]`
  给每个子 parser 复制一份。

### 已知限制（1.1.0）

- 哈希链只解决「事后改不动」，不解决「谁能写」；要签名另挂（`SECURITY.md`）。
- 单测总数 276（189 + 87），doctor 74 项不变，账本自检 17 项单独跑。

## 1.0.0 — 2026-12-18

首个版本。围绕 OpenTelemetry GenAI 语义约定（`semantic-conventions-genai` v0.1.0）做
**符合性验收 + 成本核算 + 归因** 的零依赖工具链。

### 新增

- **契约层**：`Span` / `Trace` 模型、`build_hierarchy`、W3C traceparent 解析与格式化、
  canonical JSON（`contract_hashing`）。
- **语义约定**：`A` 键表（`gen_ai.*` 与 `mcp.*`）、10 个操作的 Required/Recommended 规则、
  100 分制符合性评分（A/B/C/D）、修复建议（建议 span 名 / 建议 Kind）。
- **采集**：OTLP/HTTP JSON 解码（兼容扁平数组、旧 `instrumentationLibrarySpans`）、
  内建 `OtlpHttpServer`（`/v1/traces`、`/health`、去重计数）、JSONL 读写。
- **存储**：SQLite（两版 schema 迁移）、按 digest 幂等去重、trace 聚合、`imports` 历史表。
- **分析**：成本（缓存子集口径、未知模型 None、按模型分组）、延迟（最近秩分位、self time）、
  基线学习与偏离打分、异常（重试风暴 / 无进展循环 / 工具错误聚类 / 慢 span）、
  瓶颈归因、Markdown 报告卡。
- **MCP**：SEP-414 `params._meta` 注入/抽取/剥离、stdio 观察桥、服务端 `McpOtelRecorder`。
- **出口**：OTLP / JSONL 导出、`ContentScrubber`（drop/hash/allow）。
- **HTTP 看板**：索引页、trace 瀑布图、`/api/summary`、`/api/traces`、`/api/trace/<id>`。
- **SDK**：`Tracer`（contextvars 上下文）、`agent / chat / tool` 便捷构造器。
- **自检**：74 项 doctor 注册表（9 组）。
- **CLI**：16 个子命令。
- **工程面**：8 份预设、40 条埋点反例语料、4 个 JSON Schema、16 个可跑示例、12 篇 ADR、
  7 个门禁/体检/审计脚本、`scripts/verify_all.py`、3 套 CI workflow、docker/compose/k8s/helm/systemd/nginx。

### 已知限制

- 指标（metrics）只记录了 v0.1.0 的名字表，未实现指标的计算与导出。
- 语义约定仍在 Development 状态，键名可能随上游变化；改键只改 `semconv/attributes.py`。
- SQLite 单文件，不适合高并发写入；但因为是幂等写入，重试友好。
