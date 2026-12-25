# Decisions

What was decided, against what, and why. The mistakes are here too, because most decisions came from one.

| Decision | Instead of | Why |
| --- | --- | --- |
| Test the tests, not the running API | Sending requests as different users | Several tools do that already. It also needs somebody to write down who may do what. The tests of a project already know |
| Rewrite the code in memory, while it is imported | Changing files on disk and putting them back | A crash can never leave somebody's code without a login check |
| A new process for every check | Switching checks on and off inside one process | It is slower, but nothing is left over from the check before. Django and FastAPI build their routes only once, at import |
| Run only the tests that reach a check | Running all tests every time | Healthchecks has 1,806 tests and 167 checks. All tests every time would take about 45 minutes instead of 7 |
| Repeat every failure with the check in place | Believing the first failure | A test can fail because it needs another test that was left out. Then the failure says nothing about the check |
| "Unclear" is an answer | A guess | Being unsure and saying so is more useful than being wrong and not saying so |
| One process at a time, unless you ask for more | Using all processors | Two runs that share one PostgreSQL database disturb each other. That happened with the FastAPI template |
| pytest is the only dependency | Libraries for the command line and for colours | This has to be installed next to somebody else's application |

## Mistakes on the way

**A switched-off condition was still evaluated.** The first version called `refuse("…", note.owner_id != me.id)`. If
`note` was `None`, that crashed, while the code with the check really deleted did not. Now it is
`on("…") and note.owner_id != me.id`, and [random programs](tests/test_same_behaviour.py) check that a switch and a
deletion do the same.

**A tested check was reported as missed.** A test with `uuid4()` as its parameter has a new name in every run. The tool
looked for the old name, did not find it, and left the test out. Now a test is known by its place in the file.

**`diff` would have missed a lost login check.** If a pull request removed `@login_required` from one page and added it
to another, that looked like a check that had moved. Now a check has moved only if its old function is gone.

**The finder was tuned and measured on the same projects.** 96% of its findings there are about access. On four
projects that it had never seen, it is 89%. The second number is the honest one, and both are in the README.
