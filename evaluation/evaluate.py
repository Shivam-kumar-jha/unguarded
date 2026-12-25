"""Run the tool on real projects at fixed commits, and check its answers the slow way.

    python evaluation/evaluate.py flask-tutorial microblog-api
    python evaluation/evaluate.py --table

For every project in projects.toml: get the code, install it together with this copy of the
tool, and run `unguarded test`. Then, for each access check, delete it from the source file
with `git apply`, run the project's whole test suite with plain pytest, and put the file back.
The two answers have to agree. Needs git and uv; some projects need a database as well.

An answer found by hand does not depend on the tool, only on what was deleted. So it is kept
in results/by_hand.json, and used again when the same deletion comes up in a later run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shlex
import subprocess
import tempfile
import tomllib
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
BY_HAND = HERE / "results" / "by_hand.json"
DOCS = HERE.parent / "docs"  # published as a small website
PROJECTS: dict[str, dict[str, Any]] = tomllib.loads((HERE / "projects.toml").read_text(encoding="utf-8"))


def run(command: list[Any], folder: Path, env: dict[str, str], check: bool = True) -> subprocess.CompletedProcess[str]:
    done = subprocess.run([str(c) for c in command], cwd=folder, env=env, capture_output=True, text=True)
    if check and done.returncode:
        raise SystemExit(f"{shlex.join(map(str, command))}\n{done.stdout[-3000:]}{done.stderr[-3000:]}")
    return done


def download(project: dict[str, Any], code: Path) -> None:
    if not code.exists():
        code.mkdir(parents=True)
        run(["git", "init", "-q"], code, dict(os.environ))
        run(["git", "fetch", "-q", "--depth", "1", project["repository"], project["commit"]], code, dict(os.environ))
        run(["git", "checkout", "-q", "FETCH_HEAD"], code, dict(os.environ))


def prepare(name: str, project: dict[str, Any], work: Path) -> tuple[Path, dict[str, str]]:
    """Get the code and an environment to run it in. Both are kept for next time."""
    code, venv = work / name / "code", work / name / "venv"
    folder = code / project.get("folder", ".")
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"} | {"TZ": "UTC"} | project.get("env", {})
    env |= {"PATH": f"{venv / 'bin'}{os.pathsep}{env['PATH']}", "PYTHONPATH": str(HERE / "settings")}
    download(project, code)
    if not venv.exists():
        run(["uv", "venv", "-q", "--python", project["python"], venv], work, env)
        run(["uv", "pip", "install", "-q", "--python", venv, *project["install"]], folder, env)
        for command in project.get("setup", []):
            run(shlex.split(command), folder, env)
    run(["uv", "pip", "install", "-q", "--python", venv, "--reinstall-package", "unguarded", HERE.parent], folder, env)
    return folder, env


def evaluate(name: str, project: dict[str, Any], work: Path) -> None:
    folder, env = prepare(name, project, work)
    if run(["git", "diff", "--stat"], folder, env).stdout:
        raise SystemExit(f"{folder} has changes. Put it back first: git checkout .")
    sources, arguments = project["sources"], project.get("pytest", [])
    tool = ["python", "-m", "unguarded"]
    pytest = ["python", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *arguments]
    run(pytest, folder, env)  # everything has to pass before anything is changed

    with tempfile.TemporaryDirectory() as temporary:
        answer, patch = Path(temporary) / "result.json", Path(temporary) / "check.patch"
        files = ["--json", answer, "--html", DOCS / f"{name}.html", "--title", name]
        done = run([*tool, "test", *sources, *files, "--", *arguments], folder, env, check=False)
        print(f"{name}: {done.stdout.strip().splitlines()[-1]}", flush=True)
        found = json.loads(answer.read_text(encoding="utf-8"))
        checks = found["checks"]
        chosen = checks
        if limit := project.get("by_hand"):  # a sample, where a full run would take many hours
            chosen = random.Random(0).sample(checks, min(limit, len(checks)))

        by_hand: dict[str, bool] = {}
        known: dict[str, bool] = json.loads(BY_HAND.read_text(encoding="utf-8")) if BY_HAND.exists() else {}
        for check in chosen:
            text = run([*tool, "patch", check["id"], *sources], folder, env).stdout
            deletion = hashlib.sha256((project["commit"] + text).encode()).hexdigest()[:20]
            if deletion in known:
                by_hand[check["id"]] = known[deletion]
                continue
            patch.write_text(text, encoding="utf-8")
            run(["git", "apply", patch], folder, env)
            assert run(["git", "diff", "--name-only"], folder, env).stdout, "the patch changed nothing"
            try:
                by_hand[check["id"]] = run(pytest, folder, env, check=False).returncode != 0
            finally:
                run(["git", "checkout", "-q", "--", check["file"]], folder, env)
            known[deletion] = by_hand[check["id"]]
            BY_HAND.write_text(json.dumps(known, indent=0, sort_keys=True) + "\n", encoding="utf-8")
            print(f"  by hand: {'a test fails' if by_hand[check['id']] else 'all pass':12} {check['id']}", flush=True)
        for check in chosen:
            if check["status"] != "unclear" and by_hand[check["id"]] != (check["status"] == "caught"):
                print(f"  DIFFERS: the tool says {check['status']} for {check['id']}", flush=True)

    result = {
        **{key: project[key] for key in ("framework", "repository", "commit")},
        "tool": found["tool"],
        "tests": found["tests"],
        "seconds": found["seconds"],
        "checks": [
            {key: check[key] for key in ("id", "line", "code", "status")}
            | {"tests": len(check["tests"]), "a_test_failed_by_hand": by_hand.get(check["id"])}
            for check in checks
        ],
    }
    path = HERE / "results" / f"{name}.json"
    path.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def results() -> dict[str, dict[str, Any]]:
    paths = {name: HERE / "results" / f"{name}.json" for name in PROJECTS}
    return {name: json.loads(path.read_text(encoding="utf-8")) for name, path in paths.items() if path.exists()}


def table() -> str:
    """The results as Markdown, for the README."""
    lines = [
        "| Project | Framework | Tests | Access checks | Caught | Missed | Never run | Unclear | Same answer by hand |",
        "| --- | --- | --: | --: | --: | --: | --: | --: | --: |",
    ]
    for name, result in results().items():
        checks = result["checks"]
        counts = Counter(c["status"] for c in checks)
        clear = [c for c in checks if c["a_test_failed_by_hand"] is not None and c["status"] != "unclear"]
        same = sum(c["a_test_failed_by_hand"] == (c["status"] == "caught") for c in clear)
        link = f"[{name}]({result['repository']}/tree/{result['commit']})"
        numbers = [result["tests"], len(checks), *(counts[s] for s in ("caught", "missed", "never run", "unclear"))]
        lines.append(f"| {link} | {result['framework']} | {' | '.join(map(str, numbers))} | {same} of {len(clear)} |")
    return "\n".join(lines)


def front_page() -> str:
    """The first page of the website: one line for each project."""
    from unguarded.page import STYLE

    rows = ""
    for name, result in results().items():
        gaps = sum(c["status"] in ("missed", "never run") for c in result["checks"])
        about = f"{result['framework']}, {result['tests']:,} tests"
        rows += (
            f'<article><span></span><div><h3><a href="{name}.html">{name}</a></h3><p>{gaps} of its '
            f"{len(result['checks'])} access checks can be deleted without a test failing. {about}.</p>"
            "</div></article>\n"
        )
    return f"""<!DOCTYPE html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>unguarded: delete an access check, and see whether the tests notice</title>
<style>{STYLE}</style>
<main>
<header><span>unguarded</span>
<a href="https://github.com/Shivam-kumar-jha/unguarded">Code and documentation</a></header>
<h1>Delete an access check. Would the tests notice?</h1>
<p>Is this person logged in? Is this record theirs? When a check like that gets lost, nothing breaks, and only a test
can tell. This tool finds the access checks in a Python web application, switches each one off by itself, and runs the
tests. These are its reports for some open-source projects.</p>
<p>They show gaps in tests, not vulnerabilities. Every check listed here is in place.</p>
<h2>Projects</h2>
{rows}</main>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    runnable = [name for name, project in PROJECTS.items() if "python" in project]
    parser.add_argument("names", nargs="*", metavar="NAME", help=", ".join(runnable))
    parser.add_argument("--work", type=Path, default=HERE / "projects", help="where the projects are downloaded to")
    parser.add_argument("--table", action="store_true", help="print the stored results as a table")
    options = parser.parse_args()
    if options.table:
        print(table())
    for name in options.names:
        evaluate(name, PROJECTS[name], options.work.resolve())
        (DOCS / "index.html").write_text(front_page(), encoding="utf-8")


if __name__ == "__main__":
    main()
