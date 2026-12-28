import pytest
from fastapi.testclient import TestClient

from app import main, scores


def test_curb65_known_cases():
    low = scores.curb65(False, 5, 18, 120, 80, 40)
    assert low["score"] == 0 and low["tier"] == "low"
    high = scores.curb65(True, 9, 32, 85, 55, 80)
    assert high["score"] == 5 and high["tier"] == "high"
    moderate = scores.curb65(False, 8, 20, 120, 80, 70)
    assert moderate["score"] == 2 and moderate["tier"] == "moderate"


def test_curb65_boundaries():
    assert scores.curb65(False, 7, 29, 90, 61, 64)["score"] == 0  # none of the thresholds met
    assert scores.curb65(False, 7.1, 30, 89, 70, 65)["score"] == 4
    assert scores.curb65(False, 5, 18, 120, 60, 40)["criteria"]["low_blood_pressure"] is True  # DBP <= 60


def test_qsofa():
    assert scores.qsofa(22, False, 120)["score"] == 1
    pos = scores.qsofa(22, True, 100)
    assert pos["score"] == 3 and pos["tier"] == "high"


def test_bmi():
    assert scores.bmi(70, 170) == {"bmi": 24.2, "category": "normal"}
    assert scores.bmi(50, 180)["category"] == "underweight"
    assert scores.bmi(95, 170)["category"] == "obese"


def test_endpoints_open_without_key():
    main.API_KEY = None
    c = TestClient(main.app)
    assert c.get("/health").json()["status"] == "ok"
    r = c.post("/api/bmi", json={"weight_kg": 70, "height_cm": 170})
    assert r.status_code == 200 and r.json()["bmi"] == 24.2


def test_api_key_enforced():
    main.API_KEY = "k"
    c = TestClient(main.app)
    body = {"weight_kg": 70, "height_cm": 170}
    assert c.post("/api/bmi", json=body).status_code == 401
    assert c.post("/api/bmi", json=body, headers={"x-api-key": "wrong"}).status_code == 401
    assert c.post("/api/bmi", json=body, headers={"x-api-key": "k"}).status_code == 200
    assert c.get("/health").status_code == 200  # health stays open
    main.API_KEY = None


def test_validation_and_docs_disabled():
    main.API_KEY = None
    c = TestClient(main.app)
    assert c.post("/api/bmi", json={"weight_kg": -1, "height_cm": 170}).status_code == 422
    assert c.get("/docs").status_code == 404
    assert c.get("/").status_code == 200


@pytest.mark.parametrize("rr, altered, sbp, score, tier", [
    (21, False, 101, 0, "low"),
    (22, False, 101, 1, "low"),
    (21, True, 100, 2, "high"),
    (22, True, 100, 3, "high"),
])
def test_qsofa_screening_guidance(monkeypatch, rr, altered, sbp, score, tier):
    # Synthetic cases at the Sepsis-3 thresholds (doi:10.1001/jama.2016.0287).
    monkeypatch.setattr(main, "API_KEY", None)
    response = TestClient(main.app).post("/api/qsofa", json={
        "resp_rate": rr, "altered_mentation": altered, "sbp": sbp,
    })
    assert response.status_code == 200
    result = response.json()
    assert (result["score"], result["tier"]) == (score, tier)
    note = result["guideline_note"]
    assert note["year"] == 2026
    assert note["url"] == "https://www.sccm.org/clinical-resources/guidelines/guidelines/surviving-sepsis-campaign-international-guidelines-for-management-of-sepsis-and-septic-shock-2026"
    assert "acutely ill adults in hospital" in note["text"]
    assert "avoid using qSOFA alone" in note["text"]
    assert "NEWS, NEWS2, MEWS or SIRS" in note["text"]
