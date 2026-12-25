"""Switch off one access check at a time, and see whether the project's own tests notice."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from .rewrite import Check, Settings

CAUGHT = "caught"  # a test fails without the check
MISSED = "missed"  # tests run through the check, and all pass without it
NEVER_RUN = "never run"  # no test gets as far as the check
UNCLEAR = "unclear"  # no trustworthy answer

# pytest options that take their value as a separate word, so that value is not a path
WITH_VALUE = frozenset("-c -k -m -n -o -p -r -W --rootdir --confcutdir --ds --dc --tb --color --maxfail".split())


@dataclass
class Result:
    """What one pytest run did."""

    exit: int = -1
    tests: dict[str, str] = field(default_factory=dict)
    names: dict[str, str] = field(default_factory=dict)  # what pytest calls each test
    seconds: dict[str, float] = field(default_factory=dict)
    messages: dict[str, str] = field(default_factory=dict)
    place: dict[str, str] = field(default_factory=dict)
    reached: dict[str, list[str]] = field(default_factory=dict)
    unwatchable: list[str] = field(default_factory=list)
    output: str = ""
    timed_out: bool = False
    elapsed: float = 0

    @property
    def passed(self) -> set[str]:
        return {t for t, outcome in self.tests.items() if outcome == "passed"}

    @property
    def failed(self) -> list[str]:
        return [t for t, outcome in self.tests.items() if outcome in ("failed", "error")]


@dataclass
class Verdict:
    check: Check
    status: str
    tests: list[str]
    caught_by: str = ""
    message: str = ""


@dataclass
class Report:
    verdicts: list[Verdict] = field(default_factory=list)
    tests: int = 0
    failing: list[str] = field(default_factory=list)  # already failing before anything was changed
    unsteady: list[str] = field(default_factory=list)  # pass normally, but not under this tool
    seconds: float = 0

    def having(self, *statuses: str) -> list[Verdict]:
        return [v for v in self.verdicts if v.status in statuses]


class CannotRun(Exception):
    """The project's tests give us nothing to work with."""


@dataclass
class Project:
    sources: Sequence[Path]
    root: Path
    settings: Settings
    arguments: Sequence[str] = ()  # for pytest
    timeout: float = 60
    place: dict[str, str] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)

    def run(self, mode: str, off: str = "", tests: Sequence[str] | None = None, limit: float | None = None) -> Result:
        """Run pytest once, in its own process."""
        with tempfile.TemporaryDirectory(prefix="unguarded-") as folder:
            job, answer, log = (Path(folder) / name for name in ("job.json", "result.json", "output.txt"))
            job.write_text(json.dumps({
                "mode": mode, "off": off, "tests": tests, "root": str(self.root), "result": str(answer),
                "sources": [str(s) for s in self.sources],
                "callers": sorted(self.settings.callers), "guards": sorted(self.settings.guards),
            }))  # fmt: skip
            arguments = list(self.arguments) if tests is None else self._only_files_of(tests)
            if off:
                arguments.append("--maxfail=1")
            started = time.monotonic()
            timed_out = False
            # The same order in every run, also for tests that take their parameters from a set.
            env = {"PYTHONHASHSEED": "0"} | os.environ
            with log.open("w") as output:
                command = [sys.executable, "-m", "unguarded.worker", str(job), *arguments]
                try:
                    subprocess.run(
                        command, cwd=self.root, env=env, stdout=output, stderr=subprocess.STDOUT, timeout=limit
                    )
                except subprocess.TimeoutExpired:
                    timed_out = True
            answers = json.loads(answer.read_text()) if answer.exists() else {}
            text = log.read_text(errors="replace")
            return Result(**answers, output=text, timed_out=timed_out, elapsed=time.monotonic() - started)

    def _only_files_of(self, tests: Iterable[str]) -> list[str]:
        """The user's pytest options, but only the files that hold these tests. Collection is slow."""
        if any("::" in word for word in self.arguments):
            return list(self.arguments)  # a selection inside a file: keep it, or tests change places
        options: list[str] = []
        previous = ""
        for word in self.arguments:
            is_path = not word.startswith("-") and (self.root / word.split("::")[0]).exists()
            if not is_path or previous in WITH_VALUE:
                options.append(word)
            previous = word
        # Without these, pytest would work out its root folder from the shorter list of
        # files, and could then give the same tests different names.
        if "--rootdir" not in " ".join(options):
            options.append(f"--rootdir={self.place['rootdir']}")
        if self.place["ini"] and "-c" not in options:
            options += ["-c", self.place["ini"]]
        files = dict.fromkeys(str(Path(self.place["rootdir"]) / t.split("::")[0]) for t in tests)
        return options + list(files)

    def examine(
        self, checks: Sequence[Check], jobs: int = 1, tell: Callable[[Verdict], None] = lambda v: None,
        started: Callable[[Report], None] = lambda r: None,
    ) -> Report:  # fmt: skip
        begin = time.monotonic()
        plain = self.run("plain")
        if not plain.passed:
            raise CannotRun(plain.output)
        self.place = plain.place
        watched = self.run("watch")
        steady = [t for t in plain.tests if t in plain.passed and t in watched.passed]
        report = Report(
            tests=len(plain.passed),
            failing=[plain.names.get(t, t) for t in plain.failed],
            unsteady=[plain.names.get(t, t) for t in sorted(plain.passed - watched.passed)],
        )
        if not steady:
            raise CannotRun(watched.output)
        started(report)

        def judge(check: Check) -> Verdict:
            arrivals = set(steady if check.id in watched.unwatchable else watched.reached.get(check.id, ()))
            verdict = self._judge(check, [t for t in steady if t in arrivals], watched.seconds)
            verdict.tests = [watched.names.get(t, t) for t in verdict.tests]
            verdict.caught_by = watched.names.get(verdict.caught_by, verdict.caught_by)
            return verdict

        with ThreadPoolExecutor(max_workers=jobs) as pool:
            for done in as_completed([pool.submit(judge, c) for c in checks]):
                report.verdicts.append(done.result())
                tell(report.verdicts[-1])
        position = {c.id: i for i, c in enumerate(checks)}
        report.verdicts.sort(key=lambda v: position[v.check.id])
        report.seconds = time.monotonic() - begin
        return report

    def _judge(self, check: Check, tests: list[str], seconds: dict[str, float]) -> Verdict:
        if not tests:
            return Verdict(check, NEVER_RUN, [])
        while tests:
            limit = self.timeout + 5 * sum(seconds.get(t, 0) for t in tests)
            without = self.run("on", off=check.id, tests=tests, limit=limit)
            if without.timed_out:
                return Verdict(check, UNCLEAR, tests, message=f"the tests did not finish in {limit:.0f} seconds")
            if without.exit == 0 and without.passed:
                return Verdict(check, MISSED, tests)

            # Something failed. Before believing it, run the same tests with the check in
            # place: a test can also fail because it needs one that was left out.
            culprit = without.failed[0] if without.failed else ""
            same = tests[: tests.index(culprit) + 1] if culprit in tests else tests
            control = self.run("on", tests=same, limit=limit)
            if culprit in control.passed:
                return Verdict(check, CAUGHT, tests, culprit, without.messages.get(culprit, ""))
            if not culprit and control.passed:
                return Verdict(check, CAUGHT, tests, message="the application does not start without it")
            still_good = [t for t in tests if t not in same or t in control.passed]
            if len(still_good) == len(tests):
                break
            tests = still_good
        return Verdict(check, UNCLEAR, tests, message="its tests only pass as part of the full run")
