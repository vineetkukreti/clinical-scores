"""Published thresholds, checked on both sides and in every combination.

Expected values come from the cited papers' criteria (see docs/scores.md), written
out here as literals and not derived from the code under test.
"""

from itertools import product

import pytest

from app import scores

# These functions accept fractional inputs, so each cut-off is also checked 0.1 away from the
# published number: "30 or more" is not met by 29.9.
# Lim et al. 2003: (inputs just missing the criterion, inputs just meeting it)
CURB65 = [
    ([{"confusion": False}], [{"confusion": True}]),
    ([{"urea_mmol_l": 7}], [{"urea_mmol_l": 7.1}]),
    ([{"resp_rate": 29}, {"resp_rate": 29.9}], [{"resp_rate": 30}]),
    (
        [{"sbp": 90, "dbp": 61}, {"sbp": 90, "dbp": 60.1}],
        # either or both: one point
        [{"sbp": 89, "dbp": 61}, {"sbp": 89.9, "dbp": 61}, {"sbp": 90, "dbp": 60}, {"sbp": 89, "dbp": 60}],
    ),
    ([{"age": 64}, {"age": 64.9}], [{"age": 65}]),
]
CURB65_TIERS = {0: "low", 1: "low", 2: "moderate", 3: "high", 4: "high", 5: "high"}

# Singer et al. 2016, Seymour et al. 2016
QSOFA = [
    ([{"resp_rate": 21}, {"resp_rate": 21.9}], [{"resp_rate": 22}]),
    ([{"altered_mentation": False}], [{"altered_mentation": True}]),
    ([{"sbp": 101}, {"sbp": 100.1}], [{"sbp": 100}]),
]
QSOFA_TIERS = {0: "low", 1: "low", 2: "high", 3: "high"}


def combinations(criteria):
    """Yield (inputs, points) for every mix of met and unmet criteria."""
    options = [[(i, 0) for i in unmet] + [(i, 1) for i in met] for unmet, met in criteria]
    for combo in product(*options):
        yield {k: v for inputs, _ in combo for k, v in inputs.items()}, sum(p for _, p in combo)


@pytest.mark.parametrize(
    "func,criteria,tiers", [(scores.curb65, CURB65, CURB65_TIERS), (scores.qsofa, QSOFA, QSOFA_TIERS)]
)
def test_every_combination_of_threshold_edges(func, criteria, tiers):
    seen = set()
    for inputs, points in combinations(criteria):
        result = func(**inputs)
        assert (result["score"], result["tier"]) == (points, tiers[points]), inputs
        assert result["max_score"] == len(criteria)
        seen.add(points)
    assert seen == set(tiers)


# WHO TRS 894. At a height of 100 cm, BMI equals the weight in kg.
@pytest.mark.parametrize(
    "value,category",
    [(18.49, "underweight"), (18.5, "normal"), (24.99, "normal"), (25, "overweight"), (29.99, "overweight"), (30, "obese")],
)
def test_bmi_category_edges(value, category):
    assert scores.bmi(value, 100)["category"] == category


def test_bmi_category_uses_unrounded_value():
    assert scores.bmi(24.98, 100) == {"bmi": 25.0, "category": "normal"}
