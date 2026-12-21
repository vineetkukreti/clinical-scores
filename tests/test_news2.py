"""NEWS2 reference vectors transcribed from the RCP 2017 NEWS2 chart (synthetic values only)."""
import pytest
from fastapi.testclient import TestClient

from app import main, scores

NORMAL = dict(resp_rate=16, spo2=98, on_oxygen=False, sbp=120, pulse=70, alert=True, temp_c=37.0)


def p(param, **kw):
    return scores.news2(**{**NORMAL, **kw})["parameters"][param]


def test_all_normal_scores_zero():
    r = scores.news2(**NORMAL)
    assert r["score"] == 0 and r["tier"] == "low" and not r["red_score"]


@pytest.mark.parametrize("v,pts", [(8, 3), (9, 1), (11, 1), (12, 0), (20, 0), (21, 2), (24, 2), (25, 3)])
def test_resp_rate_bands(v, pts):
    assert p("resp_rate", resp_rate=v) == pts


@pytest.mark.parametrize("v,pts", [(91, 3), (92, 2), (93, 2), (94, 1), (95, 1), (96, 0)])
def test_spo2_scale1(v, pts):
    assert p("spo2", spo2=v) == pts


@pytest.mark.parametrize("v,o2,pts", [
    (83, False, 3), (84, False, 2), (85, False, 2), (86, False, 1), (87, False, 1),
    (88, False, 0), (92, False, 0), (97, False, 0),            # >=93 on air scores 0
    (92, True, 0), (93, True, 1), (94, True, 1), (95, True, 2), (96, True, 2), (97, True, 3),
])
def test_spo2_scale2(v, o2, pts):
    assert p("spo2", spo2=v, on_oxygen=o2, spo2_scale=2) == pts


@pytest.mark.parametrize("v,pts", [(90, 3), (91, 2), (100, 2), (101, 1), (110, 1), (111, 0), (219, 0), (220, 3)])
def test_sbp_bands(v, pts):
    assert p("sbp", sbp=v) == pts


@pytest.mark.parametrize("v,pts", [(40, 3), (41, 1), (50, 1), (51, 0), (90, 0), (91, 1), (110, 1), (111, 2), (130, 2), (131, 3)])
def test_pulse_bands(v, pts):
    assert p("pulse", pulse=v) == pts


@pytest.mark.parametrize("v,pts", [(35.0, 3), (35.1, 1), (36.0, 1), (36.1, 0), (38.0, 0), (38.1, 1), (39.0, 1), (39.1, 2)])
def test_temperature_bands(v, pts):
    assert p("temperature", temp_c=v) == pts


def test_oxygen_and_consciousness():
    assert p("air_or_oxygen", on_oxygen=True) == 2
    assert p("consciousness", alert=False) == 3


def test_response_tiers():
    assert scores.news2(**{**NORMAL, "alert": False})["tier"] == "low-medium"  # single red score, total 3
    assert scores.news2(**{**NORMAL, "resp_rate": 22, "pulse": 115, "temp_c": 38.5})["score"] == 5
    assert scores.news2(**{**NORMAL, "resp_rate": 22, "pulse": 115, "temp_c": 38.5})["tier"] == "medium"
    worst = scores.news2(resp_rate=30, spo2=85, on_oxygen=True, sbp=85, pulse=140, alert=False, temp_c=34.0)
    assert worst["score"] == 20 and worst["tier"] == "high"


def test_invalid_scale():
    with pytest.raises(ValueError):
        scores.news2(**NORMAL, spo2_scale=3)


def test_news2_endpoint():
    main.API_KEY = None
    c = TestClient(main.app)
    r = c.post("/api/news2", json={**NORMAL, "alert": False})
    assert r.status_code == 200 and r.json()["score"] == 3 and "disclaimer" in r.json()
    assert c.post("/api/news2", json={**NORMAL, "spo2_scale": 3}).status_code == 422
