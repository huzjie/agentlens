# ADR-0004：符合性评分的扣分权重

- 状态：已采纳
- 日期：2026-12-18

## 决策

| 项 | 权重 |
| --- | --- |
| 缺 Required | 25 |
| 缺 Recommended | 8 |
| span 名不符 SHOULD | 6 |
| Kind 不符 | 4 |
| 用了弃用键 | 3 |

等级：A ≥ 95 / B ≥ 80 / C ≥ 60 / D < 60。
trace 级取**加权平均**：根 span 权重 3，其余权重 1。

## 为什么是这些数

- **25** 要足够大：缺一个 Required 就跌到 ≤ 75（C 级），符合「缺必填就叫不合规」的直觉；
- **8** 要足够小：一条合格的 chat span 有 6 个 Recommended，全缺也只是 100-48=52（D）——
  这正好反映「Recommended 缺太多也不能算合格」；
- **6 / 4 / 3** 是风格项，保证「完全合规但命名随意」落在 C 附近，而不是 D。

## 为什么根 span 权重 3

根决定整条 trace 能否被正确归属：根没有 `gen_ai.conversation.id`、根名不对，
会导致整条链在别人的看板上被当成「未命名请求」。给它 3 倍权重，把「根错」放大。

## 反例校验

`corpora/instrumentation_mistakes.json` 的 40 条反例就是这套权重的回归测试：
每条都写死 `expect_grade` / `expect_min_score` / `expect_finding`，
改动权重会让门禁立刻报红。
