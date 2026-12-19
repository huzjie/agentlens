"""agentlens.ledger —— 确定性成本审计层（费用账本 + 哈希链 + 对账 + 锁）。

与 analytics.cost 的分工：
  - `analytics.cost` 是「报告口径」：给定 trace 算个大概的美元（float，快）；
  - `ledger` 是「账本口径」：每一笔都必须是可复验的 Decimal、有来源、
    能进哈希链、能被对账、能被锁住。审计和财务只认这一层。

分层：只依赖 contract 层（零依赖标准库），不 import semconv/analytics，
因为它要能独立部署（`agentlens ledger verify` 在没有其他层的环境下也能跑）。
"""
from .errors import (LedgerError, LedgerParseError, LedgerIntegrityError,
                     PriceError, LockError)
from .pricing import (PriceTable, ModelPrice, DEFAULT_TABLE,
                      load_prices as load_price_table, parse_prices_argument)
from . import audit, export, guard, hashchain, ledgerquery, lockfile, reconcile, report, spanline, summary, trend, usage, valuation
from .nano import (amount_str, format_usd, format_usd_short, quantize, to_decimal)

__all__ = [
    "LedgerError", "LedgerParseError", "LedgerIntegrityError", "PriceError",
    "LockError", "PriceTable", "ModelPrice", "DEFAULT_TABLE",
    "load_price_table", "parse_prices_argument",
    "audit", "export", "guard", "hashchain", "ledgerquery", "lockfile",
    "reconcile", "report", "spanline", "summary", "trend", "usage", "valuation",
    "amount_str", "format_usd", "format_usd_short", "quantize", "to_decimal",
]
