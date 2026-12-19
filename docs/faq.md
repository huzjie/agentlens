# FAQ

## 为什么不直接用 opentelemetry-sdk？还要自己写 Span 模型？

AgentLens 不是采集探针，它是**验收与核算工具**：要能对「别人上报的 span」打分、
要能把一份 JSON 文件里的 span 直接算成本，而不要求你先把 SDK 跑起来。
`agentlens.contract.Span` 是**规范字段的 1:1 映射**，用途是对照与教学；
真实项目里当然还是用官方 SDK 采集，再把数据喂进来。

## 为什么 `doctor` 有 74 项？会不会太多？

74 项按层分组（contract 9 / store 8 / semconv 9 / collector 8 / analytics 12 /
mcp 8 / export 8 / http 6 / sdk 6），每项都是一个「可独立验证的行为断言」。
它们不是测试的替代品——单测 276 条是细粒度的，doctor 是「装好了没」的冒烟清单。

## `grade` 的等级怎么用？

A ≥ 95 / B ≥ 80 / C ≥ 60 / D < 60。实践里：

- **A**：可以直接接任何后端（Redis 的字段命名、Grafana 的阈值都能对上）；
- **B**：能用，缺的是 Recommended（建议补 `response.id`、`conversation.id` 等便于串联的字段）；
- **C**：缺了 Required 之外的「命名/ Kind」这类规范性问题，或者缺了 1 个 Non-critical 必填；
- **D**：缺了 Required，埋点本身不成立。

`configs/*.json` 的 `grade_threshold` 决定「低于多少算不合规」，
`strict` 预设要求 A，`ci-smoke` 只要求 C。

## 成本为什么有时是 `None` / 0？

- 模型不在价目表里 → `compute_cost` 返回 `None` 并在 note 里写「未知模型」。
- span 不是模型操作（`invoke_agent` / `execute_tool`）→ 不计成本。
- 没有 `usage.*` 属性 → 记 note「无 token 用量属性」。

## `cache_read` 是不是要额外加进 input？

**不是**。它是 input 的子集（见 `docs/cost.md`）。如果你直接抄 Anthropic 的
`cache_read_input_tokens` 且 `input_tokens` 不含缓存，要传 `input_includes_cache=False`。

## 为什么孤儿 span 不挂到根上？

因为「挂上去」会把断链伪装成正常链路，评分就永远发现不了埋点 id 写错的问题（ADR-0007）。
`build_hierarchy` 保留孤儿为独立子树，`trace.root` 只认真正的根。

## Windows 上收到 413 之后连接就断了？

`OtlpHttpServer._read_body` 在判定超限**之前**就把 body 读完了（哪怕超限），
否则客户端写一半被 RST，Python 侧报 `WinError 10053`（ADR-0008）。

## 看板会不会被 XSS？

所有拼进 HTML 的值都过 `html.escape`；`trace_id` 只接受 `^[0-9a-f]{32}$` 的入参，
其它一律 400。这两条都有单测与 doctor 项。

## 能不能不装包直接跑？

可以：仓库根目录 `python -m agentlens ...`，或直接 `python examples/xx.py`
（示例脚本自带 `sys.path` 垫片）。

## 数据存在哪？

默认 `~/.agentlens/agentlens.db`（SQLite），`AGENTLENS_DB` 可覆盖。
删库不影响代码，下次 `demo` 会重建。
