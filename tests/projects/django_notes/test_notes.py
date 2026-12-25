import pytest
from django.contrib.auth.models import User
from notes.models import Note

pytestmark = pytest.mark.django_db


@pytest.fixture
def ann(client):
    return User.objects.create_user("ann", password="ann")


@pytest.fixture
def ben(client):
    return User.objects.create_user("ben", password="ben")


@pytest.fixture
def staff(client):
    return User.objects.create_user("eve", password="eve", is_staff=True)


def test_notes(client, ann, ben):
    Note.objects.create(owner=ann, text="mine")
    Note.objects.create(owner=ben, text="not mine")
    assert client.get("/notes/").status_code == 302
    client.force_login(ann)
    assert client.get("/notes/").json() == {"notes": ["mine"]}


def test_note(client, ann):
    note = Note.objects.create(owner=ann, text="mine")
    client.force_login(ann)
    assert client.get(f"/notes/{note.pk}/").json() == {"note": "mine"}


def test_numbers(client, ann, staff):
    client.force_login(ann)
    assert client.get("/numbers/").status_code == 302
    client.force_login(staff)
    assert client.get("/numbers/").json() == {"notes": 0}


def test_profile(client, ann):
    client.force_login(ann)
    assert client.get("/profile/").json() == {"name": "ann"}


def test_staff(client, ann, staff):
    client.force_login(ann)
    assert client.get("/staff/").status_code == 403
    client.force_login(staff)
    assert client.get("/staff/").json() == {"page": "staff"}


def test_help(client, ann):
    assert client.get("/help/").status_code == 302


def test_about(client, ann):
    client.force_login(ann)
    assert client.get("/about/").json() == {"page": "about"}


def test_api_note(client, ann, ben):
    note = Note.objects.create(owner=ann, text="mine")
    client.force_login(ben)
    assert client.get(f"/api/notes/{note.pk}/").status_code == 403
    client.force_login(ann)
    assert client.get(f"/api/notes/{note.pk}/").json() == {"text": "mine"}


def test_api_total(client, staff):
    client.force_login(staff)
    assert client.get("/api/total/").json() == {"total": 0}


def test_ping(client):
    assert client.get("/api/ping/").status_code == 403


def test_reports(client):
    assert client.get("/api/reports/").json() == {"reports": 0}
