"""Which access checks did a change remove? Reads two versions of the code; runs nothing."""

from __future__ import annotations

import subprocess
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .rewrite import Check, Inventory, Settings, checks_in, find_checks, is_application_file


@dataclass
class Change:
    removed: list[Check] = field(default_factory=list)
    added: list[Check] = field(default_factory=list)
    moved: list[tuple[Check, Check]] = field(default_factory=list)
    unreadable: dict[str, str] = field(default_factory=dict)


def _git(root: Path, *arguments: str) -> str:
    done = subprocess.run(["git", *arguments], cwd=root, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        raise ValueError(done.stderr.strip() or f"git {arguments[0]} failed")
    return done.stdout


def checks_at(revision: str, sources: Sequence[Path], root: Path, settings: Settings) -> Inventory:
    """The access checks as they were in a git revision."""
    folders = [s.resolve().relative_to(root).as_posix() for s in sources]
    found = Inventory()
    for name in _git(root, "ls-tree", "-r", "--name-only", "-z", revision, "--", *folders).split("\0"):
        if not name.endswith(".py") or not is_application_file(name):
            continue
        try:
            found.checks += checks_in(_git(root, "show", f"{revision}:./{name}"), name, settings)
        except (SyntaxError, UnicodeDecodeError) as problem:
            found.unreadable[name] = str(problem)
    return found


def compare(revision: str, sources: Sequence[Path], root: Path, settings: Settings) -> Change:
    before, after = checks_at(revision, sources, root, settings), find_checks(sources, root, settings)
    change = Change(unreadable=before.unreadable | after.unreadable)
    change.removed = _only_in(before.checks, after.checks)
    change.added = _only_in(after.checks, before.checks)
    # The same check in a renamed function or another file has moved. It is not gone.
    for old in list(change.removed):
        twin = next((new for new in change.added if (new.kind, new.code) == (old.kind, old.code)), None)
        if twin:
            change.removed.remove(old)
            change.added.remove(twin)
            change.moved.append((old, twin))
    return change


def _only_in(these: list[Check], those: list[Check]) -> list[Check]:
    left = Counter(c.key for c in those)
    result = []
    for check in these:
        if left[check.key]:
            left[check.key] -= 1
        else:
            result.append(check)
    return result
