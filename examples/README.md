# examples/ —— 16 个可跑示例

所有示例都 `python examples/xx_yyy.py` 直接跑（仓库根目录），只依赖标准库。
需要起服务的示例都用 `_selftest.py` 形式：起服务 → 自检 → 立刻关闭，不会占端口。

| 文件 | 演示什么 | 关键概念 |
| --- | --- | --- |
| 01_traceparent_roundtrip.py | traceparent 生成与解析 | W3C 版本位、`00` 必须恰好 4 段 |
| 02_encode_decode_otlp.py | OTLP JSON 编解码 | camelCase 键、纳秒是字符串 |
| 03_grade_spans.py | 符合性评分 | A/B/C/D 等级、最差 span |
| 04_cost_by_model.py | 成本计算 | 缓存是 input 子集、未知模型返回 None |
| 05_latency_self_time.py | 延迟分位与 self time | 最近秩分位、只减直接子 span |
| 06_anomalies.py | 异常检测 | 重试风暴、无进展循环、工具错误聚类 |
| 07_attribution.py | 瓶颈归因 | 最贵操作、最慢操作、未知模型 |
| 08_report_card.py | 报告卡 | Markdown 卡片可直接贴工单 |
| 09_store_and_cli.py | SQLite 存储与时序 | 迁移、幂等去重、trace 聚合 |
| 10_baseline_score.py | 学基线与打分 | p50/p95/alert_at、偏离告警 |
| 11_scrubber.py | 内容脱敏 | drop/hash/allow 三策略 |
| 12_jsonl_export_import.py | JSONL 导入导出 | 往返无损、坏行跳过 |
| 13_mcp_propagate.py | MCP `_meta` 透传 | SEP-414、params._meta |
| 14_mcp_bridge_selftest.py | MCP stdio 桥（起进程自检） | 双向观测、子进程收尾 |
| 15_http_viewer_selftest.py | 看板 HTTP 服务（起服务自检） | 路由、trace_id 校验、XSS 转义 |
| 16_sdk_tracer.py | SDK Tracer 上下文管理 | contextvars、span 栈 |
