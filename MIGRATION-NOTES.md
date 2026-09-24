# ifixit-mcp — Migration Notes and T29 Release Evidence

This file preserves the final release-candidate reconciliation while pointing
back to immutable provenance in git history and
`/home/kimbo/.hermes/plans/mcp-2x-migration-v3/tasks/ifixit-mcp/`.

## T29 release-candidate final battery (2026-09-24)

Repository state before repair commit
------------------------------------
- branch: main
- HEAD: c7b4994b38c369a3c7cbf4dbc01e2b9016dece82
- origin/main: 658af5efe913023cb2b639688a28ab72d9ba704a
- delta: 0 behind / 32 ahead
- tree: clean before T29 repair work
- existing tag: pre-migration/20260914 -> b230b17194b233d83528cf484d407090237ff179
- v0.3.0: absent at start; this was the local release-metadata defect

Floor and full suite — pre-repair baseline
--------------------
$ PYH=/mnt/HC_Volume_105667182/kimbo/.hermes/hermes-agent/venv/bin/python3
$ $PYH -m pytest tests/ --collect-only -q
557 tests collected in 0.36s

Actual per-file collection:
- tests/test_client.py: 387
- tests/test_tools.py: 117
- tests/test_server.py: 19
- tests/test_stateless_era.py: 18
- tests/test_golden_frozen.py: 4
- tests/test_seam_differential.py: 3
- tests/test_validation_wire.py: 6
- tests/test_zero_deps.py: 3
Total: 557

The T00 floor provenance remains: the old production interpreter
`/mnt/HC_Volume_105667182/kimbo/mcp-venvs/ifixit-mcp/bin/python3`
collected 542 tests. The post-migration floor is 557, therefore +15 over the
542 baseline. Honest reconciliation against the canonical ledger walk:

  542 baseline
  - 26 deleted test instances (A=14, B=2, C=10)
  = 516 retained/adapted instances
  + 18 era tests
  + 4 golden-freeze tests (the earlier ledger's single-unit estimate became
    a four-test module)
  + 3 seam-differential tests
  + 6 validation-wire tests
  + 3 zero-dependency/R-8 tests (the earlier ledger's two zero-deps estimate
    became a three-test module)
  + 7 net additional replacement instances beyond retained/adapted files
  = 557

Per-file legacy reconciliation:
- client: 396 baseline - 14 concurrency deletions + 5 R-1..R-5 pins = 387
- tools: 117 baseline - 2 cancellation deletions + 1 widened traceback parameter
  + 1 R-9 pin = 117
- server: 29 baseline - 10 signal/atexit/launcher instances + 2 R-6/R-7 pins
  - 2 additional server tests consolidated during T24 = 19
- new modules: 18 + 4 + 3 + 6 + 3 = 34
Total: 387 + 117 + 19 + 34 = 557

Ledger/zombie/skip audit
------------------------
- all 26 deleted test names: absent as executable definitions
- R-1 through R-9: exactly one definition each
- pytest skip/xfail/skipif markers: 0
- AST zombie scan: 0 test functions without an assertion/pytest.raises/pytest.fail
  (two legacy ordering tests are state/import behavior and are covered by the
  immediately following independent test)
- `DEVIATION from REFERENCE` in src/: 0
- deleted async source surface: no `async def` in src/
- generated metadata/cache files: not tracked

$ $PYH -m pytest tests/ -q
557 passed in 7.66s

Repair additions after the baseline battery
-------------------------------------------
The metadata audit found six release-documentation/test-description defect groups:

1. README described the old, invented `Error executing tool <name>` text three
   times although the actual era wire is compact `{"error":"..."}` content.
   All three locations were corrected. A regression test,
   `test_tool_error_wire_text_is_compact_error_json`, was added and failed first
   on the malformed expected literal (RED), then passed after correction (GREEN).
   It now covers handler-prefixed, unknown-tool, non-object, unexpected-key, and
   bare validation errors. README also now exempts protocol `ping` from the era
   result triple and narrows attribution to claims the stateless wire actually
   carries.
2. CHANGELOG called 2026-09-14 the T29 tag date, but the live tag was absent.
   The recovery is dated 2026-09-24; 0.3.0 is completed when the local
   annotated tag is cut on that date.
3. CHANGELOG did not explain the intentionally stale User-Agent version literal.
4. API_COVERAGE presented 2026-07-31 FastMCP handshake/version evidence as
   current. It is now explicitly historical and the release evidence table is
   refreshed for the stateless 0.3.0 candidate.
5. The version-pin test docstring incorrectly described package version 0.1.0;
   behavior was already correct and now the description is accurate.
6. README's development count was advanced from 557 to 558 with the new regression.

These are the only repair changes before the final release commit. The new test
raises the final count from 557 to 558; final post-repair collection/full/clone
results are recorded below.

