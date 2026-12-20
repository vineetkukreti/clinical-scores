"""NEWS2 reference vectors transcribed from the RCP 2017 NEWS2 chart (synthetic values)."""

import pytest
from fastapi.testclient import TestClient

from app import main, scores

NORMAL = dict(resp_rate=16, spo2=98, on_oxygen=False, sbp=120, pulse=70, consciousness="A", temperature_c=37.0)


def pts(param, **kw):
    return scores.news2(**{**NORMAL, **kw})["parameters"][param]


def test_all_normal_is_zero():
    r = scores.news2(**NORMAL)
    assert r["score"] == 0 and r["tier"] == "low"


@pytest.mark.parametrize("v,p", [(8, 3), (9, 1), (11, 1), (12, 0), (20, 0), (21, 2), (24, 2), (25, 3)])
def test_resp_rate_bands(v, p):
    assert pts("resp_rate", resp_rate=v) == p


@pytest.mark.parametrize("v,p", [(91, 3), (92, 2), (93, 2), (94, 1), (95, 1), (96, 0)])
def test_spo2_scale1_bands(v, p):
    assert pts("spo2", spo2=v) == p
    assert pts("spo2", spo2=v, on_oxygen=True) == p  # scale 1 ignores O2 for the SpO2 row


@pytest.mark.parametrize(
    "v,o2,p",
    [(83, False, 3), (84, False, 2), (85, True, 2), (86, False, 1), (87, True, 1), (88, True, 0),
     (92, True, 0), (93, False, 0), (100, False, 0), (93, True, 1), (94, True, 1), (95, True, 2),
     (96, True, 2), (97, True, 3), (100, True, 3)],
)
def test_spo2_scale2_bands(v, o2, p):
    assert pts("spo2", spo2=v, on_oxygen=o2, spo2_scale=2) == p


def test_air_or_oxygen():
    assert pts("air_or_oxygen", on_oxygen=True) == 2
    assert pts("air_or_oxygen") == 0


@pytest.mark.parametrize("v,p", [(90, 3), (91, 2), (100, 2), (101, 1), (110, 1), (111, 0), (219, 0), (220, 3)])
def test_sbp_bands(v, p):
    assert pts("sbp", sbp=v) == p


@pytest.mark.parametrize("v,p", [(40, 3), (41, 1), (50, 1), (51, 0), (90, 0), (91, 1), (110, 1), (111, 2), (130, 2), (131, 3)])
def test_pulse_bands(v, p):
    assert pts("pulse", pulse=v) == p


@pytest.mark.parametrize("v,p", [("A", 0), ("C", 3), ("V", 3), ("P", 3), ("U", 3), ("a", 0)])
def test_consciousness(v, p):
    assert pts("consciousness", consciousness=v) == p


@pytest.mark.parametrize("v,p", [(35.0, 3), (35.1, 1), (36.0, 1), (36.1, 0), (38.0, 0), (38.1, 1), (39.0, 1), (39.1, 2)])
def test_temperature_bands(v, p):
    assert pts("temperature", temperature_c=v) == p


def test_risk_tiers():
    single3 = scores.news2(**{**NORMAL, "consciousness": "C"})
    assert single3["score"] == 3 and single3["tier"] == "low-medium" and single3["single_parameter_3"]
    low = scores.news2(**{**NORMAL, "resp_rate": 21, "pulse": 95})  # 2 + 1
    assert low["score"] == 3 and low["tier"] == "low"
    med = scores.news2(**{**NORMAL, "resp_rate": 22, "on_oxygen": True, "pulse": 95})  # 2+2+1
    assert med["score"] == 5 and med["tier"] == "medium"
    high = scores.news2(**{**NORMAL, "resp_rate": 26, "spo2": 90, "on_oxygen": True})  # 3+3+2
    assert high["score"] == 8 and high["tier"] == "high"


def test_maximum_score_is_20():
    r = scores.news2(resp_rate=30, spo2=80, on_oxygen=True, sbp=80, pulse=140, consciousness="U", temperature_c=34)
    assert r["score"] == 20


def test_invalid_inputs():
    with pytest.raises(ValueError):
        scores.news2(**{**NORMAL, "consciousness": "X"})
    with pytest.raises(ValueError):
        scores.news2(**{**NORMAL, "spo2_scale": 3})


def test_news2_endpoint():
    main.API_KEY = None
    c = TestClient(main.app)
    r = c.post("/api/news2", json={**NORMAL, "consciousness": "V"})
    assert r.status_code == 200 and r.json()["score"] == 3 and "disclaimer" in r.json()
    assert c.post("/api/news2", json={**NORMAL, "consciousness": "X"}).status_code == 422
    assert c.post("/api/news2", json={**NORMAL, "spo2_scale": 3}).status_code == 422
    assert "news2" in c.get("/health").json()["scores"]
