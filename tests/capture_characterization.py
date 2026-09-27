#!/usr/bin/env python3
"""Characterization capture (T03) — pin the LEGACY fastmcp wire contract.

Run under $PYO (the production venv with fastmcp 3.4.7 — the ONLY interpreter
that can import the legacy server). Dev tool; committed with its fixtures.
    cd $R && $PYO tests/capture_characterization.py

Writes two TRACKED fixtures that ARE the contract T08/T09/T11-T24 diff against:
  golden/legacy-behavior.json  — raw tools/call result dicts (the exact JSON-RPC
      ``result`` payload the stdio wire carries; serialized the same way
      mcp/server/stdio.py:79 does it: model_dump_json(by_alias=True,
      exclude_none=True), then parsed — bytes inside ``content[0].text`` are
      NEVER re-touched, no prettifying of the tool's compact JSON text).
  golden/legacy-requests.json  — the exact {method, url, params,
      headers.user-agent} httpx put on the wire (url keeps httpx's own
      percent-encoding).

HOW: the REAL ``ifixit_mcp.server.mcp`` object is driven in-process over an
in-memory client session (mcp.shared.memory, raise_exceptions=False so tool
errors arrive on the wire as isError results instead of escaping), with the
shared ``_client`` swapped for an IfixitClient whose httpx.AsyncClient uses a
MockTransport recorder. The mock client mirrors the PRODUCTION construction
(User-Agent header, follow_redirects=True, timeout=30.0); only
min_request_interval=0 / backoff_base=0.01 are relaxed for fast, deterministic
runs (chain: make_mock_client pattern in tests/conftest.py). All canned bodies
are fixed literals — no randomness, no clock, no network. Zero src/ edits.

WHAT EACH BEHAVIOR CASE PROVES (registration order, then error paths):
 1 search_guides     — dict-success compact-text path: content[0].text is
     COMPACT json (separators=(",",":"), ensure_ascii=False) — DERIVED and
     re-asserted byte-exact below, not assumed; non-ASCII (—, é, 日本語)
     survives verbatim on the wire; guide results projected+summary-truncated
     to 200 chars, non-guide types pass through; quote(safe='') sites visible
     in the percent-encoded /suggest/ URL; structuredContent + _meta present
     (legacy emits them — the migrated server must emit NEITHER, D3/§4).
 2 get_guide         — dict-success (summary mode): *_raw/revisionid/can_edit/
     comments/flags stripped, *_rendered -> *_text plain text, empty step
     title falls back to first line text (80 chars).
 3 browse_categories — D5 PROJECTION CONTRACT: canned 2-level ~tree-shaped
     body; the wire carries ONLY the sorted top-level names — sentinel leaf
     names present in the canned tree must appear NOWHERE on the wire.
 4 get_device        — dict-success wiki projection (summary cut 500, counts,
     breadcrumb names only).
 5 list_device_guides— list-success path (top-level JSON array on the wire),
     dedup + malformed-entry skip.
 6 get_maintenance_schedule — dict-success incl. inherited_from rename.
 7 get_media         — dict-success passthrough of the API image object.
 8 get_user          — dict-success include_guides merge shape {user, guides}
     (about_rendered sanitized to about_text, about_raw dropped).
 9 get_guide full    — cache-hitness: same /guides/1220 key, detail=full
     re-projection with NO extra wire request (in-flight/cached contract).
10 get_guide ERR    — tool-ERROR path: raised ValueError arrives as
     isError:true content text "Error calling tool 'get_guide': Guide lookup
     failed: guideid must be a positive integer, got '0'" (live-probed
     literal, chain-corrected wording). The message STRING must survive
     verbatim into the §5 {"error": ...} replacement (ledger R3); the shape
     change itself is the documented T08 wire change.
11 search_guides {} — missing-required-param LEAK: raw pydantic
     [type=missing_argument] dump text on the wire (README:182; T09/T25
     replace with a clean message — this fixture proves the change is honest).

STR-RETURN PATH: none of the 8 tools can return a bare str post-coercion
except the dead asyncio.CancelledError "Request cancelled" branch (dead in the
sync server — chain D5). Every captured success text below is asserted to
parse as dict/list JSON, so the summary prints
"no live str-return path" — T08's §5 str-passthrough line is provably NOT
needed for this repo.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import httpx

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

import ifixit_mcp.server as srv  # noqa: E402
from ifixit_mcp.client import DEFAULT_USER_AGENT, IfixitClient  # noqa: E402
from mcp.shared.memory import create_connected_server_and_client_session  # noqa: E402

BASE_PATH = "/api/2.0"

# --------------------------------------------------------------------------
# Canned bodies — FIXED literals, deterministic by construction.
# --------------------------------------------------------------------------

SEARCH_QUERY = "battery replacement & more?"

SEARCH_BODY = {
    "query": SEARCH_QUERY,
    "results": [
        {
            "dataType": "guide",
            "guideid": 1220,
            "title": "MacBook Air Battery Replacement — 日本語 café",
            "url": "https://www.ifixit.com/Guide/MacBook-Air-Battery/1220",
            "type": "replacement",
            "difficulty": "Moderate",
            # 250 chars — proves the 200-char summary truncation byte-wise.
            "summary": ("Fixing battery " * 20)[:250],
            "junkNotProjected": "guide-type results lose keys",
        },
        {
            "dataType": "product",
            "id": 5,
            "name": "iFixit Battery",
            "passThroughKey": "non-guide types are untouched",
        },
    ],
}

GUIDE_BODY = {
    "guideid": 1220,
    "title": "MacBook Air Battery Replacement — 日本語 café",
    "url": "https://www.ifixit.com/Guide/MacBook-Air-Battery/1220",
    "difficulty": "Moderate",
    "time_required": {"Value": 45, "unit": "min"},
    "introduction_raw": "<p>RAW MARKUP NEVER LEAVES</p>",
    "introduction_rendered": "<p>Start here <b>café</b>.</p>",
    "conclusion_rendered": "<p>Done — 日本語&nbsp;test é</p>",
    "conclusion_raw": "RAW",
    "revisionid": 42,
    "patrol_threshold": 3,
    "can_edit": True,
    "comments": [{"id": 1}],
    "flags": {"resolved": False},
    "parts": [{"id": 9, "title": "Battery"}],
    "tools": [{"name": "Pentalobe P5"}],
    "steps": [
        {"stepid": 1, "title": "Remove screws", "lines": []},
        {
            "stepid": 2,
            "title": "",
            "lines": [
                {
                    "text_rendered": (
                        "<p>Disconnect the battery&nbsp;connector — do "
                        "not&nbsp;pierce the cell wrapping café 日本語 and keep "
                        "this fallback line comfortably over eighty characters "
                        "to prove the cut</p>"
                    )
                }
            ],
        },
        {"stepid": 3, "title": "Reassemble", "lines": []},
    ],
}

# Category tree shaped like the live /categories payload (nested name dicts),
# two levels plus sentinel leaves — the wire must carry ONLY top-level names.
CATEGORY_TREE: dict = {}
for _top in (
    "Mac",
    "Phone",
    "Tablet",
    "Game Console",
    "Laptop",
    "Computer",
    "Home Appliance",
    "Automotive",
):
    _subtree = {}
    for _i in range(5):
        _leaves = {f"{_top}-S{_i}-ZZLEAF-{_j}": None for _j in range(5)}
        _subtree[f"{_top} Model {_i}"] = _leaves
    CATEGORY_TREE[_top] = _subtree
CATEGORY_TREE["Automotive"] = None  # a leaf branch -> empty list contract
TOP_CATEGORY_NAMES = sorted(CATEGORY_TREE.keys())

DEVICE_WIKI_BODY = {
    "title": "iPhone",
    "display_title": "iPhone",
    "description": ("Device overview café — " * 60)[:600],  # proves 500 cut
    "repairability_score": 7,
    "ancestors": [
        {
            "title": "Electronics",
            "display_title": "Electronics",
            "image": {"thumbnail": "junk-not-projected"},
            "summary": "ancestor summary must not reach the wire",
            "url": "https://www.ifixit.com/Device/Electronics",
        }
    ],
    "featured_guides": [
        {
            "title": "Screen Replacement",
            "guideid": 12345,
            "url": "https://www.ifixit.com/Guide/12345",
            "junkExtra": 1,
        }
    ],
    "children": [
        {"display_title": "iPhone 12", "junk": 1},
        {"title": "iPhone 11", "junk": 2},
    ],
    "parts": {
        "url": "https://www.ifixit.com/Parts/iPhone",
        "categories": [{"tag": "Internal", "count": 3}, {"tag": "Case", "count": 2}],
    },
    "tools": ["Spudger", "Pentalobe P5"],
    "contents_raw": "RAW",
    "contents_rendered": "<p>never on wire ZZDEVICE</p>",
    "linked_wikis": ["never on wire ZZLINK"],
    "related_wikis": ["never on wire ZZREL"],
    "flags": {"x": True},
    "revisionid": 77,
    "source_revisionid": 76,
}

MINI_WIKI_BODY = {
    "title": "Mac mini",
    "guides": [
        {"guideid": 101, "title": "Replace SSD", "url": "u101", "difficulty": "Moderate"},
        {"guideid": 102, "title": "Clean fans", "url": "u102"},
        {"guideid": 101, "title": "dup by guideid — dropped", "url": "u101dup"},
        "not-a-dict-skipped",
        {"url": "no guideid — skipped"},
    ],
    "featured_guides": [
        {
            "guideid": 103,
            "title": "Power Supply Replacement — 日本語",
            "url": "u103",
            "difficulty": "Difficult",
            "time_required_max": "90 min",
            "image": {"thumbnail": "https://cdn/thumb/103.jpg"},
            "junk": 1,
        },
        {"guideid": 101, "title": "dup again — dropped", "url": "u101dup2"},
    ],
}

MAINTENANCE_BODY = {
    "schedules": [
        {
            "task": "Battery service",
            "status": "due",
            "triggers": [{"type": "battery_health_percent", "value": 80}],
        }
    ],
    "inheritedFrom": "iPhone",
}

MEDIA_BODY = {
    "image": {
        "id": 14056,
        "guid": "a1b2c3",
        "mini": "https://cdn.ifixit.com/images/14056/mini.jpg",
        "thumbnail": "https://cdn.ifixit.com/images/14056/thumb.jpg",
        "original": "https://cdn.ifixit.com/images/14056/original.jpg",
    }
}

USER_BODY = {
    "userid": 1,
    "username": "example-user",
    "unique_username": "example-user",
    "reputation": 100,
    "join_date": "2020-01-02T00:00:00Z",
    "badge_counts": {"gold": 1, "silver": 2, "bronze": 3},
    "teams": [1, 2],
    "about_raw": "[[wiki markup never leaves]]",
    "about_rendered": "<p>Hola café — 日本語&nbsp;profile text é</p>",
}

USER_GUIDES_BODY = [
    {"guideid": 7, "title": "My first guide", "url": "u7", "junk": "dropped"},
    "not-a-dict-skipped",
    {"guideid": 8, "title": "Another guide — Café"},
]

# --------------------------------------------------------------------------
# Request recorder (MockTransport) — mirrors the conftest make_mock_client
# pattern, but builds the AsyncClient with the PRODUCTION headers/settings so
# legacy-requests.json records the real wire UA and encoding posture.
# --------------------------------------------------------------------------

RECORDED: list[dict] = []  # flat list across every case, wire order


def _handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    assert path.startswith(BASE_PATH), f"unexpected path {path}"
    rest = path[len(BASE_PATH):]
    RECORDED.append(
        {
            "method": request.method,
            "url": str(request.url),
            "params": [list(pair) for pair in request.url.params.multi_items()],
            "headers": {"user-agent": request.headers.get("user-agent")},
        }
    )
    if rest.startswith("/suggest/"):
        body = SEARCH_BODY
    elif rest.startswith("/guides/"):
        body = GUIDE_BODY
    elif rest == "/categories":
        body = CATEGORY_TREE
    elif rest.startswith("/wikis/maintenance/"):
        body = MAINTENANCE_BODY
    elif rest == "/wikis/CATEGORY/iPhone":
        body = DEVICE_WIKI_BODY
    elif rest == "/wikis/CATEGORY/Mac mini":
        body = MINI_WIKI_BODY
    elif rest.startswith("/media/images/"):
        body = MEDIA_BODY
    elif rest == "/users/1/guides":
        body = USER_GUIDES_BODY
    elif rest == "/users/1":
        body = USER_BODY
    else:
        raise AssertionError(f"capture: no canned body for {rest!r}")
    return httpx.Response(200, json=body, headers={"Content-Type": "application/json"})


# (tool, arguments, proof-label) — first 8 in golden registration order.
CASES: list[tuple[str, dict]] = [
    ("search_guides", {"query": SEARCH_QUERY}),
    ("get_guide", {"guideid": "1220"}),
    ("browse_categories", {}),
    ("get_device", {"title": "iPhone"}),
    ("list_device_guides", {"title": "Mac mini"}),
    ("get_maintenance_schedule", {"title": "iPhone"}),
    ("get_media", {"media_id": "14056"}),
    ("get_user", {"user_id": "1", "include_guides": "true", "limit": "2"}),
    ("get_guide", {"guideid": "1220", "detail": "full"}),  # cache path, case 9
    ("get_guide", {"guideid": "0"}),                        # case 10: isError
    ("search_guides", {}),                                  # case 11: leak
]

GUIDE_ERROR_TEXT = (
    "Error calling tool 'get_guide': Guide lookup failed: "
    "guideid must be a positive integer, got '0'"
)


def _compact(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def _expectations(index: int, tool: str, args: dict, wire: dict) -> None:
    """Per-case hard checks — the capture FAILS LOUDLY if the legacy wire
    drifts from what the docstring claims (pin, don't assume)."""
    content = wire["content"]
    text = content[0]["text"]
    is_error = wire.get("isError")
    if index >= 9:
        # error / leak paths: isError:true, bare text, NO structuredContent
        assert is_error is True, f"case {index}: expected isError true"
        assert "structuredContent" not in wire, f"case {index}: leaked structured"
        if index == 9:
            assert text == GUIDE_ERROR_TEXT, f"case {index} text drift: {text!r}"
        else:
            assert "[type=missing" in text, f"case {index}: pydantic dump missing"
        return
    # success paths
    assert is_error is False, f"case {index}: unexpected isError"
    assert "structuredContent" in wire, f"case {index}: structuredContent absent"
    assert "_meta" in wire, f"case {index}: _meta absent"
    parsed = json.loads(text)
    # §5 encoding derivation: the text is byte-exact COMPACT json, non-ASCII
    # preserved — pin, don't assume (a str root would mean a live str-return
    # path exists; it must not).
    assert isinstance(parsed, (dict, list)), f"case {index}: non-dict/list root"
    assert text == _compact(parsed), f"case {index}: text is not compact json"
    if index == 0:
        # 200-char truncation + non-guide pass-through + non-ASCII literal
        guide_hit = parsed["results"][0]
        assert len(guide_hit["summary"]) == 200
        assert "日本語 café" in text, "ensure_ascii=False not pinned"
        assert set(guide_hit) == {
            "guideid", "title", "url", "type", "difficulty", "summary"
        }, "projection leaked keys"
        assert parsed["results"][1].get("passThroughKey") is not None
    if index == 2:
        # D5: wire carries the projection ONLY — never the raw tree.
        assert parsed == TOP_CATEGORY_NAMES, f"case 2: {parsed!r}"
        assert "ZZLEAF" not in text, "raw tree leaked to the wire!"
    if index == 3:
        # device wiki projection: 500-char summary cut, raw/HTML keys stripped
        assert len(parsed["summary"]) == 500
        assert "ZZDEVICE" not in json.dumps(parsed)
        assert parsed["parts_count"] == 5 and parsed["tools_count"] == 2
    if index == 8:
        # full-detail re-projection from cache: *_raw stripped, text keys
        assert "introduction_text" in parsed and "introduction_raw" not in parsed
        assert len(parsed["steps"]) == 3


async def _capture() -> tuple[list, list]:
    http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(_handler),
        headers={"User-Agent": DEFAULT_USER_AGENT},
        follow_redirects=True,
        timeout=30.0,
    )
    srv._client = IfixitClient(
        client=http_client, min_request_interval=0, backoff_base=0.01
    )
    behavior: list[dict] = []
    requests_fixture: list[dict] = []
    try:
        async with create_connected_server_and_client_session(
            srv.mcp._mcp_server, raise_exceptions=False
        ) as session:
            for index, (tool, args) in enumerate(CASES):
                before = len(RECORDED)
                result = await session.call_tool(tool, args)
                # Exact stdio-wire serialization (mcp/server/stdio.py:79),
                # captured as a dict WITHOUT touching nested text bytes.
                wire = json.loads(
                    result.model_dump_json(by_alias=True, exclude_none=True)
                )
                _expectations(index, tool, args, wire)
                behavior.append({"tool": tool, "arguments": args, "wire": wire})
                for entry in RECORDED[before:]:
                    requests_fixture.append({"tool": tool, "arguments": args, **entry})
    finally:
        await http_client.aclose()
    return behavior, requests_fixture


