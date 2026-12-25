"""An access check, and the text it stands in."""

from __future__ import annotations

import ast
from collections.abc import Sequence
from dataclasses import dataclass, field

Edit = tuple[int, int, str]  # replace the bytes from start to end with this text
Node = ast.expr | ast.stmt | ast.keyword | ast.arg


@dataclass(frozen=True)
class Settings:
    callers: frozenset[str] = frozenset()  # more parameter names that mean "the caller"
    guards: frozenset[str] = frozenset()  # more decorators, mixins and dependencies that are checks


DEFAULTS = Settings()


@dataclass(frozen=True)
class Check:
    id: str
    kind: str
    file: str
    line: int
    function: str
    code: str
    edits: tuple[Edit, ...] = field(repr=False)

    @property
    def key(self) -> tuple[str, str, str, str]:
        """Identifies the check even after lines move or other checks are added."""
        return (self.file, self.function, self.kind, self.code)


class Source:
    """Source text addressed by syntax-tree positions, which count UTF-8 bytes."""

    def __init__(self, text: str):
        self.data = text.encode()
        self.lines = [0] + [i + 1 for i, byte in enumerate(self.data) if byte == 10]

    def start(self, node: Node) -> int:
        return self.lines[node.lineno - 1] + node.col_offset

    def end(self, node: Node) -> int:
        assert node.end_lineno is not None and node.end_col_offset is not None
        return self.lines[node.end_lineno - 1] + node.end_col_offset

    def text(self, node: Node) -> str:
        return self.data[self.start(node) : self.end(node)].decode()

    def line(self, number: int) -> str:
        return self.data[self.lines[number - 1] :].split(b"\n", 1)[0].decode()

    def whole_lines(self, node: ast.expr | ast.stmt) -> Edit:
        last = node.end_lineno or node.lineno
        end = self.lines[last] if last < len(self.lines) else len(self.data)
        return (self.lines[node.lineno - 1], end, "")

    def without(self, item: Node, group: ast.expr | None = None, end: int = 0) -> Edit:
        """Remove one item from a comma-separated list, with the comma after it."""
        if isinstance(group, ast.Tuple):  # (A,) must become () and (A, B) must become (B,)
            rest = [self.text(e) for e in group.elts if e is not item]
            return (self.start(group), self.end(group), f"({', '.join(rest)}{',' * (len(rest) == 1)})")
        end = end or self.end(item)
        after = self.data[end:].lstrip()
        if after.startswith(b","):
            end = len(self.data) - len(after[1:].lstrip(b" "))
        return (self.start(item), end, "")

    def edited(self, edits: Sequence[Edit]) -> str:
        data = self.data
        for start, end, text in sorted(edits, reverse=True):
            data = data[:start] + text.encode() + data[end:]
        return data.decode()