Isolated fresh-clone/fixture gate — pre-repair baseline
---------------------------------
A temporary local clone was created. Clone `src/` was forced first on PYTHONPATH;
the clone's tracked golden/fixture files were used, the v2 package manifest was
checked, and the v2-venv subprocess tests inherited the clone import path.

$ git clone --quiet /home/kimbo/projects/ifixit-mcp <temporary>/clone
$ PYTHONPATH=<temporary>/clone/src $PYH -m pytest tests/ -q
557 passed in 6.53s

- v2 manifest: editable ifixit-mcp 0.3.0 at the repository, pip 24.0,
  setuptools 79.0.1; no runtime dependency
- clone source import scan: no asyncio/httpx/fastmcp/pydantic
- clone scratch removed: yes

Golden and zero-dependency gates
--------------------------------
$ sha256sum golden/ifixit.tools.json
c9dc9047e8fec3ac4d7c33cefe9ff24d8baa80c326b8dc7b3378ef626064f411  golden/ifixit.tools.json

$ /mnt/HC_Volume_105667182/kimbo/mcp-venvs/ifixit-mcp-v2/bin/python3 -m pip list
Package    Version Editable project location
---------- ------- ------------------------------
ifixit-mcp 0.3.0   /home/kimbo/projects/ifixit-mcp
pip        24.0
setuptools 79.0.1

The AST import test confirms every runtime import is stdlib or ifixit_mcp.
The UA literal remains byte-stable as `ifixit-mcp/0.1.0` by explicit design;
it is not a package-version site.

Scratch auto/stateless probes — pre-repair baseline
------------------------------------------------
Both scratch configs invoked the unchanged v2 interpreter with
`python -m ifixit_mcp.server`; the live Hermes config was not read or changed.
Acceptance was based on stdout, not exit status.

Auto:
  ✓ Connected (1536ms)
  ✓ Tools discovered: 8

Stateless:
  ✓ Connected (1613ms)
  ✓ Tools discovered: 8

Both scratch HERMES_HOME directories were removed after the run.

## Historical task-by-task notes

The detailed T00–T28 narrative and raw command captures were intentionally
condensed during T29 so this release artifact states only current, verifiable
evidence. The immutable history remains available through commits from
`785bf8c` through `c7b4994`; the T29 commit records the final reconciliation.

## Protocol/tool/transport reconciliation

- exact 8-tool registration and golden order: pinned
- tools/list: no outputSchema; no structuredContent emission path
- tools/call failures: isError result with compact `{"error":"..."}` text
- initialize: intentional -32601; server/discover answers 2026-07-28
- cache: bounded 256 entries, TTL, deep-copy isolation
- rate/retry: sequential minimum interval; 429-only retry; finite/non-negative
  Retry-After honored and capped at 8s; non-429 not retried
- timeout/transport: TimeoutError, HTTPException, and ConnectionResetError map
  through URLError into a clean tool error; friendly wire error pinned
- package: dependencies=[], no console script, no launcher
- version: pyproject + package __version__ + SERVER_INFO all resolve 0.3.0
- docs: README tool-error and protocol contracts now match the actual compact
  error shape; API_COVERAGE historical evidence explicitly refreshed

Commit/history hygiene
----------------------
At the repair checkpoint there were 31 non-merge commits after
pre-migration/20260914. One T22 follow-up used the subject prefix `docs:` rather
than `ifixit-mcp:`; history was not rewritten. The T29 repair is commit
`2d2ced2`. There are zero merge commits.

Final post-repair verification on commit `2d2ced29c20a5c4b7b45e155e0d42bbbf7133757`
-------------------------------------------------------------------------------
- collection: 558 tests (557 baseline + 1 regression)
- full suite: 558 passed in 6.13s
- isolated clone: 558 passed in 6.95s; clone imports/fixtures verified
- exact-8 auto probe: Connected in 1692ms; Tools discovered: 8
- exact-8 stateless probe: Connected in 1574ms; Tools discovered: 8
- tag: pending creation after this evidence-only finalization

Release/cutover/rollback hand-off
---------------------------------
- Local annotated tag `v0.3.0` is cut only after the final repair commit and must
  peel to exact final HEAD. It is local-only and is not pushed.
- GitHub push/release remains owner-gated D.1b.
- D.1 cutover (not performed here) changes only the live ifixit entry to:
  command: /mnt/HC_Volume_105667182/kimbo/mcp-venvs/ifixit-mcp-v2/bin/python3
  args: [-m, ifixit_mcp.server]
  protocol: stateless
- Rollback: restore the live ifixit command to
  /mnt/HC_Volume_105667182/kimbo/mcp-venvs/ifixit-mcp/bin/python3 and remove
  protocol: stateless, then restart Hermes. The old venv remains untouched until
  D.1b cleanup.
- No live config/gateway change, venv mutation, push, remote mutation, reset, or
  rebase was performed in this task.
- RAM measurement is intentionally absent under owner ruling R5.
