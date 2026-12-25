# unguarded

[![tests](https://github.com/Shivam-kumar-jha/unguarded/actions/workflows/tests.yml/badge.svg)](https://github.com/Shivam-kumar-jha/unguarded/actions/workflows/tests.yml)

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
pip install . fastapi httpx2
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

The same answers can be written as a web page. This is the
[report for FastAPI's project template](https://shivam-kumar-jha.github.io/unguarded/full-stack-fastapi-template.html),
and there are [reports for other projects](https://shivam-kumar-jha.github.io/unguarded/) too.

<img src="docs/report.png" width="720" alt="A report that says: 9 of 18 access checks can be deleted and every test still passes. The first one, if not user.is_active, is struck out. 37 tests run through it, and without it they all still pass.">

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

A missed check is not a hole in your application. The check is there. But if somebody removed it by mistake, no test
would say so. The cure is one more test: make that request as someone who should be refused.

### In a pull request

```yaml
- uses: actions/checkout@v5
  with:
    fetch-depth: 0                                   # so that origin/main is there to compare with
# ... install your application and its tests ...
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

### Before you run it

It runs your own tests, again and again, each time with one access check missing. A test may then change or delete
something that the check would have protected. So use a throwaway database, as for any test run, and never real data.
The tool itself changes none of your files, opens no port and sends nothing anywhere.

## How it works

1. **Find.** It reads the syntax tree of every file and looks for code that turns a request away because of who is
   asking: `if` statements that end in 401, 403, 404 or the login page, queries limited to the caller's data,
   decorators, mixins, FastAPI dependencies and Django REST permissions.
2. **Rewrite.** While your tests import the application, each check gets a switch. Your files are not changed.
3. **Watch.** The tests run once as they are, and once more to note which test reaches which check.
4. **Switch off.** For each check, a new process runs just the tests that reach it, without that check.
5. **Doubt.** When a test fails, the same tests run again with the check in place. A test that fails both times
   proves nothing, and it does not count.

```mermaid
flowchart LR
    find[Find the checks] --> watch[Run the tests:<br>which one reaches<br>which check?]
    watch --> off[Switch one check off,<br>run the tests that reach it]
    off -- all pass --> missed([missed])
    off -- one fails --> control[Same tests again,<br>check switched on]
    control -- it passes now --> caught([caught])
    control -- it still fails --> drop[Leave that test out] --> off
```

```python
if note.owner_id != me.id:                      # what you wrote
if on("…") and note.owner_id != me.id:          # what runs
```

[DECISIONS.md](DECISIONS.md) says why it works this way, and which mistakes led there.

## Is it right?

**Does it judge the checks correctly?** I ran it on real projects, at the commits linked below. To confirm an
answer, a [script](evaluation/evaluate.py) deletes the check from the source file, runs the project's whole test
suite with plain pytest, and puts the file back. That shares neither the switches nor the choice of tests with the
tool.

<!-- results: python evaluation/evaluate.py --table -->
| Project | Framework | Tests | Access checks | Caught | Missed | Never run | Unclear | Same answer by hand |
| --- | --- | --: | --: | --: | --: | --: | --: | --: |
| [flask-tutorial](https://github.com/pallets/flask/tree/49943b5a94413a530761350f04e896f76e8d620e) | Flask | 24 | 5 | 5 | 0 | 0 | 0 | 5 of 5 |
| [microblog-api](https://github.com/miguelgrinberg/microblog-api/tree/e250d7115b47010ff0e7051d5868485fff4e32fb) | Flask | 44 | 30 | 14 | 16 | 0 | 0 | 30 of 30 |
| [full-stack-fastapi-template](https://github.com/fastapi/full-stack-fastapi-template/tree/7578e890e346fad139e34ce8900fd6b72ef7ccb1) | FastAPI | 58 | 18 | 9 | 5 | 4 | 0 | 18 of 18 |
| [healthchecks](https://github.com/healthchecks/healthchecks/tree/54c16e9243a4e43a695ca24b1d547f266aa7fe17) | Django | 1806 | 167 | 80 | 85 | 2 | 0 | 167 of 167 |
| [linkding](https://github.com/sissbruecker/linkding/tree/33a9c58f57225a81d820ebd47bae653264fcbc59) | Django REST | 1344 | 74 | 45 | 28 | 1 | 0 | 8 of 8 |
<!-- end of results -->

The missed checks are gaps in tests, not vulnerabilities. For linkding only a random sample was confirmed by hand,
because each deletion takes up to five minutes.

**Does it find the right things?** The rules were tuned on ten open-source projects. After that I picked four more
that they had never seen: Redash, Paperless-ngx, Open WebUI and Netflix's Dispatch. Nothing was changed because of
them. [`survey.py`](evaluation/survey.py) counts again.

<!-- survey: tests/test_readme.py compares this with evaluation/results/survey.json -->
| | Ten projects it was tuned on | Four it had never seen |
| --- | --: | --: |
| Findings | 1,123 | 1,061 |
| How many of them are about access, judged by reading | [96% of all](evaluation/not_about_access.txt) | [89% of a random 100](evaluation/unseen_sample.json) |
| Places in the code that answer 401 or 403 | 317 | 559 |
| How many of those the tool can switch off | 90% | 96% |
<!-- end of survey -->

**Is a switch the same as a deletion?** [Random programs](tests/test_same_behaviour.py) are run in three versions: as
written, with switches, and with a check deleted from the text. They have to agree on every outcome.

## What it cannot do

- **It cannot find a check that was never written.** It tells you whether the checks you have are tested.
- **It does not see every check.** Refusals in an `except` block, raw SQL, lists filtered in Python, and
  conditions that are built in a variable first are not recognised.
- **A shared check counts once.** If 30 routes read the user from the same `get_current_user`, one test on one route
  is enough for "caught". It does not tell you that the other 29 are never tested without a login.
- **A missed check can be redundant.** Sometimes a second check turns the same person away. The tests cannot tell
  you which of the two you need, and neither can this tool.
- **The application has to run inside the test process.** Tests that talk to a separate server see nothing change.
- **Some findings are not about access.** A 403 for a full quota, or for a feature that is turned off, looks the same
  as one for a stranger.

## Next

- Say for each route whether a shared check, such as `get_current_user`, is ever tested there.
- Switch off refusals in `except` blocks, such as an expired token.
- Recognise Django's `LoginRequiredMiddleware`.

## Related work

Deleting something to see whether a test fails is called mutation testing.
[AutoMutSec](https://github.com/DovCaio/mutate_security_configs) does it for authorization in Java, with Spring
Security. For Python there are good general tools, such as [mutmut](https://github.com/boxed/mutmut) and
[cosmic-ray](https://github.com/sixty-north/cosmic-ray), which make small changes everywhere. Use them for the rest
of your code. For access checks they are less suited: mutmut 3.10, for example, leaves functions with a decorator
alone, and in FastAPI and Flask every route has one.

## Working on it

```console
python -m pip install --upgrade pip
pip install -e . --group dev
pytest -n auto
ruff check . && ruff format --check . && mypy
```

[MIT licence](LICENSE)
