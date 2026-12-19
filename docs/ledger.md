# 成本审计账本（ledger）

`agentlens ledger` 是 `analytics.cost` 的**账本口径**版本：报告口径只出「大概
花了多少美元」（float，快）；账本口径要回答的是审计问题 —— **每一分钱是怎么
算出来的、能不能复验、能不能对账、能不能锁住**。

一句话：**把 AI 成本做成一本能验的账，而不是一张算得出来的报表。**

---

## 一、为什么需要它（三个真问题）

| 问题 | 报告口径（analytics.cost） | 账本口径（ledger） |
|---|---|---|
| 金额精度 | float，$0.022950 → 0.022949999999999998 | Decimal，固定 6 位小数 |
| 模型名匹配 | `claude-sonnet-4-20250514` 查不到价 → 成本 0 | 归一后命中 `claude-sonnet-4` |
| 可复验 | 不可 —— 算完就丢 | 哈希链：改一个字节就报警 |
| 对账 | 没有 | 四类差异 + 双容差 + 一致率 |
| 版本 | 价目表变了看不出来 | 锁文件带 `rules_digest` |

这三件事的根因都指向同一个设计错误：**把「钱」当成报告字段，而不是账目记录**。
账目记录要可写可验可对，报表才可以随便算。

---

## 二、架构（22 个模块，只依赖 contract 层）

```
contract (0)  ──┐
                └─→ ledger (3)
                      ├─ money      nano.py         Decimal 金额 / 6 位小数 / 四舍五入
                      ├─ normalize  textnorm.py     模型名归一（厂商前缀/日期/@）
                      ├─ price      pricing.py      价目表：精确/基线/通配 三级匹配
                      ├─ usage      usage.py        5 个 token 字段 + 口径陷阱
                      ├─ entry      spanline.py     span → 账目行（唯一的转换点）
                      ├─ chain      hashchain.py    sha256 链：prev 指向 + digest
                      ├─ store      ledger.py       按周期归档 JSONL（只增不改）
                      ├─ lock       lockfile.py     周期锁 + rules_digest
                      ├─ reconcile  reconcile.py    四类差异 + 容差
                      ├─ audit      audit.py        R-* 规则 + 钱包上限
                      ├─ trend      trend.py        按日聚合 / 补缺口 / 环比
                      ├─ valuation  valuation.py    无 token 的三档估值（只出区间）
                      ├─ export     export.py       CSV / FOCUS / JSON
                      ├─ report     report.py       Markdown 报告（4 节）
                      ├─ guard      guard.py        CI 门禁（exit 2/3/4）
                      ├─ query      ledgerquery.py  周期 × 维度矩阵
                      ├─ cache      cache.py        缓存 ROI / 盈亏平衡
                      ├─ normalize2 normalize.py    单价单位归一 / 去重合并
                      ├─ flow       flow.py         一站式：关账+锁+报告+导出
                      ├─ checks     checks.py       17 项自检
                      └─ cli        cli.py          21 个子命令
```

**不改的约定**：ledger 绝不 import `semconv` / `collector` / `store` / `evals`。
它只认 `contract`（Span 形状）与自己的 22 个模块 —— 这样「只有 JSONL 的机器」
也能验账本。`tools/check_layers.py` 用 AST 校验方向（`ledger` 层号 3）。

---

## 三、13 条「钱算对」的规则

| # | 规则 | 为什么 |
|---|---|---|
| 1 | 金额用 `Decimal`，6 位小数，`ROUND_HALF_UP` | `0.1+0.2 != 0.3`，几千条之后差 1 分钱 |
| 2 | 序列化成**字符串** `"1.234567"` | JSON number 到别的语言又变回 float |
| 3 | 缓存读/写是 `input` 的**子集** | Anthropic 分开报未缓存 input / cache_read，直抄会重复计入 |
| 4 | `reasoning` 是 `output` 的**子集** | 再加一遍 = 输出计费双倍 |
| 5 | 未知模型 → `None`，不是 `0` | 0 让报表「看起来完整」，实际漏算 |
| 6 | 模型名归一（`Anthropic/Claude-Sonnet-4@20250514` → `claude-sonnet-4`） | 不归一就「找不到价」→ 成本 0 |
| 7 | 通配只允许**尾部** `gpt-4o-*`，`gpt-4` 不匹配 | 中间通配会把 `gpt-4o-mini` 错并进 `gpt-4o` |
| 8 | 缓存 token 超过 input 时**按比例夹住** | 不夹会算出负成本 |
| 9 | 只给模型调用计费（chat / text_completion / generate_content） | 工具调用没有 token 价 |
| 10 | `tool_call` 不归到 `chat` | 工具调用没有 output token，合并会让成本虚高 |
| 11 | 一条 trace 一条账目记录，按 `trace_id` 幂等求和 | 重试重复计数是成本虚高的头号原因 |
| 12 | 现金 = `input + output`（缓存不重复计进 input） | 与规则 3 同源 |
| 13 | 估值（无 token）只出区间，**永不入账** | 账本里每条账目都必须可证伪 |

