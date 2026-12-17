"""Failure issues of the scheduled runner (`deploy/issues.py`): opened, commented on, closed, and what a body leaves out
(spec §3.3; E2 to E4, E6, E9)."""

import json
from pathlib import Path

from tests.pass_fixture import run_pass

TITLE = "Scheduled refresh failed: a"
FAILED = {"end_state": "done", "facts": {"update_errors": ["frictionless-specs: branch main not found upstream"]}}


def _issue(lines: list[dict]) -> str:
    return next(line["issue"] for line in lines if line["event"] == "corpus_ended")


def _issue_calls(env) -> list[list[str]]:
    return [c for c in env.gh_calls() if c[0] in ("issue", "label") and c[:2] != ["issue", "list"]]


def test_a_failure_opens_a_labelled_issue(pass_env, capfd):
    pass_env.corpus("a", record=FAILED)
    code, lines = run_pass(pass_env, capfd, ("a", True))   # the URL `gh issue create` prints would fail a JSON parse
    calls = _issue_calls(pass_env)
    assert [c[:2] for c in calls] == [["label", "create"], ["issue", "create"]]
    assert calls[0][2:5] == ["corpus-maintenance", "--repo", "test/hiivmind-corpus-a"]
    create = calls[1]
    assert create[create.index("--title") + 1] == TITLE
    assert create[create.index("--label") + 1] == "corpus-maintenance"
    assert (_issue(lines), code) == ("opened", 1)


def test_a_repeat_failure_comments(pass_env, capfd):
    pass_env.corpus("a", record=FAILED)
    pass_env.issues = [{"number": 4, "title": "Scheduled refresh failed: ab"}, {"number": 7, "title": TITLE}]
    _, lines = run_pass(pass_env, capfd, ("a", True))
    assert [c[:3] for c in _issue_calls(pass_env)] == [["issue", "comment", "7"]]
    assert _issue(lines) == "commented"


def test_an_unlabelled_issue_with_the_title_is_reused(pass_env, capfd):
    """`gh issue list` is not filtered by label: an issue someone opened by hand with that title is the one."""
    pass_env.corpus("a", record=FAILED)
    pass_env.issues = [{"number": 9, "title": TITLE}]
    run_pass(pass_env, capfd, ("a", True))
    listing = next(c for c in pass_env.gh_calls() if c[:2] == ["issue", "list"])
    assert "--label" not in listing
    assert [c[:3] for c in _issue_calls(pass_env)] == [["issue", "comment", "9"]]


def test_success_closes_the_open_issue(pass_env, capfd):
    pass_env.corpus("a")
    pass_env.issues = [{"number": 7, "title": TITLE}]
    code, lines = run_pass(pass_env, capfd, ("a", True))
    [close] = _issue_calls(pass_env)
    run_id = next(line["run_id"] for line in lines if line["event"] == "corpus_ended")
    assert close[:3] == ["issue", "close", "7"]
    assert close[close.index("--comment") + 1] == f"Run {run_id} succeeded."
    assert (_issue(lines), code) == ("closed", 0)


def test_success_with_no_issue_calls_nothing(pass_env, capfd):
    pass_env.corpus("a")
    _, lines = run_pass(pass_env, capfd, ("a", True))
    assert _issue_calls(pass_env) == []
    assert _issue(lines) == "none"


def test_a_missing_settings_file_opens_no_issue(pass_env, capfd):
    _, lines = run_pass(pass_env, capfd, ("lancedb", True))
    assert [c for c in pass_env.gh_calls() if c[0] == "issue"] == []
    assert _issue(lines) == "none"


def test_the_body_leaves_out_content(pass_env, capfd):
    reason = "git push failed: " + "x" * 983
    pass_env.corpus("a", exit=1, record={
        "end_state": "failed", "summary": "SECRET summary",
        "failures": [{"node": "repo/publish", "outcome": "failed", "detail": "SECRET detail",
                      "outputs": {"reason": reason, "said": "SECRET reply"}}],
        "facts": {}, "notes": [],
    })
    run_pass(pass_env, capfd, ("a", True))
    [body] = pass_env.gh_bodies()
    run_dir = Path(pass_env.calls()[0]["run_dir"])
    assert "SECRET" not in body
    assert reason[:300] in body and reason[:301] not in body
    assert "repo/publish" in body and "failed" in body
    assert str(run_dir / "output.log") in body
    assert run_dir.name in body


def test_the_harness_reason_is_used_when_outputs_has_none(pass_env, capfd):
    pass_env.corpus("a", exit=1, record={
        "end_state": "failed", "facts": {}, "notes": [],
        "failures": [{"node": "sources/update", "outcome": "failed", "reason": "the model ended the node " + "y" * 400,
                      "outputs": {}}],
    })
    run_pass(pass_env, capfd, ("a", True))
    [body] = pass_env.gh_bodies()
    assert "sources/update" in body
    assert ("the model ended the node " + "y" * 400)[:300] in body
    assert "y" * 380 not in body


def test_error_fact_items_are_capped(pass_env, capfd):
    items = [f"source-{i}: gone" for i in range(14)] + ["z" * 500]
    pass_env.corpus("a", record={"end_state": "done", "facts": {"scans_failures": items}})
    run_pass(pass_env, capfd, ("a", True))
    [body] = pass_env.gh_bodies()
    assert "scans_failures" in body
    assert "source-9: gone" in body and "source-10: gone" not in body

    pass_env.corpus("b", record={"end_state": "done", "facts": {"scans_failures": ["z" * 500]}})
    run_pass(pass_env, capfd, ("b", True))
    long_body = pass_env.gh_bodies()[-1]
    assert json.dumps("z" * 500)[:300] in long_body and "z" * 300 not in long_body


def test_a_failing_gh_is_logged_and_the_run_goes_on(pass_env, capfd):
    pass_env.corpus("a", record=FAILED)
    pass_env.corpus("b")
    pass_env.environ["GH_STANDIN_FAIL"] = "issue create"
    code, lines = run_pass(pass_env, capfd, ("a", True), ("b", True))
    [failed] = [line for line in lines if line["event"] == "issue_failed"]
    assert (failed["settings"], failed["action"], failed["reason"]) == ("a", "create", "exit 1: boom")
    assert _issue(lines) == "failed"
    assert [c["settings"] for c in pass_env.calls()] == ["a", "b"]
    assert code == 1
