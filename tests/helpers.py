"""Plain functions the tests share."""

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # the instance: the repository's root


def sh(command: str, cwd: Path | str | None = None) -> subprocess.CompletedProcess:
    """Run a shell command, by default in the instance's directory, as `shell__run` does."""
    return subprocess.run(command, shell=True, cwd=cwd or ROOT, capture_output=True, text=True)


def gh_calls() -> list[list[str]]:
    """The arguments of each call the stand-in `gh` has had in this test, oldest first."""
    log = Path(os.environ["GH_STANDIN_LOG"])
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


class ScriptedPerson:
    """A person at the terminal who gives `replies` in order; with none left, they have gone (None). Keeps the text of
    each question in `asked` and what they were told in `told`."""

    def __init__(self, replies):
        self.replies, self.asked, self.told = list(replies), [], []

    async def ask(self, question):
        self.asked.append(question.text)
        return self.replies.pop(0) if self.replies else None

    async def hear(self):
        return self.replies.pop(0) if self.replies else None

    async def tell(self, text):
        self.told.append(text)
