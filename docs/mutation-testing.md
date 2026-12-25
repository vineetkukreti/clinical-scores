# Would the tests notice a wrong score?

A passing test suite does not show which mistakes it would catch. `tools/mutation_check.py` measures that:
it makes one small error in a scoring rule, runs the tests, and repeats for every such error.

```bash
python -m tools.mutation_check              # all scores
python -m tools.mutation_check mews qsofa   # some scores
```

It exits 1 if any error goes unnoticed and prints its location. The errors are made in temporary copies,
never in the working tree. Use `--jobs` to limit parallel test runs (default: two fewer than the CPU count).

## Errors it makes

| Error | Example |
|---|---|
| Every number one higher or lower (band edges, points, tiers, maximum score) | NEWS2 pulse band `90` becomes `91` |
| Cut-offs shifted by a finer step where fractional input is accepted (0.1 for CURB-65 and qSOFA, 0.01 for BMI) | `resp_rate >= 30` becomes `>= 29.9` |
| Comparison swapped | `<` and `<=`, `>` and `>=`, `==` and `!=` |
| `and` and `or` swapped | CURB-65 blood pressure needs both values low |
| The two results of a condition swapped | NEWS2 scale 2 uses the air bands for a patient on oxygen |

## Result (25 December 2026)

| Score | Errors made | Caught before | Caught now |
|---|---|---|---|
| NEWS2 | 180 | 179 | 180 |
| CURB-65 | 34 | 30 | 34 |
| qSOFA | 17 | 15 | 17 |
| BMI | 21 | 21 | 21 |
| MEWS | 103 | 102 | 103 |

The eight errors that 625 passing tests had missed, each now covered by a test:

- **MEWS:** the hints for "urgent clinical review" and "score below 5" could be swapped.
- **CURB-65:** a respiratory rate of 29.9, an age of 64.9 or a diastolic pressure of 60.1 could score a point,
  and a systolic pressure of 89.9 could fail to.
- **qSOFA:** a respiratory rate of 21.9 or a systolic pressure of 100.1 could score a point.
- **NEWS2:** the reported maximum score could be 21 instead of 20.

No scoring rule was wrong. These were gaps in the tests, not errors in the results.
The fractional cases apply the published cut-off literally ("30 or more" is not met by 29.9). The papers do not
discuss fractional values.

## Limits

- It shows that the tests pin the rules down, not that the rules match the publications. If code and tests
  share a transcription mistake, every error is still "caught". In particular, the original MEWS table
  has not been checked ([mews.md](mews.md)).
- It covers the score rules only, not input checks (`app/inputs.py`), FHIR unit conversion, score ranges
  or the web page, and it does not change the wording of tiers and hints.
- It makes one error at a time.
- It says nothing about clinical performance.
