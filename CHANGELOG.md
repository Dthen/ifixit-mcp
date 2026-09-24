# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Dates for 0.1.0 and 0.2.0 are taken from the git log. The 0.3.0 entry is
completed on the recovery date, 2026-09-24, when its local annotated tag is cut.

## [0.3.0] - 2026-09-24

### Changed
- Rewritten as a dependency-free Python-stdlib MCP server speaking only the
  stateless 2026-07-28 era (legacy `initialize` -> JSON-RPC -32601).
- The asyncio client layer (rate-limit lock, in-flight coalescing, retry sleeps)
  serialized away.
- `httpx` -> `urllib` (stdlib only — no external dependencies).
- Pydantic coercion replaced by hand-written validation (missing-parameter
  pydantic dumps gone, clean messages).

### Removed
- SIGTERM/atexit handling.
- `launcher.py`.
- The `ifixit-mcp` console-script entry.
- `outputSchema`/`structuredContent` emission.

### Notes
- TTL/rate-limit interval/param caps preserved.
- `DEFAULT_USER_AGENT` intentionally retains the byte-stable `ifixit-mcp/0.1.0`
  wire identity; it is not the package-version site.
- Tool error text shape `{"error": ...}` replaces the
  `"Error calling tool '<name>': ..."` prefix (live-probed literal).

## [0.2.0] - 2026-08-19

Migrated to standalone `fastmcp` (mcp SDK 2.x dropped `mcp.server.fastmcp`).
Commit `b230b17`.

## [0.1.0] - 2026-08-01

Initial release: 8 tools, 542 tests.
Commit `658af5e`.
