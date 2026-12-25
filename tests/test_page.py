"""The HTML report. It shows text from other people's code, so nothing in it may run."""

from html.parser import HTMLParser

import pytest

from unguarded.inventory import checks_in
from unguarded.page import to_html
from unguarded.run import Report, Verdict

CODE = """\
def page(user):
    if not user.is_admin:
        abort(403)
    if not note or note.owner != user.id:
        abort(404)
    if not user.name == "<script>alert(1)</script>":
        abort(403)
"""


class Tags(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.seen = []
        self.struck = ""
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.seen.append((tag, dict(attrs)))

    def handle_data(self, data):
        if self.seen and self.seen[-1][0] == "del" and not self.struck.endswith("|"):
            self.struck += data + "|"

    def handle_endtag(self, tag):
        if tag == "del":
            self.seen.append(("/del", {}))


@pytest.fixture
def pages(tmp_path):
    (tmp_path / "app.py").write_text(CODE)
    admin, owner, name = checks_in(CODE, "app.py")
    verdicts = [
        Verdict(admin, "caught", ["test_app.py::test_a"], caught_by="test_app.py::test_a"),
        Verdict(owner, "missed", [f"test_app.py::test[<img src=x onerror=alert(1)>{n}]" for n in range(60)]),
        Verdict(name, "never run", []),
    ]
    return lambda *kinds: to_html(Report([v for v in verdicts if v.status in kinds], 61), tmp_path, "<b>me & you</b>")


def test_nothing_from_the_project_becomes_markup(pages):
    page = pages("caught", "missed", "never run")
    tags = Tags(page)
    assert not {"script", "img", "link", "iframe"} & {tag for tag, _ in tags.seen}
    assert not [a for _, attrs in tags.seen for a in attrs if a.startswith("on") or a == "src"]
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "&lt;b&gt;me &amp; you&lt;/b&gt;" in page


def test_only_the_part_that_goes_is_struck_out(pages):
    assert Tags(pages("missed")).struck == "note.owner != user.id|"
    assert "if not note or <del>note.owner != user.id</del>" in pages("missed")
    assert "<del>" not in pages("caught")


def test_what_it_says(pages):
    assert "2 of 3 access checks can be deleted and every test still passes" in pages("caught", "missed", "never run")
    assert "1 access check, and a test fails for each one that is deleted" in pages("caught")
    assert "and 20 more" in pages("missed")
    assert "<b>Caught</b> by test_app.py::test_a" in pages("caught")
