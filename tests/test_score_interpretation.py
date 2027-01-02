"""Synthetic reference vectors for score interpretations and API hint wording."""

import pytest

from app import scores


# Lim et al., Thorax 2003, CURB-65 management groups.
# https://doi.org/10.1136/thorax.58.5.377
CURB_LOW_HINT = "Consider home treatment"
CURB_MODERATE_HINT = "Consider short inpatient stay or hospital-supervised care"
CURB_HIGH_HINT = "Manage as severe pneumonia; consider critical care review"


@pytest.mark.parametrize(
    ("observations", "total", "tier", "hint"),
    [
        ((False, 5, 18, 120, 80, 40), 0, "low", CURB_LOW_HINT),
        ((False, 5, 18, 120, 80, 70), 1, "low", CURB_LOW_HINT),
        ((False, 9, 18, 120, 80, 70), 2, "moderate", CURB_MODERATE_HINT),
        ((False, 9, 32, 120, 80, 70), 3, "high", CURB_HIGH_HINT),
        ((True, 9, 32, 120, 80, 70), 4, "high", CURB_HIGH_HINT),
        ((True, 9, 32, 85, 55, 70), 5, "high", CURB_HIGH_HINT),
    ],
)
def test_curb65_interpretation(observations, total, tier, hint):
    result = scores.curb65(*observations)

    assert (result["score"], result["tier"], result["hint"]) == (total, tier, hint)


# Singer et al., JAMA 2016, Sepsis-3, Box 4 and qSOFA discussion.
# https://pmc.ncbi.nlm.nih.gov/articles/PMC4968574/
QSOFA_NEGATIVE_HINT = "Negative screen; this does not exclude sepsis"
QSOFA_POSITIVE_HINT = "Positive screen: assess for organ dysfunction and sepsis"


@pytest.mark.parametrize(
    ("observations", "total", "tier", "hint"),
    [
        ((18, False, 120), 0, "low", QSOFA_NEGATIVE_HINT),
        ((24, False, 120), 1, "low", QSOFA_NEGATIVE_HINT),
        ((24, True, 120), 2, "high", QSOFA_POSITIVE_HINT),
        ((24, True, 90), 3, "high", QSOFA_POSITIVE_HINT),
    ],
)
def test_qsofa_interpretation(observations, total, tier, hint):
    result = scores.qsofa(*observations)

    assert (result["score"], result["tier"], result["hint"]) == (total, tier, hint)


# WHO adult BMI categories.
# https://www.who.int/docs/default-source/nutritionlibrary/events/9789241505529-eng.pdf#page=11
@pytest.mark.parametrize(
    ("unrounded_bmi", "displayed_bmi", "category"),
    [
        (18.49, 18.5, "underweight"),
        (18.50, 18.5, "normal"),
        (18.51, 18.5, "normal"),
        (24.99, 25.0, "normal"),
        (25.00, 25.0, "overweight"),
        (25.01, 25.0, "overweight"),
        (29.99, 30.0, "overweight"),
        (30.00, 30.0, "obese"),
        (30.01, 30.0, "obese"),
    ],
)
def test_bmi_category_at_cutoff(unrounded_bmi, displayed_bmi, category):
    # At 2 m, weight / 4 gives the reference BMI exactly.
    result = scores.bmi(weight_kg=4 * unrounded_bmi, height_cm=200)

    assert result == {"bmi": displayed_bmi, "category": category}
