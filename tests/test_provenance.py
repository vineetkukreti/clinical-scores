"""Every score response must say which rules produced it and where they came from."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.provenance import PROVENANCE

BODIES = {
    "news2": dict(
        resp_rate=16, spo2=98, on_oxygen=False, sbp=120, pulse=70, consciousness="alert", temperature_c=37.0
    ),
    "curb65": dict(confusion=False, urea_mmol_l=5, resp_rate=16, sbp=120, dbp=80, age=40),
    "qsofa": dict(resp_rate=16, altered_mentation=False, sbp=120),
    "mews": dict(resp_rate=12, pulse=75, sbp=120, temperature_c=37.0, avpu="alert"),
    "bmi": dict(weight_kg=70, height_cm=170),
}


def test_every_score_route_is_registered():
    routes = {r.path.removeprefix("/api/") for r in main.app.routes if r.path.startswith("/api/")}
    base = {route.removesuffix("/range") for route in routes}
    assert base == set(PROVENANCE) == set(BODIES)
    assert set(TestClient(main.app).get("/health").json()["scores"]) == base


@pytest.mark.parametrize("name", BODIES)
def test_response_carries_provenance(monkeypatch, name):
    monkeypatch.setattr(main, "API_KEY", None)
    result = TestClient(main.app).post(f"/api/{name}", json=BODIES[name]).json()
    assert result["provenance"] == {"score_id": name, **PROVENANCE[name]}
    assert result["provenance"]["version"]
    assert result["disclaimer"]


@pytest.mark.parametrize("name", ["curb65", "qsofa"])
def test_range_cites_the_score_it_is_based_on(monkeypatch, name):
    monkeypatch.setattr(main, "API_KEY", None)
    result = TestClient(main.app).post(f"/api/{name}/range", json={}).json()
    assert result["provenance"] == {"score_id": name, **PROVENANCE[name]}


@pytest.mark.parametrize("name", PROVENANCE)
def test_citations_are_identifiable_and_documented(name):
    docs = (Path(__file__).parents[1] / "docs" / "scores.md").read_text(encoding="utf-8")
    assert PROVENANCE[name]["citations"]
    for citation in PROVENANCE[name]["citations"]:
        identifiers = [citation[key] for key in ("doi", "pmid", "isbn") if citation.get(key)]
        assert identifiers
        assert all(identifier in docs for identifier in identifiers)
