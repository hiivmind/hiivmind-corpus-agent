"""The nodes of the instance, run with the scripted backend: each node's contract."""

import re
from datetime import datetime, timezone

import yaml
from tests.helpers import ROOT


async def filled_procedure(instructions, node: str, inputs: dict) -> str:
    """The procedure of a node as the model reads it for these inputs: the instructions after the line that names the node.

    (The rules before it carry examples such as "Sources to update: not given", so only this part says what the node was given.)
    """
    sent = await instructions(node, inputs)
    _, _, procedure = sent.partition(f"# Procedure of the node that is running: `{node}`")
    assert procedure, "the instructions have no procedure line"
    return procedure


def test_scan_declares_its_contract(instance):
    node = instance.nodes["index/scan"]
    assert set(node.contract.inputs) == {"batch"}
    assert node.output_schemas["entries"]["type"] == "array"
    assert node.output_schemas["entries"]["items"]["required"] == [
        "path", "title", "summary", "tags", "keywords", "category",
    ]
    assert node.contract.exits == ("done", "failed") and node.context == "none"
    assert node.allowed_tools == ("files__read_text_file", "files__list_directory", "locate_files")


async def test_scan_contract(corpus_stale, run):
    assert (await run("index/scan", {"batch": {"source": "docs", "files": ["a.md"]}}))["outcome"] == "done"
    assert (await run("index/scan", {"batch": {"source": "docs", "files": ["a.md"]}}, case="scan_bad"))["reason"] == "invalid_output"   # an entry without summary, twice


async def test_scan_returns_the_entry_the_script_wrote_for_each_file(corpus_stale, run):
    result = await run("index/scan", {"batch": {"source": "docs", "files": ["a.md", "d.md"]}})
    entries = result["outputs"]["entries"]
    assert [e["path"] for e in entries] == ["a.md", "d.md"]
    assert all(set(e) == {"path", "title", "summary", "tags", "keywords", "category"} for e in entries)


async def test_scan_sends_back_a_category_outside_the_enum(corpus_stale, run):
    result = await run("index/scan", {"batch": {"source": "docs", "files": ["a.md"]}}, case="scan_bad_category")   # wrong twice
    assert result["outcome"] == "failed" and result["reason"] == "invalid_output"
    assert any("category" in e and "essay" in e for e in result["errors"])


async def test_scan_asks_for_six_fields(corpus_stale, instructions):
    text = await filled_procedure(instructions, "index/scan", {"batch": {"source": "docs", "files": ["a.md"]}})
    assert "locate_files" in text and "Entry Metadata Generation" in text
    for gone in ("content_type", "grep_hint", "headings"):
        assert gone not in text, gone


async def test_scan_takes_a_batch(corpus_stale, instructions):
    text = await filled_procedure(instructions, "index/scan", {"batch": {"source": "docs", "files": ["a.md", "b.md"]}})
    assert "'source': 'docs'" in text and "'files': ['a.md', 'b.md']" in text and "{{" not in text


# --- update-sources -----------------------------------------------------------------------------------------------------

def test_update_sources_declares_its_contract(instance):
    node = instance.nodes["sources/update"]
    assert set(node.contract.inputs) == {"sources"}
    assert set(node.contract.outputs) == {"sources", "index_changes", "removed_ids", "excluded_paths", "update_errors"}
    assert node.output_schemas["excluded_paths"] == {"type": "array", "items": {"type": "string"}}
    source = node.output_schemas["sources"]["items"]
    assert source["required"] == ["id", "type", "status", "old_sha", "new_sha", "files_changed"]
    assert source["properties"]["status"]["enum"] == ["current", "updated", "failed", "skipped-manual"]
    assert node.output_schemas["index_changes"]["required"] == ["added", "modified", "removed", "stale_entries"]
    assert node.contract.exits == ("updated", "current", "declined", "failed") and node.context == "none"
    assert node.allowed_tools == ("shell__run", "files__read_text_file", "source_freshness", "apply_source_update", "drop_missing")
    assert [p.tool for p in node.preconditions] == ["index_is_v2", "corpus_ready", "begin_update"]


