"""Shared pytest fixtures for ifixit-mcp.

Fake-urlopen seam contract (T11 onward — the seam every later family uses).
The client's only HTTP egress is the module-level ``ifixit_mcp.client.
_urlopen`` seam (T06); every fake here plugs into that ONE named seam::

    monkeypatch.setattr(client_module, "_urlopen", make_urlopen(handler))

``make_mock_client`` wraps the same pattern into an IfixitClient whose seam is
pre-patched via a per-instance closure (a fresh recorder per call), and
``FakeIfixitClient`` stubs the client API itself (per-method canned
results/errors, sync — the client is sync since T05), patched in as
``ifixit_mcp.server._client``.
"""

from __future__ import annotations

import copy
import json
from email.message import Message

import pytest

from ifixit_mcp import client as client_module
from ifixit_mcp.client import IfixitClient

TOOL_NAMES = (
    "search_guides",
    "get_guide",
    "browse_categories",
    "get_device",
    "list_device_guides",
    "get_maintenance_schedule",
    "get_media",
    "get_user",
)


class FakeResponse:
    """Minimal stand-in for urllib's HTTPResponse — what ``_urlopen`` returns.

    Exposes exactly what the transport path consumes (``client._as_response``
    and the ``with raw:`` close): ``status``, ``headers``, ``read()``,
    ``geturl()``, ``reason``, ``close()`` + the context-manager protocol.
    ``headers`` is an ``email.message.Message`` — the same case-insensitive
    mapping urllib hands back, so ``Retry-After``-style lookups work at any
    capitalization. ``json()`` and the ``.request`` echo (set by
    ``make_urlopen`` with the recorded Request) mirror the response surface
    tests assert against.
    """

    def __init__(
        self,
        url: str | None = None,
        payload: bytes = b"{}",
        status_code: int = 200,
        headers: dict | None = None,
        reason: str = "OK",
    ) -> None:
        self._body = payload
        self.status_code = status_code
        self.headers = Message()
        for k, v in (headers or {}).items():
            self.headers[k] = v
        self.url = url
        self.reason = reason
        self.request = None  # the urllib Request, set by make_urlopen
        self.closed = False

    @property
    def status(self) -> int:
        # urllib's response attribute name; one value, two spellings.
        return self.status_code

    def read(self) -> bytes:
        return self._body

    def geturl(self) -> str:
        if self.url is not None:
            return self.url
        return self.request.full_url if self.request is not None else ""

    def json(self):
        return json.loads(self._body)

    def close(self) -> None:
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()
        return False


class UrlopenRecorder:
    """Fake ``_urlopen`` with per-instance recording — the ONE seam shape.

    *handler* receives the ``urllib.request.Request`` and returns the
    response (typically ``json_response(...)``); raise from it to simulate a
    transport error. Every call is recorded on ``.requests`` (the Request
    objects carry ``full_url``/``headers``/``method`` for assertions), and
    the Request is echoed onto the response's ``.request`` attribute.
    """

    def __init__(self, handler) -> None:
        self.handler = handler
        self.requests: list = []

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        response = self.handler(request)
        try:
            response.request = request
        except AttributeError:  # handler returned a non-FakeResponse object
            pass
        return response


def make_urlopen(handler):
    """Build a fake ``_urlopen`` — the one monkeypatch target for fakes."""
    return UrlopenRecorder(handler)


def json_response(data, status_code=200):
    """Build a canned FakeResponse with a JSON body (the legacy helper name)."""
    return FakeResponse(
        payload=json.dumps(data).encode("utf-8"),
        status_code=status_code,
        headers={"Content-Type": "application/json"},
    )


class _FakedUrlopenClient(IfixitClient):
    """IfixitClient whose ``_urlopen`` seam is pre-patched per instance.

    Each instance owns a fresh ``make_urlopen`` recorder closure; the module
    seam is swapped for the duration of one request and restored after
    (``_request`` resolves the module global, so a temporary swap is the
    per-instance patch without touching src/). No permanent module mutation:
    concurrent monkeypatch fixtures and sibling fake clients never see it.
    """

    def __init__(self, handler, **kwargs) -> None:
        super().__init__(**kwargs)
        self._fake_urlopen = make_urlopen(handler)

    def _request(self, method, url, *, params=None):
        original = client_module._urlopen
        client_module._urlopen = self._fake_urlopen
        try:
            return super()._request(method, url, params=params)
        finally:
            client_module._urlopen = original


