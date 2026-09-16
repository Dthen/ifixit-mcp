"""Tests for MCP tool functions in the server module."""

from __future__ import annotations

import urllib.error
import pytest

import ifixit_mcp.server as server_module
from conftest import make_mock_client, json_response


# ---------------------------------------------------------------------------
# search_guides
# ---------------------------------------------------------------------------


class TestSearchGuidesTool:
    def test_returns_compact_guide_results(self, client):
        client.results["search"] = {
            "query": "battery",
            "results": [
                {
                    "dataType": "guide",
                    "guideid": 123,
                    "title": "Battery Replacement",
                    "url": "https://www.ifixit.com/Guide/123",
                    "type": "replacement",
                    "difficulty": "Moderate",
                    "summary": "A" * 300,
                    "revisionid": 99,
                    "image": {"thumbnail": "t.jpg"},
                },
                {"dataType": "wiki", "wikiid": 7, "title": "Battery"},
            ],
        }
        result = server_module.search_guides("battery")
        assert isinstance(result, dict)
        results = result["results"]
        assert results[0] == {
            "guideid": 123,
            "title": "Battery Replacement",
            "url": "https://www.ifixit.com/Guide/123",
            "type": "replacement",
            "difficulty": "Moderate",
            "summary": "A" * 200,
        }
        # Non-guide results pass through unchanged.
        assert results[1] == {"dataType": "wiki", "wikiid": 7, "title": "Battery"}

    def test_omits_absent_summary_and_difficulty(self, client):
        client.results["search"] = {
            "query": "battery",
            "results": [
                {"dataType": "guide", "guideid": 1, "title": "T", "url": "u"}
            ],
        }
        result = server_module.search_guides("battery")
        assert result["results"] == [{"guideid": 1, "title": "T", "url": "u"}]

    def test_device_and_doctypes_passed_to_client(self, client):
        client.results["search"] = {"query": "battery", "results": []}
        server_module.search_guides(
            "battery", device="iPhone 13", doctypes="guide,wiki"
        )
        name, args, kwargs = client.calls[-1]
        assert name == "search"
        assert kwargs["device"] == "iPhone 13"
        assert kwargs["doctypes"] == "guide,wiki"

    def test_lang_passed_to_client(self, client):
        client.results["search"] = {"query": "battery", "results": []}
        server_module.search_guides("battery", lang="de")
        name, args, kwargs = client.calls[-1]
        assert name == "search"
        assert kwargs["lang"] == "de"

    def test_lang_defaults_to_none(self, client):
        client.results["search"] = {"query": "battery", "results": []}
        server_module.search_guides("battery")
        name, args, kwargs = client.calls[-1]
        assert kwargs["lang"] is None

    def test_empty_query_raises_error(self, monkeypatch):
        monkeypatch.setattr(
            server_module, "_client", make_mock_client(lambda r: json_response({}))
        )
        with pytest.raises(ValueError, match="Search failed:"):
            server_module.search_guides("")

    def test_http_error_raises_error(self, monkeypatch):
        def handler(request):
            return json_response({"error": "Internal Server Error"}, status_code=500)

        monkeypatch.setattr(server_module, "_client", make_mock_client(handler))
        with pytest.raises(ValueError, match="Search failed:"):
            server_module.search_guides("battery")

    def test_malformed_client_result_raises_error(self, client):
        # If the client ever returned a non-dict, the projection must be
        # caught by the tool's error handling, not escape to the runtime.
        client.results["search"] = [1, 2, 3]
        with pytest.raises(ValueError, match="Search failed:"):
            server_module.search_guides("battery")


# ---------------------------------------------------------------------------
# get_guide
# ---------------------------------------------------------------------------


