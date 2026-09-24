"""Tests for server registration, startup, and era protocol behavior.

2026-07-28 stateless era server: stdlib-only, exits on stdin EOF, no
signal handlers, no atexit handlers, no framework loggers. These tests
pin that posture and verify the server's tool surface.
"""

from __future__ import annotations

import json
import logging
import os
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ifixit_mcp import __version__

EXPECTED_TOOLS = {
    "search_guides",
    "get_guide",
    "browse_categories",
    "get_device",
    "list_device_guides",
    "get_maintenance_schedule",
    "get_media",
    "get_user",
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Fleet mandate (transitous-T02 / just-eat-T03): every read from a spawned
# pipe uses this select-based deadline helper. pytest-timeout is NOT
# installed in $PYH; a bare readline() would wedge the suite on a silent
# server. Defined once here and reused by every subprocess test in this
# module.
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


def _handshake(proc):
    """Send initialize + initialized; return the initialize response."""
    _send_jsonrpc(
        proc,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "qa-probe", "version": "0.0.1"},
            },
        },
    )
    response = None
    line = _read_line_deadline(proc.stdout)
    while line is not None:
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            line = _read_line_deadline(proc.stdout)
            continue
        if message.get("id") == 1:
            response = message
            break
        line = _read_line_deadline(proc.stdout)
    assert response is not None, "no initialize response"
    _send_jsonrpc(
        proc,
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
    )
    return response


# ---------------------------------------------------------------------------
# Tool surface (sync, import-time)
# ---------------------------------------------------------------------------

def test_server_has_8_tools():
    """Verify the server registers exactly 8 tools."""
    from ifixit_mcp.server import TOOLS

    assert len(TOOLS) == 8, f"Expected 8 tools, got {len(TOOLS)}: {[t['name'] for t in TOOLS]}"


def test_tool_names():
    """All expected tool names are registered."""
    from ifixit_mcp.server import TOOLS

    actual = {t["name"] for t in TOOLS}
    assert actual == EXPECTED_TOOLS


def test_server_imports_cleanly():
    """Server module imports without errors."""
    import ifixit_mcp.server  # noqa: F401


def test_main_function_exists():
    """main() is callable."""
    from ifixit_mcp.server import main

    assert callable(main)


def test_server_info_version_pinned():
    """SERVER_INFO reports the package version, not a hardcoded string — it
    comes from ifixit_mcp.__version__ and must match the version declared in
    pyproject.toml (parsed from text, NOT importlib.metadata: the $PYH editable
    dist-info is foreign-drifted at 0.1.0)."""
    from ifixit_mcp.server import SERVER_INFO

    # Parse pyproject.toml text for the version declaration.
    pyproject_path = Path(__file__).resolve().parents[1] / "pyproject.toml"
    pyproject_text = pyproject_path.read_text(encoding="utf-8")
    # The first `version = "..."` line under [project] is the package version.
    pyproject_version = None
    for line in pyproject_text.splitlines():
        if line.strip().startswith("version"):
            pyproject_version = line.split("=")[1].strip().strip('"').strip("'")
            break
    assert pyproject_version is not None, "no version declaration in pyproject.toml"

    assert __version__ == pyproject_version, (
        f"__version__ ({__version__}) != pyproject version ({pyproject_version})"
    )
    assert SERVER_INFO["version"] == __version__, (
        f"SERVER_INFO.version ({SERVER_INFO['version']}) != __version__ ({__version__})"
    )
    assert SERVER_INFO["name"] == "ifixit"


# ---------------------------------------------------------------------------
# Era protocol: no framework loggers, stderr quiet (logging pins replaced)
# ---------------------------------------------------------------------------

