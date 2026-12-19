# ADR-0018：审计估值只出区间、绝不入账；单位换算写错 1000 倍比写错 2 倍更难看出来

- 状态：已采纳
- 日期：2026-12-19
- 影响：`agentlens/ledger/valuation.py`、`agentlens/ledger/audit.py`

## 背景

有些 span 只埋了耗时没有 token（绕过 SDK 的调用、第三方网关回传不全）。
审计问「这条 trace 理论上该花多少」—— 只能按假设估。

## 决策

1. 估值用**三档输出速度**（50 / 90 / 150 token/s）给出区间
   `[low, high]`，报告里只写区间，不给单值。
2. **估值永远不写进账本**：`valuation.value_spans` 与 `ledger.close_period`
   是两套东西，账本里每条账目都必须是可证伪的真实 token。
3. 单位写死为 **token/s**（变量名 `SPEED_TPS`）—— 踩过的坑：
   最初写成 `0.05 k-token/ms`，2 秒的 gpt-4o 调用被估成 $1.0（真实约 $0.001），
   差 1000 倍；`0.05 k-token/ms` = 50,000 token/s，比任何模型都快。
   单位换算写错 1000 倍比写错 2 倍更难看出来，所以档位名直接写清单位。
4. 未知模型的估值返回 `None`（无单价），不返回 0。

## 审计规则（audit.py）

| 规则 | 触发 | 级别 |
|---|---|---|
| `R-WINDOW` | input+output > context_window 且 > 4000 | warn |
| `R-BLOWOUT` | 单 span 成本 > $1（可调） | warn |
| `R-SPIKE` | 单 trace 成本 > $5 | warn |
| `R-NO-USAGE` | 模型调用 span 有耗时无 token | warn |
| `R-UNKNOWN` | 模型不在价目表 | **error** |
| `R-CAP`（guard） | 总额 > 钱包上限 | 闸门 exit 2 |

`WINDOW_SMALL_SAMPLE = 4000`：小样本（如 200 token）不因为窗口设小而刷屏。

## 后果

- 估值结果只出现在报告脚注（`valuation_note`）。
- 审计 `ok` 只看 error —— warn 不阻断流水线，但会进报告。
