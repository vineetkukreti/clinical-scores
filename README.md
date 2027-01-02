# Clinical Scores

A small, stateless FastAPI service and web page for calculating published bedside scores: CURB-65, qSOFA and BMI.

> Educational demo only. Not a medical device. Clinician judgement prevails. Do not enter real patient data.

## Features

- **CURB-65** pneumonia severity score (Lim et al., Thorax 2003) with per-criterion breakdown and risk tier
- **qSOFA** sepsis screen (Singer et al., JAMA 2016)
- **BMI** with WHO adult categories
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
  static/        # index.html UI
scripts/run_tests.py  # pytest wrapper: passed, failed or did not run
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

## Tests

```bash
pip install pytest httpx
pytest
```

In CI or from an agent, use the wrapper. It tells a failed test from a suite that never ran, for example because a package is missing:

```bash
python scripts/run_tests.py -q -x
```

| Last line | Exit code | Meaning |
|-----------|-----------|---------|
| `passed: …` | 0 | At least one test ran and nothing failed |
| `failed: …` | 1 | A test ran and failed: look at the code |
| `did not run: …` | 2 | A file did not load, the run broke off, or no test was executed: look at the environment or the import first |

`--baseline main` first runs the committed suite of `main` in a temporary folder, with the same Python, and stops if that does not run either. All other arguments go to pytest, except `--junitxml`, which the wrapper needs itself. A `passed` only says that these tests passed, not that a score is clinically valid.

To run it in a fresh environment with [uv](https://docs.astral.sh/uv/):

```bash
uv run --no-project --with-requirements requirements.txt --with pytest --with httpx \
  python scripts/run_tests.py -q -x
```

## Status

Educational demo (v0.1.0).
