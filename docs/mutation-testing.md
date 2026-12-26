# Would the tests notice a wrong score?

A passing test suite does not show which mistakes it would catch. `tools/mutation_check.py` measures that:
it makes one small error in a scoring rule, or in the code that feeds or combines scores, runs the tests, and
repeats for every such error.

```bash
python -m tools.mutation_check              # everything
python -m tools.mutation_check mews fhir    # some targets
```

It exits 1 if any error goes unnoticed and prints its location. The errors are made in temporary copies,
never in the working tree. Use `--jobs` to limit parallel test runs (default: two fewer than the CPU count).

The targets are the five scores, plus three whole modules: `inputs` (`app/inputs.py`), `fhir` (`app/fhir.py`)
and `ranges` (`app/ranges.py`). New functions, classes and tables in those modules are covered automatically.

If a test run crashes or hangs, the check stops with an error. It does not count as "caught".

## Errors it makes

| Error | Example |
|---|---|
| Every number one higher or lower (band edges, points, tiers, maximum score) | NEWS2 pulse band `90` becomes `91` |
| Cut-offs shifted by a finer step where fractional input is accepted (0.1 for CURB-65 and qSOFA, 0.01 for BMI) | `resp_rate >= 30` becomes `>= 29.9` |
| Last digit of a decimal number changed | BMI cut-off `18.5` becomes `18.4` |
| Arithmetic swapped | `*` and `/`, `+` and `-` |
| Comparison swapped | `<` and `<=`, `>` and `>=`, `==` and `!=`, `in` and `not in`, `is` and `is not` |
| `and` and `or` swapped | CURB-65 blood pressure needs both values low |
| The two results of a condition swapped | NEWS2 scale 2 uses the air bands for a patient on oxygen |
| A check skipped, or half of its condition dropped | a FHIR result with status `entered-in-error` is scored |
| `not` removed, `True` and `False` swapped, a list filter dropped | a GCS of 14.5 is accepted |
| A code, unit or name in a table altered (the three modules only) | `{breaths}/min` is no longer recognised |

## Result (25 December 2026)

| Target | Errors made | Caught before | Caught now |
|---|---|---|---|
| NEWS2 | 201 | 201 | 201 |
| CURB-65 | 38 | 38 | 38 |
| qSOFA | 17 | 17 | 17 |
| BMI | 30 | 30 | 30 |
| MEWS | 116 | 116 | 116 |
| `inputs` | 31 | 30 | 31 |
| `fhir` | 454, now 447 | 397 | 447 |
| `ranges` | 68, now 66 | 65 | 66 |

"Before" is the state with 702 passing tests. 61 errors went unnoticed, all in the three modules.
Four of them could not change any result, because the code was redundant; it was simplified, which is why there
are now fewer errors to make. Tests were added for the other 57. The main gaps:

- **Unit factors:** the last digit of the urea, urea nitrogen and pound factors could change. The urea factors are
  now checked against molar masses worked out in the test from atomic weights.
- **Documented but untested:** the units `{breaths}/min`, `{beats}/min` and `1` (GCS), `amended` and `corrected`
  results, `effectiveInstant`, and `searchset` and `document` bundles.
- **Safety checks:** a unit from another code system, a modifier extension on one part of a blood pressure panel or
  on the Patient, a negative weight, and a negative `max_age` could be accepted.
- **Exact limits:** ages 0 and 130, a reading taken or issued exactly at `as_of`, and confusion recorded exactly
  `max_age` ago.

The code handled all of these correctly. These were gaps in the tests, not errors in the results.

### Rerun after the exact-arithmetic fix (26 December 2026)

BMI 30 of 30, `inputs` 31 of 31 and `fhir` 455 of 455 are caught; the other targets were not rerun, because their code
did not change. The gram factor was not pinned down (1/999 passed) and now is.

This check had not revealed the errors fixed that day: a BMI or a converted urea exactly on a cut-off could fall on the
wrong side, a reading could be dated wrongly when clocks go back, and a `Group` could be taken for a patient. The
code was wrong there and no test asked, which a check that only adds errors to the code cannot show.

### Rerun after the blood pressure check (26 December 2026)

CURB-65 40 of 40, `inputs` 32 of 32, `ranges` 81 of 81 and `fhir` 461 of 461 are caught. The other targets were not rerun,
because their code did not change.

### Rerun after the check for newer skipped readings (26 December 2026)

`fhir` 497 of 497 are caught. The first run missed three: two gaps in the new tests, now covered, and a redundant
condition, now removed. The other targets were not rerun, because their code did not change.

### Rerun after the checks for contradictory times and extra digits (26 December 2026)

`fhir` 497 of 497 are caught. The other targets were not rerun, because their code did not change. The change to
`evaluation/inputs.py` made at the same time is not measured, because `evaluation` is not a target.

### Rerun after the check for contradictory readings at the same time (27 December 2026)

`fhir` 555 of 555 are caught. The first run missed one: a redundant choice between equal values, now removed. The other
targets were not rerun, because their code did not change.

### Rerun after the checks for patient identity and exact times (27 December 2026)

`fhir` 567 of 567 are caught. The first run missed one: a redundant option on a class, now removed. The other targets
were not rerun, because their code did not change. This check had not revealed the two errors fixed that day either: a
Patient without an id matched the text `Patient/None`, and times less than a microsecond apart counted as equal.

### Rerun after the checks for unknown servers and empty blood pressure panels (27 December 2026)

`fhir` 574 of 574 are caught. The other targets were not rerun, because their code did not change. The errors fixed that day
were again ones this check cannot show: one was a documented limit, and a test expected the other as correct behaviour.

### First run, score rules only (25 December 2026)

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
- It does not cover the request models in `app/main.py`, the web page or the `evaluation` package, and it does not
  change the wording of tiers, hints and messages, or text used inside functions.
- It makes one error at a time.
- It says nothing about clinical performance.
