"""The scheduled runner's test bed (`deploy/run_pass.py`): a state volume and a schedule in a temporary directory, an
instance directory with its `config/`, bare origins for the corpus repos, and stand-ins for `agent-core` and `gh` first
on PATH. The stand-in `agent-core` plays each corpus's job as `PASS_STANDIN` scripts it; both stand-ins log each call."""

import json
import os
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import yaml

AGENT_CORE_STANDIN = """#!{python}
import json, os, signal, subprocess, sys, time
from pathlib import Path
args = sys.argv[1:]
settings = Path(args[args.index("--settings") + 1]).stem
run_dir = Path(args[args.index("--run-dir") + 1])
params = dict(args[i + 1].split("=", 1) for i, a in enumerate(args) if a == "--param")
script = json.loads(os.environ.get("PASS_STANDIN", "{{}}")).get(settings, {{}})
path = Path(params["CORPUS_PATH"])
root = subprocess.run(["git", "-C", str(path), "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip()
def git(*a):
    return subprocess.run(["git", "-C", root, *a], capture_output=True, text=True).stdout.strip()
with open(os.environ["PASS_STANDIN_LOG"], "a") as log:
    log.write(json.dumps({{
        "settings": settings, "corpus_path": str(path), "run_dir": str(run_dir), "params": params,
        "git_status": git("status", "--porcelain"), "branch": git("branch", "--show-current"),
        "env_traceparent": os.environ.get("TRACEPARENT"),
    }}) + "\\n")
if script.get("noise"):
    print("not json: the job's own chatter")
    print("not json either, on stderr", file=sys.stderr)
if script.get("detached"):
    child = subprocess.Popen(
        [sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(120)"],
        start_new_session=True,
    )
    (run_dir / "child.pid").write_text(str(child.pid))
if script.get("spawner"):   # a detached child that, ignoring SIGTERM, keeps starting detached grandchildren
    code = (
        "import signal, subprocess, sys, time\\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\\n"
        "while True:\\n"
        "    p = subprocess.Popen([sys.executable, '-c', 'import signal, time; "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(120)'], start_new_session=True)\\n"
        "    open(sys.argv[1], 'a').write(str(p.pid) + chr(10))\\n"
        "    time.sleep(0.05)\\n"
    )
    child = subprocess.Popen([sys.executable, "-c", code, str(run_dir / "spawned.pids")], start_new_session=True)
    (run_dir / "child.pid").write_text(str(child.pid))
if script.get("record_raw") is not None:
    (run_dir / "record.json").write_text(script["record_raw"])
elif "record" not in script or script["record"] is not None:
    record = script.get("record", {{"end_state": "done", "facts": {{}}, "notes": [], "failures": []}})
    (run_dir / "record.json").write_text(json.dumps({{"run_id": run_dir.name, **record}}))
time.sleep(script.get("sleep", 0))
sys.exit(script.get("exit", 0))
"""

GH_STANDIN = """#!{python}
import json, os, subprocess, sys
args = sys.argv[1:]
with open(os.environ["GH_STANDIN_LOG"], "a") as log:
    log.write(json.dumps(args) + "\\n")
if "--body-file" in args:
    with open(os.environ["GH_STANDIN_LOG"] + ".bodies", "a") as bodies:
        bodies.write(json.dumps({{"args": args, "body": sys.stdin.read()}}) + "\\n")
if " ".join(args[:2]) == os.environ.get("GH_STANDIN_FAIL"):
    print("boom", file=sys.stderr)
    sys.exit(1)
if args[:2] == ["repo", "clone"]:
    repos = json.loads(os.environ.get("GH_STANDIN_REPOS", "{{}}"))
    sys.exit(subprocess.run(["git", "clone", "-q", repos[args[2]], args[3]]).returncode)
if args[:2] == ["issue", "list"]:
    print(os.environ.get("GH_STANDIN_ISSUES", "[]"))
elif args[:2] == ["issue", "create"]:
    print("https://github.com/test/issues/1")
"""


def _git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)} (in {cwd}) failed: {r.stderr.strip()}")
    return r.stdout.strip()


def _executable(path: Path, text: str) -> None:
    path.write_text(text.format(python=sys.executable))
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


