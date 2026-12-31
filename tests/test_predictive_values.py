"""PPV and NPV by event rate, checked against published and hand-worked numbers."""

import pytest

from app.predictive_values import (
    ASSUMPTION,
    format_share,
    format_table,
    main,
    npv_at,
    ppv_at,
    rates_from_counts,
)


def test_altman_bland_liver_scan_at_prevalence_one_quarter():
    # Counts: BMJ 1994;308:1552. Predictive values at 0.25: BMJ 1994;309:102.
    scan = rates_from_counts(tp=231, fp=32, tn=54, fn=27)
    assert round(scan["sensitivity"], 2) == 0.90
    assert round(scan["specificity"], 2) == 0.63
    assert round(ppv_at(scan["sensitivity"], scan["specificity"], 0.25), 2) == 0.45
    assert round(npv_at(scan["sensitivity"], scan["specificity"], 0.25), 2) == 0.95


@pytest.mark.parametrize("tp,fp,tn,fn", [(231, 32, 54, 27), (46, 25, 29, 0), (3, 40, 900, 7)])
def test_own_event_rate_gives_back_the_two_by_two_table(tp, fp, tn, fn):
    s = rates_from_counts(tp, fp, tn, fn)
    assert ppv_at(**s) == pytest.approx(tp / (tp + fp))
    assert npv_at(**s) == pytest.approx(tn / (tn + fn))


# Worked by hand per 1000 patients: sensitivity 80%, specificity 90%.
@pytest.mark.parametrize(
    "rate,right_alerts,false_alerts,right_silences,missed",
    [(0.5, 400, 50, 450, 100), (0.1, 80, 90, 810, 20), (0.01, 8, 99, 891, 2)],
)
def test_hand_worked_counts(rate, right_alerts, false_alerts, right_silences, missed):
    assert ppv_at(0.8, 0.9, rate) == pytest.approx(right_alerts / (right_alerts + false_alerts))
    assert npv_at(0.8, 0.9, rate) == pytest.approx(right_silences / (right_silences + missed))


def test_event_rate_of_zero_and_one():
    assert ppv_at(0.8, 0.9, 0) == 0 and npv_at(0.8, 0.9, 0) == 1
    assert ppv_at(0.8, 0.9, 1) == 1 and npv_at(0.8, 0.9, 1) == 0


def test_undefined_instead_of_dividing_by_zero():
    assert ppv_at(0, 1, 0.1) is None  # never alerts
    assert npv_at(1, 0, 0.1) is None  # always alerts
    assert ppv_at(0.8, 1, 0) is None  # no events and no false alerts
    assert npv_at(1, 0.9, 1) is None  # all events, all caught
    assert "| 10.0% | not defined | 90.0% |" in format_table(0, 1, [0.1])


@pytest.mark.parametrize("func", [ppv_at, npv_at])
@pytest.mark.parametrize("position", [0, 1, 2])
@pytest.mark.parametrize(
    "bad,error",
    [(46, ValueError), (-0.1, ValueError), (float("nan"), ValueError), (float("inf"), ValueError),
     (True, TypeError), ("0.5", TypeError), (None, TypeError)],
)
def test_refuses_values_that_are_not_proportions(func, position, bad, error):
    values = [0.8, 0.9, 0.1]
    values[position] = bad
    with pytest.raises(error):
        func(*values)


@pytest.mark.parametrize(
    "counts,error",
    [((-1, 1, 1, 2), ValueError), ((0, 5, 5, 0), ValueError), ((5, 0, 0, 5), ValueError),
     ((1.5, 1, 1, 1), TypeError), ((True, 1, 1, 1), TypeError)],
)
def test_refuses_unusable_counts(counts, error):
    with pytest.raises(error):
        rates_from_counts(*counts)


def test_display_never_rounds_an_imperfect_result_to_perfect():
    assert format_share(0.99999) == ">99.9%"
    assert format_share(0.00001) == "<0.1%"
    assert format_share(1.0) == "100.0%" and format_share(0.0) == "0.0%"


def test_table_always_states_its_assumption():
    assert format_table(0.8, 0.9, [0.1]).endswith(ASSUMPTION)


def test_command_line(capsys):
    main(["--tp", "80", "--fp", "90", "--tn", "810", "--fn", "20", "--rates", "0.01"])
    out = capsys.readouterr().out
    assert "Sensitivity 80.0%, specificity 90.0%" in out
    assert "| 10.0% | 47.1% | 97.6% |" in out
    assert "| 1.0% | 7.5% | 99.8% |" in out
    assert ASSUMPTION in out


def test_command_line_refuses_a_percentage(capsys):
    with pytest.raises(SystemExit) as stop:
        main(["--tp", "8", "--fp", "9", "--tn", "81", "--fn", "2", "--rates", "5"])
    assert stop.value.code == 2
    assert "not a percentage" in capsys.readouterr().err