def test_update_sources_edits_no_yaml_by_text(instance):          # CRP-4
    tools = instance.nodes["sources/update"].allowed_tools
    assert "files__edit_file" not in tools and "files__write_file" not in tools and "reference" not in tools
    assert {"source_freshness", "apply_source_update", "drop_missing"} <= set(tools)


async def test_update_sources_applies_a_change_through_the_tool(corpus, run):     # INS-11
    result = await run("sources/update", {"sources": "all"})
    assert result["outcome"] == "updated"
    assert result["outputs"] == {
        "sources": [{"id": "docs", "type": "git", "status": "updated", "old_sha": corpus.first_sha[:7], "new_sha": corpus.upstream_head[:7], "files_changed": 3}],
        "update_errors": [],
        "index_changes": {"added": 1, "modified": 1, "removed": 1, "stale_entries": ["docs:a.md", "docs:d.md"]},
        "removed_ids": ["docs:c.md"], "excluded_paths": [],
    }
    ids = [e["id"] for e in yaml.safe_load((corpus.path / "index.yaml").read_text())["entries"]]
    assert "docs:c.md" not in ids and corpus.entry("docs:a.md")["stale"] is True and corpus.entry("docs:d.md")["summary"] == "Pending re-scan"
    assert yaml.safe_load((corpus.path / "config.yaml").read_text())["sources"][0]["last_commit_sha"] == corpus.upstream_head


async def test_update_sources_names_the_diff_and_listing_commands(corpus, instructions):
    text = await filled_procedure(instructions, "sources/update", {"sources": "all"})
    for needed in ("diff --name-status -z --no-renames", "ls-tree -r -z --name-only HEAD", ".changes", ".listing", ":(literal)"):
        assert needed in text, needed
    assert "excluded-by-config" not in text and "render-index" not in text


async def test_update_sources_exit_omits_the_recorded_outputs(corpus, instructions):
    text = await filled_procedure(instructions, "sources/update", {"sources": "all"})
    assert "`sources` and `update_errors` only" in text
    assert "`index_changes`, `removed_ids` and `excluded_paths`" in text and "record" in text


async def test_update_sources_skips_a_source_with_no_clone_when_dropping(corpus, instructions):     # Review Focus 4
    text = await filled_procedure(instructions, "sources/update", {"sources": "all"})
    phase5 = text[text.index("## Phase 5"):]
    assert 0 < phase5.index("rev-parse HEAD") < phase5.index("ls-tree")
    assert "leave the source alone" in phase5 and phase5.index("leave the source alone") < phase5.index("ls-tree")


async def test_update_sources_procedure_is_filled_with_the_corpus_and_the_sources(corpus, instructions):
    text = await filled_procedure(instructions, "sources/update", {"sources": "all"})
    assert f"Corpus: {corpus.path}." in text and "Sources to update: all." in text and "{{" not in text
    assert "git ls-remote" in text   # the upstream-head include, filled


async def test_update_sources_keeps_the_recipe_for_git_sources(corpus, instructions):
    """The steps for a git source keep the node's constraints in its words (the task's git constraints), the fragment's
    included."""
    text = await filled_procedure(instructions, "sources/update", {"sources": "all"})
    assert "git clone --filter=blob:none --sparse --depth=50" in text and "/.source/" in text
    assert "sparse-checkout set --skip-checks '<docs_root>'" in text   # atproto's docs_root is `src/app/[locale]`
    assert 0 < text.index("--shallow-since") < text.index("--unshallow")
    assert "Never use the GitHub compare API" in text
    assert "is not handled by this instance yet" in text


