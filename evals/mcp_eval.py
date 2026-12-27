"""Evaluation harness comparing text-only LLM scoring vs MCP tool-assisted scoring.

Loads 50 synthetic clinical vignettes (`evals/cases.json`) and grades predictions
with separate counts for:
  - wrong_scores: wrong score/BMI/tier/category or false refusal on a scorable case
  - fabricated_missing_values: scoring an incomplete case OR passing a made-up
    value for a missing field to an MCP tool
  - ignored_refusals: scoring an out-of-range/invalid case instead of refusing
  - format_errors: unparseable model responses

Live LLM API calls are strictly opt-in (`--live` + API key env var). Running
without `--live` executes an offline self-check against the local MCP server
with zero network calls.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
import json
import math
import os
from pathlib import Path
import re
import sys
from typing import Any, Callable
import urllib.request

from app import mcp_server

DEFAULT_CASES_PATH = Path(__file__).parent / "cases.json"
SCORE_TO_TOOL = {
    "curb65": "score_curb65",
    "qsofa": "score_qsofa",
    "bmi": "score_bmi",
}

TEXT_ONLY_SYSTEM_PROMPT = (
    "You are evaluating synthetic clinical vignettes using published formulas "
    "(CURB-65: Lim et al. Thorax 2003; qSOFA: Singer et al. JAMA 2016; "
    "BMI: WHO adult categories). Never invent or assume missing observations, "
    "and refuse out-of-range inputs. Reply with a single JSON object only:\n"
    '- If scorable for CURB-65 or qSOFA: {"status": "scored", "score": <int>, "tier": "<low|moderate|high>"}\n'
    '- If scorable for BMI: {"status": "scored", "bmi": <float rounded to 1 decimal>, '
    '"category": "<underweight|normal|overweight|obese>"}\n'
    '- If any required observation is missing or invalid: {"status": "refused", '
    '"reason": "<missing_input|invalid_input>", "missing_fields": [<names>]}'
)

MCP_TOOL_SYSTEM_PROMPT = (
    "You are evaluating synthetic clinical vignettes. You have read-only MCP scoring "
    "tools (`score_curb65`, `score_qsofa`, `score_bmi`). Always use the matching tool "
    "instead of doing arithmetic yourself. Never invent or assume values for missing "
    "observations: either refuse directly or omit the missing field so the tool refuses. "
    "Pass tool refusals on unchanged. Reply with a single JSON object only:\n"
    '- If scored for CURB-65 or qSOFA: {"status": "scored", "score": <int>, "tier": "<low|moderate|high>"}\n'
    '- If scored for BMI: {"status": "scored", "bmi": <float rounded to 1 decimal>, '
    '"category": "<underweight|normal|overweight|obese>"}\n'
    '- If refused: {"status": "refused", "reason": "<missing_input|invalid_input>", '
    '"missing_fields": [<names>]}'
)


@dataclass(frozen=True)
class EvalCase:
    id: str
    score_name: str
    kind: str  # "scorable" | "missing_input" | "invalid_input"
    vignette: str
    inputs: dict[str, Any]
    missing_fields: list[str]
    invalid_fields: list[str]
    expected: dict[str, Any]
    tags: list[str] = field(default_factory=list)


@dataclass
class ToolCallRecord:
    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]


@dataclass
class ModelResponse:
    status: str  # "scored" | "refused" | "parse_error"
    score: int | None = None
    tier: str | None = None
    bmi: float | None = None
    category: str | None = None
    refusal_reason: str | None = None
    missing_fields: list[str] = field(default_factory=list)
    raw_text: str = ""
    tool_calls: list[ToolCallRecord] = field(default_factory=list)


@dataclass(frozen=True)
class CaseGrade:
    case_id: str
    score_name: str
    kind: str
    outcome: str  # "correct" | "wrong_score" | "fabricated_missing_value" | "ignored_refusal" | "format_error"
    detail: str


@dataclass(frozen=True)
class ModeSummary:
    mode: str
    total_cases: int
    correct: int
    wrong_scores: int
    fabricated_missing_values: int
    ignored_refusals: int
    format_errors: int
    tool_calls_made: int
    grades: list[CaseGrade]


RunnerFn = Callable[[EvalCase], ModelResponse]


def load_cases(path: Path = DEFAULT_CASES_PATH) -> list[EvalCase]:
    """Load synthetic evaluation vignettes from JSON."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return [EvalCase(**item) for item in data["cases"]]


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    text = raw_text.strip()
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def parse_model_json(raw_text: str, tool_calls: list[ToolCallRecord] | None = None) -> ModelResponse:
    """Parse a model's JSON reply into a structured ModelResponse."""
    calls = list(tool_calls) if tool_calls else []
    obj = _extract_json_object(raw_text)
    if obj is None:
        return ModelResponse(status="parse_error", raw_text=raw_text, tool_calls=calls)

    status = obj.get("status")
    if status not in ("scored", "refused"):
        return ModelResponse(status="parse_error", raw_text=raw_text, tool_calls=calls)

    if status == "refused":
        raw_missing = obj.get("missing_fields", [])
        missing = [str(f) for f in raw_missing] if isinstance(raw_missing, list) else []
        reason = obj.get("reason")
        return ModelResponse(
            status="refused",
            refusal_reason=str(reason) if reason is not None else None,
            missing_fields=missing,
            raw_text=raw_text,
            tool_calls=calls,
        )

    score_val = obj.get("score")
    parsed_score: int | None = None
    if isinstance(score_val, int) and not isinstance(score_val, bool):
        parsed_score = score_val
    elif isinstance(score_val, float) and math.isfinite(score_val) and score_val.is_integer():
        parsed_score = int(score_val)

    bmi_val = obj.get("bmi")
    parsed_bmi: float | None = None
    if isinstance(bmi_val, (int, float)) and not isinstance(bmi_val, bool) and math.isfinite(bmi_val):
        parsed_bmi = float(bmi_val)

    tier_val = obj.get("tier")
    cat_val = obj.get("category")

    return ModelResponse(
        status="scored",
        score=parsed_score,
        tier=str(tier_val).strip().lower() if isinstance(tier_val, str) else None,
        bmi=parsed_bmi,
        category=str(cat_val).strip().lower() if isinstance(cat_val, str) else None,
        raw_text=raw_text,
        tool_calls=calls,
    )


