"""Shared fakes for the PSA account tests (kept small and import-safe)."""

import json
import threading
import time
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


class HandlerHttp:
    """Callable like ``requests.Session().request`` that answers with ``handler(method, url, kw)`` (a response is
    returned, an exception is raised) after sleeping ``delay`` seconds. Records ``calls`` and the highest number of
    calls in flight at once in ``max_in_flight``."""

    def __init__(self, handler, delay: float = 0.0):
        self._handler = handler
        self._delay = delay
        self._lock = threading.Lock()
        self._in_flight = 0
        self.max_in_flight = 0
        self.calls: list[tuple[str, str, dict]] = []

    def __call__(self, method: str, url: str, **kw):
        with self._lock:
            self._in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self._in_flight)
            self.calls.append((method, url, kw))
        try:
            if self._delay:
                time.sleep(self._delay)
            item = self._handler(method, url, kw)
            if isinstance(item, BaseException):
                raise item
            return item
        finally:
            with self._lock:
                self._in_flight -= 1


class FakeMqtt:
    """Stands in for ``psacc.psa.mqtt.MqttLink`` (same constructor and methods). Records ``connects`` (token,
    topics), ``tokens`` given to ``set_token`` and ``published`` (topic, payload); ``connect_errors`` are raised by
    the next ``connect()`` calls. ``fire_*`` play the broker's side: they call the callbacks like paho's thread."""

    def __init__(self, on_connect, on_disconnect, on_message):
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect
        self._on_message = on_message
        self.connects: list[tuple[str, list[str]]] = []
        self.tokens: list[str] = []
        self.published: list[tuple[str, str]] = []
        self.connect_errors: list[BaseException] = []
        self.is_connected = False
        self.stopped = False

    def connect(self, token: str, topics: list[str]) -> None:
        self.connects.append((token, list(topics)))
        if self.connect_errors:
            raise self.connect_errors.pop(0)

    def set_token(self, token: str) -> None:
        self.tokens.append(token)

    def publish(self, topic: str, payload: str) -> None:
        self.published.append((topic, payload))

    def connected(self) -> bool:
        return self.is_connected

    def stop(self) -> None:
        self.stopped = True
        self.is_connected = False

    def fire_connect(self) -> None:
        self.is_connected = True
        self._on_connect()

    def fire_disconnect(self, rc: int) -> None:
        self.is_connected = False
        self._on_disconnect(rc)

    def fire_message(self, topic: str, data: dict | bytes) -> None:
        self._on_message(topic, json.dumps(data).encode() if isinstance(data, dict) else data)
