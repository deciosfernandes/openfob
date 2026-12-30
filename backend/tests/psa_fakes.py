"""Shared fakes for the PSA account tests (kept small and import-safe)."""

from datetime import datetime, timedelta, timezone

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
