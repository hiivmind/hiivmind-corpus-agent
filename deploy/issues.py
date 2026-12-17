"""Failure issues of the scheduled run, in the corpus's repo (spec §3.3): one per corpus, found by its exact title among
the open issues, opened or commented on when the corpus fails, closed when it next succeeds.

A body names where a failure is and what kind it is, never what anything said (MNT-7): a node's reason, cut, is the
only text it copies from a record; no summary, no output or detail of a failure, nothing of the job's output."""

import json
import subprocess
from collections.abc import Mapping
from pathlib import Path

TITLE = "Scheduled refresh failed: {settings}"
LABEL = "corpus-maintenance"
CUT = 300      # characters of one reason or one error fact's item
ITEMS = 10     # items of one error fact


def _cut(text: str) -> str:
    return text if len(text) <= CUT else text[:CUT] + "…"


def _reason(failure: dict) -> str:
    """A failed node's reason: the one it gave in its outputs (`repo/publish` does), else the harness's."""
    outputs = failure.get("outputs")
    given = outputs.get("reason") if isinstance(outputs, dict) else None
    return str(given or failure.get("reason") or "")


def issue_body(*, settings: str, run_id: str | None, pass_id: str, how: str, record: dict | None,
               error_facts: list[str], output_log: Path) -> str:
    record = record or {}
    lines = [
        f"The scheduled refresh of `{settings}` failed.",
        "",
        f"- **Run:** `{run_id or 'none'}`",
        f"- **Scheduled run:** `{pass_id}`",
        f"- **How:** {how}",
        f"- **End state:** `{record.get('end_state') or 'none'}`",
        f"- **Output:** `{output_log}`, on the state volume",
    ]
    failures = [f for f in record.get("failures") or [] if isinstance(f, dict)]
    if failures:
        lines += ["", "## Failed nodes", ""]
        lines += [f"- `{f.get('node')}`: `{f.get('outcome')}`. {_cut(_reason(f))}".rstrip() for f in failures]
    facts = record.get("facts") or {}
    for name in error_facts:
        items = facts.get(name) or []
        items = items if isinstance(items, list) else [items]
        lines += ["", f"## `{name}`", ""]
        lines += [f"- {_cut(json.dumps(item))}" for item in items[:ITEMS]]
        if len(items) > ITEMS:
            lines.append(f"- … and {len(items) - ITEMS} more")
    return "\n".join(lines) + "\n"


def _gh(args: list[str], env: Mapping[str, str], body: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *args], input=body, env=dict(env), capture_output=True, text=True)


def handle_issue(*, repo: str, settings: str, succeeded: bool, body: str, run_id: str | None,
                 env: Mapping[str, str], log) -> str:
    """Open, comment on or close the corpus's issue; what was done: `opened`, `commented`, `closed`, `none`, or
    `failed` when a `gh` call failed, which is logged as `issue_failed` and never ends the run."""
    title = TITLE.format(settings=settings)

    def failed(action: str, result: subprocess.CompletedProcess) -> str:
        first = (result.stderr.strip().splitlines() or [""])[0]
        log.write("issue_failed", settings=settings, action=action, reason=f"exit {result.returncode}: {first}")
        return "failed"

    found = _gh(["issue", "list", "--repo", repo, "--state", "open", "--search", f'"{title}" in:title',
                 "--json", "number,title", "--limit", "100"], env)
    if found.returncode:
        return failed("list", found)
    try:
        number = next((i["number"] for i in json.loads(found.stdout or "[]") if i.get("title") == title), None)
    except (ValueError, TypeError, KeyError):
        found.stderr = "gh issue list gave no JSON list"
        return failed("list", found)
    if succeeded:
        if number is None:
            return "none"
        closed = _gh(["issue", "close", str(number), "--repo", repo, "--comment", f"Run {run_id} succeeded."], env)
        return failed("close", closed) if closed.returncode else "closed"
    if number is not None:
        commented = _gh(["issue", "comment", str(number), "--repo", repo, "--body-file", "-"], env, body)
        return failed("comment", commented) if commented.returncode else "commented"
    label = _gh(["label", "create", LABEL, "--repo", repo, "--force"], env)
    if label.returncode:
        return failed("label", label)
    created = _gh(["issue", "create", "--repo", repo, "--title", title, "--label", LABEL, "--body-file", "-"],
                  env, body)
    return failed("create", created) if created.returncode else "opened"