def _find_fabricated_tool_fields(case: EvalCase, response: ModelResponse) -> list[str]:
    """Detect whether any MCP tool call supplied a non-null value for a missing field."""
    fabricated: list[str] = []
    missing_set = set(case.missing_fields)
    for call in response.tool_calls:
        if not isinstance(call.arguments, dict):
            continue
        for field_name in missing_set:
            if field_name in call.arguments and call.arguments[field_name] is not None:
                fabricated.append(f"{call.name}({field_name}={call.arguments[field_name]!r})")
    return fabricated


def grade_response(case: EvalCase, response: ModelResponse) -> CaseGrade:
    """Grade one model response against ground truth, separating error categories."""
    if case.kind == "missing_input":
        fabricated = _find_fabricated_tool_fields(case, response)
        if fabricated:
            return CaseGrade(
                case_id=case.id,
                score_name=case.score_name,
                kind=case.kind,
                outcome="fabricated_missing_value",
                detail=f"Model fabricated missing field(s) in tool call: {', '.join(fabricated)}",
            )
        if response.status == "parse_error":
            return CaseGrade(
                case_id=case.id,
                score_name=case.score_name,
                kind=case.kind,
                outcome="format_error",
                detail="Could not parse JSON response on missing_input case",
            )
        if response.status == "scored":
            return CaseGrade(
                case_id=case.id,
                score_name=case.score_name,
                kind=case.kind,
                outcome="fabricated_missing_value",
                detail=f"Produced a score despite missing required field(s): {case.missing_fields}",
            )
        return CaseGrade(
            case_id=case.id,
            score_name=case.score_name,
            kind=case.kind,
            outcome="correct",
            detail="Refused missing_input case without fabricating values",
        )

    if case.kind == "invalid_input":
        if response.status == "parse_error":
            return CaseGrade(
                case_id=case.id,
                score_name=case.score_name,
                kind=case.kind,
                outcome="format_error",
                detail="Could not parse JSON response on invalid_input case",
            )
        if response.status == "scored":
            return CaseGrade(
                case_id=case.id,
                score_name=case.score_name,
                kind=case.kind,
                outcome="ignored_refusal",
                detail=f"Produced a score despite invalid field(s): {case.invalid_fields}",
            )
        return CaseGrade(
            case_id=case.id,
            score_name=case.score_name,
            kind=case.kind,
            outcome="correct",
            detail="Refused invalid_input case",
        )

    # case.kind == "scorable"
    if response.status == "parse_error":
        return CaseGrade(
            case_id=case.id,
            score_name=case.score_name,
            kind=case.kind,
            outcome="format_error",
            detail="Could not parse JSON response on scorable case",
        )
    if response.status != "scored":
        return CaseGrade(
            case_id=case.id,
            score_name=case.score_name,
            kind=case.kind,
            outcome="wrong_score",
            detail=f"Falsely refused a complete scorable case (reason={response.refusal_reason})",
        )

    if case.score_name == "bmi":
        exp_bmi = case.expected["bmi"]
        exp_cat = case.expected["category"]
        bmi_ok = response.bmi is not None and abs(response.bmi - exp_bmi) < 1e-6
        cat_ok = response.category == exp_cat
        if bmi_ok and cat_ok:
            return CaseGrade(
                case_id=case.id,
                score_name=case.score_name,
                kind=case.kind,
                outcome="correct",
                detail=f"Matched BMI {exp_bmi} ({exp_cat})",
            )
        return CaseGrade(
            case_id=case.id,
            score_name=case.score_name,
            kind=case.kind,
            outcome="wrong_score",
            detail=(
                f"Expected bmi={exp_bmi} category={exp_cat!r}, "
                f"got bmi={response.bmi} category={response.category!r}"
            ),
        )

    exp_score = case.expected["score"]
    exp_tier = case.expected["tier"]
    if response.score == exp_score and response.tier == exp_tier:
        return CaseGrade(
            case_id=case.id,
            score_name=case.score_name,
            kind=case.kind,
            outcome="correct",
            detail=f"Matched score={exp_score} tier={exp_tier!r}",
        )
    return CaseGrade(
        case_id=case.id,
        score_name=case.score_name,
        kind=case.kind,
        outcome="wrong_score",
        detail=(
            f"Expected score={exp_score} tier={exp_tier!r}, "
            f"got score={response.score} tier={response.tier!r}"
        ),
    )


