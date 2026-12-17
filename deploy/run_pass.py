"""The scheduled run: refresh each corpus the schedule turns on, one after another, and report each by a JSON line.

Runs in the container as `python -m deploy.run_pass`, from the instance's directory. It is the host's work between jobs
(P13): it cleans each corpus's clone on the state volume, runs `agent-core job … refresh` on it, and judges the corpus
from the job's exit code and `record.json`. Spec: hiivmind-central's scheduled corpus maintenance design (backlog 60).

Exit: 0 when every corpus succeeded, 1 when any failed, 2 when the run refused to start (MNT-8, MNT-11)."""

import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Mapping
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import yaml

from deploy.issues import handle_issue, issue_body
from deploy.tracing import Tracing, set_corpus

SCHEDULE = Path("/etc/corpus-maintenance/schedule.yaml")
STATE = Path("/state")
INSTANCE = Path(__file__).resolve().parent.parent
FREEZE = 2.0    # seconds a process has to show as stopped after SIGSTOP
REAP = 10.0     # seconds to wait, after SIGKILL, for a timed-out job's processes to be gone
MALFORMED = "schedule: corpora must be a list of {settings, enabled}"
_TIMEOUT = re.compile(r"([1-9][0-9]*)([smh])")
_CORPUS_PATH = re.compile(r"\.\./([^/]+)(?:/([^/]+))?/?")


class Refused(Exception):
    """The run cannot start: `reason` is its `pass_refused` line's."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Corpus:
    settings: str
    repo: str
    base_branch: str
    repo_dir: str | None    # None: CORPUS_PATH is not ../<repo dir>[/<corpus dir>]
    corpus_dir: str | None


@dataclass(frozen=True)
class Outcome:
    exit: int | None        # None: the job was killed at the timeout
    timed_out: bool
    stuck: bool = False     # some of a timed-out job's processes outlived SIGKILL: its clone is busy


@dataclass(frozen=True)
class Verdict:
    succeeded: bool
    how: str
    error_facts: list[str]


def _now() -> datetime:
    return datetime.now(UTC)


def _stamp() -> str:
    return _now().strftime("%Y%m%dT%H%M%SZ")


class Log:
    """The runner's stdout: one JSON object per line, each with `ts`, `event` and `pass_id` (OBS-1)."""

    def __init__(self, pass_id: str):
        self.pass_id = pass_id

    def write(self, event: str, **fields) -> None:
        ts = _now().isoformat(timespec="milliseconds").replace("+00:00", "Z")
        sys.stdout.write(json.dumps({"ts": ts, "event": event, "pass_id": self.pass_id, **fields}) + "\n")
        sys.stdout.flush()


def read_schedule(path: Path) -> list[tuple[str, bool]]:
    """The schedule's `(settings, enabled)` entries, in file order. Refused when missing, malformed or repeating a name."""
    if not path.is_file():
        raise Refused(f"no schedule at {path}")
    try:
        data = yaml.safe_load(path.read_text())
    except yaml.YAMLError:
        raise Refused(MALFORMED) from None
    corpora = data.get("corpora") if isinstance(data, dict) else None
    if not isinstance(corpora, list) or not all(
        isinstance(e, dict) and set(e) == {"settings", "enabled"}
        and isinstance(e["settings"], str) and isinstance(e["enabled"], bool)
        for e in corpora
    ):
        raise Refused(MALFORMED)
    seen = set()
    for entry in corpora:
        if entry["settings"] in seen:
            raise Refused(f"schedule: {entry['settings']} is listed twice")
        seen.add(entry["settings"])
    return [(e["settings"], e["enabled"]) for e in corpora]


def parse_timeout(text: str) -> float:
    """`CORPUS_TIMEOUT` in seconds: `<n>s`, `<n>m` or `<n>h`."""
    found = _TIMEOUT.fullmatch(text)
    if not found:
        raise Refused("CORPUS_TIMEOUT must be like 2h, 90m or 600s")
    return int(found[1]) * {"s": 1, "m": 60, "h": 3600}[found[2]]


