"""Evaluator tests. All encounters are synthetic and worked out by hand."""

import itertools
import math
import random
import re
from decimal import Decimal
from pathlib import Path

import pytest

from app import scores
from evaluation.alert_burden import (
    Encounter,
    alert_burden,
    alert_times,
    auroc,
    auroc_by_horizon,
    to_markdown,
    wilson_interval,
)
from evaluation.inputs import Measurement, ScoredPoint, score_at


def enc(name, end, points, event=None, follow_up=None):
    return Encounter(name, 0, end, tuple(ScoredPoint(t, s) for t, s in points), event, follow_up)


# A: event at 48 h, alerts (>=2) at 20, 40 and 44 h. B: no event, one alert. C: event at 24 h, never scored
# within 6 h of it. Days at risk: 2 + 3 + 1 = 6.
COHORT = [
    enc("A", 72, [(10, 0), (20, 2), (40, 2), (44, 3), (50, 3)], event=48),
    enc("B", 72, [(12, 1), (36, 2), (60, 0)]),
    enc("C", 30, [(4, 1), (20, None)], event=24),
]


def test_hand_worked_cohort():
    six, day, three_days = alert_burden(COHORT, thresholds=[2])
    assert [r.horizon_h for r in (six, day, three_days)] == [6, 24, 72]
    for r in (six, day, three_days):
        assert (r.encounters, r.patient_days, r.events, r.alerts) == (3, 6, 2, 4)
        assert r.alerts_per_100_patient_days == pytest.approx(400 / 6)
        assert (r.events_caught, r.sensitivity) == (1, 0.5)
    assert (six.true_alerts, six.ppv_range, six.number_needed_to_evaluate_range) == (1, (0.25, 0.25), (4, 4))
    assert (day.true_alerts, day.ppv_range, day.number_needed_to_evaluate_range) == (2, (0.5, 0.5), (2, 2))
    # B leaves 36 h after its alert, so at 72 h nobody knows whether that alert was true.
    assert (six.alerts_unresolved, day.alerts_unresolved, three_days.alerts_unresolved) == (0, 0, 1)
    assert (three_days.true_alerts, three_days.ppv_range) == (3, (0.75, 1))
    assert three_days.number_needed_to_evaluate_range == pytest.approx((1, 4 / 3))
    # C's 20 h score is missing: visible at 6 h, while its 4 h score falls inside 24 h but is only 1.
    assert (six.events_without_score, six.events_below_threshold) == (1, 0)
    assert (day.events_without_score, day.events_below_threshold) == (0, 1)


def test_points_at_or_after_the_event_never_count():
    base = enc("x", 48, [(5, 0)], event=10)
    leaky = enc("x", 48, [(5, 0), (10, 3), (11, 3)], event=10)
    assert alert_burden([base], [2]) == alert_burden([leaky], [2])
    assert auroc_by_horizon([base]) == auroc_by_horizon([leaky])


@pytest.mark.parametrize("at_h, caught", [(3.9, 0), (4, 1), (9.9, 1)])
def test_horizon_boundary_is_inclusive(at_h, caught):
    assert alert_burden([enc("x", 24, [(at_h, 2)], event=10)], [2], [6])[0].events_caught == caught


def test_horizon_boundary_survives_float_rounding():
    assert 0.7 - 0.6 != 0.1 and 0.8 - 0.7 > 0.1  # the second gap is "0.1" but compares greater
    assert alert_burden([enc("x", 1, [(0.7, 2)], event=0.8)], [2], [0.1])[0].events_caught == 1


def test_refractory_period_counts_from_the_last_fired_alert():
    e = enc("x", 24, [(t, 2) for t in range(0, 12, 2)])
    assert alert_times(e, 2) == [0, 2, 4, 6, 8, 10]
    assert alert_times(e, 2, refractory_h=4) == [0, 4, 8]


def test_nothing_is_suppressed_unless_a_refractory_period_is_given():
    e = enc("x", 24, [(1, 2), (1, 2), (1.5, 2)])  # two scores can share a time
    assert alert_times(e, 2) == [1, 1, 1.5]
    assert alert_burden([e], [2], [6])[0].alerts == 3


def test_undefined_ratios_are_none_not_zero():
    quiet = alert_burden([enc("x", 24, [(1, 0)])], [2], [6])[0]
    assert (quiet.alerts_per_100_patient_days, quiet.sensitivity, quiet.sensitivity_ci95) == (0, None, None)
    assert (quiet.ppv_range, quiet.number_needed_to_evaluate_range) == (None, None)
    assert "n/a" in to_markdown([quiet])
    false_alert = alert_burden([enc("x", 24, [(1, 2)])], [2], [6])[0]
    assert (false_alert.ppv_range, false_alert.number_needed_to_evaluate_range) == ((0, 0), None)


