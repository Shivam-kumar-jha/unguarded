"""Random programs, each run in three versions: as written, rewritten, and with a check deleted by hand.

With every switch on, the rewritten program has to do exactly what the original does. With one
switch off, it has to do exactly what the original does once that check is deleted from its
text. The deletion works on characters and the switch on the syntax tree, so the two share
only the decision about where the check is.
"""

import itertools
from textwrap import indent
from types import SimpleNamespace as Thing

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from unguarded import switch
from unguarded.rewrite import Rewriter
from unguarded.source import Settings, Source

# note() writes to a log, so an extra or missing evaluation is noticed too.
questions = st.sampled_from(
    "user.id != item.owner | user.id == item.owner | user.admin | not user.admin | user.is_active | user is None"
    " | item is None | not item | item.public | note(1) | (who := user).id == 1".split(" | ")
)
conditions = st.recursive(
    questions,
    lambda c: st.one_of(
        st.builds("({} {} {})".format, c, st.sampled_from(["and", "or"]), c),
        st.builds("not ({})".format, c),
    ),
    max_leaves=4,
)
refusals = st.sampled_from(
    ["raise HTTPException(status_code=403)", "abort(404)", "abort(400)", "return 'no', 403", "raise PermissionDenied"]
)
ordinary = st.sampled_from(["note(2)", "return 'early'", "item = None", "pass"])
queries = st.sampled_from(
    "rows.where(item.owner == user.id) | rows.where(item.public == True, user.id == item.owner, note(3))"
    " | rows.filter(pk=1, owner=user) | rows.filter(owner=user.id) | rows.get(note(4), owner=user)".split(" | ")
)


def _if(condition, body, rest=""):
    return f"if {condition}:\n{indent(body, '    ')}\n{rest}".rstrip()


def _nested(inner):
    """The given statements, and larger ones built from them."""
    blocks = st.lists(inner, min_size=1, max_size=3).map("\n".join)
    return st.one_of(
        inner,
        st.builds(_if, conditions, blocks),
        st.builds(lambda c, a, b: _if(c, a, f"else:\n{indent(b, '    ')}"), conditions, blocks, blocks),
        st.builds(lambda c, a, d, b: _if(c, a, "el" + _if(d, b)), conditions, blocks, conditions, refusals),
        st.builds(lambda b: f"for i in (1, 2):\n{indent(b, '    ')}", blocks),
    )


simple = st.one_of(refusals, ordinary, queries, st.builds(_if, conditions, refusals))
statements = _nested(_nested(simple))
programs = st.lists(statements, min_size=1, max_size=5).map(
    lambda lines: "def view(user, item):\n" + indent("\n".join(lines), "    ") + "\n    return 'page'\n"
)

USERS = [None, *(Thing(id=i, admin=a, is_active=b) for i, a, b in itertools.product([1, 2], [0, 1], [0, 1]))]
ITEMS = [None, *(Thing(owner=o, public=p) for o, p in itertools.product([1, 2], [0, 1]))]


def outcomes(program):
    """Everything the program does, for every kind of user and item."""
    code = compile(program, "app.py", "exec")
    results = []
    for user, item in itertools.product(USERS, ITEMS):
        log = []

        def note(number, log=log):
            log.append(number)
            return False

        def query(*args, log=log, **kwargs):
            log.append((args, kwargs))

        def abort(status):
            raise ValueError(status)

        class HTTPException(Exception):
            def __init__(self, status_code):
                super().__init__(status_code)

        names = dict(note=note, abort=abort, HTTPException=HTTPException, PermissionDenied=KeyError)
        names["rows"] = Thing(where=query, filter=query, get=query)
        exec(code, names)
        try:
            answer = names["view"](user, item)
        except Exception as problem:
            answer = type(problem).__name__, str(problem)
        results.append((answer, log))
    return results


@given(programs)
@settings(max_examples=300, deadline=None)
def test_nothing_changes_while_every_switch_is_on(text):
    rewriter = Rewriter(text, "app.py", Settings())
    tree = rewriter.rewrite()
    assume(rewriter.checks)
    switch.off = ""
    assert outcomes(tree) == outcomes(text)


@given(programs)
@settings(max_examples=300, deadline=None)
def test_switching_off_does_the_same_as_deleting(text):
    rewriter = Rewriter(text, "app.py", Settings())
    tree = rewriter.rewrite()
    assume(rewriter.checks)
    try:
        for check in rewriter.checks:
            switch.off = check.id
            assert outcomes(tree) == outcomes(Source(text).edited(check.edits)), check
    finally:
        switch.off = ""
