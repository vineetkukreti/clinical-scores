# Score ranges when observations are missing

`/api/curb65` and `/api/qsofa` need every input. In practice one is often not available yet: urea waits for
the lab, or mentation was not recorded. The range endpoints say what the known inputs already establish.

Rules applied (unchanged, from `app/scores.py`):

- **CURB-65**: Lim WS et al. *Thorax* 2003;58:377-382. [doi:10.1136/thorax.58.5.377](https://doi.org/10.1136/thorax.58.5.377)
- **qSOFA**: Singer M et al. *JAMA* 2016;315:801-810. [doi:10.1001/jama.2016.0287](https://doi.org/10.1001/jama.2016.0287)

The range itself is arithmetic on those rules. It is not a published score and has not been clinically validated.

## Example

CURB-65 with urea not back yet: `POST /api/curb65/range`

```json
{"confusion": false, "resp_rate": 20, "sbp": 120, "dbp": 80, "age": 70}
```

Response, without `provenance` (rule version and citations) and `disclaimer`:

```json
{
  "complete": false,
  "missing": ["urea_mmol_l"],
  "lowest_score": 1,
  "highest_score": 2,
  "max_score": 5,
  "possible_tiers": ["low", "moderate"],
  "tier": null,
  "hint": null,
  "criteria": {
    "confusion": false,
    "urea_over_7": null,
    "resp_rate_30_or_more": false,
    "low_blood_pressure": false,
    "age_65_or_more": true
  }
}
```

The score is 1 or 2, and urea decides between two tiers.

## Reading the response

| Field | Meaning |
|---|---|
| `missing` | Inputs that were omitted or `null` |
| `lowest_score`, `highest_score` | Limits of the score. Equal if the missing inputs cannot change it |
| `max_score` | Top of the scale (5 or 3), not of this range |
| `possible_tiers` | Every tier still possible, lowest first |
| `tier`, `hint` | Given only when one tier is possible, otherwise `null` |
| `criteria` | `true` or `false` if established, `null` if it depends on a missing input |

- `complete: false` with a `tier` means the tier holds whatever the missing values are. The observations
  still need to be taken.
- `lowest_score` is what you would get by treating missing values as normal. Do not report it alone as the score.
- The range shows what is possible, not what is likely.

## Behaviour to know about

- **Low blood pressure uses two inputs.** Systolic below 90 *or* diastolic 60 or below meets the criterion, so
  one low value settles it. One normal value usually does not: the other could still be low.
- **Systolic must be above diastolic.** If both are given and it is not, the request is rejected. If one is
  missing, only values that fit the other count: with diastolic 95, systolic below 90 is not possible, so low blood
  pressure is `false`. All other inputs are treated as independent.
- **Invalid is not the same as missing.** NaN, out-of-range numbers, strings, `true` as a number and unknown field names are
  rejected (HTTP 422; `ValueError` or `TypeError` in Python). Send `null` or leave the field out.
- **CURB-65 and qSOFA only.** Each of their criteria has one cut-off, so trying both ends of a missing input's range
  finds every outcome. NEWS2 and MEWS score both high and low values and need a value from every band.
