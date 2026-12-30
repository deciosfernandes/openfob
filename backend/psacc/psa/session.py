"""PSA session file: credentials, tokens and OTP state of the account, one atomic JSON file under the data dir."""

import json
import logging
import os
from dataclasses import dataclass, field, fields
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import requests

from psacc import settings
from psacc.psa.constants import REMOTE_URL, realm_info
from psacc.psa.otp.otp import ConfigException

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
State = Literal["ok", "degraded", "login_required", "otp_required"]

_DAY = timedelta(hours=24)


@dataclass
class _Backoff:
    """Passing failures of one endpoint: the ladder position and when the next attempt may go out."""

    failures: int = 0
    retry_at: datetime | None = None


class Session:
    """The single place that refreshes the OAuth and remote token pairs, spends OTP codes and classifies the
    errors. Synchronous, not thread-safe: the account owner thread is its only caller."""

    def __init__(self, data: SessionData, http: Http, clock: Callable[[], datetime] = utcnow,
                 save: Callable[[SessionData], None] = save_session,
                 otp_code: Callable[[dict], tuple[str, dict]] | None = None):
        self.data = data
        self._http = http
        self._clock = clock
        self._save = save
        self._otp_code = otp_code
        self._oauth = _Backoff()
        self._remote = _Backoff()
        self._login_required = False
        self._otp_required = False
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
        if self._oauth.retry_at is not None and now < self._oauth.retry_at:
            raise Transient("PSA token endpoint backing off", self._oauth.retry_at)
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

    def remote_token(self, force: bool = False) -> str:
        """A valid remote (MQTT) access token. Refreshes it when older than REMOTE_TTL_S or forced; a rejected
        refresh token is replaced with an OTP grant, within the budget and retry schedule. OAuth errors propagate."""
        if self._login_required:
            raise LoginRequired("PSA login required")
        if self._otp_needed():
            raise OtpRequired("PSA remote access needs a new OTP activation")
        now = self._clock()
        data = self.data
        if (not force and data.remote_access is not None and data.remote_at is not None
                and timedelta(0) <= now - data.remote_at < timedelta(seconds=REMOTE_TTL_S)):
            return data.remote_access
        if self._remote.retry_at is not None and now < self._remote.retry_at:
            raise Transient("PSA remote token endpoint backing off", self._remote.retry_at)
        self.access_token()
        if data.remote_refresh is not None:
            payload = self._remote_post("refresh", {"grant_type": "refresh_token",
                                                    "refresh_token": data.remote_refresh})
            if payload is not None:
                self._apply_remote(payload)
                return data.remote_access
        return self._otp_grant()

    def otp_activated(self, otp: dict) -> None:
        """A new OTP state from the activation wizard: forget the rejections, the retry schedule and the codes spent
        (an explicit human re-activation resets the budget)."""
        data = self.data
        data.otp = otp
        data.otp_used = []
        data.otp_rejections = 0
        data.otp_retry_at = None
        self._otp_required = False
        self._remote = _Backoff()
        self._save(data)

    @property
    def state(self) -> State:
        if self._login_required:
            return "login_required"
        if self._otp_needed():
            return "otp_required"
        if self._oauth.retry_at or self._remote.retry_at or self.data.otp_retry_at:
            return "degraded"  # a pending retry means the last operation failed
        return "ok"

    def next_due(self) -> datetime:
        """When tick() next has something to do. Never earlier than a pending back-off, so tick() cannot spin."""
        now = self._clock()
        data = self.data
        idle = now + timedelta(seconds=REMOTE_KEEPALIVE_S)
        if self.state in ("login_required", "otp_required"):
            return idle
        due: list[datetime] = []
        if data.remote_at is not None:  # a time later than now (clock went back) is due now
            due.append(now if data.remote_at > now else data.remote_at + timedelta(seconds=REMOTE_KEEPALIVE_S))
        elif data.remote_refresh is not None or data.otp is not None:
            due.append(now)
        else:
            return idle  # no remote side yet: nothing to keep alive or retry
        gates = [t for t in (self._oauth.retry_at, self._remote.retry_at) if t is not None]
        due += gates
        if data.otp_retry_at is not None:
            due.append(data.otp_retry_at)
        if not due:
            return idle
        return max([min(due), *gates])

    def tick(self) -> None:
        """Keepalive refresh or due retry of the remote token. Never raises."""
        try:
            if self.state in ("login_required", "otp_required") or self._clock() < self.next_due():
                return
            self.remote_token(force=True)
        except (Transient, LoginRequired, OtpRequired) as exc:
            log.info("PSA session tick: %s (%s)", type(exc).__name__, exc)
        except Exception:
            log.exception("PSA session tick failed")

    def _otp_needed(self) -> bool:
        # the rejection count is in the session file, so a third rejection survives a restart
        return self._otp_required or self.data.otp_rejections > len(OTP_RETRY_S)

    def _require_otp(self, reason: str):
        self._otp_required = True
        log.error("PSA remote token: OTP required (%s)", reason)
        raise OtpRequired(f"PSA remote access needs a new OTP activation: {reason}")

    def _otp_grant(self) -> str:
        """Spend one OTP code on a password grant, if the budget and the retry schedule allow it."""
        data = self.data
        now = self._clock()
        if data.otp is None:
            return self._require_otp("no OTP state")
        if self._otp_code is None:
            return self._require_otp("no OTP code generator")
        used = [u for u in data.otp_used if now - u < _DAY]  # a future stamp (clock went back) still counts
        blocked_until = None
        if len(used) >= OTP_BUDGET:
            blocked_until = min(min(u, now) for u in used) + _DAY  # ... as if spent now: at most 24 h
        if data.otp_retry_at is not None and now < data.otp_retry_at:
            blocked_until = max(blocked_until or data.otp_retry_at, data.otp_retry_at)
        if blocked_until is not None:
            self._remote.retry_at = blocked_until
            log.warning("PSA remote token: no OTP code before %s (%d used in 24 h, retry at %s)",
                        blocked_until.isoformat(), len(used), data.otp_retry_at)
            raise Transient("PSA OTP grant not allowed yet", blocked_until)
        try:
            code, otp_state = self._otp_code(data.otp)
        except ConfigException as exc:
            return self._require_otp(type(exc).__name__)
        except Exception as exc:  # OTP server or transport failure: nothing spent, nothing saved
            return self._transient("remote otp", type(exc).__name__, None, None, None, self._remote)
        data.otp_used = [*used, now]
        data.otp = otp_state
        self._save(data)  # the code counts as spent even if the grant never arrives
        payload = self._remote_post("otp", {"grant_type": "password", "password": code})
        if payload is None:
            data.otp_rejections += 1
            if data.otp_rejections > len(OTP_RETRY_S):
                data.otp_retry_at = None
                self._save(data)
                return self._require_otp("OTP code rejected three times")
            data.otp_retry_at = now + timedelta(seconds=OTP_RETRY_S[data.otp_rejections - 1])
            self._remote.retry_at = data.otp_retry_at  # no refresh attempt before then: it was just rejected
            self._save(data)
            raise Transient("PSA rejected the OTP code", data.otp_retry_at)
        self._apply_remote(payload)
        return data.remote_access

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
        self._oauth = _Backoff()
        self._save(data)

    def _apply_remote(self, payload: dict) -> None:
        """Same contract as _apply, for the remote pair. A working pair (refresh or OTP path) means recovered: no
        OTP retry is pending and the rejections are forgotten."""
        data = self.data
        data.remote_access = payload["access_token"]
        if isinstance(payload.get("refresh_token"), str):
            data.remote_refresh = payload["refresh_token"]
        data.remote_at = self._clock()
        data.otp_rejections = 0
        data.otp_retry_at = None
        self._remote = _Backoff()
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
                return self._transient(name, "HTTPError", status, None, None, self._oauth, backoff)
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("not an object")
        except (requests.RequestException, ValueError) as exc:
            return self._transient(name, type(exc).__name__, status, None, None, self._oauth, backoff)
        error, description = payload.get("error"), payload.get("error_description")
        if error == "invalid_grant" or (status in (400, 401) and error):
            log.error("PSA %s token: class=rejected status=%s error=%s description=%s", name, status, error,
                      description)
            if backoff:  # a refresh rejection ends the session; a mistyped login code does not
                self._login_required = True
            raise LoginRequired(f"PSA rejected the {name} token: {error}")
        if status != 200 or not isinstance(payload.get("access_token"), str):
            return self._transient(name, "UnexpectedAnswer", status, error, description, self._oauth, backoff)
        log.info("PSA %s token ok: status=%s", name, status)
        return payload

    def _remote_post(self, grant: str, body: dict) -> dict | None:
        """POST to the remote token endpoint; returns the JSON of a good answer, None for invalid_grant, else
        raises Transient (a 401 refreshes the OAuth token and retries once). OAuth errors propagate."""
        name = f"remote {grant}"
        url = REMOTE_URL + self.data.client_id
        for attempt in range(2):
            headers = {"x-introspect-realm": self.data.realm, "accept": "application/hal+json",
                       "User-Agent": "okhttp/4.8.0", "Authorization": f"Bearer {self.access_token()}"}
            status: int | None = None
            try:
                response = self._http("POST", url, json=body, headers=headers, timeout=TOKEN_TIMEOUT_S)
                status = response.status_code
                if status == 401 and attempt == 0:
                    log.warning("PSA %s token: status=401, refreshing the OAuth token once", name)
                    self.invalidate_access()
                    continue
                if status >= 500 or status in (401, 429):
                    return self._transient(name, "HTTPError", status, None, None, self._remote)
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError("not an object")
            except (requests.RequestException, ValueError) as exc:
                return self._transient(name, type(exc).__name__, status, None, None, self._remote)
            error, description = payload.get("error"), payload.get("error_description")
            if error == "invalid_grant":
                log.error("PSA %s token: class=rejected status=%s error=%s description=%s", name, status, error,
                          description)
                return None
            if status != 200 or not isinstance(payload.get("access_token"), str):
                return self._transient(name, "UnexpectedAnswer", status, error, description, self._remote)
            log.info("PSA %s token ok: status=%s", name, status)
            return payload

    def _transient(self, name: str, cls: str, status: int | None, error, description, ladder: _Backoff,
                   advance: bool = True):
        now = self._clock()
        retry_at = now + timedelta(seconds=BACKOFF_S[min(ladder.failures, len(BACKOFF_S) - 1)])
        if advance:
            ladder.failures += 1
            ladder.retry_at = retry_at
        log.error("PSA %s token: class=transient status=%s cause=%s error=%s description=%s",
                  name, status, cls, error, description)
        raise Transient(f"PSA {name} token failed: {cls}", retry_at)
