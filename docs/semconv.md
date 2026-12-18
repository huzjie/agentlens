# 语义约定：键、操作、评分

依据：`open-telemetry/semantic-conventions-genai`（2026-06 从主仓迁出，v0.1.0 于 2026-11-21 发布）。
规范仍是 **Development** 状态，名字会变——所以 AgentLens 把键名集中在一个类里（`semconv/attributes.py` 的 `A`），
改规范只改一处。

## 操作名（`gen_ai.operation.name`）

10 个操作，按「谁在动」分三类：

| 操作 | 建议 span 名 | 建议 Kind | Required 属性 |
| --- | --- | --- | --- |
| `invoke_agent` | `invoke_agent {agent.name}` | internal | operation.name, agent.name |
| `create_agent` | `create_agent {agent.name}` | client | operation.name, agent.name |
| `invoke_workflow` | `invoke_workflow {workflow.name}` | internal | operation.name |
| `chat` | `chat {request.model}` | client | operation.name, provider.name, request.model |
| `text_completion` | `text_completion {request.model}` | client | operation.name, provider.name, request.model |
| `generate_content` | `generate_content {request.model}` | client | operation.name, provider.name, request.model |
| `embeddings` | `embeddings {request.model}` | client | operation.name, provider.name, request.model |
| `retrieval` | `retrieval {data_source.id}` | internal | operation.name |
| `execute_tool` | `execute_tool {tool.name}` | internal | operation.name, tool.name |
| `plan` | `plan {agent.name}` | internal | operation.name |

`invoke_agent` 与 `plan` 的 Recommended 里带 `agent.id / conversation.id / agent.version`，
`chat` 的 Recommended 里有 `response.model / usage.input_tokens / usage.output_tokens /
response.finish_reasons / response.id / conversation.id`。

> 兜底：**未知操作**只要求 `gen_ai.operation.name`，不会误杀自定义步骤。

## 三个容易记错的键

| 旧键（已弃用） | 新键（v0.1.0） |
| --- | --- |
| `gen_ai.system` | `gen_ai.provider.name` |
| `gen_ai.usage.cache_creation.input_tokens` | `gen_ai.usage.cache_write.input_tokens` |

AgentLens 的 `usage_of()` **两个都认**（兼容存量数据），但符合性评分会把旧键记为
`deprecated-key`（扣 3 分）并给出迁移提示。

## 评分口径（100 分制）

| 扣分项 | 权重 |
| --- | --- |
| 缺一个 Required 属性 | 25 |
| 缺一个 Recommended 属性 | 8 |
| span 名不符合 SHOULD（`chat gpt-4o` vs `POST /v1/chat`） | 6 |
| Kind 不符 | 4 |
| 用了已弃用键 | 3 |

等级：**A ≥ 95 / B ≥ 80 / C ≥ 60 / D < 60**。
一条 trace 的等级是**加权平均**（根 span 权重 3，其余 1）——根决定整条链能不能被正确归属。

`grade_spans()` 返回：`total / average / grade / by_grade / by_operation / findings / worst`，
其中 `worst` 取分数最低的 3 条（给修复顺序用）。

## 内容型属性（Opt-In）

这 5 个键**默认不采集**，采集了也不算违规，但属于「可能泄露 prompt」的内容位：

`gen_ai.input.messages`、`gen_ai.output.messages`、`gen_ai.system_instructions`、
`gen_ai.tool.call.arguments`、`gen_ai.tool.call.result`

对应到出口侧：`ContentScrubber`（policy = drop / hash / allow）。

## 指标名（v0.1.0 的新命名，供告警规则对照）

```
gen_ai.client.inference.duration
gen_ai.client.inference.usage.input_tokens
gen_ai.client.inference.usage.output_tokens
gen_ai.client.inference.usage.cache_read.input_tokens
gen_ai.client.inference.usage.cache_write.input_tokens
gen_ai.client.inference.usage.reasoning.output_tokens
gen_ai.client.operation.duration
gen_ai.client.token.usage
gen_ai.invoke_agent.duration
gen_ai.execute_tool.duration
mcp.tool.call.duration
mcp.session.duration
```
