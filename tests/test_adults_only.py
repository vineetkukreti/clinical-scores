"""Adult-only limits. All inputs are synthetic. Sources are listed in the README."""

import pytest
from fastapi.testclient import TestClient

from app import main, scores

CURB65 = {"confusion": False, "urea_mmol_l": 5, "resp_rate": 18, "sbp": 120, "dbp": 80}
QSOFA = {"resp_rate": 24, "altered_mentation": True, "sbp": 95}
BMI = {"weight_kg": 20, "height_cm": 115}
NOT_AN_ANSWER = [None, "", "yes", "true", 1, 0]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", None)
    return TestClient(main.app)


@pytest.mark.parametrize("age", [0, 4, 17, 17.9, 17.999])
def test_curb65_refuses_under_18(client, age):
    with pytest.raises(scores.NotApplicableError):
        scores.curb65(**CURB65, age=age)
    r = client.post("/api/curb65", json={**CURB65, "age": age})
    assert r.status_code == 422
    # A plain message, and nothing that could be read as a result.
    assert set(r.json()) == {"detail"}
    assert "CURB-65 is only for adults aged 18 or over" in r.json()["detail"]


@pytest.mark.parametrize("age", [18, 18.1, 64])
def test_curb65_scores_from_18(client, age):
    r = client.post("/api/curb65", json={**CURB65, "age": age})
    assert r.status_code == 200
    assert (r.json()["score"], r.json()["tier"]) == (0, "low")


def test_curb65_nan_age_is_not_an_adult():
    with pytest.raises(scores.NotApplicableError):
        scores.curb65(**CURB65, age=float("nan"))


def test_curb65_missing_age_is_refused(client):
    assert client.post("/api/curb65", json=CURB65).status_code == 422


def test_qsofa_refuses_non_adult(client):
    with pytest.raises(scores.NotApplicableError):
        scores.qsofa(**QSOFA, is_adult=False)
    r = client.post("/api/qsofa", json={**QSOFA, "is_adult": False})
    assert r.status_code == 422
    assert set(r.json()) == {"detail"}
    assert "qSOFA is only for adults aged 18 or over" in r.json()["detail"]


def test_qsofa_scores_adult(client):
    r = client.post("/api/qsofa", json={**QSOFA, "is_adult": True})
    assert r.status_code == 200 and r.json()["score"] == 3


def test_bmi_child_gets_number_but_no_category(client):
    child = client.post("/api/bmi", json={**BMI, "is_adult": False})
    adult = client.post("/api/bmi", json={**BMI, "is_adult": True})
    assert child.status_code == adult.status_code == 200
    # 20 / 1.15**2 = 15.12: the arithmetic is the same, only the label is withheld.
    assert child.json()["bmi"] == adult.json()["bmi"] == 15.1
    assert child.json()["category"] is None
    assert "BMI-for-age" in child.json()["note"]
    assert adult.json()["category"] == "underweight" and adult.json()["note"] is None


@pytest.mark.parametrize("path,body", [("qsofa", QSOFA), ("bmi", BMI)])
def test_missing_or_unclear_answer_is_not_read_as_adult(client, path, body):
    missing = client.post(f"/api/{path}", json=body)
    assert missing.status_code == 422
    assert missing.json()["detail"][0]["loc"] == ["body", "is_adult"]
    for answer in NOT_AN_ANSWER:
        r = client.post(f"/api/{path}", json={**body, "is_adult": answer})
        assert r.status_code == 422, answer


@pytest.mark.parametrize("answer", NOT_AN_ANSWER)
def test_library_does_not_read_unclear_answer_as_adult(answer):
    with pytest.raises(scores.NotApplicableError):
        scores.qsofa(**QSOFA, is_adult=answer)
    assert scores.bmi(**BMI, is_adult=answer)["category"] is None


def test_library_requires_an_answer():
    with pytest.raises(TypeError):
        scores.qsofa(**QSOFA)
    with pytest.raises(TypeError):
        scores.bmi(**BMI)


def test_every_result_says_who_it_is_for(client):
    for path, body in [
        ("curb65", {**CURB65, "age": 40}),
        ("qsofa", {**QSOFA, "is_adult": True}),
        ("bmi", {**BMI, "is_adult": True}),
        ("bmi", {**BMI, "is_adult": False}),
    ]:
        assert "18 or over" in client.post(f"/api/{path}", json=body).json()["applies_to"]


def test_refusal_does_not_bypass_api_key(client, monkeypatch):
    monkeypatch.setattr(main, "API_KEY", "k")
    r = client.post("/api/qsofa", json={**QSOFA, "is_adult": False})
    assert r.status_code == 401


def test_page_does_not_preselect_an_answer(client):
    page = client.get("/").text
    for field in ("q_adult", "b_adult"):
        assert f'<select id="{field}"><option value="">Choose</option>' in page
    assert "selected" not in page
