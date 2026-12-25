import app as notes
import pytest
from fastapi.testclient import TestClient

client = TestClient(notes.app)
ANN, BEN, EVE = ({"token": f"{name}-token"} for name in ("ann", "ben", "eve"))


@pytest.fixture(autouse=True)
def fresh_notes(monkeypatch):
    copies = {number: dict(note) for number, note in notes.NOTES.items()}
    monkeypatch.setattr(notes, "NOTES", copies)


def test_you_have_to_log_in():
    assert client.get("/notes/1").status_code == 401


def test_read_your_own_note():
    assert client.get("/notes/1", headers=ANN).json()["text"] == "Ann's note"


def test_you_cannot_read_someone_elses_note():
    assert client.get("/notes/1", headers=BEN).status_code == 404


def test_edit_your_own_note():
    assert client.put("/notes/1?text=new", headers=ANN).json()["text"] == "new"


def test_edit_a_note_that_does_not_exist():
    assert client.put("/notes/99?text=new", headers=ANN).status_code == 404


def test_only_admins_see_the_users():
    assert client.get("/users", headers=ANN).status_code == 403
    assert client.get("/users", headers=EVE).json() == ["Ann", "Ben", "Eve"]


def test_an_admin_deletes_all_notes():
    assert client.delete("/notes", headers=EVE).status_code == 200
    assert notes.NOTES == {}
