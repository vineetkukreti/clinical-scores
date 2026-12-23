"""NEWS2 checked against the RCP 2017 report (ISBN 978-1-86016-682-2).

CHART is a separate transcription of Chart 1 as inclusive (low, high, points) ranges, so it does
not share the representation used in app/scores.py. Every vital-sign value the API accepts is
checked against it. The totals in the reference vectors are summed by hand from Chart 1; they are
not worked examples published by the RCP.
"""

import pytest
from fastapi.testclient import TestClient

from app import main, scores

NORMAL = dict(resp_rate=16, spo2=98, on_oxygen=False, sbp=120, pulse=70, consciousness="alert", temperature_c=37.0)

# Outer limits are the API's accepted input range.
CHART = {
    "resp_rate": [(0, 8, 3), (9, 11, 1), (12, 20, 0), (21, 24, 2), (25, 100, 3)],
    "sbp": [(30, 90, 3), (91, 100, 2), (101, 110, 1), (111, 219, 0), (220, 300, 3)],
    "pulse": [(0, 40, 3), (41, 50, 1), (51, 90, 0), (91, 110, 1), (111, 130, 2), (131, 300, 3)],
}
SCALE_1 = [(0, 91, 3), (92, 93, 2), (94, 95, 1), (96, 100, 0)]
SCALE_2_AIR = [(0, 83, 3), (84, 85, 2), (86, 87, 1), (88, 92, 0), (93, 100, 0)]
SCALE_2_OXYGEN = [(0, 83, 3), (84, 85, 2), (86, 87, 1), (88, 92, 0), (93, 94, 1), (95, 96, 2), (97, 100, 3)]
TEMPERATURE_TENTHS = [(200, 350, 3), (351, 360, 1), (361, 380, 0), (381, 390, 1), (391, 450, 2)]


def news2(**changes):
    return scores.news2(**{**NORMAL, **changes})


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", None)
    return TestClient(main.app)


@pytest.mark.parametrize("parameter", CHART)
def test_every_accepted_value_matches_chart(parameter):
    for low, high, points in CHART[parameter]:
        for value in range(low, high + 1):
            result = news2(**{parameter: value})
            assert (result["points"][parameter], result["score"]) == (points, points), (parameter, value)


@pytest.mark.parametrize(
    "scale, on_oxygen, bands",
    [(1, False, SCALE_1), (1, True, SCALE_1), (2, False, SCALE_2_AIR), (2, True, SCALE_2_OXYGEN)],
)
def test_every_spo2_matches_chart(scale, on_oxygen, bands):
    for low, high, points in bands:
        for spo2 in range(low, high + 1):
            result = news2(spo2=spo2, spo2_scale=scale, on_oxygen=on_oxygen)
            assert result["points"]["spo2"] == points, spo2
            assert result["score"] == points + (2 if on_oxygen else 0), spo2


def test_every_temperature_matches_chart():
    for low, high, points in TEMPERATURE_TENTHS:
        for tenths in range(low, high + 1):
            assert news2(temperature_c=tenths / 10)["points"]["temperature"] == points, tenths


@pytest.mark.parametrize("level, points", [("alert", 0), ("confusion", 3), ("voice", 3), ("pain", 3), ("unresponsive", 3)])
def test_consciousness(level, points):
    assert news2(consciousness=level)["points"]["consciousness"] == points


@pytest.mark.parametrize(
    "changes, score, tier, red",
    [
        ({}, 0, "low", []),
        ({"pulse": 111, "sbp": 100}, 4, "low", []),
        ({"resp_rate": 25}, 3, "low-medium", ["resp_rate"]),
        ({"consciousness": "confusion", "pulse": 91}, 4, "low-medium", ["consciousness"]),
        ({"pulse": 111, "sbp": 100, "temperature_c": 38.1}, 5, "medium", []),
        ({"resp_rate": 8, "sbp": 90}, 6, "medium", ["resp_rate", "sbp"]),  # aggregate outranks red score
        ({"resp_rate": 24, "on_oxygen": True, "pulse": 130, "temperature_c": 38.1}, 7, "high", []),
        (
            dict(resp_rate=25, spo2=91, on_oxygen=True, sbp=90, pulse=131, consciousness="pain", temperature_c=35.0),
            20,
            "high",
            ["resp_rate", "spo2", "sbp", "pulse", "consciousness", "temperature"],
        ),
    ],
)
def test_reference_vectors(changes, score, tier, red):
    result = news2(**changes)
    assert (result["score"], result["tier"], result["red_score_parameters"]) == (score, tier, red)
    assert result["score"] == sum(result["points"].values()) <= result["max_score"]


def test_hint_separates_zero_from_one_to_four():
    assert "12 hours" in news2()["hint"]
    assert "4-6 hours" in news2(pulse=91)["hint"]


@pytest.mark.parametrize(
    "changes",
    [
        {"resp_rate": 20.5},
        {"spo2": 95.5},
        {"sbp": 90.5},
        {"pulse": 90.5},
        {"temperature_c": 38.05},
        {"temperature_c": float("nan")},
        {"pulse": float("nan")},
        {"spo2_scale": 3},
        {"consciousness": "drowsy"},
    ],
)
def test_undefined_values_raise_instead_of_rounding(changes):
    with pytest.raises(ValueError):
        news2(**changes)


def test_endpoint_matches_readme_example(client):
    body = dict(resp_rate=22, spo2=94, on_oxygen=True, sbp=105, pulse=95, consciousness="alert", temperature_c=38.5)
    response = client.post("/api/news2", json=body)
    assert response.status_code == 200
    data = response.json()
    assert (data["score"], data["tier"], data["spo2_scale"]) == (8, "high", 1)
    assert list(data["points"].values()) == [2, 1, 2, 1, 1, 0, 1]
    assert data["disclaimer"] == main.DISCLAIMER and "under 16" in data["applicability"]
    # 98% on oxygen scores 0 on scale 1 but 3 on scale 2, so this also proves the scale is passed through.
    assert client.post("/api/news2", json={**body, "spo2": 98, "spo2_scale": 2}).json()["points"]["spo2"] == 3


@pytest.mark.parametrize("missing", NORMAL)
def test_endpoint_rejects_missing_vital_sign(client, missing):
    body = {k: v for k, v in NORMAL.items() if k != missing}
    assert client.post("/api/news2", json=body).status_code == 422
    assert client.post("/api/news2", json={**body, missing: None}).status_code == 422


@pytest.mark.parametrize(
    "changes", [{"temperature_c": 38.05}, {"pulse": 90.5}, {"spo2": 101}, {"spo2_scale": 3}, {"consciousness": "drowsy"}]
)
def test_endpoint_rejects_invalid_values(client, changes):
    assert client.post("/api/news2", json={**NORMAL, **changes}).status_code == 422


def test_endpoint_requires_key_when_configured(client, monkeypatch):
    monkeypatch.setattr(main, "API_KEY", "k")
    assert client.post("/api/news2", json=NORMAL).status_code == 401
    assert client.post("/api/news2", json=NORMAL, headers={"x-api-key": "k"}).status_code == 200


def test_health_lists_news2(client):
    assert "news2" in client.get("/health").json()["scores"]