def load_corpus(instance: Path, settings: str) -> Corpus | None:
    """The corpus `config/<settings>.yaml` names, over `config/base.yaml`; None when the file or its repo is missing."""
    file = instance / "config" / f"{settings}.yaml"
    if not file.is_file():
        return None
    merged = {**(yaml.safe_load((instance / "config" / "base.yaml").read_text()) or {}),
              **(yaml.safe_load(file.read_text()) or {})}
    if not isinstance(merged.get("CORPUS_REPO"), str):
        return None
    found = _CORPUS_PATH.fullmatch(str(merged.get("CORPUS_PATH", "")))
    repo_dir, corpus_dir = (found[1], found[2]) if found and ".." not in found.groups() else (None, None)
    return Corpus(settings, merged["CORPUS_REPO"], str(merged.get("BASE_BRANCH", "main")), repo_dir, corpus_dir)


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout


def ensure_clone(corpus: Corpus, root: Path, environ: Mapping[str, str]) -> Path:
    """The corpus's directory in `root`, its repo's clone, cloned first when it is missing (MNT-3)."""
    if not root.exists():
        root.parent.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(["gh", "repo", "clone", corpus.repo, str(root)], env=dict(environ),
                           capture_output=True, text=True, check=True)
        except subprocess.CalledProcessError:
            subprocess.run(["rm", "-rf", str(root)], check=False)   # a partial clone would pass for a clone next time
            raise
    return root / corpus.corpus_dir if corpus.corpus_dir else root


def clean(root: Path, base_branch: str) -> None:
    """The clone on its base branch, with no changes, no untracked files outside ignored paths and no git lock files
    (MNT-4). Ignored paths stay: `.source` holds the upstream clones."""
    for git_dir in (root / ".git", *root.glob(".source/*/.git"), *root.glob("*/.source/*/.git")):
        if git_dir.is_dir():
            for lock in git_dir.glob("*.lock"):
                lock.unlink(missing_ok=True)
    _git(root, "checkout", "-q", "-f", base_branch)
    _git(root, "clean", "-q", "-fd")


