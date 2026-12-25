import pytest
from shop import app

TEA, SOAP = {"token": "tea"}, {"token": "soap"}


@pytest.fixture
def client():
    return app.test_client()


def test_strangers_are_sent_to_log_in(client):
    assert client.get("/orders").status_code == 302


def test_orders(client):
    assert client.get("/orders", headers=TEA).json == ["tea"]


def test_one_order(client):
    assert client.get("/orders/1", headers=TEA).json == {"item": "tea"}


def test_takings_are_for_the_owner(client):
    assert client.get("/takings", headers=TEA).json == {"total": 10}
    assert client.get("/takings", headers=SOAP).status_code == 403


def test_settings(client):
    assert client.get("/settings", headers=TEA).json == {"currency": "EUR"}
