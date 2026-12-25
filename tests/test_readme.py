"""The README shows real output and real numbers. These tests keep it that way."""

import json
import re
import subprocess
import sys
from pathlib import Path

from conftest import Folder

ROOT = Path(__file__).parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")


def without_time(text):
    return re.sub(r"\(\d+ seconds\)", "", text).strip()


def test_the_demo_prints_what_the_readme_says():
    [shown] = re.findall(r"<!-- demo:.*?-->\n```text\n(.*?)```", README, re.DOTALL)
    done = Folder(ROOT / "examples/notes").unguarded("test", "app.py")
    assert without_time(done.out) == without_time(shown)


def test_the_demo_has_full_coverage():
    options = ["--cov=app", "--cov-branch", "--cov-fail-under=100", "-p", "no:cacheprovider"]
    done = subprocess.run([sys.executable, "-m", "pytest", *options], cwd=ROOT / "examples/notes", capture_output=True)
    (ROOT / "examples/notes/.coverage").unlink(missing_ok=True)
    assert done.returncode == 0, done.stdout.decode()
    assert b"7 passed" in done.stdout


def test_the_table_shows_the_stored_results():
    [shown] = re.findall(r"--table -->\n(.*?)<!-- end of results -->", README, re.DOTALL)
    script = [sys.executable, "evaluation/evaluate.py", "--table"]
    done = subprocess.run(script, cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    assert shown.strip() == done.stdout.strip()


def test_the_survey_numbers():
    total = json.loads((ROOT / "evaluation/results/survey.json").read_text(encoding="utf-8"))["total"]
    [text] = re.findall(r"Does it find the right things\?(.*?)tuned on these ten", README, re.DOTALL)
    shown = [int(n.replace(",", "")) for n in re.findall(r"\b\d[\d,]*\b", text) if n not in ("401", "403")]
    names = ("found", "something else", "refusals", "explained", "in except")
    assert shown == [total[name] for name in names]


def test_every_command_in_the_readme_exists():
    options = set(re.findall(r"(?<=[ `])--[a-z][a-z-]*(?=[ `])", README.split("## How it works")[0]))
    options |= {"--save-known"}
    offered = Folder(ROOT).unguarded("test", "--help").out
    assert {o for o in options if o not in offered} == set()