class TestGetGuideTool:
    def test_returns_summary_by_default(self, client):
        client.results["get_guide"] = {
            "guideid": 1220,
            "title": "Battery Replacement",
            "difficulty": "Moderate",
            "steps": [{"stepid": 1, "title": "Open the phone"}],
        }
        result = server_module.get_guide(1220)
        assert isinstance(result, dict)
        assert result["guideid"] == 1220
        assert result["title"] == "Battery Replacement"

    def test_detail_and_max_steps_passed_to_client(self, client):
        server_module.get_guide(1220, detail="full", max_steps=3)
        name, args, kwargs = client.calls[-1]
        assert name == "get_guide"
        assert kwargs["detail"] == "full"
        assert kwargs["max_steps"] == 3

    def test_lang_passed_to_client(self, client):
        server_module.get_guide(1220, lang="de")
        name, args, kwargs = client.calls[-1]
        assert name == "get_guide"
        assert kwargs["lang"] == "de"

    def test_lang_defaults_to_none(self, client):
        server_module.get_guide(1220)
        name, args, kwargs = client.calls[-1]
        assert kwargs["lang"] is None

    def test_summary_with_max_steps_is_allowed(self, client):
        # max_steps is ignored by the client in summary mode, not rejected.
        result = server_module.get_guide(1220, detail="summary", max_steps=5)
        assert isinstance(result, dict)

    def test_not_found_raises_error(self, client):
        client.errors["get_guide"] = ValueError("Guide not found: 999")
        with pytest.raises(ValueError, match="Guide lookup failed: Guide not found: 999"):
            server_module.get_guide(999)

    def test_http_error_raises_error(self, client):
        client.errors["get_guide"] = urllib.error.URLError("boom")
        with pytest.raises(ValueError, match="Guide lookup failed:"):
            server_module.get_guide(1220)

    def test_invalid_url_raises_family_error(self, client):
        # QA Round 14 (F14-2): InvalidURL is gone post-seam — transport
        # failures now surface as urllib.error.URLError. The family wrapper
        # must still fire.
        client.errors["get_guide"] = urllib.error.URLError(
            "URL component 'query' too long"
        )
        with pytest.raises(ValueError, match="Guide lookup failed:"):
            server_module.get_guide(1220)


# ---------------------------------------------------------------------------
# browse_categories
# ---------------------------------------------------------------------------


class TestBrowseCategoriesTool:
    def test_returns_top_level_list(self, client):
        client.results["get_categories"] = ["Mac", "Phone", "Tablet"]
        result = server_module.browse_categories()
        assert result == ["Mac", "Phone", "Tablet"]

    def test_path_passed_to_client(self, client):
        client.results["get_categories"] = ["iPhone", "iPad"]
        result = server_module.browse_categories("Mac")
        assert result == ["iPhone", "iPad"]
        name, args, kwargs = client.calls[-1]
        assert name == "get_categories"
        assert args == ("Mac",)

    def test_invalid_path_raises_error(self, client):
        client.errors["get_categories"] = ValueError("Category not found: Nope")
        with pytest.raises(ValueError, match="Category lookup failed:"):
            server_module.browse_categories("Nope")

    def test_http_error_raises_error(self, client):
        client.errors["get_categories"] = urllib.error.URLError("boom")
        with pytest.raises(ValueError, match="Category lookup failed:"):
            server_module.browse_categories("Mac")


# ---------------------------------------------------------------------------
# get_device
# ---------------------------------------------------------------------------


class TestGetDeviceTool:
    def test_returns_device_dict(self, client):
        client.results["get_device"] = {
            "title": "iPhone",
            "repairability_score": 7,
            "summary": "A sturdy phone.",
        }
        result = server_module.get_device("iPhone")
        assert isinstance(result, dict)
        assert result["title"] == "iPhone"
        assert result["repairability_score"] == 7

    def test_not_found_raises_error(self, client):
        client.errors["get_device"] = ValueError("Device not found: Nokia 3310")
        with pytest.raises(ValueError, match="Device lookup failed:"):
            server_module.get_device("Nokia 3310")

    def test_http_error_raises_error(self, client):
        client.errors["get_device"] = urllib.error.URLError("boom")
        with pytest.raises(ValueError, match="Device lookup failed:"):
            server_module.get_device("iPhone")


# ---------------------------------------------------------------------------
# list_device_guides
# ---------------------------------------------------------------------------


