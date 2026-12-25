"""Check the tool against a slower method that shares none of its machinery.

For every access check: delete it from the source file, run the project's whole test suite
with plain pytest, and put the file back. Then compare with what `unguarded` said.

    python evaluation/confirm.py SOURCE [pytest arguments]     (in the project's folder)
"""

import ast
import subprocess
import sys
import time
from pathlib import Path

from unguarded.patch import deleted
from unguarded.rewrite import Settings, find_checks
from unguarded.run import CAUGHT, MISSED, NEVER_RUN, Project

root = Path.cwd().resolve()
sources = [root / s for s in sys.argv[1].split(",")]
arguments = sys.argv[2:]


def suite_passes() -> bool:
    command = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *arguments]
    return subprocess.run(command, cwd=root, capture_output=True, timeout=1800).returncode == 0


checks = find_checks(sources, root).checks
assert suite_passes(), "the test suite has to pass before anything is changed"
verdicts = {v.check.id: v for v in Project(sources, root, Settings(), arguments).examine(checks).verdicts}
agree = 0
started = time.monotonic()
for check in checks:
    before, after = deleted(check, root)
    ast.parse(after)  # the edited file must still be valid Python
    file = root / check.file
    file.write_text(after)
    try:
        noticed = not suite_passes()
    finally:
        file.write_text(before)
    status = verdicts[check.id].status
    same = noticed == (status == CAUGHT) if status in (CAUGHT, MISSED, NEVER_RUN) else None
    agree += bool(same)
    by_hand = "a test fails" if noticed else "all pass"
    print(f"{'agree  ' if same else 'DIFFERS'}  tool: {status:9}  by hand: {by_hand:12}  {check.id}", flush=True)
print(f"\n{agree} of {len(checks)} agree ({time.monotonic() - started:.0f} s by hand)")