@dataclass
class PassEnv:
    """One scheduled run's world. `corpus` adds a corpus: its settings file, its repo's bare origin (one per repo) and
    what its job does; `run` runs the runner and returns its exit code and its stdout lines, parsed."""

    base: Path
    state: Path
    schedule: Path
    instance: Path
    bin: Path
    environ: dict[str, str]
    script: dict = field(default_factory=dict)
    repos: dict = field(default_factory=dict)
    issues: list = field(default_factory=list)   # the open issues `gh issue list` gives: {number, title}

    def corpus(self, name: str, *, repo: str | None = None, corpus_dir: str | None = None, path: str | None = None,
               **job) -> None:
        repo = repo or f"test/hiivmind-corpus-{name}"
        repo_dir = repo.split("/")[1]
        if repo not in self.repos:
            self.repos[repo] = str(self._origin(repo_dir, corpus_dir))
        elif corpus_dir:
            self._add_corpus_dir(repo, corpus_dir)
        corpus_path = path or f"../{repo_dir}" + (f"/{corpus_dir}" if corpus_dir else "")
        settings = {"CORPUS_PATH": corpus_path, "CORPUS_REPO": repo, "BRANCH_PREFIX": f"automated/corpus-refresh-{name}"}
        (self.instance / "config" / f"{name}.yaml").write_text(yaml.safe_dump(settings))
        self.script[name] = job

    def _origin(self, repo_dir: str, corpus_dir: str | None) -> Path:
        work = self.base / "work" / repo_dir
        work.mkdir(parents=True)
        _git(work, "init", "-q", "-b", "main")
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"), ("commit.gpgsign", "false")):
            _git(work, "config", key, value)
        (work / ".gitignore").write_text("**/.source/\n")
        (work / "README.md").write_text("a corpus repo\n")
        if corpus_dir:
            (work / corpus_dir).mkdir()
            (work / corpus_dir / "config.yaml").write_text("schema_version: 2\n")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "first")
        origin = self.base / "origins" / f"{repo_dir}.git"
        origin.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", "--bare", str(work), str(origin)], check=True)
        return origin

    def _add_corpus_dir(self, repo: str, corpus_dir: str) -> None:
        work = self.base / "work" / repo.split("/")[1]
        (work / corpus_dir).mkdir()
        (work / corpus_dir / "config.yaml").write_text("schema_version: 2\n")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", f"add {corpus_dir}")
        _git(work, "push", "-q", self.repos[repo], "main")

    def clone(self, repo_dir: str) -> Path:
        """The clone the runner keeps of `repo_dir` on the state volume."""
        return self.state / "corpora" / repo_dir

    def write_schedule(self, *entries: tuple[str, bool]) -> None:
        self.schedule.write_text(yaml.safe_dump({"corpora": [{"settings": n, "enabled": on} for n, on in entries]}))

    def calls(self) -> list[dict]:
        """Each call the stand-in `agent-core` has had, oldest first."""
        log = Path(self.environ["PASS_STANDIN_LOG"])
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def gh_calls(self) -> list[list[str]]:
        log = Path(self.environ["GH_STANDIN_LOG"])
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def gh_bodies(self) -> list[str]:
        """Each body the runner gave `gh` on stdin (`--body-file -`), oldest first."""
        log = Path(self.environ["GH_STANDIN_LOG"] + ".bodies")
        return [json.loads(line)["body"] for line in log.read_text().splitlines()] if log.exists() else []

    def run(self, capfd, **main_kwargs) -> tuple[int, list[dict]]:
        """Run the runner; its exit code, and every line on file descriptor 1, each parsed as JSON."""
        from deploy import run_pass

        environ = {**self.environ, "PASS_STANDIN": json.dumps(self.script), "GH_STANDIN_REPOS": json.dumps(self.repos),
                   "GH_STANDIN_ISSUES": json.dumps(self.issues)}
        capfd.readouterr()
        code = run_pass.main(schedule=self.schedule, state=self.state, instance=self.instance, environ=environ,
                             **main_kwargs)
        out = capfd.readouterr().out
        lines = []
        for line in out.splitlines():
            try:
                lines.append(json.loads(line))
            except ValueError:
                pytest.fail(f"a stdout line is not JSON: {line!r}")
        return code, lines


@pytest.fixture
def pass_env(tmp_path) -> PassEnv:
    state, instance, bin_dir = tmp_path / "state", tmp_path / "instance", tmp_path / "bin"
    for d in (state, instance / "config", bin_dir):
        d.mkdir(parents=True)
    (instance / "config" / "base.yaml").write_text("BASE_BRANCH: main\nPUSH: false\n")
    _executable(bin_dir / "agent-core", AGENT_CORE_STANDIN)
    _executable(bin_dir / "gh", GH_STANDIN)
    environ = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GH_TOKEN": "test",
        "PASS_STANDIN_LOG": str(tmp_path / "agent-core.log"),
        "GH_STANDIN_LOG": str(tmp_path / "gh.log"),
        "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    for key in ("CORPUS_TIMEOUT", "OTEL_EXPORTER_OTLP_ENDPOINT", "TRACEPARENT"):
        environ.pop(key, None)
    return PassEnv(tmp_path, state, tmp_path / "schedule.yaml", instance, bin_dir, environ)


def run_pass(env: PassEnv, capfd, *entries: tuple[str, bool], **main_kwargs) -> tuple[int, list[dict]]:
    """Write a schedule of `entries` and run the runner on it."""
    env.write_schedule(*entries)
    return env.run(capfd, **main_kwargs)