class TestListDeviceGuidesTool:
    def test_projects_compact_fields(self, client):
        client.results["list_device_guides"] = [
            {
                "guideid": 1,
                "title": "Battery Replacement",
                "url": "https://www.ifixit.com/Guide/1",
                "difficulty": "Easy",
                "time_required_max": 900,
                "image": {"thumbnail": "https://cdn.example/thumb.jpg"},
                "revisionid": 5,
                "flags": ["GUIDE_USER_CONTRIBUTED"],
            }
        ]
        result = server_module.list_device_guides("iPhone")
        assert result == [
            {
                "guideid": 1,
                "title": "Battery Replacement",
                "url": "https://www.ifixit.com/Guide/1",
                "difficulty": "Easy",
                "time_required_max": 900,
                "image_thumbnail": "https://cdn.example/thumb.jpg",
            }
        ]

    def test_omits_absent_optional_keys(self, client):
        client.results["list_device_guides"] = [
            {"guideid": 2, "title": "Screen Swap", "url": "https://www.ifixit.com/Guide/2"}
        ]
        result = server_module.list_device_guides("iPhone")
        assert result == [
            {"guideid": 2, "title": "Screen Swap", "url": "https://www.ifixit.com/Guide/2"}
        ]

    def test_not_found_raises_error(self, client):
        client.errors["list_device_guides"] = ValueError("Device not found: iPhone")
        with pytest.raises(ValueError, match="Guide listing failed:"):
            server_module.list_device_guides("iPhone")

    def test_http_error_raises_error(self, client):
        client.errors["list_device_guides"] = urllib.error.URLError("boom")
        with pytest.raises(ValueError, match="Guide listing failed:"):
            server_module.list_device_guides("iPhone")

    def test_malformed_client_result_raises_error(self, client):
        # A non-iterable client result must be caught by the tool's error
        # handling (projection runs inside the try), not escape to the
        # MCP runtime as an uncaught TypeError.
        client.results["list_device_guides"] = 42
        with pytest.raises(ValueError, match="Guide listing failed:"):
            server_module.list_device_guides("iPhone")


# ---------------------------------------------------------------------------
# get_maintenance_schedule
# ---------------------------------------------------------------------------


class TestGetMaintenanceScheduleTool:
    def test_returns_schedules(self, client):
        client.results["get_maintenance_schedule"] = {
            "schedules": [{"task": "Replace battery", "trigger": "battery_health_percent"}]
        }
        result = server_module.get_maintenance_schedule("iPhone")
        assert isinstance(result, dict)
        assert result["schedules"][0]["task"] == "Replace battery"

    def test_missing_schedule_raises_error(self, client):
        client.errors["get_maintenance_schedule"] = ValueError(
            "No maintenance schedule for: iPhone"
        )
        with pytest.raises(ValueError, match="Maintenance schedule lookup failed:"):
            server_module.get_maintenance_schedule("iPhone")

    def test_http_error_raises_error(self, client):
        client.errors["get_maintenance_schedule"] = urllib.error.URLError("boom")
        with pytest.raises(ValueError, match="Maintenance schedule lookup failed:"):
            server_module.get_maintenance_schedule("iPhone")


# ---------------------------------------------------------------------------
# get_media
# ---------------------------------------------------------------------------


class TestGetMediaTool:
    def test_returns_media_dict(self, client):
        client.results["get_media"] = {
            "image": {"id": 14056, "guid": "abc", "original": "https://cdn.example/o.jpg"}
        }
        result = server_module.get_media(14056)
        assert isinstance(result, dict)
        assert result["image"]["id"] == 14056

    def test_media_type_passed_to_client(self, client):
        server_module.get_media(14056, media_type="videos")
        name, args, kwargs = client.calls[-1]
        assert name == "get_media"
        assert args == (14056,)
        assert kwargs["media_type"] == "videos"

    def test_not_found_raises_error(self, client):
        client.errors["get_media"] = ValueError("Media not found: 999")
        with pytest.raises(ValueError, match="Media lookup failed:"):
            server_module.get_media(999)

    def test_http_error_raises_error(self, client):
        client.errors["get_media"] = urllib.error.URLError("boom")
        with pytest.raises(ValueError, match="Media lookup failed:"):
            server_module.get_media(14056)


# ---------------------------------------------------------------------------
# get_user
# ---------------------------------------------------------------------------


