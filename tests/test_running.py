"""Situations where a hasty tool would give a wrong answer."""

import subprocess
import sys

import pytest

APP = """
    def page(user):
        if not user["admin"]:
            raise PermissionError
        return "secret"
"""
GOOD_TEST = """
    import app
    import pytest

    def test_admins_only():
        with pytest.raises(PermissionError):
            app.page({"admin": False})
"""
WEAK_TEST = """
    import app

    def test_page():
        assert app.page({"admin": True}) == "secret"
"""


def test_a_good_test_and_a_weak_one(folder):
    folder.write("app.py", APP)
    folder.write("test_app.py", WEAK_TEST)
    weak = folder.unguarded("test", "app.py")
    assert weak.code == 1
    assert "1 test runs through this check. Without it, it still passes." in weak.out
    folder.write("test_app.py", GOOD_TEST)
    good = folder.unguarded("test", "app.py")
    assert good.code == 0
    assert "1 access check: 1 caught." in good.out


def test_a_test_that_needs_another_test_first(folder):
    """On its own test_page fails with or without the check, so its failure proves nothing."""
    folder.write("app.py", APP)
    folder.write("test_app.py", """
        import app
        ready = []

        def test_prepare():
            ready.append(True)

        def test_page():
            assert ready
            assert app.page({"admin": True}) == "secret"
    """)  # fmt: skip
    assert folder.statuses("app.py") == {"page::check": "unclear"}


def test_a_dependent_test_next_to_a_good_one(folder):
    folder.write("app.py", APP)
    folder.write("test_app.py", """
        import app
        import pytest
        ready = []

        def test_prepare():
            ready.append(True)

        def test_page():
            assert ready
            assert app.page({"admin": True}) == "secret"

        def test_admins_only():
            with pytest.raises(PermissionError):
                app.page({"admin": False})
    """)  # fmt: skip
    assert folder.statuses("app.py") == {"page::check": "caught"}


def test_tests_that_already_fail_are_left_out(folder):
    folder.write("app.py", APP)
    folder.write("test_app.py", WEAK_TEST + "\n    def test_broken():\n        assert app.page({'admin': True}) == 1\n")
    done = folder.unguarded("test", "app.py")
    assert "Left out 1 test already failing before anything was changed." in done.out
    assert "1 missed" in done.out


def test_a_loop_that_only_the_check_ends(folder):
    folder.write("app.py", """
        def wait(user):
            while True:
                if not user["admin"]:
                    raise PermissionError
    """)  # fmt: skip
    folder.write("test_app.py", GOOD_TEST.replace("app.page", "app.wait"))
    done = folder.unguarded("test", "app.py", "--timeout", "2")
    assert "the tests did not finish in 2 seconds" in done.out
    assert "1 unclear" in done.out


def test_an_application_that_does_not_start_without_the_check(folder):
    folder.write("app.py", """
        def admin_only(view):
            def guarded(user):
                return view(user)
            guarded.protected = True
            return guarded

        @admin_only
        def page(user):
            return "secret"

        assert page.protected
    """)  # fmt: skip
    folder.write("test_app.py", WEAK_TEST)
    done = folder.unguarded("test", "app.py", "--all")
    assert "the application does not start without it" in done.out
    assert "1 caught" in done.out


def test_a_decorator_that_is_an_object(folder):
    """We can't see which tests arrive at this one, so all of them are run."""
    folder.write("app.py", """
        class admin_only:
            def __init__(self, view):
                self.view = view
            def __call__(self, user):
                assert user["admin"]
                return self.view(user)

        @admin_only
        def page(user):
            return "secret"
    """)  # fmt: skip
    folder.write("test_app.py", GOOD_TEST.replace("PermissionError", "AssertionError"))
    assert folder.statuses("app.py") == {"page::decorator": "caught"}
    folder.write("test_app.py", WEAK_TEST)
    assert folder.statuses("app.py") == {"page::decorator": "missed"}


def test_async_code(folder):
    folder.write("app.py", """
        from functools import wraps

        async def is_admin(user):
            return user["admin"]

        def admin_only(view):
            @wraps(view)
            async def guarded(user):
                if not await is_admin(user):
                    raise PermissionError
                return await view(user)
            return guarded

        @admin_only
        async def page(user):
            return "secret"
    """)  # fmt: skip
    folder.write("test_app.py", """
        import asyncio
        import app

        def test_page():
            assert asyncio.run(app.page({"admin": True})) == "secret"
    """)  # fmt: skip
    assert folder.statuses("app.py") == {"admin_only.guarded::check": "missed", "page::decorator": "missed"}


def test_an_application_in_another_process(folder):
    folder.write("app.py", APP)
    folder.write("test_app.py", """
        import subprocess, sys

        def test_page():
            code = "import app; print(app.page({'admin': True}))"
            assert subprocess.check_output([sys.executable, "-c", code], text=True) == "secret\\n"
    """)  # fmt: skip
    done = folder.unguarded("test", "app.py")
    assert done.code == 2
    assert "in another process" in done.err


