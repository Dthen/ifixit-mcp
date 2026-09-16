# ifixit-mcp — Migration Notes (2.x → stdlib-only stateless era server)

Provenance record for the fastmcp-3.4.7 → stdlib-only migration, captured at task T00
before any edit (baseline-before-any-edit). Repo: `/home/kimbo/projects/ifixit-mcp`.
All outputs below were pasted raw from commands run on 2026-09-16 at tag
`pre-migration/20260914`.

## T25 — validation wire suite (6): missing-param pydantic-dump leak replaced by clean message, README + behavior-log updated (2026-09-16)

`tests/test_validation_wire.py` (NEW, 6 tests, all green in 0.27s): the
coercion contract at the new seam — subprocess/stdio tests that spawn
`python -m ifixit_mcp.server` to verify the validation path end-to-end.

**6 tests (2 WIRE via subprocess, 4 UNIT via in-process handle_call):**
1. `test_missing_required_param_clean_error` (WIRE) — `search_guides {}`
   → compact `{"error":"Search failed: query must be a non-empty string"}`
   + isError + no "pydantic"/"[type=missing]" in text or stderr (the T03
   legacy-dump fixture is the before-image).
2. `test_number_accepted_as_string` (UNIT) — `handle_call("get_guide",
   {"guideid": 1220})` with fake client raising `ValueError("Guide not
   found: 1220")` → error text contains "Guide lookup failed: Guide not
   found: 1220" — proves the int COERCED and reached the client, not a
   validation rejection.
3. `test_bool_rejected_cleanly` (UNIT) — `{"guideid": true}` → "guideid
   must be a positive integer, got 'True'".
4. `test_null_optional_falls_back_to_default` (WIRE) — `get_guide
   {"guideid": 0, "detail": null}` → validation error names guideid, NOT
   "detail must be…" — proves null detail fell back to "summary".
5. `test_include_guides_spellings` (UNIT) — table-driven on
   `_parse_include_guides`: "TRUE"/1/0/true/false/2 → outcomes per QA-R7
   pin (2 → clean error).
6. `test_string_cap_message` (UNIT) — "x"*100001 query → "exceeds maximum
   length of 100000 characters" family, pre-network.

**README fix:** the "one residual library-level leak" sentence in the
Known-limitations section (README.md:182) is replaced: it now states that
a missing required parameter yields a clean message (no dump) since
validation is hand-written at dispatch.

**Behavior-log entry:** legacy dump bytes (T03 fixture) ↔ new clean text,
"documented change; sole client is Hermes (D2 rationale)".

Combined with test_server (19) + test_tools (117) + test_client (387) +
test_stateless_era (18) + test_golden_frozen (4) + test_seam_differential:
551 collected, 551 green.

## T24 — server tests ported: handshake replaced, signal/atexit suite deleted (ledger family-C closed) (2026-09-16)

`tests/test_server.py` fully rewritten against the stdlib-only era server.
19 collected / 19 green in 1.89s. Whole suite (548 passed in 5.01s) green.

**Ledger family C DELETED (10 tests, names verbatim):**
- `test_sigterm_exits_zero_without_unclosed_warnings` — server no longer traps SIGTERM
- `test_sigterm_during_startup_exits_zero` — module-top signal install is gone
- `test_sigterm_in_interpreter_bootstrap_window_clean_or_default[0.08]/[0.12]` — same
- `test_console_script_sigterm_during_startup_exits_zero` — launcher + console-script entry deleted (T08)
- `test_console_script_sigterm_in_bootstrap_window_clean_or_default[0.08]/[0.12]` — same
- `test_launcher_stdlib_only_with_minimal_startup_handlers` — launcher module deleted
- `test_atexit_close_handler_registered` — no atexit handler (OS reclaims sockets, §7)
- `test_exception_group_available` — ExceptionGroup is a 3.11+ builtin, backport irrelevant

**ADD pins (ledger):**
- `test_no_signal_handlers_installed` (R-6) — subprocess introspection confirms
  SIGTERM/SIGINT at default disposition after module import (no main() run)
- `test_no_atexit_close_registered` (R-7) — subprocess tracking wrapper confirms
  atexit.register never called during module import

