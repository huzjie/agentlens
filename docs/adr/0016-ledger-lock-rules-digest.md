# ADR-0016：锁文件按「周期」锁，且自带规则指纹（rules_digest）

- 状态：已采纳
- 日期：2026-12-19
- 影响：`agentlens/ledger/lockfile.py`

## 背景

「这一期的账是用哪版价目表、哪版规则算出来的？」—— 这个问题不锁住，
换一次价目表之后旧账就无法复算，只能看个总数。

## 决策

1. 锁的粒度是**周期**，不是单条账目：单条一条条锁会让锁文件变成账本副本。
2. 锁文件 `cost.lock.json` 字段：
   `lock_version / period / entries / total / models / ledger_head /
   rules_digest / sealed_at / lock_digest`。
3. `lock_digest = sha256(canonical_json(锁去掉 lock_digest))` —— 改一个
   数字就验不过。
4. `rules_digest = sha256(canonical_json({"prices": 价目表 rows, "rules_seed": …}))`
   —— 换价目表后旧锁「规则不一致」，`diff_locks` 的 `same_rules` 变 False。
5. `ledger_head` 指向关账记录 digest，把锁和账本绑在一起。
6. `diff_locks(old, new)` 输出：`same_rules / entries_delta / total_delta /
   models_added / models_removed / models_changed`。

## 后果

- 好处：`ledger diff a.json b.json` 能回答「这个月比上月贵在哪」。
- 代价：价目表改一个数字，所有旧锁的 `rules_digest` 都变了 —— 这是**特意的**
  （提醒你「旧账是用旧价算的」）。
