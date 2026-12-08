"""The records tools (backlog 49): the corpus's document store, called as the harness calls a tool."""

import json

from hiivmind_corpus_lib.index import Entry

from tests.test_tools import tools

LINK = ["concept", "see-also", "lazy-api"]
LAZY = {"op": "create", "collection": "graph.concepts", "key": "lazy-api",
        "values": {"label": "Lazy API", "description": "Deferred execution", "tags": ["lazy"]}}


async def call(instance, corpus, name, **arguments):
    return await tools(instance, corpus.settings).call(name, arguments, {})


def test_corpus_apply_offers_the_fields_of_an_operation(instance, corpus):
    [spec] = [s for s in tools(instance, corpus.settings).specs() if s.name == "corpus_apply"]
    items = spec.schema["properties"]["operations"]["items"]
    operation = spec.schema["$defs"][items["$ref"].rsplit("/", 1)[1]] if "$ref" in items else items
    assert set(operation["properties"]) == {"op", "collection", "key", "values"}


async def test_apply_returns_what_it_did_or_why_it_did_nothing(instance, corpus):
    done = await call(instance, corpus, "corpus_apply", operations=[
        LAZY, {"op": "update", "collection": "index.entries", "key": "docs:a.md", "values": {"concepts": ["lazy-api"]}}])
    assert (done["ok"], done["applied"], set(done["changed"])) == (True, 2, {"graph.yaml", "index.yaml", "index.md"})
    assert await call(instance, corpus, "corpus_apply", operations=[LAZY]) == {
        "ok": False, "failed": 0, "reason": "graph.concepts: lazy-api exists"}
    assert corpus.entry("docs:a.md")["concepts"] == ["lazy-api"]


async def test_a_compound_key_from_json_is_a_list(instance, corpus):
    await call(instance, corpus, "corpus_apply", operations=[
        LAZY, {"op": "create", "collection": "graph.relationships", "key": LINK, "values": {}}])
    found = await call(instance, corpus, "corpus_get", collection="graph.relationships", key=LINK)
    assert found == {"found": True, "key": LINK,
                     "record": {"from": "concept", "to": "lazy-api", "type": "see-also", "origin": "manual"}}
    listed = await call(instance, corpus, "corpus_list", collection="graph.relationships")
    assert listed == {"records": [{"key": LINK, "record": found["record"]}]}


async def test_a_record_is_given_as_json(instance, corpus):
    found = await call(instance, corpus, "corpus_get", collection="index.entries", key="docs:a.md")
    assert found["found"] and json.loads(json.dumps(found)) == found
    assert found["record"]["last_indexed"].endswith("Z")
    assert await call(instance, corpus, "corpus_get", collection="graph.concepts", key="nope") == {"found": False}


async def test_validate_after_a_write(instance, corpus):
    assert (await call(instance, corpus, "corpus_validate"))["valid"] is True
    await call(instance, corpus, "corpus_apply", operations=[
        {"op": "update", "collection": "index.entries", "key": "docs:a.md", "values": {"concepts": ["nope"]}}])
    checked = await call(instance, corpus, "corpus_validate")
    assert checked["valid"] is False
    assert {"document": "graph", "rule": "dangling-concept", "severity": "error",
            "detail": "entry docs:a.md names concept `nope`, which graph.yaml lacks"} in checked["issues"]


async def test_an_explicitly_tagged_yaml_value_in_a_record_is_given_as_json(instance, corpus):
    corpus.add_entry(Entry(id="docs:tagged.md", source="docs", path="tagged.md", frontmatter={"flags": {"b", "a"}}))
    found = await call(instance, corpus, "corpus_get", collection="index.entries", key="docs:tagged.md")
    assert found["record"]["frontmatter"] == {"flags": ["a", "b"]}
    json.dumps(await call(instance, corpus, "corpus_list", collection="index.entries"))
