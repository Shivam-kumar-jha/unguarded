# unguarded

**Delete an access check. Would your tests notice?**

Web applications are full of small checks: is this person logged in, is this record theirs, are they an admin?
When one of them gets lost in a refactoring, nothing breaks. The application works perfectly for everyone,
including the people it should have kept out. Only a test can tell you.

OWASP lists this bug [first among the risks for APIs](https://api-security.owasp.org/editions/2023/en/0xa1-broken-object-level-authorization/).
Its advice is to write tests for your authorization, and not to ship changes that make them fail. `unguarded`
tells you whether you have those tests. It finds the access checks in a FastAPI, Flask or Django application,
switches each one off by itself, and runs your tests.

## See it in a minute

The notes API in [`examples/notes`](examples/notes/app.py) has 7 tests. They cover 100% of its lines and
branches. You need Python 3.11 or newer.

```console
git clone https://github.com/Shivam-kumar-jha/unguarded
cd unguarded
python3 -m venv .venv
source .venv/bin/activate
pip install . fastapi httpx
cd examples/notes
unguarded test app.py
```

<!-- demo: tests/test_readme.py compares this with what the command really prints -->
```text
6 access checks, 7 passing tests.

  missed     app.py:46  edit_note
             if note is None or note["owner_id"] != current_user["id"]
             1 test runs through this check. Without it, it still passes.

  missed     app.py:57  delete_all_notes
             Depends(require_admin)
             1 test runs through this check. Without it, it still passes.

6 access checks: 4 caught, 2 missed. (8 seconds)
```

Every line is tested, but nobody ever tried to edit a note that belongs to someone else.

## On your own project

Install it in the same environment as your application, and tell it where your code is:

```console
pip install git+https://github.com/Shivam-kumar-jha/unguarded
unguarded test app
```

Your tests have to run with pytest. Django needs [pytest-django](https://pytest-django.readthedocs.io).

| Command | What it does |
| --- | --- |
| `unguarded list app` | Shows every access check it recognises in the folder `app`. |
| `unguarded test app` | Switches each one off and runs your tests. |
| `unguarded test app -- tests/api -q` | The same, with your own arguments for pytest. |
| `unguarded test app --html report.html` | Also writes a page to read in the browser. `--json` and `--sarif` are for other programs. |
| `unguarded diff main app` | Shows the checks that were removed or changed since `main`. Reads the code, runs nothing. |
| `unguarded patch ID app` | Prints a diff that deletes one check, so that you can see for yourself. |

There are four answers. **Caught**: a test fails without the check. **Missed**: tests use this code, and they all
still pass without it. **Never run**: no test gets as far as the check. **Unclear**: no trustworthy answer, and it
says why.

A missed check is not a hole in your application. The check is there, and it works. But if somebody removed it by
mistake, no test would say so. The cure is one more test: make that request as someone who should be refused.

### In a pull request

```yaml
- run: unguarded diff origin/main app                # fails if an access check was removed or changed
- run: unguarded test app --known known-gaps.json    # fails if a new check comes without a test
```

Few projects start without gaps. `unguarded test app --save-known known-gaps.json` writes down today's, so that
only new ones fail the build.

### Settings

They go into `pyproject.toml`, and all of them are optional.

```toml
[tool.unguarded]
sources = ["app"]               # so that `unguarded test` is enough
pytest = ["tests/api"]          # default arguments for pytest
callers = ["shopper"]           # more parameter names that mean "whoever is making this request"
guards = ["paying_customers"]   # more decorators, mixins and dependencies that are access checks
```

A line with the comment `# unguarded: ignore` is left alone.

## How it works

1. **Find.** It reads the syntax tree of every file and looks for code that turns a request away because of who is
   asking: `if` statements that end in 401, 403, 404 or the login page, queries limited to the caller's data,
   decorators, mixins, FastAPI dependencies and Django REST permissions.
2. **Rewrite.** While your tests import the application, each check gets a switch. Your files are not changed.
3. **Watch.** The tests run once as they are, and once more to note which test reaches which check.
4. **Switch off.** For each check, a new process runs just the tests that reach it, without that check.
5. **Doubt.** When a test fails, the same tests run again with the check in place. A test that fails both times
   proves nothing, and it does not count.

```python
if note.owner_id != me.id:                      # what you wrote
if on("…") and note.owner_id != me.id:          # what runs
```

## Is it right?

I ran it on real projects, at the commits linked below. To confirm an answer, a
[script](evaluation/evaluate.py) deletes the check from the source file, runs the project's whole test suite with
plain pytest, and puts the file back. That shares neither the switches nor the choice of tests with the tool.

<!-- results: python evaluation/evaluate.py --table -->
<!-- end of results -->

The missed checks are gaps in tests, not vulnerabilities. Its own tests also compare thousands of
[random programs](tests/test_same_behaviour.py) in three versions: as written, with switches, and with a check
deleted from the text.

## What it cannot do

- **It cannot find a check that was never written.** It tells you whether the checks you have are tested.
- **It does not see every check.** Refusals in an `except` block, raw SQL, lists filtered in Python, and
  conditions that are built in a variable first are not recognised.
- **A shared check counts once.** If 30 routes use the same `get_current_user`, one test on one route is enough for
  "caught". It does not tell you that the other 29 are never tested.
- **A missed check can be redundant.** Sometimes a second check turns the same person away. The tests cannot tell
  you which of the two you need, and neither can this tool.
- **The application has to run inside the test process.** Tests that talk to a separate server see nothing change.
- **Some findings are not about access.** A 403 for a full quota looks the same as one for a stranger.

## Related work

Deleting something to see whether a test fails is called mutation testing.
[AutoMutSec](https://github.com/DovCaio/mutate_security_configs) does it for authorization in Java, with Spring
Security. For Python there are good general tools, such as [mutmut](https://github.com/boxed/mutmut) and
[cosmic-ray](https://github.com/sixty-north/cosmic-ray), which make small changes everywhere. Use them for the rest
of your code. For access checks they are less suited: mutmut 3.10, for example, leaves functions with a decorator
alone, and in FastAPI and Flask every route has one.

## Working on it

```console
pip install -e . --group dev
pytest -n auto
ruff check . && ruff format --check . && mypy
```

[MIT licence](LICENSE)
