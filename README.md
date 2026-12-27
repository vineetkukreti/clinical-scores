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
tests/test_api.py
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

## Status

Educational demo (v0.1.0).

## MCP server and evaluation

A stateless, read-only Model Context Protocol (MCP) server over stdio exposes one tool per score (`score_curb65`, `score_qsofa`, `score_bmi`) backed directly by `app/scores.py`. Missing inputs, unknown fields, non-finite numbers, type mismatches, and out-of-range values are refused unchanged (`isError: true`).

```bash
python -m app.mcp_server
```

`evals/cases.json` contains 50 synthetic vignettes (30 scorable including boundary cases, 13 missing-input cases, and 7 out-of-range refusal cases) and `evals/mcp_eval.py` compares text-only scoring against MCP tool calling while counting **wrong scores**, **made-up missing values**, and **ignored refusals** separately:

```bash
# Offline self-check (no paid API calls; verifies all 50 cases against the MCP server)
python -m evals.mcp_eval

# Opt-in live comparison against an OpenAI-compatible Chat Completions endpoint
OPENAI_API_KEY=... python -m evals.mcp_eval --live --model gpt-4o-mini
```