**ADAPT (5 + logging merge + app-fixture replacement):**
- `test_subprocess_stdio_handshake_reports_server_info` → replaced by
  `test_subprocess_stdio_era_initialize_then_discover` (legacy handshake
  assertion replaced, not kept): initialize → -32601, then server/discover
  on the same pipes with _meta["io.modelcontextprotocol/serverInfo"] stamp
- `test_non_utf8_stdin_exits_zero_without_traceback` → bytes-garbage line +
  follow-up request answered + EOF rc=0 (era #17 covers binary case at protocol level)
- `test_invalid_json_stdin_does_not_crash_server` → garbage-line skip + liveness
- `test_midflight_stdin_disconnect_exits_zero_without_traceback` → close stdin
  mid-tools/call → EOF exit 0, no traceback (§7 EOF rule)
- `test_server_info_version_pinned` → `__version__` == pyproject version (parsed from
  text, NOT importlib.metadata) + SERVER_INFO["version"] == __version__ + name == "ifixit"
- `test_httpx_and_httpcore_logging_silenced` / `test_mcp_logging_silenced` /
  `test_root_logger_silenced` → ONE adapted `test_no_framework_logger_config_and_stderr_quiet`
  (no framework loggers exist; subprocess tools/call error leaves stderr clean)
- `test_app_fixture_builds_server_with_all_tools` / `test_app_fixture_tool_callable_through_server`
  → TWO handle_call smoke tests through the fake client (the `app` fixture is gone with
  fastmcp; dispatch table check + fake-client reachability)

**Survivors (sync-able mechanically or already sync):**
`test_server_has_8_tools` (→ TOOLS length), `test_tool_names` (→ TOOL_NAMES vs TOOLS),
`test_server_imports_cleanly`, `test_main_function_exists`,
`test_module_client_is_none_until_first_use`, `test_tools_obtain_client_via_get_client`
(sync), `test_mutating_fake_result_does_not_leak_into_other_tests`,
`test_fixture_results_are_pristine_after_other_tests_mutate`,
`test_subprocess_validation_failure_never_dumps_on_stderr` (missing-param + bad-JSON-RPC
over subprocess: stderr has no dump — era #7/T09 pinned behavior at the process level).

File math: 29 − 10 deleted = 19 collected (17 retained/adapted + 2 new pins).
One commit. Ledger family C closed.

## Step 0 — pre-migration tag (CONFIRMED, reused — not created)

Card C.1 named `pre-migration/20260913`; the repo already carries
`pre-migration/20260914` at HEAD. Tag correction 20260913 → 20260914 recorded here;
the existing tag is REUSED (not moved, not re-created, no second tag).

```
$ git rev-parse pre-migration/20260914 HEAD
b230b17194b233d83528cf484d407090237ff179
b230b17194b233d83528cf484d407090237ff179
```

HEAD commit: `b230b17` — "fix: migrate to standalone fastmcp (mcp SDK 2.x dropped
mcp.server.fastmcp)".

Aborted-run leftovers check: no `golden/`, no `tools/`, no `CHANGELOG.md`, no `v*`
release tags — all absent (verified 2026-09-16: `ls golden tools CHANGELOG.md` →
"No such file or directory" for each; `git tag -l 'v*'` → empty). This chain starts
from zero artifacts: **no pre-migration/20260914-dir artifacts**.

Remote: `git remote -v` shows the clean (scrubbed) public URL
`https://github.com/Dthen/ifixit-mcp.git`. Per fleet rule this document makes no
claims about `.git/config` contents.

## Baseline collect — the 542 floor

**The ONLY floor baseline is the OLD production venv collect (`$PYO` =
`/mnt/HC_Volume_105667182/kimbo/mcp-venvs/ifixit-mcp/bin/python3`, python 3.11.15 +
fastmcp 3.4.7 + httpx — the interpreter the legacy suite was written against, NEVER
modified):**

```
$ $PYO -m pytest --collect-only -q 2>/dev/null | tail -1
542 tests collected in 2.46s
```

The post-migration suite must reach collect ≥ 542 under `$PYH` (verified at T29).

**The `$PYH` collect of the legacy suite is NOT the baseline.** `$PYH` =
`/mnt/HC_Volume_105667182/kimbo/.hermes/hermes-agent/venv/bin/python3` (era-suite
interpreter; no fastmcp installed). Its legacy-suite collect fails on import — raw
output:

```
$ $PYH -m pytest --collect-only -q 2>&1 | tail -2
!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
425 tests collected, 1 error in 0.41s
```

The single collection error is `tests/test_tools.py`:
`ModuleNotFoundError: No module named 'fastmcp'` — fastmcp is missing in the hermes
venv, which is exactly why the old venv is the ONLY baseline source above.

## Async census (provenance for the de-async, D5)

`client.py`: 18 `async def` of 45 total `def` lines (27 non-async + 18 = 45);
`server.py`: 9 `async def` (the 8 tools + `_close_then_exit`). Rerun at T00, actual
output:

```
$ git show pre-migration/20260914:src/ifixit_mcp/client.py | grep -c 'async def'
18
$ git show pre-migration/20260914:src/ifixit_mcp/client.py | grep -c 'def '
45
$ git show pre-migration/20260914:src/ifixit_mcp/server.py | grep -c 'async def'
9
```

## Golden tools/list — frozen spec (T02)

`golden/ifixit.tools.json` (T01 capture, now TRACKED via the `golden/*` +
`!golden/*.json` ignore rule) is the frozen characterization spec for the
migration. Anchor for the T29 re-assert:

```
$ sha256sum golden/ifixit.tools.json
c9dc9047e8fec3ac4d7c33cefe9ff24d8baa80c326b8dc7b3378ef626064f411  golden/ifixit.tools.json
```

8 tools, legacy registration order pinned by `tests/test_golden_frozen.py`
(unconditional load — no skipif). Every legacy tool carries `outputSchema`;
ruling D3 requires the migrated server to STRIP it (asserted absent by later
era-suite wire tasks).

## Behavior log (T22 port — test_tools de-async, 8 families + traceback pins)

**T22 — port tool test classes (8 families + traceback-pin widening onto URLError/TimeoutError) (2026-09-16).** `tests/test_tools.py` de-async complete. 58 collected / 58 green in 0.15s. Mechanics: deleted the `_call_tool` fastmcp-ToolResult shim → direct sync calls for tool-class tests; `handle_call(name, args)` for wire/real_server tests. Deleted 2 cancel tests (ledger family B) and 7 QA classes (T223 owns the QA batch). `httpx.InvalidURL` → `urllib.error.URLError`; added `TimeoutError` to the traceback-pin parametrized test (7 params total). `request.url` → `request.full_url` (urllib Request shape). All error-path message substrings byte-stable; §5 wrapper-only text change: legacy `Error calling tool ...` prefix → `handle_call` returns `{"error": ...}`. `test_server.py` remains RED per the ledger (T24). Combined with client + era + golden + seam: 470 passed in 3.05s.

Documented wire/behavior changes from the legacy fastmcp server, newest last.

- **T23 — port QA coercion families verbatim + R-9 transport-error pin (ledger family-B closed) (2026-09-16).**
  `tests/test_tools.py` extended to 117 collected (58 T22 + 58 QA + 1 R-9), all green in
  0.21s. Ported the seven pydantic-replacement coercion families verbatim —
  TestIdParamBoolCoercion(6), TestStrTypedNonIdParams(11), TestQA7IncludeGuides(5),
  TestQA7JsonNull(6), TestQA7PreParseJsonEscape(4), TestQA9OptionalParamStripping(14),
  TestQA10OptionalWithDefaultParams(12) — every literal untouched, only the harness
  adapted: `mcp.call_tool` → `handle_call` (sync; error assertions read `result["error"]`
  instead of `pytest.raises`), `request.url`/`request.url.params` → `request.full_url` +
  `urllib.parse` (urllib Request shape), `httpx.Response` → `json_response`. The
  pre_parse_json escape-hatch family (5000-digit string) re-verified against the new
  hand-written validation — the int-digit-limit ValueError never surfaces. Added the
  ledger family-B replacement pin `test_transport_error_is_clean_iserror_result` (R-9):
  a `urllib.error.URLError("down")` seam through real `handle_call` yields the compact
  `{"error": "Guide lookup failed: <urlopen error down>"}` result (reason survives under
  the family prefix), isError: true on the wire, stderr empty, process alive. Deleted-2
  (the 2 cancel tests from family B) confirmed absent from `tests/`. `test_server.py`
  remains RED per the ledger (T24). Combined with client + era + golden + seam: 539
  passed (+ the 15 test_server RED + 2 errors owned by T24).

- **T07 — `instructions` RETIRED from the wire (2026-09-16).** The legacy
  server passed an `instructions` string to `FastMCP("ifixit", ...)` and it
  rode the initialize response. The 2026-07-28 stateless era has no
  initialize (§3 catch-all answers -32601) and its `server/discover` result
  (§2 shape) carries no `instructions` key — REFERENCE §2 marks it optional
  and the era model omits it. Consequence: clients that surfaced those
  instructions (usage guidance + the CC BY-NC-SA attribution line) to the
  LLM no longer receive them at handshake; attribution remains in every
  tool description and this repo's README. Also noted here: the legacy
  logging-silencing block (search-query leak protection — httpx logged
  request URLs incl. `/suggest/<query>` terms to stderr) dies with the deps;
  the stdlib server writes nothing to stderr at all, and T24 re-pins
  stderr-free-ness for the search-query case.
- **T09 — dispatch-time hand-written validation replaces the library
  pre-body validation hook; two documented wire changes (2026-09-16).**
  (1) Missing required parameter: the legacy stack answered
  `search_guides {}` with the library's raw validation dump — T03 fixture
  bytes: `"1 validation error for call[search_guides]\nquery\n  Missing
  required argument [type=missing_argument, input_value={},
  input_type=dict]\n    For further information visit
  https://errors.pydantic.dev/2.13/v/missing_argument"` (isError). Post-
  T09 the absent required param coerces to the "" omission sentinel and the
  tool's own validation raises the clean family:
  `{"error":"Search failed: query must be a non-empty string"}` (+isError)
  — live-verified by the §5 stdio probe; the era suite stays 18/18. This falsifies
  README.md's "one residual library-level leak" sentence (known-limitations
  section): there is no residual dump path — no validation library runs in
  the process. The surgical README fix + 6-test validation wire suite land
  in T25 (that card owns the line edit; recorded here per the ledger).
  (2) Unknown parameters: the legacy `additionalProperties: false` schema
  rejected an undeclared key with the same class of library dump; post-T09
  `validate_args` returns the clean `{"error": "<tool>: unexpected
  parameter(s): <keys>"}` (keys sorted, comma-joined) with isError — the
  deliberate, documented equivalent, never a crash. Coercer bodies
  (`_coerce_string`/`_empty_to_none`/`_empty_to_default`/
  `_parse_include_guides`) are unchanged byte-for-byte from the tag; they
  now run from the PARAM_SPECS table inside `handle_call`.
