import json
import re
from itertools import combinations, product
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, ranges, scores

# Values either side of every published cut-off, plus the ends of the accepted range.
CURB65_VALUES = {
    "confusion": (False, True),
    "urea_mmol_l": (0, 7, 7.1, 100),
    "resp_rate": (0, 29, 30, 100),
    "sbp": (30, 89, 89.9, 90, 300),
    "dbp": (10, 60, 61, 89, 90, 200),
    "age": (0, 64, 65, 130),
}
QSOFA_VALUES = {
    "resp_rate": (0, 21, 22, 100),
    "altered_mentation": (False, True),
    "sbp": (30, 100, 101, 300),
}
CASES = [
    (scores.curb65, ranges.curb65_range, CURB65_VALUES),
    (scores.qsofa, ranges.qsofa_range, QSOFA_VALUES),
]
CASE_IDS = ["curb65", "qsofa"]
NORMAL_CURB65 = {"confusion": False, "urea_mmol_l": 5, "resp_rate": 18, "sbp": 120, "dbp": 80, "age": 40}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "API_KEY", None)
    return TestClient(main.app)


# Hand-worked from the published criteria: inputs, lowest, highest, possible tiers.
@pytest.mark.parametrize(
    "known, lowest, highest, tiers",
    [
        ({}, 0, 5, ["low", "moderate", "high"]),
        # Urea pending. Age 70 gives 1; urea may add 1.
        ({**NORMAL_CURB65, "age": 70, "urea_mmol_l": None}, 1, 2, ["low", "moderate"]),
        # Urea pending, nothing else met: low either way.
        ({**NORMAL_CURB65, "urea_mmol_l": None}, 0, 1, ["low"]),
        # Confusion, RR 30 and age 65 give 3: high whatever the urea.
        ({**NORMAL_CURB65, "confusion": True, "resp_rate": 30, "age": 65, "urea_mmol_l": None}, 3, 4, ["high"]),
        # Diastolic missing: systolic 120 does not rule out diastolic <= 60.
        ({**NORMAL_CURB65, "dbp": None}, 0, 1, ["low"]),
        # Diastolic missing but systolic 89 already meets the criterion.
        ({**NORMAL_CURB65, "sbp": 89, "dbp": None}, 1, 1, ["low"]),
        # Both pressures missing are one criterion, so at most 1 point.
        ({**NORMAL_CURB65, "sbp": None, "dbp": None}, 0, 1, ["low"]),
        # Systolic missing: it must be above diastolic, so below 90 is possible at 89 but not at 90.
        ({**NORMAL_CURB65, "sbp": None, "dbp": 89}, 0, 1, ["low"]),
        ({**NORMAL_CURB65, "sbp": None, "dbp": 90}, 0, 0, ["low"]),
        # That settles the tier: age and urea give 2, and no third point is possible.
        ({**NORMAL_CURB65, "sbp": None, "dbp": 90, "age": 65, "urea_mmol_l": 7.1}, 2, 2, ["moderate"]),
    ],
)
def test_curb65_reference_vectors(known, lowest, highest, tiers):
    result = ranges.curb65_range(**known)
    assert (result["lowest_score"], result["highest_score"]) == (lowest, highest)
    assert result["possible_tiers"] == tiers


@pytest.mark.parametrize(
    "known, lowest, highest, tiers",
    [
        ({}, 0, 3, ["low", "high"]),
        # Mentation not recorded: one point known, a second would make the screen positive.
        ({"resp_rate": 22, "sbp": 101}, 1, 2, ["low", "high"]),
        # Two points known: positive whatever the mentation.
        ({"resp_rate": 22, "sbp": 100}, 2, 3, ["high"]),
        # No points known and one input missing: cannot reach 2.
        ({"resp_rate": 21, "sbp": 101}, 0, 1, ["low"]),
    ],
)
def test_qsofa_reference_vectors(known, lowest, highest, tiers):
    result = ranges.qsofa_range(**known)
    assert (result["lowest_score"], result["highest_score"]) == (lowest, highest)
    assert result["possible_tiers"] == tiers


@pytest.mark.parametrize("score, score_range, values", CASES, ids=CASE_IDS)
def test_range_equals_every_outcome_the_missing_inputs_allow(score, score_range, values):
    """For every subset of missing inputs, compare with brute force over all cut-offs."""
    names = list(values)
    combos = [dict(zip(names, combo)) for combo in product(*values.values())]
    possible = [c for c in combos if "dbp" not in c or c["sbp"] > c["dbp"]]
    outcomes = {tuple(c.values()): score(**c) for c in possible}
    for size in range(len(names) + 1):
        for missing in combinations(names, size):
            known = [i for i, name in enumerate(names) if name not in missing]
            groups = {}
            for combo, outcome in outcomes.items():
                groups.setdefault(tuple(combo[i] for i in known), []).append(outcome)
            for key, group in groups.items():
                result = score_range(**{names[i]: value for i, value in zip(known, key)})
                points = [outcome["score"] for outcome in group]
                assert result["missing"] == list(missing)
                assert (result["lowest_score"], result["highest_score"]) == (min(points), max(points))
                assert set(result["possible_tiers"]) == {outcome["tier"] for outcome in group}
                for name, met in result["criteria"].items():
                    seen = {outcome["criteria"][name] for outcome in group}
                    assert met == (seen.pop() if len(seen) == 1 else None)


