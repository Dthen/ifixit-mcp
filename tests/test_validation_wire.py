"""Validation wire tests (T25) — the coercion contract at the new seam.

Six subprocess/stdio tests — no framework dependency, spawns the real
``python -m ifixit_mcp.server`` to verify the validation path end-to-end
through the actual server binary. These are the 6 units the README
leak-line + behavior-log pair with (distinctive #4's test half).

Tests 1/4 are WIRE (subprocess — need stderr verification). Tests 2/3/5/6
are UNIT (in-process handle_call — no redundant subprocess cost).
"""

from __future__ import annotations

import json
import os
import select
import subprocess
import sys
import time
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Helpers (mirrors test_server.py's select-based deadline pattern — fleet
# mandate: every read from a spawned pipe uses a select-based deadline).
# ---------------------------------------------------------------------------

_READ_DEADLINE = 10.0


def _read_line_deadline(f, sec=_READ_DEADLINE):
    """Read one line from *f* with a select-based deadline; None == timeout."""
    deadline = time.monotonic() + sec
    while time.monotonic() < deadline:
        ready, _, _ = select.select([f], [], [], 0.2)
        if not ready:
            continue
        line = f.readline()
        if not line:
            return None  # EOF
        return line
    return None  # timeout


def _spawn_server():
    """Spawn the real server module as a subprocess; return the Popen."""
    src_dir = str(Path(__file__).resolve().parents[1] / "src")
    env = {**os.environ, "PYTHONPATH": src_dir}
    return subprocess.Popen(
        [sys.executable, "-m", "ifixit_mcp.server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )


def _close_pipes(proc):
    """Close any open stdio pipes on *proc* so no file objects leak."""
    if proc.stdin is not None:
        try:
            proc.stdin.close()
        except OSError:
            pass
    if proc.stdout is not None:
        try:
            proc.stdout.close()
        except OSError:
            pass
    if proc.stderr is not None:
        try:
            proc.stderr.close()
        except OSError:
            pass


def _send_jsonrpc(proc, obj):
    """Write one newline-delimited JSON-RPC message to the server's stdin."""
    assert proc.stdin is not None
    proc.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
    proc.stdin.flush()


def _read_response_for_id(proc, rid):
    """Read from stdout until a response with the given id arrives."""
    line = _read_line_deadline(proc.stdout)
    while line is not None:
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            line = _read_line_deadline(proc.stdout)
            continue
        if message.get("id") == rid:
            return message
        line = _read_line_deadline(proc.stdout)
    return None


# ---------------------------------------------------------------------------
# Test 1 (WIRE): missing required param → clean error, no dump
# ---------------------------------------------------------------------------


def test_missing_required_param_clean_error():
    """search_guides {} → compact {"error": "Search failed: query must be a
    non-empty string"} + isError + no "pydantic"/"[type=missing]" in text
    or stderr (the T03 legacy-dump fixture is the before-image)."""
    try:
        proc = _spawn_server()
    except OSError as exc:
        pytest.skip(f"subprocess spawn unavailable: {exc}")

    try:
        _send_jsonrpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": {"name": "search_guides", "arguments": {}},
            },
        )
        response = _read_response_for_id(proc, 99)
        assert response is not None, "no response to tools/call"

        result = response.get("result", {})
        assert result.get("isError") is True

        text = result.get("content", [{}])[0].get("text", "")
        # The compact clean error — byte-stable.
        assert text == '{"error":"Search failed: query must be a non-empty string"}', (
            f"unexpected text: {text!r}"
        )

        # Drain + close stdin so the process exits cleanly.
        proc.stdin.close()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)

        stderr = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        assert "pydantic" not in stderr, f"pydantic dump leaked: {stderr[:2000]}"
        assert "[type=missing]" not in stderr, (
            f"[type=missing] dump leaked: {stderr[:2000]}"
        )
        assert "Traceback" not in stderr, f"traceback leaked: {stderr[:2000]}"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        _close_pipes(proc)


# ---------------------------------------------------------------------------
# Test 2 (UNIT): int guideid coerced and reaches the client
# ---------------------------------------------------------------------------