每条规则都有对应检查：`checks.py` 的 17 项 + `tests/test_ledger_*.py` 的 87 条。

---

## 四、命令行（21 个子命令）

```bash
# 价目表（14 个内置模型）
python -m agentlens ledger prices
python -m agentlens ledger prices --json

# 一条 trace 的成本拆解（支持 OTLP JSON / JSONL / 账本形状）
python -m agentlens ledger summary --spans data/ledger/demo_spans.json

# 按模型 / 操作 / 厂商 汇总
python -m agentlens ledger cost --spans data/ledger/demo_spans.json --dimension model

# 关账（写一条哈希链记录）→ 验链 → 周期清单 → 合计
python -m agentlens ledger close --spans data/ledger/demo_spans.json \
       --ledger data/ledger/ledger.jsonl --period 2026-12
python -m agentlens ledger verify --ledger data/ledger/ledger.jsonl
python -m agentlens ledger list   --ledger data/ledger/ledger.jsonl
python -m agentlens ledger totals --ledger data/ledger/ledger.jsonl

# 锁文件（周期锁 + 规则指纹）→ 验锁 → 两期 diff
python -m agentlens ledger lock --spans data/ledger/demo_spans.json \
       --period 2026-12 --lock data/ledger/cost.lock.json
python -m agentlens ledger verify-lock --lock data/ledger/cost.lock.json
python -m agentlens ledger diff --old old.lock.json --new new.lock.json

# 对账（四类差异 + 双容差）→ 门禁
python -m agentlens ledger reconcile --left entries.json --right invoices.json
python -m agentlens ledger gate --ledger data/ledger/ledger.jsonl --cap 0.2 \
       --left entries.json --right invoices.json --min-alignment 0.95 \
       --max-age 7

# 趋势（按日，可补缺口）
python -m agentlens ledger trend --spans data/ledger/demo_spans.json --gap

# 审计（R-* 规则）+ 钱包上限
python -m agentlens ledger audit --spans data/ledger/demo_spans.json --cap 1.0

# 估值（无 token span 的三档区间，不入账）
python -m agentlens ledger value --spans spans.json

# 导出：csv / json / focus
python -m agentlens ledger export --ledger data/ledger/ledger.jsonl --format csv --out entries.csv
python -m agentlens ledger export --ledger data/ledger/ledger.jsonl --format focus

# 报告（Markdown，4 节）
python -m agentlens ledger report --ledger data/ledger/ledger.jsonl --out report.md

# 周期 × 维度 矩阵
python -m agentlens ledger matrix --ledger data/ledger/ledger.jsonl --dimension model

# 缓存 ROI（10 万 token 前缀 × 100 次）
python -m agentlens ledger cache --model gpt-4o --prefix 100000 --calls 100

# 去重合并（补报场景）
python -m agentlens ledger normalize --in-file entries.json

# 一站式
python -m agentlens ledger flow --spans data/ledger/demo_spans.json \
       --outdir data/ledger/out --period 2026-12
```

**退出码**（CI 用）：`0` 成功；`2` 钱包上限（cap）超了；`3` 对账一致率不够；
`4` 账本过期；`1` 其他错误。

---

## 五、可复用的思路（这是给同行的）

### 5.1 哈希链的最小实现（20 行）

```python
def compute_record_digest(record):
    payload = {k: v for k, v in record.items() if k != "digest"}
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, ensure_ascii=False,
        separators=(",", ":"), default=str).encode()).hexdigest()

# 链：第 n 条的 prev = 第 n-1 条的 digest；第一条 prev = "0"*64
# 验：digest 自洽 + seq 连续 + prev 指向正确
```

三个要点：
1. **canonical JSON 必须先做**（排序键、无空格、`ensure_ascii=False`），否则
   同一份内容在两个进程里哈希不同；
2. `digest` 必须**排除自己**再算（`{k: v for k, v in record.items() if k != "digest"}`），
   这是最经典的自洽陷阱；
3. 链只解决「改不动」，不解决「谁能写」—— 要签名另挂（别混）。

### 5.2 对账：先把「什么是差异」定义清楚

```python
def within_tolerance(left, right, abs_tol=Decimal("0.000001"),
                     rel_tol=Decimal("0.005")):
    delta = abs(left - right)
    if delta <= abs_tol:            # 1 微美元以内
        return True
    base = max(abs(left), abs(right))
    return base > 0 and (delta / base) <= rel_tol     # 0.5% 以内
```

- 两条任意满足即一致 —— 单用绝对容差会漏「相对很大的小金额」；
- `mismatch` 是 error，`missing_*` 是 warn —— **不能混成一个布尔值**，
  否则流水线只会告诉你「不对」，不告诉你「哪类不对」；
- `top_diffs(by="ratio")` 是另一把尺子：一条 0.01 的差在 0.01 的账单里是 100%。

### 5.3 模型名归一：三步就够，别做别名表

```python
text = unicodedata.normalize("NFKC", raw).strip().lower()
text = strip_vendor(text)                 # anthropic/ openai/ models/ ...
text = re.sub(r"[@:_]+", "-", text)
text = date_tail_re.sub("", text)         # -20240514 / -2024-08-06
text = re.sub(r"-{2,}", "-", text).strip("-")
```

