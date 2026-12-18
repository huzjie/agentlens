# 更新日志

格式参照 Keep a Changelog，版本号用语义化版本。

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
