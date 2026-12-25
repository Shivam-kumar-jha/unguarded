"""Which access checks did a change remove? Reads two versions of the code; runs nothing."""

from __future__ import annotations

import subprocess
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .inventory import Inventory, find_checks, is_application_file
from .source import Check, Settings


@dataclass
class Change:
    removed: list[Check] = field(default_factory=list)
    changed: list[tuple[Check, Check]] = field(default_factory=list)
    moved: list[tuple[Check, Check]] = field(default_factory=list)
    added: list[Check] = field(default_factory=list)
    unreadable: dict[str, str] = field(default_factory=dict)


def _git(root: Path, *arguments: str) -> bytes:
    done = subprocess.run(["git", *arguments], cwd=root, capture_output=True)
    if done.returncode:
        raise ValueError(done.stderr.decode(errors="replace").strip() or f"git {arguments[0]} failed")
    return done.stdout


def checks_at(revision: str, sources: Sequence[Path], root: Path, settings: Settings) -> Inventory:
    """The access checks as they were in a git revision."""
    folders = [s.resolve().relative_to(root).as_posix() for s in sources]
    names = _git(root, "ls-tree", "-r", "--name-only", "-z", revision, "--", *folders).decode().split("\0")
    found = Inventory()
    for name in names:
        if name.endswith(".py") and is_application_file(name):
            found.read(name, _git(root, "show", f"{revision}:./{name}"), settings)
    return found


def compare(revision: str, sources: Sequence[Path], root: Path, settings: Settings) -> Change:
    before, after = checks_at(revision, sources, root, settings), find_checks(sources, root, settings)
    change = Change(added=_only_in(after.checks, before.checks), unreadable=before.unreadable | after.unreadable)
    for old in _only_in(before.checks, after.checks):
        same_place = [new for new in change.added if (new.file, new.function, new.kind) == old.key[:3]]
        # A check has moved only if the function it was in is gone, and the one it is in now is
        # new. If the old function is still there, it has lost its check, and a new page that
        # happens to have the same @login_required does not make up for that.
        same_check = [
            new for new in change.added
            if (new.kind, new.code) == (old.kind, old.code)
            and (old.file, old.function) not in after.places
            and (new.file, new.function) not in before.places
        ]  # fmt: skip
        if same_place:
            change.changed.append((old, same_place[0]))
            change.added.remove(same_place[0])
        elif same_check:
            change.moved.append((old, same_check[0]))
            change.added.remove(same_check[0])
        else:
            change.removed.append(old)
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
