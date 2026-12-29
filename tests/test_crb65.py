"""CRB-65 reference vectors. All inputs are synthetic.

Criteria and bands: NICE quality standard QS110, statement 1
https://www.nice.org.uk/guidance/QS110/chapter/quality-statement-1-mortality-risk-assessment
"""

import pytest
from fastapi.testclient import TestClient

from app import main, scores

NORMAL = {"confusion": False, "resp_rate": 18, "sbp": 120, "dbp": 80, "age": 40}

# confusion, resp_rate, sbp, dbp, age -> score, tier. Every combination of the four
# items, written out by hand so the expected values do not come from the code.
VECTORS = [
    (False, 18, 120, 80, 40, 0, "low"),
    (False, 18, 120, 80, 70, 1, "intermediate"),
    (False, 18, 85, 70, 40, 1, "intermediate"),
    (False, 18, 85, 70, 70, 2, "intermediate"),
    (False, 32, 120, 80, 40, 1, "intermediate"),
    (False, 32, 120, 80, 70, 2, "intermediate"),
    (False, 32, 85, 70, 40, 2, "intermediate"),
    (False, 32, 85, 70, 70, 3, "high"),
    (True, 18, 120, 80, 40, 1, "intermediate"),
    (True, 18, 120, 80, 70, 2, "intermediate"),
    (True, 18, 85, 70, 40, 2, "intermediate"),
    (True, 18, 85, 70, 70, 3, "high"),
    (True, 32, 120, 80, 40, 2, "intermediate"),
    (True, 32, 120, 80, 70, 3, "high"),
    (True, 32, 85, 70, 40, 3, "high"),
    (True, 32, 85, 70, 70, 4, "high"),
]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", None)
    return TestClient(main.app)


@pytest.mark.parametrize("confusion, rr, sbp, dbp, age, score, tier", VECTORS)
def test_every_combination(confusion, rr, sbp, dbp, age, score, tier):
    result = scores.crb65(confusion, rr, sbp, dbp, age)
    assert (result["score"], result["tier"]) == (score, tier)
    assert result["max_score"] == 4


@pytest.mark.parametrize("field, value, criterion, met", [
    ("resp_rate", 29, "resp_rate_30_or_more", False),
    ("resp_rate", 30, "resp_rate_30_or_more", True),
    ("resp_rate", 31, "resp_rate_30_or_more", True),
    ("sbp", 89, "low_blood_pressure", True),
    ("sbp", 90, "low_blood_pressure", False),
    ("sbp", 91, "low_blood_pressure", False),
    ("dbp", 59, "low_blood_pressure", True),
    ("dbp", 60, "low_blood_pressure", True),
    ("dbp", 61, "low_blood_pressure", False),
    ("age", 64, "age_65_or_more", False),
    ("age", 65, "age_65_or_more", True),
    ("age", 66, "age_65_or_more", True),
])
def test_cut_offs(field, value, criterion, met):
    result = scores.crb65(**{**NORMAL, field: value})
    assert result["criteria"][criterion] is met
    assert result["score"] == int(met)


def test_low_systolic_and_diastolic_together_score_one_point():
    assert scores.crb65(**{**NORMAL, "sbp": 85, "dbp": 50})["score"] == 1


@pytest.mark.parametrize("age, rr, confusion, sbp, band", [
    (40, 18, False, 120, "under 1%"),
    (70, 18, False, 120, "1% to 10%"),
    (70, 32, False, 120, "1% to 10%"),
    (70, 32, True, 120, "over 10%"),
    (70, 32, True, 85, "over 10%"),
])
def test_hint_states_the_published_band(age, rr, confusion, sbp, band):
    assert f"30 days: {band}." in scores.crb65(confusion, rr, sbp, 80, age)["hint"]


def test_one_point_is_intermediate_here_but_low_on_curb65():
    older = {**NORMAL, "age": 70}
    crb, curb = scores.crb65(**older), scores.curb65(urea_mmol_l=5, **older)
    assert crb["score"] == curb["score"] == 1
    assert (crb["tier"], curb["tier"]) == ("intermediate", "low")


@pytest.mark.parametrize("field", ["resp_rate", "sbp", "dbp", "age"])
@pytest.mark.parametrize("bad", [None, True, float("nan"), float("inf")])
def test_function_refuses_unusable_numbers(field, bad):
    with pytest.raises(ValueError, match=field):
        scores.crb65(**{**NORMAL, field: bad})


@pytest.mark.parametrize("bad", [None, 0, 1, "no"])
def test_function_refuses_unclear_confusion(bad):
    with pytest.raises(ValueError, match="confusion"):
        scores.crb65(**{**NORMAL, "confusion": bad})


def test_endpoint(client):
    r = client.post("/api/crb65", json={**NORMAL, "age": 70})
    assert r.status_code == 200
    data = r.json()
    assert (data["score_name"], data["score"], data["tier"]) == ("CRB-65", 1, "intermediate")
    assert data["disclaimer"] == main.DISCLAIMER
    assert "crb65" in client.get("/health").json()["scores"]


@pytest.mark.parametrize("field", list(NORMAL))
def test_endpoint_refuses_missing_or_null_observations(client, field):
    without = {k: v for k, v in NORMAL.items() if k != field}
    assert client.post("/api/crb65", json=without).status_code == 422
    assert client.post("/api/crb65", json={**NORMAL, field: None}).status_code == 422


@pytest.mark.parametrize("field, bad", [("confusion", "no"), ("confusion", 0), ("age", "70"), ("sbp", True)])
def test_endpoint_does_not_coerce_types(client, field, bad):
    assert client.post("/api/crb65", json={**NORMAL, field: bad}).status_code == 422


def test_neither_endpoint_switches_score(client):
    assert client.post("/api/curb65", json=NORMAL).status_code == 422
    assert client.post("/api/crb65", json={**NORMAL, "urea_mmol_l": 9}).status_code == 422


def test_endpoint_requires_the_api_key(client, monkeypatch):
    monkeypatch.setattr(main, "API_KEY", "k")
    assert client.post("/api/crb65", json=NORMAL).status_code == 401
    assert client.post("/api/crb65", json=NORMAL, headers={"x-api-key": "k"}).status_code == 200
