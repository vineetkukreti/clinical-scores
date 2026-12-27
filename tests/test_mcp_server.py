"""Tests for the read-only MCP server (app/mcp_server.py)."""

from __future__ import annotations

import io
import json
import subprocess
import sys

import pytest

from app import main, mcp_server, scores


def test_initialize_ping_and_notification():
    init = mcp_server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "clientInfo": {"name": "pytest"}},
        }
    )
    assert init is not None
    assert init["jsonrpc"] == "2.0"
    assert init["id"] == 1
    assert init["result"]["protocolVersion"] == "2025-03-26"
    assert init["result"]["serverInfo"]["name"] == "clinical-scores-mcp"
    assert "tools" in init["result"]["capabilities"]

    assert (
        mcp_server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
        is None
    )

    ping = mcp_server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    assert ping == {"jsonrpc": "2.0", "id": 2, "result": {}}


def test_tools_list_exposes_read_only_strict_schemas():
    resp = mcp_server.handle_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    assert resp is not None
    tools = {t["name"]: t for t in resp["result"]["tools"]}
    assert set(tools) == {"score_curb65", "score_qsofa", "score_bmi"}

    for tool in tools.values():
        assert tool["annotations"]["readOnlyHint"] is True
        assert tool["annotations"]["destructiveHint"] is False
        assert tool["annotations"]["idempotentHint"] is True
        assert tool["annotations"]["openWorldHint"] is False
        assert tool["inputSchema"].get("additionalProperties") is False
        assert len(tool["inputSchema"].get("required", [])) >= 2


def test_tools_match_existing_score_functions_exactly():
    curb_args = {
        "confusion": False,
        "urea_mmol_l": 8.0,
        "resp_rate": 20.0,
        "sbp": 120.0,
        "dbp": 80.0,
        "age": 70.0,
    }
    curb_res = mcp_server.call_tool("score_curb65", curb_args)
    assert curb_res["isError"] is False
    curb_payload = curb_res["structuredContent"]
    expected_curb = scores.curb65(**curb_args)
    for key, val in expected_curb.items():
        assert curb_payload[key] == val
    assert curb_payload["disclaimer"] == main.DISCLAIMER
    assert "Thorax" in curb_payload["citation"]
    assert json.loads(curb_res["content"][0]["text"]) == curb_payload

    qsofa_args = {"resp_rate": 22, "altered_mentation": True, "sbp": 100}
    qsofa_res = mcp_server.call_tool("score_qsofa", qsofa_args)
    assert qsofa_res["isError"] is False
    qsofa_payload = qsofa_res["structuredContent"]
    for key, val in scores.qsofa(**qsofa_args).items():
        assert qsofa_payload[key] == val
    assert "JAMA" in qsofa_payload["citation"]

    bmi_args = {"weight_kg": 70, "height_cm": 170}
    bmi_res = mcp_server.call_tool("score_bmi", bmi_args)
    assert bmi_res["isError"] is False
    bmi_payload = bmi_res["structuredContent"]
    for key, val in scores.bmi(**bmi_args).items():
        assert bmi_payload[key] == val
    assert "WHO" in bmi_payload["citation"]


def test_missing_inputs_are_refused_naming_each_missing_field():
    res = mcp_server.call_tool(
        "score_curb65",
        {"confusion": False, "resp_rate": 20, "sbp": 120, "dbp": 80},
    )
    assert res["isError"] is True
    payload = res["structuredContent"]
    assert payload["refused"] is True
    assert payload["reason"] == "missing_input"
    assert set(payload["missing_fields"]) == {"urea_mmol_l", "age"}
    assert "score" not in payload


def test_unknown_and_misspelled_fields_are_refused():
    res = mcp_server.call_tool(
        "score_curb65",
        {
            "confusion": False,
            "urea_mmol_l": 5.0,
            "resp_rate": 18,
            "sbp": 120,
            "dbp": 80,
            "age": 40,
            "bun_mg_dl": 14,
        },
    )
    assert res["isError"] is True
    payload = res["structuredContent"]
    assert payload["reason"] == "unknown_field"
    assert payload["unknown_fields"] == ["bun_mg_dl"]

    res_bmi = mcp_server.call_tool(
        "score_bmi",
        {"weight_kg": 70, "height_cm": 170, "pregnant": True},
    )
    assert res_bmi["isError"] is True
    assert res_bmi["structuredContent"]["unknown_fields"] == ["pregnant"]


