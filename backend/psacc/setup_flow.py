"""PSA login / OTP setup steps used by the API."""
import base64
import hashlib
import logging
import secrets
from dataclasses import dataclass
from typing import Tuple
from urllib.parse import quote

import requests

from psacc import settings, store
from psacc.api import SWAP_STOP_TIMEOUT_S
from psacc.gateway import PsaGateway
from psacc.i18n import t
from psacc.psa.account import Account, Notifier
from psacc.psa.constants import AUTHORIZE_SERVICE, realm_info
from psacc.psa.mqtt import MqttLink
from psacc.psa.otp.otp import ConfigException, generate_code
from psacc.psa.otp.otp import activate as otp_activate
from psacc.psa.rest import PsaRest
from psacc.psa.session import SCOPE, Http, Session, SessionData, Transient, load_session, save_session, utcnow
from psacc.psa.setup.app_decoder import AppCredentials, fetch_app_credentials
from psacc.psa.setup.headless_oauth import get_oauth_code_headless

logger = logging.getLogger(__name__)

TIMEOUT_IN_S = 10
SMS_URL = "https://api.groupe-psa.com/applications/cvs/v4/mobile/smsCode?client_id="
# kept across a re-login of the same PSA customer: the remote (MQTT) side and the OTP do not depend on the login
_KEPT_ON_RELOGIN = ("otp", "remote_refresh", "remote_access", "remote_at", "otp_used", "otp_rejections",
                    "otp_retry_at")


@dataclass(frozen=True)
class LoginResult:
    ok: bool
    manual_url: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class _PendingLogin:
    """A login waiting for its OAuth code; only in memory until finish_login succeeds."""

    creds: AppCredentials
    code_verifier: str
    redirect_uri: str


class SmsRequestError(Exception):
    """PSA refused the SMS code request (the message carries the HTTP status only)."""


_pending: _PendingLogin | None = None  # login started, waiting for the OAuth code


def _http() -> Http:
    return requests.Session().request


def generate_sha256_pkce(length: int) -> Tuple[str, str]:
    if not (43 <= length <= 128):
        raise ValueError("Invalid length: %d" % length)
    verifier = secrets.token_urlsafe(length)
    encoded = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest())
    challenge = encoded.decode('ascii')[:-1]
    return verifier, challenge


def _redirect_uri(realm: str, country_code: str) -> str:
    return realm_info[realm]["scheme"] + "://oauth2redirect/" + country_code.lower()


def _authorize_url(client_id: str, realm: str, redirect_uri: str, code_challenge: str) -> str:
    """The URL oauth2_client's ``generate_authorize_url`` builds, with the PKCE challenge."""
    parameters = dict(client_id=client_id, redirect_uri=redirect_uri, response_type='code', scope=SCOPE,
                      state=secrets.token_urlsafe(16), code_challenge=code_challenge, code_challenge_method="S256")
    return '%s?%s' % (AUTHORIZE_SERVICE[realm],
                      '&'.join('%s=%s' % (k, quote(v, safe='~()*!.\'')) for k, v in parameters.items()))


def start_login(app_name: str, email: str, password: str, country: str) -> LoginResult:
    """Try the headless OAuth login; on failure hand back the URL for the user to finish by hand."""
    global _pending
    try:
        creds = fetch_app_credentials(app_name, email, password, country)
    except Exception as ex:  # message may embed response bodies, keep only the type
        logger.error("fetching the app credentials failed: %s", type(ex).__name__)
        return LoginResult(ok=False, error=t("setup.login_setup_failed", error=type(ex).__name__))
    redirect_uri = _redirect_uri(creds.realm, creds.country_code)
    verifier, challenge = generate_sha256_pkce(64)
    auth_url = _authorize_url(creds.client_id, creds.realm, redirect_uri, challenge)
    _pending = _PendingLogin(creds, verifier, redirect_uri)
    scheme = redirect_uri.split("://")[0]
    try:
        code = get_oauth_code_headless(auth_url, email, password, scheme)
        finish_login(code)
    except Exception as ex:  # messages may embed page/response bodies or credentials: keep only the type
        logger.warning("headless oauth failed: %s", type(ex).__name__)
        error = (t("setup.psa_unreachable") if isinstance(ex, Transient)
                 else t("setup.login_rejected") if getattr(ex, "rejected", False)
                 else t("setup.headless_failed", error=type(ex).__name__))
        return LoginResult(ok=False, manual_url=auth_url, error=error)
    return LoginResult(ok=True)


def _labels(user_vehicles: list[dict]) -> dict[str, str]:
    """Short model names from the user info, e.g. "NOUVELLE e-208" -> "e-208" (drops new, nouvelle, neu...)."""
    return {v["vin"]: v["short_label"].split(" ")[-1] for v in user_vehicles
            if isinstance(v.get("vin"), str) and isinstance(v.get("short_label"), str)}


