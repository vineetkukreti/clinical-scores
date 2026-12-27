"""A field the API does not know must be refused by name, never silently ignored."""

import pytest
from fastapi.testclient import TestClient

from app import main

VALID = {
    "curb65": {"confusion": False, "urea_mmol_l": 5, "resp_rate": 18, "sbp": 120, "dbp": 80, "age": 40},
    "qsofa": {"resp_rate": 18, "altered_mentation": False, "sbp": 120},
    "bmi": {"weight_kg": 70, "height_cm": 170},
}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", None)
    return TestClient(main.app)


def refused_fields(response):
    assert response.status_code == 422, response.text
    return [e["loc"] for e in response.json()["detail"] if e["type"] == "extra_forbidden"]


def score_paths():
    return sorted(r.path for r in main.app.routes if r.path.startswith("/api/") and "POST" in r.methods)


def test_route_discovery_finds_the_known_scores():
    # Guards the test below: an empty list would make it pass without checking anything.
    assert {f"/api/{name}" for name in VALID} <= set(score_paths())


@pytest.mark.parametrize("path", score_paths())
def test_every_score_route_refuses_unknown_fields(client, path):
    """Covers routes added later. If this fails, make the request model inherit from ScoreIn."""
    assert refused_fields(client.post(path, json={"not_a_field": 1})) == [["body", "not_a_field"]]


@pytest.mark.parametrize("name", VALID)
def test_valid_requests_are_still_scored(client, name):
    assert client.post(f"/api/{name}", json=VALID[name]).status_code == 200


@pytest.mark.parametrize("name, field", [(name, field) for name in VALID for field in VALID[name]])
def test_misspelt_copy_of_each_field_is_refused(client, name, field):
    """The correct field is present too, so only the unknown-field rule can refuse the request."""
    typo = field[:-1]
    body = {**VALID[name], typo: VALID[name][field]}
    assert refused_fields(client.post(f"/api/{name}", json=body)) == [["body", typo]]


@pytest.mark.parametrize(
    "name, extra",
    [
        ("bmi", {"units": "imperial"}),  # weight and height would be read as kg and cm
        ("curb65", {"urea_unit": "mg/dL"}),  # urea would be read as mmol/L
        ("qsofa", {"gcs": 8}),  # contradicts altered_mentation: false
    ],
)
def test_extra_information_that_would_change_the_reading_is_refused(client, name, extra):
    (field,) = extra
    response = client.post(f"/api/{name}", json={**VALID[name], **extra})
    assert refused_fields(response) == [["body", field]]
    assert "score" not in response.json() and "bmi" not in response.json()
