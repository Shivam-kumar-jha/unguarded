"""`unguarded diff`: has a change taken an access check away?"""

import pytest

VIEWS = """
    @login_required
    def notes(request):
        return Note.objects.filter(owner=request.user)

    def edit(request, note):
        if note.owner != request.user:
            raise PermissionDenied
"""


@pytest.fixture
def repository(folder):
    folder.write("app/views.py", VIEWS)
    folder.git("init", "-q")
    folder.git("add", "app")
    folder.git("commit", "-qm", "first")
    return folder


def test_no_change(repository):
    repository.write("app/views.py", "\n    import os\n" + VIEWS)
    done = repository.unguarded("diff", "main", "app")
    assert (done.code, done.out) == (0, "Access checks since main: 0 removed, 0 changed, 0 moved, 0 added.\n")


def test_a_check_is_gone(repository):
    repository.write("app/views.py", VIEWS.replace("@login_required", ""))
    done = repository.unguarded("diff", "main", "app")
    assert done.code == 1
    assert "  removed  app/views.py  notes\n           @login_required\n" in done.out
    assert "1 removed, 0 changed, 0 moved, 0 added." in done.out


def test_the_same_check_on_a_new_page_does_not_make_up_for_it(repository):
    new_page = "\n    @login_required\n    def help(request): ...\n"
    repository.write("app/views.py", VIEWS.replace("@login_required", "") + new_page)
    done = repository.unguarded("diff", "main", "app")
    assert done.code == 1
    assert "1 removed, 0 changed, 0 moved, 1 added." in done.out


def test_a_weaker_condition(repository):
    repository.write("app/views.py", VIEWS.replace("note.owner != request.user", "not request.user.is_active"))
    done = repository.unguarded("diff", "main", "app")
    assert done.code == 1
    assert "was: if note.owner != request.user\n           now: if not request.user.is_active" in done.out


def test_code_that_moved_with_its_checks(repository):
    (repository.root / "app/views.py").unlink()
    repository.write("app/pages/notes.py", VIEWS.replace("def edit", "def change"))
    done = repository.unguarded("diff", "main", "app")
    assert done.code == 0
    assert "0 removed, 0 changed, 3 moved, 0 added." in done.out


def test_a_new_check(repository):
    repository.write("app/admin.py", "@admin_only\ndef page(): ...\n")
    done = repository.unguarded("diff", "main", "app")
    assert done.code == 0
    assert "  added    app/admin.py  page\n           @admin_only\n" in done.out


def test_in_a_folder_inside_the_repository(repository):
    repository.write("app/views.py", VIEWS.replace("@login_required", ""))
    repository.root /= "app"
    done = repository.unguarded("diff", "HEAD", ".")
    assert done.code == 1
    assert "removed  views.py  notes" in done.out


def test_a_file_that_can_no_longer_be_read_counts_as_a_loss(repository):
    repository.write("app/views.py", VIEWS + "\n    def broken(:")
    done = repository.unguarded("diff", "main", "app")
    assert done.code == 1
    assert "Skipped app/views.py" in done.err
    assert "3 removed" in done.out


def test_a_revision_that_does_not_exist(repository):
    done = repository.unguarded("diff", "nowhere", "app")
    assert done.code == 2
    assert "nowhere" in done.err
