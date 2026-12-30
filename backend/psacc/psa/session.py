"""PSA session file: credentials, tokens and OTP state of the account, one atomic JSON file under the data dir."""

import json
import logging
import os
from dataclasses import dataclass, field, fields
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from psacc import settings
from psacc.psa.constants import realm_info

log = logging.getLogger(__name__)

ACCESS_MARGIN_S = 60
REMOTE_TTL_S = 890
REMOTE_KEEPALIVE_S = 6 * 3600
BACKOFF_S = (30, 120, 600, 1800)
OTP_BUDGET = 4  # codes per rolling 24 h
OTP_RETRY_S = (1800, 7200)

TOKEN_TIMEOUT_S = 20
SCOPE = "openid profile"

_REQUIRED = ("client_id", "client_secret", "realm", "brand", "country_code", "customer_id")
_DATETIMES = ("oauth_expires_at", "remote_at", "otp_retry_at")


@dataclass
class SessionData:
    client_id: str
    client_secret: str
    realm: str
    brand: str
    country_code: str
    customer_id: str
    vehicles: list[dict] = field(default_factory=list)  # {"vin", "id", "brand", "label"}
    oauth_refresh: str | None = None
    oauth_access: str | None = None
    oauth_expires_at: datetime | None = None
    remote_refresh: str | None = None
    remote_access: str | None = None
    remote_at: datetime | None = None
    otp: dict | None = None  # activated OTP state
    otp_used: list[datetime] = field(default_factory=list)  # codes generated, for the budget
    otp_rejections: int = 0
    otp_retry_at: datetime | None = None


def session_path() -> Path:
    return settings.DATA_DIR / "psa_session.json"


