# AGENTS.md — hiivmind-corpus-agent

The corpus instance of agent-core, a client of its facade: nodes (`nodes/`), shared prose (`includes/`), tools (`tools/corpus.py`) and the topology (`topology.yaml`, with the fragment `enrich-and-publish`). `hiivmind-corpus-lib` and `hiivmind-agent-core` are checked out beside this repository. The principles and planning named below live in `hiivmind-central`, a private repository that maintainers check out beside this one; without that checkout, skip those paths.

## Principles

agent-core's principles apply to this instance. Read them before you add, split, merge or change a node, a sequence, a tool or a package capability:

- **Inventory, P1–P18:** `../hiivmind-central/01.principles/hiivmind-agent-core/README.md`.
- **Governance:** `../hiivmind-central/01.principles/hiivmind-agent-core/PRINCIPLES.md`.

The ones that decide most corpus work:

- **P13:** nodes orchestrate, packages supply capabilities, and the harness works between nodes.
- **P14 to P18:** what makes a node; when two situations are one node or two; where each kind of work goes; values a tool computed move by code, not through the model; every node that writes leaves the corpus consistent.

Check a proposed node set or node contract against P13–P18 before it goes to the owner. An instance may narrow a principle, not contradict it.

## Planning

`../hiivmind-central/04.planning/hiivmind-agent-core/`: designs, plans, reviews and build records. Read `../hiivmind-central/AGENTS.md` before you change anything there.

## Tooling

Hatch owns every environment; `hatch.toml` declares them. Do not make a virtual environment, `pip install`, or run `uv sync`, `uv pip` or `uv run` against them: the `default` environment lives in `.venv`, and a direct sync strips its `openai` feature.

- `hatch run test [args]`: the tests, on the scripted backend; no model.
- `hatch run test-model tests/model`: calls a model and costs money.
- `hatch run ruff:check`.
- `hatch run job <sequence> --settings config/<corpus>.yaml ...` and `hatch run session ...`: live runs.
- A dependency changes in `pyproject.toml` or `hatch.toml`; hatch syncs the environment on the next `hatch run`. No lock file is kept: `uv.lock` is ignored. To start an environment again: `hatch env remove <env>`, then `hatch env create <env>`.
- Run only the test files a change touches; the full suite once, before a pull request. CI runs it on every pull request.
