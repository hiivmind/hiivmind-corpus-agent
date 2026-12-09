"""The authoring tools (backlog 46), called as the harness calls a tool, on the fixture corpus (`docs:a.md`, `b.md`, `c.md`,
each naming the concept `concept`)."""

import json

from tests.test_tools import tools


async def call(instance, corpus, name, **arguments):
    return await tools(instance, corpus.settings).call(name, arguments, {})


async def test_the_overview_counts_each_concepts_entries(instance, corpus):
    overview = await call(instance, corpus, "graph_overview")
    assert overview["concepts"] == [{"id": "concept", "label": "Concept", "description": "The one concept of the test corpus",
                                     "tags": ["test"], "entries": 3}]
    assert (overview["schema_version"], overview["relationships"], overview["meta"]["concept_count"]) == (2, [], 1)
    json.dumps(overview)


async def test_a_concept_id_and_whether_it_exists(instance, corpus):
    assert await call(instance, corpus, "concept_id", label="Concept") == {"id": "concept", "exists": True}
    assert await call(instance, corpus, "concept_id", label="Lazy API") == {"id": "lazy-api", "exists": False}
    assert await call(instance, corpus, "graph_writable") is True


async def test_add_concept_and_add_relationships(instance, corpus):
    added = await call(instance, corpus, "add_concept", label="Lazy API", description="D", tags=["lazy"],
                       entry_ids=["docs:a.md"])
    assert (added["ok"], added["concepts"], added["members"]) == (True, ["lazy-api"], ["docs:a.md"])
    assert corpus.entry("docs:a.md")["concepts"] == ["concept", "lazy-api"]
    related = await call(instance, corpus, "add_relationships",
                         relationships=[{"from": "concept", "type": "see-also", "to": "lazy-api"}])
    assert (related["ok"], related["relationships"]) == (True, [["concept", "see-also", "lazy-api"]])
    refused = await call(instance, corpus, "add_relationships",
                         relationships=[{"from": "concept", "type": "uses", "to": "lazy-api"}])
    assert refused == {"ok": False,
                       "reason": "uses is not a relationship type: includes, depends-on, see-also, extends, contrast-with"}


async def test_candidates_and_unindexed_files(instance, corpus):
    await call(instance, corpus, "add_concept", label="Other", description="O", tags=[], entry_ids=["docs:b.md"])
    candidates = await call(instance, corpus, "relationship_candidates")
    assert all(set(c) == {"from", "to", "reasons"} for c in candidates)
    assert await call(instance, corpus, "unindexed_files", source="docs", paths=["a.md", "zzz.md"]) == {
        "new": ["zzz.md"], "indexed": ["a.md"], "skipped": []}


async def test_the_overview_records_the_report_a_person_reads(instance, corpus):   # E4
    state: dict = {}
    await tools(instance, corpus.settings).call("graph_overview", {}, state)
    assert (state["concepts"], state["relationships"]) == (1, 0)
    assert state["report"] == ("Concepts (1):\n  concept — 3 entries, tags: [test]\nRelationships (0)\n"
                               "Generated: 2026-01-01T00:00:00Z | 1 concept | 0 relationships")


async def test_the_graph_writes_record_what_they_changed(instance, corpus):   # P17: the node's outputs come from the tool
    state: dict = {}
    await tools(instance, corpus.settings).call(
        "add_concept", {"label": "Lazy API", "description": "D", "tags": [], "entry_ids": ["docs:a.md"]}, state)
    assert state == {"graph_changes": {"concepts": ["lazy-api"], "relationships": []}, "graph_issues": []}
    await tools(instance, corpus.settings).call(
        "add_relationships", {"relationships": [{"from": "concept", "type": "see-also", "to": "lazy-api"}]}, state)
    assert state["graph_changes"] == {"concepts": [], "relationships": [["concept", "see-also", "lazy-api"]]}
