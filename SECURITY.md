# 安全说明

## 报告漏洞

请通过仓库的 Security Advisories 私下报告，不要直接开公开 issue。
请在报告里写清：版本、复现步骤、影响面（数据泄露 / 拒绝服务 / 注入）。

## 安全边界（本工具做什么、不做什么）

AgentLens 是一个**本机的分析与验收工具**：

- 默认只监听 `127.0.0.1`；对外暴露前请放在 nginx/网关后面，并自行加认证。
- 看板**不提供任何写接口**；写入入口只有 OTLP 接收端（`/v1/traces`）。
- 看板的 `trace_id` 入参严格匹配 `^[0-9a-f]{32}$`，其它一律 400（防注入与路径穿越）。
- 拼进 HTML 的所有值都经过 `html.escape`（防 XSS）。

## 内容型属性

`gen_ai.input.messages` / `output.messages` / `system_instructions` /
`tool.call.arguments` / `tool.call.result` 属于内容型属性（Opt-In）：

- 默认策略是 `drop`，即导出前丢掉；
- `hash` 策略保留 sha256 指纹（可判重但不可还原原文）；
- `allow` 仅限开发机，**不要在生产环境使用**。

## 已知风险与缓解

| 风险 | 缓解 |
| --- | --- |
| 超大 body 打满内存 | `MAX_BODY`（默认 8MB），超限先读完 body 再回 413（见 ADR-0008） |
| trace_id 注入 | 正则白名单 + 400 |
| prompt 原文泄露到后端 | `ContentScrubber`，默认 drop |
| HTTP 请求头里的 traceparent 伪造 | `extract` 只解析不信任；`flags` 位只认低 1 位 |
| 本地库文件被读 | 库里不存 prompt（默认 drop）；文件权限由部署方控制 |

## 依赖

运行期**零第三方依赖**（`tools/check_deps.py` 门禁）。
因此供应链攻击面仅限于 Python 标准库本身。
