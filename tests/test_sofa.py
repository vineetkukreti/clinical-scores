"""Reference test vectors and validation tests for the classic SOFA score.

All reference vectors are synthetic test cases constructed directly from the
published SOFA tables in Vincent et al. (Intensive Care Med 1996;22:707-710)
and Sepsis-3 Table 1 in Singer et al. (JAMA 2016;315:801-810).
"""

from __future__ import annotations

import math

import pytest
from fastapi.testclient import TestClient

from app import main, sofa


@pytest.mark.parametrize(
    ("pf", "support", "expected_score", "expected_capped"),
    [
        (500.0, False, 0, False),
        (400.0, False, 0, False),
        (400.0, True, 0, False),
        (399.9, False, 1, False),
        (300.0, False, 1, False),
        (300.0, True, 1, False),
        (299.9, False, 2, False),
        (200.0, False, 2, False),
        (200.0, True, 2, False),
        # Vincent 1996 / Sepsis-3 Table 1: scores 3 & 4 require respiratory support
        (199.9, False, 2, True),
        (100.0, False, 2, True),
        (99.9, False, 2, True),
        (50.0, False, 2, True),
        (199.9, True, 3, False),
        (100.0, True, 3, False),
        (99.9, True, 4, False),
        (50.0, True, 4, False),
    ],
)
def test_respiration_boundaries_and_support_cap(
    pf: float,
    support: bool,
    expected_score: int,
    expected_capped: bool,
):
    res = sofa.score_respiration(pf, support)
    assert res["score"] == expected_score
    assert res["capped_without_respiratory_support"] is expected_capped


@pytest.mark.parametrize(
    ("platelets", "expected_score"),
    [
        (250.0, 0),
        (150.0, 0),
        (149.9, 1),
        (100.0, 1),
        (99.9, 2),
        (50.0, 2),
        (49.9, 3),
        (20.0, 3),
        (19.9, 4),
        (0.0, 4),
    ],
)
def test_coagulation_boundaries(platelets: float, expected_score: int):
    assert sofa.score_coagulation(platelets)["score"] == expected_score


@pytest.mark.parametrize(
    ("bilirubin", "expected_score"),
    [
        (0.0, 0),
        (1.19, 0),
        (1.2, 1),
        (1.9, 1),
        (1.95, 1),  # continuous interval resolves Vincent 1996 Table 3 1.9-2.0 gap
        (1.99, 1),
        (2.0, 2),
        (5.9, 2),
        (5.95, 2),  # continuous interval resolves 5.9-6.0 gap
        (5.99, 2),
        (6.0, 3),
        (11.9, 3),
        (11.95, 3),  # continuous interval resolves 11.9-12.0 gap
        (11.99, 3),
        (12.0, 4),
        (12.1, 4),
    ],
)
def test_liver_boundaries_and_table3_gaps(bilirubin: float, expected_score: int):
    assert sofa.score_liver(bilirubin)["score"] == expected_score


@pytest.mark.parametrize(
    ("kwargs", "expected_score"),
    [
        ({"map_mmhg": 80.0}, 0),
        ({"map_mmhg": 70.0}, 0),
        ({"map_mmhg": 69.9}, 1),
        ({"map_mmhg": 55.0}, 1),
        ({"map_mmhg": 80.0, "dopamine_mcg_kg_min": 0.1}, 2),
        ({"map_mmhg": 80.0, "dopamine_mcg_kg_min": 5.0}, 2),
        ({"map_mmhg": 80.0, "dobutamine_any": True}, 2),
        ({"map_mmhg": 55.0, "dobutamine_any": True}, 2),
        ({"map_mmhg": 80.0, "dopamine_mcg_kg_min": 5.01}, 3),
        ({"map_mmhg": 80.0, "dopamine_mcg_kg_min": 15.0}, 3),
        ({"map_mmhg": 80.0, "epinephrine_mcg_kg_min": 0.01}, 3),
        ({"map_mmhg": 80.0, "epinephrine_mcg_kg_min": 0.1}, 3),
        ({"map_mmhg": 80.0, "norepinephrine_mcg_kg_min": 0.01}, 3),
        ({"map_mmhg": 80.0, "norepinephrine_mcg_kg_min": 0.1}, 3),
        ({"map_mmhg": 80.0, "dopamine_mcg_kg_min": 15.01}, 4),
        ({"map_mmhg": 80.0, "epinephrine_mcg_kg_min": 0.11}, 4),
        ({"map_mmhg": 80.0, "norepinephrine_mcg_kg_min": 0.11}, 4),
        # Multi-agent precedence: highest tier wins
        ({"map_mmhg": 85.0, "dobutamine_any": True, "norepinephrine_mcg_kg_min": 0.05}, 3),
        ({"map_mmhg": 85.0, "dopamine_mcg_kg_min": 4.0, "epinephrine_mcg_kg_min": 0.2}, 4),
        ({"map_mmhg": 60.0, "dopamine_mcg_kg_min": 10.0, "norepinephrine_mcg_kg_min": 0.15}, 4),
    ],
)
def test_cardiovascular_boundaries_and_precedence(kwargs: dict, expected_score: int):
    assert sofa.score_cardiovascular(**kwargs)["score"] == expected_score


