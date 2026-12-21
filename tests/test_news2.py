"""NEWS2 reference vectors from the RCP 2017 NEWS2 chart (synthetic values only)."""
import pytest
from fastapi.testclient import TestClient

from app import main, scores

NORMAL = dict(resp_rate=16, spo2=97, on_oxygen=False, sbp=120, pulse=70, consciousness="alert", temp_c=37.0)


def pts(param, **override):
    return scores.news2(**{**NORMAL, **override})["parameters"][param]


@pytest.mark.parametrize("v,p", [(8, 3), (9, 1), (11, 1), (12, 0), (20, 0), (21, 2), (24, 2), (25, 3)])
def test_resp_rate_bands(v, p):
    assert pts("resp_rate", resp_rate=v) == p


@pytest.mark.parametrize("v,p", [(91, 3), (92, 2), (93, 2), (94, 1), (95, 1), (96, 0), (100, 0)])
def test_spo2_scale1_bands(v, p):
    assert pts("spo2", spo2=v) == p


@pytest.mark.parametrize("v,o2,p", [
    (83, False, 3), (84, False, 2), (85, False, 2), (86, False, 1), (87, False, 1),
    (88, False, 0), (92, True, 0), (93, False, 0), (99, False, 0),
    (93, True, 1), (94, True, 1), (95, True, 2), (96, True, 2), (97, True, 3),
])
def test_spo2_scale2_bands(v, o2, p):
    assert pts("spo2", spo2=v, on_oxygen=o2, hypercapnic_scale=True) == p


@pytest.mark.parametrize("v,p", [(90, 3), (91, 2), (100, 2), (101, 1), (110, 1), (111, 0), (219, 0), (220, 3)])
def test_sbp_bands(v, p):
    assert pts("sbp", sbp=v) == p


@pytest.mark.parametrize("v,p", [(40, 3), (41, 1), (50, 1), (51, 0), (90, 0), (91, 1), (110, 1), (111, 2), (130, 2), (131, 3)])
def test_pulse_bands(v, p):
    assert pts("pulse", pulse=v) == p


@pytest.mark.parametrize("v,p", [(35.0, 3), (35.1, 1), (36.0, 1), (36.1, 0), (38.0, 0), (38.1, 1), (39.0, 1), (39.1, 2)])
def test_temperature_bands(v, p):
    assert pts("temperature", temp_c=v) == p


@pytest.mark.parametrize("level,p", [("alert", 0), ("new_confusion", 3), ("voice", 3), ("pain", 3), ("unresponsive", 3)])
def test_consciousness(level, p):
    assert pts("consciousness", consciousness=level) == p


def test_oxygen_adds_two():
    assert pts("air_or_oxygen", on_oxygen=True) == 2


def test_unknown_consciousness_rejected():
    with pytest.raises(ValueError):
        scores.news2(**{**NORMAL, "consciousness": "drowsy"})


def test_aggregate_and_tiers():
    r = scores.news2(**NORMAL)
    assert r["score"] == 0 and r["tier"] == "low" and not r["single_parameter_3"]
    r = scores.news2(**{**NORMAL, "consciousness": "voice"})  # single 3, aggregate 3
    assert r["score"] == 3 and r["tier"] == "low-medium" and r["single_parameter_3"]
    r = scores.news2(**{**NORMAL, "resp_rate": 22, "pulse": 115, "temp_c": 38.5})  # 2+2+1
    assert r["score"] == 5 and r["tier"] == "medium"
    r = scores.news2(**{**NORMAL, "resp_rate": 22, "on_oxygen": True, "pulse": 115, "temp_c": 38.5})  # 2+2+2+1
    assert r["score"] == 7 and r["tier"] == "high"
    worst = scores.news2(resp_rate=30, spo2=85, on_oxygen=True, sbp=80, pulse=140, consciousness="unresponsive", temp_c=34)
    assert worst["score"] == 20 == worst["max_score"]
    assert "Royal College of Physicians" in worst["citation"]


def test_news2_endpoint():
    main.API_KEY = None
    c = TestClient(main.app)
    r = c.post("/api/news2", json=NORMAL)
    assert r.status_code == 200 and r.json()["score"] == 0 and "disclaimer" in r.json()
    assert c.post("/api/news2", json={**NORMAL, "consciousness": "drowsy"}).status_code == 422
    assert "news2" in c.get("/health").json()["scores"]