@pytest.mark.parametrize(
    "tool,args,bad_field",
    [
        (
            "score_curb65",
            {"confusion": "yes", "urea_mmol_l": 5, "resp_rate": 18, "sbp": 120, "dbp": 80, "age": 40},
            "confusion",
        ),
        (
            "score_curb65",
            {"confusion": False, "urea_mmol_l": True, "resp_rate": 18, "sbp": 120, "dbp": 80, "age": 40},
            "urea_mmol_l",
        ),
        (
            "score_qsofa",
            {"resp_rate": float("nan"), "altered_mentation": False, "sbp": 120},
            "resp_rate",
        ),
        (
            "score_qsofa",
            {"resp_rate": 18, "altered_mentation": 1, "sbp": 120},
            "altered_mentation",
        ),
        (
            "score_bmi",
            {"weight_kg": float("inf"), "height_cm": 170},
            "weight_kg",
        ),
        (
            "score_bmi",
            {"weight_kg": False, "height_cm": 170},
            "weight_kg",
        ),
        (
            "score_bmi",
            {"weight_kg": -5, "height_cm": 170},
            "weight_kg",
        ),
    ],
)
def test_strict_type_finite_and_range_refusals(tool, args, bad_field):
    res = mcp_server.call_tool(tool, args)
    assert res["isError"] is True
    payload = res["structuredContent"]
    assert payload["refused"] is True
    assert bad_field in payload["invalid_fields"]


def test_unknown_tool_and_jsonrpc_errors():
    unknown = mcp_server.call_tool("score_unknown", {})
    assert unknown["isError"] is True
    assert unknown["structuredContent"]["reason"] == "unknown_tool"

    bad_args = mcp_server.call_tool("score_bmi", ["not", "an", "object"])
    assert bad_args["isError"] is True
    assert bad_args["structuredContent"]["reason"] == "invalid_input"

    bad_method = mcp_server.handle_message({"jsonrpc": "2.0", "id": 9, "method": "nope"})
    assert bad_method is not None and bad_method["error"]["code"] == -32601

    bad_params = mcp_server.handle_message(
        {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"arguments": {}}}
    )
    assert bad_params is not None and bad_params["error"]["code"] == -32602


def test_serve_stdio_in_memory_handles_parse_errors_and_notifications():
    req_lines = [
        "not valid json",
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "score_bmi", "arguments": {"weight_kg": 70, "height_cm": 170}},
            }
        ),
    ]
    out = io.StringIO()
    mcp_server.serve_stdio(io.StringIO("\n".join(req_lines) + "\n"), out)
    responses = [json.loads(line) for line in out.getvalue().splitlines()]
    assert len(responses) == 3  # notification produces no response
    assert responses[0]["error"]["code"] == -32700
    assert responses[1]["id"] == 1
    assert responses[2]["id"] == 2
    assert responses[2]["result"]["structuredContent"]["bmi"] == 24.2


def test_stdio_subprocess_round_trip():
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "score_qsofa",
                "arguments": {"resp_rate": 22, "altered_mentation": False, "sbp": 100},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "score_qsofa", "arguments": {"resp_rate": 22}},
        },
    ]
    stdin_payload = "\n".join(json.dumps(m) for m in messages) + "\n"
    proc = subprocess.run(
        [sys.executable, "-m", "app.mcp_server"],
        input=stdin_payload,
        text=True,
        capture_output=True,
        timeout=10,
        check=True,
    )
    replies = [json.loads(line) for line in proc.stdout.splitlines()]
    assert [r["id"] for r in replies] == [1, 2, 3, 4]
    assert len(replies[1]["result"]["tools"]) == 3
    assert replies[2]["result"]["isError"] is False
    assert replies[2]["result"]["structuredContent"]["score"] == 2
    assert replies[3]["result"]["isError"] is True
    assert set(replies[3]["result"]["structuredContent"]["missing_fields"]) == {
        "altered_mentation",
        "sbp",
    }