def finish_login(code: str) -> None:
    """Spend the OAuth code, list the cars, then write the session file and the car list. Nothing is written
    before every step succeeded: a failure leaves an existing session file as it was."""
    global _pending
    pending = _pending
    if pending is None:
        raise RuntimeError("no login in progress")
    if len(code) != 36:
        raise ValueError(f"Invalid code length: {len(code)} (expected 36)")
    c = pending.creds
    data = SessionData(client_id=c.client_id, client_secret=c.client_secret, realm=c.realm, brand=c.brand,
                       country_code=c.country_code, customer_id=c.customer_id)
    http = _http()
    session = Session(data, http, clock=utcnow, save=lambda _: None)  # saved once, at the end
    session.login_with_code(code, pending.code_verifier, pending.redirect_uri)
    refs = PsaRest(session, http).vehicles()
    if not refs:
        raise ValueError("No vehicle in your account is compatible with this API, you vehicle is probably too old...")
    labels = _labels(c.user_vehicles)
    data.vehicles = [{"vin": r.vin, "id": r.id, "brand": r.brand,
                      "label": r.label if r.label and r.label != "unknown" else labels.get(r.vin)} for r in refs]
    previous = load_session()
    if previous is not None and previous.customer_id == data.customer_id:
        for name in _KEPT_ON_RELOGIN:
            setattr(data, name, getattr(previous, name))
    save_session(data)
    logger.info("PSA login ok: %d vehicle(s)", len(refs))
    cfg = store.get_config()
    vins = [r.vin for r in refs]
    cfg.vin = cfg.vin if cfg.vin in vins else vins[0]  # a re-login keeps the default car
    cfg.vins = [cfg.vin, *(v for v in vins if v != cfg.vin)]
    store.save_config(cfg)
    store.backfill_vin(cfg.vin)  # history from before multi-car belongs to the default car
    _pending = None


def _stored_session(http: Http) -> Session:
    """A short-lived session on the stored file for one setup step (no account owner runs meanwhile)."""
    data = load_session()
    if data is None:
        raise RuntimeError("PSA account not configured")
    return Session(data, http, clock=utcnow, save=save_session, otp_code=generate_code)


def request_sms() -> None:
    """Ask PSA to send the SMS code of the OTP activation (a refreshed token is saved before it is used)."""
    http = _http()
    session = _stored_session(http)
    data = session.data
    for attempt in range(2):
        headers = {"x-introspect-realm": data.realm, "accept": "application/hal+json",
                   "User-Agent": "okhttp/4.8.0", "Authorization": f"Bearer {session.access_token()}"}
        res = http("POST", SMS_URL + data.client_id, headers=headers, timeout=TIMEOUT_IN_S)
        logger.info("SMS code request: HTTP %s", res.status_code)
        if res.status_code != requests.codes.unauthorized or attempt:
            break
        session.invalidate_access()  # like PsaRest.get: refresh the access token once and retry
    if not res.ok:
        logger.error("SMS code request failed: HTTP %s", res.status_code)  # never the body
        raise SmsRequestError(f"SMS request failed: HTTP {res.status_code}")


def activate_otp(sms_code: str, pin: str) -> None:
    """Activate a new OTP with the SMS code and PIN, store it in the session, then drop the legacy files.

    ConfigException: wrong SMS code or PIN (or an unusable answer); OtpServerError: the OTP server failed."""
    session = _stored_session(_http())
    try:
        state = otp_activate(sms_code, pin, previous=session.data.otp)
    except ConfigException:  # its message can carry the OTP server's answer
        raise ConfigException("OTP activation refused") from None
    session.otp_activated(state)
    for legacy in (store._psa_path(), settings.DATA_DIR / "otp.bin"):  # the old layer's account and OTP files
        legacy.unlink(missing_ok=True)


def otp_ready() -> bool:
    """The session file holds an activated OTP state (no I/O with PSA)."""
    data = load_session()
    return data is not None and bool(data.otp)


def _car_vins(data: SessionData) -> list[str]:
    """The account's cars, default first. Before multi-car only the default vin was stored: the others come from
    the vehicle list saved with the account session (and are stored from then on)."""
    cfg = store.get_config()
    if not cfg.vins:
        others = (v["vin"] for v in data.vehicles if isinstance(v.get("vin"), str) and v["vin"] != cfg.vin)
        cfg.vins = [cfg.vin, *others]
        store.save_config(cfg)
    return cfg.vins


def build_account(data: SessionData, notifier: Notifier | None = None, auth_episode: str | None = None) -> Account:
    """The started account owner for a stored session: one HTTP session, one clock, one MQTT link; it starts from
    ``auth_episode``, the auth state the account it replaces had last alerted."""
    real_http = _http()
    clock = utcnow  # the same clock for the session and the account
    account: Account | None = None
    warned = []

    def http(method: str, url: str, **kw) -> requests.Response:
        if account.stopping.is_set():  # nothing new goes out once stop() was asked; an in-flight one may finish
            raise requests.ConnectionError("account stopped")
        return real_http(method, url, **kw)

    def save(d: SessionData) -> None:
        if account.abandoned.is_set():  # an owner that outlived stop() never writes the session file again
            if not warned:
                warned.append(True)
                logger.warning("PSA account abandoned after stop: its session save is dropped")
            return
        save_session(d)

    session = Session(data, http, clock=clock, save=save, otp_code=generate_code)
    link = MqttLink(lambda: account.on_mqtt_connect(), lambda rc: account.on_mqtt_disconnect(rc),
                    lambda topic, payload: account.on_mqtt_message(topic, payload))  # paho calls them after start()
    account = Account(session, PsaRest(session, http), link, clock=clock, notifier=notifier,
                      auth_episode=auth_episode)
    account.start()
    return account


def load_gateways(notifier: Notifier | None = None,
                  auth_episode: str | None = None) -> dict[str, PsaGateway] | None:
    """One gateway per car of the account, sharing one account owner (default car first); None without a usable
    session (no file, no refresh token, no car), without a default car, or when none of the stored cars is in the
    session."""
    data, cfg = load_session(), store.get_config()
    if data is None or not data.oauth_refresh or not data.vehicles or not cfg.vin:
        return None
    listed = {v.get("vin") for v in data.vehicles}
    vins = [vin for vin in _car_vins(data) if vin in listed]  # a stored car the session does not list: no gateway
    if not vins:
        return None
    account = build_account(data, notifier, auth_episode)
    try:
        return {vin: PsaGateway(account, vin) for vin in vins}
    except BaseException:
        account.stop(SWAP_STOP_TIMEOUT_S)  # a started owner nobody references would keep talking to PSA
        raise
