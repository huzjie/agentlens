# ADR-0015：账本 = 按周期归档的哈希链 JSONL（只增不改）

- 状态：已采纳
- 日期：2026-12-19
- 影响：`agentlens/ledger/hashchain.py`、`agentlens/ledger/ledger.py`

## 背景

账本要「拿走就能验」：一个文件就能自证，不需要装任何东西、不需要连库。
同时要能发现篡改：有人把一条账目的金额从 `0.022950` 改成 `0.000001`，
验链必须失败。

## 决策

1. 账本 = `ledger.jsonl`，一行一条**记录**；一条记录 = 一个周期（`period`）。
2. 记录形状：`{seq, ts, prev, meta:{period,format,count}, entries:[entry…], digest}`。
3. `digest = sha256(canonical_json(record 去掉 digest 字段))`，
   canonical = 排序键、无空格、`ensure_ascii=False`、`default=str`。
4. 第 n 条的 `prev` 必须等于第 n-1 条的 `digest`；第一条 `prev` 是 GENESIS
   （64 个 `0`）。
5. **只增不改**：同 period 重复 close 会追加新记录而不是覆盖；
   `has_period` 给调用方做防重复。
6. 校验（`verify_ledger`）：链完整（seq 连续、prev 指向正确、digest 自洽）
   + 每条 entry 的 `cost` 能解析为数字。

## 为什么不带 HMAC 签名

HMAC 只解决「能不能看出被改」，解决不了「谁能写」。要后者就挂
`ledger sign` / 外部签名 —— 别把两件事混在一个哈希函数里（见 `SECURITY.md`）。

## 后果

- `close_period` 幂等由调用方负责（`flow` 里已做）。
- 记录被删一条 → `seq` 断号，验链报「第 N 条 seq=… 期望 …」。
- 多条记录追加时，`prev` 链保证顺序不可调换。