def make_mock_client(handler, **kwargs):
    """Create an IfixitClient backed by a fake ``_urlopen`` + *handler*.

    Defaults ``min_request_interval=0, backoff_base=0.01`` keep the legacy
    ctor-kwargs posture: no rate-limit waits, tiny real backoff sleeps;
    *kwargs* override (e.g. ``max_retries=`` for retry-ladder families).
    Recorded Requests (``full_url``/``headers``/``method``) are on
    ``client._fake_urlopen.requests``.
    """
    ctor = {"min_request_interval": 0, "backoff_base": 0.01}
    ctor.update(kwargs)
    return _FakedUrlopenClient(handler, **ctor)


class FakeIfixitClient:
    """Sync stub for IfixitClient with per-method canned results/errors.

    Configure ``results[name]`` with the value a method should return (or
    ``errors[name]`` with an exception it should raise) before invoking the
    tool under test. Every call is recorded in ``calls`` as
    ``(name, args, kwargs)``.
    """

    METHODS = (
        "search",
        "get_guide",
        "get_categories",
        "get_device",
        "list_device_guides",
        "get_maintenance_schedule",
        "get_media",
        "get_user",
        "list_user_guides",
    )

    def __init__(self) -> None:
        self.results: dict[str, object] = {}
        self.errors: dict[str, Exception] = {}
        self.calls: list[tuple[str, tuple, dict]] = []

    def _dispatch(self, name: str, *args, **kwargs):
        self.calls.append((name, args, kwargs))
        if name in self.errors:
            raise self.errors[name]
        if name in self.results:
            return self.results[name]
        raise AssertionError(
            f"FakeIfixitClient.{name} called but no result/error configured"
        )

    def search(self, query, doctypes="guide", device=None, lang=None):
        return self._dispatch(
            "search", query, doctypes=doctypes, device=device, lang=lang
        )

    def get_guide(self, guideid, detail="summary", lang=None, max_steps=None):
        return self._dispatch(
            "get_guide", guideid, detail=detail, lang=lang, max_steps=max_steps
        )

    def get_categories(self, path=None):
        return self._dispatch("get_categories", path)

    def get_device(self, title, namespace="CATEGORY"):
        return self._dispatch("get_device", title, namespace=namespace)

    def list_device_guides(self, title, namespace="CATEGORY"):
        return self._dispatch("list_device_guides", title, namespace=namespace)

    def get_maintenance_schedule(self, title, namespace="CATEGORY"):
        return self._dispatch(
            "get_maintenance_schedule", title, namespace=namespace
        )

    def get_media(self, media_id, media_type="images"):
        return self._dispatch("get_media", media_id, media_type=media_type)

    def get_user(self, user_id):
        return self._dispatch("get_user", user_id)

    def list_user_guides(self, user_id, offset=0, limit=20):
        return self._dispatch(
            "list_user_guides", user_id, offset=offset, limit=limit
        )


# Canned defaults so a bare FakeIfixitClient already satisfies most tools.
DEFAULT_RESULTS: dict[str, object] = {
    "search": {"query": "battery", "results": []},
    "get_guide": {"guideid": 1220, "title": "Battery Replacement", "steps": []},
    "get_categories": ["Mac", "Phone"],
    "get_device": {"title": "iPhone", "repairability_score": 7},
    "list_device_guides": [],
    "get_maintenance_schedule": {"schedules": []},
    "get_media": {
        "image": {"id": 1, "guid": "abc", "original": "https://cdn.example/o.jpg"}
    },
    "get_user": {"userid": 1, "username": "example-user", "reputation": 100},
    "list_user_guides": [],
}


@pytest.fixture
def client(monkeypatch):
    """A FakeIfixitClient patched in as ifixit_mcp.server._client."""
    import ifixit_mcp.server as server_module

    fake = FakeIfixitClient()
    # Deep-copy the canned defaults so a test that mutates a result can
    # never leak state into the shared module-level DEFAULT_RESULTS.
    fake.results.update(copy.deepcopy(DEFAULT_RESULTS))
    monkeypatch.setattr(server_module, "_client", fake)
    return fake