@pytest.mark.parametrize(
    ("gcs", "expected_score"),
    [
        (15, 0),
        (14, 1),
        (13, 1),
        (12, 2),
        (11, 2),
        (10, 2),
        (9, 3),
        (8, 3),
        (7, 3),
        (6, 3),
        (5, 4),
        (4, 4),
        (3, 4),
    ],
)
def test_cns_all_valid_gcs_values(gcs: int, expected_score: int):
    assert sofa.score_cns(gcs)["score"] == expected_score


@pytest.mark.parametrize(
    ("creatinine", "urine_output", "expected_score", "expected_uo_evaluated"),
    [
        (0.8, None, 0, False),
        (1.19, None, 0, False),
        (1.2, None, 1, False),
        (1.95, None, 1, False),
        (2.0, None, 2, False),
        (3.45, None, 2, False),
        (3.5, None, 3, False),
        (4.95, None, 3, False),
        (5.0, None, 4, False),
        # Urine output overrides normal creatinine
        (0.8, 500.0, 0, True),
        (0.8, 499.9, 3, True),
        (0.8, 200.0, 3, True),
        (0.8, 199.9, 4, True),
        (0.8, 0.0, 4, True),
        # High creatinine overrides adequate urine output
        (2.5, 1500.0, 2, True),
        (5.2, 1200.0, 4, True),
        # Tied high tiers report both criteria
        (4.0, 350.0, 3, True),
        (6.0, 100.0, 4, True),
    ],
)
def test_renal_creatinine_and_urine_output_dominance(
    creatinine: float,
    urine_output: float | None,
    expected_score: int,
    expected_uo_evaluated: bool,
):
    res = sofa.score_renal(creatinine, urine_output)
    assert res["score"] == expected_score
    assert res["urine_output_evaluated"] is expected_uo_evaluated


def test_renal_tied_criteria_mentions_both():
    tied = sofa.score_renal(6.0, 100.0)
    assert tied["score"] == 4
    assert "Creatinine" in tied["criterion"] and "Urine output" in tied["criterion"]


