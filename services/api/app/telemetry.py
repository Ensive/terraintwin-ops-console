"""A bounded local OpenTelemetry sink. Domain commits have no external collector dependency."""

from collections import deque
from threading import Lock
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from .db import correlation


class LocalExporter(SpanExporter):
    def __init__(self):
        self.items = deque(maxlen=1024)
        self.lock = Lock()

    def export(self, spans):
        with self.lock:
            for span in spans:
                attributes = dict(span.attributes)
                self.items.append(
                    dict(
                        name=span.name,
                        trace_id=f"{span.context.trace_id:032x}",
                        span_id=f"{span.context.span_id:016x}",
                        parent_id=f"{span.parent.span_id:016x}" if span.parent else None,
                        duration_ms=round((span.end_time - span.start_time) / 1e6, 3),
                        attributes=attributes,
                    )
                )
        return SpanExportResult.SUCCESS

    def recent(self, rid):
        with self.lock:
            return [item for item in reversed(self.items) if item["attributes"].get("run.id") == rid][:60]


sink = LocalExporter()
provider = TracerProvider(resource=Resource.create({"service.name": "terraintwin-api"}))
provider.add_span_processor(SimpleSpanProcessor(sink))
tracer = provider.get_tracer("terraintwin")


def span(name, rid, **attrs):
    return tracer.start_as_current_span(
        name, attributes={"run.id": rid, "correlation.id": correlation.get(), **attrs}
    )
