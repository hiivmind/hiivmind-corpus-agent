"""The corpus fixtures (the `Corpus` of `tests/corpus_fixture.py`), and `run`, `job` and `session` for the nodes, the sequences and
the session entry, on the facade and the scripted backend."""

import json
import shutil
from collections.abc import Callable
from datetime import date
from pathlib import Path

import pytest

import agent_core
from agent_core.contracts.events import ModelRequested, ToolReturned
from agent_core.core.instance import load_instance
from agent_core.core.registry import provider
from agent_core.core.settings import build_recipe, instance_class, retrieve
from agent_core.stores.file import FileStore

from tests.corpus_fixture import Corpus, make_corpus
from tests.helpers import ROOT, ScriptedPerson
from tests.pass_fixture import pass_env  # noqa: F401  the scheduled runner's test bed

INSTANCE_YAML = ROOT / "instance.yaml"
Corpus.SCRIPTS = ROOT / "tests" / "scripts"


@pytest.fixture(autouse=True)
async def process_runtime():
    """Each test has its own loop and journal: DBOS, one per process, ends with the test (agent-core's runtime design §3.1)."""
    yield
    agent_core.shutdown()


@pytest.fixture
def _current():
    """The corpus fixture of this test, for `run` and `job` to find. One test uses one corpus fixture."""
    return {}


def _make(monkeypatch, current, tmp_path, *, at_root=False, push=False, extra_files=0, stale=(), checkout=False, **layout) -> Corpus:
    corpus = make_corpus(monkeypatch, tmp_path, at_root=at_root, push=push, extra_files=extra_files, stale=stale, checkout=checkout, **layout)
    current["corpus"] = corpus
    return corpus


@pytest.fixture
def corpus(monkeypatch, _current, tmp_path):
    """The corpus in `hiivmind-corpus-test/`, `PUSH: false`. One test uses one corpus fixture: they all build in `tmp_path`."""
    return _make(monkeypatch, _current, tmp_path)


@pytest.fixture
def corpus_pushing(monkeypatch, _current, tmp_path):
    """`corpus` with `PUSH: true`. One test uses one corpus fixture."""
    return _make(monkeypatch, _current, tmp_path, push=True)


@pytest.fixture
def corpus_stale(monkeypatch, _current, tmp_path):
    """`corpus` with `docs:a.md` and `docs:b.md` stale and `.source/docs/` checked out. One test uses one corpus fixture."""
    return _make(monkeypatch, _current, tmp_path, stale=("docs:a.md", "docs:b.md"), checkout=True)


@pytest.fixture
def corpus_many(monkeypatch, _current, tmp_path):
    """62 entries in the index, all stale, and 61 files in the source (`c.md` is deleted there, and the job drops its entry): three
    batches of at most 30. One test uses one corpus fixture."""
    names = ["docs:a.md", "docs:b.md", "docs:c.md"] + [f"docs:m{i:02d}.md" for i in range(1, 60)]
    return _make(monkeypatch, _current, tmp_path, extra_files=59, stale=tuple(names), checkout=True)


@pytest.fixture
def corpus_second(monkeypatch, _current, tmp_path):
    """A second corpus, `hiivmind-corpus-second/`, `PUSH: false`: its source is `guide`, its documents are under `manual/`, and
    its branches start `automated/corpus-refresh-second`. One test uses one corpus fixture."""
    return _make(monkeypatch, _current, tmp_path, corpus_name="second", source="guide", docs_root="manual")


@pytest.fixture
def corpus_v1_bullets(monkeypatch, _current, tmp_path):
    """A v1 corpus whose `index.md` lists `a.md` and `b.md` as bullets; `.source/docs/` checked out at `first_sha`. One test
    uses one corpus fixture."""
    return _make(monkeypatch, _current, tmp_path, checkout=True, v1="bullets")


