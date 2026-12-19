# ADR-0017：对账的四类差异 + 双容差（绝对 1µ$ / 相对 0.5%）

- 状态：已采纳
- 日期：2026-12-19
- 影响：`agentlens/ledger/reconcile.py`

## 背景

「我们的账 vs 云厂商账单」要能自动对。对不上的原因有四类，处理方式不同：

| 差异 | 含义 | 处理 |
|---|---|---|
| `matched` | 两边都有、差额在容差内 | 通过 |
| `mismatch` | 两边都有、差额超容差 | 必须查（error） |
| `missing_right` | 我们有、对方没有 | 可能我们多算 / 对方漏报（warn） |
| `missing_left` | 对方有、我们没有 | 漏采 / 模型名不匹配（warn） |

## 决策

1. 按 `trace_id` 配对；同一 trace 多条 entry 先求和再比。
2. 容差**两条任一满足**即算一致：
   - 绝对：`|Δ| ≤ 1e-6` 美元（1 微美元，账本最小单位）
   - 相对：`|Δ| / max(left, right) ≤ 0.5%`
   两条都可传参（`abs_tol` / `rel_tol`）—— 财务口径「几分钱以内不算差异」
   要能改，写死在代码里就死了。
3. `severity`：`mismatch` → error；`missing_*` → warn；`matched` → info。
4. `top_diffs` 默认按 `|Δ|` 排序；`by="ratio"` 可按相对比例排
   —— 一条 0.01 的差在 0.01 的账单里是 100%，金额排序会把它埋到最后。
5. `alignment_rate = matched / 全部`，给 `guard` 当门禁阈值（CI 默认 ≥95%）。

## 后果

- 差异按 trace 粒度，不按 span —— span 数容易在重试时重复计数。
- `ok = 没有 error`（warn 不阻断，但会出现在报告里）。
