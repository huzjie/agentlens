"""报告卡导出（复导 analytics.report 的实现，避免两份逻辑分叉）。

exporters 处在更靠上的层，可以依赖 analytics；反向不行。
"""

from ..analytics.report import generate_report_card

__all__ = ["generate_report_card"]
