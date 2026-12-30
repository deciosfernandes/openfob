"""PSA session file: credentials, tokens and OTP state of the account, one atomic JSON file under the data dir."""

import json
import logging
import os
from dataclasses import dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path

from psacc import settings

log = logging.getLogger(__name__)

ACCESS_MARGIN_S = 60
REMOTE_TTL_S = 890
REMOTE_KEEPALIVE_S = 6 * 3600
BACKOFF_S = (30, 120, 600, 1800)
OTP_BUDGET = 4  # codes per rolling 24 h
OTP_RETRY_S = (1800, 7200)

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
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        log.warning("PSA session file unreadable (%s)", type(exc).__name__)
        return None
    try:
        return _from_json(json.loads(text))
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
