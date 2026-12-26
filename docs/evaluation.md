# Evaluating a score: alert burden by horizon

The `evaluation` package measures how a threshold-based score behaves on a
retrospective cohort. It is an offline tool: the API does not import it and the
Docker image does not include it.

It needs only the standard library. **Use synthetic or properly governed data;
never commit patient data to this repository.** Results describe the cohort they
came from. They are not clinical validation of a score or a threshold.

## Example (synthetic)

```python
from app.scores import qsofa
from evaluation.alert_burden import Encounter, alert_burden, to_markdown
from evaluation.inputs import Measurement, score_at

# Illustrative maximum ages in hours, not clinical recommendations.
MAX_AGE_H = {"resp_rate": 4, "altered_mentation": 12, "sbp": 4}

def encounter(name, observations, end_h, event_h=None):
    ms = [
        Measurement(field, value, measured_h=t)
        for t, *values in observations
        for field, value in zip(MAX_AGE_H, values)
    ]
    points = tuple(
        score_at(ms, t, lambda v: qsofa(**v)["score"], MAX_AGE_H) for t, *_ in observations
    )
    return Encounter(name, 0, end_h, points, event_h)

cohort = [
    # (time, respiratory rate, altered mentation, systolic BP)
    encounter("syn-1", [(2, 18, False, 125), (20, 24, False, 98), (30, 26, True, 92)], 60, event_h=34),
    encounter("syn-2", [(1, 23, False, 99), (9, 18, False, 118)], 48),
]
print(to_markdown(alert_burden(cohort, thresholds=[2], horizons_h=[6, 24, 72])))
```

Output:

| Threshold | Horizon (h) | Alerts / 100 patient-days | Sensitivity (95% CI) | PPV | NNE | Events caught | Events without a score |
|---|---|---|---|---|---|---|---|
| >=2 | 6 | 87.8 | 1.00 (0.21-1.00) | 0.33 | 3.0 | 1/1 | 0 |
| >=2 | 24 | 87.8 | 1.00 (0.21-1.00) | 0.67 | 1.5 | 1/1 | 0 |
| >=2 | 72 | 87.8 | 1.00 (0.21-1.00) | 0.67 | 1.5 | 1/1 | 0 |

## Definitions

| Term | Definition used here |
|------|----------------------|
| Alert | A calculated score at or above the threshold, before the event. With `refractory_h`, repeats are suppressed until that long after the last alert that fired. |
| Horizon | An alert is true if the event follows within the horizon, boundary included. The defaults are 6, 24 and 72 hours. |
| Patient-days | Time from encounter start to the event, or to encounter end if there was no event. |
| Sensitivity | Events with at least one true alert, divided by all events. The interval is the 95% Wilson score interval. |
| PPV | True alerts divided by all alerts. It is counted per alert, not per patient. |
| NNE | Number needed to evaluate: alerts per true alert (1 / PPV). |
| Events without a score | Events with no calculable score inside the horizon. They stay in the sensitivity denominator as missed events. |
| AUROC | `auroc_by_horizon`: calculated per scored observation, with ties counted as one half. |

Ratios with a zero denominator are `None` (`n/a` in the table), never zero.

## Preventing leakage

- `score_at` uses a value only once it was *available*. Set `available_h` for
  results reported after sampling, such as blood tests. If it is omitted, the
  measurement time is used, which is optimistic for laboratory data.
- Scores at or after the event are ignored.
- A missing (`None` or NaN) or stale input gives no score, and the input is named in
  `ScoredPoint.unusable`. Nothing is imputed. Maximum ages have no defaults
  because they are a clinical decision.
- For one measurement time, the value reported last is a correction and is used. If
  two different values also share the reporting time, or one of them is missing, the
  input is unusable until a newer value or a correction arrives. The order of the
  rows never decides. `True` and `1` count as different, as do `Decimal("1")` and `1`,
  because a score can accept one and refuse the other; `1` and `1.0` are the same.

## Limitations

- One event per encounter. Follow-up stops at the first event.
- An encounter that ends without an event counts as event-free, even if it ended
  inside the horizon. Events after discharge or transfer are not seen.
- Observations from one patient are correlated, and sicker patients are observed
  more often. AUROC and PPV weight those patients more heavily, so no confidence
  interval is given for them. Bootstrapping by patient would be needed.
- The sensitivity interval assumes independent encounters.
- A refractory period can suppress an alert inside the horizon because an earlier
  one fired outside it. That event then counts as missed.
- Calibration, subgroup analysis and external validation are not covered.
- Figures from different studies are comparable only if they share the outcome,
  horizon, observation schedule and suppression rule.

## References

- Wilson EB. Probable inference, the law of succession, and statistical inference.
  *J Am Stat Assoc* 1927;22:209-212. [doi:10.1080/01621459.1927.10502953](https://doi.org/10.1080/01621459.1927.10502953)
- Newcombe RG. Two-sided confidence intervals for the single proportion: comparison
  of seven methods. *Stat Med* 1998;17:857-872. Source of the interval test vectors.
- Hanley JA, McNeil BJ. The meaning and use of the area under a receiver operating
  characteristic (ROC) curve. *Radiology* 1982;143:29-36.
  [doi:10.1148/radiology.143.1.7063747](https://doi.org/10.1148/radiology.143.1.7063747)
