"""轻量埋点 SDK：一个 context manager 产出一条规范 Span，不依赖 opentelemetry-sdk。

它和 collector/otlp.py 的 encode_payload 对接：`Tracer.spans()` 直接喂给
`OtlpHttpServer.sink` 或 `SpanStore.insert_spans`。
"""
from .tracer import Tracer, SpanContext

__all__ = ["Tracer", "SpanContext"]
