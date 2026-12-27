"""Read-only Model Context Protocol (MCP) server for Clinical Scores.

Exposes one read-only JSON-RPC 2.0 stdio tool per published score (`score_curb65`,
`score_qsofa`, `score_bmi`). Each tool validates inputs strictly (rejecting missing
inputs, out-of-range values, wrong types, non-finite numbers, and unknown fields)
and delegates calculation to the pure functions in `app.scores`.

Stateless: stores nothing and logs no request payloads.
Educational demo only. Not a medical device. Do not enter real patient data.

Run over stdio:
    python -m app.mcp_server
"""

from __future__ import annotations

import json
import math
import sys
from typing import Any, Callable, TextIO

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from . import main as api_main
from . import scores

PROTOCOL_VERSION = "2025-03-26"
SERVER_INFO = {"name": "clinical-scores-mcp", "version": "0.1.0"}

CITATIONS: dict[str, str] = {
    "curb65": (
        "Lim WS, van der Eerden MM, Laing R, et al. Defining community acquired "
        "pneumonia severity on presentation to hospital: an international "
        "derivation and validation study. Thorax. 2003;58(5):377-382. "
        "doi:10.1136/thorax.58.5.377"
    ),
    "qsofa": (
        "Singer M, Deutschman CS, Seymour CW, et al. The Third International "
        "Consensus Definitions for Sepsis and Septic Shock (Sepsis-3). "
        "JAMA. 2016;315(8):801-810. doi:10.1001/jama.2016.0287"
    ),
    "bmi": (
        "World Health Organization. Obesity: Preventing and Managing the Global "
        "Epidemic. WHO Technical Report Series 894. Geneva: WHO; 2000."
    ),
}

_READ_ONLY_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}


def _check_strict_float(value: Any) -> Any:
    if isinstance(value, bool):
        raise ValueError("must be a number, not a boolean")
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            raise ValueError("must be a finite number")
        return float(value)
    raise ValueError("must be a finite number")


def _check_strict_bool(value: Any) -> Any:
    if not isinstance(value, bool):
        raise ValueError("must be a boolean (true or false)")
    return value


class StrictCurb65In(api_main.Curb65In):
    """Strict MCP input schema for CURB-65 (inherits bounds from app.main.Curb65In)."""

    model_config = ConfigDict(extra="forbid")

    @field_validator("confusion", mode="before")
    @classmethod
    def _validate_confusion(cls, value: Any) -> Any:
        return _check_strict_bool(value)

    @field_validator("urea_mmol_l", "resp_rate", "sbp", "dbp", "age", mode="before")
    @classmethod
    def _validate_numbers(cls, value: Any) -> Any:
        return _check_strict_float(value)


class StrictQsofaIn(api_main.QsofaIn):
    """Strict MCP input schema for qSOFA (inherits bounds from app.main.QsofaIn)."""

    model_config = ConfigDict(extra="forbid")

    @field_validator("altered_mentation", mode="before")
    @classmethod
    def _validate_mentation(cls, value: Any) -> Any:
        return _check_strict_bool(value)

    @field_validator("resp_rate", "sbp", mode="before")
    @classmethod
    def _validate_numbers(cls, value: Any) -> Any:
        return _check_strict_float(value)


class StrictBmiIn(api_main.BmiIn):
    """Strict MCP input schema for BMI (inherits bounds from app.main.BmiIn)."""

    model_config = ConfigDict(extra="forbid")

    @field_validator("weight_kg", "height_cm", mode="before")
    @classmethod
    def _validate_numbers(cls, value: Any) -> Any:
        return _check_strict_float(value)


class _ToolSpec:
    def __init__(
        self,
        name: str,
        score_key: str,
        description: str,
        input_model: type[BaseModel],
        scorer: Callable[..., dict[str, Any]],
    ) -> None:
        self.name = name
        self.score_key = score_key
        self.description = description
        self.input_model = input_model
        self.scorer = scorer

    def descriptor(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_model.model_json_schema(),
            "annotations": dict(_READ_ONLY_ANNOTATIONS),
        }