def test_no_framework_logger_config_and_stderr_quiet():
    """The stdlib era server imports no httpx/mcp loggers and leaves the
    root logger at its default level (WARNING). It also makes NO framework
    calls that configure logging — so no framework logger can fire on a
    tool call. This replaces the three legacy logging-silence pins with an
    honest assertion about what CAN exist: nothing was configured."""
    # Save/restore root level so this test never leaks state.
    root_logger = logging.getLogger()
    saved_level = root_logger.level
    try:
        import ifixit_mcp.server  # noqa: F401

        # Root logger level unchanged by import.
        assert root_logger.level == saved_level, (
            f"server import mutated root logger level: {root_logger.level} != {saved_level}"
        )
        # No framework loggers are ever configured by the server — they
        # don't exist in this process (stdlib-only, no httpx/mcp import).
        # A tools/call that fails must leave stderr free of "pydantic"
        # (which can only come from a pydantic-based logger, none here).
        try:
            proc = _spawn_server()
        except OSError as exc:
            pytest.skip(f"subprocess spawn unavailable: {exc}")
        try:
            _handshake(proc)
            # A missing required param fails local validation (no network) —
            # the error path must never write to stderr.
            _send_jsonrpc(
                proc,
                {
                    "jsonrpc": "2.0",
                    "id": 99,
                    "method": "tools/call",
                    "params": {"name": "search_guides", "arguments": {}},
                },
            )
            # Read the response (drain stdout so the process won't block on
            # a full pipe buffer if it ever did write to stderr).
            line = _read_line_deadline(proc.stdout)
            assert line is not None, "no response to tools/call"
            proc.stdin.close()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            stderr = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
            assert "pydantic" not in stderr, f"pydantic dump leaked: {stderr[:2000]}"
            assert "Traceback" not in stderr, f"traceback leaked: {stderr[:2000]}"
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            _close_pipes(proc)
    finally:
        root_logger.setLevel(saved_level)


# ---------------------------------------------------------------------------
# Lazy client lifecycle
# ---------------------------------------------------------------------------

def test_module_client_is_none_until_first_use(monkeypatch):
    """QA finding: the module created IfixitClient() at import time and
    never closed it. Importing the server must create no client; the first
    get_client() call creates one."""
    import ifixit_mcp.server as server_module

    monkeypatch.setattr(server_module, "_client", None)
    assert server_module._client is None

    client = server_module.get_client()
    assert server_module._client is client
    assert client is not None

    # Creating the client again returns the same instance.
    assert server_module.get_client() is client


def test_tools_obtain_client_via_get_client(monkeypatch):
    """Tools must go through get_client() so the shared instance is created
    lazily on first tool call."""
    import ifixit_mcp.server as server_module
    from conftest import FakeIfixitClient

    fake = FakeIfixitClient()
    fake.results["get_categories"] = ["Mac", "Phone"]
    monkeypatch.setattr(server_module, "_client", None)
    monkeypatch.setattr(server_module, "get_client", lambda: fake)

    result = server_module.browse_categories("Mac")

    assert result == ["Mac", "Phone"]
    assert ("get_categories", ("Mac",), {}) in fake.calls


def test_mutating_fake_result_does_not_leak_into_other_tests(client):
    """Mutating a fixture's canned result must not corrupt the shared
    DEFAULT_RESULTS (the fixture deep-copies them)."""
    client.results["get_categories"].append("Hacked")


def test_fixture_results_are_pristine_after_other_tests_mutate(client):
    """Runs after the mutating test above; the fixture must serve fresh,
    un-mutated canned results."""
    assert client.results["get_categories"] == ["Mac", "Phone"]


# ---------------------------------------------------------------------------
# handle_call smoke tests (replaces the two app-fixture tests; the `app`
# fixture is gone with fastmcp — these verify dispatch through the fake
# client instead)
# ---------------------------------------------------------------------------

def test_handle_call_smoke_dispatch_table_has_all_tools(monkeypatch):
    """All 8 registered tools are in the dispatch table (replaces the
    app-fixture test that verified tool registration — the `app` fixture
    is gone with fastmcp; the dispatch table is what matters now)."""
    from ifixit_mcp.server import TOOLS, _TOOL_DISPATCH

    for tool in TOOLS:
        name = tool["name"]
        assert name in _TOOL_DISPATCH, f"{name} missing from dispatch table"
        assert callable(_TOOL_DISPATCH[name])


def test_handle_call_smoke_tool_reaches_fake_client(monkeypatch):
    """A tool invoked through handle_call reaches the fake client
    (replaces the app-fixture tool-callable test)."""
    import ifixit_mcp.server as server_module
    from conftest import FakeIfixitClient

    fake = FakeIfixitClient()
    fake.results["get_categories"] = ["Mac", "Phone", "Tablet"]
    monkeypatch.setattr(server_module, "_client", None)
    monkeypatch.setattr(server_module, "get_client", lambda: fake)

    from ifixit_mcp.server import handle_call

    result = handle_call("browse_categories", {"path": "Mac"})
    assert result == ["Mac", "Phone", "Tablet"]
    assert ("get_categories", ("Mac",), {}) in fake.calls


