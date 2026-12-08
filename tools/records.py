"""The records tools: the corpus's document store (`hiivmind_corpus_lib.records`), opened on the corpus of the settings.

A collection is `index.entries` (keyed by id), `graph.concepts` (by concept id) or `graph.relationships` (by
`[from, type, to]`). `corpus_apply` writes all of its operations or none and does not check the graph; a node that
writes calls `corpus_validate` after and decides what to do with what it finds.
"""

import dataclasses
from datetime import datetime
from pathlib import Path

from agent_tools.records import Operation
from hiivmind_corpus_lib.records import CORPUS
from hiivmind_corpus_lib.schema import stamp


def _root(settings) -> Path:
    return Path(settings.CORPUS_PATH).resolve()


def _plain(value):
    """`value` as JSON: a timestamp stamped, a tuple a list, a set a sorted list; any other value YAML's explicit tags
    can give (`!!binary`, say) as its text, so the harness can always show the result."""
    if isinstance(value, datetime):
        return stamp(value)
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_plain(v) for v in value), key=str)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def corpus_get(collection: str, key: str | list[str], settings) -> dict:
    """One record of a collection (index.entries, graph.concepts, graph.relationships) by its key; a relationship's
    key is [from, type, to]. Returns {found: true, key, record} or {found: false}."""
    record = CORPUS.get(_root(settings), collection, key)
    return {"found": False} if record is None else {"found": True, "key": _plain(key), "record": _plain(record)}


def corpus_list(collection: str, settings) -> dict:
    """Every record of a collection (index.entries, graph.concepts, graph.relationships) with its key, in file order."""
    return {"records": [{"key": _plain(key), "record": _plain(record)} for key, record in CORPUS.list(_root(settings), collection)]}


def corpus_apply(operations: list[Operation], settings) -> dict:
    """Create, update or delete records, all or none. create: a new record from values (a new entry needs only source and
    path; a relationship's key fields come from its key). update: only the fields named in values change; a key field
    cannot. delete: removes the record. Returns {ok, applied, changed} or {ok: false, failed: <index>, reason}. Does not
    check the graph: call corpus_validate after."""
    applied = CORPUS.apply(_root(settings), operations)
    if applied.ok:
        return {"ok": True, "applied": applied.applied, "changed": list(applied.changed)}
    return {"ok": False, "failed": applied.failed, "reason": applied.reason}


def corpus_validate(settings) -> dict:
    """Check graph.yaml and the concepts index.yaml names against the graph rules. Returns {valid (no issue is an error),
    issues: [{document, rule, severity, detail}]}."""
    issues = CORPUS.validate(_root(settings))
    return {"valid": not any(i.severity == "error" for i in issues), "issues": [dataclasses.asdict(i) for i in issues]}