TOOLS: dict[str, _ToolSpec] = {
    "score_curb65": _ToolSpec(
        name="score_curb65",
        score_key="curb65",
        description=(
            "Calculate the CURB-65 pneumonia severity score (Lim et al., Thorax 2003). "
            "Requires all six observations: confusion (bool), urea_mmol_l (mmol/L, 0-100), "
            "resp_rate (breaths/min, 0-100), sbp (mmHg, 30-300), dbp (mmHg, 10-200), "
            "and age (years, 0-130). Do not invent or assume missing observations."
        ),
        input_model=StrictCurb65In,
        scorer=scores.curb65,
    ),
    "score_qsofa": _ToolSpec(
        name="score_qsofa",
        score_key="qsofa",
        description=(
            "Calculate the qSOFA sepsis screen (Singer et al., JAMA 2016). "
            "Requires all three observations: resp_rate (breaths/min, 0-100), "
            "altered_mentation (bool), and sbp (mmHg, 30-300). "
            "Do not invent or assume missing observations."
        ),
        input_model=StrictQsofaIn,
        scorer=scores.qsofa,
    ),
    "score_bmi": _ToolSpec(
        name="score_bmi",
        score_key="bmi",
        description=(
            "Calculate adult Body Mass Index (BMI) and WHO adult category (WHO TRS 894, 2000). "
            "Requires both observations: weight_kg (>0 to 500) and height_cm (30 to 250). "
            "Do not invent or assume missing observations."
        ),
        input_model=StrictBmiIn,
        scorer=scores.bmi,
    ),
}


def list_tools() -> list[dict[str, Any]]:
    """Return MCP tool descriptors for all registered scores."""
    return [spec.descriptor() for spec in TOOLS.values()]


def _format_validation_refusal(tool_name: str, exc: ValidationError) -> dict[str, Any]:
    missing_fields: list[str] = []
    unknown_fields: list[str] = []
    invalid_fields: list[str] = []
    errors: list[dict[str, Any]] = []

    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ())) or "<input>"
        err_type = err.get("type", "validation_error")
        msg = err.get("msg", "Invalid value")
        if err_type == "missing":
            missing_fields.append(loc)
        elif err_type == "extra_forbidden":
            unknown_fields.append(loc)
        else:
            invalid_fields.append(loc)
        errors.append({"field": loc, "type": err_type, "message": msg})

    if missing_fields and not invalid_fields and not unknown_fields:
        refusal_reason = "missing_input"
    elif unknown_fields and not missing_fields and not invalid_fields:
        refusal_reason = "unknown_field"
    else:
        refusal_reason = "invalid_input"

    payload = {
        "refused": True,
        "tool": tool_name,
        "reason": refusal_reason,
        "missing_fields": missing_fields,
        "unknown_fields": unknown_fields,
        "invalid_fields": invalid_fields,
        "errors": errors,
        "disclaimer": api_main.DISCLAIMER,
    }
    return {
        "isError": True,
        "content": [{"type": "text", "text": json.dumps(payload, allow_nan=False)}],
        "structuredContent": payload,
    }