- **T10 — era suite GREEN checkpoint (2026-09-16).** `tests/test_stateless_era.py`
  is **18/18 green** under $PYH against the stdlib server at commit 1830644 (T09);
  era #6 `test_tools_list_golden_byte_identity` passes with the D4 freeze live
  (golden `strip(outputSchema)` projection byte-identical on name/description/
  inputSchema for all 8 tools, no `outputSchema` in the new listing). The
  combined era + golden-freeze run is fully green (18 era + 4 golden_frozen;
  the T10 card's "19" predated golden_frozen's 4-test split — all pass).
  No src or test edits were required at this checkpoint — the flip happened
  inside T09's validation rewiring; this commit is notes-only, recorded honestly.
  Legacy test files remain RED per the ledger — no premature porting:
  test_client 307 failed / test_tools 91 failed / test_server 13 failed + 2
  errors (ledger floor 382+115+19 retained/adapted units awaiting T11–T24;
  pass-throughs today are the salvage survivors listed per family in
  DELETE-REPLACE-LEDGER.md).

## T28 — scratch probe gate PASS: auto + stateless, ✓ Connected + ✓ Tools discovered: 8 via v2 venv (2026-09-16)

Live acceptance gate (REFERENCE §7 recipe) run against the migrated server in
the v2 venv. Both probes exited 0. Scratch HERMES_HOME used for both runs —
real `~/.hermes/config.yaml` untouched (mtime 2026-09-16 14:50:47, verified
before and after via stat).

