"""契约层异常。"""


class AgentLensError(Exception):
    """所有 agentlens 异常的基类。"""


class TraceContextError(AgentLensError):
    """traceparent / tracestate 格式非法。"""


class SemconvError(AgentLensError):
    """语义约定相关的结构错误。"""


class StoreError(AgentLensError):
    """存储层错误。"""
