"""The authoring workflows with a model, through the session entry (P33): `agent-core run` on LangGraph, a person who says
one request and answers, and the transcript the session saved (see `test_refresh_job.py` for how to run the model tests).
Nothing leaves the machine: `PUSH` is false."""

import pytest

from tests.test_sessions import committed_entry, told_twice, two_concepts

pytestmark = pytest.mark.model


def test_show_graph_reaches_the_person(corpus, run_session):   # E2
    talked = run_session(corpus, ["show me the concept graph"])
    assert [t for t in talked.told() if "concept — 3 entries" in t], talked.why()
    assert told_twice(talked.transcript) == [], talked.why()


def test_relate_concepts_writes_the_named_pair(corpus, run_session, today):   # E1
    two_concepts(corpus)
    talked = run_session(corpus, ["relate lazy-api to streaming as see-also; the evidence is docs:a.md"])
    entered = [e for e in talked.transcript if e.get("sequence") == "relate-concepts"]
    assert entered and entered[0]["end"] == "done", talked.why()
    graph = corpus.git("show", f"automated/corpus-refresh-test-relate-{today}:hiivmind-corpus-test/graph.yaml")
    assert "from: lazy-api" in graph and "to: streaming" in graph, graph
    assert told_twice(talked.transcript) == [], talked.why()


def test_add_concept_in_a_session(corpus, run_session, today):
    talked = run_session(corpus, ["add a concept called Lazy API", "docs:a.md only", "keep"])
    graph = corpus.git("show", f"automated/corpus-refresh-test-add-concept-{today}:hiivmind-corpus-test/graph.yaml")
    assert "label: Lazy API" in graph, talked.why()
    assert told_twice(talked.transcript) == [], talked.why()


def test_enhance_in_a_session(corpus_drafts, run_session, today):
    corpus_drafts.set_last_sha(corpus_drafts.upstream_head)   # the checkout then has d.md, which has no entry
    talked = run_session(corpus_drafts, ["add entries on the topic 'new' from the docs source", "add d.md"])
    entered = [e for e in talked.transcript if e.get("sequence") == "enhance"]
    assert entered and entered[0]["end"] == "done", talked.why()
    entry = committed_entry(corpus_drafts, "enhance", today, "docs:d.md")   # added, scanned and committed
    assert entry is not None and entry["stale"] is False, talked.why()
    assert told_twice(talked.transcript) == [], talked.why()