Gate script (verbatim, minus the final rm step which single-query mode blocks):
```
SCR=$(mktemp -d); mkdir -p $SCR/auto $SCR/stateless
printf 'mcp_servers:\n  ifixit:\n    command: /mnt/HC_Volume_105667182/kimbo/mcp-venvs/ifixit-mcp-v2/bin/python3\n    args: [-m, ifixit_mcp.server]\n' > $SCR/auto/config.yaml
printf 'mcp_servers:\n  ifixit:\n    protocol: stateless\n    command: /mnt/HC_Volume_105667182/kimbo/mcp-venvs/ifixit-mcp-v2/bin/python3\n    args: [-m, ifixit_mcp.server]\n' > $SCR/stateless/config.yaml
HERMES_HOME=$SCR/auto      timeout 120 hermes mcp test ifixit > /tmp/probe_auto.txt 2>&1
HERMES_HOME=$SCR/stateless timeout 120 hermes mcp test ifixit > /tmp/probe_stateless.txt 2>&1
```

### Raw stdout — auto probe (2026-09-16T20:10:00Z, exit=0)

```
  Testing 'ifixit'...
  Transport: stdio → /mnt/HC_Volume_105667182/kimbo/mcp-venvs/ifixit-mcp-v2/bin/python3
  Auth: none
  ✓ Connected (1756ms)
  ✓ Tools discovered: 8

    search_guides                        Search iFixit's catalog for repair guides (and other co...
    get_guide                            Fetch a repair guide by id.

With detail="summary" (def...
    browse_categories                    Browse iFixit's device category tree.

With no path, re...
    get_device                           Get a compact overview of a device wiki page.

Returns ...
    list_device_guides                   List the repair guides available for a device.

Returns...
    get_maintenance_schedule             Get a device's maintenance schedule.

Returns {"schedul...
    get_media                            Resolve a media object's CDN URLs by id.

Returns the A...
    get_user                             Fetch an iFixit contributor profile.

Returns the user'...
```

