# 文档索引

| 文档 | 内容 |
| --- | --- |
| `architecture.md` | 六层模型、依赖方向、门禁怎么卡 |
| `semconv.md` | `gen_ai.*` 键表、10 个操作、评分口径、迁移对照 |
| `cost.md` | 成本三口径、价目表覆盖、常见误算 |
| `ledger.md` | 成本审计账本：哈希链 / 锁文件 / 对账 / 21 个子命令 / 可复用思路 |
| `mcp.md` | SEP-414 `_meta` 透传、stdio 观察桥、服务端 recorder |
| `cli.md` | 17 个子命令与环境变量 |
| `deploy.md` | 容器 / systemd / k8s / nginx |
| `faq.md` | 常见问题 |
| `adr/` | 19 篇决策记录（0001–0019） |
| `audit.md` | 仓库规模与质量面（自动生成） |

## 怎么读

1. 先读根目录 `README.md` 的「30 秒上手」与「今天可复用的一段干货」；
2. 想改埋点 → `semconv.md` + `cost.md`；
3. 想接 MCP → `mcp.md`；
4. 想搞懂为什么这么设计 → `adr/`。

## 关键约定（一页纸）

- 时间：纳秒整数（`int`），对外 JSON 是字符串（uint64）。
- id：trace 32 位小写 hex，span 16 位小写 hex，全零非法。
- 键名：只用 `agentlens.semconv.attributes.A` 里的常量，不写字符串字面量。
- 构造 Span：**只用关键字参数**。
- 内容属性：默认 `drop`，要留指纹用 `hash`，`allow` 只在开发机。
- 未知模型：成本返回 `None`，不是 `0`。
- 孤儿 span：不挂根。