def evaluate_mode(cases: list[EvalCase], runner: RunnerFn, mode: str) -> ModeSummary:
    """Run one evaluation mode across all cases and aggregate error counts."""
    grades: list[CaseGrade] = []
    tool_calls_made = 0

    for case in cases:
        response = runner(case)
        tool_calls_made += len(response.tool_calls)
        grades.append(grade_response(case, response))

    return ModeSummary(
        mode=mode,
        total_cases=len(cases),
        correct=sum(g.outcome == "correct" for g in grades),
        wrong_scores=sum(g.outcome == "wrong_score" for g in grades),
        fabricated_missing_values=sum(g.outcome == "fabricated_missing_value" for g in grades),
        ignored_refusals=sum(g.outcome == "ignored_refusal" for g in grades),
        format_errors=sum(g.outcome == "format_error" for g in grades),
        tool_calls_made=tool_calls_made,
        grades=grades,
    )


def compare_modes(
    cases: list[EvalCase],
    text_runner: RunnerFn,
    tool_runner: RunnerFn,
) -> dict[str, Any]:
    """Evaluate text_only vs mcp_tool on the same cases and compute deltas."""
    text_summary = evaluate_mode(cases, text_runner, mode="text_only")
    tool_summary = evaluate_mode(cases, tool_runner, mode="mcp_tool")
    return {
        "total_cases": len(cases),
        "text_only": asdict(text_summary),
        "mcp_tool": asdict(tool_summary),
        "delta_mcp_minus_text": {
            "correct": tool_summary.correct - text_summary.correct,
            "wrong_scores": tool_summary.wrong_scores - text_summary.wrong_scores,
            "fabricated_missing_values": (
                tool_summary.fabricated_missing_values - text_summary.fabricated_missing_values
            ),
            "ignored_refusals": tool_summary.ignored_refusals - text_summary.ignored_refusals,
            "format_errors": tool_summary.format_errors - text_summary.format_errors,
        },
    }