def main() -> None:
    behavior, requests_fixture = asyncio.run(_capture())

    golden = REPO / "golden"
    out_b = golden / "legacy-behavior.json"
    out_r = golden / "legacy-requests.json"
    for path, payload in ((out_b, behavior), (out_r, requests_fixture)):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
            f.write("\n")

    # ---- definition-of-done summary -------------------------------------
    texts = [c["wire"]["content"][0]["text"] for c in behavior]
    leak = any("[type=missing" in t for t in texts)
    err = any(c["wire"].get("isError") for c in behavior)
    tree_bytes = len(_compact(CATEGORY_TREE).encode("utf-8"))
    browse_text = behavior[2]["wire"]["content"][0]["text"]
    print(f"behavior cases: {len(behavior)} (need >=10)")
    print(f"request cases : {len(requests_fixture)} (need >=8)")
    print(f"missing-dump captured: {leak}")
    print(f"isError captured     : {err}")
    print(
        f"browse projection contract: canned tree {tree_bytes} B -> wire "
        f"{len(browse_text.encode('utf-8'))} B (names only, no raw tree)"
    )
    roots = [type(json.loads(t)).__name__ for t in texts if not any(
        m in t for m in ("Error calling tool", "[type=missing")
    )]
    assert set(roots) <= {"dict", "list"}, f"unexpected wire roots: {roots}"
    print("no live str-return path (every success wire is dict/list compact JSON)")
    # cache contract: case 9 (get_guide detail=full) reused the cached
    # /guides/1220 payload — the flat recorder must show 9 requests for 10
    # network-eligible calls.
    full_reqs = [x for x in requests_fixture
                 if x["tool"] == "get_guide" and x["arguments"].get("detail") == "full"]
    assert not full_reqs, "detail=full re-fetched: cache contract broken"
    print("cache contract: get_guide(detail=full) served from cache, 0 wire requests")
    assert len(behavior) >= 10 and len(requests_fixture) >= 8 and leak and err
    print(f"wrote {out_b} and {out_r}")


if __name__ == "__main__":
    main()
