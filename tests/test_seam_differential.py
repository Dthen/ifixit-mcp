"""T06 seam differential: urllib transport vs the captured legacy wire bytes.

Three tests, all GREEN at the T06 commit:

1. Request differential — every case in ``golden/legacy-requests.json``
   (T03 characterization, captured under $PYO against the real httpx
   transport) is driven through the public client methods with a fake
   ``_urlopen`` recorder; the built URL and the UA/timeout posture must
   match the captured bytes exactly. The encoder is diff-tested against
   the fixtures, not hand-written expectations (review checklist).
2. Message survival — ``_HTTPStatusError.str()`` reproduces both legacy
   message forms byte-for-byte: the 429-exhaustion text and the
   raise-for-status text (live-verified legacy shape in the _chain facts
   table; the literals below are copied from
   ``git show pre-migration/20260914:src/ifixit_mcp/client.py``).
3. R1 seam conversion — TimeoutError / http.client.HTTPException /
   ConnectionResetError raised by the fake ``_urlopen`` all surface as
   ``urllib.error.URLError`` and never leak the original type (py3.11
   TimeoutError is not a URLError subclass; without the conversion the
   read timeout would bypass the handlers' catch tuples).
"""

from __future__ import annotations

import http.client
import json
import urllib.error
from email.message import Message
from pathlib import Path

import pytest

from ifixit_mcp import client as client_module
from ifixit_mcp.client import (
    BASE_URL,
    DEFAULT_TIMEOUT,
    DEFAULT_USER_AGENT,
    IfixitClient,
)

GOLDEN = Path(__file__).resolve().parent.parent / "golden" / "legacy-requests.json"


class FakeResponse:
    """Minimal stand-in for urllib's HTTPResponse (what _urlopen returns).

    Implements the same file-response interface the transport uses:
    status/headers/url/reason, read(), geturl(), close()/closed and the
    context-manager protocol (urllib's addinfourl supports all of these).
    """

    def __init__(self, url: str, payload=b"{}", status: int = 200,
                 headers: dict | None = None, reason: str = "OK") -> None:
        self._body = payload
        self.status = status
        self.headers = Message()
        for k, v in (headers or {}).items():
            self.headers[k] = v
        self.url = url
        self.reason = reason
        self.closed = False

    def read(self) -> bytes:
        return self._body

    def geturl(self) -> str:
        return self.url

    def close(self) -> None:
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()
        return False


def http_error(url: str, code: int, reason: str,
               headers: dict | None = None, payload: bytes = b"{}"):
    """A real urllib.error.HTTPError — exactly what urlopen raises on non-2xx."""
    hdrs = Message()
    for k, v in (headers or {}).items():
        hdrs[k] = v
    fp = None if payload is None else FakeResponse(url, payload)
    return urllib.error.HTTPError(url, code, reason, hdrs, fp)


def always_error(url: str, code: int, reason: str,
                 headers: dict | None = None):
    """Script entry producing a FRESH HTTPError per call (urlopen semantics
    — the fp must not be shared/reused once consumed by the transport)."""

    def _raise(req):
        raise http_error(url, code, reason, headers)

    return _raise


class Recorder:
    """Fake ``_urlopen``: records (req, timeout), replays a scripted queue.

    ``script`` is a list of results consumed one per call; each entry is
    either an exception instance (raised) or a callable req -> file-like
    (response). When the script is exhausted the last entry repeats — the
    natural posture for "always 429" retry tests.
    """

    def __init__(self, script=None) -> None:
        self.requests: list = []
        self.timeouts: list = []
        self._script = list(script) if script else []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        self.timeouts.append(timeout)
        entry = self._script.pop(0) if len(self._script) > 1 else (
            self._script[0] if self._script else None
        )
        if entry is None:
            return FakeResponse(req.full_url)
        if isinstance(entry, BaseException):
            raise entry
        return entry(req)


