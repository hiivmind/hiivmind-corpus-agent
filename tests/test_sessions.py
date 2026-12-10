"""The authoring workflows through the session entry, as a person meets them (P33): a sentence, routing's `enter` held to
the topology's contract, the person's answers, and the transcript the session saved. Routing is scripted, so a script
that enters what the brief does not offer is refused as the model is (agent-core SEQ-14, SEQ-15)."""

import pytest
import yaml

PAIR = {"from": "lazy-api", "to": "streaming", "type": "see-also", "evidence": "docs:a.md"}
NAMED = [   # graph/relate given the pair: no candidates, no question (its step 1)
    [["add_relationships", {"relationships": [{"from": "lazy-api", "type": "see-also", "to": "streaming", "evidence": "docs:a.md"}]}]],
    [["exit", {"outcome": "related"}]],
]
# Routing first enters the `-prepared` sequence with no inputs, as the live model did on 2026-12-10, and then the
# sequence the brief offers, with the pair.
ROUTE_RELATE = [[["enter", {"node": "relate-concepts-prepared"}]], [["enter", {"node": "relate-concepts", "inputs": PAIR}]]]


def nodes(transcript: list[dict]) -> list[str]:
    return [e["node"] for e in transcript if "node" in e]


def told(transcript: list[dict]) -> list[str]:
    return [e["agent"] for e in transcript if "agent" in e]


def told_twice(transcript: list[dict]) -> list[str]:
    """Each text told twice in a row: a question or a report said twice (agent-core #15)."""
    texts = told(transcript)
    return [a for a, b in zip(texts, texts[1:]) if a == b]


def two_concepts(corpus) -> None:
    from hiivmind_corpus_lib import Corpus as Opened
    graph = Opened.open(corpus.path).graph
    assert graph.add_concept("Lazy API", "D", ["core", "fast"], []).ok and graph.add_concept("Streaming", "S", ["core", "fast"], []).ok
    corpus._save("test: two concepts")


def committed_entry(corpus, work: str, today: str, entry: str) -> dict | None:
    """The index entry `entry` as `work`'s branch of today committed it; None when the branch has no such entry."""
    text = corpus.git("show", f"automated/corpus-refresh-test-{work}-{today}:hiivmind-corpus-test/index.yaml")
    return next((e for e in yaml.safe_load(text)["entries"] if e["id"] == entry), None)


def related_the_named_pair(corpus, transcript: list[dict], today: str) -> bool:
    """`relate-concepts` entered with the pair, `repo/prepare-base` first, and the relationship committed on its branch."""
    if nodes(transcript)[:2] != ["repo/prepare-base", "graph/relate"]:
        return False
    if {"sequence": "relate-concepts", "inputs": PAIR, "end": "done"} not in transcript:
        return False
    graph = corpus.git("show", f"automated/corpus-refresh-test-relate-{today}:hiivmind-corpus-test/graph.yaml")
    return "from: lazy-api" in graph and "evidence: docs:a.md" in graph


async def test_show_graph_tells_the_person_the_report(corpus, session):   # E2, SHOW-2
    transcript = await session(["show me the concept graph"], routing=[[["enter", {"node": "show-graph"}]]])
    assert {"sequence": "show-graph", "inputs": {}, "end": "done"} in transcript
    assert [t for t in told(transcript) if t.startswith("Concepts (1):\n  concept — 3 entries")], told(transcript)


async def test_relate_concepts_writes_a_named_pair(corpus, session, today):   # E1, E4
    two_concepts(corpus)
    transcript = await session(["relate lazy-api to streaming as see-also; the evidence is docs:a.md"], "relate",
                               routing=ROUTE_RELATE, edit={"graph/relate": lambda _: NAMED})
    assert related_the_named_pair(corpus, transcript, today), transcript


@pytest.mark.parametrize("omission", [
    pytest.param(lambda text: text.replace("""      from: the concept the relationship goes from, by id
      to: the concept it goes to, by id
      type: the relationship's type
      evidence: an entry id that shows the link
""", "", 1).replace("    inputs: {work: relate}\n    parameters:\n", "    inputs: {work: relate}\n", 1), id="parameters"),
    pytest.param(lambda text: text.replace("  relate-concepts-prepared:\n    link-only: true\n", "  relate-concepts-prepared:\n", 1),
                 id="link-only"),
])
async def test_the_relate_session_catches_a_missing_declaration(corpus, session, today, omission):   # backlog 53 acceptance
    two_concepts(corpus)
    transcript = await session(["relate lazy-api to streaming as see-also; the evidence is docs:a.md"], "relate",
                               routing=ROUTE_RELATE, edit={"graph/relate": lambda _: NAMED}, topology=omission)
    assert not related_the_named_pair(corpus, transcript, today)


async def test_add_concept_in_a_session(corpus, session, today):   # E5 through the session
    transcript = await session(["add a concept called Lazy API", "1", "keep"], "add_concept",
                               routing=[[["enter", {"node": "add-concept", "inputs": {"label": "Lazy API"}}]]],
                               edit={"graph/add-concept": lambda turns: turns[1:]})   # given the label, it does not ask for it
    assert {"sequence": "add-concept", "inputs": {"label": "Lazy API"}, "end": "done"} in transcript
    assert nodes(transcript)[0] == "repo/prepare-base" and told_twice(transcript) == []
    assert len([t for t in told(transcript) if t.endswith("?") or "Keep, or change?" in t]) == 2
    graph = corpus.git("show", f"automated/corpus-refresh-test-add-concept-{today}:hiivmind-corpus-test/graph.yaml")
    assert "label: Lazy API" in graph


async def test_enhance_in_a_session(corpus_drafts, session, today):   # E1, E2 of the authoring design, through the session
    corpus_drafts.set_last_sha(corpus_drafts.upstream_head)
    transcript = await session(["deepen the corpus on new", "1"], "enhance",
                               routing=[[["enter", {"node": "enhance", "inputs": {"topic": "new"}}]]],
                               edit={"index/enhance": lambda turns: turns[1:]})   # given the topic, it does not ask for it
    assert {"sequence": "enhance", "inputs": {"topic": "new"}, "end": "done"} in transcript
    assert nodes(transcript)[:2] == ["repo/prepare-base", "sources/checkout"] and told_twice(transcript) == []
    assert told(transcript).count("These files on new have no entry:\n1. d.md\nWhich should I add?") == 1
    assert [e["outcome"] for e in transcript if e.get("node") == "repo/publish"] == ["committed"]   # the tail ran to the end
    entry = committed_entry(corpus_drafts, "enhance", today, "docs:d.md")
    assert entry is not None and entry["stale"] is False and entry["summary"] == "The file d.md, added by enhance."