def test_files_that_python_compiled_earlier_are_not_used(folder):
    folder.write("app.py", APP)
    folder.write("test_app.py", GOOD_TEST)
    plain = [sys.executable, "-m", "pytest", "-q"]
    assert subprocess.run(plain, cwd=folder.root, capture_output=True).returncode == 0
    assert list(folder.root.glob("__pycache__/app.*.pyc"))
    assert folder.statuses("app.py") == {"page::check": "caught"}


@pytest.mark.parametrize("options", ["-n 2", "--cov=app --cov-fail-under=100", "-x --strict-markers"])
def test_options_the_project_already_uses(folder, options):
    folder.write("pytest.ini", f"[pytest]\naddopts = {options}\n")
    folder.write("app.py", APP)
    folder.write("test_app.py", GOOD_TEST + WEAK_TEST)
    assert folder.statuses("app.py") == {"page::check": "caught"}


def test_tests_whose_names_change_from_run_to_run(folder):
    folder.write("app.py", APP)
    folder.write("test_app.py", """
        import uuid
        import app
        import pytest

        @pytest.mark.parametrize("name", [str(uuid.uuid4()), str(uuid.uuid4())])
        def test_admins_only(name):
            with pytest.raises(PermissionError):
                app.page({"admin": False, "name": name})
    """)  # fmt: skip
    done = folder.unguarded("test", "app.py", "--all")
    assert "Left out" not in done.out
    assert "Caught by test_app.py::test_admins_only[" in done.out


def test_parameters_from_a_set(folder):
    """Python orders a set of texts differently in every process. One run must test what the other did."""
    folder.write("app.py", APP)
    folder.write("test_app.py", """
        import app
        import pytest

        @pytest.mark.parametrize("role", {"admin", "guest", "nurse", "clerk", "owner", "buyer", "pilot"})
        def test_page(role):
            if role == "admin":
                assert app.page({"admin": True}) == "secret"
            elif role == "guest":
                with pytest.raises(PermissionError):
                    app.page({"admin": False})
    """)  # fmt: skip
    for _ in range(3):
        assert folder.statuses("app.py") == {"page::check": "caught"}


def test_one_test_picked_by_name(folder):
    folder.write("app.py", APP)
    folder.write("test_app.py", """
        import app
        import pytest

        @pytest.mark.parametrize("admin", [False, True])
        def test_page(admin):
            if admin:
                assert app.page({"admin": True}) == "secret"
            else:
                with pytest.raises(PermissionError):
                    app.page({"admin": False})
    """)  # fmt: skip
    assert folder.statuses("app.py", "--", "test_app.py::test_page[True]") == {"page::check": "missed"}
    assert folder.statuses("app.py", "--", "test_app.py::test_page[False]") == {"page::check": "caught"}


def test_tests_in_a_folder_with_arguments_and_settings(folder):
    folder.write("pyproject.toml", """
        [tool.unguarded]
        sources = ["src"]
        callers = ["shopper"]
        pytest = ["tests/fast"]
    """)  # fmt: skip
    folder.write("src/app.py", """
        def order(shopper, order):
            if order["buyer"] != shopper["id"]:
                raise LookupError(404)
            return order

        def refund(shopper, order):
            if order["buyer"] != shopper["id"]:
                raise NotFound
            return order
    """)  # fmt: skip
    folder.write("conftest.py", "import sys; sys.path.insert(0, 'src')")
    folder.write("tests/fast/test_app.py", """
        import app

        def test_refund():
            assert app.refund({"id": 1}, {"buyer": 1})
    """)  # fmt: skip
    folder.write("tests/slow/test_app_slowly.py", """
        import app
        import pytest

        def test_refund():
            with pytest.raises(NameError):
                app.refund({"id": 1}, {"buyer": 2})
    """)  # fmt: skip
    assert folder.statuses()["refund::check"] == "missed"
    assert folder.statuses("--", "tests")["refund::check"] == "caught"


def test_only_some_checks(folder):
    folder.write("app.py", APP + APP.replace("page", "other"))
    folder.write("test_app.py", GOOD_TEST)
    assert folder.statuses("app.py") == {"page::check": "caught", "other::check": "never run"}
    assert folder.statuses("app.py", "--only", "page") == {"page::check": "caught"}
    assert folder.statuses("app.py", "--only", "other") == {"other::check": "never run"}


def test_when_it_cannot_run(folder):
    assert "Say which folder" in folder.unguarded("test").err
    assert "There is no app here" in folder.unguarded("test", "app").err
    folder.write("app.py", "def page(): ...\n")
    folder.write("test_app.py", "def test_nothing(): assert False\n")
    assert "No access checks found" in folder.unguarded("test", "app.py").err
    folder.write("app.py", APP)
    done = folder.unguarded("test", "app.py")
    assert done.code == 2
    assert "assert False" in done.err
    assert "Your tests have to pass" in done.err


def test_a_file_that_python_cannot_read(folder):
    folder.write("app.py", APP)
    folder.write("broken.py", "def broken(:\n")
    done = folder.unguarded("list", ".")
    assert done.code == 0
    assert "1 access check (1 check)." in done.out
    assert "Skipped broken.py" in done.err
