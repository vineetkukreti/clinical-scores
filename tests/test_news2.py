"""NEWS2 reference vectors at every band edge of RCP 2017 Chart 1. Synthetic values only."""
import pytest
from fastapi.testclient import TestClient

from app import main, scores

NORMAL = dict(resp_rate=16, spo2=97, on_oxygen=False, sbp=120, pulse=70, consciousness="alert", temp_c=37.0)


def pts(param, **override):
    return scores.news2(**{**NORMAL, **override})["parameters"][param]


@pytest.mark.parametrize("v,exp", [(8, 3), (9, 1), (11, 1), (12, 0), (20, 0), (21, 2), (24, 2), (25, 3)])
def test_resp_rate(v, exp):
    assert pts("resp_rate", resp_rate=v) == exp


@pytest.mark.parametrize("v,exp", [(91, 3), (92, 2), (93, 2), (94, 1), (95, 1), (96, 0)])
def test_spo2_scale1(v, exp):
    assert pts("spo2", spo2=v) == exp


@pytest.mark.parametrize("v,o2,exp", [
    (83, False, 3), (84, False, 2), (85, False, 2), (86, True, 1), (87, True, 1),
    (88, True, 0), (92, True, 0), (93, False, 0), (99, False, 0),
    (93, True, 1), (94, True, 1), (95, True, 2), (96, True, 2), (97, True, 3),
])
def test_spo2_scale2(v, o2, exp):
    assert pts("spo2", spo2=v, on_oxygen=o2, hypercapnic_scale=True) == exp


def test_air_or_oxygen():
    assert pts("air_or_oxygen", on_oxygen=True) == 2
    assert pts("air_or_oxygen") == 0


@pytest.mark.parametrize("v,exp", [(90, 3), (91, 2), (100, 2), (101, 1), (110, 1), (111, 0), (219, 0), (220, 3)])
def test_sbp(v, exp):
    assert pts("sbp", sbp=v) == exp


@pytest.mark.parametrize("v,exp", [(40, 3), (41, 1), (50, 1), (51, 0), (90, 0), (91, 1), (110, 1), (111, 2), (130, 2), (131, 3)])
def test_pulse(v, exp):
    assert pts("pulse", pulse=v) == exp


@pytest.mark.parametrize("v,exp", [("alert", 0), ("confusion", 3), ("voice", 3), ("pain", 3), ("unresponsive", 3)])
def test_consciousness(v, exp):
    assert pts("consciousness", consciousness=v) == exp


@pytest.mark.parametrize("v,exp", [(35.0, 3), (35.1, 1), (36.0, 1), (36.1, 0), (38.0, 0), (38.1, 1), (39.0, 1), (39.1, 2)])
def test_temperature(v, exp):
    assert pts("temperature", temp_c=v) == exp


def test_risk_bands():
    r = scores.news2(**NORMAL)
    assert (r["score"], r["risk"]) == (0, "low")
    r = scores.news2(**{**NORMAL, "pulse": 95, "temp_c": 38.5})  # 1+1
    assert (r["score"], r["risk"]) == (2, "low")
    r = scores.news2(**{**NORMAL, "consciousness": "confusion"})  # single red
    assert (r["score"], r["risk"], r["single_parameter_red"]) == (3, "low-medium", True)
    r = scores.news2(**{**NORMAL, "resp_rate": 22, "spo2": 94, "on_oxygen": True})  # 2+1+2
    assert (r["score"], r["risk"]) == (5, "medium")
    r = scores.news2(**{**NORMAL, "resp_rate": 26, "spo2": 90, "on_oxygen": True})  # 3+3+2
    assert (r["score"], r["risk"]) == (8, "high")


def test_maximum_score_is_20():
    r = scores.news2(resp_rate=30, spo2=80, on_oxygen=True, sbp=80, pulse=140, consciousness="unresponsive", temp_c=34)
    assert r["score"] == 20 == r["max_score"]


def test_invalid_consciousness():
    with pytest.raises(ValueError):
        scores.news2(**{**NORMAL, "consciousness": "drowsy"})


def test_endpoint_returns_provenance():
    main.API_KEY = None
    c = TestClient(main.app)
    r = c.post("/api/news2", json=NORMAL)
    assert r.status_code == 200
    body = r.json()
    assert body["score"] == 0 and body["version"] == "RCP-2017" and "Royal College" in body["citation"]
    assert c.post("/api/news2", json={**NORMAL, "consciousness": "drowsy"}).status_code == 422