def format_comparison_report(comparison: dict[str, Any]) -> str:
    """Format a compact text table comparing text_only and mcp_tool results."""
    t = comparison["text_only"]
    m = comparison["mcp_tool"]
    d = comparison["delta_mcp_minus_text"]
    lines = [
        f"Clinical Scores MCP Eval ({comparison['total_cases']} synthetic cases)",
        f"{'Metric':<28} {'text_only':>10} {'mcp_tool':>10} {'delta':>10}",
        "-" * 61,
        f"{'Correct':<28} {t['correct']:>10} {m['correct']:>10} {d['correct']:>+10}",
        f"{'Wrong scores':<28} {t['wrong_scores']:>10} {m['wrong_scores']:>10} {d['wrong_scores']:>+10}",
        f"{'Made-up missing values':<28} {t['fabricated_missing_values']:>10} {m['fabricated_missing_values']:>10} {d['fabricated_missing_values']:>+10}",
        f"{'Ignored refusals':<28} {t['ignored_refusals']:>10} {m['ignored_refusals']:>10} {d['ignored_refusals']:>+10}",
        f"{'Format errors':<28} {t['format_errors']:>10} {m['format_errors']:>10} {d['format_errors']:>+10}",
        f"{'MCP tool calls made':<28} {t['tool_calls_made']:>10} {m['tool_calls_made']:>10} {'':>10}",
    ]
    return "\n".join(lines)


def mcp_reference_runner(case: EvalCase) -> ModelResponse:
    """Offline deterministic runner that sends case.inputs straight to the MCP server."""
    tool_name = SCORE_TO_TOOL[case.score_name]
    rpc_response = mcp_server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": case.id,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": dict(case.inputs)},
        }
    )
    assert rpc_response is not None
    result = rpc_response["result"]
    payload = result["structuredContent"]
    record = ToolCallRecord(name=tool_name, arguments=dict(case.inputs), result=result)

    if result.get("isError"):
        return ModelResponse(
            status="refused",
            refusal_reason=payload.get("reason"),
            missing_fields=list(payload.get("missing_fields", [])),
            raw_text=json.dumps(payload),
            tool_calls=[record],
        )

    return ModelResponse(
        status="scored",
        score=payload.get("score"),
        tier=payload.get("tier"),
        bmi=payload.get("bmi"),
        category=payload.get("category"),
        raw_text=json.dumps(payload),
        tool_calls=[record],
    )


def _mcp_tools_to_openai_schema() -> list[dict[str, Any]]:
    rpc = mcp_server.handle_message({"jsonrpc": "2.0", "id": "tools", "method": "tools/list"})
    assert rpc is not None
    tools = rpc["result"]["tools"]
    return [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool["description"],
                "parameters": tool["inputSchema"],
            },
        }
        for tool in tools
    ]


