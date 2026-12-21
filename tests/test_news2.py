"""NEWS2 reference test vectors from the RCP 2017 chart (synthetic values only)."""

import pytest
from fastapi.testclient import TestClient

from app import main, scores

NORMAL = dict(resp_rate=16, spo2=97, on_oxygen=False, sbp=120, pulse=70, consciousness="A", temperature_c=37.0)


def params(**overrides):
    return scores.news2(**{**NORMAL, **overrides})["parameters"]


def test_all_normal_scores_zero():
    r = scores.news2(**NORMAL)
    assert r["score"] == 0 and r["tier"] == "low" and not r["red_score"]


@pytest.mark.parametrize("value,points", [(8, 3), (9, 1), (11, 1), (12, 0), (20, 0), (21, 2), (24, 2), (25, 3)])
def test_resp_rate_band_edges(value, points):
    assert params(resp_rate=value)["resp_rate"] == points


@pytest.mark.parametrize("value,points", [(91, 3), (92, 2), (93, 2), (94, 1), (95, 1), (96, 0), (100, 0)])
def test_spo2_scale1_band_edges(value, points):
    assert params(spo2=value)["spo2"] == points


@pytest.mark.parametrize(
    "value,on_o2,points",
    [(83, False, 3), (84, False, 2), (85, False, 2), (86, False, 1), (87, False, 1), (88, False, 0),
     (92, True, 0), (93, False, 0), (99, False, 0),
     (93, True, 1), (94, True, 1), (95, True, 2), (96, True, 2), (97, True, 3)],
)
def test_spo2_scale2_band_edges(value, on_o2, points):
    assert params(spo2=value, on_oxygen=on_o2, spo2_scale=2)["spo2"] == points


def test_supplemental_oxygen_scores_two():
    assert params(on_oxygen=True)["air_or_oxygen"] == 2


@pytest.mark.parametrize("value,points", [(90, 3), (91, 2), (100, 2), (101, 1), (110, 1), (111, 0), (219, 0), (220, 3)])
def test_sbp_band_edges(value, points):
    assert params(sbp=value)["sbp"] == points


@pytest.mark.parametrize("value,points", [(40, 3), (41, 1), (50, 1), (51, 0), (90, 0), (91, 1), (110, 1), (111, 2), (130, 2), (131, 3)])
def test_pulse_band_edges(value, points):
    assert params(pulse=value)["pulse"] == points


@pytest.mark.parametrize("value,points", [("A", 0), ("C", 3), ("V", 3), ("P", 3), ("U", 3), ("c", 3)])
def test_consciousness(value, points):
    assert params(consciousness=value)["consciousness"] == points


@pytest.mark.parametrize("value,points", [(35.0, 3), (35.1, 1), (36.0, 1), (36.1, 0), (38.0, 0), (38.1, 1), (39.0, 1), (39.1, 2)])
def test_temperature_band_edges(value, points):
    assert params(temperature_c=value)["temperature"] == points


def test_risk_bands():
    assert scores.news2(**{**NORMAL, "pulse": 95})["tier"] == "low"  # 1
    red = scores.news2(**{**NORMAL, "consciousness": "C"})  # single 3
    assert red["score"] == 3 and red["tier"] == "low-medium" and red["red_score"]
    med = scores.news2(**{**NORMAL, "resp_rate": 22, "on_oxygen": True, "pulse": 95})  # 2+2+1
    assert med["score"] == 5 and med["tier"] == "medium"
    high = scores.news2(**{**NORMAL, "resp_rate": 26, "spo2": 92, "on_oxygen": True})  # 3+2+2
    assert high["score"] == 7 and high["tier"] == "high"


def test_maximum_score():
    r = scores.news2(resp_rate=30, spo2=85, on_oxygen=True, sbp=80, pulse=140, consciousness="U", temperature_c=34.0)
    assert r["score"] == 20 == r["max_score"]


def test_invalid_inputs_rejected():
    with pytest.raises(ValueError):
        scores.news2(**{**NORMAL, "spo2_scale": 3})
    with pytest.raises(ValueError):
        scores.news2(**{**NORMAL, "consciousness": "X"})


def test_endpoint():
    main.API_KEY = None
    c = TestClient(main.app)
    r = c.post("/api/news2", json={**NORMAL, "resp_rate": 22, "on_oxygen": True, "pulse": 95})
    assert r.status_code == 200
    body = r.json()
    assert body["score"] == 5 and body["tier"] == "medium" and "RCP" in body["reference"] and body["disclaimer"]
    assert c.post("/api/news2", json={**NORMAL, "consciousness": "X"}).status_code == 422
    assert c.post("/api/news2", json={**NORMAL, "spo2_scale": 3}).status_code == 422
    assert "news2" in c.get("/health").json()["scores"]
