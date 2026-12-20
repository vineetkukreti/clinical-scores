"""NEWS2 reference vectors from RCP NEWS2 (2017) Chart 1 band edges. Synthetic values only."""

import pytest
from fastapi.testclient import TestClient

from app import main, scores

NORMAL = dict(resp_rate=16, spo2=97, on_oxygen=False, sbp=120, pulse=70, consciousness="A", temp_c=37.0)


def params(**kw):
    return scores.news2(**{**NORMAL, **kw})["parameters"]


@pytest.mark.parametrize("v,pts", [(8, 3), (9, 1), (11, 1), (12, 0), (20, 0), (21, 2), (24, 2), (25, 3)])
def test_resp_rate(v, pts):
    assert params(resp_rate=v)["resp_rate"] == pts


@pytest.mark.parametrize("v,pts", [(91, 3), (92, 2), (93, 2), (94, 1), (95, 1), (96, 0)])
def test_spo2_scale1(v, pts):
    assert params(spo2=v)["spo2"] == pts


@pytest.mark.parametrize(
    "v,o2,pts",
    [(83, False, 3), (84, False, 2), (85, False, 2), (86, False, 1), (87, False, 1), (88, False, 0),
     (92, True, 0), (93, False, 0), (99, False, 0), (93, True, 1), (94, True, 1), (95, True, 2),
     (96, True, 2), (97, True, 3)],
)
def test_spo2_scale2(v, o2, pts):
    assert params(spo2=v, on_oxygen=o2, spo2_scale=2)["spo2"] == pts


def test_air_or_oxygen():
    assert params(on_oxygen=True)["air_or_oxygen"] == 2
    assert params()["air_or_oxygen"] == 0


@pytest.mark.parametrize("v,pts", [(90, 3), (91, 2), (100, 2), (101, 1), (110, 1), (111, 0), (219, 0), (220, 3)])
def test_sbp(v, pts):
    assert params(sbp=v)["sbp"] == pts


@pytest.mark.parametrize("v,pts", [(40, 3), (41, 1), (50, 1), (51, 0), (90, 0), (91, 1), (110, 1), (111, 2), (130, 2), (131, 3)])
def test_pulse(v, pts):
    assert params(pulse=v)["pulse"] == pts


@pytest.mark.parametrize("v,pts", [("A", 0), ("C", 3), ("V", 3), ("P", 3), ("U", 3), ("a", 0)])
def test_consciousness(v, pts):
    assert params(consciousness=v)["consciousness"] == pts


@pytest.mark.parametrize("v,pts", [(35.0, 3), (35.1, 1), (36.0, 1), (36.1, 0), (38.0, 0), (38.1, 1), (39.0, 1), (39.1, 2)])
def test_temperature(v, pts):
    assert params(temp_c=v)["temperature"] == pts


def test_risk_bands():
    assert scores.news2(**NORMAL)["score"] == 0
    assert scores.news2(**NORMAL)["tier"] == "low"
    r = scores.news2(**{**NORMAL, "consciousness": "C"})  # 3 from one parameter
    assert r["score"] == 3 and r["tier"] == "low-medium" and r["single_parameter_3"]
    r = scores.news2(**{**NORMAL, "pulse": 115, "resp_rate": 22, "temp_c": 38.5})  # 2+2+1
    assert r["score"] == 5 and r["tier"] == "medium"
    r = scores.news2(**{**NORMAL, "pulse": 115, "resp_rate": 22, "temp_c": 38.5, "spo2": 95, "sbp": 105})
    assert r["score"] == 7 and r["tier"] == "high"


def test_maximum_score():
    r = scores.news2(resp_rate=30, spo2=85, on_oxygen=True, sbp=80, pulse=140, consciousness="U", temp_c=34)
    assert r["score"] == 20 == r["max_score"]


def test_invalid_inputs():
    with pytest.raises(ValueError):
        scores.news2(**{**NORMAL, "spo2_scale": 3})
    with pytest.raises(ValueError):
        scores.news2(**{**NORMAL, "consciousness": "X"})


def test_endpoint():
    main.API_KEY = None
    c = TestClient(main.app)
    r = c.post("/api/news2", json={**NORMAL, "consciousness": "V"})
    assert r.status_code == 200
    body = r.json()
    assert body["score"] == 3 and "Royal College of Physicians" in body["citation"]
    assert "disclaimer" in body
    assert c.post("/api/news2", json={**NORMAL, "consciousness": "X"}).status_code == 422
    assert c.post("/api/news2", json={**NORMAL, "spo2_scale": 3}).status_code == 422
    assert "news2" in c.get("/health").json()["scores"]