def ok_json(payload_fn=None):
    """Script entry: respond 200 with shape-correct JSON for the URL."""
    fn = payload_fn or default_payload

    def _respond(req):
        return FakeResponse(req.full_url, fn(req.full_url))

    return _respond


def default_payload(url: str) -> bytes:
    """Shape-correct minimal JSON per endpoint so public methods succeed."""
    if "/suggest/" in url:
        return b'{"results": []}'
    if "/users/" in url and "/guides" in url:
        return b"[]"
    if "/categories" in url:
        return b"{}"
    if "/wikis/maintenance/" in url:
        return b'{"schedules": []}'
    if "/wikis/" in url:
        return b"{}"
    if "/media/" in url:
        return b"{}"
    if "/users/" in url:
        return b"{}"
    if "/guides" in url:
        return b"{}"
    return b"{}"


def drive_method(client: IfixitClient, tool: str, arguments: dict) -> None:
    """Call the public client method(s) the legacy server ran for *tool*."""
    if tool == "search_guides":
        client.search(**arguments)
    elif tool == "get_guide":
        client.get_guide(**arguments)
    elif tool == "browse_categories":
        client.get_categories()
    elif tool == "get_device":
        client.get_device(**arguments)
    elif tool == "list_device_guides":
        client.list_device_guides(**arguments)
    elif tool == "get_maintenance_schedule":
        client.get_maintenance_schedule(**arguments)
    elif tool == "get_media":
        client.get_media(**arguments)
    elif tool == "get_user":
        args = dict(arguments)
        include = args.pop("include_guides", None)
        limit = args.pop("limit", None)
        client.get_user(**args)
        if str(include).lower() in ("true", "1", "yes"):
            client.list_user_guides(args["user_id"], 0, int(limit or 20))
    else:  # pragma: no cover - fixture drift guard
        raise AssertionError(f"no driver for tool {tool!r}")


def test_built_urls_match_legacy_wire_bytes(monkeypatch):
    """For every golden request: _urlopen saw a byte-identical full_url,
    the legacy UA header, and the pinned per-request timeout."""
    cases = json.loads(GOLDEN.read_text())
    assert cases, "golden/legacy-requests.json must not be empty"

    client = IfixitClient(min_request_interval=0)
    recorder = Recorder([ok_json()])
    monkeypatch.setattr(client_module, "_urlopen", recorder)

    expected_urls = []
    prev_key = None
    for case in cases:
        # The flat recorder logged one row PER HTTP request; a tool call
        # that issued two requests (get_user w/ include_guides -> profile +
        # guides rows) repeats the same (tool, arguments) key. Drive once
        # per logical call and expect every row it produced.
        key = (case["tool"], json.dumps(case["arguments"], sort_keys=True))
        if key != prev_key:
            drive_method(client, case["tool"], case["arguments"])
        expected_urls.append((case["url"], case["headers"], case["method"]))
        prev_key = key

    assert len(recorder.requests) == len(expected_urls), (
        f"recorder saw {len(recorder.requests)} requests, golden has "
        f"{len(expected_urls)}"
    )
    for req, (url, headers, method) in zip(recorder.requests, expected_urls):
        # Byte-equal URL (path quoting + query encoding + key order).
        assert req.full_url == url
        # Legacy headers — the golden captured them lower-cased; urllib
        # canonicalizes "User-Agent" to "User-agent", so compare by
        # lowered key.
        actual = {k.lower(): v for k, v in req.headers.items()}
        assert actual == {k.lower(): v for k, v in headers.items()}
        # UA literal is the module constant (byte-stable).
        assert actual["user-agent"] == DEFAULT_USER_AGENT
        assert method == "GET"
        assert req.get_method() == "GET"
    # Timeout posture: legacy client-wide 30.0 == per-call DEFAULT_TIMEOUT.
    assert recorder.timeouts == [DEFAULT_TIMEOUT] * len(expected_urls)
    assert DEFAULT_TIMEOUT == 30.0


