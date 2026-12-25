"""Known gaps, and the files written for other programs."""

import json

import pytest

from unguarded.inventory import checks_in
from unguarded.report import to_sarif
from unguarded.run import Verdict

ONE_GAP = """
    def page(user):
        if not user["admin"]:
            raise PermissionError
        return "secret"
"""
SECOND_GAP = """
    def other(user):
        if not user["admin"]:
            raise PermissionError
        return "secret"
"""
WEAK_TESTS = """
    import app

    def test_pages():
        for page in vars(app).values():
            if callable(page) and page.__module__ == "app":
                assert page({"admin": True}) == "secret"
"""
GOOD_TEST = """
    def test_admins_only():
        import pytest
        with pytest.raises(PermissionError):
            app.page({"admin": False})
"""


@pytest.fixture
def known(folder):
    folder.write("app.py", ONE_GAP)
    folder.write("test_app.py", WEAK_TESTS)
    done = folder.unguarded("test", "app.py", "--save-known", "known.json")
    assert done.code == 0
    assert "Wrote 1 known gap to known.json." in done.out
    return folder


def test_a_known_gap_does_not_fail_the_run(known):
    known.write("app.py", "\n    import os\n" + ONE_GAP)  # other lines may move
    done = known.unguarded("test", "app.py", "--known", "known.json")
    assert done.code == 0
    assert "0 new since known.json." in done.out


def test_a_new_gap_does(known):
    known.write("app.py", ONE_GAP + SECOND_GAP)
    done = known.unguarded("test", "app.py", "--known", "known.json", "--sarif", "new.sarif")
    assert done.code == 1
    assert "1 new since known.json." in done.out
    assert "other" in done.out
    assert "  page\n" not in done.out
    [result] = json.loads((known.root / "new.sarif").read_text())["runs"][0]["results"]
    assert result["partialFingerprints"] == {"accessCheck/v1": "app.py::other::check"}


def test_a_gap_that_has_been_closed_is_mentioned(known):
    known.write("test_app.py", WEAK_TESTS + GOOD_TEST)
    done = known.unguarded("test", "app.py", "--known", "known.json")
    assert done.code == 0
    assert "1 known gap is closed" in done.out


def test_a_misspelled_list_is_an_error_and_not_an_empty_list(known):
    done = known.unguarded("test", "app.py", "--known", "konwn.json")
    assert done.code == 2
    assert "There is no konwn.json here" in done.err


def test_json(folder):
    folder.write("app.py", ONE_GAP + SECOND_GAP)
    folder.write("test_app.py", "    import app\n" + GOOD_TEST)
    folder.unguarded("test", "app.py", "--json", "result.json")
    result = json.loads((folder.root / "result.json").read_text())
    assert result["counts"] == {"caught": 1, "never run": 1}
    assert result["tests"] == 1
    page, other = result["checks"]
    assert page["status"] == "caught"
    assert page["caught_by"] == "test_app.py::test_admins_only"
    assert "DID NOT RAISE" in page["message"]
    assert (other["line"], other["code"]) == (7, 'if not user["admin"]')


def test_sarif():
    text = "def page(user):\n  if not user.is_admin:\n    abort(403)\n  if not user.is_staff:\n    abort(403)\n"
    first, second = checks_in(text, "app/views.py")
    verdicts = [Verdict(first, "missed", ["t"]), Verdict(second, "never run", []), Verdict(second, "caught", [])]
    [run] = to_sarif(verdicts)["runs"]
    rules = {rule["id"] for rule in run["tool"]["driver"]["rules"]}
    assert [r["ruleId"] for r in run["results"]] == ["missed-access-check", "untested-access-check"]
    assert {r["ruleId"] for r in run["results"]} == rules
    place = run["results"][1]["locations"][0]["physicalLocation"]
    assert place == {"artifactLocation": {"uri": "app/views.py"}, "region": {"startLine": 4}}
