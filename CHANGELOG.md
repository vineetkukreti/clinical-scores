# Changelog

## Unreleased

### Changed

- **Breaking for clients that send extra fields:** `POST /api/curb65`, `/api/qsofa` and `/api/bmi` now return 422 when the
  JSON body has a field the API does not know. The error names the field. These fields used to be ignored, so a BMI request
  with `units: "imperial"` was scored as kilograms with no warning. To upgrade, send only the fields listed in the README.
  Scores for requests without extra fields are unchanged.