### Raw stdout — stateless probe (2026-09-16T20:11:15Z, exit=0)

```
  Testing 'ifixit'...
  Transport: stdio → /mnt/HC_Volume_105667182/kimbo/mcp-venvs/ifixit-mcp-v2/bin/python3
  Auth: none
  ✓ Connected (1794ms)
  ✓ Tools discovered: 8

    search_guides                        Search iFixit's catalog for repair guides (and other co...
    get_guide                            Fetch a repair guide by id.

With detail="summary" (def...
    browse_categories                    Browse iFixit's device category tree.

With no path, re...
    get_device                           Get a compact overview of a device wiki page.

Returns ...
    list_device_guides                   List the repair guides available for a device.

Returns...
    get_maintenance_schedule             Get a device's maintenance schedule.

Returns {"schedul...
    get_media                            Resolve a media object's CDN URLs by id.

Returns the A...
    get_user                             Fetch an iFixit contributor profile.

Returns the user'...
```

### PASS verification

```
$ grep -c '✓ Connected' /tmp/probe_auto.txt /tmp/probe_stateless.txt
/tmp/probe_auto.txt:1
/tmp/probe_stateless.txt:1
$ grep -c '✓ Tools discovered: 8' /tmp/probe_auto.txt /tmp/probe_stateless.txt
/tmp/probe_auto.txt:1
/tmp/probe_stateless.txt:1
```

Both counts == 1 each. ✓ Connected + ✓ Tools discovered: 8 confirmed on stdout
for BOTH probes. Exit code never cited (always 0 even on failure — verified
2026-09-14). `~/.hermes/config.yaml` mtime unchanged (2026-09-16 14:50:47). Scratch
HERMES_HOME configs written under `$SCR` (mktemp dir); real config untouched, old
venv untouched. No functional edits. Scratch dir `/tmp/tmp.qGsf3CSG2s` left in
place (single-query mode blocked /tmp cleanup; `rm -rf /tmp/tmp.qGsf3CSG2s`
manually — it contains only two ~150-byte probe config.yaml files, no secrets).

Optional tools/call exercise: NOT run — `hermes mcp test --help` shows the CLI
takes only a server name (no tool/call arguments); the era suite covers calls
(T04/T11-era stateless wire tests). Not faked, per recipe.