@pytest.mark.parametrize(
    "end, follow_up, unresolved",
    [(12.9, None, 1), (13, None, 0), (12, 12.9, 1), (12, 13, 0)],  # alert at 7 h, horizon 6 h
)
def test_alert_is_unresolved_until_follow_up_covers_the_horizon(end, follow_up, unresolved):
    row = alert_burden([enc("x", end, [(7, 2)], follow_up=follow_up)], [2], [6])[0]
    assert (row.alerts, row.true_alerts, row.alerts_unresolved) == (1, 0, unresolved)
    assert row.ppv_range == (0, unresolved)


def test_unresolved_only_alerts_leave_the_upper_nne_open():
    row = alert_burden([enc("x", 8, [(5, 2), (7, 2)])], [2], [6])[0]
    assert row.number_needed_to_evaluate_range == (1, math.inf)
    assert "| 2/2 | 0.00-1.00 | >=1.0 |" in to_markdown([row])


def test_follow_up_boundary_survives_float_rounding():
    assert 0.7 - 0.6 < 0.1
    assert alert_burden([enc("x", 0.7, [(0.6, 2)])], [2], [0.1])[0].alerts_unresolved == 0


def test_an_event_settles_every_earlier_alert_even_if_follow_up_then_stops():
    # The 1 h alert is false at 6 h because the event came at 10 h; the 5 h alert is true.
    row = alert_burden([enc("x", 10, [(1, 2), (5, 2)], event=10)], [2], [6])[0]
    assert (row.alerts, row.true_alerts, row.alerts_unresolved) == (2, 1, 0)


def test_event_after_discharge_counts_without_adding_patient_days():
    row = alert_burden([enc("x", 24, [(20, 2)], event=30, follow_up=96)], [2], [24])[0]
    assert (row.true_alerts, row.events_caught, row.patient_days) == (1, 1, 1)


def test_ppv_range_contains_the_ppv_that_full_follow_up_would_give():
    rng = random.Random(2)
    full, cut = [], []
    for i in range(300):
        stay = rng.uniform(4, 24)
        points = [(t, rng.randint(0, 3)) for t in range(int(stay) + 1)]
        event = rng.choice([None, rng.uniform(1, 76)])  # no stay plus 72 h ends before 76 h
        full.append(enc(str(i), stay, points, event, follow_up=stay + 72))
        cut.append(enc(str(i), stay, points, event if event is not None and event <= stay else None))
    for complete, partial in zip(alert_burden(full, [2]), alert_burden(cut, [2])):
        assert complete.alerts == partial.alerts
        assert complete.alerts_unresolved == 0
        assert complete.ppv_range[0] == complete.ppv_range[1]
        low, high = partial.ppv_range
        assert low < complete.ppv_range[0] < high


def test_missed_event_is_reported_as_silenced_when_an_earlier_alert_suppressed_it():
    # Alerts are possible at 3.5, 5 and 8 h. With 8 h of silence only the first fires, 6.5 h before the event.
    e = enc("x", 12, [(3.5, 2), (5, 2), (8, 2)], event=10)

    def outcome(refractory_h, horizon_h):
        r = alert_burden([e], [2], [horizon_h], refractory_h)[0]
        return r.events_caught, r.events_below_threshold, r.events_silenced, r.events_without_score

    assert outcome(0, 6) == (1, 0, 0, 0)
    assert outcome(8, 6) == (0, 0, 1, 0)
    assert outcome(8, 6.5) == (1, 0, 0, 0)


def test_a_high_score_before_the_horizon_does_not_make_a_miss_silenced():
    e = enc("x", 24, [(2, 3), (18, 1), (19, None)], event=20)
    row = alert_burden([e], [2], [6], refractory_h=24)[0]
    assert (row.events_below_threshold, row.events_silenced, row.events_without_score) == (1, 0, 0)


def test_every_event_is_caught_or_missed_for_exactly_one_reason():
    rng = random.Random(3)
    cohort = [
        enc(str(i), 96, [(t, rng.choice([None, 0, 1, 2, 3])) for t in range(0, 96, 5)], rng.uniform(1, 96))
        for i in range(200)
    ]
    for r in alert_burden(cohort, [1, 2, 3], refractory_h=12):
        reasons = (r.events_below_threshold, r.events_silenced, r.events_without_score)
        assert r.events_caught + sum(reasons) == r.events == 200
    six_hours = alert_burden(cohort, [3], [6], refractory_h=12)[0]
    assert min(six_hours.events_below_threshold, six_hours.events_silenced, six_hours.events_without_score) > 0
    assert alert_burden(cohort, [3], [6])[0].events_silenced == 0  # nothing is suppressed without a silent period


