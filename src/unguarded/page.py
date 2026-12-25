"""A report to read in the browser: one file, no scripts, nothing loaded from anywhere else.

A check that could be deleted without any test failing is shown struck out. The code and the
test names come from the project under test, so everything that is written here is escaped.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from html import escape
from itertools import groupby
from pathlib import Path

from . import __version__
from .patch import deleted_words, diff
from .report import GAPS, count, explain
from .run import CAUGHT, UNCLEAR, Report, Verdict

LONGEST_LIST = 40

STYLE = """
:root { color-scheme: light dark; --paper: #fff; --ink: #1b2533; --quiet: #56637a; --line: #d5dce6;
  --wash: #f2f5f9; --gone: #b4142f; --kept: #17663f }
@media (prefers-color-scheme: dark) { :root { --paper: #1b2433; --ink: #e7ecf4; --quiet: #a3b0c3;
  --line: #38465c; --wash: #253044; --gone: #ff97a3; --kept: #86d9ad } }
* { box-sizing: border-box }
body { margin: 0; background: var(--paper); color: var(--ink);
  font: 1.0625rem/1.55 Seravek, "Gill Sans Nova", Ubuntu, Calibri, "DejaVu Sans", sans-serif }
main { max-width: 58rem; margin: 0 auto; padding: 2.5rem 1.25rem 6rem }
a { color: inherit; text-underline-offset: .15em }
h1 { max-width: 19ch; margin: 2.75rem 0 1.25rem; font-size: clamp(2rem, 6vw, 3.4rem); line-height: 1.08;
  font-weight: 600; letter-spacing: -.02em; text-wrap: balance }
h2 { margin: 3.25rem 0 .5rem; padding-bottom: .5rem; border-bottom: 2px solid var(--ink); overflow-wrap: anywhere }
h2, h3 { font-size: 1.0625rem; font-weight: 600 }
h3 { margin: 0; overflow-wrap: anywhere }
p { max-width: 64ch; margin: .75rem 0; text-wrap: pretty }
code, pre { font: .9rem/1.6 ui-monospace, "Cascadia Code", Menlo, Consolas, "DejaVu Sans Mono", monospace }
header { display: flex; flex-wrap: wrap; justify-content: space-between; gap: .25rem 2rem }
fieldset { display: flex; flex-wrap: wrap; gap: .25rem 1.75rem; margin: 2.25rem 0 0; padding: 0; border: 0 }
legend { float: left; margin-right: 1.75rem; padding: 0; color: var(--quiet) }
label { cursor: pointer }
input { margin: 0 .3rem 0 0; accent-color: var(--ink) }
article { display: grid; grid-template-columns: minmax(2rem, 6%) minmax(0, 1fr); gap: 0 1.25rem; padding: 1.25rem 0;
  border-bottom: 1px solid var(--line) }
article > span { padding-top: .15rem; text-align: right; color: var(--quiet); font-variant-numeric: tabular-nums }
article p { margin: .35rem 0; overflow-wrap: anywhere }
article > div > code { display: block; margin: .35rem 0; white-space: pre-wrap; overflow-wrap: anywhere }
del { color: var(--gone); text-decoration-thickness: .1em }
.caught b { color: var(--kept) }
.gap b { color: var(--gone) }
details { margin-top: .5rem }
summary { cursor: pointer; color: var(--quiet) }
pre, details ul { margin: .5rem 0 0; padding: .9rem 1.1rem; background: var(--wash); overflow-x: auto }
details ul { list-style: none; overflow-wrap: anywhere }
.minus { color: var(--gone) }
.plus { color: var(--kept) }
:focus-visible { outline: 3px solid var(--kept); outline-offset: 3px }
main:has(#show-gap:checked) :is(.caught, .only-caught),
main:has(#show-caught:checked) :is(.gap, .unclear, .only-gap) { display: none }
footer { margin-top: 3rem; color: var(--quiet) }
"""


def to_html(report: Report, root: Path, title: str, link: str = "") -> str:
    gaps, caught = report.having(*GAPS), report.having(CAUGHT)
    total = count(len(report.verdicts), "access check")
    if gaps:
        headline = f"{len(gaps)} of {total} can be deleted and every test still passes"
        meaning = (
            "A gap is not a hole in the application: the check is there, and it works. But if it were ever "
            "removed by mistake, no test would say so."
        )
    else:
        headline = f"{total}, and a test fails for each one that is deleted"
        meaning = "If one of them were ever removed by mistake, the tests would say so."
    unclear = report.having(UNCLEAR)
    doubt = f" {count(len(unclear), 'check')} gave no clear answer." if unclear else ""
    name = f'<a href="{escape(link)}">{escape(title)}</a>' if link else escape(title)
    choices = [("gap", "What the tests miss", len(gaps) + len(unclear)), ("caught", "What they catch", len(caught))]
    choices.append(("all", "Everything", len(report.verdicts)))
    checked = "gap" if gaps or unclear else "all"
    radios = ""
    for key, text, number in choices:
        state = " checked" if key == checked else ""
        radios += f'<label><input type="radio" name="show" id="show-{key}"{state}> {text} ({number})</label>\n'
    files = groupby(report.verdicts, key=lambda v: v.check.file)
    return f"""<!DOCTYPE html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}: would the tests notice?</title>
<style>{STYLE}</style>
<main>
<header><span>{name}</span><span>{count(report.tests, "passing test")}</span></header>
<h1>{headline}</h1>
<p>Each check was switched off by itself, and the tests that use it were run again.{doubt} {meaning}</p>
<fieldset><legend>Show</legend>
{radios}
</fieldset>
{"".join(_file(file, list(verdicts), root) for file, verdicts in files)}
<footer>unguarded {__version__}, {date.today():%d %B %Y}</footer>
</main>
</html>
"""


def _file(file: str, verdicts: Sequence[Verdict], root: Path) -> str:
    kinds = {_kind(v) for v in verdicts}
    only = f' class="only-{kinds.pop()}"' if len(kinds) == 1 and kinds <= {"gap", "caught"} else ""
    return f"<section{only}>\n<h2>{escape(file)}</h2>\n{''.join(_check(v, root) for v in verdicts)}</section>\n"


def _kind(verdict: Verdict) -> str:
    return "gap" if verdict.status in GAPS else verdict.status


def _check(verdict: Verdict, root: Path) -> str:
    check = verdict.check
    code = escape(check.code)
    if verdict.status in GAPS:
        # Of `if not note or note.owner != me` only the second half is an access check.
        part = escape(deleted_words(check, root))
        code = code.replace(part, f"<del>{part}</del>") if part in code else f"<del>{code}</del>"
    result = f"<b>{verdict.status.capitalize()}.</b> {escape(explain(verdict))}"
    if verdict.caught_by:
        result = f"<b>Caught</b> by {escape(verdict.caught_by)}"
    return f"""<article class="{_kind(verdict)}">
<span>{check.line}</span>
<div>
<h3>{escape(check.function)}</h3>
<code>{code}</code>
<p>{result}</p>
{_deletion(diff(check, root))}{_tests(verdict.tests)}</div>
</article>
"""


def _deletion(patch: str) -> str:
    lines = []
    for line in patch.splitlines()[2:]:  # without the two lines that name the file
        name = {"-": "minus", "+": "plus"}.get(line[:1])
        lines.append(f'<span class="{name}">{escape(line)}</span>' if name else escape(line))
    return f"<details><summary>The deletion</summary><pre>{chr(10).join(lines)}</pre></details>\n"


def _tests(tests: Sequence[str]) -> str:
    if not tests:
        return ""
    names = [f"<li>{escape(test)}</li>" for test in tests[:LONGEST_LIST]]
    if len(tests) > LONGEST_LIST:
        names.append(f"<li>and {len(tests) - LONGEST_LIST} more</li>")
    title = "The test that runs through it" if len(tests) == 1 else f"The {len(tests)} tests that run through it"
    return f"<details><summary>{title}</summary><ul>{''.join(names)}</ul></details>\n"
