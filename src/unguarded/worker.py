"""One pytest run in its own process: python -m unguarded.worker JOB.json [pytest arguments]"""

from __future__ import annotations

import json
import sys
from collections import Counter
from collections.abc import Generator
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import pytest

from . import importer, switch
from .rewrite import Settings


class Recorder:
    """A pytest plugin that picks the tests to run and writes down what happened.

    A test like test_get[3f2a...], with uuid4() as its parameter, has another name in every
    run. So a test is known here by its place, as in "the second test_get in this file".
    """

    def __init__(self, only: list[str] | None):
        self.only = set(only) if only is not None else None
        self.known_as: dict[str, str] = {}  # pytest's name for it: ours
        self.tests: dict[str, str] = {}  # test: passed, failed, error or skipped
        self.seconds: dict[str, float] = {}
        self.messages: dict[str, str] = {}
        self.place: dict[str, str] = {}

    def pytest_configure(self, config: pytest.Config) -> None:
        self.place = {"rootdir": str(config.rootpath), "ini": str(config.inipath or "")}

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_collection_modifyitems(self, config: pytest.Config, items: list[pytest.Item]) -> Generator[None]:
        # Before other plugins can shuffle them:
        seen: Counter[str] = Counter()
        for item in items:
            function, _, parameters = item.nodeid.partition("[")
            seen[function] += 1
            self.known_as[item.nodeid] = f"{function}#{seen[function]}" if parameters else function
        yield
        if self.only is not None:
            dropped = [i for i in items if self.known_as[i.nodeid] not in self.only]
            items[:] = [i for i in items if self.known_as[i.nodeid] in self.only]
            config.hook.pytest_deselected(items=dropped)

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_protocol(self, item: pytest.Item) -> Generator[None, Any, Any]:
        switch.current_test = self.known_as.get(item.nodeid, item.nodeid)
        try:
            return (yield)
        finally:
            switch.current_test = ""

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        test = self.known_as.get(report.nodeid, report.nodeid)
        self.seconds[test] = self.seconds.get(test, 0) + report.duration
        if report.failed:
            self.tests[test] = "failed" if report.when == "call" else "error"
            crash = getattr(report.longrepr, "reprcrash", None)
            message = crash.message if crash else str(report.longrepr)
            self.messages.setdefault(test, message.strip().splitlines()[0][:200] if message.strip() else "")
        elif report.skipped:
            self.tests.setdefault(test, "skipped")
        elif report.when == "call":
            self.tests.setdefault(test, "passed")


def main(job_file: str, arguments: list[str]) -> int:
    job = json.loads(Path(job_file).read_text())
    if job["mode"] != "plain":
        settings = Settings(frozenset(job["callers"]), frozenset(job["guards"]))
        importer.install([Path(s) for s in job["sources"]], Path(job["root"]), settings)
        switch.off = job["off"]
        switch.watching = job["mode"] == "watch"
    recorder = Recorder(job["tests"])
    # One process, no coverage and no cache: we need every test here, and nothing left behind.
    extra = ["-p", "no:cacheprovider"]
    extra += ["-n0"] if find_spec("xdist") else []
    extra += ["--no-cov"] if find_spec("pytest_cov") else []
    code = pytest.main([*arguments, *extra], plugins=[recorder])
    result = {
        "exit": int(code),
        "tests": recorder.tests,
        "names": {ours: name for name, ours in recorder.known_as.items()},
        "seconds": recorder.seconds,
        "messages": recorder.messages,
        "place": recorder.place,
        "reached": {check: sorted(tests) for check, tests in switch.reached.items()},
        "unwatchable": sorted(switch.unwatchable),
    }
    Path(job["result"]).write_text(json.dumps(result))
    return int(code)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
