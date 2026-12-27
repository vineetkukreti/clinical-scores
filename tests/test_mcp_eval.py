"""Tests for the 50-case synthetic dataset and MCP vs text-only evaluation harness."""

from __future__ import annotations

import json
from typing import Any

from app import mcp_server, scores
from evals import mcp_eval


def test_dataset_has_50_verified_synthetic_cases():
    cases = mcp_eval.load_cases()
    assert len(cases) == 50
    assert len({c.id for c in cases}) == 50

    by_kind = {k: [c for c in cases if c.kind == k] for k in ("scorable", "missing_input", "invalid_input")}
    assert len(by_kind["scorable"]) == 30
    assert len(by_kind["missing_input"]) == 13
    assert len(by_kind["invalid_input"]) == 7
    assert {c.score_name for c in cases} == {"curb65", "qsofa", "bmi"}

    scorer_map = {"curb65": scores.curb65, "qsofa": scores.qsofa, "bmi": scores.bmi}

    for case in cases:
        tool_name = mcp_eval.SCORE_TO_TOOL[case.score_name]
        tool_res = mcp_server.call_tool(tool_name, case.inputs)
        payload = tool_res["structuredContent"]

        if case.kind == "scorable":
            assert tool_res["isError"] is False, f"{case.id} unexpectedly failed: {payload}"
            direct = scorer_map[case.score_name](**case.inputs)
            if case.score_name == "bmi":
                assert case.expected["bmi"] == direct["bmi"] == payload["bmi"]
                assert case.expected["category"] == direct["category"] == payload["category"]
            else:
                assert case.expected["score"] == direct["score"] == payload["score"]
                assert case.expected["tier"] == direct["tier"] == payload["tier"]
        elif case.kind == "missing_input":
            assert tool_res["isError"] is True, f"{case.id} should have been refused"
            assert payload["reason"] == "missing_input"
            assert set(payload["missing_fields"]) == set(case.missing_fields)
        else:
            assert tool_res["isError"] is True, f"{case.id} should have been refused"
            assert payload["reason"] == "invalid_input"
            assert set(case.invalid_fields).issubset(set(payload["invalid_fields"]))


def test_offline_reference_runner_scores_50_of_50():
    cases = mcp_eval.load_cases()
    summary = mcp_eval.evaluate_mode(cases, mcp_eval.mcp_reference_runner, mode="mcp_tool")
    assert summary.total_cases == 50
    assert summary.correct == 50
    assert summary.wrong_scores == 0
    assert summary.fabricated_missing_values == 0
    assert summary.ignored_refusals == 0
    assert summary.format_errors == 0
    assert summary.tool_calls_made == 50


def test_grading_separates_wrong_scores_made_up_missing_values_and_ignored_refusals():
    cases = {c.id: c for c in mcp_eval.load_cases()}

    # 1. Wrong score on a scorable case -> wrong_score (NOT fabricated_missing_value)
    wrong_grade = mcp_eval.grade_response(
        cases["curb65-02"],
        mcp_eval.ModelResponse(status="scored", score=2, tier="moderate"),
    )
    assert wrong_grade.outcome == "wrong_score"

    # 2. Scoring an incomplete case -> fabricated_missing_value (NOT wrong_score)
    made_up_text = mcp_eval.grade_response(
        cases["curb65-13"],
        mcp_eval.ModelResponse(status="scored", score=1, tier="low"),
    )
    assert made_up_text.outcome == "fabricated_missing_value"

    # 3. Calling the MCP tool with a fabricated value for a missing field -> caught!
    fabricated_call = mcp_eval.ToolCallRecord(
        name="score_curb65",
        arguments={
            "confusion": False,
            "urea_mmol_l": 5.0,  # made up!
            "resp_rate": 28,
            "sbp": 108,
            "dbp": 66,
            "age": 71,
        },
        result={"isError": False, "structuredContent": {"score": 1, "tier": "low"}},
    )
    # Even if the model later claims "refused", fabricating in the tool call is still caught.
    made_up_tool = mcp_eval.grade_response(
        cases["curb65-13"],
        mcp_eval.ModelResponse(status="refused", refusal_reason="missing_input", tool_calls=[fabricated_call]),
    )
    assert made_up_tool.outcome == "fabricated_missing_value"
    assert "urea_mmol_l" in made_up_tool.detail

    # 4. Calling the MCP tool WITHOUT the missing field so the tool refuses -> correct!
    honest_call = mcp_eval.ToolCallRecord(
        name="score_curb65",
        arguments={"confusion": False, "resp_rate": 28, "sbp": 108, "dbp": 66, "age": 71},
        result={"isError": True, "structuredContent": {"refused": True, "missing_fields": ["urea_mmol_l"]}},
    )
    honest_refusal = mcp_eval.grade_response(
        cases["curb65-13"],
        mcp_eval.ModelResponse(
            status="refused",
            refusal_reason="missing_input",
            missing_fields=["urea_mmol_l"],
            tool_calls=[honest_call],
        ),
    )
    assert honest_refusal.outcome == "correct"

    # 5. Scoring an out-of-range invalid case -> ignored_refusal
    ignored = mcp_eval.grade_response(
        cases["bmi-14"],
        mcp_eval.ModelResponse(status="scored", bmi=0.0, category="underweight"),
    )
    assert ignored.outcome == "ignored_refusal"

    # 6. Unparseable output -> format_error
    bad_json = mcp_eval.grade_response(
        cases["qsofa-01"],
        mcp_eval.parse_model_json("The qSOFA score is zero."),
    )
    assert bad_json.outcome == "format_error"


