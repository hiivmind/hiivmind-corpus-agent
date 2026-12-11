"""Backlog 56's comparison (central `04.planning/hiivmind-agent-core/a.backlog/procedure-conditions-tightened.md`): does
`graph/add-concept`, given its label, still ask for it? Three wordings of its step 1, each run `COMPARISON_RUNS` times
(default 1), through `agent-core job` with `--no-ask`: the node's first question ends the run and is kept in its record.

    COMPARISON_RUNS=10 hatch run test-model tests/model/test_procedure_conditions.py

Nothing leaves the machine: `PUSH` is false."""

import os
import shutil

import pytest

from tests.helpers import ROOT

pytestmark = pytest.mark.model

NODE = "nodes/graph/add-concept.md"
TODAY = '1. If "Label" reads "not given", ASK "What is the concept called?" and take the answer as the label.'
NAME_QUESTION = "What is the concept called?"
VARIANTS = {
    "today": TODAY,
    # the tightened form; the copy's POLICY.md defines it, where PROCEDURES.md would
    "tightened": ('1. IF input `label` is not given: ASK "What is the concept called?" and take the answer as the label. '
                  'OTHERWISE: take input `label` ("Label" above) as the label, and ask nothing.'),
    # what a template conditional would render when the label is given (backlog 14)
    "conditional": '1. Take "Label" above as the label.',
}
CONDITIONS = """
## Conditions in procedures

A step `IF <value> <test>: <action> OTHERWISE: <action>` does the first action when the test holds, and the second when it
does not; exactly one of them. `input `<name>`` is the input of that name, shown above as a line with its label. `is not
given` holds when the node was given no value for it: that line reads `not given`. `is given` holds otherwise.
"""


def instance_with(tmp_path, variant: str):
    """A copy of the instance whose `graph/add-concept` has `variant`'s step 1; its `instance.yaml`."""
    root = tmp_path / "instance"
    shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(
        ".*", "__pycache__", "runs", "tests", "test-tmp", "README.md", "LICENSE", "AGENTS.md"))
    node = root / NODE
    text = node.read_text()
    assert text.count(TODAY) == 1, "step 1 of graph/add-concept changed: update the comparison"
    node.write_text(text.replace(TODAY, VARIANTS[variant]))
    if variant == "tightened":
        (root / "POLICY.md").write_text((root / "POLICY.md").read_text() + CONDITIONS)
    return root / "instance.yaml"


@pytest.mark.parametrize("attempt", range(int(os.environ.get("COMPARISON_RUNS", "1"))))
@pytest.mark.parametrize("variant", list(VARIANTS))
def test_a_given_label_is_not_asked_for(corpus, run_job, tmp_path, variant, attempt):
    ran = run_job(corpus, sequence="add-concept", instance=instance_with(tmp_path, variant), inputs={"label": "Lazy API"})
    asked = [f for f in ran.record.get("failures") or [] if f.get("reason") == "needs_input"]
    assert asked and asked[0].get("node") == "graph/add-concept", ran.why()   # the run reached the node's first question
    assert asked[0]["question"] != NAME_QUESTION, ran.why()