def test_sofa_composite_vectors_and_baseline_delta():
    # All-normal synthetic case -> 0/24, no baseline assumed silently
    normal = sofa.sofa(
        pao2_fio2_mmhg=450,
        respiratory_support=False,
        platelets_x10e3_ul=220,
        bilirubin_mg_dl=0.7,
        map_mmhg=80,
        gcs=15,
        creatinine_mg_dl=0.9,
        urine_output_ml_day=1400,
    )
    assert normal["score"] == 0
    assert normal["max_score"] == 24
    assert all(sub["score"] == 0 for sub in normal["subscores"].values())
    assert normal["baseline_sofa"] is None
    assert normal["delta_from_baseline"] is None
    assert normal["sepsis3_organ_dysfunction"] is None

    # Moderate multi-organ dysfunction: resp 2 + coag 1 + liver 1 + cv 2 + cns 1 + renal 2 = 9
    moderate = sofa.sofa(
        pao2_fio2_mmhg=240,
        respiratory_support=False,
        platelets_x10e3_ul=120,
        bilirubin_mg_dl=1.5,
        map_mmhg=72,
        dobutamine_any=True,
        gcs=14,
        creatinine_mg_dl=2.4,
        baseline_sofa=0,
    )
    assert moderate["score"] == 9
    assert moderate["delta_from_baseline"] == 9
    assert moderate["sepsis3_organ_dysfunction"] is True

    # Preexisting organ dysfunction: baseline 4, current 5 -> delta +1 (below Sepsis-3 >=2)
    chronic_stable = sofa.sofa(
        pao2_fio2_mmhg=250,
        respiratory_support=False,
        platelets_x10e3_ul=120,
        bilirubin_mg_dl=1.5,
        map_mmhg=65,
        gcs=15,
        creatinine_mg_dl=0.9,
        baseline_sofa=4,
    )
    assert chronic_stable["score"] == 5
    assert chronic_stable["delta_from_baseline"] == 1
    assert chronic_stable["sepsis3_organ_dysfunction"] is False

    # Preexisting organ dysfunction: baseline 4, current 6 -> delta +2 (meets Sepsis-3 >=2)
    chronic_worse = sofa.sofa(
        pao2_fio2_mmhg=250,
        respiratory_support=False,
        platelets_x10e3_ul=120,
        bilirubin_mg_dl=1.5,
        map_mmhg=65,
        gcs=14,
        creatinine_mg_dl=0.9,
        baseline_sofa=4,
    )
    assert chronic_worse["score"] == 6
    assert chronic_worse["delta_from_baseline"] == 2
    assert chronic_worse["sepsis3_organ_dysfunction"] is True

    # Maximal organ failure across all 6 systems -> 24/24
    maximal = sofa.sofa(
        pao2_fio2_mmhg=80,
        respiratory_support=True,
        platelets_x10e3_ul=15,
        bilirubin_mg_dl=14.0,
        map_mmhg=55,
        norepinephrine_mcg_kg_min=0.3,
        gcs=3,
        creatinine_mg_dl=6.0,
        urine_output_ml_day=100,
        baseline_sofa=0,
    )
    assert maximal["score"] == 24
    assert all(sub["score"] == 4 for sub in maximal["subscores"].values())
    assert maximal["delta_from_baseline"] == 24
    assert maximal["sepsis3_organ_dysfunction"] is True


def test_sofa_citations_and_immutability():
    res = sofa.sofa(
        pao2_fio2_mmhg=420,
        respiratory_support=False,
        platelets_x10e3_ul=200,
        bilirubin_mg_dl=0.8,
        map_mmhg=75,
        gcs=15,
        creatinine_mg_dl=0.9,
    )
    assert res["rule_version"] == "SOFA-1996/Sepsis-3-2016"
    urls = {c["url"] for c in res["citations"]}
    assert "https://doi.org/10.1007/BF01709751" in urls
    assert "https://doi.org/10.1001/jama.2016.0287" in urls
    assert any("SOFA-2" in note for note in res["notes"])

    # Mutating returned lists/dicts must not corrupt module constants
    res["citations"][0]["year"] = 1900
    res["notes"].append("mutated")
    assert sofa.CITATIONS[0]["year"] == 1996
    assert "mutated" not in sofa.FORMULA_NOTES


def _valid_kwargs() -> dict:
    return {
        "pao2_fio2_mmhg": 420.0,
        "respiratory_support": False,
        "platelets_x10e3_ul": 200.0,
        "bilirubin_mg_dl": 0.8,
        "map_mmhg": 75.0,
        "gcs": 15,
        "creatinine_mg_dl": 0.9,
    }


