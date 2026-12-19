# CLI：17 个子命令

```
python -m agentlens <command> [options]
```

| 子命令 | 作用 | 常用参数 |
| --- | --- | --- |
| `ingest` | 导入 JSONL / OTLP JSON 到库 | `files...`, `--db`, `--prices` |
| `spans` | 列出 span | `--limit`, `--db` |
| `traces` | 列出 trace | `--db` |
| `tree` | 打印一条 trace 的树状图 | `--trace <id>` |
| `grade` | 语义约定符合性评分 | `--trace`, `--json` |
| `cost` | 成本汇总 | `--prices`, `--json` |
| `latency` | 延迟分位 | `--db` |
| `anomalies` | 异常清单 | `--retry-threshold` |
| `attribute` | 瓶颈归因 | `--top` |
| `report` | 生成 Markdown 报告卡 | `--trace` |
| `card` | `report` 的别名 | |
| `baseline` | 学基线 / 用基线打分 | `--learn`, `--score` |
| `serve` | 起 OTLP 接收端（可同时起看板） | `--port`, `--viewer` |
| `view` | 起看板 | `--port` |
| `doctor` | 自检套件（74 项） | `--only <group>` |
| `demo` | 写入一条富示例 trace | `--db` |
| `ledger` | 成本审计账本（21 个子命令，见 `docs/ledger.md`） | `ledger <子命令> ...` |
| `version` | 版本 | |

## 环境变量

- `AGENTLENS_DB` — 覆盖默认库路径（`~/.agentlens/agentlens.db`）。
- 输出统一 UTF-8（`main()` 里对 stdout 做了 reconfigure，Windows 控制台不会乱码）。

## 一个最短工作流

```bash
export AGENTLENS_DB=/tmp/lens.db
python -m agentlens demo                 # 写入示例
python -m agentlens tree                 # 看树
python -m agentlens grade                # 评分
python -m agentlens cost                 # 成本
python -m agentlens anomalies            # 异常
python -m agentlens attribute            # 归因
python -m agentlens report               # 报告卡（Markdown）
```

## 表格对齐

终端里中文占 2 列。`_format_table` 用 `unicodedata.east_asian_width` 算显示宽度再补空格，
否则 `chat gpt-4o` 与 `聊天` 这种混排会把列挤歪。
