# What an alert is worth at your event rate

The positive predictive value (PPV) is the share of alerts that are right. It
falls when the event is rarer, even if the score itself behaves the same. A PPV
from a high-risk ward therefore cannot be quoted for a general one.

`app/predictive_values.py` recalculates PPV and NPV for other event rates:

```bash
python -m app.predictive_values --tp 80 --fp 90 --tn 810 --fn 20 --rates 0.01 0.05
```

These counts are invented. The first row uses the event rate in the counts:

| Event rate | Alerts that are right (PPV) | Silences that are right (NPV) |
|---|---|---|
| 10.0% | 47.1% | 97.6% |
| 1.0% | 7.5% | 99.8% |
| 5.0% | 29.6% | 98.8% |

From Python, `ppv_at(sensitivity, specificity, event_rate)` and `npv_at(...)`
take proportions from 0 to 1. They return `None` ("not defined" in the table)
when there are no alerts, or no silences, to take a share of.

## Limits

- **Sensitivity and specificity are assumed to stay the same.** They often
  change with the patient mix, so measure them locally.
- **It inherits every problem in the counts.** If a study left out patients who
  had the event but never alerted, its sensitivity is too high and so is every
  PPV and NPV here.
- **It shows no uncertainty.** Small studies give imprecise results.
- **It says nothing about how well any score in this repository performs.**

## Source and reference vector

Altman DG, Bland JM. Diagnostic tests 2: predictive values. *BMJ* 1994;309:102.
[doi:10.1136/bmj.309.6947.102](https://doi.org/10.1136/bmj.309.6947.102)

The tests reproduce its example of a prevalence of 0.25 (PPV 0.45, NPV 0.95),
using the liver scan counts from the companion note, Diagnostic tests 1:
sensitivity and specificity, *BMJ* 1994;308:1552.

The published PPV, NPV, sensitivity and specificity were checked against search
summaries of the two notes, because the full text could not be opened when this
was written. The four individual cell counts (231, 32, 54, 27) were entered from
memory. They agree with those published figures, but check them against the paper.
