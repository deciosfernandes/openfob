"""Shared fakes for the PSA account tests (kept small and import-safe)."""

import json
from datetime import datetime, timedelta, timezone

import requests

from psacc.psa.session import SessionData


def make_session_data(**over) -> SessionData:
    base = dict(client_id="cid", client_secret="secret", realm="clientsB2CPeugeot", brand="peugeot",
                country_code="PT", customer_id="cust-1")
    return SessionData(**{**base, **over})


class FakeClock:
    """Callable returning an aware UTC datetime; ``advance(seconds)`` moves it."""

    def __init__(self, start: datetime | None = None):
        self.now = start or datetime(2026, 12, 30, 12, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def resp(status: int, body: dict | str = "") -> requests.Response:
    """A ``requests.Response`` with the given status; a dict body is sent as JSON, a str as it is."""
    r = requests.Response()
    r.status_code = status
    r._content = (json.dumps(body) if isinstance(body, dict) else body).encode()
    return r


class FakeHttp:
    """Callable like ``requests.Session().request``: plays ``script`` in order (a response is returned, an
    exception is raised) and records every call in ``calls`` as (method, url, kwargs)."""

    def __init__(self, script: list):
        self._script = list(script)
        self.calls: list[tuple[str, str, dict]] = []

    def __call__(self, method: str, url: str, **kw):
        self.calls.append((method, url, kw))
        item = self._script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item
