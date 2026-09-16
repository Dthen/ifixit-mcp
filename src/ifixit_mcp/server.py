"""iFixit MCP server — repair guides, device info, repairability scores.

Read-only, anonymous access to the iFixit API 2.0: keyword search, repair
guides (summary or full detail), the category tree, device wiki pages,
maintenance schedules, media CDN URLs, and contributor profiles.

Protocol: 2026-07-28 stateless era server — newline-delimited JSON-RPC 2.0
over stdio, stdlib only (REFERENCE.md §1–§7; no framework, no deps). Exit
only on stdin EOF; SIGTERM is not trapped.

Attribution: Data from iFixit (CC BY-NC-SA). Non-commercial use only.
"""

from __future__ import annotations

import json
import sys
import urllib.error
from typing import Any, NamedTuple, TypeVar

if hasattr(sys.stdin, "reconfigure"):            # binary/undecodable bytes must not kill the loop
    sys.stdin.reconfigure(errors="replace")      # invalid UTF-8 → U+FFFD → lands in the json.loads except

from ifixit_mcp import __version__
from ifixit_mcp.client import (
    GUIDES_MAX_LIMIT,
    IfixitClient,
    _brief,
    _validate_positive_int,
)

# ---------------------------------------------------------------------------
# Era protocol constants (REFERENCE §1/§2; only the values are repo-specific)
# ---------------------------------------------------------------------------

ERA_VERSION = "2026-07-28"
SERVER_INFO = {"name": "ifixit", "version": __version__}  # name = legacy server identity; version = package version
ERA_RESULT_FIELDS = {"resultType": "complete", "ttlMs": 0, "cacheScope": "private"}
RESULT_META = {"io.modelcontextprotocol/serverInfo": SERVER_INFO}  # spec-RECOMMENDED stamp, optional


def era_result(payload):
    """A result carrying the era-strict fields D3 mandates on every response."""
    out = dict(payload)
    out.update(ERA_RESULT_FIELDS)
    out["_meta"] = RESULT_META
    return out


# The client is created lazily on first tool call (importing the module must
# not open sockets or register heavyweight resources). No interpreter-exit
# close handler: REFERENCE §7 exits only on stdin EOF and the OS reclaims
# sockets with the process.
_client: IfixitClient | None = None


def get_client() -> IfixitClient:
    """Return the shared IfixitClient, creating it on first use."""
    global _client
    if _client is None:
        _client = IfixitClient()
    return _client

# ---------------------------------------------------------------------------
# Compact projections
# ---------------------------------------------------------------------------


