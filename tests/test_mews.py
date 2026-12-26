"""MEWS against the band table in docs/mews.md (Subbe et al., QJM 2001;94:521-6)."""

import pytest
from fastapi.testclient import TestClient

from app import main
from app.mews import mews
from app.provenance import provenance

NORMAL = dict(resp_rate=12, pulse=75, sbp=120, temperature_c=37.0, avpu="alert")

# (first value, last value, points), written out separately from the code's upper-bound
# tables. Outer limits are the API limits. Temperature is in tenths of a degree.
BANDS = {
    "resp_rate": [(0, 8, 2), (9, 14, 0), (15, 20, 1), (21, 29, 2), (30, 100, 3)],
    "pulse": [(0, 40, 2), (41, 50, 1), (51, 100, 0), (101, 110, 1), (111, 129, 2), (130, 300, 3)],
    "sbp": [(30, 70, 3), (71, 80, 2), (81, 100, 1), (101, 199, 0), (200, 300, 2)],
    "temperature": [(200, 349, 2), (350, 384, 0), (385, 450, 2)],
}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", None)
    return TestClient(main.app)


@pytest.mark.parametrize("name", BANDS)
def test_every_accepted_value_scores_its_band(name):
    for first, last, expected in BANDS[name]:
        for value in range(first, last + 1):
            override = {"temperature_c": value / 10} if name == "temperature" else {name: value}
            result = mews(**{**NORMAL, **override})
            assert result["points"][name] == expected, (name, value)
            assert result["score"] == expected, (name, value)


@pytest.mark.parametrize("avpu,expected", [("alert", 0), ("voice", 1), ("pain", 2), ("unresponsive", 3)])
def test_avpu(avpu, expected):
    assert mews(**{**NORMAL, "avpu": avpu})["score"] == expected


# Synthetic observations, summed by hand from the table.
@pytest.mark.parametrize(
    "rr,pulse,sbp,temp,avpu,score,tier",
    [
        (12, 75, 120, 37.0, "alert", 0, "low"),
        (18, 105, 95, 37.5, "voice", 4, "low"),  # 1+1+1+0+1
        (18, 112, 95, 37.5, "voice", 5, "high"),  # 1+2+1+0+1
        (22, 112, 95, 38.5, "alert", 7, "high"),  # 2+2+1+2+0
        (8, 38, 72, 34.0, "pain", 10, "high"),  # 2+2+2+2+2
        (30, 130, 70, 38.5, "unresponsive", 14, "high"),  # 3+3+3+2+3
    ],
)
def test_reference_vectors(rr, pulse, sbp, temp, avpu, score, tier):
    result = mews(rr, pulse, sbp, temp, avpu)
    assert (result["score"], result["tier"]) == (score, tier)
    assert result["score"] == sum(result["points"].values()) <= result["max_score"] == 14


def test_urgent_review_hint_starts_at_five():
    assert "urgent" not in mews(18, 105, 95, 37.5, "voice")["hint"]  # 4
    assert "urgent" in mews(18, 112, 95, 37.5, "voice")["hint"]  # 5


@pytest.mark.parametrize("override,points,name", [({"pulse": 40}, 2, "pulse"), ({"temperature_c": 35.0}, 0, "temperature")])
def test_values_that_published_tables_disagree_on_are_flagged(override, points, name):
    result = mews(**{**NORMAL, **override})
    assert result["points"][name] == points
    assert len(result["ambiguities"]) == 1


def test_neighbours_of_disputed_values_are_not_flagged():
    for override in ({"pulse": 39}, {"pulse": 41}, {"temperature_c": 34.9}, {"temperature_c": 35.1}):
        assert mews(**{**NORMAL, **override})["ambiguities"] == []


@pytest.mark.parametrize("field", ["resp_rate", "pulse", "sbp", "temperature_c"])
@pytest.mark.parametrize("bad", [None, float("nan"), float("inf"), -1, True, "12"])
def test_missing_or_unusable_numbers_are_rejected(field, bad):
    with pytest.raises(ValueError, match=field):
        mews(**{**NORMAL, field: bad})


@pytest.mark.parametrize("field,value", [("temperature_c", 38.45), ("temperature_c", 38.49999999), ("pulse", 100.5), ("resp_rate", 14.5), ("sbp", 100.4)])
def test_values_between_bands_are_rejected_not_rounded(client, field, value):
    with pytest.raises(ValueError, match=field):
        mews(**{**NORMAL, field: value})
    assert client.post("/api/mews", json={**NORMAL, field: value}).status_code == 422


@pytest.mark.parametrize("bad", [None, "", "confusion", ["alert"]])
def test_unknown_avpu_is_rejected(client, bad):
    with pytest.raises(ValueError, match="avpu"):
        mews(**{**NORMAL, "avpu": bad})
    assert client.post("/api/mews", json={**NORMAL, "avpu": bad}).status_code == 422


def test_endpoint(client):
    body = dict(resp_rate=22, pulse=112, sbp=95, temperature_c=38.5, avpu="alert")
    response = client.post("/api/mews", json=body)
    assert response.status_code == 200
    assert response.json() == {**mews(**body), "provenance": provenance("mews"), "disclaimer": main.DISCLAIMER}
    assert "mews" in client.get("/health").json()["scores"]


@pytest.mark.parametrize("field", NORMAL)
def test_endpoint_requires_every_field(client, field):
    assert client.post("/api/mews", json={k: v for k, v in NORMAL.items() if k != field}).status_code == 422


def test_endpoint_requires_api_key_when_set(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", "k")
    c = TestClient(main.app)
    assert c.post("/api/mews", json=NORMAL).status_code == 401
    assert c.post("/api/mews", json=NORMAL, headers={"x-api-key": "k"}).status_code == 200