class TestGetUserTool:
    def test_returns_user_dict_by_default(self, client):
        client.results["get_user"] = {
            "userid": 1,
            "username": "kimbo",
            "reputation": 100,
        }
        result = server_module.get_user(1)
        assert isinstance(result, dict)
        assert result["username"] == "kimbo"
        assert "guides" not in result

    def test_include_guides_merges_user_and_projected_guides(self, client):
        client.results["get_user"] = {
            "userid": 1,
            "username": "kimbo",
            "reputation": 100,
        }
        client.results["list_user_guides"] = [
            {
                "guideid": 10,
                "title": "Guide One",
                "url": "https://www.ifixit.com/Guide/10",
                "difficulty": "Easy",
                "image": {"thumbnail": "t.jpg"},
            },
            {"guideid": 11, "title": "Guide Two", "url": "https://www.ifixit.com/Guide/11"},
        ]
        result = server_module.get_user(1, include_guides=True)
        assert result == {
            "user": {"userid": 1, "username": "kimbo", "reputation": 100},
            "guides": [
                {"guideid": 10, "title": "Guide One", "url": "https://www.ifixit.com/Guide/10"},
                {"guideid": 11, "title": "Guide Two", "url": "https://www.ifixit.com/Guide/11"},
            ],
        }

    def test_user_error_raises_error(self, client):
        client.errors["get_user"] = ValueError("User not found: 999")
        with pytest.raises(ValueError, match="User lookup failed:"):
            server_module.get_user(999)

    def test_guides_error_with_include_raises_error(self, client):
        client.errors["list_user_guides"] = ValueError("User not found: 999")
        with pytest.raises(ValueError, match="User lookup failed:"):
            server_module.get_user(999, include_guides=True)

    def test_limit_passed_to_client(self, client):
        server_module.get_user(1, include_guides=True, limit=50)
        name, args, kwargs = client.calls[-1]
        assert name == "list_user_guides"
        assert kwargs["limit"] == 50

    def test_limit_defaults_to_20(self, client):
        # The tool-layer default is the numeric string "20"; the client
        # converts it to the int 20.
        server_module.get_user(1, include_guides=True)
        name, args, kwargs = client.calls[-1]
        assert name == "list_user_guides"
        assert kwargs["limit"] == "20"

    def test_numeric_string_limit_passed_to_client(self, client):
        # QA Round 6 (F1): limit is str-typed at the tool layer; the client
        # converts numeric strings to ints (verified end-to-end in
        # TestStrTypedNonIdParams.test_call_tool_string_limit_limits_guides).
        server_module.get_user(1, include_guides=True, limit="5")
        name, args, kwargs = client.calls[-1]
        assert name == "list_user_guides"
        assert kwargs["limit"] == "5"

    def test_invalid_limit_raises_error(self, client):
        client.errors["list_user_guides"] = ValueError(
            "limit must be an integer between 1 and 200"
        )
        with pytest.raises(ValueError, match="User lookup failed:"):
            server_module.get_user(1, include_guides=True, limit=999)

    def test_guides_http_error_with_include_raises_error(self, client):
        # A transport failure on the guides fetch must produce the same clean
        # all-or-nothing error as a ValueError — never partial data.
        client.errors["list_user_guides"] = urllib.error.URLError("boom")
        with pytest.raises(ValueError, match="User lookup failed:"):
            server_module.get_user(999, include_guides=True)

    def test_malformed_guides_result_raises_error(self, client):
        # A non-iterable guides result must be caught by the tool's error
        # handling (projection runs inside the try), not escape to the
        # MCP runtime as an uncaught TypeError.
        client.results["list_user_guides"] = 42
        with pytest.raises(ValueError, match="User lookup failed:"):
            server_module.get_user(1, include_guides=True)

    def test_non_dict_guide_items_are_skipped(self, client):
        # QA Round 12 (F12-4): malformed /users/{id}/guides entries must
        # be SKIPPED — never projected into fabricated {} dicts — matching
        # list_device_guides' defensive posture (no crash, no fake data).
        client.results["get_user"] = {
            "userid": 1,
            "username": "kimbo",
            "reputation": 100,
        }
        client.results["list_user_guides"] = [
            {
                "guideid": 10,
                "title": "Guide One",
                "url": "https://www.ifixit.com/Guide/10",
            },
            "junk",
            42,
            None,
            {
                "guideid": 11,
                "title": "Guide Two",
                "url": "https://www.ifixit.com/Guide/11",
            },
        ]
        result = server_module.get_user(1, include_guides=True)
        assert result["guides"] == [
            {
                "guideid": 10,
                "title": "Guide One",
                "url": "https://www.ifixit.com/Guide/10",
            },
            {
                "guideid": 11,
                "title": "Guide Two",
                "url": "https://www.ifixit.com/Guide/11",
            },
        ]

    def test_junk_limit_rejected_even_without_guides(self, client):
        # QA Round 12 (F12-7): limit must be validated unconditionally —
        # junk must fail even when include_guides=false leaves the value
        # unused (get_guide validates max_steps the same way). No network
        # call may happen for a junk limit.
        with pytest.raises(
            ValueError,
            match=r"User lookup failed: limit must be a positive integer",
        ):
            server_module.get_user(1, include_guides=False, limit="abc")
        assert client.calls == []

    def test_http_error_raises_error(self, client):
        client.errors["get_user"] = urllib.error.URLError("boom")
        with pytest.raises(ValueError, match="User lookup failed:"):
            server_module.get_user(1)