# ---------------------------------------------------------------------------
# Real server: subprocess handshake + real tools/call
# ---------------------------------------------------------------------------

def test_subprocess_stdio_era_initialize_then_discover():
    """THE replacement for the legacy handshake assertion.

    The 2026-07-28 era server has no initialize branch (§3 catch-all):
    an initialize request must answer with JSON-RPC error -32601 and NEVER
    hang or close the pipes. The same pipes must then answer a
    server/discover, whose result carries the era-strict triple AND the
    spec-RECOMMENDED _meta["io.modelcontextprotocol/serverInfo"] stamp
    with {"name": "ifixit", "version": __version__}.

    Commit body names this: "legacy handshake assertion replaced, not kept".
    """
    try:
        proc = _spawn_server()
    except OSError as exc:
        pytest.skip(f"subprocess spawn unavailable: {exc}")

    try:
        _send_jsonrpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "era-probe", "version": "0"},
                },
            },
        )
        # Read until the initialize response (id == 1) arrives.
        init_response = None
        line = _read_line_deadline(proc.stdout)
        while line is not None:
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                line = _read_line_deadline(proc.stdout)
                continue
            if message.get("id") == 1:
                init_response = message
                break
            line = _read_line_deadline(proc.stdout)

        assert init_response is not None, "server did not respond to initialize"
        # §3 catch-all: initialize is not an era method → -32601.
        assert init_response.get("error", {}).get("code") == -32601, (
            f"expected -32601 for initialize, got: {init_response}"
        )

        # §3 hard rules: never hang, never close stdout — the fallback
        # server/discover must be answerable on the SAME pipes.
        _send_jsonrpc(
            proc,
            {"jsonrpc": "2.0", "id": 2, "method": "server/discover", "params": {}},
        )
        discover_response = None
        line = _read_line_deadline(proc.stdout)
        while line is not None:
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                line = _read_line_deadline(proc.stdout)
                continue
            if message.get("id") == 2:
                discover_response = message
                break
            line = _read_line_deadline(proc.stdout)

        assert discover_response is not None, "server did not respond to discover"
        assert discover_response.get("id") == 2
        assert "error" not in discover_response, discover_response.get("error")
        result = discover_response["result"]
        assert result["supportedVersions"] == ["2026-07-28"]
        assert "tools" in result["capabilities"]
        # §1/§2 era-strict triple.
        assert result["resultType"] == "complete"
        assert result["ttlMs"] == 0
        assert result["cacheScope"] == "private"
        # The legacy serverInfo survives in the era stamp.
        server_info = result["_meta"]["io.modelcontextprotocol/serverInfo"]
        assert server_info == {"name": "ifixit", "version": __version__}

        # Send initialized notification (id-less) + close stdin → clean exit.
        _send_jsonrpc(
            proc,
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        )
        proc.stdin.close()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        _close_pipes(proc)