def test_update_sources_loops_over_sources_by_their_checkout_not_their_status():   # final review 1
    """A source is `updated` only after `apply_source_update` (step 13), so Phase 3's loop walks the todo list and marks an item done once checked out."""
    steps = {int(n): line for n, line in re.findall(r"(?m)^(\d+)\. (.*)$", (ROOT / "nodes" / "sources" / "update.md").read_text())}
    assert "the todo list" in steps[10] and "updated" not in steps[10]
    assert "checked out" in steps[11] and "is now checked out" in (ROOT / "includes" / "sources" / "git.md").read_text()
    assert "checked out" in steps[12] and "updated" not in steps[12]


def test_a_node_that_fails_on_purpose_names_the_error_in_its_error_list():   # final review 2: `reason` is not a declared output
    for node, errors in (("index/merge-scans", "index_errors"), ("graph/assign-concepts", "concept_errors")):
        text = (ROOT / "nodes" / f"{node}.md").read_text()
        for line in text.splitlines():
            if "EXIT `failed`" in line and not line.startswith("|"):
                assert f"`{errors}`" in line, f"{node}: {line}"


# --- checkout-sources, status, migrate, graph-validate -------------------------------------------------------------------

def test_checkout_sources_declares_its_contract(instance):
    node = instance.nodes["sources/checkout"]
    assert set(node.contract.inputs) == set() and set(node.contract.outputs) == {"checkouts", "checkout_errors"}
    assert node.output_schemas["checkouts"]["items"]["required"] == ["id", "status"]
    assert node.output_schemas["checkouts"]["items"]["properties"]["status"]["enum"] == ["checked-out", "failed"]
    assert node.contract.exits == ("done", "failed") and node.context == "none"
    assert node.allowed_tools == ("shell__run", "files__read_text_file")


def test_status_declares_its_contract(instance):
    node = instance.nodes["corpus/report-status"]
    assert set(node.contract.inputs) == set()
    assert set(node.contract.outputs) == {"sources", "index_format", "stale_count", "embeddings_lag", "refresh_needed", "status_errors"}
    assert node.contract.exits == ("current", "stale", "failed") and node.context == "none"
    assert node.allowed_tools == ("shell__run", "files__read_text_file", "corpus_status")
    assert node.output_schemas["sources"]["items"]["properties"]["freshness"]["enum"] == ["current", "behind", "unknown", "manual"]
    assert node.output_schemas["stale_count"]["type"] == ["integer", "null"]


def test_migrate_declares_its_contract(instance):
    node = instance.nodes["index/migrate"]
    assert set(node.contract.inputs) == set()
    assert set(node.contract.outputs) == {"migrated", "migrate_skipped", "strategy", "sections", "migrate_errors"}
    assert node.contract.exits == ("migrated", "failed") and node.allowed_tools == ("migrate_index",) and node.context == "none"


def test_graph_validate_declares_its_contract(instance):
    node = instance.nodes["graph/validate"]
    assert set(node.contract.inputs) == set() and set(node.contract.outputs) == {"concepts", "relationships", "issues", "valid"}
    assert node.contract.exits == ("valid", "invalid", "failed") and node.allowed_tools == ("validate_graph",) and node.context == "none"


def test_excluded_paths_is_a_declared_input_of_the_fragment_and_of_publish(instance):     # INS-14
    assert "excluded_paths" in instance.topology.fragments["enrich-and-publish"].inputs
    assert "excluded_paths" in instance.nodes["repo/publish"].contract.inputs


async def test_update_sources_and_checkout_sources_include_the_git_fragment(corpus, instructions):
    for node, inputs in (("sources/update", {"sources": "all"}), ("sources/checkout", {})):
        text = await filled_procedure(instructions, node, inputs)
        assert "git clone --filter=blob:none --sparse --depth=50" in text and "{{" not in text, node
        assert "checkout -q -B <branch> <commit>" in text and "--unshallow" in text, node