def _children() -> dict[int, list[int]]:
    found: dict[int, list[int]] = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            ppid = int(stat.read_text().rpartition(")")[2].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        found.setdefault(ppid, []).append(int(stat.parent.name))
    return found


def _tree(roots: set[int]) -> set[int]:
    """`roots` and every process under them, whatever its session: the tool servers start theirs in new ones."""
    children, found, todo = _children(), set(roots), list(roots)
    while todo:
        for child in children.get(todo.pop(), ()):
            if child not in found:
                found.add(child)
                todo.append(child)
    return found


def _state(pid: int) -> str | None:
    """The process's state letter (`R`, `S`, `T`, `Z`, …); None when it is gone."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0]
    except (OSError, IndexError):
        return None


def _alive(pid: int) -> bool:
    return _state(pid) not in (None, "Z")


def _send(pid: int, sig: int) -> None:
    try:
        os.kill(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _freeze(root: int) -> set[int]:
    """Stop `root` and every process under it with SIGSTOP, walking again until no process is found that was not
    stopped: a stopped process starts no other, so none escapes the kill that follows."""
    stopped: set[int] = set()
    while new := {pid for pid in _tree({root} | stopped) if _alive(pid)} - stopped:
        for pid in new:
            _send(pid, signal.SIGSTOP)
        deadline = time.monotonic() + FREEZE
        while any(_state(pid) not in (None, "Z", "T", "t") for pid in new) and time.monotonic() < deadline:
            time.sleep(0.01)
        stopped |= new
    return stopped


def _stop(proc: subprocess.Popen) -> set[int]:
    """Kill a timed-out job and every process under it, and wait until they are gone (MNT-10); the ones that are not."""
    pids = _freeze(proc.pid)
    for pid in pids:
        _send(pid, signal.SIGKILL)
    deadline = time.monotonic() + REAP
    while time.monotonic() < deadline:
        proc.poll()
        if not any(_alive(pid) for pid in pids):
            break
        time.sleep(0.05)
    return {pid for pid in pids if _alive(pid)}


def run_job(instance: Path, corpus: Corpus, path: Path, run_dir: Path, timeout: float,
            env: Mapping[str, str]) -> Outcome:
    """One corpus's `refresh`, its output in `output.log` in its run directory, killed at `timeout` (MNT-2)."""
    run_dir.mkdir(parents=True, exist_ok=True)
    command = [
        "agent-core", "job", "instance.yaml", "refresh", "--settings", f"config/{corpus.settings}.yaml",
        "--param", f"CORPUS_PATH={path}", "--param", "PUSH=true", "--no-ask", "--run-dir", str(run_dir),
    ]
    with open(run_dir / "output.log", "wb") as output:
        proc = subprocess.Popen(command, cwd=instance, env=dict(env), stdin=subprocess.DEVNULL, stdout=output,
                                stderr=subprocess.STDOUT, start_new_session=True)
        try:
            return Outcome(proc.wait(timeout=timeout), False)
        except subprocess.TimeoutExpired:
            return Outcome(None, True, stuck=bool(_stop(proc)))


def read_record(run_dir: Path) -> dict | None:
    """The job's `record.json`; None when it is missing or not a JSON object."""
    try:
        record = json.loads((run_dir / "record.json").read_text())
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def error_facts(record: dict | None) -> list[str]:
    """The names of the record's non-empty `*_errors` and `*_failures` facts."""
    facts = (record or {}).get("facts") or {}
    return [name for name, value in facts.items() if name.endswith(("_errors", "_failures")) and value]


def judge(outcome: Outcome, record: dict | None, timeout_text: str) -> Verdict:
    """Succeeded only on exit 0, `end_state` done and no error fact (MNT-5)."""
    errors = error_facts(record)
    if outcome.timed_out:
        return Verdict(False, f"timed out after {timeout_text}", errors)
    if outcome.exit != 0:
        return Verdict(False, f"exit {outcome.exit}", errors)
    if record is None:
        return Verdict(False, "no record", [])
    return Verdict(record.get("end_state") == "done" and not errors, "exit 0", errors)


def _total(values) -> int | None:
    present = [v for v in values if isinstance(v, int)]
    return sum(present) if present else None


def corpus_fields(record: dict | None) -> dict:
    """What `corpus_ended` takes from the record; null where the record has nothing."""
    record = record or {}
    notes = record.get("notes") or []
    usage = [note.get("usage") or {} for note in notes]
    return {
        "end_state": record.get("end_state"),
        "run_id": record.get("run_id"),
        "model_calls": _total(note.get("model_calls") for note in notes),
        "tokens_sent": _total(u.get("sent") for u in usage),
        "cache_read": _total(u.get("cache_read") for u in usage),
        "pr_url": (record.get("facts") or {}).get("pr_url"),
    }


def _corpus(name: str, *, log: Log, state: Path, instance: Path, environ: Mapping[str, str], timeout: float,
            timeout_text: str, traceparent: str | None, busy: set[str]) -> dict:
    """One corpus, from `corpus_started` to `corpus_ended`; the fields of its `corpus_ended` line."""
    log.write("corpus_started", settings=name)
    started = time.monotonic()
    corpus = load_corpus(instance, name)
    outcome = record = None
    run_dir = state / "runs" / f"refresh-{name}-{_stamp()}"
    if corpus is None:
        verdict = Verdict(False, "no settings file", [])
    elif corpus.repo_dir is None:
        verdict = Verdict(False, "bad CORPUS_PATH", [])
    elif corpus.repo_dir in busy:   # cleaning a clone under a live git would break it
        verdict = Verdict(False, "clone busy: a timed-out job's processes are still running in it", [])
    else:
        root = state / "corpora" / corpus.repo_dir
        try:
            path = ensure_clone(corpus, root, environ)
            clean(root, corpus.base_branch)
        except (subprocess.CalledProcessError, OSError):
            verdict = Verdict(False, "clone failed", [])
        else:
            job_env = {**environ, "TRACEPARENT": traceparent} if traceparent else environ
            outcome = run_job(instance, corpus, path, run_dir, timeout, job_env)
            if outcome.stuck:
                busy.add(corpus.repo_dir)
            record = read_record(run_dir)
            verdict = judge(outcome, record, timeout_text)
    fields = corpus_fields(record)
    issue = "none"
    if corpus is not None:   # a missing settings file names no repo to open an issue in (E6)
        run_id = fields["run_id"] or (run_dir.name if outcome else None)   # a job that left no record still ran
        body = "" if verdict.succeeded else issue_body(
            settings=name, run_id=run_id, pass_id=log.pass_id, how=verdict.how, record=record,
            error_facts=verdict.error_facts, output_log=run_dir / "output.log",
        )
        issue = handle_issue(repo=corpus.repo, settings=name, succeeded=verdict.succeeded, body=body,
                             run_id=run_id, env=environ, log=log)
    ended = {
        "settings": name, "result": "succeeded" if verdict.succeeded else "failed",
        "exit": outcome.exit if outcome else None, "end_state": fields["end_state"], "run_id": fields["run_id"],
        "duration_ms": int((time.monotonic() - started) * 1000), "model_calls": fields["model_calls"],
        "tokens_sent": fields["tokens_sent"], "cache_read": fields["cache_read"], "error_facts": verdict.error_facts,
        "pr_url": fields["pr_url"], "issue": issue,
    }
    log.write("corpus_ended", **ended)
    return ended


def _preflight(environ: Mapping[str, str], schedule: Path) -> tuple[list[str], float, str]:
    if not environ.get("GH_TOKEN"):
        raise Refused("GH_TOKEN is not set")
    entries = read_schedule(schedule)
    timeout_text = environ.get("CORPUS_TIMEOUT", "2h")
    timeout = parse_timeout(timeout_text)
    setup = subprocess.run(["gh", "auth", "setup-git"], env=dict(environ), capture_output=True, text=True)
    if setup.returncode:
        raise Refused(f"gh auth setup-git failed: {(setup.stderr.strip().splitlines() or [''])[0]}")
    return [name for name, enabled in entries if enabled], timeout, timeout_text


def main(*, schedule: Path = SCHEDULE, state: Path = STATE, instance: Path = INSTANCE,
         environ: Mapping[str, str] = os.environ, span_exporter=None) -> int:
    started = time.monotonic()
    log = Log(f"pass-{_stamp()}")
    lock_path = state / "pass.lock"
    with open(lock_path, "a") as lock:   # held until main returns; released by the kernel if the runner dies
        try:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Refused(f"another run holds {lock_path}") from None
            corpora, timeout, timeout_text = _preflight(environ, schedule)
        except Refused as refused:
            log.write("pass_refused", reason=refused.reason)
            return 2
        tracing = Tracing.start(environ, span_exporter)
        log.write("pass_started", corpora=corpora)
        succeeded = failed = 0
        busy: set[str] = set()   # the clones a stuck job still holds
        with tracing.run(log.pass_id) if tracing else nullcontext() as pass_span:
            for name in corpora:
                with tracing.corpus(name) if tracing else nullcontext() as span:
                    ended = _corpus(name, log=log, state=state, instance=instance, environ=environ, timeout=timeout,
                                    timeout_text=timeout_text, traceparent=tracing.traceparent() if tracing else None,
                                    busy=busy)
                    ok = ended["result"] == "succeeded"
                    if span is not None:
                        set_corpus(span, ended, ok)
                succeeded, failed = succeeded + ok, failed + (not ok)
            if pass_span is not None:
                pass_span.set_attributes({"pass.succeeded": succeeded, "pass.failed": failed})
        log.write("pass_ended", succeeded=succeeded, failed=failed,
                  duration_ms=int((time.monotonic() - started) * 1000))
        if tracing and (error := tracing.finish()):
            log.write("message", level="error", text=f"traces not exported: {error}")
        return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