def test_non_utf8_stdin_exits_zero_without_traceback():
    """A non-UTF-8 byte on stdin is a client-side problem: the process
    must survive it (json.loads skips the bad line), answer a follow-up
    request, then exit 0 on EOF with no traceback."""
    try:
        proc = _spawn_server()
    except OSError as exc:
        pytest.skip(f"subprocess spawn unavailable: {exc}")

    try:
        assert proc.stdin is not None
        proc.stdin.write(b"\xa2\n")  # invalid UTF-8 start byte
        proc.stdin.flush()
        # Follow-up valid request — the server must still be alive.
        _send_jsonrpc(
            proc,
            {"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {}},
        )
        line = _read_line_deadline(proc.stdout)
        assert line is not None, "server died on non-UTF-8 stdin"
        response = json.loads(line)
        assert response.get("id") == 1 and "result" in response
        # EOF → clean exit.
        proc.stdin.close()
        try:
            returncode = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
            pytest.fail("server did not exit after non-UTF-8 stdin + EOF")
        stderr = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        assert returncode == 0, (
            f"expected exit 0 after non-UTF-8 stdin, got {returncode}; "
            f"stderr: {stderr[-2000:]}"
        )
        assert "Traceback" not in stderr, f"traceback leaked: {stderr[-2000:]}"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        _close_pipes(proc)


def test_invalid_json_stdin_does_not_crash_server():
    """Valid UTF-8 but invalid JSON on stdin is handled inside mcp's
    reader (logged, not fatal) — the server keeps running and still exits
    0 on EOF, no traceback."""
    try:
        proc = _spawn_server()
    except OSError as exc:
        pytest.skip(f"subprocess spawn unavailable: {exc}")

    try:
        assert proc.stdin is not None
        proc.stdin.write(b"not-json-at-all\n")
        proc.stdin.flush()
        time.sleep(0.5)  # give the reader time to process the bad line
        assert proc.poll() is None, "server died on invalid JSON stdin"
        proc.stdin.close()  # EOF -> clean shutdown
        try:
            returncode = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
            pytest.fail("server did not exit after stdin EOF")
        stderr = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        assert returncode == 0, (
            f"expected exit 0 after stdin EOF, got {returncode}; "
            f"stderr: {stderr[-2000:]}"
        )
        assert "Traceback" not in stderr, f"traceback leaked: {stderr[-2000:]}"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        _close_pipes(proc)


def test_midflight_stdin_disconnect_exits_zero_without_traceback():
    """Closing stdin mid-tools/call is a normal client hang-up: the process
    must exit 0 with no traceback on stderr."""
    try:
        proc = _spawn_server()
    except OSError as exc:
        pytest.skip(f"subprocess spawn unavailable: {exc}")

    try:
        _handshake(proc)
        # Fire a tools/call that fails local validation (search_guides with
        # empty query — never reaches the network).
        _send_jsonrpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "search_guides", "arguments": {}},
            },
        )
        time.sleep(0.25)
        # Close stdin mid-flight — the client hung up.
        assert proc.stdin is not None
        proc.stdin.close()
        try:
            returncode = proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
            pytest.fail("server did not exit after stdin disconnect")
        stderr = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        assert returncode == 0, (
            f"expected exit 0 after stdin disconnect, got {returncode}; "
            f"stderr: {stderr[-2000:]}"
        )
        assert "Traceback" not in stderr, f"traceback leaked: {stderr[-2000:]}"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        _close_pipes(proc)


def test_subprocess_validation_failure_never_dumps_on_stderr():
    """A tools/call with a missing required param fails local validation
    (no network, no pydantic) — the error path must never write to stderr."""
    try:
        proc = _spawn_server()
    except OSError as exc:
        pytest.skip(f"subprocess spawn unavailable: {exc}")

    try:
        _handshake(proc)
        # Missing required 'query' param for search_guides.
        _send_jsonrpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": {"name": "search_guides", "arguments": {}},
            },
        )
        line = _read_line_deadline(proc.stdout)
        assert line is not None, "no response to validation-failure tools/call"
        response = json.loads(line)
        assert response.get("id") == 99
        # Result is an error (isError: true), message is clean.
        result = response.get("result", {})
        assert result.get("isError") is True
        assert "error" in result.get("content", [{}])[0].get("text", {})
        proc.stdin.close()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        stderr = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        assert "Failed to validate" not in stderr, (
            f"validation dump leaked: {stderr[:2000]}"
        )
        assert "Traceback" not in stderr, f"traceback leaked: {stderr[-2000:]}"
        assert "pydantic" not in stderr, f"pydantic dump leaked: {stderr[-2000:]}"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        _close_pipes(proc)


def test_tool_error_wire_text_is_compact_error_json():
    """README's universal tool-error contract matches the real wire."""
    cases = [
        (
            100,
            {
                "name": "get_guide",
                "arguments": {"guideid": 0},
            },
            "Guide lookup failed: guideid must be a positive integer, got '0'",
        ),
        (
            101,
            {"name": "not_a_tool", "arguments": {}},
            "Unknown tool: not_a_tool",
        ),
        (
            102,
            {"name": "get_guide", "arguments": []},
            "arguments must be an object",
        ),
        (
            103,
            {
                "name": "get_guide",
                "arguments": {"guideid": 0, "extra": True},
            },
            "get_guide: unexpected parameter(s): extra",
        ),
        (
            104,
            {
                "name": "get_user",
                "arguments": {"user_id": 1, "include_guides": 2},
            },
            "include_guides must be a boolean, got '2'",
        ),
    ]
    proc = _spawn_server()
    try:
        for request_id, params, expected_message in cases:
            _send_jsonrpc(
                proc,
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": "tools/call",
                    "params": params,
                },
            )
            line = _read_line_deadline(proc.stdout)
            assert line is not None, f"no response for tools/call {request_id}"
            result = json.loads(line)["result"]
            assert result["isError"] is True
            assert result["content"][0]["text"] == json.dumps(
                {"error": expected_message},
                separators=(",", ":"),
                ensure_ascii=False,
            )
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        _close_pipes(proc)