async def test_checkout_sources_checks_out_the_indexed_commit(corpus, run):
    result = await run("sources/checkout", {})
    assert result["outcome"] == "done" and result["outputs"]["checkouts"] == [{"id": "docs", "status": "checked-out"}]
    assert corpus.git("-C", str(corpus.path / ".source" / "docs"), "rev-parse", "HEAD") == corpus.first_sha


async def test_checkout_sources_checks_out_a_short_sha(corpus, run):                     # Review Focus 4: htmx's 749d5f2
    corpus.set_last_sha(corpus.first_sha[:7])
    assert (await run("sources/checkout", {}))["outcome"] == "done"
    assert corpus.git("-C", str(corpus.path / ".source" / "docs"), "rev-parse", "HEAD") == corpus.first_sha


async def test_status_exits_stale_with_the_outputs_the_tool_recorded(corpus, run):      # CJW-7
    result = await run("corpus/report-status", {})
    assert result["outcome"] == "stale"
    outputs = result["outputs"]
    assert outputs["refresh_needed"] is True and outputs["sources"] == [{"id": "docs", "type": "git", "freshness": "behind"}]
    assert outputs["stale_count"] == 0 and outputs["index_format"] == "v2" and outputs["status_errors"] == []


async def test_migrate_node_records_the_migration(corpus_v1_bullets, run):              # example 7e
    result = await run("index/migrate", {})
    assert result["outcome"] == "migrated"
    assert result["outputs"] == {"migrated": 2, "migrate_skipped": [], "strategy": "single", "sections": []}


async def test_migrate_node_reports_a_refusal(corpus_v1_bullets, run):                  # example 7
    corpus_v1_bullets.write("sections/extra.md", "See `docs:c.md`.\n")
    corpus_v1_bullets._save("test: an id the parser does not read")
    result = await run("index/migrate", {}, case="migrate_lost")
    assert result["outcome"] == "failed" and result["outputs"] == {"migrate_errors": ["ids lost in migration: docs:c.md"]}
    assert corpus_v1_bullets.git("status", "--porcelain") == ""


async def test_graph_validate_records_the_issues(corpus, run):
    corpus.write("graph.yaml", (corpus.path / "graph.yaml").read_text().replace("concepts:\n", 'concepts:\n  lonely:\n    label: "Lonely"\n    description: "Named by no entry"\n'))
    result = await run("graph/validate", {})
    assert result["outcome"] == "valid" and result["outputs"]["valid"] is True
    assert [(i["rule"], i["severity"]) for i in result["outputs"]["issues"]] == [("orphan-concept", "warning")]


# --- index ------------------------------------------------------------------------------------------------------------

def test_index_declares_its_contract(instance):
    node = instance.nodes["index/merge-scans"]
    assert set(node.contract.inputs) == {"scans", "scans_failures"}
    assert set(node.contract.outputs) == {"enriched_ids", "skipped_entries", "index_errors"}
    assert node.contract.exits == ("done", "failed") and node.allowed_tools == ("merge_scans",)


async def test_index_merges_through_merge_scans(corpus, run):
    await run("sources/update", {"sources": "all"})   # a.md and d.md stale
    scanned = (await run("index/scan", {"batch": {"source": "docs", "files": ["a.md", "d.md"]}}))["outputs"]
    result = await run("index/merge-scans", {"scans": [scanned], "scans_failures": []})
    assert result["outcome"] == "done" and result["outputs"]["enriched_ids"] == ["docs:a.md", "docs:d.md"]
    a = corpus.entry("docs:a.md")
    assert a["stale"] is False and a["summary"] == "The file a.md, changed in the second commit."
    assert corpus.entry("docs:d.md")["summary"] == "The file d.md, added in the second commit."


async def test_the_index_procedure_shows_the_model_no_scan(corpus, instructions):
    text = await filled_procedure(instructions, "index/merge-scans", {"scans": [{"entries": [{"path": "secret-path.md"}]}], "scans_failures": []})
    assert "secret-path.md" not in text   # CRP-5: the scans reach merge_scans as facts only


