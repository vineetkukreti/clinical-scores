# Urea units in CURB-65

CURB-65 gives one point for urea **above 7 mmol/L** ([Lim et al., Thorax 2003;58:377-82](https://doi.org/10.1136/thorax.58.5.377)).
Labs report the same sample in three ways, and a number from one can look plausible in another.
`POST /api/curb65` takes exactly one of these fields:

| Field | Lab report says | To mmol/L | 7 mmol/L is |
|-------|-----------------|-----------|-------------|
| `urea_mmol_l` | Urea, mmol/L | x 1 | 7 |
| `urea_mg_dl` | Urea, mg/dL | x 10 / 60.056 | 42.0392 |
| `bun_mg_dl` | Urea nitrogen or BUN, mg/dL | x 10 / 28.014 | 19.6098 |

**Urea and BUN in mg/dL are not the same.** BUN counts only the nitrogen in urea, so the same
number means 2.14 times more urea.

## Why it matters

A 70-year-old with no other criterion and a lab result of 14:

| Sent as | Urea scored | CURB-65 | Tier |
|---------|-------------|---------|------|
| `bun_mg_dl: 14` | 5.0 mmol/L | 1 | low |
| `urea_mmol_l: 14` (wrong unit) | 14 mmol/L | 2 | moderate |

The API cannot detect the second case, because 14 mmol/L is a possible urea value. It does not guess
the unit from the size of the number. The response therefore states what was scored, so it can be
compared with the lab report, and the web page has no preselected unit:

```json
"urea": {
  "input": "bun_mg_dl",
  "analyte": "urea nitrogen (BUN)",
  "value": 14.0,
  "unit": "mg/dL",
  "used_mmol_l": 4.997501249375313
}
```

## Rules

- None, or more than one, of the three fields returns 422, even if two values would agree.
- `used_mmol_l` is the unrounded value compared with the threshold. Conversion uses exact fractions,
  so 19.6098 mg/dL of BUN is exactly 7 mmol/L and does not score.
- US versions of the rule often use a rounded BUN cut-off such as > 19 mg/dL. This service converts and
  applies the published > 7 mmol/L, so a BUN from just above 19 up to 19.6098 does not score here.
- `scores.curb65()` still takes mmol/L only. Use `units.resolve_urea()` to convert first.

## Source of the factors

mg/dL to mmol/L is 10 / molar mass. Atomic weights are the abridged standard values from
[CIAAW](https://www.ciaaw.org/abridged-atomic-weights.htm): C 12.011, H 1.008, N 14.007, O 15.999.
Urea, CO(NH2)2, is 60.056 g/mol, and its two nitrogen atoms are 28.014 g/mol.
