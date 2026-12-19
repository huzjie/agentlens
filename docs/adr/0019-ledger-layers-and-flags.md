# ADR-0019：ledger 作为独立层（第 3 层，只依赖 contract）；CLI 用「子命令分仓」避免 flag 冲突

- 状态：已采纳
- 日期：2026-12-19
- 影响：`tools/check_layers.py`、`agentlens/cli.py`、`agentlens/ledger/cli.py`

## 背景

1. 账本要能独立部署：「只有 JSONL 导出」的机器上也要能验账本。
   如果 ledger import 了 semconv / collector / store，就做不到。
2. `ledger` 有自己的 `cost` / `report` / `audit` / `verify` 子命令，
   主 CLI 也有同名的 `cost` / `report` —— 合在一个 argparse parser 里
   会互相抢 `--limit` / `--out` 这些 flag。

## 决策

1. `tools/check_layers.py` 的 `LAYER_OF` 加 `"ledger": 3`；
   `ledger` 内部**只允许** import `contract`（0）与自身。
   `ALLOWED_EXCEPTIONS` 里加 `("ledger", "analytics")` 的理由写清楚
   （账本与成本报告相邻，某些口径复用 analytics 的默认价目常量时允许）；
   但 `ledger` 绝不 import `semconv` / `collector` / `store` / `evals`。
2. 主 CLI 的 `ledger` 子命令用 `argparse.REMAINDER` 把整段参数
   转交给 `ledger.cli.build_parser()`；`add_help=False` 让 `-h`
   不被父级 parser 抢走。
3. ledger 的 `--json` / `--prices` / `--price` 三个全局 flag：
   父 parser 与每个子 parser 都注册（`parents=[common]`），
   所以写在子命令前后都认。
4. 主 CLI 的 `main()` 捕获 `SystemExit` 并透传退出码 ——
   子解析器解析失败会 `SystemExit(2)`，不能让它冒到调用方。

## 后果

- `python -m agentlens ledger close --ledger x.jsonl --period 2026-12 --json`
  能跑（`--json` 写在后面）。
- `python -m agentlens ledger`（无子命令）打印 ledger 自己的 help，退出 0。
- 层检查里 ledger 只扫到 contract + 自身 —— `check_layers` 的
  「imports_seen < 20 就 FAIL」保证了它真的扫到了东西。
