from ..contract.errors import AgentLensError


class CollectorError(AgentLensError):
    """采集层错误。"""


class DecodeError(CollectorError):
    """OTLP / JSON 解码失败。"""
