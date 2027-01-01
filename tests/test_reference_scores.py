"""Synthetic reference vectors for the published CURB-65 and qSOFA formulas."""

import pytest

from app import scores


# Lim et al., Thorax 2003, figure 1 (doi:10.1136/thorax.58.5.377).
@pytest.mark.parametrize("confusion", [False, True])
@pytest.mark.parametrize(("urea", "urea_point"), [(7, False), (7.01, True)])
@pytest.mark.parametrize(("resp_rate", "resp_point"), [(29, False), (30, True)])
@pytest.mark.parametrize(
    ("sbp", "dbp", "bp_point"),
    [(90, 61, False), (89, 61, True), (90, 60, True), (89, 60, True)],
    ids=["neither-low", "systolic-only", "diastolic-only", "both-low"],
)
@pytest.mark.parametrize(("age", "age_point"), [(64, False), (65, True)])
def test_curb65_reference_vectors(
    confusion, urea, urea_point, resp_rate, resp_point, sbp, dbp, bp_point, age, age_point
):
    result = scores.curb65(confusion, urea, resp_rate, sbp, dbp, age)

    assert result["criteria"] == {
        "confusion": confusion,
        "urea_over_7": urea_point,
        "resp_rate_30_or_more": resp_point,
        "low_blood_pressure": bp_point,
        "age_65_or_more": age_point,
    }
    assert result["score"] == confusion + urea_point + resp_point + bp_point + age_point
    assert result["max_score"] == 5


# Singer et al., JAMA 2016, box 4 (doi:10.1001/jama.2016.0287).
@pytest.mark.parametrize(("resp_rate", "resp_point"), [(21, False), (22, True)])
@pytest.mark.parametrize("altered_mentation", [False, True])
@pytest.mark.parametrize(("sbp", "sbp_point"), [(101, False), (100, True)])
def test_qsofa_reference_vectors(resp_rate, resp_point, altered_mentation, sbp, sbp_point):
    result = scores.qsofa(resp_rate, altered_mentation, sbp)

    assert result["criteria"] == {
        "resp_rate_22_or_more": resp_point,
        "altered_mentation": altered_mentation,
        "sbp_100_or_less": sbp_point,
    }
    assert result["score"] == resp_point + altered_mentation + sbp_point
    assert result["max_score"] == 3
