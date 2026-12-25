"""Whole projects in FastAPI, Flask, Django and Django REST.

The expected answers below were worked out by reading each project's tests. They are then
confirmed a second way, without the import hook or the switches: delete the check from the
file with `git apply`, run the project's tests with plain pytest, and see whether any fails.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from conftest import Folder

from unguarded.inventory import find_checks

HERE = Path(__file__).parent
CAUGHT, MISSED, NEVER_RUN = "caught", "missed", "never run"

PROJECTS = {
    "fastapi": (HERE.parent / "examples/notes", ["app.py"], {
        "get_current_user::check": CAUGHT,
        "require_admin::check": CAUGHT,
        "read_note::check": CAUGHT,
        "edit_note::check": MISSED,  # nobody tries to edit someone else's note
        "list_users::dependency": CAUGHT,
        "delete_all_notes::dependency": MISSED,  # only ever called as an admin
    }),
    "fastapi parameters": (HERE / "projects/fastapi_admin", ["admin.py"], {
        "get_current_user::check": CAUGHT,
        "get_current_user::check#2": CAUGHT,
        "get_admin::check": CAUGHT,
        "news::dependency": CAUGHT,
        "help_page::dependency": MISSED,  # no stranger asks for help
        "users::dependency": CAUGHT,
        "delete_users::dependency": MISSED,  # only ever called as an admin
        "logs::dependency": CAUGHT,
        "write::dependency": CAUGHT,
    }),
    "flask": (HERE / "projects/flask_shop", ["shop.py"], {
        "login_required.wrapped::check": CAUGHT,
        "owner_only.wrapped::check": CAUGHT,
        "orders::decorator": CAUGHT,
        "orders::filter": CAUGHT,
        "order::decorator": MISSED,  # never opened by a stranger
        "order::filter": MISSED,  # never opened by another shop
        "takings::decorator": MISSED,
        "takings::decorator#2": CAUGHT,
        "Settings::decorator": MISSED,  # only ever opened by an owner
        "Settings::decorator#2": MISSED,
    }),
    "django": (HERE / "projects/django_notes", ["notes", "settings.py"], {
        "IsOwner.has_object_permission::rule": CAUGHT,
        "Notes::permission": MISSED,  # IsAuthenticated: no stranger asks
        "Notes::permission#2": CAUGHT,  # IsOwner: Ben asks for Ann's note
        "Notes.total::permission": NEVER_RUN,  # urls.py replaces it
        "Reports.get_permissions::permission": NEVER_RUN,  # nobody posts
        "<module>::decorator": MISSED,  # about/ in urls.py
        "<module>::permission": None,  # one in urls.py and one in settings.py, see below
        "notes::decorator": CAUGHT,
        "notes::filter": CAUGHT,
        "note::decorator": MISSED,
        "note::filter": MISSED,  # Ben never asks for Ann's note here
        "numbers::decorator": CAUGHT,
        "Profile::mixin": MISSED,
        "Staff::mixin": MISSED,  # the second mixin turns strangers away as well
        "Staff::mixin#2": CAUGHT,
        "Staff.test_func::rule": CAUGHT,
        "Help::decorator": CAUGHT,
    }),
}  # fmt: skip


def copy(name: str, to: Path) -> Folder:
    shutil.copytree(PROJECTS[name][0], to, ignore=shutil.ignore_patterns("__pycache__", ".*"))
    return Folder(to.resolve())


@pytest.fixture(scope="module", params=PROJECTS)
def answered(request, tmp_path_factory):
    folder = copy(request.param, tmp_path_factory.mktemp("project") / request.param)
    done = folder.unguarded("test", *PROJECTS[request.param][1], "--json", "result.json", "--jobs", "2")
    assert done.code == 1, done.out + done.err  # each of them has gaps
    return request.param, folder.results("result.json")


def test_the_answers_are_right(answered):
    name, results = answered
    expected = PROJECTS[name][2]
    assert {check["id"].split("::", 1)[1] for check in results} == set(expected)
    for check in results:
        wanted = expected[check["id"].split("::", 1)[1]]
        if wanted is None:
            wanted = {"notes/urls.py": MISSED, "settings.py": CAUGHT}[check["file"]]
        assert check["status"] == wanted, check


def test_deleting_each_check_by_hand_gives_the_same_answer(answered, tmp_path):
    name, results = answered

    def a_test_fails_without(number: int, check: str) -> bool:
        folder = copy(name, tmp_path / str(number))
        folder.git("init", "-q")
        done = folder.unguarded("patch", check, *PROJECTS[name][1])
        folder.write("check.patch", done.out)
        folder.git("apply", "check.patch")
        again = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x"], cwd=folder.root, capture_output=True)
        assert again.returncode in (0, 1, 2), again.stdout.decode()
        return again.returncode != 0

    with ThreadPoolExecutor(4) as pool:
        by_hand = list(pool.map(a_test_fails_without, range(len(results)), [c["id"] for c in results]))
    assert {c["id"]: c["status"] == CAUGHT for c in results} == {
        c["id"]: noticed for c, noticed in zip(results, by_hand, strict=True)
    }


@pytest.mark.parametrize("name", PROJECTS)
def test_files_on_disk_are_left_alone(name, tmp_path):
    folder = copy(name, tmp_path / name)
    before = {p: p.read_bytes() for p in folder.root.rglob("*.py")}
    folder.unguarded("test", *PROJECTS[name][1], "--only", "::check")
    assert {p: p.read_bytes() for p in folder.root.rglob("*.py")} == before
    plain = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=folder.root, capture_output=True)
    assert plain.returncode == 0  # no cached file with a switch in it was left behind


def test_the_sample_projects_have_no_other_checks():
    for folder, sources, expected in PROJECTS.values():
        found = find_checks([folder / s for s in sources], folder.resolve())
        assert {c.id.split("::", 1)[1] for c in found.checks} == set(expected)