def test_number_accepted_as_string():
    """handle_call("get_guide", {"guideid": 1220}) (an int — JSON-typed
    caller) with the client patched to raise ValueError("Guide not found:
    1220") → result error text contains "Guide lookup failed: Guide not
    found: 1220": proves the int COERCED and reached the client, instead
    of a validation rejection."""
    import ifixit_mcp.server as server_module

    class FakeClient:
        def get_guide(self, guideid, detail="summary", lang=None, max_steps=None):
            raise ValueError(f"Guide not found: {guideid}")

    server_module._client = FakeClient()

    result = server_module.handle_call("get_guide", {"guideid": 1220})
    assert "error" in result
    assert "Guide lookup failed: Guide not found: 1220" in result["error"]
    # Verify the int was NOT rejected by validation — if it had been,
    # the error would say "guideid must be a positive integer" instead.
    assert "guideid must be a positive integer" not in result["error"]
    # Reset client
    server_module._client = None


# ---------------------------------------------------------------------------
# Test 3 (UNIT): bool guideid rejected cleanly
# ---------------------------------------------------------------------------


def test_bool_rejected_cleanly():
    """{"guideid": true} → "guideid must be a positive integer, got True"."""
    import ifixit_mcp.server as server_module

    result = server_module.handle_call("get_guide", {"guideid": True})
    assert "error" in result
    assert "guideid must be a positive integer, got 'True'" in result["error"]


# ---------------------------------------------------------------------------
# Test 4 (WIRE): null optional falls back to default, guideid names the error
# ---------------------------------------------------------------------------


def test_null_optional_falls_back_to_default():
    """get_guide {"guideid": 0, "detail": null} → the detail-default path
    (validation error names guideid, NOT "detail must be…")."""
    try:
        proc = _spawn_server()
    except OSError as exc:
        pytest.skip(f"subprocess spawn unavailable: {exc}")

    try:
        _send_jsonrpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 77,
                "method": "tools/call",
                "params": {
                    "name": "get_guide",
                    "arguments": {"guideid": 0, "detail": None},
                },
            },
        )
        response = _read_response_for_id(proc, 77)
        assert response is not None, "no response to tools/call"

        result = response.get("result", {})
        text = result.get("content", [{}])[0].get("text", "")
        parsed = json.loads(text)

        # The error names guideid (the required param that fails first),
        # NOT detail — proving the null detail fell back to "summary"
        # before the client ever saw it.
        assert "guideid must be a positive integer" in parsed["error"], (
            f"expected guideid error, got: {parsed['error']!r}"
        )
        assert "detail must" not in parsed["error"], (
            f"detail was not defaulted: {parsed['error']!r}"
        )
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        _close_pipes(proc)


# ---------------------------------------------------------------------------
# Test 5 (UNIT): _parse_include_guides table-driven spellings
# ---------------------------------------------------------------------------


def test_include_guides_spellings():
    """Table-driven unit on _parse_include_guides via the handle_call arg
    path: "TRUE"/1/0/true/false/2 → outcomes per QA-R7 pin (2 → clean
    error)."""
    import ifixit_mcp.server as server_module

    # Valid spellings → parsed to True/False
    for value, expected in [
        ("TRUE", True),
        ("true", True),
        ("1", True),
        (1, True),
        (True, True),
        ("FALSE", False),
        ("false", False),
        ("0", False),
        (0, False),
        (False, False),
        ("", False),
    ]:
        result = server_module._parse_include_guides(value)
        assert result is expected, (
            f"_parse_include_guides({value!r}) = {result!r}, expected {expected!r}"
        )

    # Invalid spelling → clean error (QA-R7 pin: 2 → clean error)
    with pytest.raises(ValueError, match="include_guides must be a boolean"):
        server_module._parse_include_guides(2)

    with pytest.raises(ValueError, match="include_guides must be a boolean"):
        server_module._parse_include_guides("yes")

    with pytest.raises(ValueError, match="include_guides must be a boolean"):
        server_module._parse_include_guides("maybe")


# ---------------------------------------------------------------------------
# Test 6 (UNIT): string length cap message
# ---------------------------------------------------------------------------


def test_string_cap_message():
    """A query of "x"*100001 → "exceeds maximum length of 100000
    characters" family, pre-network."""
    import ifixit_mcp.server as server_module

    long_query = "x" * 100001
    result = server_module.handle_call("search_guides", {"query": long_query})
    assert "error" in result
    assert "exceeds maximum length of 100000 characters" in result["error"]