@pytest.fixture
def corpus_v1_tiered(monkeypatch, _current, tmp_path):
    """A tiered v1 corpus: `index.md` with a Quick Reference listing `a.md`, and `index-guide.md` with `a.md` and `b.md`;
    `.source/docs/` checked out at `first_sha`. One test uses one corpus fixture."""
    return _make(monkeypatch, _current, tmp_path, checkout=True, v1="tiered")


@pytest.fixture
def corpus_drafts(monkeypatch, _current, tmp_path):
    """`corpus` whose upstream also has `docs/drafts/e.md` and whose config skips the section `drafts`. One test uses one corpus fixture."""
    return _make(monkeypatch, _current, tmp_path, drafts=True)


@pytest.fixture
def today() -> str:
    """Today's date as the branch names write it."""
    return date.today().isoformat()


@pytest.fixture
def instance():
    return load_instance(INSTANCE_YAML, provider("resources", "folder")(ROOT))


@pytest.fixture
def load(instance):
    """`load(file, params=None)`: the settings of the instance with `file` layered over `config/base.yaml`."""
    def load(file: str, params: dict | None = None):
        recipe = build_recipe(instance, [ROOT / "config" / "base.yaml", ROOT / file], params or {})
        return retrieve(recipe, instance_class(instance))
    return load


def _scripted(monkeypatch, corpus: Corpus, case: str | None, **tokens: str) -> dict:
    """A scripted run: the stand-in `gh` in the environment, and the scripts of `case` as the backend's `SCRIPTS` setting.
    Returns the params to open with: a harness's settings capture the environment once per process (SET-7a). The variable
    is set too, for a test that starts a process of its own."""
    scripts = str(corpus.scripts(case, **tokens))
    for name, value in {**corpus.environment(), "AGENT_CORE_SCRIPTED_SCRIPTS": scripts}.items():
        monkeypatch.setenv(name, value)
    return {"SCRIPTS": scripts}


def _open(corpus: Corpus, params: dict | None = None, person: ScriptedPerson | None = None, instance: Path = INSTANCE_YAML):
    return agent_core.open(
        instance, backend="scripted", settings=[corpus.settings_file], params=params, runs=corpus.base / "runs",
        person=person,
    )


@pytest.fixture
def run(_current, monkeypatch):
    """`await run(node, inputs, case=None, answers=None, **tokens)`: one node of the instance, driven by
    `tests/scripts/<case or "ok">/<node>.json` filled with `tokens` too, with a person who gives `answers` in order (none: nobody).
    A dict: `outcome` (the exit), `outputs`, `reason` and the harness's `detail` (`errors`, ...); `asked` is what the person
    was asked."""
    async def run(node: str, inputs: dict, case: str | None = None, answers: list[str] | None = None, **tokens: str) -> dict:
        scripted = _scripted(monkeypatch, _current["corpus"], case, **tokens)
        person = ScriptedPerson(answers) if answers is not None else None
        async with _open(_current["corpus"], scripted, person) as harness:
            outcome = await harness.nodes.run(node, inputs)
        asked = person.asked if person else []
        return {"outcome": outcome.exit, "outputs": outcome.outputs, "reason": outcome.reason, "asked": asked, **outcome.detail}
    return run


@pytest.fixture
def instructions(_current, monkeypatch):
    """`await instructions(node, inputs)`: the instructions the scripted backend was sent for the node: its filled procedure."""
    async def instructions(node: str, inputs: dict) -> str:
        scripted = _scripted(monkeypatch, _current["corpus"], None)
        async with _open(_current["corpus"], scripted) as harness:
            await harness.nodes.run(node, inputs)
            sent = [e for e in harness.events.record() if isinstance(e, ModelRequested)]
        return next(part.text for part in sent[0].parts if part.kind == "instructions")
    return instructions


