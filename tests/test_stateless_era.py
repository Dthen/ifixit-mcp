"""2026-07-28 era wire-contract suite for ifixit-mcp (migration card T04, REFERENCE §1-§7).

Subprocess-driven, network-free: spawns the server exactly as the real Hermes
config does ($PYO interpreter, ``-m ifixit_mcp.server``, cwd=REPO) and drives
newline-delimited JSON-RPC over its stdio pipes. Test 18 additionally imports
the server module in-process (pure stdlib asserts on TOOLS + source text).

COMMITTED RED against the legacy fastmcp 3.4.7 server BY DESIGN (TDD — the
spec exists in history before the implementation). Ledger: era suite red
T04->T09, green T10. The legacy server answers ``initialize``, has no
``server/discover``, emits no resultType/ttlMs/cacheScope triple, carries
``outputSchema`` + ``structuredContent``, and answers id-less messages — every
one of those is a pinned failure until the stdlib rewrite lands (T07-T09).

Every tools/call case uses LOCAL VALIDATION SHORT-CIRCUITS that fail before
any HTTP (client code paths, tag-verified): get_guide guideid "0",
search_guides query "", bogus tool name. No case ever touches the network.

The deadline helper ``read_line_with_timeout`` is the FLEET MANDATE
(transitous-T02 / just-eat-T03 wording): ``rpc()`` never does a bare
``readline()`` — pytest-timeout is NOT installed in $PYH, so the per-read
select-based deadline lives IN the helper and a silent server reads as a test
failure instead of wedging the suite. Defined ONCE here; T10/T24 spawn tests
inherit it.
"""

import json
import os
import select
import subprocess
from pathlib import Path

import pytest

# --- spawn constants: ONE seam; T26 flips PROD_PY to the v2 venv python ------
SERVER_ARGS = ["-m", "ifixit_mcp.server"]  # mirrors the Hermes config ifixit entry exactly

REPO = Path(__file__).resolve().parents[1]  # parent of tests/ — resolved from __file__, never CWD


def _prod_py() -> str:
    """Resolve the production (v2, zero-dependency) interpreter path."""
    env = os.environ.get("PROD_PY") or os.environ.get("PROD_PY_IFIXIT")
    if env:
        return env
    local = REPO / ".prod_py"  # gitignored, untracked, machine-local
    if local.is_file():
        return local.read_text().strip()
    raise RuntimeError(
        "Production interpreter not configured. Set $PROD_PY, or write the path to "
        f"{local} (gitignored). Tests must not fall back to sys.executable: the suite "
        "interpreter still carries fastmcp 3.4.7 while the server under test must be the "
        "zero-dependency v2 interpreter, so that fallback would substitute the wrong "
        "interpreter and make the zero-deps/stateless gates vacuous."
    )


PROD_PY = _prod_py()
SERVER_CMD = [PROD_PY] + SERVER_ARGS

GOLDEN_PATH = os.path.join(REPO, "golden", "ifixit.tools.json")
TIMEOUT = 5.0  # per-read deadline; keeps a wedged legacy server far under the ~60 s budget


def spawn():
    """Start the server as its real config does: pipes in/out, stderr silenced."""
    return subprocess.Popen(
        SERVER_CMD, cwd=REPO,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True,
    )


def read_line_with_timeout(f, sec):
    """Fleet deadline helper (transitous-T02 / just-eat-T03 standard): bare
    readline is forbidden — a silent server must never wedge pytest.
    None == timeout."""
    if not select.select([f], [], [], sec)[0]:
        return None
    return f.readline()


def send_line(p, line):
    """Write one raw wire line + flush; a dead server's closed pipe is an assert."""
    try:
        p.stdin.write(line + "\n")
        p.stdin.flush()
    except (BrokenPipeError, ValueError):
        raise AssertionError("server closed its stdin mid-test (it died)")


def rpc(p, obj):
    """Send one JSON-RPC request, read exactly one reply via the deadline
    helper, parse it. A timeout / dead pipe reads as a test failure."""
    send_line(p, json.dumps(obj))
    line = read_line_with_timeout(p.stdout, TIMEOUT)
    assert line, f"no response within {TIMEOUT} s (method: {obj.get('method')})"
    return json.loads(line)


