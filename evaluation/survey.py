"""How good is the finder? Reads real projects, and runs nothing.

    python evaluation/survey.py        (needs git and Python 3.14, because some of them do)

The rules were tuned on ten projects. Four others were chosen afterwards, and nothing was changed
because of them. For both groups there are two questions:

* How much of what it finds is something else? All findings were looked at, the doubtful ones
  in their context. Those that are not about who is asking are in not_about_access.txt.
  Of the four unseen projects a random sample of 100 was read. It is in unseen_sample.json.
* How much does it overlook? This looks for every place that answers 401 or 403, and asks
  whether the finder has a check that explains it. (Overlooked queries are not counted.)
"""

from __future__ import annotations

import argparse
import ast
import json
from collections import Counter
from pathlib import Path

from evaluate import HERE, PROJECTS, download

from unguarded.inventory import find_checks, python_files
from unguarded.refusals import DENIED, refusal


def refusals(tree: ast.Module, lines: set[int]) -> Counter[str]:
    """Count the statements that answer 401 or 403, by what leads to them."""
    counts: Counter[str] = Counter()

    def found(node: ast.AST | None) -> bool:
        return isinstance(node, ast.If) and any(node.lineno <= n <= (node.test.end_lineno or 0) for n in lines)

    def walk(node: ast.AST, explained: bool, in_except: bool) -> None:
        for name in ("body", "orelse", "finalbody", "handlers", "cases"):
            block = getattr(node, name, None)
            for i, stmt in enumerate(block if isinstance(block, list) else []):
                here = explained or found(node) or (i > 0 and found(block[i - 1]))
                handler = in_except or isinstance(stmt, ast.ExceptHandler)
                if isinstance(stmt, ast.Raise | ast.Expr | ast.Return) and refusal([stmt]) == DENIED:
                    counts["explained" if here else "in except" if handler else "unexplained"] += 1
                walk(stmt, here if not isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef) else False, handler)

    walk(tree, False, False)
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work", type=Path, default=HERE / "projects", help="where the projects are downloaded to")
    work = parser.parse_args().work.resolve()
    listed = (HERE / "not_about_access.txt").read_text(encoding="utf-8").splitlines()
    others = {line.strip() for line in listed if line.startswith("    ")}
    sample = json.loads((HERE / "unseen_sample.json").read_text(encoding="utf-8"))
    result: dict[str, dict[str, int]] = {}
    unseen: Counter[str] = Counter()
    total: Counter[str] = Counter()
    for name, project in PROJECTS.items():
        download(project, work / name / "code")
        root = (work / name / "code" / project.get("folder", ".")).resolve()
        sources = [root / source for source in project["sources"]]
        found = find_checks(sources, root)
        assert not found.unreadable, found.unreadable
        ids = {f"{name} {check.id}" for check in found.checks}
        answers: Counter[str] = Counter()
        for file, path in python_files(sources, root):
            lines = {check.line for check in found.checks if check.file == path and check.kind == "check"}
            answers += refusals(ast.parse(file.read_bytes()), lines)
        result[name] = {"found": len(ids), "refusals": answers.total(), **answers}
        if project.get("unseen"):
            read = [row for row in sample if f"{name} {row['id']}" in ids]
            result[name] |= {"read": len(read), "something else": sum(not row["about access"] for row in read)}
            unseen.update(result[name])
        else:
            result[name]["something else"] = len(ids & others)
            total.update(result[name])
            others -= ids
    assert not others, f"listed, but not found: {others}"
    assert unseen["read"] == len(sample), "some of the sample was not found"
    result |= {"total": dict(total), "total of the unseen": dict(unseen)}
    for name, row in result.items():
        print(f"{name:28} {', '.join(f'{number} {what}' for what, number in row.items())}")
    (HERE / "results" / "survey.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