# Newcombe, Stat Med 1998;17:857-872: worked examples for the Wilson score method without continuity correction.
@pytest.mark.parametrize(
    "r, n, low, high",
    [(81, 263, 0.2553, 0.3662), (15, 148, 0.0624, 0.1605), (0, 20, 0.0, 0.1611), (1, 29, 0.0061, 0.1718)],
)
def test_wilson_interval_matches_published_examples(r, n, low, high):
    assert wilson_interval(r, n) == pytest.approx((low, high), abs=5e-5)


def test_auroc_matches_pairwise_definition():
    rng = random.Random(0)
    for _ in range(200):
        data = [(rng.randint(0, 4), rng.random() < 0.4) for _ in range(rng.randint(1, 25))]
        pos = [s for s, y in data if y]
        neg = [s for s, y in data if not y]
        if not pos or not neg:
            assert auroc(data) is None
            continue
        pairwise = sum((p > q) + 0.5 * (p == q) for p in pos for q in neg) / (len(pos) * len(neg))
        assert auroc(data) == pytest.approx(pairwise)


def test_auroc_rejects_nan_instead_of_looping_forever():
    with pytest.raises(ValueError, match="NaN"):
        auroc([(math.nan, True), (1, False)])


def test_monotone_in_threshold_and_horizon():
    rng = random.Random(1)
    cohort = [
        enc(str(i), 96, [(t, rng.randint(0, 3)) for t in range(0, 96, 4)], rng.choice([None, rng.uniform(1, 96)]))
        for i in range(60)
    ]
    rows = {(r.threshold, r.horizon_h): r for r in alert_burden(cohort, [1, 2, 3])}
    for h in (6, 24, 72):
        for lower, higher in ((1, 2), (2, 3)):
            assert rows[lower, h].alerts >= rows[higher, h].alerts
            assert rows[lower, h].events_caught >= rows[higher, h].events_caught
    for t in (1, 2, 3):
        assert rows[t, 6].true_alerts <= rows[t, 24].true_alerts <= rows[t, 72].true_alerts


@pytest.mark.parametrize(
    "build",
    [
        lambda: enc("x", 0, []),
        lambda: enc("x", 24, [], event=25),
        lambda: enc("x", 24, [], event=0),
        lambda: enc("x", 24, [(25, 1)]),
        lambda: enc("x", 24, [(25, 1)], follow_up=48),  # follow-up is not monitoring
        lambda: enc("x", 24, [], follow_up=23),
        lambda: enc("x", 24, [], follow_up=math.inf),
        lambda: enc("x", 24, [], follow_up=math.nan),
        lambda: enc("x", 24, [], event=49, follow_up=48),
        lambda: enc("x", 24, [(1, math.nan)]),
        lambda: Measurement("sbp", 100, 2, available_h=1),
        lambda: score_at([], 1, len, {}),
        lambda: score_at([], 1, len, {"sbp": math.nan}),
        lambda: alert_burden([], [2]),
        lambda: alert_burden([enc("x", 1, []), enc("x", 1, [])], [2]),
        lambda: alert_burden([enc("x", 1, [])], []),
        lambda: alert_burden([enc("x", 1, [])], [2], [0]),
        lambda: alert_burden([enc("x", 1, [])], [2], refractory_h=-1),
        lambda: alert_burden([enc("x", 1, [])], [2], refractory_h=math.inf),
        lambda: alert_burden([enc("x", 1, [])], [math.nan]),
        lambda: wilson_interval(2, 1),
    ],
)
def test_invalid_input_is_rejected(build):
    with pytest.raises(ValueError):
        build()


QSOFA_AGE = {"resp_rate": 4, "altered_mentation": 12, "sbp": 4}


def qsofa_score(values):
    return scores.qsofa(**values)["score"]


def test_result_is_unusable_until_it_is_reported():
    sample = [Measurement("urea_mmol_l", 9, measured_h=1, available_h=3)]
    limits = {"urea_mmol_l": 24}
    before = score_at(sample, 2.9, lambda v: v["urea_mmol_l"], limits)
    assert (before.score, before.unusable) == (None, ("urea_mmol_l",))
    assert score_at(sample, 3, lambda v: v["urea_mmol_l"], limits).score == 9


def test_future_measurements_never_change_a_score():
    known = [Measurement("resp_rate", 24, 1), Measurement("altered_mentation", False, 1), Measurement("sbp", 120, 1)]
    future = [Measurement("sbp", 70, 2.1), Measurement("altered_mentation", True, 1.5, available_h=5)]
    assert score_at(known + future, 2, qsofa_score, QSOFA_AGE) == score_at(known, 2, qsofa_score, QSOFA_AGE)
    assert score_at(known, 2, qsofa_score, QSOFA_AGE).score == 1


