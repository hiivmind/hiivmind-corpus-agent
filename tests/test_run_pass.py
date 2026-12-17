"""The scheduled runner (`deploy/run_pass.py`): preflight, the corpus loop, cleaning a clone, judging a job, timeouts
and stdout. The spec is the scheduled maintenance design; E-numbers are its behaviour examples."""

import fcntl
import json
import re
from pathlib import Path

import pytest

from deploy import run_pass as runner
from tests.pass_fixture import run_pass

MALFORMED = "schedule: corpora must be a list of {settings, enabled}"


def _ended(lines: list[dict]) -> dict[str, dict]:
    return {line["settings"]: line for line in lines if line["event"] == "corpus_ended"}


def _alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0]
    except OSError:
        return False
    return state != "Z"


# --- preflight (E5, E7, MNT-8) ---------------------------------------------------------------------------------------

def test_refuses_a_second_run_while_the_lock_is_held(pass_env, capfd):
    pass_env.corpus("a")
    with open(pass_env.state / "pass.lock", "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        code, lines = run_pass(pass_env, capfd, ("a", True))
    assert code == 2
    assert [(line["event"], line["reason"]) for line in lines] == [
        ("pass_refused", f"another run holds {pass_env.state / 'pass.lock'}")
    ]
    assert pass_env.calls() == []


def test_a_stale_lock_file_does_not_block(pass_env, capfd):
    (pass_env.state / "pass.lock").write_text("")
    code, lines = run_pass(pass_env, capfd)
    assert code == 0
    assert lines[0]["event"] == "pass_started"


def test_refuses_without_gh_token(pass_env, capfd):
    del pass_env.environ["GH_TOKEN"]
    code, lines = run_pass(pass_env, capfd)
    assert (code, lines[-1]["event"], lines[-1]["reason"]) == (2, "pass_refused", "GH_TOKEN is not set")


def test_refuses_a_missing_schedule(pass_env, capfd):
    code, lines = pass_env.run(capfd)
    assert (code, lines[-1]["reason"]) == (2, f"no schedule at {pass_env.schedule}")


@pytest.mark.parametrize("text", [
    "corpora: polars\n",
    "corpora:\n  - {settings: polars}\n",
    "corpora:\n  - {settings: polars, enabled: \"yes\"}\n",
    "- {settings: polars, enabled: true}\n",
])
def test_refuses_a_malformed_schedule(pass_env, capfd, text):
    pass_env.schedule.write_text(text)
    code, lines = pass_env.run(capfd)
    assert (code, lines[-1]["event"], lines[-1]["reason"]) == (2, "pass_refused", MALFORMED)
    assert pass_env.calls() == []


def test_refuses_a_corpus_listed_twice(pass_env, capfd):
    code, lines = run_pass(pass_env, capfd, ("polars", True), ("polars", False))
    assert (code, lines[-1]["reason"]) == (2, "schedule: polars is listed twice")


def test_refuses_a_bad_timeout(pass_env, capfd):
    pass_env.environ["CORPUS_TIMEOUT"] = "2 hours"
    code, lines = run_pass(pass_env, capfd)
    assert (code, lines[-1]["reason"]) == (2, "CORPUS_TIMEOUT must be like 2h, 90m or 600s")


def test_every_stdout_line_has_ts_event_and_pass_id(pass_env, capfd):
    code, lines = run_pass(pass_env, capfd, ("off", False))
    assert code == 0
    assert [line["event"] for line in lines] == ["pass_started", "pass_ended"]
    assert lines[0]["corpora"] == []
    assert (lines[1]["succeeded"], lines[1]["failed"]) == (0, 0)
    for line in lines:
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", line["ts"])
        assert re.fullmatch(r"pass-\d{8}T\d{6}Z", line["pass_id"])


# --- the loop (MNT-1 to MNT-4, E13, E14) -----------------------------------------------------------------------------

def test_runs_each_enabled_corpus_in_order_and_goes_on_after_a_failure(pass_env, capfd):
    pass_env.corpus("a", exit=1, record={"end_state": "failed", "facts": {}, "notes": [], "failures": []})
    pass_env.corpus("b")
    pass_env.corpus("c")
    code, lines = run_pass(pass_env, capfd, ("a", True), ("b", False), ("c", True))
    assert [call["settings"] for call in pass_env.calls()] == ["a", "c"]
    assert [(line["event"], line.get("settings")) for line in lines] == [
        ("pass_started", None), ("corpus_started", "a"), ("corpus_ended", "a"),
        ("corpus_started", "c"), ("corpus_ended", "c"), ("pass_ended", None),
    ]
    assert (lines[-1]["succeeded"], lines[-1]["failed"], code) == (1, 1, 1)


def test_job_gets_the_clone_push_and_run_dir(pass_env, capfd):
    pass_env.corpus("polars", repo="test/hiivmind-corpus-data", corpus_dir="hiivmind-corpus-polars")
    code, _ = run_pass(pass_env, capfd, ("polars", True))
    [call] = pass_env.calls()
    assert code == 0
    assert call["corpus_path"] == str(pass_env.clone("hiivmind-corpus-data") / "hiivmind-corpus-polars")
    assert call["params"]["PUSH"] == "true"
    run_dir = Path(call["run_dir"])
    assert run_dir.parent == pass_env.state / "runs"
    assert re.fullmatch(r"refresh-polars-\d{8}T\d{6}Z", run_dir.name)


def test_clones_a_missing_repo_once_for_its_corpora(pass_env, capfd):
    pass_env.corpus("polars", repo="test/hiivmind-corpus-data", corpus_dir="hiivmind-corpus-polars")
    pass_env.corpus("ibis", repo="test/hiivmind-corpus-data", corpus_dir="hiivmind-corpus-ibis")
    code, _ = run_pass(pass_env, capfd, ("polars", True), ("ibis", True))
    assert code == 0
    assert [c[:3] for c in pass_env.gh_calls() if c[:2] == ["repo", "clone"]] == [
        ["repo", "clone", "test/hiivmind-corpus-data"]
    ]
    assert [Path(c["corpus_path"]).name for c in pass_env.calls()] == ["hiivmind-corpus-polars", "hiivmind-corpus-ibis"]


def test_cleans_a_dirty_clone_before_the_job(pass_env, capfd):
    pass_env.corpus("a")
    run_pass(pass_env, capfd, ("a", True))   # the first run clones
    clone = pass_env.clone("hiivmind-corpus-a")
    runner._git(clone, "checkout", "-q", "-b", "automated/x")
    (clone / "README.md").write_text("changed\n")
    (clone / "untracked.txt").write_text("left behind\n")
    (clone / ".git" / "index.lock").write_text("")
    source_git = clone / ".source" / "s" / ".git"
    source_git.mkdir(parents=True)
    (source_git / "shallow.lock").write_text("")
    (clone / ".source" / "s" / "keep").write_text("kept\n")

    code, _ = run_pass(pass_env, capfd, ("a", True))
    second = pass_env.calls()[-1]
    assert code == 0
    assert (second["branch"], second["git_status"]) == ("main", "")
    assert not (clone / ".git" / "index.lock").exists()
    assert not (source_git / "shallow.lock").exists()
    assert (clone / ".source" / "s" / "keep").exists()


# --- judging (MNT-5, E2, E6, E8) ---------------------------------------------------------------------------------------

def test_exit_zero_with_an_error_fact_is_a_failure(pass_env, capfd):
    pass_env.corpus("a", record={"end_state": "done", "facts": {"update_errors": ["x"], "index_errors": []}})
    code, lines = run_pass(pass_env, capfd, ("a", True))
    ended = _ended(lines)["a"]
    assert (ended["result"], ended["exit"], ended["error_facts"], code) == ("failed", 0, ["update_errors"], 1)


def test_stopped_is_a_failure(pass_env, capfd):
    pass_env.corpus("a", record={"end_state": "stopped", "facts": {}})
    code, lines = run_pass(pass_env, capfd, ("a", True))
    assert (_ended(lines)["a"]["result"], code) == ("failed", 1)


@pytest.mark.parametrize("job", [{"record": None}, {"record_raw": "{"}])
def test_no_record_is_a_failure(pass_env, capfd, job):
    pass_env.corpus("a", **job)
    code, lines = run_pass(pass_env, capfd, ("a", True))
    ended = _ended(lines)["a"]
    assert (ended["result"], ended["run_id"], ended["end_state"], code) == ("failed", None, None, 1)


def test_corpus_ended_fields(pass_env, capfd):
    pass_env.corpus("a", record={
        "end_state": "done",
        "facts": {"pr_url": "https://github.com/test/a/pull/7", "update_errors": []},
        "notes": [
            {"model_calls": 3, "usage": {"sent": 100, "cache_read": None, "cache_written": None}},
            {"model_calls": 11, "usage": {"sent": 200, "cache_read": 50, "cache_written": None}},
        ],
    })
    _, lines = run_pass(pass_env, capfd, ("a", True))
    ended = _ended(lines)["a"]
    assert list(ended) == [
        "ts", "event", "pass_id", "settings", "result", "exit", "end_state", "run_id", "duration_ms", "model_calls",
        "tokens_sent", "cache_read", "error_facts", "pr_url", "issue",
    ]
    assert re.fullmatch(r"refresh-a-\d{8}T\d{6}Z", ended["run_id"])
    assert isinstance(ended["duration_ms"], int)
    assert {k: ended[k] for k in ("result", "exit", "end_state", "model_calls", "tokens_sent", "cache_read",
                                  "error_facts", "pr_url", "issue")} == {
        "result": "succeeded", "exit": 0, "end_state": "done", "model_calls": 14, "tokens_sent": 300,
        "cache_read": 50, "error_facts": [], "pr_url": "https://github.com/test/a/pull/7", "issue": "none",
    }


def test_missing_settings_file_fails_and_goes_on(pass_env, capfd):
    pass_env.corpus("b")
    code, lines = run_pass(pass_env, capfd, ("lancedb", True), ("b", True))
    ended = _ended(lines)
    assert (ended["lancedb"]["exit"], ended["lancedb"]["result"]) == (None, "failed")
    assert ended["b"]["result"] == "succeeded"
    assert code == 1


def test_bad_corpus_path_fails_without_a_job(pass_env, capfd):
    pass_env.corpus("a", path="/abs/elsewhere")
    code, lines = run_pass(pass_env, capfd, ("a", True))
    assert (_ended(lines)["a"]["result"], code) == ("failed", 1)
    assert pass_env.calls() == []
    assert not [c for c in pass_env.gh_calls() if c[:2] == ["repo", "clone"]]


# --- the timeout (E12, MNT-10) -----------------------------------------------------------------------------------------

def test_timeout_kills_the_job_and_its_detached_children(pass_env, capfd):
    pass_env.environ["CORPUS_TIMEOUT"] = "2s"
    pass_env.corpus("a", detached=True, sleep=60)
    code, lines = run_pass(pass_env, capfd, ("a", True))
    ended = _ended(lines)["a"]
    assert (ended["exit"], ended["result"], code) == (None, "failed", 1)
    child = int((Path(pass_env.calls()[0]["run_dir"]) / "child.pid").read_text())
    assert not _alive(child)


def test_timeout_kills_children_started_while_the_job_is_stopped(pass_env, capfd):
    """A process that keeps starting detached children must not outrun the teardown: none of them survives."""
    pass_env.environ["CORPUS_TIMEOUT"] = "2s"
    pass_env.corpus("a", spawner=True, sleep=60)
    code, lines = run_pass(pass_env, capfd, ("a", True))
    run_dir = Path(pass_env.calls()[0]["run_dir"])
    spawned = [int(p) for p in (run_dir / "spawned.pids").read_text().split()]
    survivors = [p for p in [int((run_dir / "child.pid").read_text()), *spawned] if _alive(p)]
    assert spawned
    assert survivors == []
    assert (_ended(lines)["a"]["result"], code) == ("failed", 1)


def test_a_stuck_job_keeps_the_next_corpus_out_of_its_clone(pass_env, capfd, monkeypatch):
    """A timed-out job whose processes outlive SIGKILL leaves its clone busy: no later job in that clone, another
    clone's still runs."""
    stop = runner._stop
    monkeypatch.setattr(runner, "_stop", lambda proc: stop(proc) | {999_999_999})
    pass_env.environ["CORPUS_TIMEOUT"] = "1s"
    pass_env.corpus("polars", repo="test/hiivmind-corpus-data", corpus_dir="hiivmind-corpus-polars", sleep=60)
    pass_env.corpus("ibis", repo="test/hiivmind-corpus-data", corpus_dir="hiivmind-corpus-ibis")
    pass_env.corpus("other")
    code, lines = run_pass(pass_env, capfd, ("polars", True), ("ibis", True), ("other", True))
    ended = _ended(lines)
    assert [c["settings"] for c in pass_env.calls()] == ["polars", "other"]
    assert (ended["ibis"]["result"], ended["ibis"]["exit"], ended["other"]["result"]) == ("failed", None, "succeeded")
    assert any("clone busy" in body for body in pass_env.gh_bodies())
    assert code == 1


# --- output (OBS-1) ------------------------------------------------------------------------------------------------------

def test_job_output_never_reaches_stdout(pass_env, capfd):
    pass_env.corpus("a", noise=True)
    _, lines = run_pass(pass_env, capfd, ("a", True))   # run_pass fails the test on any line that is not JSON
    assert _ended(lines)["a"]["result"] == "succeeded"
    output = (Path(pass_env.calls()[0]["run_dir"]) / "output.log").read_text()
    assert "the job's own chatter" in output and "on stderr" in output


def test_no_settings_entry_is_named_in_the_output(pass_env, capfd):
    """OBS-2: a setting's value never reaches a line."""
    pass_env.corpus("a")
    _, lines = run_pass(pass_env, capfd, ("a", True))
    text = json.dumps(lines)
    assert "automated/corpus-refresh-a" not in text and "test/hiivmind-corpus-a" not in text