@pytest.fixture
def job(_current, monkeypatch):
    """`await job(case="ok", resume=None, *, sequence="refresh", params=None, answers=None)`: the sequence on the facade, the
    `SequenceResult`, with a person who gives `answers` in order (none: nobody; what they were asked is in `asked()`).
    `sent(node)` then gives what the backend was sent. Every run of a test keeps its directory in one `runs/`, so one journal holds them all and `resume` (a run id) finds the
    run it names."""
    async def job(case: str = "ok", resume: str | None = None, *, sequence: str = "refresh", params: dict | None = None,
                  answers: list[str] | None = None):
        corpus: Corpus = _current["corpus"]
        scripted = _scripted(monkeypatch, corpus, case)
        person = ScriptedPerson(answers) if answers is not None else None
        _current["person"] = person
        async with _open(corpus, {**scripted, **(params or {})}, person) as harness:
            try:
                if resume:
                    return await harness.sequences.resume(resume)
                return await harness.sequences.run(sequence, {})
            finally:
                sent: dict[str, list[str]] = {}
                _current["tools"] = [event for event in harness.events.record() if isinstance(event, ToolReturned)]
                for event in harness.events.record():
                    if isinstance(event, ModelRequested):
                        for part in event.parts:
                            if part.kind == "instructions":
                                sent.setdefault(event.label.partition("#")[0], []).append(part.text)
                _current["sent"] = sent
    return job


@pytest.fixture
def sent(_current):
    """`sent(node) -> list[str]`: the instruction texts the scripted backend was sent for the node in the last `job` of this test."""
    def sent(node: str) -> list[str]:
        return _current["sent"].get(node, [])
    return sent


@pytest.fixture
def asked(_current):
    """`asked() -> list[str]`: the questions the person was asked in the last `job` of this test, in order."""
    def asked() -> list[str]:
        person = _current.get("person")
        return person.asked if person else []
    return asked


@pytest.fixture
def tool_results(_current):
    """`tool_results(name) -> list[(args, result)]`: each call of the tool in the last `job` of this test, with the result it returned
    (the JSON of its first line when that is JSON, else its text; a tool that records outputs adds a trailer after a blank line)."""
    def tool_results(name: str) -> list[tuple[dict, object]]:
        found = []
        for event in _current["tools"]:
            if event.call.name == name:
                try:
                    result = json.loads(event.text.partition("\n\n(recorded by this call")[0])
                except ValueError:
                    result = event.text
                found.append((event.call.args, result))
        return found
    return tool_results


def _copied(tmp_path: Path, topology: Callable[[str], str]) -> Path:
    """A copy of the instance whose `topology.yaml` is `topology` of its text; its `instance.yaml`."""
    root = tmp_path / "instance"
    shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(
        ".*", "__pycache__", "runs", "tests", "test-tmp", "README.md", "LICENSE", "AGENTS.md"))
    (root / "topology.yaml").write_text(topology((ROOT / "topology.yaml").read_text()))
    return root / "instance.yaml"


@pytest.fixture
def session(_current, monkeypatch, tmp_path):
    """`await session(sentences, case="ok", *, routing, edit=None, topology=None)`: a session started with no name, on the
    scripted backend, with a person who says `sentences` in order (each turn and each answer) and then leaves. `routing` is
    the routing run's script; `edit` maps a node to a function of its filled script (a list of turns) that gives the script
    to play; `topology` edits a copy of the instance's `topology.yaml` (a function of its text). The session's transcript,
    as its store saved it."""
    async def session(sentences: list[str], case: str = "ok", *, routing: list, edit: dict[str, Callable] | None = None,
                      topology: Callable[[str], str] | None = None) -> list[dict]:
        corpus: Corpus = _current["corpus"]
        scripted = _scripted(monkeypatch, corpus, case)
        scripts = Path(scripted["SCRIPTS"])
        (scripts / "@routing.json").write_text(json.dumps(routing))
        for node, change in (edit or {}).items():
            file = scripts / f"{node}.json"
            file.write_text(json.dumps(change(json.loads(file.read_text()))))
        instance = INSTANCE_YAML if topology is None else _copied(tmp_path, topology)
        person = ScriptedPerson(sentences)
        _current["person"] = person
        async with _open(corpus, scripted, person, instance) as harness:
            result = await harness.sessions.start()
        return FileStore(corpus.base / "runs").load(result.session_id)["transcript"]
    return session
