"""Missing or unusable inputs must raise, never score as "normal"."""

import json

import pytest
from fastapi.testclient import TestClient

from app import main, scores
from app.inputs import InvalidInputError

# Synthetic, all-normal inputs: any value silently ignored would score 0.
VALID = {
    "curb65": dict(confusion=False, urea_mmol_l=5, resp_rate=16, sbp=120, dbp=80, age=40),
    "qsofa": dict(resp_rate=16, altered_mentation=False, sbp=120),
    "bmi": dict(weight_kg=70, height_cm=170),
}
FIELDS = [(name, field) for name, kwargs in VALID.items() for field in kwargs]


@pytest.mark.parametrize("bad", [None, float("nan"), float("inf"), float("-inf"), -1, -999, "", "16"])
@pytest.mark.parametrize("name,field", FIELDS)
def test_unusable_value_raises_and_names_the_field(name, field, bad):
    with pytest.raises(InvalidInputError) as err:
        getattr(scores, name)(**{**VALID[name], field: bad})
    assert err.value.field == field


@pytest.mark.parametrize("name,field", [f for f in FIELDS if f[1] not in ("confusion", "altered_mentation")])
def test_boolean_is_not_a_measurement(name, field):
    with pytest.raises(InvalidInputError):
        getattr(scores, name)(**{**VALID[name], field: True})


@pytest.mark.parametrize("field", ["weight_kg", "height_cm"])
def test_bmi_rejects_zero(field):
    with pytest.raises(InvalidInputError):
        scores.bmi(**{**VALID["bmi"], field: 0})


def test_message_says_whether_zero_is_allowed():
    with pytest.raises(InvalidInputError, match="weight_kg: must be greater than zero"):
        scores.bmi(weight_kg=0, height_cm=170)
    with pytest.raises(InvalidInputError, match="sbp: must be zero or more"):
        scores.qsofa(resp_rate=16, altered_mentation=False, sbp=-1)


def test_zero_is_a_real_measurement_for_vital_signs():
    assert scores.qsofa(resp_rate=0, altered_mentation=True, sbp=0)["score"] == 2


def test_integer_flags_are_normalised_to_bool():
    assert scores.qsofa(16, 1, 120)["criteria"]["altered_mentation"] is True
    with pytest.raises(InvalidInputError):
        scores.qsofa(16, 2, 120)  # would otherwise count as two points


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "null"])
@pytest.mark.parametrize("name,field", FIELDS)
def test_api_rejects_missing_values(monkeypatch, name, field, bad):
    monkeypatch.setattr(main, "API_KEY", None)
    client = TestClient(main.app, raise_server_exceptions=False)
    body = json.dumps({**VALID[name], field: "@"}).replace('"@"', bad)
    r = client.post(f"/api/{name}", content=body, headers={"content-type": "application/json"})
    assert r.status_code == 422, r.text


def test_validation_error_does_not_echo_submitted_values(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", None)
    r = TestClient(main.app).post("/api/bmi", json={"weight_kg": -98765, "height_cm": 170})
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", "weight_kg"]
    assert "98765" not in r.text


# --- blood pressure pairs ------------------------------------------------------


@pytest.mark.parametrize("sbp, dbp", [(70, 120), (80, 120), (80, 80), (80, 80.1)])
def test_systolic_not_above_diastolic_is_refused_naming_both(monkeypatch, sbp, dbp):
    body = {**VALID["curb65"], "sbp": sbp, "dbp": dbp}
    with pytest.raises(InvalidInputError, match="sbp: must be higher than dbp") as err:
        scores.curb65(**body)
    assert err.value.field == "sbp"
    monkeypatch.setattr(main, "API_KEY", None)
    r = TestClient(main.app).post("/api/curb65", json=body)
    assert r.status_code == 422
    assert r.json() == {"detail": str(err.value)}
    assert str(sbp) not in r.text and str(dbp) not in r.text  # submitted values are not repeated


@pytest.mark.parametrize("sbp, dbp, low", [(80.1, 80, True), (91, 90, False), (300, 10, True)])
def test_a_narrow_or_wide_pulse_pressure_is_still_scored(sbp, dbp, low):
    out = scores.curb65(**{**VALID["curb65"], "sbp": sbp, "dbp": dbp})
    assert out["criteria"]["low_blood_pressure"] is low