@pytest.mark.parametrize("sbp, dbp", [(70, 120), (80, 80)])
def test_impossible_blood_pressure_is_an_error_even_when_other_inputs_are_missing(client, sbp, dbp):
    with pytest.raises(ValueError, match="sbp: must be higher than dbp"):
        ranges.curb65_range(sbp=sbp, dbp=dbp)
    response = client.post("/api/curb65/range", json={"sbp": sbp, "dbp": dbp})
    assert response.status_code == 422
    assert "sbp" in response.json()["detail"] and "dbp" in response.json()["detail"]


def test_tier_and_hint_are_withheld_until_settled():
    open_case = ranges.qsofa_range(resp_rate=22, sbp=120)
    assert open_case["tier"] is None and open_case["hint"] is None
    settled = ranges.qsofa_range(resp_rate=22, sbp=100)
    assert settled["complete"] is False
    assert settled["tier"] == "high" and settled["hint"].startswith("Positive screen")


@pytest.mark.parametrize("score, score_range, values", CASES, ids=CASE_IDS)
def test_complete_inputs_give_the_ordinary_score(score, score_range, values):
    inputs = {name: options[-1] for name, options in values.items()}
    expected, result = score(**inputs), score_range(**inputs)
    assert result["complete"] is True and result["missing"] == []
    assert result["lowest_score"] == result["highest_score"] == expected["score"]
    for field in ("tier", "hint", "criteria", "max_score"):
        assert result[field] == expected[field]


@pytest.mark.parametrize(
    "bad",
    [
        {"resp_rate": float("nan")},
        {"resp_rate": float("inf")},
        {"resp_rate": -1},
        {"resp_rate": True},
        {"resp_rate": "22"},
        {"sbp": 20},
        {"altered_mentation": 1},
        {"altered_mentation": "no"},
    ],
)
def test_unusable_values_are_errors_not_missing(bad):
    with pytest.raises(ValueError, match=next(iter(bad))):
        ranges.qsofa_range(**bad)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), True, "22"])
def test_message_separates_a_non_number_from_a_number_out_of_range(bad):
    with pytest.raises(ValueError, match="resp_rate: must be a finite number or None"):
        ranges.qsofa_range(resp_rate=bad)
    with pytest.raises(ValueError, match="resp_rate: must be between 0 and 100"):
        ranges.qsofa_range(resp_rate=101)


@pytest.mark.parametrize(
    "strict, partial",
    [(main.Curb65In, main.Curb65RangeIn), (main.QsofaIn, main.QsofaRangeIn)],
    ids=CASE_IDS,
)
def test_accepted_ranges_match_the_score_endpoints(strict, partial):
    def limits(model, name):
        schema = model.model_json_schema()["properties"][name]
        schema = next((s for s in schema.get("anyOf", []) if s["type"] != "null"), schema)
        return (schema["minimum"], schema["maximum"]) if schema["type"] == "number" else None

    assert set(strict.model_fields) == set(partial.model_fields)
    for name in strict.model_fields:
        assert limits(strict, name) == limits(partial, name) == ranges.LIMITS.get(name)


def test_documented_example_is_the_real_response(client):
    text = (Path(__file__).parents[1] / "docs" / "score-ranges.md").read_text()
    request, expected = (json.loads(block) for block in re.findall(r"```json\n(.*?)```", text, re.S))
    response = client.post("/api/curb65/range", json=request)
    assert response.status_code == 200
    body = response.json()
    assert body.pop("disclaimer") == main.DISCLAIMER
    assert body.pop("provenance")["score_id"] == "curb65"
    assert body == expected


def test_null_and_omitted_mean_the_same(client):
    omitted = client.post("/api/qsofa/range", json={"resp_rate": 22})
    null = client.post("/api/qsofa/range", json={"resp_rate": 22, "sbp": None, "altered_mentation": None})
    assert omitted.status_code == 200 and omitted.json() == null.json()


@pytest.mark.parametrize("body", ['{"respiratory_rate": 22}', '{"resp_rate": true}', '{"resp_rate": NaN}', '{"resp_rate": 1e999}', '{"sbp": 20}'])
def test_endpoint_rejects_unusable_input(client, body):
    # Without this header FastAPI rejects any body, whatever it contains.
    response = client.post("/api/qsofa/range", content=body, headers={"content-type": "application/json"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][0] == "body"


@pytest.mark.parametrize("path", ["/api/curb65/range", "/api/qsofa/range"])
def test_range_endpoints_require_the_api_key(client, monkeypatch, path):
    monkeypatch.setattr(main, "API_KEY", "k")
    assert client.post(path, json={}).status_code == 401
    assert client.post(path, json={}, headers={"x-api-key": "k"}).status_code == 200


def test_score_endpoints_still_require_every_input(client):
    assert client.post("/api/qsofa", json={"resp_rate": 22, "sbp": 100}).status_code == 422
