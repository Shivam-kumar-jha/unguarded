"""Say what was found: on the screen, as JSON, and as SARIF for GitHub's code scanning."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from . import __version__
from .rewrite import Check
from .run import CAUGHT, MISSED, NEVER_RUN, UNCLEAR, Report, Verdict

GAPS = (MISSED, NEVER_RUN)
MEANING = {
    CAUGHT: "a test fails without the check",
    MISSED: "tests use this code, and all still pass without the check",
    NEVER_RUN: "no test gets as far as the check",
    UNCLEAR: "no trustworthy answer",
}


def count(number: int, thing: str) -> str:
    return f"{number} {thing}" + ("" if number == 1 else "s")


def explain(verdict: Verdict) -> str:
    if verdict.status == MISSED:
        if len(verdict.tests) == 1:
            return "1 test runs through this check. Without it, it still passes."
        return f"{len(verdict.tests)} tests run through this check. Without it, they all still pass."
    if verdict.status == NEVER_RUN:
        return "No test gets as far as this check."
    if verdict.status == CAUGHT:
        return f"Caught by {verdict.caught_by}" if verdict.caught_by else verdict.message
    return f"No clear answer: {verdict.message}."


def place(check: Check) -> str:
    return f"{check.file}:{check.line}"


def describe(verdict: Verdict) -> str:
    check = verdict.check
    lines = (f"{place(check)}  {check.function}", check.code, explain(verdict))
    return f"  {verdict.status:9}  " + ("\n" + " " * 13).join(lines)


def summary(report: Report) -> str:
    counts = Counter(v.status for v in report.verdicts)
    parts = [f"{counts[s]} {s}" for s in (CAUGHT, MISSED, NEVER_RUN, UNCLEAR) if counts[s]]
    return f"{count(len(report.verdicts), 'access check')}: {', '.join(parts)}."


# --- Gaps that are already known ---------------------------------------------


def _key(check: Check) -> dict[str, str]:
    return {"file": check.file, "function": check.function, "kind": check.kind, "code": check.code}


def save_known(verdicts: Iterable[Verdict], path: Path) -> int:
    gaps = [_key(v.check) for v in verdicts if v.status in GAPS]
    path.write_text(json.dumps(gaps, indent=2) + "\n", encoding="utf-8")
    return len(gaps)


def split_known(gaps: Sequence[Verdict], path: Path) -> tuple[list[Verdict], int]:
    """New gaps, and how many known ones have since been closed."""
    known = Counter(json.dumps(k, sort_keys=True) for k in json.loads(path.read_text(encoding="utf-8")))
    new = []
    for gap in gaps:
        key = json.dumps(_key(gap.check), sort_keys=True)
        if known[key] > 0:
            known[key] -= 1
        else:
            new.append(gap)
    return new, sum(known.values())


# --- Files for other programs ------------------------------------------------


def to_json(report: Report) -> dict[str, Any]:
    return {
        "tool": f"unguarded {__version__}",
        "tests": report.tests,
        "already_failing": report.failing,
        "not_used": report.unsteady,
        "seconds": round(report.seconds, 1),
        "counts": dict(Counter(v.status for v in report.verdicts)),
        "checks": [
            {"id": v.check.id, **_key(v.check), "line": v.check.line, "status": v.status, "tests": v.tests,
             "caught_by": v.caught_by, "message": v.message}
            for v in report.verdicts
        ],
    }  # fmt: skip


def to_sarif(verdicts: Iterable[Verdict]) -> dict[str, Any]:
    names = {MISSED: "missed-access-check", NEVER_RUN: "untested-access-check"}
    rules = [
        {
            "id": names[status],
            "shortDescription": {"text": f"Access check: {MEANING[status]}"},
            "help": {"text": "Add a test that makes this request as someone who should be refused."},
            "defaultConfiguration": {"level": "warning"},
        }
        for status in GAPS
    ]
    results = [
        {
            "ruleId": names[v.status],
            "level": "warning",
            "message": {"text": f"{explain(v)} Check: {v.check.code}"},
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": v.check.file},
                        "region": {"startLine": v.check.line},
                    }
                }
            ],
            "partialFingerprints": {"accessCheck/v1": v.check.id},
        }
        for v in verdicts
        if v.status in GAPS
    ]
    driver = {
        "name": "unguarded",
        "version": __version__,
        "informationUri": "https://github.com/Shivam-kumar-jha/unguarded",
        "rules": rules,
    }
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{"tool": {"driver": driver}, "results": results}],
    }
