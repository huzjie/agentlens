# 参与贡献

## 环境

- Python ≥ 3.9（开发用的是 3.13）
- 没有第三方依赖；不需要 `pip install` 任何运行时包

## 改代码前先跑这三条

```bash
python -m unittest discover -s tests -q     # 189 条单测
python -m agentlens doctor                  # 74 项自检
python scripts/verify_all.py --fast         # 8 道门禁
```

## 提交前必须满足

1. **单测全绿**；新增功能要带单测（`tests/test_*.py`）。
2. **doctor 全绿**；若新增了「装好没」的关键行为，在 `agentlens/evals/g_*.py` 里加一项。
3. **门禁全过**：
   - `python tools/check_deps.py`（零第三方）
   - `python tools/check_layers.py`（不得越层引用）
   - `python tools/check_presets.py`（预设合法且有区分度）
   - `python tools/check_schema.py`（schema 与真实数据一致）
   - `python tools/check_corpus.py`（40 条反例的期望仍成立）
   - `python tools/check_claims.py`（文档不出现绝对化说法）
4. **示例可跑**：`python scripts/verify_all.py`（非 fast 会跑全部 16 个示例）。

## 编码约定

- **构造 Span 一律用关键字参数**。位置参数漏一个字段会让 `status_message` 收到 dict（ADR-0002）。
- 键名只用 `agentlens.semconv.attributes.A` 的常量，**不写字符串字面量**。
- 时间用纳秒 `int`；对外 JSON 转字符串。
- 抛异常用 `agentlens.contract.errors` 里的子类（`TraceContextError` / `SemconvError` /
  `StoreError` / `CollectorError`）。
- 新写代码不要 import 第三方包。
- 文档里不要出现绝对化承诺式的说法（例如「彻底兼容」「绝对不丢」），`tools/check_claims.py` 会拦。

## 新增一个语义约定键

1. 在 `semconv/attributes.py` 的 `A` 类加常量；
2. 如果是 Required，更新 `semconv/requirements.py` 的 `_RULES`；
3. 在 `corpora/` 里加一条反例（缺这个键时应扣多少分）；
4. 更新 `docs/semconv.md` 的表；
5. 跑 `python scripts/verify_all.py`。

## 新增一个 CLI 子命令

1. `agentlens/cli.py` 里 `add_parser` + 一个 `cmd_xxx(args)` 函数；
2. 把函数挂到 parser（`set_defaults(func=cmd_xxx)`）；
3. `docs/cli.md` 的表里加一行；
4. 单测里至少一条 `main(["xxx", ...]) == 0`。