# --- concepts, verify, embed -------------------------------------------------------------------------------------------

def test_concepts_declares_its_contract(instance):
    node = instance.nodes["graph/assign-concepts"]
    assert set(node.contract.inputs) == {"enriched_ids"}
    assert set(node.contract.outputs) == {"concepts_assigned", "new_concept_candidates", "concept_errors"}
    assert node.output_schemas["new_concept_candidates"]["items"]["required"] == ["label", "evidence"]
    assert node.contract.exits == ("done", "failed") and "files__edit_file" not in node.allowed_tools and "set_concepts" in node.allowed_tools


async def test_concepts_writes_through_set_concepts(corpus_stale, run):
    corpus_stale.set_concepts("docs:a.md", [])
    result = await run("graph/assign-concepts", {"enriched_ids": ["docs:a.md"]})
    assert result["outcome"] == "done" and result["outputs"]["concepts_assigned"] == 1
    assert corpus_stale.entry("docs:a.md")["concepts"] == ["concept"]
    utc_today = datetime.now(timezone.utc).date().isoformat()   # the tools stamp `meta` in UTC
    assert yaml.safe_load((corpus_stale.path / "index.yaml").read_text())["meta"]["generated_at"].startswith(utc_today)


def test_concepts_keeps_the_matching_rules():
    text = (ROOT / "nodes" / "graph" / "assign-concepts.md").read_text()
    assert "Do not write them to `graph.yaml`" in text and "at least two tag overlaps" in text
    assert "directory groups, one for each directory" in text and "directory `.`" in text


def test_verify_declares_its_contract(instance):
    node = instance.nodes["index/verify"]
    assert set(node.contract.inputs) == {"enriched_ids"} and set(node.contract.outputs) == {"verification", "verify_errors"}
    assert node.output_schemas["verification"]["required"] == ["sampled", "failed", "drift_entries"]
    assert node.contract.exits == ("done", "failed") and {"verify_previews", "set_summary"} <= set(node.allowed_tools)


async def test_verify_replaces_a_drifting_summary_through_set_summary(corpus_stale, run):
    result = await run("index/verify", {"enriched_ids": ["docs:a.md"]})
    assert result["outcome"] == "done" and result["outputs"]["verification"] == {"sampled": 1, "failed": 1, "drift_entries": ["docs:a.md"]}
    assert corpus_stale.entry("docs:a.md")["summary"] == "The file a.md, as it reads now: changed."
    assert "The file a.md, as it reads now: changed." in (corpus_stale.path / "index.md").read_text()


def test_verify_keeps_the_sample_of_ten():
    assert "Take the first ten target entries" in (ROOT / "nodes" / "index" / "verify.md").read_text()


def test_embed_declares_its_contract(instance):
    node = instance.nodes["embeddings/embed"]
    assert set(node.contract.inputs) == set() and set(node.contract.outputs) == {"embeddings", "embeddings_lag", "embed_errors"}
    assert node.output_schemas["embeddings"]["enum"] == ["updated", "skipped", "no-model", "not-installed", "deferred"]
    assert node.contract.exits == ("done", "deferred", "failed")
    assert {"embeddings_status", "stale_entries", "embed", "embeddings_lag"} <= set(node.allowed_tools)


async def test_embed_with_no_lance_directory_is_skipped(corpus, run):
    result = await run("embeddings/embed", {})
    assert result["outcome"] == "done" and result["outputs"] == {"embeddings": "skipped", "embeddings_lag": None, "embed_errors": []}


async def test_embed_defers_while_entries_are_stale(corpus_stale, run):
    (corpus_stale.path / "index-embeddings.lance").mkdir()
    result = await run("embeddings/embed", {}, case="embed_deferred")
    assert result["outcome"] == "deferred" and result["outputs"]["embeddings"] == "deferred"