def _coerce_string(value: Any) -> str:
    """Coerce a tool-layer string argument to its string form.

    QA Round 5 (R5-3) / Round 6 (F1, F3): the legacy schema framework
    validated JSON arguments BEFORE the tool body ran and did NOT coerce
    numbers to strings (``str`` annotations rejected ints/floats with a
    raw validation dump) while lax ``int`` annotations turned JSON
    ``true`` into ``1`` — so {"guideid": true} used to silently fetch
    real guide 1. This validator performs the coercion explicitly and
    totalizes the field:

    - None -> "" (the omission sentinel). Required params then fail the
      client's non-empty check with the clean family message before any
      network IO; optional params treat "" as omitted. JSON null must
      NEVER become the literal string "None" (QA Round 7, F2) — that used
      to make search_guides({"query": null}) run a real search for the
      word "None".
    - bool -> "True"/"False" (the client validator rejects it with the
      clean family message)
    - int -> "1220" (accepted, as before)
    - float -> "1.5" (rejected by the client validator, as before)
    - str -> stripped of leading/trailing whitespace (QA Round 9, R9-3:
      whitespace-padded values must never reach the client — the API
      silently ignores them, and a future API change could silently
      change behavior; valid values never contain edge whitespace)
    - anything else (list/dict) -> repr, which the client validator
      rejects with the clean family message instead of a raw validation
      dump leaking to the LLM (R5-4, F3).
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value.strip()
    return repr(value)


# QA Round 11 (F11-4): _empty_to_none/_empty_to_default used to declare
# -> str / -> str | None while passing non-string values (direct calls
# like limit=5) through untouched — the annotations lied. A TypeVar keeps
# the annotation honest: T is inferred from the argument, and the return
# is T | None (resp. T | str) because the value either passes through
# unchanged or becomes the string default/None.
T = TypeVar("T")


def _empty_to_none(value: T) -> T | None:
    """Map the optional-param omission sentinel to None; strip whitespace.

    QA Round 7 (F2/F4): optional params are exactly-str annotated with ""
    as the default; JSON null and "" both arrive as "". Converting back
    to None here restores the client's native "param omitted" contract.

    QA Round 9 (R9-3): a whitespace-only value is the same as omitted —
    the iFixit API silently ignores whitespace-only langid/guideDevice
    params, and a future API change could silently switch languages or
    devices. Non-empty values are stripped before reaching the client, so
    lang=" de " sends langid=de. Non-string values (direct calls, e.g.
    max_steps=3) pass through untouched.
    """
    if value is None:
        return None
    if isinstance(value, str):
        stripped = value.strip()
        if stripped == "":
            return None
        return stripped
    return value


def _empty_to_default(value: T, default: str) -> T | str:
    """Map the optional-with-default omission sentinel to the declared default.

    QA Round 10 (R10-1): detail/media_type/doctypes/limit are optional
    params WITH defaults, so JSON null / whitespace-only means "omitted"
    — fall back to the declared default ("summary", "images", "guide",
    "20") BEFORE validation instead of hard-erroring (get_guide{detail:
    null} used to raise "detail must be 'summary' or 'full'", and
    get_user{limit: null, include_guides: true} used to raise "limit
    must be a positive integer, got ''"). This mirrors _empty_to_none's
    omission semantics for the optional params without defaults
    (lang/device/max_steps/path -> None). Non-empty values are stripped
    before reaching the client (already stripped by _coerce_string on
    the wire path; direct calls need it here too). Non-string values
    (direct calls, e.g. limit=5) pass through untouched.
    """
    if value is None:
        return default
    if isinstance(value, str):
        stripped = value.strip()
        if stripped == "":
            return default
        return stripped
    return value


def _parse_include_guides(value: Any) -> bool:
    """Parse the include_guides tool param into a bool.

    QA Round 7 (F1): include_guides was the one bare-bool param, so JSON
    2 leaked a raw bool_parsing validation dump (with a doc-site link)
    through the real server. It is string-typed like every other param; accepted
    spellings are true/false/1/0 (case-insensitive; JSON booleans and
    numbers arrive here as "True"/"1"/... via _coerce_string). Anything
    else raises the clean family ValueError. "" (JSON null or omitted)
    and None (direct calls) mean False.
    """
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if not isinstance(value, str):
        value = repr(value)
    normalized = value.strip().lower()
    if normalized in ("true", "1"):
        return True
    if normalized in ("false", "0", ""):
        return False
    raise ValueError(f"include_guides must be a boolean, got {_brief(value)}")


# T09: the legacy schema framework validated/coerced every argument BEFORE
# the tool body ran (its string-type annotation aliases + a library
# before-validator hook — both gone; no validation library runs in this
# process). The replacement is the PARAM_SPECS table + validate_args below,
# run by handle_call before invoking a handler. Parameter annotations on the
# handlers are therefore plain str; optional params keep the "" omitted
# sentinel. Direct-call tests (test_tools, ported in T23) call the handler
# functions with already-coerced args and ride on those defaults.


def _project_search_result(item: Any) -> Any:
    """Project a guide-type search result to its compact shape.

    Guide results (discriminator ``dataType == "guide"``) are reduced to
    {guideid, title, url, type, difficulty, summary} with ``summary``
    truncated to 200 characters; absent optional keys are omitted. All
    other result types (wiki, question, product, page) pass through
    unchanged — the API's own objects are already small.
    """
    if not isinstance(item, dict) or item.get("dataType") != "guide":
        return item
    compact: dict[str, Any] = {}
    for key in ("guideid", "title", "url", "type", "difficulty"):
        value = item.get(key)
        if value is not None:
            compact[key] = value
    summary = item.get("summary")
    if isinstance(summary, str) and summary:
        compact["summary"] = summary[:200]
    return compact


def _project_guide_item(item: Any) -> dict[str, Any]:
    """Project a guide entry to {guideid, title, url, difficulty, ...}.

    Reduces each guide entry to {guideid, title, url, difficulty,
    time_required_max, image_thumbnail}; optional keys are omitted when
    absent or null — never fabricated.
    """
    compact: dict[str, Any] = {}
    for key in ("guideid", "title", "url", "difficulty", "time_required_max"):
        value = item.get(key) if isinstance(item, dict) else None
        if value is not None:
            compact[key] = value
    if isinstance(item, dict):
        thumbnail = item.get("image_thumbnail")
        if thumbnail is None:
            image = item.get("image")
            if isinstance(image, dict):
                thumbnail = image.get("thumbnail")
        if thumbnail is not None:
            compact["image_thumbnail"] = thumbnail
    return compact


def _project_user_guide(item: Any) -> dict[str, Any]:
    """Project a user's guide entry to {guideid, title, url} only.

    The caller (get_user) filters out non-dict entries before calling —
    a malformed /users/{id}/guides item is SKIPPED, never fabricated
    into {} (QA Round 12, F12-4).
    """
    compact: dict[str, Any] = {}
    for key in ("guideid", "title", "url"):
        value = item.get(key) if isinstance(item, dict) else None
        if value is not None:
            compact[key] = value
    return compact


# ---------------------------------------------------------------------------
# Tools (8 sync handlers — T08 de-async: no awaits, no cancellation branches,
# raises kept). Every handler wraps client failures into the clean
# "<prefix> failed: <msg>" ValueError family (§5/R3 message strings). The
# catch tuple is IDENTICAL across all 8 handlers: the legacy code families
# (ValueError/KeyError/TypeError/AttributeError/RecursionError) plus the
# urllib transport families. TimeoutError is NOT a URLError subclass on
# py3.11 (socket.timeout is TimeoutError), so all three
# (URLError, OSError, TimeoutError) are listed per REFERENCE §5's
# client-port note — OSError formally subsumes the other two, but the
# explicit listing is the §5 guidance and the R1 timeout-parity pin.
# The legacy transport client's InvalidURL role is dead here: long-URL
# rejects now come from _validate_string_length's ValueError families, never
# an exception escaping outside this tuple.
# ---------------------------------------------------------------------------


def search_guides(
    query: str,
    device: str = "",
    doctypes: str = "guide",
    lang: str = "",
) -> dict:
    """Search iFixit's catalog for repair guides (and other content types).

    Returns up to 10 results as {"query": ..., "results": [...]}. Guide
    results are compacted to {guideid, title, url, type, difficulty,
    summary} with summary truncated to 200 characters; other result types
    (wiki, question, product) pass through as returned by the API. Use the
    device parameter to scope results to a specific device (e.g.
    "iPhone 13"). Search results are volatile and never cached.

    Args:
        query: Free-text search query (e.g. "battery replacement").
        device: Restrict results to a single device by name (maps to the
            API's guideDevice parameter).
        doctypes: Comma-separated result types: guide, item, topic,
            device, category, question, post, or all (default "guide").
        lang: Optional language code (e.g. "de") for localized results
            (maps to the API's langid parameter).

    Note: Data from iFixit (CC BY-NC-SA). Non-commercial use only.
    """
    try:
        client = get_client()
        data = client.search(
            query,
            doctypes=_empty_to_default(doctypes, "guide"),
            device=_empty_to_none(device),
            lang=_empty_to_none(lang),
        )
        results = [_project_search_result(item) for item in data.get("results", [])]
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        urllib.error.URLError,
        OSError,
        TimeoutError,
    ) as e:
        # QA Round 6 (F4): errors RAISE so MCP clients get proper
        # isError: true results instead of isError: false strings.
        raise ValueError(f"Search failed: {e}") from e
    return {"query": data.get("query", query), "results": results}


def get_guide(
    guideid: str,
    detail: str = "summary",
    max_steps: str = "",
    lang: str = "",
) -> dict:
    """Fetch a repair guide by id.

    With detail="summary" (default) returns the guide's metadata, parts
    and tools lists, and step titles only — a compact overview (steps with
    empty titles fall back to the first line's text). With detail="full"
    returns everything (steps with rendered text converted to plain text).
    max_steps truncates the steps list; note it only applies when
    detail="full" — in summary mode the client ignores it, so the
    combination is accepted but has no effect.

    WARNING: detail="full" guides can exceed 250KB of text — prefer
    detail="summary" or set max_steps for large guides.

    Args:
        guideid: The guide id (e.g. 1220 or "1220").
        detail: One of "summary" (default) or "full".
        max_steps: Maximum number of steps to include when detail="full"
            (e.g. 10 or "10").
        lang: Optional language code (e.g. "de") for a localized guide
            (maps to the API's langid parameter).

    Note: Data from iFixit (CC BY-NC-SA). Non-commercial use only.
    """
    try:
        client = get_client()
        return client.get_guide(
            guideid,
            detail=_empty_to_default(detail, "summary"),
            lang=_empty_to_none(lang),
            max_steps=_empty_to_none(max_steps),
        )
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        urllib.error.URLError,
        OSError,
        TimeoutError,
    ) as e:
        raise ValueError(f"Guide lookup failed: {e}") from e


def browse_categories(path: str = "") -> list | dict:
    """Browse iFixit's device category tree.

    With no path, returns the ~16 top-level category names (e.g. Mac,
    Phone, Game Console). With a path ("Mac" or "Mac/Mac Laptop"),
    navigates the nested tree and returns that subtree's child category
    names. A leaf or empty subtree yields an empty list. Only category
    names are returned — the raw tree is ~1.5MB and never leaves the
    client.

    Args:
        path: Optional slash-separated category path to descend into
            (e.g. "Mac" or "Mac/Mac Laptop"); an empty string means the
            top level.

    Note: Data from iFixit (CC BY-NC-SA). Non-commercial use only.
    """
    try:
        client = get_client()
        return client.get_categories(_empty_to_none(path))
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        urllib.error.URLError,
        OSError,
        TimeoutError,
    ) as e:
        raise ValueError(f"Category lookup failed: {e}") from e


def get_device(title: str) -> dict:
    """Get a compact overview of a device wiki page.

    Returns {title, display_title, repairability_score (when iFixit has
    published one), summary (first 500 chars), featured_guides
    (title/guideid/url only), children (names only), parts_count,
    tools_count, ancestors (breadcrumb names)}. The raw wiki page can be
    ~238KB; this projection keeps the response small for context budgets.

    Args:
        title: The device title (e.g. "iPhone").

    Note: Data from iFixit (CC BY-NC-SA). Non-commercial use only.
    """
    try:
        client = get_client()
        return client.get_device(title)
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        urllib.error.URLError,
        OSError,
        TimeoutError,
    ) as e:
        raise ValueError(f"Device lookup failed: {e}") from e


def list_device_guides(title: str) -> list[dict]:
    """List the repair guides available for a device.

    Returns the device's guides (and featured guides) as a compact list —
    each entry is projected to {guideid, title, url, difficulty,
    time_required_max, image_thumbnail}, with optional fields omitted when
    the API did not provide them.

    Args:
        title: The device title (e.g. "iPhone").

    Note: Data from iFixit (CC BY-NC-SA). Non-commercial use only.
    """
    try:
        client = get_client()
        guides = client.list_device_guides(title)
        return [_project_guide_item(item) for item in guides]
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        urllib.error.URLError,
        OSError,
        TimeoutError,
    ) as e:
        raise ValueError(f"Guide listing failed: {e}") from e


def get_maintenance_schedule(title: str) -> dict:
    """Get a device's maintenance schedule.

    Returns {"schedules": [...]} where each schedule describes a
    maintenance task and its trigger (e.g. battery_health_percent). When
    the device inherits its schedule from a parent device, the dict also
    carries "inherited_from" (the parent's name). A device with no
    maintenance schedule yields {"schedules": []} — that is the API's
    normal "no schedule" signal (HTTP 200), not an error.

    Args:
        title: The device title (e.g. "iPhone").

    Note: Data from iFixit (CC BY-NC-SA). Non-commercial use only.
    """
    try:
        client = get_client()
        return client.get_maintenance_schedule(title)
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        urllib.error.URLError,
        OSError,
        TimeoutError,
    ) as e:
        raise ValueError(f"Maintenance schedule lookup failed: {e}") from e


def get_media(
    media_id: str,
    media_type: str = "images",
) -> dict:
    """Resolve a media object's CDN URLs by id.

    Returns the API's image/media object with CDN size URLs (mini,
    thumbnail, standard, original, ...); ungenerated sizes are absent.
    Media access is permission-checked: assets not referenced by content
    you can view return an error.

    Args:
        media_id: The media id (e.g. 14056 or "14056").
        media_type: One of "images" (default), "videos", or "documents".

    Note: Data from iFixit (CC BY-NC-SA). Non-commercial use only.
    """
    try:
        client = get_client()
        return client.get_media(
            media_id, media_type=_empty_to_default(media_type, "images")
        )
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        urllib.error.URLError,
        OSError,
        TimeoutError,
    ) as e:
        raise ValueError(f"Media lookup failed: {e}") from e


def get_user(
    user_id: str,
    include_guides: str = "false",
    limit: str = "20",
) -> dict:
    """Fetch an iFixit contributor profile.

    Returns the user's profile dict (username, reputation, join_date,
    badge_counts, ...). With include_guides=True, merges the profile with
    the user's guide list into {"user": ..., "guides": [...]} where each
    guide is projected to {guideid, title, url}.

    include_guides is all-or-nothing: if either the profile fetch or the
    guide-list fetch fails (ValueError, network error, or malformed
    response), the whole call raises a single clean error — partial data
    is never returned.

    Args:
        user_id: The user id (e.g. 1 or "1").
        include_guides: When True, also fetch and include the user's
            guides (projected to guideid/title/url). Accepts true/false
            (also as JSON booleans) or 1/0; any other value is rejected
            with a clean error.
        limit: Maximum number of guides to include when
            include_guides=True (1-200, default 20; e.g. 5 or "5"). The
            API clamps at 200. Validated unconditionally — junk is
            rejected even when include_guides=False leaves it unused
            (QA Round 12, F12-7).

    Note: Data from iFixit (CC BY-NC-SA). Non-commercial use only.
    """
    try:
        client = get_client()
        # Parse (and reject junk) BEFORE any network IO: a bad
        # include_guides must never trigger a profile fetch.
        want_guides = _parse_include_guides(include_guides)
        # QA Round 12 (F12-7): validate limit unconditionally — junk must
        # be rejected even when include_guides=false leaves the value
        # unused (get_guide validates max_steps even in summary mode).
        # The checks mirror client.list_user_guides exactly, so the
        # include_guides=true path errors identically; the client
        # re-validates harmlessly when the value is used.
        limit_value = _empty_to_default(limit, "20")
        parsed_limit = _validate_positive_int("limit", limit_value)
        if parsed_limit > GUIDES_MAX_LIMIT:
            raise ValueError("limit must be an integer between 1 and 200")
        user = client.get_user(user_id)
        if not want_guides:
            return user
        guides = client.list_user_guides(user_id, limit=limit_value)
        return {
            "user": user,
            # QA Round 12 (F12-4): skip malformed (non-dict) entries
            # rather than projecting them into fabricated {} dicts —
            # list_device_guides' defensive posture.
            "guides": [
                _project_user_guide(item)
                for item in guides
                if isinstance(item, dict)
            ],
        }
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        urllib.error.URLError,
        OSError,
        TimeoutError,
    ) as e:
        raise ValueError(f"User lookup failed: {e}") from e

# ---------------------------------------------------------------------------
# tools/list surface — D4 byte-frozen projection of golden/ifixit.tools.json
# stripped of outputSchema (D3 trap) AND of _meta; registration order.
# GENERATED by T07 code-gen (json.dumps per tool, ensure_ascii=False) —
# do not hand-edit; tests/test_golden_frozen.py + era #6 pin the bytes.
# ---------------------------------------------------------------------------

TOOLS = [
    {'name': 'search_guides', 'description': 'Search iFixit\'s catalog for repair guides (and other content types).\n\nReturns up to 10 results as {"query": ..., "results": [...]}. Guide\nresults are compacted to {guideid, title, url, type, difficulty,\nsummary} with summary truncated to 200 characters; other result types\n(wiki, question, product) pass through as returned by the API. Use the\ndevice parameter to scope results to a specific device (e.g.\n"iPhone 13"). Search results are volatile and never cached.', 'inputSchema': {'additionalProperties': False, 'properties': {'query': {'type': 'string', 'description': 'Free-text search query (e.g. "battery replacement").'}, 'device': {'default': '', 'type': 'string', 'description': "Restrict results to a single device by name (maps to the\nAPI's guideDevice parameter)."}, 'doctypes': {'default': 'guide', 'type': 'string', 'description': 'Comma-separated result types: guide, item, topic,\ndevice, category, question, post, or all (default "guide").'}, 'lang': {'default': '', 'type': 'string', 'description': 'Optional language code (e.g. "de") for localized results\n(maps to the API\'s langid parameter).'}}, 'required': ['query'], 'type': 'object'}},
    {'name': 'get_guide', 'description': 'Fetch a repair guide by id.\n\nWith detail="summary" (default) returns the guide\'s metadata, parts\nand tools lists, and step titles only — a compact overview (steps with\nempty titles fall back to the first line\'s text). With detail="full"\nreturns everything (steps with rendered text converted to plain text).\nmax_steps truncates the steps list; note it only applies when\ndetail="full" — in summary mode the client ignores it, so the\ncombination is accepted but has no effect.\n\nWARNING: detail="full" guides can exceed 250KB of text — prefer\ndetail="summary" or set max_steps for large guides.', 'inputSchema': {'additionalProperties': False, 'properties': {'guideid': {'type': 'string', 'description': 'The guide id (e.g. 1220 or "1220").'}, 'detail': {'default': 'summary', 'type': 'string', 'description': 'One of "summary" (default) or "full".'}, 'max_steps': {'default': '', 'type': 'string', 'description': 'Maximum number of steps to include when detail="full"\n(e.g. 10 or "10").'}, 'lang': {'default': '', 'type': 'string', 'description': 'Optional language code (e.g. "de") for a localized guide\n(maps to the API\'s langid parameter).'}}, 'required': ['guideid'], 'type': 'object'}},
    {'name': 'browse_categories', 'description': 'Browse iFixit\'s device category tree.\n\nWith no path, returns the ~16 top-level category names (e.g. Mac,\nPhone, Game Console). With a path ("Mac" or "Mac/Mac Laptop"),\nnavigates the nested tree and returns that subtree\'s child category\nnames. A leaf or empty subtree yields an empty list. Only category\nnames are returned — the raw tree is ~1.5MB and never leaves the\nclient.', 'inputSchema': {'additionalProperties': False, 'properties': {'path': {'default': '', 'type': 'string', 'description': 'Optional slash-separated category path to descend into\n(e.g. "Mac" or "Mac/Mac Laptop"); an empty string means the\ntop level.'}}, 'type': 'object'}},
    {'name': 'get_device', 'description': 'Get a compact overview of a device wiki page.\n\nReturns {title, display_title, repairability_score (when iFixit has\npublished one), summary (first 500 chars), featured_guides\n(title/guideid/url only), children (names only), parts_count,\ntools_count, ancestors (breadcrumb names)}. The raw wiki page can be\n~238KB; this projection keeps the response small for context budgets.', 'inputSchema': {'additionalProperties': False, 'properties': {'title': {'type': 'string', 'description': 'The device title (e.g. "iPhone").'}}, 'required': ['title'], 'type': 'object'}},
    {'name': 'list_device_guides', 'description': "List the repair guides available for a device.\n\nReturns the device's guides (and featured guides) as a compact list —\neach entry is projected to {guideid, title, url, difficulty,\ntime_required_max, image_thumbnail}, with optional fields omitted when\nthe API did not provide them.", 'inputSchema': {'additionalProperties': False, 'properties': {'title': {'type': 'string', 'description': 'The device title (e.g. "iPhone").'}}, 'required': ['title'], 'type': 'object'}},
    {'name': 'get_maintenance_schedule', 'description': 'Get a device\'s maintenance schedule.\n\nReturns {"schedules": [...]} where each schedule describes a\nmaintenance task and its trigger (e.g. battery_health_percent). When\nthe device inherits its schedule from a parent device, the dict also\ncarries "inherited_from" (the parent\'s name). A device with no\nmaintenance schedule yields {"schedules": []} — that is the API\'s\nnormal "no schedule" signal (HTTP 200), not an error.', 'inputSchema': {'additionalProperties': False, 'properties': {'title': {'type': 'string', 'description': 'The device title (e.g. "iPhone").'}}, 'required': ['title'], 'type': 'object'}},
    {'name': 'get_media', 'description': "Resolve a media object's CDN URLs by id.\n\nReturns the API's image/media object with CDN size URLs (mini,\nthumbnail, standard, original, ...); ungenerated sizes are absent.\nMedia access is permission-checked: assets not referenced by content\nyou can view return an error.", 'inputSchema': {'additionalProperties': False, 'properties': {'media_id': {'type': 'string', 'description': 'The media id (e.g. 14056 or "14056").'}, 'media_type': {'default': 'images', 'type': 'string', 'description': 'One of "images" (default), "videos", or "documents".'}}, 'required': ['media_id'], 'type': 'object'}},
    {'name': 'get_user', 'description': 'Fetch an iFixit contributor profile.\n\nReturns the user\'s profile dict (username, reputation, join_date,\nbadge_counts, ...). With include_guides=True, merges the profile with\nthe user\'s guide list into {"user": ..., "guides": [...]} where each\nguide is projected to {guideid, title, url}.\n\ninclude_guides is all-or-nothing: if either the profile fetch or the\nguide-list fetch fails (ValueError, network error, or malformed\nresponse), the whole call raises a single clean error — partial data\nis never returned.', 'inputSchema': {'additionalProperties': False, 'properties': {'user_id': {'type': 'string', 'description': 'The user id (e.g. 1 or "1").'}, 'include_guides': {'default': 'false', 'type': 'string', 'description': "When True, also fetch and include the user's\nguides (projected to guideid/title/url). Accepts true/false\n(also as JSON booleans) or 1/0; any other value is rejected\nwith a clean error."}, 'limit': {'default': '20', 'type': 'string', 'description': 'Maximum number of guides to include when\ninclude_guides=True (1-200, default 20; e.g. 5 or "5"). The\nAPI clamps at 200. Validated unconditionally — junk is\nrejected even when include_guides=False leaves it unused\n(QA Round 12, F12-7).'}}, 'required': ['user_id'], 'type': 'object'}},
]

# ---------------------------------------------------------------------------
# Dispatch-time argument validation (T09) — replaces the legacy schema
# framework's pre-body validation hook. Pure data + one loop, no per-tool
# branches. PARAM_SPECS mirrors golden/ifixit.tools.json inputSchema
# properties/default/required exactly (tests assert the match; T25 keeps the
# pin). `kind` is declarative metadata (all 8 golden schemas declare every
# param type "string"): "bool-str" marks the one param parsed to a real bool,
# "int-str" marks params the CLIENT validates as positive integers — the
# numeric checks stay client-owned, so validation is never duplicated.
# ---------------------------------------------------------------------------


class Param(NamedTuple):
    """One declared tool parameter: schema name, presence rule, omission
    default ("" sentinel = maps to None; literal = maps to the declared
    default), and the coercion kind."""

    name: str
    required: bool
    default: str
    kind: str  # "str" | "bool-str" | "int-str"


PARAM_SPECS: dict[str, list[Param]] = {
    "search_guides": [
        Param("query", True, "", "str"),
        Param("device", False, "", "str"),
        Param("doctypes", False, "guide", "str"),
        Param("lang", False, "", "str"),
    ],
    "get_guide": [
        Param("guideid", True, "", "int-str"),
        Param("detail", False, "summary", "str"),
        Param("max_steps", False, "", "int-str"),
        Param("lang", False, "", "str"),
    ],
    "browse_categories": [
        Param("path", False, "", "str"),
    ],
    "get_device": [
        Param("title", True, "", "str"),
    ],
    "list_device_guides": [
        Param("title", True, "", "str"),
    ],
    "get_maintenance_schedule": [
        Param("title", True, "", "str"),
    ],
    "get_media": [
        Param("media_id", True, "", "int-str"),
        Param("media_type", False, "images", "str"),
    ],
    "get_user": [
        Param("user_id", True, "", "int-str"),
        Param("include_guides", False, "false", "bool-str"),
        Param("limit", False, "20", "int-str"),
    ],
}


def validate_args(tool: str, arguments: dict) -> dict:
    """Coerce and validate one tool's wire arguments (the legacy
    pre-body validation chain, now hand-written at dispatch).

    Unknown keys are rejected with a clean error (the legacy framework's
    `additionalProperties: false` rejected them with a validation dump —
    documented behavior change, MIGRATION-NOTES behavior log). Every declared
    param is run through _coerce_string verbatim, then its omission mapping:
    optional ""-sentinel params → _empty_to_none, optional literal-default
    params → _empty_to_default, the one bool param → _parse_include_guides.
    Required params are NOT emptified: an absent/null required param arrives
    at the handler as "" so the tool's own non-empty/positive validation
    raises the clean "<prefix> failed: ..." family message (which the handler
    wraps) instead of any library dump. Raises ValueError (caught by
    handle_call → {"error": ...}, §5 — never a crash).
    """
    specs = PARAM_SPECS[tool]
    known = {spec.name for spec in specs}
    extra = sorted(key for key in arguments if key not in known)
    if extra:
        raise ValueError(f"{tool}: unexpected parameter(s): {', '.join(extra)}")
    kwargs: dict[str, Any] = {}
    for spec in specs:
        value = _coerce_string(arguments.get(spec.name))
        if spec.kind == "bool-str":
            # "" (absent or JSON null) lands on the declared default first,
            # then the strict parse — a junk value raises the clean family
            # ValueError here, before any network IO.
            value = _parse_include_guides(_empty_to_default(value, spec.default))
        elif not spec.required:
            value = (
                _empty_to_none(value)
                if spec.default == ""
                else _empty_to_default(value, spec.default)
            )
        kwargs[spec.name] = value
    return kwargs


# ---------------------------------------------------------------------------
# Era loop — REFERENCE §1/§2/§3/§4/§6/§7, copied not re-derived.
# ---------------------------------------------------------------------------


def handle_call(name: str, args):
    """Dispatch a tools/call to its handler and normalize the outcome (§5).

    T09 wiring: every wire argument is validated against the tool's
    PARAM_SPECS row BEFORE the handler is invoked — _coerce_string plus the
    param's legacy post-coercion step (the chain the deleted annotation
    hook + handler-body coercers used to form). The legacy schema framework
    rejected unknown keys with a validation dump; validate_args returns the
    clean {"error": ...} equivalent instead, and a missing required param
    coerces to the omission sentinel so the tool's own non-empty/positive
    validation raises the clean family message — no library dump can ever
    surface again (no validation library in the process).

    Success: the handler's dict/list is returned unchanged (the loop
    encodes it). Tool errors: the handler raises ValueError("<prefix>
    failed: <msg>") — §5 keeps tool-level errors as RESULTS, so the raise
    is caught HERE and becomes {"error": msg} (+isError in the loop).
    Unknown tool: {"error": f"Unknown tool: {name}"} (§5, never a crash).
    """
    handler = _TOOL_DISPATCH.get(name)
    if handler is None:
        return {"error": f"Unknown tool: {name}"}
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return {"error": "arguments must be an object"}
    try:
        return handler(**validate_args(name, args))
    except (ValueError, TypeError) as e:
        # ValueError: validate_args' bool-parse family (include_guides) and
        # the handler's friendly "<prefix> failed: <msg>" wrapping.
        # TypeError: defense-in-depth for bad-argument binding (§5:
        # handle_call must itself catch bad-argument errors, never crash);
        # validate_args makes kwargs signature-exact, so this arm should be
        # unreachable.
        return {"error": str(e)}


# Registration order = TOOLS order = golden order (§4 byte-frozen surface).
_TOOL_DISPATCH = {
    tool["name"]: globals()[tool["name"]] for tool in TOOLS
}


def send(resp):
    sys.stdout.write(json.dumps(resp) + "\n")   # exactly one object per line
    sys.stdout.flush()                          # a buffered reply = a client timeout


def main():
    for line in sys.stdin:                      # EOF on stdin ends the loop (§7)
        line = line.strip()
        if not line: continue
        try: req = json.loads(line)
        except Exception: continue              # garbage lines: skip, NEVER die (§7)
        if not isinstance(req, dict): continue  # valid JSON, not an object ("5", null, [1,2]): skip, NEVER die (§7)
        rid = req.get("id")                     # str or int; absent ⇒ notification
        method = req.get("method")              # null/42/etc must not crash .startswith below
        if not isinstance(method, str): method = ""   # route as unknown-method
        if method == "server/discover":         # §2 (the one era entry point; no params needed)
            send({"jsonrpc":"2.0","id":rid,"result":era_result({
                "supportedVersions":[ERA_VERSION],
                "capabilities":{"tools":{}}})})
        elif method == "tools/list":            # §4
            send({"jsonrpc":"2.0","id":rid,"result":era_result({"tools":TOOLS})})
        elif method == "tools/call":            # §5
            params = req.get("params")
            if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                send({"jsonrpc":"2.0","id":rid,"error":{"code":-32602,
                    "message":"missing required param: params (with string 'name')"}})
                continue
            try:
                result = handle_call(params["name"], params.get("arguments", {}))
                is_err = isinstance(result, dict) and ("error" in result or "transport_error" in result)
                # D4 override of §5's snippet: the legacy framework serialized tool text
                # COMPACT + non-ASCII-preserving (golden/legacy-behavior.json pins the bytes);
                # indent=2 would fail every dict-tool byte-compare. Pattern decision rule per
                # §5 — derived encoding, not tagged drift.
                payload: dict = {"content": [{"type": "text", "text": json.dumps(
                    result, separators=(",", ":"), ensure_ascii=False)}]}
                if is_err:
                    payload["isError"] = True
                send({"jsonrpc":"2.0","id":rid,"result":era_result(payload)})
            except Exception as e:                       # dispatch-level only (shouldn't happen)
                send({"jsonrpc":"2.0","id":rid,"error":{"code":-32603,"message":str(e)}})
        elif method.startswith("notifications/"): pass    # §6
        elif method == "ping":                  # §6
            send({"jsonrpc":"2.0","id":rid,"result":{}})
        else:
            # §3 catch-all: includes legacy `initialize` (D2) and every
            # other unknown method, per JSON-RPC.
            # Never hang, never close — the fallback discover arrives on the
            # SAME pipes.
            if rid is None and "id" not in req: continue   # no-id = notification: never respond
            send({"jsonrpc":"2.0","id":rid,"error":{"code":-32601,"message":f"Method not found: {method}"}})


if __name__ == "__main__":
    main()
