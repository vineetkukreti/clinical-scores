"""The score-only view must carry the same numbers as the full one and no conclusion."""

from itertools import product

import pytest
from fastapi.testclient import TestClient

from app import main, views

# Synthetic inputs on both sides of each threshold, so every tier, hint and category occurs.
CASES = {
    "curb65": [
        dict(confusion=c, urea_mmol_l=u, resp_rate=r, sbp=s, dbp=80, age=a)
        for c, u, r, s, a in product((False, True), (7, 7.1), (29, 30), (90, 89), (64, 65))
    ],
    "qsofa": [
        dict(resp_rate=r, altered_mentation=m, sbp=s) for r, m, s in product((21, 22), (False, True), (101, 100))
    ],
    "bmi": [dict(weight_kg=w, height_cm=100) for w in (18.4, 18.5, 24.9, 25, 29.9, 30)],
}
CONCLUSIONS = {"curb65": {"tier", "hint"}, "qsofa": {"tier", "hint"}, "bmi": {"category"}}
EXPECTED_CONCLUSION_COUNT = {"curb65": 6, "qsofa": 4, "bmi": 4}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", None)
    return TestClient(main.app)


def post(client, score_id, body, view=None):
    response = client.post(f"/api/{score_id}", json=body, params={"view": view} if view else {})
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize("score_id", CASES)
def test_score_only_has_same_numbers_and_no_conclusion(client, score_id):
    conclusions = set()
    short_replies = []
    for body in CASES[score_id]:
        full = post(client, score_id, body)
        short = post(client, score_id, body, "score_only")
        conclusions |= {full[name] for name in CONCLUSIONS[score_id]}
        short_replies.append(short)

        # Everything except the conclusion is unchanged, disclaimer included.
        assert {k: v for k, v in short.items() if k not in ("view", "score_id", "source")} == {
            k: v for k, v in full.items() if k not in CONCLUSIONS[score_id]
        }
        assert short["view"] == "score_only"
        assert short["score_id"] == score_id
        assert short["source"] == views.SOURCES[score_id]
        assert short["disclaimer"] == main.DISCLAIMER

    # The cases reached every conclusion, and none of them is in any short reply.
    assert len(conclusions) == EXPECTED_CONCLUSION_COUNT[score_id]
    for short in short_replies:
        assert conclusions.isdisjoint(v for v in short.values() if isinstance(v, str))
        assert all(type(met) is bool for met in short.get("criteria", {}).values())


@pytest.mark.parametrize("score_id", CASES)
def test_default_reply_is_the_full_one(client, score_id):
    body = CASES[score_id][0]
    default = post(client, score_id, body)
    assert default == post(client, score_id, body, "full")
    assert CONCLUSIONS[score_id] <= default.keys()
    assert "view" not in default


def test_every_score_the_service_lists_is_covered(client):
    listed = set(client.get("/health").json()["scores"])
    assert listed == set(CASES) == set(views.SOURCES)


def test_field_added_to_a_score_later_is_left_out():
    result = {"score": 0, "max_score": 3, "criteria": {}, "tier": "low", "advice": "No action needed"}
    assert views.score_only("qsofa", result).keys() == {
        "view", "score_id", "score", "max_score", "criteria", "source",
    }


def test_unknown_view_is_refused_not_answered_in_full(client):
    response = client.post("/api/qsofa", json=CASES["qsofa"][0], params={"view": "scoreonly"})
    assert response.status_code == 422
    assert "tier" not in response.json()


def test_score_only_still_needs_the_api_key(client, monkeypatch):
    monkeypatch.setattr(main, "API_KEY", "k")
    response = client.post("/api/qsofa", json=CASES["qsofa"][0], params={"view": "score_only"})
    assert response.status_code == 401
