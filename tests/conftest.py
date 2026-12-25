from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest


@dataclass
class Finished:
    code: int
    out: str
    err: str


class Folder:
    """A small project on disk, and the command line run inside it."""

    def __init__(self, root: Path):
        self.root = root

    def write(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
        return path

    def unguarded(self, *words: str) -> Finished:
        command = [sys.executable, "-m", "unguarded", *words]
        done = subprocess.run(command, cwd=self.root, capture_output=True, text=True, encoding="utf-8")
        return Finished(done.returncode, done.stdout, done.stderr)

    def results(self, name: str) -> list[dict[str, Any]]:
        """The checks in a file written by `unguarded test --json`."""
        return json.loads((self.root / name).read_text(encoding="utf-8"))["checks"]

    def statuses(self, *words: str) -> dict[str, str]:
        """Run `unguarded test` and give back the status of each check, by its short id."""
        done = self.unguarded("test", "--json", "result.json", *words)
        assert done.code in (0, 1), done.err + done.out
        return {check["id"].split("::", 1)[1]: check["status"] for check in self.results("result.json")}

    def git(self, *words: str) -> str:
        me = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main"]
        return subprocess.run(["git", *me, *words], cwd=self.root, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def folder(tmp_path: Path) -> Folder:
    return Folder(tmp_path.resolve())


collect_ignore = ["projects"]  # these have tests of their own, which the tool runs
