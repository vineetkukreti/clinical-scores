# Scores from FHIR R4 Observations

`app/fhir.py` turns a FHIR R4 Bundle for one patient into NEWS2, qSOFA, CURB-65 or BMI.
The tests use synthetic bundles only. They show that the code follows the rules
below, and say nothing about clinical performance. It has not been tested against a
real EHR or a FHIR server.

```python
from datetime import datetime, timedelta, timezone
from app.fhir import qsofa_from_bundle

out = qsofa_from_bundle(
    bundle,  # parsed JSON
    as_of=datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc),
    # Example values only, not a clinical recommendation.
    max_age={"resp_rate": timedelta(hours=1), "sbp": timedelta(hours=1), "gcs": timedelta(hours=4)},
)
```

| Key | Content |
|-----|---------|
| `status` | `complete` or `incomplete` |
| `result` | output of the function in `app/scores.py`, or `None` if incomplete |
| `as_of` | the time the score applies to |
| `inputs` | each value used, with `observed_at`, `source` and the original value, unit and code |
| `missing` | each input that stopped the score, with a reason |
| `issues` | each observation that was skipped, with a reason and its `observed_at` (`None` if not exact), even if the score is complete |

`missing` reasons are `not_found`, `stale`, `unusable`, `conflicting`, `newer_reading_unusable` and
`skipped_reading_time_unknown` (see [below](#when-a-newer-reading-was-skipped)), plus `between_chart_bands` and
`under_16` for NEWS2 and `sbp_not_above_dbp` for CURB-65. No partial
score is given, even when the available inputs would already be enough for a positive one.

`max_age` has no default because the acceptable age of a reading is a local clinical decision.

## Mapping

| Input | LOINC | Accepted UCUM units |
|-------|-------|---------------------|
| Respiratory rate | 9279-1 | `/min`, `{breaths}/min` |
| Systolic BP | 8480-6, alone or in panel 85354-9 | `mm[Hg]` |
| Diastolic BP | 8462-4, alone or in panel 85354-9 | `mm[Hg]` |
| Pulse | 8867-4 | `/min`, `{beats}/min` |
| SpO2 | 59408-5, or 2708-6 (see NEWS2 below) | `%` |
| Temperature | 8310-5 | `Cel` |
| GCS total | 9269-2 | `{score}`, `1` |
| Urea | 22664-7 | `mmol/L` |
| Urea nitrogen | 14937-7 | `mmol/L` (equal to urea in mmol/L) |
| Urea | 3091-6 | `mg/dL`, x 10 / 60.056 |
| Urea nitrogen (BUN) | 3094-0 | `mg/dL`, x 10 / 28.014 |
| Body weight | 29463-7 | `kg`, `g`, `[lb_av]` |
| Body height | 8302-2 | `cm`, `m`, `[in_i]` |

Any other code or unit is not used. An uncoded unit, such as `"unit": "mmHg"` without
the UCUM `system` and `code`, is also rejected.

Conversions use exact fractions, so a value that is exactly on a threshold stays there: 42.0392 mg/dL of urea is
7 mmol/L and scores no CURB-65 point.

**Urea and BUN differ.** A result of 30 mg/dL is 10.7 mmol/L if it is urea nitrogen but
5.0 mmol/L if it is urea, which falls on opposite sides of the CURB-65 threshold. The
converted value is compared with the published > 7 mmol/L, which is about 19.6 mg/dL BUN.
Rounded US versions of the rule (such as > 19 mg/dL) can differ close to that point.

**qSOFA mentation** counts as altered when GCS is below 15.

**CURB-65 confusion** is defined by a mental test score or disorientation, so it is not
derived from GCS. Pass it as `Reading(value, observed_at, source)`. Its age is elapsed time, not the difference
between clock readings, so it is right when clocks change.

**Age** needs a full `Patient.birthDate`. A year or year and month is not enough.

## NEWS2

```python
out = news2_from_bundle(bundle, as_of=as_of, max_age=max_age, spo2_scale=1)
```

`max_age` needs `resp_rate`, `spo2`, `on_oxygen`, `sbp`, `pulse`, `consciousness` and `temperature_c`.

**SpO2 scale** must be stated on every call and is never inferred from the readings. Use 2 only on the decision
of a competent clinical decision maker for confirmed hypercapnic respiratory failure, otherwise 1. `None` means
nobody has decided, and leaves the score incomplete. A scale recorded in the bundle is not read.

**Consciousness** is an Observation with SNOMED CT code 1104441000000107 (ACVPU scale) and one of these in
`valueCodeableConcept`:

| SNOMED CT | Display | NEWS2 |
|-----------|---------|-------|
| 248234008 | Mentally alert | `alert` |
| 130987000 | Acute confusion | `confusion` |
| 300202002 | Responds to voice | `voice` |
| 450847001 | Responds to pain | `pain` |
| 422768004 | Unresponsive | `unresponsive` |

It is not derived from anything else. A GCS below 15 does not say which level applies or whether the change is
new. The answers to LOINC 80288-4 include "Confused" without saying whether it is new, and those to 67775-7 have
no confusion option, so "Alert" there could hide it.

**Air or oxygen** is an Observation whose *code* is the finding: 722742002 (Breathing room air) or 371825009
(Patient on oxygen). If neither is present the score is incomplete; air is never assumed. One that also has a
value is skipped (`unexpected_value`), because the value could negate the code.

**SpO2** means pulse oximetry. FHIR R4 requires 2708-6 on every SpO2 vital sign and allows 59408-5 beside it, so
both on one Observation is accepted. But 2708-6 alone can also be a blood gas result, so it counts only with the
`vital-signs` category that FHIR requires (`not_pulse_oximetry` otherwise).

**Values between chart bands**, such as SpO2 91.6%, give `between_chart_bands`, as explained in
[news2.md](news2.md). An older reading is not used instead, because that would hide a genuine newer one.
Fahrenheit is not accepted for the same reason: 101 °F is 38.33 °C, and the chart has no rounding rule.

**Blood pressure.** If the systolic chosen for CURB-65 is not above the diastolic, both get `sbp_not_above_dbp`. An
older pair is not used instead. The two can come from different times, for example when the newest panel contains only
one of them, so this reason does not always mean a typing error.

**Panel without a pressure.** The FHIR [blood pressure profile](https://hl7.org/fhir/R4/bp.html) requires both a systolic
and a diastolic component in panel 85354-9. One that is left out, or has no LOINC code, counts as skipped with `no_value`,
just like one with a `dataAbsentReason`. So a newer panel that was attempted but gave no systolic stops an older systolic
from being used. This also applies to a panel that only points to its readings with `hasMember`: it does not matter if it
has the same time as they do, but if it is later, there is no score.

**Age.** NEWS2 is not for people under 16. If `Patient.birthDate` shows this, or is present but unusable, there
is no score. Without a birth date the caller must check. Pregnancy is never checked.

**Timing.** Each reading is checked against its own `max_age`, not against the others, so SpO2 and oxygen status
may come from different times. Compare `observed_at` in `inputs` if that matters.

## Which observations are used

The newest usable reading at `as_of` is used, if it is within `max_age` and no newer one was skipped. An observation is skipped if:

- its status is not `final`, `amended` or `corrected`
- it has no `subject`, an unknown `modifierExtension`, or codes for two different analytes
- its `subject` does not identify one patient across the bundle (`unsupported_subject`, see below)
- it has a [`focus`](https://hl7.org/fhir/R4/observation-definitions.html#Observation.focus) (`unsupported_focus`), which
  names what was measured when that is not the subject, such as a fetus in the mother's record
- it has no `effectiveDateTime` or `effectiveInstant` with a time and time zone
- it was `issued` before it was observed (`issued_before_observed`): one of the two times is wrong, and which one is not
  known. There is no tolerance, so a device clock that runs a few seconds ahead of the server also causes this
- it was observed, or `issued`, after `as_of`, so a score for a past time does not use later results
- it has no numeric value, has a comparator such as `>`, or is outside the range the API accepts
- its value is a `Decimal` that a float cannot hold (`too_many_digits`), because rounding could move it onto a cut-off:
  7.0000000000000001 mmol/L of urea is above 7 and scores a CURB-65 point, but 7.0 does not

Different values with the same newest time are `conflicting`,
however small the difference, because it could cross a threshold.

Times are compared exactly, with every digit given, such as the seven that .NET writes. Only `observed_at` is limited to
microseconds, and shows a finer time rounded up. Two readings can therefore show the same `observed_at` when one is newer.

### When a skipped reading has the same time

It is also `conflicting` if a skipped reading with exactly the same time states something that cannot be true if the
usable one is. A respiratory rate of `>30` contradicts 20, but `>15` does not. Numbers are compared in the score's unit,
and a number that is out of range or has too many digits always contradicts. For consciousness and oxygen the
SNOMED CT codes are compared, even if the oxygen code also has a value.

These skipped readings are only listed in `issues`:

- `registered` and `preliminary` ones, because the final result replaces them
- those with a `focus`, or a period instead of a moment, because they can rightly differ
- those with nothing to compare: no value, an unsupported unit or code, codes for two analytes, or a `2708-6` that may
  be a blood gas result. **A real contradiction in an unsupported unit is therefore not noticed**

Like the rule below, this is a cautious design choice, not a published rule.

### When a newer reading was skipped

An older reading is not used in place of a newer one that was skipped, because the patient may have changed. If SpO2 was
97% an hour ago and `<80%` five minutes ago, the 97% would score 0 on NEWS2 and hide a value that scores 3.
The input is then missing:

| Reason | Meaning |
|--------|---------|
| `newer_reading_unusable` | a skipped reading is newer than the newest usable one |
| `skipped_reading_time_unknown` | a skipped reading has no exact time and may be newer |

The skipped reading is in `issues`. It does not stop the score if it:

- is `entered-in-error` or `cancelled`: it was withdrawn or never completed
- was `issued` after `as_of`, or has no usable `issued` and was observed after `as_of`: it was not known then. One issued by
  `as_of` but dated later was known, so it does stop the score
- has the same time as the reading used and does not contradict it (see above)
- has no exact time but cannot be newer. A date without a time zone may be any moment of that day between UTC-12 and
  UTC+14, a period counts from its end, and nothing is observed after it was `issued`

This applies whatever the reason for skipping, so a pending (`registered`) result also stops the score. `stale` and
`conflicting` are reported first if they apply too. This is a cautious design choice, not a published rule.

### Bundles that are refused

`ValueError` is raised for a bundle that mixes patients, has a `next` or `previous` page, or is not a
`searchset`, `collection` or `document`. Merge all pages and drop those links first.

**Same patient** means the same server and id, because two servers can use one id for different people.
A relative reference (`Patient/1`) is resolved against the `fullUrl` of its own entry, as the
[FHIR rules](https://hl7.org/fhir/R4/bundle.html#references) say. An absolute reference must equal the
Patient entry's `fullUrl`; if that is absent, the bundle is refused. If the observation's entry has no
RESTful `fullUrl`, FHIR gives a relative reference no meaning. It is matched on the id alone only if the Patient's entry
names no server either; otherwise the bundle is refused, because the observation may be from another server. **To fix this,
keep each entry's `fullUrl` when merging pages or building a bundle.** A Patient without an id, or with one that is not a
string, can only be matched by its `fullUrl`.

If the Patient has an id and a RESTful `fullUrl` that names a different one, the bundle is refused: FHIR says the two
[must not disagree](https://hl7.org/fhir/R4/bundle-definitions.html#Bundle.entry.fullUrl), and which is right is not known.

A `fullUrl` that names a server in another form, such as `https://a.example/Observation/1/_history/2`, is not ignored: FHIR does not
allow a version there. On a Patient with an id the bundle is refused, and an Observation with a relative `subject` is skipped
(`unsupported_subject`).

Accepted `subject` references are `Patient/<id>`, `http(s)://<server>/Patient/<id>`, `urn:uuid:` and `urn:oid:`.
A `urn:` reference does not say what it names, so the bundle must contain the Patient with that `fullUrl`, or it is
refused. All others are skipped:

- **Contained patients (`#p`).** The id is [local to one resource](https://hl7.org/fhir/R4/references.html#contained),
  so `#p` in two Observations can be two people.
- **Versioned references (`Patient/1/_history/2`).** They are not resolved to a server. Remove the version upstream.
- **Other resource types**, such as `Group/1`, which is several people, or a `subject.type` other than `Patient`.

## Limits

- If no entry names a server, observations with the same relative `subject` count as one patient. Nothing in such a bundle
  could show that they came from different servers.
- Python's `json.loads` turns every number with a decimal point into a float, so extra digits are lost before the adapter
  sees them. To have them checked, use `json.loads(text, parse_float=Decimal)`.
- If `issued` is absent, the adapter cannot tell when a result became available.
- An amended result replaces the original in most servers. Scoring a past `as_of` then finds
  the amendment `issued` too late and skips it; the original value cannot be recovered.
- Apart from the NEWS2 age check, the adapter does not check adult age, suspected infection or pneumonia. The caller must
  confirm that the score applies.

## Sources

- FHIR R4 [Observation](https://hl7.org/fhir/R4/observation.html),
  [vital signs](https://hl7.org/fhir/R4/observation-vitalsigns.html),
  [status codes](https://hl7.org/fhir/R4/valueset-observation-status.html) and
  [Glasgow example](https://hl7.org/fhir/R4/observation-example-glasgow.html)
- NEWS2: RCP 2017, as cited in [news2.md](news2.md)
- ACVPU and oxygen codes: HL7 UK value sets `https://fhir.hl7.org.uk/ValueSet/UKCore-ACVPU` (0.2.0, draft) and
  `https://fhir.hl7.org.uk/ValueSet/UKCore-InspiredOxygen` (2.1.1, active), read from the package
  [fhir.r4.ukcore.stu3.currentbuild](https://packages.simplifier.net/fhir.r4.ukcore.stu3.currentbuild) 0.31.1-pre-release.
  These are UK profiles, and the ACVPU one is still a draft. The NHS
  [ACVPU](https://nhsconnect.github.io/FHIR-NEWS2/news2_acvpu_guidance.html) and
  [inspired oxygen](https://nhsconnect.github.io/FHIR-NEWS2/news2_inspiredoxygen_guidance.html) guidance (STU3, 2019)
  describes the same structure
- Displays of the SNOMED CT codes, and the LOINC codes 8867-4, 2708-6, 59408-5, 8310-5, 80288-4 and 67775-7, were
  looked up on HL7's server `tx.fhir.org` on 25 December 2026 (SNOMED CT International 2026-07-01, LOINC 2.83).
  loinc.org refused automated access, so its own pages for these six were not read
- LOINC [22664-7](https://loinc.org/22664-7), [3091-6](https://loinc.org/3091-6),
  [3094-0](https://loinc.org/3094-0), [14937-7](https://loinc.org/14937-7)
- [Urea and urea nitrogen conversion](https://en.wikipedia.org/wiki/Blood_urea_nitrogen)
- qSOFA: Singer 2016, DOI [10.1001/jama.2016.0287](https://doi.org/10.1001/jama.2016.0287);
  Seymour 2016, DOI [10.1001/jama.2016.0288](https://doi.org/10.1001/jama.2016.0288).
  GCS below 15 was confirmed from [qsofa.org](https://qsofa.org/what.php), not the paper's full text.
- CURB-65: Lim 2003, DOI [10.1136/thorax.58.5.377](https://doi.org/10.1136/thorax.58.5.377)
