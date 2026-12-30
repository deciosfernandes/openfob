"""PSA login / OTP setup steps shared by the CLI spike and the API."""
import logging
from dataclasses import dataclass

import requests

from psacc import store
from psacc.gateway import PsaGateway
from psacc.i18n import t
from psacc.psa.account import Account, Notifier
from psacc.psa.mqtt import MqttLink
from psacc.psa.otp.otp import generate_code, load_otp, new_otp_session
from psacc.psa.rest import PsaRest
from psacc.psa.session import Session, SessionData, load_session, save_session, utcnow
from psacc.psa.setup.app_decoder import InitialSetup
from psacc.psa.setup.headless_oauth import get_oauth_code_headless
from psacc.psa_client import PSAClient

logger = logging.getLogger(__name__)

_pending: InitialSetup | None = None  # login started, waiting for the OAuth code


@dataclass(frozen=True)
class LoginResult:
    ok: bool
    manual_url: str | None = None
    error: str | None = None


def start_login(app_name: str, email: str, password: str, country: str) -> LoginResult:
    """Try the headless OAuth login; on failure hand back the URL for the user to finish by hand."""
    global _pending
    try:
        _pending = InitialSetup(app_name, email, password, country)
    except Exception as ex:  # message may embed response bodies, keep only the type
        logger.error("InitialSetup failed: %s", type(ex).__name__)
        return LoginResult(ok=False, error=t("setup.login_setup_failed", error=type(ex).__name__))
    manager = _pending.psacc.manager
    auth_url = manager.generate_redirect_url()
    scheme = manager.redirect_uri.split("://")[0]
    try:
        code = get_oauth_code_headless(auth_url, email, password, scheme)
        finish_login(code)
    except Exception as ex:  # messages may embed page/response bodies or credentials: keep only the type
        logger.warning("headless oauth failed: %s", type(ex).__name__)
        return LoginResult(ok=False, manual_url=auth_url, error=t("setup.headless_failed", error=type(ex).__name__))
    return LoginResult(ok=True)


def finish_login(code: str) -> None:
    global _pending
    if _pending is None:
        raise RuntimeError("no login in progress")
    client = _pending.connect(code)
    store.save_psa(client.to_dict())
    cfg = store.get_config()
    vins = [car.vin for car in client.vehicles_list]
    cfg.vin = cfg.vin if cfg.vin in vins else vins[0]  # a re-login keeps the default car
    cfg.vins = [cfg.vin, *(v for v in vins if v != cfg.vin)]
    store.save_config(cfg)
    store.backfill_vin(cfg.vin)  # history from before multi-car belongs to the default car
    _pending = None


def _stored_client() -> PSAClient:
    data = store.get_psa()
    if data is None:
        raise RuntimeError("PSA account not configured")
    return PSAClient.from_dict(data)


def request_sms() -> None:
    client = _stored_client()
    try:
        client.remote_client.get_sms_otp_code()
    finally:
        store.save_psa(client.to_dict())  # the access-token refresh rotated the refresh token


def activate_otp(sms_code: str, pin: str) -> None:
    new_otp_session(sms_code, pin, load_otp())


def _car_vins(data: SessionData) -> list[str]:
    """The account's cars, default first. Before multi-car only the default vin was stored: the others come from
    the vehicle list saved with the account session (and are stored from then on)."""
    cfg = store.get_config()
    if not cfg.vins:
        others = (v["vin"] for v in data.vehicles if isinstance(v.get("vin"), str) and v["vin"] != cfg.vin)
        cfg.vins = [cfg.vin, *others]
        store.save_config(cfg)
    return cfg.vins


def build_account(data: SessionData, notifier: Notifier | None = None) -> Account:
    """The started account owner for a stored session: one HTTP session, one clock, one MQTT link."""
    http = requests.Session().request
    clock = utcnow  # the same clock for the session and the account
    session = Session(data, http, clock=clock, save=save_session, otp_code=generate_code)
    account: Account | None = None
    link = MqttLink(lambda: account.on_mqtt_connect(), lambda rc: account.on_mqtt_disconnect(rc),
                    lambda topic, payload: account.on_mqtt_message(topic, payload))  # paho calls them after start()
    account = Account(session, PsaRest(session, http), link, clock=clock, notifier=notifier)
    account.start()
    return account


def load_gateways(notifier: Notifier | None = None) -> dict[str, PsaGateway] | None:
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
    account = build_account(data, notifier)
    try:
        return {vin: PsaGateway(account, vin) for vin in vins}
    except BaseException:
        account.stop()  # a started owner nobody references would keep talking to PSA
        raise
