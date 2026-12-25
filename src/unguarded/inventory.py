"""Find the access checks of a whole application."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from importlib.util import decode_source
from pathlib import Path

from .rewrite import Rewriter
from .source import DEFAULTS, Check, Settings

SKIPPED_FOLDERS = frozenset(
    """tests test testing migrations alembic node_modules site-packages venv .venv env .git
    __pycache__ build dist docs""".split()
)


def python_files(paths: Sequence[Path], root: Path) -> Iterator[tuple[Path, str]]:
    """Application files, with their path relative to the project. Tests are left out."""
    for path in paths:
        for file in sorted(path.rglob("*.py")) if path.is_dir() else [path]:
            name = file.resolve().relative_to(root).as_posix()
            if is_application_file(name):
                yield file, name


def is_application_file(name: str) -> bool:
    *folders, file = name.split("/")
    is_test = file.startswith("test_") or file.endswith("_test.py") or file in ("conftest.py", "tests.py", "setup.py")
    return not is_test and not SKIPPED_FOLDERS.intersection(folders)


@dataclass
class Inventory:
    """The access checks of a whole application."""

    checks: list[Check] = field(default_factory=list)
    places: set[tuple[str, str]] = field(default_factory=set)  # every file and function
    unreadable: dict[str, str] = field(default_factory=dict)  # file: why

    def read(self, name: str, data: bytes, settings: Settings) -> None:
        try:
            rewriter = Rewriter(decode_source(data), name, settings)
            rewriter.rewrite()
        except (SyntaxError, UnicodeDecodeError) as problem:
            self.unreadable[name] = str(problem)
        else:
            self.checks += rewriter.checks
            self.places |= {(name, place) for place in rewriter.places}


def checks_in(text: str, name: str, settings: Settings = DEFAULTS) -> list[Check]:
    rewriter = Rewriter(text, name, settings)
    rewriter.rewrite()
    return rewriter.checks


def find_checks(paths: Sequence[Path], root: Path, settings: Settings = DEFAULTS) -> Inventory:
    found = Inventory()
    for file, name in python_files(paths, root):
        found.read(name, file.read_bytes(), settings)
    return found