def call_tool(name: str, arguments: Any) -> dict[str, Any]:
    """Validate inputs strictly and execute the requested read-only score tool."""
    spec = TOOLS.get(name)
    if spec is None:
        payload = {
            "refused": True,
            "tool": name,
            "reason": "unknown_tool",
            "message": f"Unknown tool: {name}",
            "available_tools": list(TOOLS),
        }
        return {
            "isError": True,
            "content": [{"type": "text", "text": json.dumps(payload, allow_nan=False)}],
            "structuredContent": payload,
        }

    if not isinstance(arguments, dict):
        payload = {
            "refused": True,
            "tool": name,
            "reason": "invalid_input",
            "missing_fields": [],
            "unknown_fields": [],
            "invalid_fields": ["<input>"],
            "errors": [
                {
                    "field": "<input>",
                    "type": "dict_type",
                    "message": "Tool arguments must be a JSON object",
                }
            ],
            "disclaimer": api_main.DISCLAIMER,
        }
        return {
            "isError": True,
            "content": [{"type": "text", "text": json.dumps(payload, allow_nan=False)}],
            "structuredContent": payload,
        }

    try:
        validated = spec.input_model.model_validate(arguments)
    except ValidationError as exc:
        return _format_validation_refusal(name, exc)

    try:
        score_result = spec.scorer(**validated.model_dump())
    except ValueError as exc:
        payload = {
            "refused": True,
            "tool": name,
            "reason": "invalid_input",
            "missing_fields": [],
            "unknown_fields": [],
            "invalid_fields": ["<input>"],
            "errors": [{"field": "<input>", "type": "value_error", "message": str(exc)}],
            "disclaimer": api_main.DISCLAIMER,
        }
        return {
            "isError": True,
            "content": [{"type": "text", "text": json.dumps(payload, allow_nan=False)}],
            "structuredContent": payload,
        }

    payload = {
        **score_result,
        "citation": CITATIONS[spec.score_key],
        "disclaimer": api_main.DISCLAIMER,
    }
    return {
        "isError": False,
        "content": [{"type": "text", "text": json.dumps(payload, allow_nan=False)}],
        "structuredContent": payload,
    }


def _jsonrpc_result(msg_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _jsonrpc_error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def handle_message(message: Any) -> dict[str, Any] | None:
    """Handle one parsed JSON-RPC 2.0 MCP message. Returns None for notifications."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _jsonrpc_error(None, -32600, "Invalid Request: expected JSON-RPC 2.0 object")

    method = message.get("method")
    msg_id = message.get("id")
    is_notification = "id" not in message

    if not isinstance(method, str):
        return _jsonrpc_error(msg_id, -32600, "Invalid Request: method must be a string")

    params = message.get("params")
    if params is None:
        params = {}
    elif not isinstance(params, dict):
        return _jsonrpc_error(msg_id, -32602, "Invalid params: expected an object")

    if method == "notifications/initialized":
        return None

    if method == "initialize":
        client_version = params.get("protocolVersion")
        negotiated = client_version if isinstance(client_version, str) and client_version else PROTOCOL_VERSION
        return _jsonrpc_result(
            msg_id,
            {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
                "instructions": (
                    "Read-only clinical scoring tools (CURB-65, qSOFA, BMI). "
                    "Never fabricate missing observations; if any required observation is "
                    "missing or rejected by a tool, report the refusal unchanged."
                ),
            },
        )

    if method == "ping":
        return _jsonrpc_result(msg_id, {})

    if method == "tools/list":
        return _jsonrpc_result(msg_id, {"tools": list_tools()})

    if method == "tools/call":
        tool_name = params.get("name")
        if not isinstance(tool_name, str) or not tool_name:
            return _jsonrpc_error(msg_id, -32602, "Invalid params: 'name' must be a non-empty string")
        arguments = params.get("arguments", {})
        result = call_tool(tool_name, arguments)
        return _jsonrpc_result(msg_id, result)

    if is_notification:
        return None

    return _jsonrpc_error(msg_id, -32601, f"Method not found: {method}")


def serve_stdio(stdin: TextIO | None = None, stdout: TextIO | None = None) -> None:
    """Run the newline-delimited JSON-RPC 2.0 MCP server over stdio."""
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout

    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            response: dict[str, Any] | None = _jsonrpc_error(None, -32700, "Parse error: invalid JSON")
        else:
            response = handle_message(message)

        if response is not None:
            out_stream.write(json.dumps(response, allow_nan=False) + "\n")
            out_stream.flush()


if __name__ == "__main__":
    serve_stdio()