def test_status_error_messages_survive_byte_for_byte(monkeypatch):
    """_HTTPStatusError.str() reproduces both legacy message templates."""
    client = IfixitClient(min_request_interval=0, max_retries=1)

    # --- 429-exhaustion form (raised by _request): exactly the legacy
    # f-string "Rate limited after {max_retries + 1} attempts" (tag grep:
    # 'f"Rate limited after {self._max_retries + 1} attempts"').
    url_429 = BASE_URL + "/guides/7"
    monkeypatch.setattr(
        client_module, "_urlopen",
        Recorder([always_error(url_429, 429, "Too Many Requests")]),
    )
    monkeypatch.setattr(client_module, "_sleep", lambda s: None)
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        client.get("/guides/7", cache_ttl=0)
    err = excinfo.value
    assert isinstance(err, client_module._HTTPStatusError)
    assert str(err) == f"Rate limited after {client._max_retries + 1} attempts"
    assert str(err) == "Rate limited after 2 attempts"

    # --- raise-for-status form (via _handle_response on other non-2xx):
    # legacy live-verified shape:
    # "Server error '500 Internal Server Error' for url '<url>'\n
    #  For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500"
    url_500 = BASE_URL + "/guides/8"
    monkeypatch.setattr(
        client_module, "_urlopen",
        Recorder([http_error(url_500, 500, "Internal Server Error")]),
    )
    with pytest.raises(client_module._HTTPStatusError) as excinfo:
        client.get("/guides/8", cache_ttl=0)
    err = excinfo.value
    assert str(err) == (
        "Server error '500 Internal Server Error' for url "
        f"'{url_500}'\n"
        "For more information check: "
        "https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500"
    )
    # HTTPError base classes keep the server.py catch tuples matching.
    assert isinstance(err, urllib.error.HTTPError)
    assert isinstance(err, urllib.error.URLError)
    assert err.code == 500
    # The 4xx class name also matches the legacy error_types table.
    monkeypatch.setattr(
        client_module, "_urlopen",
        Recorder([http_error(BASE_URL + "/x", 418, "I'm a teapot")]),
    )
    with pytest.raises(client_module._HTTPStatusError) as excinfo:
        client.get("/x", cache_ttl=0)
    assert str(excinfo.value).startswith(
        "Client error '418 I'm a teapot' for url "
    )


def test_r1_transient_conversion_never_leaks_original_type(monkeypatch):
    """TimeoutError / HTTPException / ConnectionResetError at the seam all
    raise urllib.error.URLError (R1 REQUIRED tuple), and a plain URLError
    propagates untouched (not double-wrapped)."""
    client = IfixitClient(min_request_interval=0)

    transient = [
        TimeoutError("read timed out"),
        http.client.HTTPException("Remote end closed connection without response"),
        ConnectionResetError(104, "Connection reset by peer"),
    ]
    for original in transient:
        monkeypatch.setattr(client_module, "_urlopen", Recorder([original]))
        with pytest.raises(urllib.error.URLError) as excinfo:
            client.get("/guides/1", cache_ttl=0)
        raised = excinfo.value
        # The original type must never leak (R1): the seam raises a plain
        # URLError wrapping it.
        assert type(raised) is urllib.error.URLError
        # ...and __cause__ keeps the original for debuggability.
        assert raised.__cause__ is original

    # A real URLError (DNS failure etc.) must NOT be re-wrapped: it is not
    # in the conversion tuple and propagates to the handlers' catch.
    plain = urllib.error.URLError("name or service not known")
    monkeypatch.setattr(client_module, "_urlopen", Recorder([plain]))
    with pytest.raises(urllib.error.URLError) as excinfo:
        client.get("/guides/1", cache_ttl=0)
    assert excinfo.value is plain

    # An HTTPError raised by urlopen (non-2xx) is NOT converted either —
    # it reaches the ladder as a response (checked by the 429/500 tests).