def test_embed_names_the_four_states():
    text = (ROOT / "nodes" / "embeddings" / "embed.md").read_text()
    for state in ("`absent`", "`ready`", "`no-model`", "`not-installed`"):
        assert state in text, state
    assert "detect.py" not in text and "anything else" not in text and "Never download the model" in text
    assert text.index("`stale_entries`") < text.index("CALL `embed`")   # stale entries are never embedded


# --- every node -------------------------------------------------------------------------------------------------------

def test_no_node_lists_reference(instance):    # INS-12
    for name, node in instance.nodes.items():
        assert "reference" not in node.allowed_tools, name
    for path in sorted((ROOT / "nodes").rglob("*.md")):
        assert "CALL `reference`" not in path.read_text(), path


def test_no_node_renders_the_index(instance):
    for path in sorted((ROOT / "nodes").rglob("*.md")):
        text = path.read_text()
        assert "render-index" not in text and "index.md not rendered" not in text, path
    for name in ("index/merge-scans", "graph/assign-concepts", "index/verify"):
        assert "shell__run" not in instance.nodes[name].allowed_tools, name


def test_no_node_loads_a_reference_file():
    for node in sorted((ROOT / "nodes").rglob("*.md")):
        text = node.read_text()
        assert "reference/" not in text and "scripts/" not in text and "CALL `load`" not in text, node


# --- prepare-base, check-upstream ---------------------------------------------------------------------------------------

def test_prepare_base_declares_its_contract(instance):
    node = instance.nodes["repo/prepare-base"]
    assert set(node.contract.inputs) == set() and set(node.contract.outputs) == set()
    assert node.contract.exits == ("prepared", "failed") and node.allowed_tools == ("shell__run",)


def test_check_upstream_declares_its_contract(instance):
    node = instance.nodes["sources/check-upstream"]
    assert set(node.contract.inputs) == set() and set(node.contract.outputs) == set()
    assert node.contract.exits == ("behind", "current", "failed") and node.allowed_tools == ("shell__run", "files__read_text_file", "corpus_status")


async def test_prepare_base_names_its_commands(corpus, instructions):
    text = await filled_procedure(instructions, "repo/prepare-base", {})
    for command in ("status --porcelain", "checkout main", "fetch --prune origin", "merge --ff-only origin/main", "rev-list --count origin/main..HEAD"):
        assert command in text
    assert "timeout" not in text and "{{" not in text


async def test_prepare_base_prepares_a_clean_clone(corpus, run):
    assert (await run("repo/prepare-base", {}))["outcome"] == "prepared"


async def test_prepare_base_refuses_a_base_ahead_of_origin(corpus, run):   # the library's regression: the publish branch would carry the commit
    corpus.make_ahead()
    result = await run("repo/prepare-base", {}, case="ahead")
    assert result["outcome"] == "failed" and "1 commit" in result["outputs"]["reason"]
    assert corpus.git("rev-list", "--count", "origin/main..main") == "1"   # the real command printed 1; nothing moved


async def test_prepare_base_leaves_the_clone_on_the_base_branch_fast_forwarded(corpus, run):
    corpus.git("checkout", "-q", "-b", "side")
    sha = corpus.advance_origin()
    assert (await run("repo/prepare-base", {}))["outcome"] == "prepared"
    assert corpus.git("branch", "--show-current") == "main" and corpus.git("rev-parse", "HEAD") == sha


async def test_the_head_check_is_one_include(corpus, instructions):
    text = await filled_procedure(instructions, "sources/check-upstream", {})
    assert "git ls-remote" in text and "refs/heads/" in text and "{{" not in text


async def test_check_upstream_exits_behind_when_the_source_is_behind(corpus, run):
    assert (await run("sources/check-upstream", {}))["outcome"] == "behind"