def _parse_dt(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _optional_str(raw: dict, key: str) -> str | None:
    value = raw.get(key)
    if value is not None and not isinstance(value, str):
        raise ValueError(key)
    return value


def _from_json(raw: object) -> SessionData:
    if not isinstance(raw, dict):
        raise ValueError("not an object")
    kw: dict = {}
    for key in _REQUIRED:
        if not isinstance(raw.get(key), str):
            raise ValueError(key)
        kw[key] = raw[key]
    for key in ("oauth_refresh", "oauth_access", "remote_refresh", "remote_access"):
        kw[key] = _optional_str(raw, key)
    for key in _DATETIMES:
        text = _optional_str(raw, key)
        kw[key] = _parse_dt(text) if text is not None else None
    vehicles = raw.get("vehicles", [])
    if not isinstance(vehicles, list) or not all(isinstance(v, dict) for v in vehicles):
        raise ValueError("vehicles")
    kw["vehicles"] = vehicles
    otp = raw.get("otp")
    if otp is not None and not isinstance(otp, dict):
        raise ValueError("otp")
    kw["otp"] = otp
    used = raw.get("otp_used", [])
    if not isinstance(used, list) or not all(isinstance(u, str) for u in used):
        raise ValueError("otp_used")
    kw["otp_used"] = [_parse_dt(u) for u in used]
    rejections = raw.get("otp_rejections", 0)
    if not isinstance(rejections, int) or isinstance(rejections, bool):
        raise ValueError("otp_rejections")
    kw["otp_rejections"] = rejections
    return SessionData(**kw)


def load_session(path: Path | None = None) -> SessionData | None:
    """None when there is no usable session (missing, corrupt or incomplete file); never raises."""
    path = path or session_path()
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        log.warning("PSA session file unreadable (%s)", type(exc).__name__)
        return None
    try:
        return _from_json(json.loads(raw))
    except (ValueError, TypeError, OverflowError) as exc:  # JSONDecodeError is a ValueError
        log.warning("PSA session file unusable (%s)", type(exc).__name__)
        return None


def _to_json(data: SessionData) -> dict:
    out: dict = {}
    for f in fields(data):
        value = getattr(data, f.name)
        if isinstance(value, datetime):
            value = value.astimezone(timezone.utc).isoformat()
        elif f.name == "otp_used":
            value = [u.astimezone(timezone.utc).isoformat() for u in value]
        out[f.name] = value
    return out


def save_session(data: SessionData, path: Path | None = None) -> None:
    path = path or session_path()
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(_to_json(data), f)
        f.flush()
        os.fsync(f.fileno())  # tokens rotate: a power cut must not leave a spent or empty file
    os.replace(tmp, path)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Transient(Exception):
    """A passing failure: nothing is lost, try again at ``retry_at``."""

    def __init__(self, message: str, retry_at: datetime):
        super().__init__(message)
        self.retry_at = retry_at


class LoginRequired(Exception):
    """PSA rejected the credentials: the user must log in again."""


class OtpRequired(Exception):
    """The remote (MQTT) side needs an activated OTP."""


Http = Callable[..., requests.Response]


class Session:
    """The single place that refreshes the OAuth pair and classifies the errors. Synchronous, not thread-safe:
    the account owner thread is its only caller."""

    def __init__(self, data: SessionData, http: Http, clock: Callable[[], datetime] = utcnow,
                 save: Callable[[SessionData], None] = save_session,
                 otp_code: Callable[[dict], tuple[str, dict]] | None = None):
        self.data = data
        self._http = http
        self._clock = clock
        self._save = save
        self._otp_code = otp_code  # used by the remote token (later task)
        self._failures = 0
        self._retry_at: datetime | None = None
        self._login_required = False
        self._stale = False

    def access_token(self) -> str:
        """A valid OAuth access token; refreshes when missing, expiring or invalidated."""
        if self._login_required:
            raise LoginRequired("PSA login required")
        now = self._clock()
        data = self.data
        if (data.oauth_access is not None and not self._stale
                and (data.oauth_expires_at is None
                     or data.oauth_expires_at - now > timedelta(seconds=ACCESS_MARGIN_S))):
            return data.oauth_access
        if self._retry_at is not None and now < self._retry_at:
            raise Transient("PSA token endpoint backing off", self._retry_at)
        if data.oauth_refresh is None:
            self._login_required = True
            raise LoginRequired("no refresh token")
        self._apply(self._post("refresh", {"grant_type": "refresh_token", "scope": SCOPE,
                                           "refresh_token": data.oauth_refresh}, backoff=True))
        return self.data.oauth_access

    def invalidate_access(self) -> None:
        self._stale = True

    def login_with_code(self, code: str, code_verifier: str, redirect_uri: str) -> None:
        body = {"grant_type": "authorization_code", "code": code,
                "redirect_uri": redirect_uri, "code_verifier": code_verifier}
        payload = self._post("code", body, backoff=False)
        self._login_required = False
        self._apply(payload)

    def _apply(self, payload: dict) -> None:
        """Store a token response and save it; the caller only gets the token afterwards. If the save fails the
        rotated tokens stay in memory (the old refresh token may already be spent) and the error propagates."""
        data = self.data
        data.oauth_access = payload["access_token"]
        if isinstance(payload.get("refresh_token"), str):
            data.oauth_refresh = payload["refresh_token"]
        expires_in = payload.get("expires_in")
        numeric = isinstance(expires_in, (int, float)) and not isinstance(expires_in, bool)
        data.oauth_expires_at = self._clock() + timedelta(seconds=expires_in) if numeric else None
        self._stale = False
        self._failures = 0
        self._retry_at = None
        self._save(data)

    def _post(self, name: str, body: dict, backoff: bool) -> dict:
        """POST to the token endpoint; returns the JSON of a good answer, else raises Transient or LoginRequired."""
        url = realm_info[self.data.realm]["oauth_url"]
        status: int | None = None
        try:
            response = self._http("POST", url, data=body, auth=(self.data.client_id, self.data.client_secret),
                                  timeout=TOKEN_TIMEOUT_S)
            status = response.status_code
            if status >= 500 or status == 429:
                return self._transient(name, "HTTPError", status, None, None, backoff)
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("not an object")
        except (requests.RequestException, ValueError) as exc:
            return self._transient(name, type(exc).__name__, status, None, None, backoff)
        error, description = payload.get("error"), payload.get("error_description")
        if error == "invalid_grant" or (status in (400, 401) and error):
            log.error("PSA %s token: class=rejected status=%s error=%s description=%s", name, status, error,
                      description)
            if backoff:  # a refresh rejection ends the session; a mistyped login code does not
                self._login_required = True
            raise LoginRequired(f"PSA rejected the {name} token: {error}")
        if status != 200 or not isinstance(payload.get("access_token"), str):
            return self._transient(name, "UnexpectedAnswer", status, error, description, backoff)
        log.info("PSA %s token ok: status=%s", name, status)
        return payload

    def _transient(self, name: str, cls: str, status: int | None, error, description, backoff: bool):
        now = self._clock()
        delay = BACKOFF_S[min(self._failures, len(BACKOFF_S) - 1)]
        retry_at = now + timedelta(seconds=delay)
        if backoff:
            self._failures += 1
            self._retry_at = retry_at
        log.error("PSA %s token: class=transient status=%s cause=%s error=%s description=%s",
                  name, status, cls, error, description)
        raise Transient(f"PSA {name} token failed: {cls}", retry_at)