def cleanup(p):
    """Reap the child and close every captured pipe, even on cleanup errors."""
    def close_pipe(pipe):
        if pipe is not None:
            try:
                pipe.close()
            except OSError:
                pass

    try:
        close_pipe(p.stdin)
        try:
            p.wait(timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(timeout=TIMEOUT)
    finally:
        try:
            close_pipe(p.stdout)
        finally:
            close_pipe(p.stderr)


def assert_era_triple(result):
    """REFERENCE §1/§2: the D3 era-strict triple on every result object."""
    assert result["resultType"] == "complete"
    assert result["ttlMs"] == 0
    assert result["cacheScope"] == "private"


def canon(obj):
    """Canonical byte form for golden comparisons (key order/space proof)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compact(payload):
    """§5/D4: fastmcp-faithful COMPACT, non-ASCII-preserving tool text —
    json.dumps(result, separators=(",", ":"), ensure_ascii=False)."""
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


# ---------------------------------------------------------------------------
# Era tests (12)
# ---------------------------------------------------------------------------

def test_discover_era_shape():
    p = spawn()
    try:
        resp = rpc(p, {"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {}})
        assert resp["id"] == 1
        result = resp["result"]  # §2: era server answers server/discover
        assert result["supportedVersions"] == ["2026-07-28"]  # §2: adopt() intersects MODERN_PROTOCOL_VERSIONS
        assert "tools" in result["capabilities"]  # §2: capabilities.tools required
        assert_era_triple(result)  # §2: defensive triple, emitted anyway per PLAN D3
    finally:
        cleanup(p)


def test_discover_paramless():
    p = spawn()
    try:
        # §2: the request may arrive with NO params key — must answer either way
        resp = rpc(p, {"jsonrpc": "2.0", "id": 2, "method": "server/discover"})
        assert resp["id"] == 2
        result = resp["result"]
        assert result["supportedVersions"] == ["2026-07-28"]  # §2
        assert "tools" in result["capabilities"]  # §2
        assert_era_triple(result)  # §2 / §1 triple
    finally:
        cleanup(p)


def test_initialize_returns_32601_and_never_hangs_or_closes():
    # §3: this test IS the replacement for the legacy handshake-harness
    # assertion (chain distinctive 2; T24 rewrites the file-side pin).
    p = spawn()
    try:
        init = rpc(p, {"jsonrpc": "2.0", "id": 3, "method": "initialize", "params": {
            "protocolVersion": "2024-11-05", "capabilities": {},
            "clientInfo": {"name": "era-suite", "version": "0"}}})
        assert init["id"] == 3  # §3: id echoed, never renumbered
        assert init["error"]["code"] == -32601  # §3: stateless-only, no initialize branch (PLAN D2)
        # §3 hard rules: never hang, never close stdout — the fallback
        # server/discover must be answerable on the SAME pipes:
        resp = rpc(p, {"jsonrpc": "2.0", "id": 31, "method": "server/discover"})
        assert resp["id"] == 31
        assert resp["result"]["supportedVersions"] == ["2026-07-28"]  # §2 over §3's same-pipe path
    finally:
        cleanup(p)


def test_notifications_initialized_swallowed():
    p = spawn()
    try:
        # §6: id-less message = notification → consume silently, NEVER respond
        send_line(p, json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        resp = rpc(p, {"jsonrpc": "2.0", "id": 4, "method": "tools/list"})
        assert resp["id"] == 4  # §6: exactly one reply, THIS id — a phantom notification response breaks correlation
    finally:
        cleanup(p)


def test_tools_list_triple_and_no_output_schema():
    p = spawn()
    try:
        resp = rpc(p, {"jsonrpc": "2.0", "id": 5, "method": "tools/list"})
        result = resp["result"]
        assert_era_triple(result)  # §4: ListToolsResult requires the full triple
        tools = result["tools"]
        assert len(tools) == 8  # §4 / chain fact: exactly the 8 golden tools
        for tool in tools:
            assert "outputSchema" not in tool  # §4 TRAP: declared outputSchema => client demands structuredContent
    finally:
        cleanup(p)


def test_tools_list_golden_byte_identity():
    with open(GOLDEN_PATH) as golden_file:  # recipe 3: UNCONDITIONAL — no skipif, the golden is the tracked spec
        golden = json.load(golden_file)
    p = spawn()
    try:
        resp = rpc(p, {"jsonrpc": "2.0", "id": 6, "method": "tools/list"})
    finally:
        cleanup(p)
    by_name = {t["name"]: t for t in resp["result"]["tools"]}
    assert len(golden) == len(by_name) == 8  # §4: same frozen surface, 8 tools
    for g in golden:
        g = {k: v for k, v in g.items() if k != "outputSchema"}  # §4/D4: legacy golden HAS outputSchema ×8 — strip from the golden projection before diffing
        assert "outputSchema" not in g
        tool = by_name[g["name"]]
        for key in ("name", "description", "inputSchema"):
            assert canon(tool[key]) == canon(g[key]), f"{g['name']}.{key} drifted from golden"  # §4: byte identity of the D4 freeze
        assert "outputSchema" not in tool  # §4 trap: none survives in the new listing


def test_tools_call_validation_error_shape():
    # §5: tool-level failures are RESULTS with isError: true, never JSON-RPC
    # errors; text = compact JSON {"error": msg}. The message string survives
    # the wire change verbatim (T03 fixture golden/legacy-behavior.json case
    # get_guide guideid "0": "Guide lookup failed: guideid must be a positive
    # integer, got '0'" — the _brief()/repr form, fixture-authoritative);
    # the legacy "Error calling tool 'get_guide': " prefix (fastmcp 3.4.7,
    # live-probed, _chain corrected fact row) does NOT — the equality below
    # pins both halves of that statement.
    p = spawn()
    try:
        resp = rpc(p, {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {
            "name": "get_guide", "arguments": {"guideid": "0"}}})  # local validation short-circuit, network-free
        result = resp["result"]
        assert result["isError"] is True  # §5: isError on the result, not a JSON-RPC error
        assert_era_triple(result)  # §5: D3 triple rides every result
        assert result["content"][0]["text"] == compact(
            {"error": "Guide lookup failed: guideid must be a positive integer, got '0'"})  # §5/D4: compact JSON text, string survives, fastmcp prefix gone
        assert "structuredContent" not in result  # §4/§5: era server never emits structuredContent
    finally:
        cleanup(p)


def test_tools_call_query_error_shape():
    # §5 family (chain §7 short-circuit #2): search_guides "" fails local
    # validation before any HTTP; message from the T03 fixture family
    # (client.py:836 "query must be a non-empty string", wrapped by
    # server.py:438 "Search failed: {e}").
    p = spawn()
    try:
        resp = rpc(p, {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {
            "name": "search_guides", "arguments": {"query": ""}}})
        result = resp["result"]
        assert result["isError"] is True  # §5
        assert_era_triple(result)  # §5
        assert result["content"][0]["text"] == compact(
            {"error": "Search failed: query must be a non-empty string"})  # §5/D4 compact text
        assert "structuredContent" not in result  # §4/§5: era server never emits structuredContent
    finally:
        cleanup(p)


def test_tools_call_unknown_tool():
    p = spawn()
    try:
        resp = rpc(p, {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {
            "name": "bogus", "arguments": {}}})
        result = resp["result"]  # §5: unknown tool is a dispatch-dict RESULT, not a crash and not a JSON-RPC error
        assert result["isError"] is True  # §5
        assert_era_triple(result)  # §5
        assert result["content"][0]["text"] == compact({"error": "Unknown tool: bogus"})  # §5 dispatch dict → compact JSON text
    finally:
        cleanup(p)


def test_tools_call_missing_params_is_32602():
    # §5: a tools/call whose params object (or its string name) is missing is
    # an INVALID-PARAMS JSON-RPC error — checked upfront, never a KeyError
    # surfacing as -32603.
    p = spawn()
    try:
        resp = rpc(p, {"jsonrpc": "2.0", "id": 10, "method": "tools/call"})  # no params key at all
        assert resp["id"] == 10
        assert resp["error"]["code"] == -32602  # §5
    finally:
        cleanup(p)
    p = spawn()
    try:
        resp = rpc(p, {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {}})  # params without name
        assert resp["id"] == 11
        assert resp["error"]["code"] == -32602  # §5 second arm: empty params dict
    finally:
        cleanup(p)


def test_ping_answers_empty():
    p = spawn()
    try:
        resp = rpc(p, {"jsonrpc": "2.0", "id": 12, "method": "ping"})
        assert resp["id"] == 12
        assert resp["result"] == {}  # §6: keepalive ping → empty result (lenient EmptyResult)
    finally:
        cleanup(p)


def test_unknown_method_32601():
    p = spawn()
    try:
        resp = rpc(p, {"jsonrpc": "2.0", "id": 13, "method": "resources/list"})
        assert resp["id"] == 13
        assert resp["error"]["code"] == -32601  # §3 catch-all: era-absent methods get -32601, id echoed
    finally:
        cleanup(p)


# ---------------------------------------------------------------------------
# Regression tests (5) — REFERENCE §1/§7 server-killer guards
# ---------------------------------------------------------------------------

def test_id_less_unknown_is_silent():
    p = spawn()
    try:
        # §1: NO id → notification: never respond, even for unknown methods
        # (a spurious error response corrupts client message correlation)
        send_line(p, json.dumps({"jsonrpc": "2.0", "method": "foo/bar"}))
        resp = rpc(p, {"jsonrpc": "2.0", "id": 14, "method": "ping"})
        assert resp["id"] == 14  # §1: next reply is THIS id — no phantom error line for the id-less request
    finally:
        cleanup(p)


def test_non_dict_json_lines_do_not_kill_the_server():
    p = spawn()
    try:
        for raw in ("5", "null", "[1,2]", '"str"'):  # §1: isinstance(req, dict) guard — valid JSON, not an object: skip, never die
            send_line(p, raw)
        resp = rpc(p, {"jsonrpc": "2.0", "id": 15, "method": "ping"})
        assert resp["id"] == 15  # §1: id-correlated answer, not a phantom response to garbage
        assert p.poll() is None  # §7: process alive after four non-dict lines
    finally:
        cleanup(p)


def test_non_string_method_routes_as_unknown():
    p = spawn()
    try:
        resp = rpc(p, {"jsonrpc": "2.0", "id": 9, "method": 42})  # §1: non-string method (42) → route as unknown-method, don't crash
        assert resp["id"] == 9
        assert resp["error"]["code"] == -32601  # §3: catch-all answered it — server alive and routing
    finally:
        cleanup(p)


def test_garbage_lines_do_not_kill_the_server():
    p = spawn()
    try:
        send_line(p, "not json")  # §1 json.loads except: skip garbage, NEVER die
        send_line(p, "{{{{")
        resp = rpc(p, {"jsonrpc": "2.0", "id": 16, "method": "ping"})
        assert resp["id"] == 16  # §7: still serving after garbage
        assert p.poll() is None
    finally:
        cleanup(p)


def test_binary_garbage_line_does_not_kill_the_server():
    # REFERENCE §7 skeleton, copied verbatim (bytes Popen, stderr=DEVNULL,
    # G→D→G→L, id correlation, liveness, rc==0 on EOF; §1 reconfigure guard
    # is what makes this survivable post-migration).
    # The two reads are wrapped in the fleet deadline helper — a timeout
    # wrapper, not a skeleton deviation (just-eat T03 precedent).
    discover_line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "server/discover"})
    tools_list_line = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    p = subprocess.Popen(SERVER_CMD, cwd=REPO, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        p.stdin.write(b"\xff\xfe\x00garbage\n")                                    # §1/§7 G — pre-stream invalid UTF-8
        p.stdin.write(discover_line.encode() + b"\n"); p.stdin.flush()              # D
        line = read_line_with_timeout(p.stdout, TIMEOUT); assert line, "no response to discover (binary pre-garbage)"
        resp = json.loads(line)
        assert resp["id"] == 1 and resp["result"]["supportedVersions"] == ["2026-07-28"]  # §2 id-correlated through garbage
        p.stdin.write(b"\x00\xff\n")                                                # §7 G — mid-stream garbage
        p.stdin.write(tools_list_line.encode() + b"\n"); p.stdin.flush()            # L
        line2 = read_line_with_timeout(p.stdout, TIMEOUT); assert line2, "no response to tools/list (binary mid-garbage)"
        resp2 = json.loads(line2)                                                   # id==2 proves no phantom response to G (§1)
        assert resp2["id"] == 2 and "result" in resp2
        assert p.poll() is None                                                     # §7: liveness
        p.stdin.close(); assert p.wait(timeout=5) == 0                              # §7: exit ONLY on stdin EOF, rc 0
    finally:
        cleanup(p)


# ---------------------------------------------------------------------------
# ifixit-specific D3 double-pin (1)
# ---------------------------------------------------------------------------

def test_no_structured_content_emission_path():
    """D3 double-pin, in-process. The subprocess success path (a tool that
    RETURNS structuredContent) is network-bound and cannot be exercised
    network-free; the error-path wire tests above (ids 7-9 assert
    structuredContent absence on results) plus this static pin jointly close
    the §4 trap honestly: (a) the era TOOLS list carries no outputSchema (the
    client caches it at tools/list time and then DEMANDS structuredContent on
    every success — RuntimeError), and (b) the server source contains no
    structuredContent emission path at all.

    Expected RED until T07/T08: importing the legacy module under $PYH fails
    (no fastmcp there); post-migration the module is stdlib-only.
    """
    try:
        import ifixit_mcp.server as srv  # $PYH resolves the package from repo src/ via the editable .pth
    except Exception as exc:  # expected-red: legacy module still needs fastmcp/pydantic
        pytest.fail(
            f"in-process import of ifixit_mcp.server failed under $PYH ({exc!r}) — "
            "expected-red at T04; stdlib-only from T07/T08")
    with open(os.path.join(REPO, "src", "ifixit_mcp", "server.py"),
              encoding="utf-8") as server_source:
        source = server_source.read()
    assert "structuredContent" not in source  # §4 trap: no emission path anywhere in the server
    for tool in srv.TOOLS:  # §4: the era TOOLS constant (T07) must carry no outputSchema
        assert "outputSchema" not in tool, f"{tool.get('name')}: outputSchema present"
        assert "structuredContent" not in json.dumps(tool)
