"""账本层的异常体系。

分层原则：解析 / 校验阶段抛异常（fail fast），计算阶段只记 note 不抛
（不能因为一条模型没价就让整张报表消失）。所以异常只覆盖「数据本身不合法」
这一类，运行期「算不出来」一律用返回值里的 notes 表达。
"""
from __future__ import annotations


class LedgerError(Exception):
    """账本层所有异常的基类。"""


class LedgerParseError(LedgerError):
    """行格式 / JSON / 数字字段解析失败。"""


class LedgerIntegrityError(LedgerError):
    """校验失败：序号断号、哈希不匹配、合计对不上。"""


class PriceError(LedgerError):
    """价目表自身不合法（负数、缺失字段、重复键）。"""


class LockError(LedgerError):
    """锁文件版本 / 格式不可读。"""
