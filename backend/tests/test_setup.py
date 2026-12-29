"""First-run setup: a one-time code from the log sets the password; the guide keeps its state."""

import os

import pytest
from fastapi.testclient import TestClient

from app.core import overrides, setup
from app.core.config import get_settings
from app.main import app


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("API_TOKEN", "")
    get_settings.cache_clear()
    setup._tries = 0
    yield TestClient(app)
    overrides.update({k: None for k in overrides.load()})
    get_settings.cache_clear()


def test_new_install_gets_a_code_and_trades_it_for_a_password(client, capsys):
    setup.on_start()
    code = setup.current_code()
    assert code and code in capsys.readouterr().err
    assert oct(os.stat(setup._code_path()).st_mode)[-3:] == "600"
    assert client.get("/health").json()["setup"] == {"show": True, "needs_password": True, "locked": False}

    assert client.post("/api/setup/claim", json={"code": "WRONG-CODE1", "password": "a-long-password"}).status_code == 403
    assert client.post("/api/setup/claim", json={"code": code, "password": "short"}).status_code == 422
    # Lower case and without the dash works too: it's read off a terminal.
    r = client.post("/api/setup/claim", json={"code": code.replace("-", "").lower(), "password": "a-long-password"})
    assert r.status_code == 200
    assert get_settings().api_token == "a-long-password"
    assert setup.current_code() is None
    assert client.get("/health").json()["setup"] == {"show": True, "needs_password": False, "locked": False}

    # Now everything needs the password, and the code can't be used again.
    assert client.get("/api/setup").status_code == 401
    assert client.post("/api/setup/claim", json={"code": code, "password": "another-password"}).status_code == 409
    assert client.get("/api/setup", headers={"Authorization": "Bearer a-long-password"}).status_code == 200


def test_too_many_wrong_codes_make_a_new_one(client):
    setup.on_start()
    first = setup.current_code()
    for _ in range(setup.MAX_TRIES):
        r = client.post("/api/setup/claim", json={"code": "AAAAA-AAAAA", "password": "a-long-password"})
        assert r.status_code == 403
    assert setup.current_code() != first
    assert client.post("/api/setup/claim", json={"code": first, "password": "a-long-password"}).status_code == 403


def test_steps_finish_and_reopen(client, monkeypatch):
    monkeypatch.setenv("API_TOKEN", "test-token")
    get_settings.cache_clear()
    auth = {"Authorization": "Bearer test-token"}
    # Set up by hand in .env: the guide doesn't open by itself.
    assert setup.show() is False
    g = client.get("/api/setup", headers=auth).json()
    assert g["finished"] is False and all("loaded" in p and "guide" in p for p in g["plugins"])

    client.put("/api/setup/step", headers=auth, json={"id": "basics", "state": "done"})
    client.put("/api/setup/step", headers=auth, json={"id": "brain", "state": "skipped"})
    assert setup.state()["steps"] == {"basics": "done", "brain": "skipped"}
    assert setup.show() is True  # started and not finished
    assert client.put("/api/setup/step", headers=auth, json={"id": "x", "state": "maybe"}).status_code == 422

    client.post("/api/setup/finish", headers=auth, json={"finished": True})
    assert setup.show() is False
    client.post("/api/setup/finish", headers=auth, json={"finished": False})
    assert setup.show() is True and setup.state()["steps"]["basics"] == "done"


def test_closing_without_a_password(client):
    setup.on_start()
    assert client.post("/api/setup/dismiss").status_code == 200
    assert setup.show() is False


def test_a_password_in_env_removes_the_code(client, monkeypatch):
    setup.on_start()
    assert setup.current_code()
    monkeypatch.setenv("API_TOKEN", "from-env-token")
    get_settings.cache_clear()
    setup.on_start()
    assert setup.current_code() is None


def test_reset_removes_the_password_set_here(client):
    setup.on_start()
    client.post("/api/setup/claim", json={"code": setup.current_code(), "password": "a-long-password"})
    out = setup.reset()
    assert "Password removed" in out and setup.current_code() in out
    assert "API_TOKEN" not in overrides.load()
