# NEWS2: input rules and cross-check

Source for every band and tier: Royal College of Physicians. *National Early Warning Score (NEWS) 2*.
London: RCP, 2017. ISBN 978-1-86016-682-2
([PDF](https://www.rcp.ac.uk/media/a4ibkkbf/news2-final-report_0_0.pdf)), Chart 1 (p. 29) and Chart 2 (p. 30).

## Values between bands are rejected

Chart 1 prints whole-number bands, and one-decimal bands for temperature. SpO2 scale 1, for example,
goes from "≤91" (3 points) to "92–93" (2 points). It gives no score for 91.6, and a text search of the
report found no rounding rule. Any score for 91.6 is therefore a local choice, and that choice changes the result:

| Input | Points if rounded down | Points if rounded to nearest | This project |
|---|---|---|---|
| SpO2 91.6% (scale 1) | 3 | 2 | error |
| Resp. rate 20.5 /min | 0 | 0 or 2, depending on how halves round | error |
| Systolic BP 90.6 mmHg | 3 | 2 | error |
| Pulse 130.6 /min | 2 | 3 | error |
| Temperature 38.06 °C | 0 | 1 | error |

If a device or feed sends finer values, round them before calling, using a rule agreed locally,
and record that rule with the result.

The temperature check is exact, with no tolerance: 38.0000005 is rejected too. Every one-decimal value from
20.0 to 45.0 passes. A value that has been through arithmetic or 32-bit storage may carry a tiny error
(38.1 becomes 38.09999847 as a 32-bit float), so round it to one decimal place before calling.

## Missing or malformed values are rejected

| Input | Why it matters |
|---|---|
| `on_oxygen` missing (`None`) | Treating it as air would drop 2 points and, on scale 2, select the wrong SpO2 bands |
| `true` / `false` as a vital sign | Would be read as 1 / 0 and score 3 |
| NaN | Compares false with every band edge, so unchecked it can score as normal |
| Negative numbers | Often used as codes for "missing" |
| SpO2 above 100 | Not a percentage |

The Python function raises `ValueError`; the API returns HTTP 422 without repeating the submitted values.
The API also limits each vital sign to a plausible range. The Python function does not, so a caller passing
a temperature in Fahrenheit gets a wrong score, not an error.

The web page follows the same rule. Observations start empty, yes/no findings have no preselected answer, and
nothing is sent until every field is filled in. SpO2 scale 1 is the only preselected value, because the report
makes it the scale for everyone without a clinician's decision to use scale 2. Editing a field clears the
previous result, so a score is never shown beside values it was not calculated from.

## Cross-check of independent versions (24 December 2026)

Nine versions of NEWS2 had been written separately in this repository: pull requests #1 to #7 and #10, and
the unpushed commit `afb78cc`. All nine were run against a separate transcription of Chart 1:

- each vital sign swept alone in chart units, and every SpO2 from 0 to 100 with both scales, on air and on oxygen (1,283 cases)
- all combinations of the values either side of every band edge, with consciousness as alert or new confusion (532,480 cases)

**Values the chart defines:** no differences in points, total or tier.

**Values it does not define:** four different behaviours.

| Input | #1 | #2 to #7 | `afb78cc` | #10 |
|---|---|---|---|---|
| SpO2 91.6 (scale 1) | 2 | 2 | 3 | error |
| Resp. rate 20.5 | 2 | 2 | 0 | error |
| Systolic BP 90.5 | 2 | 2 | 3 | error |
| Pulse 130.5 | 3 | 3 | 2 | error |
| Temperature 38.04 | 0 | 1 | 0 | error |
| Temperature 36.05 | 1 | 0 | 1 | error |
| SpO2 NaN | 0 | 0 | 0 | error |
| `on_oxygen=None` | air | air | air | air (now an error) |

These are the Python functions; #1's API accepted only whole numbers for everything except temperature.

This code builds on #10, the only version that refused to guess between bands. The disagreements are kept as
tests in `tests/test_news2.py`. Agreement shows the chart was transcribed correctly. It says nothing about how
well NEWS2 performs clinically.
