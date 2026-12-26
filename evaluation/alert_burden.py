"""Alert burden and discrimination of a score at one or more horizons.

Definitions and limitations are documented in docs/evaluation.md.

References:
- Wilson EB. J Am Stat Assoc 1927;22:209-212. doi:10.1080/01621459.1927.10502953
- Hanley JA, McNeil BJ. Radiology 1982;143:29-36. doi:10.1148/radiology.143.1.7063747
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Optional

from .inputs import ScoredPoint

DEFAULT_HORIZONS_H = (6.0, 24.0, 72.0)
_EPS = 1e-9  # keeps "exactly 6 h" inside a 6 h horizon despite float rounding
_Z95 = 1.959963984540054


@dataclass(frozen=True)
class Encounter:
    encounter_id: str
    start_h: float
    end_h: float
    points: tuple[ScoredPoint, ...]
    event_h: Optional[float] = None  # first outcome event; None if none was seen
    # Outcomes are known up to here, which may be after discharge. None means end_h.
    follow_up_end_h: Optional[float] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "points", tuple(sorted(self.points, key=lambda p: p.at_h)))
        if not (math.isfinite(self.start_h) and math.isfinite(self.end_h) and self.start_h < self.end_h):
            raise ValueError(f"{self.encounter_id}: start_h must be before end_h")
        if self.follow_up_end_h is not None and not (
            math.isfinite(self.follow_up_end_h) and self.follow_up_end_h >= self.end_h
        ):
            raise ValueError(f"{self.encounter_id}: follow_up_end_h must be finite and no earlier than end_h")
        if self.event_h is not None and not self.start_h < self.event_h <= self.outcomes_known_until_h:
            raise ValueError(f"{self.encounter_id}: event_h must be after start_h and no later than the end of follow-up")
        if any(not self.start_h <= p.at_h <= self.end_h for p in self.points):
            raise ValueError(f"{self.encounter_id}: a scored point lies outside the encounter")

    @property
    def outcomes_known_until_h(self) -> float:
        return self.end_h if self.follow_up_end_h is None else self.follow_up_end_h

    @property
    def points_at_risk(self) -> tuple[ScoredPoint, ...]:
        """Points strictly before the event; later ones cannot predict it."""
        if self.event_h is None:
            return self.points
        return tuple(p for p in self.points if p.at_h < self.event_h)

    @property
    def days_at_risk(self) -> float:
        # An event after discharge adds no monitored time.
        stop = self.end_h if self.event_h is None else min(self.event_h, self.end_h)
        return (stop - self.start_h) / 24

    def event_within(self, at_h: float, horizon_h: float) -> bool:
        return self.event_h is not None and 0 < self.event_h - at_h <= horizon_h + _EPS

    def outcome_unknown(self, at_h: float, horizon_h: float) -> bool:
        """True if follow-up stopped, with no event seen, before the horizon had passed."""
        return self.event_h is None and self.outcomes_known_until_h - at_h < horizon_h - _EPS


@dataclass(frozen=True)
class BurdenRow:
    """One threshold at one horizon. Ratios are None when the denominator is zero.

    Every event is counted once: caught, below threshold, silenced or without a score.
    """

    threshold: float
    horizon_h: float
    encounters: int
    patient_days: float
    alerts: int
    true_alerts: int
    alerts_unresolved: int  # follow-up ended before the horizon, so true or false is unknown
    events: int
    events_caught: int
    events_below_threshold: int  # scored inside the horizon, but never at the threshold
    events_silenced: int  # reached the threshold inside the horizon, but only while suppressed
    events_without_score: int  # no calculable score inside the horizon

    @property
    def alerts_per_100_patient_days(self) -> float:
        return 100 * self.alerts / self.patient_days

    @property
    def sensitivity(self) -> Optional[float]:
        return self.events_caught / self.events if self.events else None

    @property
    def sensitivity_ci95(self) -> Optional[tuple[float, float]]:
        return wilson_interval(self.events_caught, self.events) if self.events else None

    @property
    def ppv_range(self) -> Optional[tuple[float, float]]:
        """PPV if every unresolved alert were false, then if every one were true."""
        if not self.alerts:
            return None
        return self.true_alerts / self.alerts, (self.true_alerts + self.alerts_unresolved) / self.alerts

    @property
    def number_needed_to_evaluate_range(self) -> Optional[tuple[float, float]]:
        """1 / PPV at each end, lowest first. The upper end is infinite if no alert is known to be true."""
        if self.ppv_range is None or self.ppv_range[1] == 0:
            return None
        low, high = self.ppv_range
        return 1 / high, 1 / low if low else math.inf


def wilson_interval(successes: int, total: int, z: float = _Z95) -> tuple[float, float]:
    """Wilson score interval for a proportion, without continuity correction."""
    if total <= 0 or not 0 <= successes <= total:
        raise ValueError("need 0 <= successes <= total and total > 0")
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    low = 0.0 if successes == 0 else centre - half
    high = 1.0 if successes == total else centre + half
    return low, high


def auroc(labelled: Iterable[tuple[float, bool]]) -> Optional[float]:
    """AUROC as the Mann-Whitney probability, counting ties as one half.

    Returns None unless both classes are present. Raises ValueError for a NaN score,
    which has no rank.
    """
    pairs = list(labelled)
    if any(math.isnan(score) for score, _ in pairs):
        raise ValueError("scores must not be NaN; leave unscored observations out")
    ordered = sorted(pairs, key=lambda pair: pair[0])
    positives = sum(1 for _, label in ordered if label)
    negatives = len(ordered) - positives
    if not positives or not negatives:
        return None
    wins = 0.0
    negatives_below = 0
    i = 0
    while i < len(ordered):
        j = i
        while j < len(ordered) and ordered[j][0] == ordered[i][0]:
            j += 1
        tied_positives = sum(1 for _, label in ordered[i:j] if label)
        tied_negatives = (j - i) - tied_positives
        wins += tied_positives * (negatives_below + tied_negatives / 2)
        negatives_below += tied_negatives
        i = j
    return wins / (positives * negatives)


def alert_times(encounter: Encounter, threshold: float, refractory_h: float = 0.0) -> list[float]:
    """Times at which score >= threshold fires, before the event.

    After an alert fires, further alerts are suppressed until ``refractory_h``
    has passed. Suppressed alerts do not extend the window.
    """
    fired: list[float] = []
    for point in encounter.points_at_risk:
        if point.score is None or point.score < threshold:
            continue
        if fired and point.at_h - fired[-1] < refractory_h - _EPS:
            continue
        fired.append(point.at_h)
    return fired


def _event_result(encounter: Encounter, fired: Sequence[float], threshold: float, horizon_h: float) -> str:
    """Whether the event was caught and, if not, the one reason why."""
    if any(encounter.event_within(t, horizon_h) for t in fired):
        return "caught"
    in_horizon = [
        p.score
        for p in encounter.points_at_risk
        if p.score is not None and encounter.event_within(p.at_h, horizon_h)
    ]
    if not in_horizon:
        return "without_score"
    # No alert fired in the horizon, so a score at the threshold there was suppressed.
    return "silenced" if max(in_horizon) >= threshold else "below_threshold"


def _checked(encounters: Iterable[Encounter], horizons_h: Sequence[float]) -> list[Encounter]:
    cohort = list(encounters)
    if not cohort:
        raise ValueError("need at least one encounter")
    if len({e.encounter_id for e in cohort}) != len(cohort):
        raise ValueError("encounter_id values must be unique")
    if not horizons_h or any(not (math.isfinite(h) and h > 0) for h in horizons_h):
        raise ValueError("horizons must be finite and greater than zero")
    return cohort


def alert_burden(
    encounters: Iterable[Encounter],
    thresholds: Sequence[float],
    horizons_h: Sequence[float] = DEFAULT_HORIZONS_H,
    refractory_h: float = 0.0,
) -> list[BurdenRow]:
    """Alert burden for every threshold and horizon, in the order given."""
    cohort = _checked(encounters, horizons_h)
    if not thresholds or any(not math.isfinite(t) for t in thresholds):
        raise ValueError("need at least one threshold, all finite")
    if not (math.isfinite(refractory_h) and refractory_h >= 0):
        raise ValueError("refractory_h must be finite and zero or more")

    patient_days = sum(e.days_at_risk for e in cohort)
    with_event = [e for e in cohort if e.event_h is not None]
    rows = []
    for threshold in thresholds:
        fired = {e.encounter_id: alert_times(e, threshold, refractory_h) for e in cohort}
        for horizon in horizons_h:
            alerts = [(e, t) for e in cohort for t in fired[e.encounter_id]]
            results = Counter(_event_result(e, fired[e.encounter_id], threshold, horizon) for e in with_event)
            rows.append(
                BurdenRow(
                    threshold=threshold,
                    horizon_h=horizon,
                    encounters=len(cohort),
                    patient_days=patient_days,
                    alerts=len(alerts),
                    true_alerts=sum(e.event_within(t, horizon) for e, t in alerts),
                    alerts_unresolved=sum(e.outcome_unknown(t, horizon) for e, t in alerts),
                    events=len(with_event),
                    events_caught=results["caught"],
                    events_below_threshold=results["below_threshold"],
                    events_silenced=results["silenced"],
                    events_without_score=results["without_score"],
                )
            )
    return rows


def auroc_by_horizon(
    encounters: Iterable[Encounter], horizons_h: Sequence[float] = DEFAULT_HORIZONS_H
) -> dict[float, Optional[float]]:
    """Observation-level AUROC per horizon. Unscored points are left out.

    A point whose follow-up ended before the horizon is counted as event-free.
    """
    cohort = _checked(encounters, horizons_h)
    return {
        horizon: auroc(
            (p.score, e.event_within(p.at_h, horizon))
            for e in cohort
            for p in e.points_at_risk
            if p.score is not None
        )
        for horizon in horizons_h
    }


def _show_range(bounds: Optional[tuple[float, float]], digits: int) -> str:
    if bounds is None:
        return "n/a"
    low, high = bounds
    if low == high:
        return f"{low:.{digits}f}"
    return f">={low:.{digits}f}" if math.isinf(high) else f"{low:.{digits}f}-{high:.{digits}f}"


def to_markdown(rows: Iterable[BurdenRow]) -> str:
    """Render rows as a Markdown table; undefined ratios are shown as n/a."""
    header = (
        "Threshold",
        "Horizon (h)",
        "Alerts / 100 patient-days",
        "Alerts with unfinished follow-up",
        "PPV",
        "NNE",
        "Sensitivity (95% CI)",
        "Events caught",
        "Missed: below threshold",
        "Missed: silenced",
        "Missed: no score",
    )
    lines = [f"| {' | '.join(header)} |", "|" + "---|" * len(header)]
    for r in rows:
        ci = r.sensitivity_ci95
        cells = (
            f">={r.threshold:g}",
            f"{r.horizon_h:g}",
            f"{r.alerts_per_100_patient_days:.1f}",
            f"{r.alerts_unresolved}/{r.alerts}",
            _show_range(r.ppv_range, 2),
            _show_range(r.number_needed_to_evaluate_range, 1),
            "n/a" if ci is None else f"{r.sensitivity:.2f} ({ci[0]:.2f}-{ci[1]:.2f})",
            f"{r.events_caught}/{r.events}",
            f"{r.events_below_threshold}",
            f"{r.events_silenced}",
            f"{r.events_without_score}",
        )
        lines.append(f"| {' | '.join(cells)} |")
    return "\n".join(lines)