# ---------------------------------------------------------------------
# Ledger family-C pins (R-6, R-7): no signal handlers, no atexit close
# ---------------------------------------------------------------------------

def test_no_signal_handlers_installed():
    """R-6: the stdlib era server installs NO signal handlers. Importing
    the module must leave SIGTERM/SIGINT at their default dispositions.

    Verified via a fresh-interpreter subprocess that imports the module
    WITHOUT running main().

    SIGTERM: default is SIG_DFL (0).
    SIGINT: Python installs default_int_handler by default (raises
    KeyboardInterrupt) — we accept either SIG_DFL or default_int_handler
    as "not our handler". Any other callable means a custom handler was
    installed (a regression)."""
    code = (
        "import signal, sys\n"
        "import ifixit_mcp.server  # noqa\n"
        "term = signal.getsignal(signal.SIGTERM)\n"
        "intc = signal.getsignal(signal.SIGINT)\n"
        "print(f'TERM={term!r} INT={intc!r}')\n"
        "# SIGTERM must be the C-level default (0 / SIG_DFL).\n"
        "term_ok = term == signal.SIG_DFL\n"
        "# SIGINT may be SIG_DFL or Python's own default_int_handler\n"
        "# (raises KeyboardInterrupt) — both mean 'not our handler'.\n"
        "int_ok = intc in (signal.SIG_DFL, signal.default_int_handler)\n"
        "print(f'OKTERM={term_ok} OKINT={int_ok}')\n"
    )
    src_dir = str(Path(__file__).resolve().parents[1] / "src")
    env = {**os.environ, "PYTHONPATH": src_dir}
    try:
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
    except OSError as exc:
        pytest.skip(f"subprocess spawn unavailable: {exc}")
    assert result.returncode == 0, result.stderr
    output = result.stdout.strip()
    assert "OKTERM=True" in output, f"SIGTERM not at default: {output}"
    assert "OKINT=True" in output, f"SIGINT not at default: {output}"


def test_no_atexit_close_registered():
    """R-7: the stdlib era server registers NO atexit close handler.
    Importing the module must not call atexit.register.

    The OS reclaims sockets with the process; §7 exits only on stdin EOF.

    Verified via a fresh-interpreter subprocess that monkeypatches
    atexit.register to record calls, then imports the server module."""
    code = (
        "import atexit, sys\n"
        "calls = []\n"
        "original_register = atexit.register\n"
        "def tracking_register(func, *args, **kwargs):\n"
        "    calls.append(func)\n"
        "    return original_register(func, *args, **kwargs)\n"
        "atexit.register = tracking_register\n"
        "import ifixit_mcp.server  # noqa\n"
        "print(f'REGISTER_COUNT={len(calls)}')\n"
        "for func in calls:\n"
        "    print(f'HANDLER={func!r}')\n"
    )
    src_dir = str(Path(__file__).resolve().parents[1] / "src")
    env = {**os.environ, "PYTHONPATH": src_dir}
    try:
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
    except OSError as exc:
        pytest.skip(f"subprocess spawn unavailable: {exc}")
    assert result.returncode == 0, result.stderr
    output = result.stdout.strip()
    # Parse REGISTER_COUNT=N; assert N == 0 (no handlers registered).
    parts = dict(p.split("=", 1) for p in output.split() if "=" in p)
    assert parts.get("REGISTER_COUNT", "") == "0", (
        f"atexit.register called by import: {output}"
    )


# ---------------------------------------------------------------------------
# Survivors (sync-able mechanically or already sync)
# ---------------------------------------------------------------------------

# NOTE: ledger family C (signal/atexit tests) is deleted — names verbatim:
# test_sigterm_exits_zero_without_unclosed_warnings,
# test_sigterm_during_startup_exits_zero,
# test_sigterm_in_interpreter_bootstrap_window_clean_or_default[0.08]/[0.12],
# test_console_script_sigterm_during_startup_exits_zero,
# test_console_script_sigterm_in_bootstrap_window_clean_or_default[0.08]/[0.12],
# test_launcher_stdlib_only_with_minimal_startup_handlers,
# test_atexit_close_handler_registered,
# test_exception_group_available.
# Replaced by R-6 (test_no_signal_handlers_installed) and R-7
# (test_no_atexit_close_registered) above. Ledger family C closed.