@pytest.mark.parametrize(
    "override",
    [
        {"pao2_fio2_mmhg": 0},
        {"pao2_fio2_mmhg": -10},
        {"pao2_fio2_mmhg": math.nan},
        {"pao2_fio2_mmhg": math.inf},
        {"pao2_fio2_mmhg": True},
        {"respiratory_support": 1},
        {"platelets_x10e3_ul": -1},
        {"platelets_x10e3_ul": False},
        {"bilirubin_mg_dl": -0.1},
        {"map_mmhg": 0},
        {"map_mmhg": math.nan},
        {"gcs": 2},
        {"gcs": 16},
        {"gcs": 14.5},
        {"gcs": True},
        {"creatinine_mg_dl": -0.5},
        {"dopamine_mcg_kg_min": -1.0},
        {"dobutamine_any": 1},
        {"epinephrine_mcg_kg_min": -0.1},
        {"norepinephrine_mcg_kg_min": math.inf},
        {"urine_output_ml_day": -10},
        {"urine_output_ml_day": True},
        {"baseline_sofa": -1},
        {"baseline_sofa": 25},
        {"baseline_sofa": 1.5},
        {"baseline_sofa": False},
    ],
)
def test_pure_function_rejects_invalid_types_and_bounds(override: dict):
    kwargs = {**_valid_kwargs(), **override}
    with pytest.raises(ValueError):
        sofa.sofa(**kwargs)


def test_api_sofa_success_and_disclaimer(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", None)
    client = TestClient(main.app)
    payload = {
        "pao2_fio2_mmhg": 150,
        "respiratory_support": False,
        "platelets_x10e3_ul": 90,
        "bilirubin_mg_dl": 2.1,
        "map_mmhg": 68,
        "gcs": 13,
        "creatinine_mg_dl": 1.0,
        "urine_output_ml_day": 350,
        "baseline_sofa": 1,
    }
    resp = client.post("/api/sofa", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    # resp 2 (capped without support) + coag 2 + liver 2 + cv 1 + cns 1 + renal 3 (urine) = 11
    assert data["score"] == 11
    assert data["max_score"] == 24
    assert data["subscores"]["respiration"]["capped_without_respiratory_support"] is True
    assert data["subscores"]["renal"]["score"] == 3
    assert data["delta_from_baseline"] == 10
    assert data["sepsis3_organ_dysfunction"] is True
    assert data["disclaimer"] == main.DISCLAIMER
    assert len(data["citations"]) == 2


@pytest.mark.parametrize(
    "bad_payload",
    [
        # Missing respiratory_support must be rejected, never silently defaulted
        {k: v for k, v in _valid_kwargs().items() if k != "respiratory_support"},
        # Unknown extra field rejected
        {**_valid_kwargs(), "unknown_field": 1},
        # Boolean rejected for numeric and integer fields
        {**_valid_kwargs(), "gcs": True},
        {**_valid_kwargs(), "map_mmhg": True},
        {**_valid_kwargs(), "platelets_x10e3_ul": False},
        {**_valid_kwargs(), "baseline_sofa": True},
        # Non-bool rejected for StrictBool fields
        {**_valid_kwargs(), "respiratory_support": 1},
        {**_valid_kwargs(), "dobutamine_any": "yes"},
        # Non-integer rejected for gcs
        {**_valid_kwargs(), "gcs": 14.5},
        # Out-of-range and non-finite values rejected
        {**_valid_kwargs(), "pao2_fio2_mmhg": "NaN"},
        {**_valid_kwargs(), "map_mmhg": "Infinity"},
        {**_valid_kwargs(), "gcs": 2},
        {**_valid_kwargs(), "pao2_fio2_mmhg": 0},
        {**_valid_kwargs(), "creatinine_mg_dl": -1},
        {**_valid_kwargs(), "urine_output_ml_day": -5},
        {**_valid_kwargs(), "baseline_sofa": 25},
    ],
)
def test_api_sofa_validation(monkeypatch, bad_payload: dict):
    monkeypatch.setattr(main, "API_KEY", None)
    client = TestClient(main.app)
    resp = client.post("/api/sofa", json=bad_payload)
    assert resp.status_code == 422


def test_api_sofa_auth_health_and_ui(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", "secret-key")
    client = TestClient(main.app)

    health = client.get("/health")
    assert health.status_code == 200
    assert "sofa" in health.json()["scores"]

    payload = _valid_kwargs()
    assert client.post("/api/sofa", json=payload).status_code == 401
    assert client.post("/api/sofa", json=payload, headers={"x-api-key": "wrong"}).status_code == 401
    assert client.post("/api/sofa", json=payload, headers={"x-api-key": "secret-key"}).status_code == 200

    page = client.get("/")
    assert page.status_code == 200
    assert "/api/sofa" in page.text
    assert "SOFA (Sequential Organ Failure Assessment" in page.text
