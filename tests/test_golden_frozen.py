"""Golden tools/list characterization spec — T02.

The legacy (pre-migration) ``tools/list`` payload captured at T01 is the FROZEN
CHARACTERIZATION SPEC for the migration: it pins the exact tool set, registration
order, and schema shape that the new stdlib-only era server must reproduce (or
deliberately deviate from, with a ledger entry).

This test loads the golden UNCONDITIONALLY — no skipif. The golden file is a
tracked spec artifact (``golden/ifixit.tools.json``); a missing or ignored golden
is a fresh-clone defect (REFERENCE §4 golden discipline, recipe 5), not an
optional fixture.

D3 note: every legacy tool carries an ``outputSchema`` (fastmcp synthesizes it).
The migrated era server must STRIP ``outputSchema`` from tools/list — the assert
below documents that strip requirement so later tasks (era-suite wire tests) can
assert its ABSENCE against this frozen PRESENCE.
"""

from __future__ import annotations

import json
from pathlib import Path

# Repo root = parent of tests/ — resolved from this file, never from CWD,
# so the test passes from any working directory.
GOLDEN = Path(__file__).resolve().parent.parent / "golden" / "ifixit.tools.json"

# Exact registration order captured from the legacy server at T01 (chain:
# live-verified repo facts — 8x @mcp.tool() in server.py, registration order).
T01_TOOL_ORDER = [
    "search_guides",
    "get_guide",
    "browse_categories",
    "get_device",
    "list_device_guides",
    "get_maintenance_schedule",
    "get_media",
    "get_user",
]


def _load_golden():
    # Unconditional hard open: tracked spec, not optional data.
    with GOLDEN.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def test_golden_exists_and_is_tracked():
    """The golden must be present in any checkout — it is a tracked spec file."""
    assert GOLDEN.is_file(), (
        f"missing tracked golden spec {GOLDEN} — golden/* + !golden/*.json "
        "in .gitignore keeps it tracked (fresh-clone defect if absent)"
    )


def test_golden_freezes_eight_tools_in_order():
    tools = _load_golden()
    assert len(tools) == 8, "legacy tools/list froze exactly 8 tools"
    assert [t["name"] for t in tools] == T01_TOOL_ORDER, (
        "golden pins the legacy registration order"
    )


def test_golden_every_input_schema_is_object():
    tools = _load_golden()
    for t in tools:
        assert t["inputSchema"]["type"] == "object", (
            f"{t['name']}: legacy inputSchema root type must be 'object'"
        )


def test_golden_output_schema_present_documents_d3_strip():
    """Legacy golden CARRIES outputSchema on all 8 tools (fastmcp synthesis).

    This is the frozen evidence for ruling D3: the migrated stdlib-only server
    must emit tools/list WITHOUT outputSchema. Later era-suite wire tests assert
    absence; this test pins that the legacy side had it present.
    """
    tools = _load_golden()
    assert all("outputSchema" in t for t in tools), (
        "every legacy tool carries outputSchema — D3 strip requirement "
        "for the migrated server"
    )