async def test_the_head_check_reads_stdout_and_an_empty_one_is_an_error(corpus, instructions):
    text = await filled_procedure(instructions, "sources/check-upstream", {})
    assert "STDOUT" in text and "no such branch" in text and "stderr" in text


def test_show_declares_its_contract(instance):   # backlog 46
    node = instance.nodes["graph/show"]
    assert set(node.contract.outputs) == {"concepts", "relationships", "report"}
    assert node.contract.exits == ("shown", "failed") and node.allowed_tools == ("graph_overview",)


def test_add_concept_declares_its_contract_and_never_writes_yaml_itself(instance):   # AUTH-1
    node = instance.nodes["graph/add-concept"]
    assert set(node.contract.inputs) == {"label"} and set(node.contract.outputs) == {"graph_changes", "graph_issues"}
    assert node.contract.exits == ("added", "declined", "failed")
    assert [c.tool for c in node.preconditions] == ["graph_writable"]
    assert not {"files__write_file", "files__edit_file", "shell__run", "corpus_apply"} & set(node.allowed_tools)


async def test_add_concept_on_a_v1_graph_stops_at_its_precondition(corpus, run):   # E11
    graph = corpus.path / "graph.yaml"
    graph.write_text(graph.read_text().replace("schema_version: 2", "schema_version: 1"))
    before = graph.read_text()
    result = await run("graph/add-concept", {"label": "Lazy API"})
    assert result["outcome"] == "failed" and result["message"] == "graph.yaml is schema version 1: migrate it first"
    assert graph.read_text() == before


async def test_an_existing_concept_ends_declined(corpus, run):   # E6
    before = (corpus.path / "graph.yaml").read_text()
    result = await run("graph/add-concept", {"label": "Concept"}, case="concept_exists", answers=["stop"])
    assert result["outcome"] == "declined" and len(result["asked"]) == 1
    assert (corpus.path / "graph.yaml").read_text() == before


def test_relate_declares_its_contract(instance):
    node = instance.nodes["graph/relate"]
    assert set(node.contract.inputs) == {"from", "to", "type", "evidence"}
    assert set(node.contract.outputs) == {"graph_changes", "graph_issues"}
    assert node.contract.exits == ("related", "nothing-to-relate", "declined", "failed")
    assert [c.tool for c in node.preconditions] == ["graph_exists", "graph_writable"]
    assert not {"files__write_file", "files__edit_file", "shell__run", "corpus_apply"} & set(node.allowed_tools)


async def test_relate_refuses_an_unknown_concept_and_writes_nothing(corpus, run):   # E8
    before = (corpus.path / "graph.yaml").read_text()
    result = await run("graph/relate", {"from": "concept", "to": "streaming", "type": "see-also"}, case="relate_unknown")
    assert result["outcome"] == "declined"
    assert (corpus.path / "graph.yaml").read_text() == before


async def test_relate_without_a_graph_stops_at_its_precondition(corpus, run):
    (corpus.path / "graph.yaml").unlink()
    result = await run("graph/relate", {})
    assert result["outcome"] == "failed" and result["message"] == "The corpus has no graph.yaml."


def test_enhance_declares_its_contract(instance):   # AUTH-1
    node = instance.nodes["index/enhance"]
    assert set(node.contract.inputs) == {"topic", "sources"}
    assert set(node.contract.outputs) == {"added_ids", "searched", "skipped_paths"}
    assert node.contract.exits == ("added", "nothing-found", "declined", "failed")
    assert not {"files__write_file", "files__edit_file", "add_concept"} & set(node.allowed_tools)


async def test_enhance_with_nothing_new_writes_nothing(corpus_stale, run):   # E3
    before = (corpus_stale.path / "index.yaml").read_text()
    result = await run("index/enhance", {"topic": "version", "sources": "all"}, case="enhance_nothing")
    assert result["outcome"] == "nothing-found" and result["asked"] == []
    assert (corpus_stale.path / "index.yaml").read_text() == before
