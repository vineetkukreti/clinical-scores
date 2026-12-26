"""CURB-65 and qSOFA through HTTP, one criterion at a time.

Calling the pure functions cannot detect a request model or route that passes a
value to the wrong parameter. Each case changes a single field to its published
threshold, so a swapped or dropped field changes which criterion is reported.
All values are synthetic.

CURB-65: Lim WS et al. Thorax 2003;58:377-382. doi:10.1136/thorax.58.5.377
qSOFA:   Singer M et al. JAMA 2016;315:801-810. doi:10.1001/jama.2016.0287
"""

import pytest
from fastapi.testclient import TestClient

from app import main

# Every value sits just on the non-scoring side of its threshold.
CURB65_ZERO = {"confusion": False, "urea_mmol_l": 7, "resp_rate": 29, "sbp": 90, "dbp": 61, "age": 64}
QSOFA_ZERO = {"resp_rate": 21, "altered_mentation": False, "sbp": 101}

CASES = [
    ("curb65", CURB65_ZERO, {}, None),
    ("curb65", CURB65_ZERO, {"confusion": True}, "confusion"),
    ("curb65", CURB65_ZERO, {"urea_mmol_l": 7.1}, "urea_over_7"),
    ("curb65", CURB65_ZERO, {"resp_rate": 30}, "resp_rate_30_or_more"),
    ("curb65", CURB65_ZERO, {"sbp": 89}, "low_blood_pressure"),
    ("curb65", CURB65_ZERO, {"dbp": 60}, "low_blood_pressure"),
    ("curb65", CURB65_ZERO, {"age": 65}, "age_65_or_more"),
    ("qsofa", QSOFA_ZERO, {}, None),
    ("qsofa", QSOFA_ZERO, {"resp_rate": 22}, "resp_rate_22_or_more"),
    ("qsofa", QSOFA_ZERO, {"altered_mentation": True}, "altered_mentation"),
    ("qsofa", QSOFA_ZERO, {"sbp": 100}, "sbp_100_or_less"),
]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", None)
    return TestClient(main.app)


@pytest.mark.parametrize("score,base,change,criterion", CASES)
def test_only_the_changed_criterion_scores(client, score, base, change, criterion):
    response = client.post(f"/api/{score}", json={**base, **change})
    assert response.status_code == 200
    body = response.json()
    assert [name for name, met in body["criteria"].items() if met] == ([criterion] if criterion else [])
    assert body["score"] == (1 if criterion else 0)
    assert body["disclaimer"] == main.DISCLAIMER


@pytest.mark.parametrize(
    "score,base,field",
    [("curb65", CURB65_ZERO, f) for f in CURB65_ZERO] + [("qsofa", QSOFA_ZERO, f) for f in QSOFA_ZERO],
)
def test_a_missing_observation_is_rejected_not_assumed_normal(client, score, base, field):
    response = client.post(f"/api/{score}", json={k: v for k, v in base.items() if k != field})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]
