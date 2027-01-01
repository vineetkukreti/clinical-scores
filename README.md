# Clinical Scores

A small, stateless FastAPI service and web page for calculating published bedside scores: CURB-65, qSOFA and BMI.

> Educational demo only. Not a medical device. Clinician judgement prevails. Do not enter real patient data.

## Features

- **CURB-65** pneumonia severity score (Lim et al., Thorax 2003) with per-criterion breakdown and risk tier
- **qSOFA** sepsis screen (Singer et al., JAMA 2016)
- **BMI** with WHO adult categories
- Score-only replies (`?view=score_only`) without tier, hint or category, for AI callers
- Input validation with Pydantic range checks
- Optional API key protection (`X-API-Key` header) for `POST /api/*`
- Stores nothing; scoring functions are pure (`app/scores.py`)
- Single-page HTML UI served at `/`
- Dockerfile with non-root user and health check

## Tech stack

Python 3.12, FastAPI, Uvicorn, Pydantic v2, pytest, Docker.

## Project structure

```
app/
  main.py        # FastAPI app, routes, request models, API-key check
  scores.py      # Pure score functions
  views.py       # Full and score-only reply shapes
  static/        # index.html UI
tests/
Dockerfile
requirements.txt
```

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open http://localhost:8000.

### Docker

```bash
docker build -t clinical-scores .
docker run -p 8000:8000 clinical-scores
```

## Configuration

| Variable | Purpose |
|----------|---------|
| `API_KEY` | Optional. If set, `POST /api/*` requires a matching `X-API-Key` header. |
| `PORT`    | Port used by the Docker image (default `8000`). |

## API

| Method | Path | Body |
|--------|------|------|
| GET  | `/health` | — |
| POST | `/api/curb65` | `confusion`, `urea_mmol_l`, `resp_rate`, `sbp`, `dbp`, `age` |
| POST | `/api/qsofa` | `resp_rate`, `altered_mentation`, `sbp` |
| POST | `/api/bmi` | `weight_kg`, `height_cm` |

### Replies without a conclusion

By default a reply includes a conclusion: `tier` and `hint` for CURB-65 and qSOFA, `category` for BMI. Add `?view=score_only` to any scoring request to leave these out.

Request: `POST /api/qsofa?view=score_only`

```json
{"resp_rate": 24, "altered_mentation": false, "sbp": 120}
```

Reply:

```json
{
  "view": "score_only",
  "score_id": "qsofa",
  "score": 1,
  "max_score": 3,
  "criteria": {"resp_rate_22_or_more": true, "altered_mentation": false, "sbp_100_or_less": false},
  "source": "Singer M et al. JAMA 2016;315(8):801-810. doi:10.1001/jama.2016.0287",
  "disclaimer": "Educational demo only. Not a medical device. Clinician judgement prevails. Do not enter real patient data."
}
```

| Use | When |
|-----|------|
| `full` (default) | A person reads the result. |
| `score_only` | An AI model reads the result together with other text about the case, and should not see a conclusion first. |

- Check that the reply contains `"view": "score_only"`. An unknown view gets a 422, but a misspelled parameter name is ignored and returns the full reply.
- `bmi` is rounded to one decimal in both views. Do not work out a category from it: 24.96 is shown as 25.0 but is below the cutoff of 25.
- The score itself can still influence a model. This option removes only the wording around it.

This is a precaution, not a proven fix. In a [preprint from December 2026](https://arxiv.org/abs/2612.48673), a review status such as "no errors found" made most of the open-weight language models tested less willing to flag errors in medical exam texts. Telling models to ignore it removed only 42% of the shift. The study did not test risk scores, this API or real clinical notes.

## Tests

```bash
pip install pytest httpx
pytest
```

## Status

Educational demo (v0.1.0).
