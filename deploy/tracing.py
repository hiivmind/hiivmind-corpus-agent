"""The scheduled run's trace (spec §3.7): a root span `pass`, and a child `refresh <settings>` per corpus carrying its
`corpus_ended` fields. On only where `OTEL_EXPORTER_OTLP_ENDPOINT` is set; the rest of its setup is the standard
`OTEL_*` variables. Each job gets its corpus span's `TRACEPARENT`, so the job's own trace (backlog 61) nests under it.

The provider is the runner's own, not the process's global one: nothing else in the runner traces."""

import logging
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager

from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import Span, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

FLUSH_MS = 30_000


class _LastError(logging.Handler):
    """The last warning an OpenTelemetry exporter logged: what an export failure says about itself."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.text: str | None = None

    def emit(self, record: logging.LogRecord) -> None:
        self.text = record.getMessage()


class _Watched(SpanExporter):
    """An exporter that remembers whether an export failed, and why."""

    def __init__(self, inner: SpanExporter, last: _LastError):
        self.inner, self.last, self.error = inner, last, None

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        try:
            result = self.inner.export(spans)
        except Exception as e:   # an exporter that raises has failed, like one that says so
            self.error = f"{type(e).__name__}: {e}"
            return SpanExportResult.FAILURE
        if result is not SpanExportResult.SUCCESS and self.error is None:
            self.error = self.last.text or "the exporter reported a failure"
        return result

    def shutdown(self) -> None:
        self.inner.shutdown()

    def force_flush(self, timeout_millis: int = FLUSH_MS) -> bool:
        return self.inner.force_flush(timeout_millis)


class Tracing:
    def __init__(self, exporter: SpanExporter, service: str):
        self._last = _LastError()
        logging.getLogger("opentelemetry").addHandler(self._last)
        self._watched = _Watched(exporter, self._last)
        self._provider = TracerProvider(resource=Resource.create({"service.name": service}))
        self._provider.add_span_processor(BatchSpanProcessor(self._watched))
        self._tracer = self._provider.get_tracer("corpus-maintenance")

    @classmethod
    def start(cls, environ: Mapping[str, str], exporter: SpanExporter | None = None) -> "Tracing | None":
        """The run's tracing; None when no endpoint is set and no exporter is given."""
        if exporter is None and not environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
            return None
        return cls(exporter or OTLPSpanExporter(), environ.get("OTEL_SERVICE_NAME", "corpus-maintenance"))

    @contextmanager
    def run(self, pass_id: str) -> Iterator[Span]:
        with self._tracer.start_as_current_span("pass", attributes={"pass.id": pass_id}) as span:
            yield span

    @contextmanager
    def corpus(self, settings: str) -> Iterator[Span]:
        with self._tracer.start_as_current_span(f"refresh {settings}") as span:
            yield span

    @staticmethod
    def traceparent() -> str | None:
        """The current span's W3C `traceparent`."""
        carrier: dict[str, str] = {}
        TraceContextTextMapPropagator().inject(carrier)
        return carrier.get("traceparent")

    def finish(self) -> str | None:
        """Flush and shut down; why the export failed, if it did. Never raises: traces never end a run."""
        try:
            self._provider.force_flush(FLUSH_MS)
            self._provider.shutdown()
        finally:
            logging.getLogger("opentelemetry").removeHandler(self._last)
        return self._watched.error


def set_corpus(span: Span, fields: Mapping[str, object], succeeded: bool) -> None:
    """A corpus span's attributes: each non-null `corpus_ended` field as `corpus.<name>`; an error status if it failed."""
    for name, value in fields.items():
        if value is not None:
            span.set_attribute(f"corpus.{name}", value)   # type: ignore[arg-type]  str, int, or a list of str
    if not succeeded:
        span.set_status(Status(StatusCode.ERROR))
