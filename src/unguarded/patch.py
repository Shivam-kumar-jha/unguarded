"""Delete a check from the source text, as an ordinary diff.

This does not go through the import hook or the switches. It is a second way to make the
same change, so a result can be confirmed without trusting this tool: apply the patch,
run the tests as usual, and see.
"""

from __future__ import annotations

import difflib
from importlib.util import decode_source
from pathlib import Path

from .rewrite import Check, Source


def deleted(check: Check, root: Path) -> tuple[str, str]:
    """The file as it is, and as it would be without the check."""
    text = decode_source((root / check.file).read_bytes())
    return text, Source(text).edited(check.edits)


def deleted_words(check: Check, root: Path) -> str:
    """Just the part that goes, on one line."""
    source = Source(deleted(check, root)[0])
    return " ".join(" ".join(source.data[start:end].decode() for start, end, _ in check.edits).split())


def diff(check: Check, root: Path) -> str:
    before, after = deleted(check, root)
    lines = difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True), f"a/{check.file}", f"b/{check.file}"
    )
    return "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines)
