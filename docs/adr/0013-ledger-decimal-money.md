# ADR-0013：账本层的钱一律用 Decimal，且序列化成字符串

- 状态：已采纳
- 日期：2026-12-19
- 影响：`agentlens/ledger/nano.py`、所有 ledger 模块

## 背景

`analytics.cost` 用 float 算成本，够用 —— 它只出「报告口径」的近似值。
但账本口径要能对账到「分」，float 的 `0.1 + 0.2 != 0.3` 在几千条 span
之后会变成「差 1 分钱」，而对账工具最恨差 1 分钱。

## 决策

1. 账本层所有金额用 `decimal.Decimal`，统一保留 6 位小数（µ$ 级），
   四舍五入用 `ROUND_HALF_UP`。
2. 序列化用 **字符串**（`"1.234567"`），不用 JSON number ——
   JSON number 出到某些语言里又变回 float，白做。
3. 单价参与乘法时不做中间取整，最后一次 `quantize`。
4. 金额 > 6 位小数的部分直接四舍五入，不保留「尾巴」。

## 后果

- 好处：`sum_amounts` 可复算，账本与报表的合计永远一致。
- 代价：所有调用方都要 `to_decimal()`；JSON 消费方要按字符串解析。
- 校验：`checks.check_decimal_precision` / `test_ledger_money.TestNano`
  锁住 `0.1 + 0.2 == 0.300000` 与四舍五入方向。
