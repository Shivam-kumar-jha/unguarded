"""The command line."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tomllib
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import __version__
from .compare import compare
from .inventory import Inventory, find_checks
from .page import to_html
from .patch import diff
from .report import GAPS, count, describe, place, save_known, split_known, summary, to_json, to_sarif
from .run import CAUGHT, MISSED, NEVER_RUN, UNCLEAR, CannotRun, Project, Report, Verdict
from .source import Settings

EXAMPLES = """
examples:
  unguarded list app                     every access check in the folder app
  unguarded test app                     switch each one off and run your tests
  unguarded test app -- tests/api -q     the same, with arguments for pytest
  unguarded diff main app                checks that were removed or changed since main
  unguarded patch ID app | git apply     delete one check for real, to see for yourself

exit code: 0 all good, 1 something to look at, 2 it could not run
"""


COLOURS = {CAUGHT: 32, MISSED: 31, NEVER_RUN: 31, UNCLEAR: 33}


def main(argv: Sequence[str] | None = None) -> int:
    words = list(sys.argv[1:] if argv is None else argv)
    for_pytest: list[str] | None = None
    if "--" in words:
        words, for_pytest = words[: words.index("--")], words[words.index("--") + 1 :]
    options = _parser().parse_args(words)
    root = Path.cwd().resolve()
    config = _config(root)
    sources = [root / s for s in options.sources or config.get("sources", [])]
    if not sources:
        return _fail("Say which folder holds your application, for example: unguarded test app")
    for source in sources:
        if not source.exists():
            return _fail(f"There is no {source.relative_to(root)} here.")
    settings = Settings(frozenset(config.get("callers", [])), frozenset(config.get("guards", [])))
    try:
        if options.command == "list":
            return _list(find_checks(sources, root, settings))
        if options.command == "diff":
            return _diff(options.revision, sources, root, settings)
        if options.command == "patch":
            return _patch(options.id, find_checks(sources, root, settings), root)
        arguments = for_pytest if for_pytest is not None else config.get("pytest", [])
        return _test(options, Project(sources, root, settings, arguments, options.timeout))
    except (ValueError, CannotRun) as problem:
        return _fail(str(problem))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="unguarded",
        description="Delete an access check. Would your tests notice?",
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"unguarded {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    listing = commands.add_parser("list", help="show every access check it can find")
    test = commands.add_parser("test", help="switch each check off and see whether your tests notice")
    test.add_argument("--only", metavar="TEXT", help="just the checks whose id contains this text")
    test.add_argument("--jobs", type=int, default=1, metavar="N",
                      help="run N at once; only safe if every pytest process gets its own database")  # fmt: skip
    test.add_argument("--timeout", type=float, default=60, metavar="S", help="seconds allowed for starting up")
    test.add_argument("--all", action="store_true", help="also show the checks that were caught")
    test.add_argument("--html", type=Path, metavar="FILE", help="write a page to read in the browser")
    test.add_argument("--title", metavar="TEXT", help="the name at the top of that page (default: this folder's name)")
    test.add_argument("--json", type=Path, metavar="FILE", help="write the full result")
    test.add_argument("--sarif", type=Path, metavar="FILE", help="write the gaps for GitHub code scanning")
    test.add_argument("--known", type=Path, metavar="FILE", help="gaps listed here do not fail the run")
    test.add_argument("--save-known", type=Path, metavar="FILE", help="write today's gaps to such a list")
    change = commands.add_parser("diff", help="show the checks that a change removed, changed or added")
    change.add_argument("revision", help="a git branch, tag or commit to compare with")
    patch = commands.add_parser("patch", help="print a diff that deletes one check")
    patch.add_argument("id", help="as shown by `unguarded list`")
    for command in (listing, test, change, patch):
        command.add_argument("sources", nargs="*", metavar="SOURCE", help="folder or file with application code")
    return parser


def _config(root: Path) -> dict[str, Any]:
    file = root / "pyproject.toml"
    if not file.exists():
        return {}
    found = tomllib.loads(file.read_text(encoding="utf-8")).get("tool", {}).get("unguarded", {})
    return dict(found)


def _coloured(text: str, status: str) -> str:
    if not sys.stdout.isatty() or "NO_COLOR" in os.environ:
        return text
    return text.replace(status, f"\033[{COLOURS[status]}m{status}\033[0m", 1)


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _warn_unreadable(files: dict[str, str]) -> None:
    for name, why in files.items():
        print(f"Skipped {name}: {why}", file=sys.stderr)


def _list(found: Inventory) -> int:
    _warn_unreadable(found.unreadable)
    for check in found.checks:
        print(f"{place(check)}  {check.code}\n    {check.id}")
    kinds = ", ".join(f"{n} {kind}" for kind, n in Counter(c.kind for c in found.checks).most_common())
    print(f"\n{count(len(found.checks), 'access check')}{f' ({kinds})' if kinds else ''}.")
    return 0


def _diff(revision: str, sources: list[Path], root: Path, settings: Settings) -> int:
    change = compare(revision, sources, root, settings)
    _warn_unreadable(change.unreadable)
    for title, checks in (("removed", change.removed), ("added", change.added)):
        for check in checks:
            print(f"  {title:8} {check.file}  {check.function}\n           {check.code}\n")
    for old, new in change.changed:
        print(f"  changed  {new.file}  {new.function}\n           was: {old.code}\n           now: {new.code}\n")
    for old, new in change.moved:
        print(f"  moved    {old.file}  {old.function}\n           to:  {new.file}  {new.function}")
        print(f"           {old.code}\n")
    numbers = (f"{len(getattr(change, name))} {name}" for name in ("removed", "changed", "moved", "added"))
    print(f"Access checks since {revision}: {', '.join(numbers)}.")
    return 1 if change.removed or change.changed else 0


def _patch(name: str, found: Inventory, root: Path) -> int:
    check = next((c for c in found.checks if c.id == name), None)
    if check is None:
        return _fail(f"No access check has the id {name}. `unguarded list` shows them all.")
    print(diff(check, root), end="")
    return 0


def _test(options: argparse.Namespace, project: Project) -> int:
    if options.known and not options.known.exists():
        return _fail(f"There is no {options.known} here.")
    found = find_checks(project.sources, project.root, project.settings)
    _warn_unreadable(found.unreadable)
    checks = [c for c in found.checks if not options.only or options.only in c.id]
    if not checks:
        return _fail("No access checks found. `unguarded list` shows what it recognises.")
    live = sys.stderr.isatty()
    if live:
        print("Running your tests twice, to see that they pass and which checks they reach.", file=sys.stderr)
    finished = 0

    def started(report: Report) -> None:
        print(f"{count(len(checks), 'access check')}, {count(report.tests, 'passing test')}.", flush=True)
        if report.failing:
            print(f"Left out {count(len(report.failing), 'test')} already failing before anything was changed.")
        if report.unsteady:
            print(f"Left out {count(len(report.unsteady), 'test')} passing only outside this tool.")

    def tell(verdict: Verdict) -> None:
        nonlocal finished
        finished += 1
        if live:
            print(f"\r{finished} of {len(checks)}", end="", file=sys.stderr, flush=True)

    try:
        report = project.examine(checks, options.jobs, tell, started)
    except CannotRun as problem:
        tail = "\n".join(str(problem).strip().splitlines()[-25:])
        return _fail(f"{tail}\n\nYour tests have to pass before a check can be switched off. pytest said the above.")
    if live:
        print("\r\033[K", end="", file=sys.stderr)

    if not options.only and all(v.status == NEVER_RUN for v in report.verdicts):
        return _fail(
            "No test reached any access check. Either none of them make requests, or they talk to an\n"
            "application in another process, which this tool cannot see into."
        )
    gaps, closed = report.having(*GAPS), 0
    if options.known:
        gaps, closed = split_known(gaps, options.known)
    shown = report.verdicts if options.all else [*gaps, *report.having(UNCLEAR)]
    if shown:
        print("\n" + "\n\n".join(_coloured(describe(v), v.status) for v in shown))
    print(f"\n{summary(report)} ({report.seconds:.0f} seconds)")
    if options.known:
        better = f" {count(closed, 'known gap')} {'is' if closed == 1 else 'are'} closed." if closed else ""
        print(f"{len(gaps)} new since {options.known}.{better}")
    if options.html:
        page = to_html(report, project.root, options.title or project.root.name)
        options.html.write_text(page, encoding="utf-8")
    if options.json:
        options.json.write_text(json.dumps(to_json(report), indent=2) + "\n", encoding="utf-8")
    if options.sarif:
        options.sarif.write_text(json.dumps(to_sarif(gaps), indent=2) + "\n", encoding="utf-8")
    if options.save_known:
        saved = save_known(report.verdicts, options.save_known)
        print(f"Wrote {count(saved, 'known gap')} to {options.save_known}.")
        return 0
    return 1 if gaps else 0


if __name__ == "__main__":
    sys.exit(main())