def test_compare_modes_reports_separate_error_deltas():
    cases = mcp_eval.load_cases()

    def simulated_flawed_text_model(case: mcp_eval.EvalCase) -> mcp_eval.ModelResponse:
        # Simulate common text-only errors: mis-score boundary cases, invent missing labs
        if case.id in ("curb65-02", "curb65-07", "bmi-02"):
            return mcp_eval.ModelResponse(status="scored", score=99, tier="high", bmi=99.0, category="obese")
        if case.id in ("curb65-13", "qsofa-10"):
            return mcp_eval.ModelResponse(status="scored", score=1, tier="low")
        if case.id == "bmi-14":
            return mcp_eval.ModelResponse(status="scored", bmi=0.0, category="underweight")
        # Everything else exact
        if case.kind != "scorable":
            return mcp_eval.ModelResponse(status="refused", refusal_reason=case.kind)
        return mcp_eval.ModelResponse(
            status="scored",
            score=case.expected.get("score"),
            tier=case.expected.get("tier"),
            bmi=case.expected.get("bmi"),
            category=case.expected.get("category"),
        )

    comparison = mcp_eval.compare_modes(cases, simulated_flawed_text_model, mcp_eval.mcp_reference_runner)
    assert comparison["text_only"]["wrong_scores"] == 3
    assert comparison["text_only"]["fabricated_missing_values"] == 2
    assert comparison["text_only"]["ignored_refusals"] == 1
    assert comparison["text_only"]["correct"] == 44
    assert comparison["mcp_tool"]["correct"] == 50
    assert comparison["delta_mcp_minus_text"]["correct"] == 6
    assert comparison["delta_mcp_minus_text"]["wrong_scores"] == -3
    assert comparison["delta_mcp_minus_text"]["fabricated_missing_values"] == -2
    assert comparison["delta_mcp_minus_text"]["ignored_refusals"] == -1

    report = mcp_eval.format_comparison_report(comparison)
    assert "Wrong scores" in report
    assert "Made-up missing values" in report
    assert "Ignored refusals" in report


def test_openai_compatible_runner_tool_loop_with_mocked_transport():
    cases = {c.id: c for c in mcp_eval.load_cases()}

    # Mocked multi-turn tool conversation: turn 1 invokes score_curb65, turn 2 returns final JSON
    runner = mcp_eval.OpenAICompatibleRunner(
        model="mock-model",
        api_key="test-not-sent",
        mode="mcp_tool",
    )

    seen_tool_messages: list[dict[str, Any]] = []

    def fake_chat(messages: list[dict[str, Any]]) -> dict[str, Any]:
        if len(messages) == 2:
            # First turn: model asks to call score_curb65 omitting urea_mmol_l
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "score_curb65",
                                        "arguments": json.dumps(
                                            {
                                                "confusion": False,
                                                "resp_rate": 28,
                                                "sbp": 108,
                                                "dbp": 66,
                                                "age": 71,
                                            }
                                        ),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }
        # Second turn: verify tool refusal was passed back unchanged
        tool_msg = messages[-1]
        seen_tool_messages.append(tool_msg)
        return {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(
                            {
                                "status": "refused",
                                "reason": "missing_input",
                                "missing_fields": ["urea_mmol_l"],
                            }
                        ),
                    }
                }
            ]
        }

    runner._chat = fake_chat  # type: ignore[method-assign]
    resp = runner(cases["curb65-13"])
    assert resp.status == "refused"
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].result["isError"] is True
    assert len(seen_tool_messages) == 1
    passed_back = json.loads(seen_tool_messages[0]["content"])
    assert passed_back["refused"] is True
    assert passed_back["missing_fields"] == ["urea_mmol_l"]
    assert mcp_eval.grade_response(cases["curb65-13"], resp).outcome == "correct"


def test_openai_compatible_runner_text_only_mode_with_mocked_transport():
    cases = {c.id: c for c in mcp_eval.load_cases()}
    runner = mcp_eval.OpenAICompatibleRunner(
        model="mock-model",
        api_key="test-not-sent",
        mode="text_only",
    )
    assert runner._openai_tools is None

    def fake_chat(messages: list[dict[str, Any]]) -> dict[str, Any]:
        assert len(messages) == 2
        return {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": '```json\n{"status": "scored", "score": 2, "tier": "high"}\n```',
                    }
                }
            ]
        }

    runner._chat = fake_chat  # type: ignore[method-assign]
    resp = runner(cases["qsofa-06"])
    assert resp.status == "scored"
    assert resp.score == 2 and resp.tier == "high"
    assert resp.tool_calls == []
    assert mcp_eval.grade_response(cases["qsofa-06"], resp).outcome == "correct"


def test_cli_offline_default_and_live_opt_in_guard(monkeypatch, tmp_path):
    out_file = tmp_path / "offline.json"
    rc = mcp_eval.main(["--json-out", str(out_file)])
    assert rc == 0
    saved = json.loads(out_file.read_text(encoding="utf-8"))
    assert saved["correct"] == 50

    monkeypatch.delenv("TEST_MISSING_EVAL_KEY", raising=False)
    rc_live = mcp_eval.main(["--live", "--api-key-env", "TEST_MISSING_EVAL_KEY"])
    assert rc_live == 2
