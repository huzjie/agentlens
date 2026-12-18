# ADR-0012：零第三方依赖，标准库到底

- 状态：已采纳
- 日期：2026-12-18

## 背景

同类工具通常要 `pip install opentelemetry-sdk fastapi pydantic rich ...`，装完一个 venv 几百 MB。
而且示例跑不起来的最常见原因不是代码错，是**依赖装得不对**。

## 决策

- 运行期**只用标准库**（`sqlite3` / `json` / `http.server` / `contextvars` / `hashlib` / `unicodedata` …）；
- `tools/check_deps.py` 用 AST 扫 `agentlens/**/*.py` 的 import，凡不在允许列表里的顶层模块
  一律 FAIL——这是 CI 里最便宜的一道门；
- `pyproject.toml` 只声明 Python ≥ 3.9，没有 `dependencies`。

## 后果

- 好：`git clone` 完就能跑，CI 不需要 `pip install`，示例 16 个全部可执行；
- 坏：没有 `click` / `rich` 的漂亮输出，CLI 表格靠手写 `_format_table`（`unicodedata` 算中文宽度）；
- 坏：HTTP 服务是单文件 `ThreadingHTTPServer`，没有中间件生态——但那本来也不是它的定位。
