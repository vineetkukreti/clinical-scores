"""Raw JSON is essential here because a Python dict cannot hold repeated keys."""

import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", None)
    return TestClient(main.app)


@pytest.mark.parametrize(
    "route, body",
    [
        ("qsofa", '{"resp_rate":22,"altered_mentation":false,"sbp":99,"sbp":120}'),
        ("qsofa", '{"resp_rate":22,"altered_mentation":false,"sbp":120,"sbp":99}'),
        ("curb65", '{"confusion":false,"urea_mmol_l":5,"resp_rate":18,'
                   '"sbp":120,"dbp":80,"age":64,"age":65}'),
        ("bmi", r'{"weight_kg":70,"weight_\u006bg":90,"height_cm":170}'),
        ("bmi", '{"weight_kg":70,"height_cm":170,"height_cm":170}'),
    ],
)
def test_repeated_field_refused(client, route, body):
    response = client.post(
        f"/api/{route}", content=body, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422
    assert response.json() == {"detail": "Duplicate JSON field names are not allowed"}


def test_auth_precedes_duplicate_check(client, monkeypatch):
    monkeypatch.setattr(main, "API_KEY", "synthetic")
    response = client.post(
        "/api/bmi",
        content='{"weight_kg":70,"weight_kg":90,"height_cm":170}',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 401


def test_unique_escaped_field_accepted(client):
    response = client.post(
        "/api/bmi",
        content=r'{"weight_\u006bg":70,"height_cm":170}',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 200
    assert response.json()["bmi"] == 24.2