# ---------------------------------------------------------------------------
# No-stack-trace contract
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "exc",
    [
        ValueError("boom"),
        KeyError("boom"),
        TypeError("boom"),
        AttributeError("boom"),
        RecursionError("boom"),
        urllib.error.URLError("boom"),
        TimeoutError(),
    ],
    ids=[
        "ValueError",
        "KeyError",
        "TypeError",
        "AttributeError",
        "RecursionError",
        "URLError",
        "TimeoutError",
    ],
)
def test_tools_never_leak_tracebacks_for_client_exceptions(client, exc):
    """QA finding: RecursionError (and other weird exceptions) from the
    client layer must never escape a tool as a traceback — every tool
    converts each caught exception type into a clean ValueError whose
    message carries the family prefix and no traceback text. QA Round 14
    (F14-2): httpx.InvalidURL is gone post-seam — transport failures now
    surface as urllib.error.URLError, which must be caught like the rest."""
    calls = [
        ("search", server_module.search_guides, ("battery",), "Search failed:"),
        ("get_guide", server_module.get_guide, (1220,), "Guide lookup failed:"),
        ("get_categories", server_module.browse_categories, ("Mac",), "Category lookup failed:"),
        ("get_device", server_module.get_device, ("iPhone",), "Device lookup failed:"),
        ("list_device_guides", server_module.list_device_guides, ("iPhone",), "Guide listing failed:"),
        ("get_maintenance_schedule", server_module.get_maintenance_schedule, ("iPhone",), "Maintenance schedule lookup failed:"),
        ("get_media", server_module.get_media, (14056,), "Media lookup failed:"),
        ("get_user", server_module.get_user, (1,), "User lookup failed:"),
    ]
    for name, tool, args, prefix in calls:
        client.errors[name] = exc
        with pytest.raises(ValueError) as excinfo:
            tool(*args)
        message = str(excinfo.value)
        assert message.startswith(prefix), f"{name}: {message!r}"
        assert "Traceback" not in message, f"{name} leaked a traceback: {message!r}"
        assert 'File "' not in message, f"{name} leaked a traceback: {message!r}"


def test_call_tool_huge_lang_capped_cleanly(monkeypatch):
    """QA Round 14 (F14-2): get_guide's lang was uncapped — "L"*100001
    used to hit httpx.InvalidURL ("URL component 'query' too long") which
    escaped the except-family with no "Guide lookup failed:" prefix and a
    misleading 'query' name. The client cap must fire first: clean family
    message naming lang, with NO network call."""
    def handler(request):
        raise AssertionError("no network call for a huge lang")

    real_client = make_mock_client(handler)
    monkeypatch.setattr(server_module, "_client", real_client)

    with pytest.raises(ValueError) as excinfo:
        server_module.get_guide(1220, lang="L" * 100_001)
    message = str(excinfo.value)
    assert "Guide lookup failed:" in message
    assert "lang exceeds maximum length of 100000 characters" in message


# ---------------------------------------------------------------------------
# Real server object end-to-end (handle_call dispatch — §5)
# ---------------------------------------------------------------------------


def test_real_server_call_tool_with_mock_transport_client(monkeypatch):
    """QA finding: tools were only exercised through the synthetic app
    fixture. Drive the REAL handle_call dispatch (ifixit_mcp.server.handle_call)
    with a real IfixitClient backed by a fake _urlopen — no network, but the
    real validation + dispatch pipeline."""
    seen_urls: list[str] = []

    def handler(request):
        seen_urls.append(request.full_url)
        return json_response({"Mac": {"MacBook": None}, "Phone": None})

    real_client = make_mock_client(handler)
    monkeypatch.setattr(server_module, "_client", real_client)

    result = server_module.handle_call(
        "browse_categories", {"path": "Mac"}
    )
    assert result == ["MacBook"]
    assert len(seen_urls) == 1
    assert "/categories" in seen_urls[0]


def test_real_server_call_tool_raises_clean_error(monkeypatch):
    """An error through the REAL handle_call dispatch arrives as
    {"error": "..."} with a clean message (§5: tool errors are results,
    never crashes). The message substring is byte-stable vs the legacy
    ToolError literal."""
    def handler(request):
        return json_response({"message": "not found"}, status_code=404)

    real_client = make_mock_client(handler)
    monkeypatch.setattr(server_module, "_client", real_client)

    result = server_module.handle_call("get_device", {"title": "Nokia 3310"})
    assert "error" in result
    assert "Device not found: Nokia 3310" in result["error"]
    assert "Traceback" not in result["error"]
