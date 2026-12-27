"""Clinical Scores: small stateless calculator API (CURB-65, qSOFA, BMI).

Educational demo using published formulas. It stores nothing and logs no request
bodies. Do not enter real patient data.
"""

from __future__ import annotations

import hmac
import os
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

from . import scores
from .units import UREA_INPUTS, resolve_urea

API_KEY = os.getenv("API_KEY")  # when set, POST /api/* requires header X-API-Key
STATIC_DIR = Path(__file__).parent / "static"
DISCLAIMER = "Educational demo only. Not a medical device. Clinician judgement prevails. Do not enter real patient data."

app = FastAPI(title="Clinical Scores", version="0.1.0", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def require_api_key(x_api_key: Optional[str] = Header(None)) -> None:
    if API_KEY and not hmac.compare_digest(x_api_key or "", API_KEY):
        raise HTTPException(401, "Invalid or missing X-API-Key")


class Curb65In(BaseModel):
    confusion: bool
    # Exactly one of these three. The mg/dL limits are 100 mmol/L converted and rounded down.
    urea_mmol_l: Optional[float] = Field(None, ge=0, le=100)
    urea_mg_dl: Optional[float] = Field(None, ge=0, le=600, strict=True)
    bun_mg_dl: Optional[float] = Field(None, ge=0, le=280, strict=True)
    resp_rate: float = Field(..., ge=0, le=100)
    sbp: float = Field(..., ge=30, le=300)
    dbp: float = Field(..., ge=10, le=200)
    age: float = Field(..., ge=0, le=130)

    @model_validator(mode="after")
    def _one_urea_value(self):
        self.urea()
        return self

    def urea(self) -> dict:
        return resolve_urea(self.urea_mmol_l, self.urea_mg_dl, self.bun_mg_dl)


class QsofaIn(BaseModel):
    resp_rate: float = Field(..., ge=0, le=100)
    altered_mentation: bool
    sbp: float = Field(..., ge=30, le=300)


class BmiIn(BaseModel):
    weight_kg: float = Field(..., gt=0, le=500)
    height_cm: float = Field(..., ge=30, le=250)


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "scores": ["curb65", "qsofa", "bmi"], "auth_required": bool(API_KEY)}


@app.post("/api/curb65", dependencies=[Depends(require_api_key)])
def post_curb65(body: Curb65In):
    urea = body.urea()
    others = body.model_dump(exclude=set(UREA_INPUTS))
    return {**scores.curb65(urea_mmol_l=urea["used_mmol_l"], **others), "urea": urea, "disclaimer": DISCLAIMER}


@app.post("/api/qsofa", dependencies=[Depends(require_api_key)])
def post_qsofa(body: QsofaIn):
    return {**scores.qsofa(**body.model_dump()), "disclaimer": DISCLAIMER}


@app.post("/api/bmi", dependencies=[Depends(require_api_key)])
def post_bmi(body: BmiIn):
    return {**scores.bmi(**body.model_dump()), "disclaimer": DISCLAIMER}