def test_missing_and_stale_inputs_give_no_score():
    ms = [Measurement("resp_rate", 24, 1), Measurement("altered_mentation", None, 5)]
    point = score_at(ms, 5.5, qsofa_score, QSOFA_AGE)
    assert point.score is None
    assert set(point.unusable) == {"resp_rate", "altered_mentation", "sbp"}  # stale, null, absent


@pytest.mark.parametrize("absent", [None, math.nan, Decimal("NaN")])
def test_nan_is_missing_not_normal(absent):
    ms = [Measurement("resp_rate", 24, 1), Measurement("altered_mentation", False, 1), Measurement("sbp", absent, 1)]
    point = score_at(ms, 2, lambda values: 1, QSOFA_AGE)  # a scorer that does not check its inputs
    assert (point.score, point.unusable) == (None, ("sbp",))


def test_maximum_age_boundary_survives_float_rounding():
    ms = [Measurement("k", 1, 0.7)]
    assert 0.8 - 0.7 > 0.1
    assert score_at(ms, 0.8, lambda v: v["k"], {"k": 0.1}).score == 1
    assert score_at(ms, 0.81, lambda v: v["k"], {"k": 0.1}).score is None


def test_corrected_result_replaces_the_original_once_reported():
    ms = [Measurement("k", 9, 1, available_h=4), Measurement("k", 5, 1, available_h=2)]
    assert score_at(ms, 3, lambda v: v["k"], {"k": 24}).score == 5
    assert score_at(ms, 4, lambda v: v["k"], {"k": 24}).score == 9


@pytest.mark.parametrize("other", [5, None, math.nan])
def test_conflicting_simultaneous_values_give_no_score_in_any_order(other):
    ms = [Measurement("k", 9, 1), Measurement("k", other, 1), Measurement("k", 9, 1)]
    for order in itertools.permutations(ms):
        point = score_at(order, 2, lambda v: v["k"], {"k": 24})
        assert (point.score, point.unusable) == (None, ("k",))


def test_identical_duplicates_do_not_conflict():
    assert score_at([Measurement("k", 9, 1)] * 2, 2, lambda v: v["k"], {"k": 24}).score == 9


@pytest.mark.parametrize("other", [True, Decimal(1), "1"])
def test_equal_values_that_scores_treat_differently_conflict_in_any_order(other):
    def score(v):
        return scores.qsofa(v["resp_rate"], altered_mentation=False, sbp=120)["score"]

    for order in itertools.permutations([Measurement("resp_rate", 1, 1), Measurement("resp_rate", other, 1)]):
        point = score_at(order, 2, score, {"resp_rate": 24})
        assert (point.score, point.unusable) == (None, ("resp_rate",))


@pytest.mark.parametrize("a, b", [(1, 1.0), (True, True), ("alert", "alert")])
def test_the_same_value_reported_twice_does_not_conflict(a, b):
    for order in ([a, b], [b, a]):
        assert score_at([Measurement("k", v, 1) for v in order], 2, lambda v: 7, {"k": 24}).score == 7


def test_numpy_booleans_are_the_same_kind_as_python_ones():
    # NumPy is not a dependency, so its scalar is imitated: NumPy 1 calls the type bool_, NumPy 2 bool.
    for name in ("bool_", "bool"):
        numpy_true = type(name, (), {"__eq__": lambda self, other: other == 1, "__ne__": lambda self, other: other != 1})()
        for order in ([True, numpy_true], [numpy_true, True]):
            assert score_at([Measurement("k", v, 1) for v in order], 2, lambda v: 7, {"k": 24}).score == 7
        for order in ([1, numpy_true], [numpy_true, 1]):
            assert score_at([Measurement("k", v, 1) for v in order], 2, lambda v: 7, {"k": 24}).score is None


def test_only_the_newest_values_can_conflict():
    old_conflict = [Measurement("k", 9, 1), Measurement("k", 5, 1)]
    for resolved_by in (Measurement("k", 7, 2), Measurement("k", 7, 1, available_h=2)):
        for order in itertools.permutations([*old_conflict, resolved_by]):
            assert score_at(order, 1.5, lambda v: v["k"], {"k": 24}).score is None
            assert score_at(order, 2, lambda v: v["k"], {"k": 24}).score == 7


def test_documented_example_runs_and_prints_the_documented_table(capsys):
    text = (Path(__file__).parents[1] / "docs" / "evaluation.md").read_text()
    code = re.search(r"```python\n(.*?)```", text, re.S).group(1)
    exec(code, {})
    printed = capsys.readouterr().out.strip()
    assert printed.startswith("| Threshold") and printed in text
