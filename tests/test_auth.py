import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def protected_client(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", "test-key")
    with TestClient(main.app) as client:
        yield client


@pytest.mark.parametrize("score", ["curb65", "qsofa", "bmi"])
@pytest.mark.parametrize("key", [None, "incorrect"])
def test_auth_precedes_json_parsing(protected_client, score, key):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["X-API-Key"] = key
    response = protected_client.post(f"/api/{score}", headers=headers, content=b"{")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid or missing X-API-Key"}


def test_authenticated_request_still_validates_json(protected_client):
    response = protected_client.post(
        "/api/bmi",
        headers={"Content-Type": "application/json", "X-API-Key": "test-key"},
        content=b"{",
    )
    assert response.status_code == 422


@pytest.mark.parametrize("keys", [[b"test-key", b"wrong"], [b"wrong", b"test-key"], [b"\xff"]])
def test_ambiguous_or_non_ascii_key_is_unauthorized(protected_client, keys):
    response = protected_client.post(
        "/api/bmi",
        headers=[(b"X-API-Key", key) for key in keys],
        json={"weight_kg": 70, "height_cm": 170},
    )
    assert response.status_code == 401
