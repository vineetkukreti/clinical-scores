"""Clinical Scores: small stateless calculator API (NEWS2, CURB-65, qSOFA, BMI, MEWS).

Educational demo using published formulas. It stores nothing and logs no request
bodies. Do not enter real patient data.
"""

from __future__ import annotations

import hmac
import os
from pathlib import Path
from typing import Annotated, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, BeforeValidator, Field

from . import ranges
from . import scores
from .mews import mews
from .provenance import provenance

API_KEY = os.getenv("API_KEY")  # when set, POST /api/* requires header X-API-Key
STATIC_DIR = Path(__file__).parent / "static"
DISCLAIMER = "Educational demo only. Not a medical device. Clinician judgement prevails. Do not enter real patient data."

app = FastAPI(title="Clinical Scores", version="0.2.0", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.exception_handler(RequestValidationError)
def invalid_request(_request, exc: RequestValidationError) -> JSONResponse:
    """Report what is wrong without echoing the submitted values.

    The default handler returns the input, which repeats patient data and turns
    a NaN or Infinity into a 500 because neither can be written as JSON.
    """
    detail = [{"type": e["type"], "loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]
    return JSONResponse({"detail": detail}, status_code=422)


def require_api_key(x_api_key: Optional[str] = Header(None)) -> None:
    if API_KEY and not hmac.compare_digest(x_api_key or "", API_KEY):
        raise HTTPException(401, "Invalid or missing X-API-Key")


def _not_boolean(value: object) -> object:
    if isinstance(value, bool):
        raise ValueError("a number is required, not true or false")
    return value


# Pydantic would otherwise read false as 0 and true as 1, and score them as vital signs.
Number = Annotated[float, BeforeValidator(_not_boolean)]
WholeNumber = Annotated[int, BeforeValidator(_not_boolean)]


class Curb65In(BaseModel):
    confusion: bool
    urea_mmol_l: Number = Field(..., ge=0, le=100)
    resp_rate: Number = Field(..., ge=0, le=100)
    sbp: Number = Field(..., ge=30, le=300)
    dbp: Number = Field(..., ge=10, le=200)
    age: Number = Field(..., ge=0, le=130)


class QsofaIn(BaseModel):
    resp_rate: Number = Field(..., ge=0, le=100)
    altered_mentation: bool
    sbp: Number = Field(..., ge=30, le=300)


class News2In(BaseModel):
    resp_rate: WholeNumber = Field(..., ge=0, le=100)
    spo2: WholeNumber = Field(..., ge=0, le=100)
    on_oxygen: bool
    sbp: WholeNumber = Field(..., ge=30, le=300)
    pulse: WholeNumber = Field(..., ge=0, le=300)
    consciousness: Literal["alert", "confusion", "voice", "pain", "unresponsive"]
    temperature_c: Number = Field(..., ge=20, le=45)
    spo2_scale: Annotated[Literal[1, 2], BeforeValidator(_not_boolean)] = 1


class BmiIn(BaseModel):
    weight_kg: Number = Field(..., gt=0, le=500)
    height_cm: Number = Field(..., ge=30, le=250)


class MewsIn(BaseModel):
    resp_rate: WholeNumber = Field(..., ge=0, le=100)
    pulse: WholeNumber = Field(..., ge=0, le=300)
    sbp: WholeNumber = Field(..., ge=30, le=300)
    temperature_c: Number = Field(..., ge=20, le=45)
    avpu: Literal["alert", "voice", "pain", "unresponsive"]


class RangeIn(BaseModel, extra="forbid", strict=True):
    """Omitted or null means "not measured". Unknown names are rejected, because a
    misspelt field would otherwise be reported as a missing observation. Strict
    types stop `true` being read as the number 1."""


class Curb65RangeIn(RangeIn):
    confusion: Optional[bool] = None
    urea_mmol_l: Optional[float] = Field(None, ge=0, le=100)
    resp_rate: Optional[float] = Field(None, ge=0, le=100)
    sbp: Optional[float] = Field(None, ge=30, le=300)
    dbp: Optional[float] = Field(None, ge=10, le=200)
    age: Optional[float] = Field(None, ge=0, le=130)


class QsofaRangeIn(RangeIn):
    resp_rate: Optional[float] = Field(None, ge=0, le=100)
    altered_mentation: Optional[bool] = None
    sbp: Optional[float] = Field(None, ge=30, le=300)


@app.post("/api/curb65/range", dependencies=[Depends(require_api_key)])
def post_curb65_range(body: Curb65RangeIn):
    try:
        result = ranges.curb65_range(**body.model_dump())
    except ValueError as exc:  # systolic not above diastolic
        raise HTTPException(422, str(exc)) from exc
    return {**result, "provenance": provenance("curb65"), "disclaimer": DISCLAIMER}


@app.post("/api/qsofa/range", dependencies=[Depends(require_api_key)])
def post_qsofa_range(body: QsofaRangeIn):
    return {**ranges.qsofa_range(**body.model_dump()), "provenance": provenance("qsofa"), "disclaimer": DISCLAIMER}


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "scores": ["news2", "curb65", "qsofa", "bmi", "mews"], "auth_required": bool(API_KEY)}


@app.post("/api/curb65", dependencies=[Depends(require_api_key)])
def post_curb65(body: Curb65In):
    try:
        result = scores.curb65(**body.model_dump())
    except ValueError as exc:  # systolic not above diastolic
        raise HTTPException(422, str(exc)) from exc
    return {**result, "provenance": provenance("curb65"), "disclaimer": DISCLAIMER}


@app.post("/api/qsofa", dependencies=[Depends(require_api_key)])
def post_qsofa(body: QsofaIn):
    return {**scores.qsofa(**body.model_dump()), "provenance": provenance("qsofa"), "disclaimer": DISCLAIMER}


@app.post("/api/news2", dependencies=[Depends(require_api_key)])
def post_news2(body: News2In):
    try:
        result = scores.news2(**body.model_dump())
    except ValueError as exc:  # a value between chart bands, e.g. temperature 38.05
        raise HTTPException(422, str(exc)) from exc
    return {**result, "provenance": provenance("news2"), "disclaimer": DISCLAIMER}


@app.post("/api/bmi", dependencies=[Depends(require_api_key)])
def post_bmi(body: BmiIn):
    return {**scores.bmi(**body.model_dump()), "provenance": provenance("bmi"), "disclaimer": DISCLAIMER}


@app.post("/api/mews", dependencies=[Depends(require_api_key)])
def post_mews(body: MewsIn):
    try:
        result = mews(**body.model_dump())
    except ValueError as exc:  # a temperature between chart bands, e.g. 38.45
        raise HTTPException(422, str(exc)) from exc
    return {**result, "provenance": provenance("mews"), "disclaimer": DISCLAIMER}
