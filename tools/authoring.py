"""The authoring tools: the graph's overview and writes, relationship candidates, entry search, and which files have no entry.

Thin calls of `hiivmind_corpus_lib`, opened on the corpus of the settings. `add_concept` and `add_relationships` write in one
batch that adds no error to the graph, or write nothing; the graph's issues come back with what they did.
"""

import dataclasses
from pathlib import Path

from hiivmind_corpus_lib import Corpus
from hiivmind_corpus_lib.markdown import slug
from hiivmind_corpus_lib.schema import stamp

from .records import _plain


def _open(settings) -> Corpus:
    return Corpus.open(Path(settings.CORPUS_PATH).resolve())


def _issue(issue) -> dict:
    return {"severity": issue.severity, "rule": issue.rule, "detail": issue.detail}


def _relationship(rel) -> dict:
    return {"from": rel.from_, "type": rel.type, "to": rel.to, "origin": rel.origin, "evidence": rel.evidence}


def _write(result, state) -> dict:
    """A `GraphWrite` as the model reads it: `ok`, then each field that holds something. A write that went through records
    `graph_changes` and `graph_issues` in the node's outputs (P17)."""
    if result.ok:
        state.update({"graph_changes": {"concepts": list(result.concepts), "relationships": [list(r) for r in result.relationships]},
                      "graph_issues": [_issue(i) for i in result.issues]})
    out = {"concepts": list(result.concepts), "relationships": [list(r) for r in result.relationships],
           "existing": [list(r) for r in result.existing], "members": list(result.members),
           "issues": [_issue(i) for i in result.issues], "reason": result.reason, "errors": [_issue(i) for i in result.errors]}
    return {"ok": result.ok, **{k: v for k, v in out.items() if v}}


def _report(overview) -> str:
    """The overview as a person reads it (the plugin's `graph show`)."""
    def plural(n: int, one: str, many: str) -> str:
        return f"{n} {one if n == 1 else many}"

    lines = [f"Concepts ({len(overview.concepts)}):"]
    for c in overview.concepts:
        tags = f", tags: [{', '.join(c.tags)}]" if c.tags else ""
        lines.append(f"  {c.id} — {plural(c.entries, 'entry', 'entries')}{tags}")
    rels = overview.relationships
    lines.append(f"Relationships ({len(rels)})" + (":" if rels else ""))
    lines += [f"  {r.from_} → {r.to} ({r.type}) [{r.origin}]" for r in rels]
    meta = overview.meta
    when = stamp(meta.generated_at) if meta is not None and meta.generated_at is not None else "not recorded"
    lines.append(f"Generated: {when} | {plural(len(overview.concepts), 'concept', 'concepts')} | "
                 f"{plural(len(rels), 'relationship', 'relationships')}")
    return "\n".join(lines)


def graph_overview(settings, state) -> dict:
    """graph.yaml at a glance: its schema version, each concept (id, label, description, tags, and how many entries name
    it), each relationship (from, type, to, origin, evidence) and its meta. Records `concepts` and `relationships` (the
    counts) and `report` (the overview as a person reads it) in this node's outputs itself."""
    overview = _open(settings).graph.overview()
    state.update({"concepts": len(overview.concepts), "relationships": len(overview.relationships),
                  "report": _report(overview)})
    return _plain({
        "schema_version": overview.schema_version,
        "concepts": [dataclasses.asdict(c) for c in overview.concepts],
        "relationships": [_relationship(r) for r in overview.relationships],
        "meta": None if overview.meta is None else {k: v for k, v in dataclasses.asdict(overview.meta).items() if k != "extra"},
    })


def graph_writable(settings) -> bool:
    """True when the corpus has no graph.yaml, or its graph.yaml is schema version 2."""
    return _open(settings).graph.writable()


def concept_id(label: str, settings) -> dict:
    """The id a concept with this label gets, and whether graph.yaml has a concept with that id. Returns {id, exists}."""
    corpus = _open(settings)
    found = slug(label)
    return {"id": found, "exists": corpus.graph.exists() and found in (corpus.graph._load().concepts or {})}


def search_entries(query: str, settings, top_k: int = 15) -> list[dict]:
    """The index entries closest to `query` by meaning, best first: [{id, score, title}]. Needs the corpus's embeddings
    (embeddings_status `ready`)."""
    hits = _open(settings).search.entries(query, top_k=top_k, columns=("title",))
    return [{"id": h.id, "score": h.score, "title": h.fields.get("title")} for h in hits]


def add_concept(label: str, description: str, tags: list[str], entry_ids: list[str], settings, state) -> dict:
    """Add a concept, its id made from the label, with the entries `entry_ids` as its members; each member keeps the
    concepts it has. All or nothing, and nothing when the write would add an error to the graph. Returns {ok, concepts,
    members, issues} or {ok: false, reason, errors}; when it wrote, records `graph_changes` and `graph_issues` in this
    node's outputs itself."""
    return _write(_open(settings).graph.add_concept(label, description, tags, entry_ids), state)


def add_relationships(relationships: list[dict], settings, state) -> dict:
    """Add relationships between concepts, each {from, type, to, evidence?}, with origin manual. An end that is not a
    concept, or a type outside includes, depends-on, see-also, extends, contrast-with, refuses them all; one the graph
    has already is listed in `existing`. Returns {ok, relationships, existing, issues} or {ok: false, reason, errors};
    when it went through, records `graph_changes` and `graph_issues` in this node's outputs itself."""
    return _write(_open(settings).graph.add_relationships(relationships), state)


def relationship_candidates(settings) -> list[dict]:
    """Pairs of concepts that look related and are not: they share two tags or more, or their entries link to each other.
    Returns [{from, to, reasons}]."""
    return [{"from": c.from_, "to": c.to, "reasons": list(c.reasons)} for c in _open(settings).graph.relationship_candidates()]


def unindexed_files(source: str, paths: list[str], settings) -> dict:
    """Sort paths of a source, relative to its docs root, into those with no entry (`new`), those with one (`indexed`),
    and those in a section build.skip_sections leaves out (`skipped`)."""
    found = _open(settings).sources.unindexed(source, paths)
    return {"new": list(found.new), "indexed": list(found.indexed), "skipped": list(found.skipped)}
