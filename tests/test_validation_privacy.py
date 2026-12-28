import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", None)
    return TestClient(main.app)


@pytest.mark.parametrize(
    "route, body, field, reason",
    [
        ("bmi", {"weight_kg": 73.25, "note": "synthetic"}, "height_cm", "missing"),
        ("qsofa", {"resp_rate": "synthetic", "sbp": 120, "altered_mentation": False},
         "resp_rate", "float_parsing"),
        ("curb65", {"age": 9876}, "age", "less_than_equal"),
    ],
)
def test_field_errors_omit_submitted_values(client, route, body, field, reason):
    response = client.post(f"/api/{route}", json=body)
    assert response.status_code == 422
    errors = response.json()["detail"]
    assert any(e["loc"] == ["body", field] and e["type"] == reason for e in errors)
    assert all(set(e) == {"loc", "type", "msg"} for e in errors)
    for marker in ("synthetic", "73.25", "9876"):
        assert marker not in response.text


@pytest.mark.parametrize("body", ['{"synthetic":', '["synthetic"]', '{"weight_kg":1e999}'])
def test_invalid_bodies_return_serializable_errors(client, body):
    response = client.post("/api/bmi", content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert "synthetic" not in response.text
    assert all(set(e) == {"loc", "type", "msg"} for e in response.json()["detail"])