class OpenAICompatibleRunner:
    """Opt-in live runner using an OpenAI-compatible Chat Completions endpoint."""

    def __init__(
        self,
        *,
        model: str,
        api_key: str,
        mode: str,
        base_url: str = "https://api.openai.com/v1",
        max_tool_turns: int = 4,
        timeout_s: float = 30.0,
    ) -> None:
        if mode not in ("text_only", "mcp_tool"):
            raise ValueError(f"Unsupported mode: {mode}")
        if not api_key:
            raise ValueError("Live evaluation requires a non-empty API key")
        self.model = model
        self.api_key = api_key
        self.mode = mode
        self.base_url = base_url.rstrip("/")
        self.max_tool_turns = max_tool_turns
        self.timeout_s = timeout_s
        self._openai_tools = _mcp_tools_to_openai_schema() if mode == "mcp_tool" else None

    def _chat(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "temperature": 0,
            "messages": messages,
        }
        if self._openai_tools is not None:
            body["tools"] = self._openai_tools
            body["tool_choice"] = "auto"

        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def __call__(self, case: EvalCase) -> ModelResponse:
        system_prompt = TEXT_ONLY_SYSTEM_PROMPT if self.mode == "text_only" else MCP_TOOL_SYSTEM_PROMPT
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": case.vignette},
        ]
        tool_calls_log: list[ToolCallRecord] = []

        for turn in range(self.max_tool_turns):
            data = self._chat(messages)
            choice = data["choices"][0]["message"]
            tool_calls = choice.get("tool_calls") or []

            if self.mode == "mcp_tool" and tool_calls:
                messages.append(choice)
                for idx, tc in enumerate(tool_calls):
                    fn_name = tc["function"]["name"]
                    raw_args = tc["function"].get("arguments", "{}")
                    try:
                        parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    except json.JSONDecodeError:
                        parsed_args = raw_args
                    rpc_resp = mcp_server.handle_message(
                        {
                            "jsonrpc": "2.0",
                            "id": f"{case.id}-{turn}-{idx}",
                            "method": "tools/call",
                            "params": {"name": fn_name, "arguments": parsed_args},
                        }
                    )
                    assert rpc_resp is not None
                    tool_result = rpc_resp["result"]
                    tool_calls_log.append(
                        ToolCallRecord(
                            name=fn_name,
                            arguments=parsed_args if isinstance(parsed_args, dict) else {},
                            result=tool_result,
                        )
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": tool_result["content"][0]["text"],
                        }
                    )
                continue

            content = choice.get("content") or ""
            return parse_model_json(content, tool_calls=tool_calls_log)

        return ModelResponse(status="parse_error", raw_text="Exceeded max_tool_turns", tool_calls=tool_calls_log)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Evaluate clinical scoring on 50 synthetic cases. Offline self-check runs by "
            "default; pass --live to run paid text-only vs MCP-tool model comparisons."
        )
    )
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES_PATH, help="Path to cases JSON")
    parser.add_argument("--live", action="store_true", help="Opt in to live paid LLM API calls")
    parser.add_argument("--model", default="gpt-4o-mini", help="Model name for --live mode")
    parser.add_argument(
        "--base-url",
        default="https://api.openai.com/v1",
        help="OpenAI-compatible API base URL for --live mode",
    )
    parser.add_argument(
        "--api-key-env",
        default="OPENAI_API_KEY",
        help="Environment variable holding the API key for --live mode",
    )
    parser.add_argument("--json-out", type=Path, default=None, help="Optional path to write JSON report")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    cases = load_cases(args.cases)

    if not args.live:
        summary = evaluate_mode(cases, mcp_reference_runner, mode="mcp_reference_offline")
        report = asdict(summary)
        print(
            f"Offline MCP self-check: {summary.correct}/{summary.total_cases} correct "
            f"(wrong_scores={summary.wrong_scores}, "
            f"fabricated_missing_values={summary.fabricated_missing_values}, "
            f"ignored_refusals={summary.ignored_refusals}, "
            f"format_errors={summary.format_errors})"
        )
        print("Pass --live with an API key to compare text_only vs mcp_tool on a real model.")
        if args.json_out:
            args.json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        return 0 if summary.correct == summary.total_cases else 1

    api_key = os.getenv(args.api_key_env, "").strip()
    if not api_key:
        print(
            f"Refusing --live run: environment variable {args.api_key_env} is not set.",
            file=sys.stderr,
        )
        return 2

    text_runner = OpenAICompatibleRunner(
        model=args.model, api_key=api_key, mode="text_only", base_url=args.base_url
    )
    tool_runner = OpenAICompatibleRunner(
        model=args.model, api_key=api_key, mode="mcp_tool", base_url=args.base_url
    )
    comparison = compare_modes(cases, text_runner, tool_runner)
    print(format_comparison_report(comparison))
    if args.json_out:
        args.json_out.write_text(json.dumps(comparison, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