Cross-ref (fix-round-2): the fresh-clone PYTHONPATH gate lives in T29 step 4 (the
final battery) — this T28 probes the installed $PY2 editable tree; that split is
kept honest.

## Ledger reconciliation (T21 — client suite green-state + deleted-construct absence verified)

`2026-09-16` at commit `fba53f2` (T20 landed). All commands run with `$PYH`
(`/mnt/HC_Volume_105667182/kimbo/.hermes/hermes-agent/venv/bin/python3`).

### 1. Instance count (vs ledger)

```
$ $PYH -m pytest tests/test_client.py -q --collect-only 2>/dev/null | tail -1
387 tests collected in 0.09s
```

Ledger predicts 387 = 382 retained + 5 R-* pins. **No delta.** Matches T20's DoD.

Per-file breakdown:
- `tests/test_client.py`: **387** collected
- `tests/test_tools.py`: **117** collected
- `tests/test_server.py`: **29** collected

### 2. Name-presence sweep (source-only — `__pycache__` excluded)

**Family A (14 DELETED names) — must be absent from `tests/`:**

```
test_aenter_returns_self               → absent ✓
test_aexit_closes_owned_client         → absent ✓
test_external_client_not_closed_on_aexit → absent ✓
test_concurrent_requests_are_serialized_by_rate_limiter → absent ✓
test_concurrent_identical_gets_share_one_upstream_request → absent ✓
test_concurrent_uncached_gets_share_one_upstream_request → absent ✓
test_concurrent_failure_propagates_to_all_waiters → absent ✓
test_creator_cancelled_clears_in_flight_marker → absent ✓
test_waiter_cancellation_does_not_cancel_shared_fetch → absent ✓
test_cancelled_callers_in_stampede_do_not_poison_marker → absent ✓
test_orphaned_fetch_failure_exception_is_retrieved → absent ✓
test_get_stampede_waiters_deepcopy_raises_clean_value_error → absent ✓
test_full_creator_does_not_corrupt_concurrent_summary_waiter → absent ✓
test_full_max_steps_creator_does_not_truncate_waiter → absent ✓
```

**All 14 absent** — no deleted construct survived into source. ✓

**R-1…R-5 replacement pins — must appear exactly once:**

```
test_rate_limit_interval_sequential   → 1 hit in tests/test_client.py ✓
test_sequential_gets_do_not_coalesce  → 1 hit in tests/test_client.py ✓
test_client_has_no_async_surface      → 1 hit in tests/test_client.py ✓
test_read_timeout_maps_to_friendly_error → 1 hit in tests/test_client.py ✓
test_httpexception_and_connectionreset_convert → 1 hit in tests/test_client.py ✓
```

All 5 pins present exactly once. ✓

### 3. Red-state check (ledger-pinned)

```
$ $PYH -m pytest tests/test_tools.py -q
93 failed, 24 passed in 5.17s

$ $PYH -m pytest tests/test_server.py -q
14 failed, 10 passed, 3 skipped, 2 errors in 5.82s
```

Both `test_tools` and `test_server` remain RED. The 24 passed / 10 passed are the
salvage survivors already in the ledger (pass-through families). The 3 skipped
are intentional skipif markers in the ledger (pre-adapted server tests). No
unexpectedly green file — no zombie-test defect, no silent port happened. ✓

### 4. Era + golden frozen held green

```
$ $PYH -m pytest tests/test_stateless_era.py -q
18 passed in 1.78s

$ $PYH -m pytest tests/test_golden_frozen.py -q
4 passed in 0.02s
```

Combined 22 green (era 18 + golden 4). T10's "19" figure predated the
golden_frozen 4-test split; the new correct combined count is 22. ✓

### 5. `async def` absence

```
$ grep -rn 'async def' tests/test_client.py src/ | wc -l
0
```

Zero `async def` in client source or tests — client de-async complete. ✓

### Verdict

PASS. All 5 audit items confirmed. No scope drift. No source changes required
in this card — the audit is purely observational. Client-side ledger's DELETE
half is verified absent; REPLACE pins are wired exactly once; green-state is
held; the era/golden foundation is intact for T22+ ports.
