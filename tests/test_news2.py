"""NEWS2 reference vectors transcribed from RCP NEWS2 (2017) Chart 1. Synthetic inputs only."""
import pytest
from fastapi.testclient import TestClient

from app import main, scores

NORMAL = dict(resp_rate=16, spo2=98, on_oxygen=False, sbp=120, pulse=70, consciousness="A", temp_c=37.0)


def pts(param, **over):
    return scores.news2(**{**NORMAL, **over})["parameters"][param]


@pytest.mark.parametrize("v,p", [(8, 3), (9, 1), (11, 1), (12, 0), (20, 0), (21, 2), (24, 2), (25, 3)])
def test_resp_rate_bands(v, p):
    assert pts("resp_rate", resp_rate=v) == p


@pytest.mark.parametrize("v,p", [(91, 3), (92, 2), (93, 2), (94, 1), (95, 1), (96, 0)])
def test_spo2_scale1(v, p):
    assert pts("spo2", spo2=v) == p


@pytest.mark.parametrize("v,o2,p", [
    (83, False, 3), (84, False, 2), (85, False, 2), (86, False, 1), (87, False, 1),
    (88, True, 0), (92, True, 0), (93, False, 0), (99, False, 0),
    (93, True, 1), (94, True, 1), (95, True, 2), (96, True, 2), (97, True, 3),
])
def test_spo2_scale2(v, o2, p):
    assert pts("spo2", spo2=v, on_oxygen=o2, hypercapnic_scale=True) == p


@pytest.mark.parametrize("v,p", [(90, 3), (91, 2), (100, 2), (101, 1), (110, 1), (111, 0), (219, 0), (220, 3)])
def test_sbp_bands(v, p):
    assert pts("sbp", sbp=v) == p


@pytest.mark.parametrize("v,p", [(40, 3), (41, 1), (50, 1), (51, 0), (90, 0), (91, 1), (110, 1), (111, 2), (130, 2), (131, 3)])
def test_pulse_bands(v, p):
    assert pts("pulse", pulse=v) == p


@pytest.mark.parametrize("v,p", [(35.0, 3), (35.1, 1), (36.0, 1), (36.1, 0), (38.0, 0), (38.1, 1), (39.0, 1), (39.1, 2)])
def test_temp_bands(v, p):
    assert pts("temperature", temp_c=v) == p


@pytest.mark.parametrize("c,p", [("A", 0), ("C", 3), ("V", 3), ("P", 3), ("U", 3), ("a", 0)])
def test_consciousness(c, p):
    assert pts("consciousness", consciousness=c) == p


def test_oxygen_points_and_bad_acvpu():
    assert pts("air_or_oxygen", on_oxygen=True) == 2
    with pytest.raises(ValueError):
        scores.news2(**{**NORMAL, "consciousness": "X"})


def test_aggregate_and_response_tiers():
    r = scores.news2(**NORMAL)
    assert r["score"] == 0 and r["tier"] == "low" and not r["single_parameter_3"]
    r = scores.news2(**{**NORMAL, "consciousness": "C"})  # single red parameter
    assert r["score"] == 3 and r["tier"] == "low-medium" and r["single_parameter_3"]
    r = scores.news2(**{**NORMAL, "resp_rate": 22, "pulse": 115, "temp_c": 38.5})  # 2+2+1
    assert r["score"] == 5 and r["tier"] == "medium"
    worst = scores.news2(resp_rate=30, spo2=85, on_oxygen=True, sbp=80, pulse=140, consciousness="U", temp_c=34)
    assert worst["score"] == 20 and worst["tier"] == "high"


def test_news2_endpoint_has_provenance():
    main.API_KEY = None
    c = TestClient(main.app)
    r = c.post("/api/news2", json=NORMAL)
    assert r.status_code == 200
    body = r.json()
    assert body["score"] == 0 and body["citation"].startswith("Royal College of Physicians")
    assert body["score_version"] and body["disclaimer"]
    assert c.post("/api/news2", json={**NORMAL, "consciousness": "X"}).status_code == 422
