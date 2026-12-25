from admin import app
from fastapi.testclient import TestClient

client = TestClient(app)
ANN, EVE = {"token": "ann"}, {"token": "eve"}


def test_me():
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers=ANN).json() == "ann"


def test_news():
    assert client.get("/news").status_code == 401


def test_help():
    assert client.get("/help?topic=notes", headers=ANN).json() == "notes"


def test_users():
    assert client.get("/users", headers=ANN).status_code == 403
    assert client.get("/users", headers=EVE).json() == 10


def test_delete_users():
    assert client.delete("/users?limit=3", headers=EVE).json() == 3


def test_logs():
    assert client.get("/logs", headers=ANN).status_code == 403


def test_write():
    assert client.post("/news", headers=ANN).status_code == 403
    assert client.post("/news", headers=EVE).json() == "written"
