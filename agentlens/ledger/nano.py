"""金额精度：账本层的「钱」一律用 Decimal，绝不用 float。

为什么：0.1 + 0.2 != 0.3。成本对账做到「分」级别时，float 的误差会在
几千条 span 之后变成「差了 1 分钱」，而对账工具最恨的就是差 1 分钱。
约定：
  - 金额统一保留 6 位小数（µ$ 级，够对账）；
  - 序列化用字符串（`"1.234567"`），不用 JSON number —— JSON number
    出到某些语言里又变回 float，白做。
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

CENT = Decimal("0.000001")          # 账本最小单位：1 微美元
TEN_THOUSANDTH = Decimal("0.0001")


def to_decimal(value: Any, default: Decimal = Decimal("0")) -> Decimal:
    """任意输入 → Decimal；解析不了就用默认值。"""
    if isinstance(value, Decimal):
        return value
    if value is None or value == "":
        return default
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return default


def quantize(amount: Any, unit: Decimal = CENT) -> Decimal:
    """四舍五入到指定精度（默认 6 位小数）。"""
    return to_decimal(amount).quantize(unit, rounding=ROUND_HALF_UP)


def amount_str(amount: Any) -> str:
    """金额 → 固定 6 位的十进制字符串（`"0.000123"`）。"""
    return format(quantize(amount), "f")


def sum_amounts(values) -> Decimal:
    total = Decimal("0")
    for v in values:
        total += to_decimal(v)
    return total


def format_usd(amount: Any) -> str:
    """人读：`$0.001234`。"""
    return "$" + amount_str(amount)


def format_usd_short(amount: Any) -> str:
    """紧凑：`$0.0012`（4 位），只用于表格里的宽列。"""
    return "$" + format(quantize(amount, TEN_THOUSANDTH), "f")


def pct(part: Any, total: Any, digits: int = 1) -> str:
    """占比字符串（`total` 为 0 时返回 `0.0%`）。"""
    t = to_decimal(total)
    if t == 0:
        return "0.0%"
    value = to_decimal(part) / t * Decimal("100")
    return ("%." + str(digits) + "f%%") % value


def scale(amount: Any, factor: Any) -> Decimal:
    return to_decimal(amount) * to_decimal(factor)


def diff(a: Any, b: Any) -> Decimal:
    """a - b（正数表示 a 更贵）。"""
    return to_decimal(a) - to_decimal(b)