**别做的事**：不要维护别名表（`gpt4` → `gpt-4o`）。别名表一旦写了，
就永远少一条，而且永远不会报错 —— 它只会静默地把成本算成 0。
名字归一 + 未知返回 `None` 才是「错了要能被看见」。

### 5.4 一次性关账的幂等

```python
records = read_ledger(path)
if has_period(records, period):
    raise LedgerError("周期 %s 已关闭" % period)   # 不覆盖、不追加
```

`flow` 里被降级成「已关账就跳过 close，但继续算报告」。**append-only 的
账本不能被「重跑一次」变成两条记录** —— 这是审计的底线。

### 5.5 单位换算：把单位写进变量名

```python
# 错的（差 1000 倍，且看起来合理）：
SPEED_KTPS = {"low": 0.05, ...}        # 0.05 k-token/ms = 50,000 token/s
tokens = duration_ms * ktps * 1000
# 对的：
SPEED_TPS  = {"low": 50.0, "mid": 90.0, "high": 150.0}   # token/s
tokens = duration_ms / 1000.0 * tps
```

真实踩坑：2 秒的 gpt-4o 调用被估成 `$1.0`（真实约 `$0.001`）。**差 1000 倍
比差 2 倍更难看出来** —— 数字落在「看着像真的」的量级里。所以档位名直接写
`_TPS`，并在 docstring 里把错误写法留作反面教材。

### 5.6 缓存 ROI：先算盈亏平衡点

```
不缓存 = N × T × input_price
缓存   = 1 × T × cache_write_price + (N-1) × T × cache_read_price
盈亏平衡 N* = cache_write_price / (input_price − cache_read_price)
```

gpt-4o（input 2.5 / cache_read 1.25 / cache_write 2.5）：`N* = 2`。
**1 次调用时缓存反而贵**（写缓存要 2.5，读只要 1.25，但第一次写要多付一倍）。
`--calls 1` 时 `worth_it = False` —— 这条断言写进了 `test_ledger_ops`。

### 5.7 报告要「可复算」，不要「可解释」

`report.py` 里**不做任何计算**：所有数字都来自 `summary` 模块。
这样「报告里的数字」与「单测验证的数字」永远是同一套代码算出来的，
改一处就会红 —— 报告不会成为唯一一个「没人能验证」的地方。

---

## 六、示例输出

<!-- ledger-demo:start -->

### 示例输出（由 `agentlens/ledger/readme_gen.py` 生成）

| 模型 | 账目数 | 成本 |
|---|---|---|
| claude-sonnet-4 | 1 | $0.022425 |
| deepseek-chat | 1 | $0.002390 |
| gemini-2.5-flash | 1 | $0.004500 |
| gpt-4o | 1 | $0.022950 |
| gpt-4o-mini | 1 | $0.002505 |
| o3 | 1 | $0.110000 |

- 合计 **$0.164770**（6 条账目，2 条 trace）
- 未入账（拒绝）：1 条 — 未知模型 'acme-xl-9'（价目表无此模型）

<!-- ledger-demo:end -->
> 上面的数字由 `python -m agentlens.ledger.readme_gen docs/ledger.md` 生成，
> `--check` 可验证文档是否与代码一致。改价目表或算法后重跑即可。

---

## 七、常见问题

**Q：`ledger` 和已有 `cost` 命令是什么关系？**
两条线：`agentlens cost`（`analytics.cost`，float，报告口径，快）；
`agentlens ledger cost`（Decimal，账本口径，可复验）。审计/财务只认后者。

**Q：账本要多大？**
一条记录 = 一个周期，6 条账目 ~1.8KB。一年 12 个周期 ~20KB。它是一份
「可以贴进 issue、发给审计」的文件。

**Q：怎么接 CI？**
三行：
```yaml
- run: python -m agentlens ledger verify --ledger ledger.jsonl
- run: python -m agentlens ledger gate --ledger ledger.jsonl --cap 50 \
       --left entries.json --right invoices.json --min-alignment 0.95
- run: python -m agentlens.ledger.checks     # 17 项自检
```

**Q：为什么有 21 个子命令？**
每个都对应一个「审计会问的问题」：这个月花了多少（totals）、哪个模型最
烧钱（cost）、比上月贵在哪（diff）、对得上吗（reconcile）、能不能改
（verify）、有没有超（audit/gate）、缓存值不值（cache）。

---

## 八、扩展点（不读代码也能加）

- **换价目表**：`--prices configs/ledger/prices-contract.json`（覆盖内置同名条目）
- **临时改一个价**：`--price 'gpt-4o=2.5:10'`
- **限额**：`--cap 50`（gate / audit 都认）
- **别把估值当账**：`value` 只出区间，不进 `ledger.jsonl`

---

_相关：ADR-0013 ~ ADR-0019（`docs/adr/`）· 自检 `agentlens/ledger/checks.py` ·
测试 `tests/test_ledger_money.py` / `test_ledger_chain.py` / `test_ledger_ops.py`_
