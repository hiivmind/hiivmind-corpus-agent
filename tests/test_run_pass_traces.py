"""Traces of the scheduled runner (`deploy/tracing.py`): one trace per run, a span per corpus, the corpus span's
`TRACEPARENT` in each job's environment, and an export failure that is logged without changing the exit (spec §3.7;
E10, E11, OBS-2, OBS-3)."""

import json

from opentelemetry.sdk.trace.export import SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from tests.pass_fixture import run_pass


def test_one_trace_with_a_span_per_corpus(pass_env, capfd):
    for name in ("claudecodebook", "htmx", "frictionless"):
        pass_env.corpus(name)
    pass_env.corpus("polars", record={"end_state": "done", "facts": {"scans_failures": ["batch 3"]}})
    exporter = InMemorySpanExporter()
    order = ("claudecodebook", "htmx", "polars", "frictionless")
    code, lines = run_pass(pass_env, capfd, *((n, True) for n in order), span_exporter=exporter)
    spans = exporter.get_finished_spans()
    [root] = [s for s in spans if s.parent is None]
    children = sorted((s for s in spans if s.parent is not None), key=lambda s: s.start_time)
    assert {s.context.trace_id for s in spans} == {root.context.trace_id}
    assert root.name == "pass"
    assert (root.attributes["pass.id"], root.attributes["pass.succeeded"], root.attributes["pass.failed"]) == (
        lines[0]["pass_id"], 3, 1)
    assert [s.name for s in children] == [f"refresh {n}" for n in order]
    assert all(s.parent.span_id == root.context.span_id for s in children)
    polars = children[2]
    assert polars.status.status_code is StatusCode.ERROR
    assert polars.attributes["corpus.error_facts"] == ("scans_failures",)
    assert polars.attributes["corpus.result"] == "failed"
    assert children[0].status.status_code is not StatusCode.ERROR
    assert code == 1


def test_jobs_get_the_traceparent_of_their_corpus_span(pass_env, capfd):
    pass_env.corpus("a")
    exporter = InMemorySpanExporter()
    run_pass(pass_env, capfd, ("a", True), span_exporter=exporter)
    [span] = [s for s in exporter.get_finished_spans() if s.name == "refresh a"]
    version, trace_id, span_id, flags = pass_env.calls()[0]["env_traceparent"].split("-")
    assert (int(trace_id, 16), int(span_id, 16)) == (span.context.trace_id, span.context.span_id)


def test_no_endpoint_means_no_spans_and_no_traceparent(pass_env, capfd):
    pass_env.corpus("a")
    code, _ = run_pass(pass_env, capfd, ("a", True))
    assert code == 0
    assert pass_env.calls()[0]["env_traceparent"] is None


class _Failing(InMemorySpanExporter):
    def export(self, spans):
        return SpanExportResult.FAILURE


def test_an_export_failure_is_logged_and_does_not_change_the_exit(pass_env, capfd):
    pass_env.corpus("a")
    code, lines = run_pass(pass_env, capfd, ("a", True), span_exporter=_Failing())
    assert code == 0
    assert lines[-1]["event"] == "message"
    assert lines[-1]["level"] == "error"
    assert lines[-1]["text"].startswith("traces not exported")


def test_spans_carry_no_content(pass_env, capfd):
    pass_env.corpus("a", exit=1, record={
        "end_state": "failed", "summary": "SECRET summary", "facts": {},
        "failures": [{"node": "repo/publish", "outcome": "failed", "outputs": {"reason": "SECRET reason"}}],
    })
    exporter = InMemorySpanExporter()
    run_pass(pass_env, capfd, ("a", True), span_exporter=exporter)
    attributes = [dict(s.attributes) for s in exporter.get_finished_spans()]
    assert "SECRET" not in json.dumps(attributes, default=str)
