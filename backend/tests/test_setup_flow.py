import base64
import hashlib
import logging
from datetime import datetime, timezone

import pytest
import requests

from psacc import settings, setup_flow, store
from psacc.api import SWAP_STOP_TIMEOUT_S
from psacc.gateway import PsaGateway
from psacc.psa.account import Account
from psacc.psa.otp import otp as otp_mod
from psacc.psa.otp.otp import ConfigException, OtpServerError
from psacc.psa.session import LoginRequired, Transient, _from_json, load_session, save_session, session_path
from psacc.psa.setup import app_decoder
from psacc.psa.setup.app_decoder import AppCredentials
from psacc.psa.setup.headless_oauth import HeadlessOAuthError
from tests.psa_fakes import FakeHttp, resp

CODE = "c" * 36  # PSA authorization codes are 36 characters long


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    monkeypatch.setattr(setup_flow, "_pending", None)
    store.init_db("sqlite://")


def creds(customer_id="AP-1", vehicles=None) -> AppCredentials:
    return AppCredentials(client_id="cid", client_secret="cs", realm="clientsB2CPeugeot", brand="AP",
                          country_code="PT", customer_id=customer_id,
                          user_vehicles=vehicles if vehicles is not None else
                          [{"vin": "VF3A", "short_label": "NOUVELLE e-208"}])


def token(access="acc", refresh="ref"):
    return resp(200, {"access_token": access, "refresh_token": refresh, "expires_in": 3600})


def vehicles(*refs):
    return resp(200, {"_embedded": {"vehicles": list(refs)}})


CAR_A = {"id": "ida", "vin": "VF3A", "brand": "PEUGEOT"}
CAR_B = {"id": "idb", "vin": "VF3B", "brand": "PEUGEOT", "label": "e-2008"}


def use_http(monkeypatch, script) -> FakeHttp:
    http = FakeHttp(script)
    monkeypatch.setattr(setup_flow, "_http", lambda: http)
    return http


def start(monkeypatch, credentials=None, code=CODE):
    """start_login with stubbed app credentials; the headless login hands back ``code`` (None: it fails)."""
    monkeypatch.setattr(setup_flow, "fetch_app_credentials", lambda *a: credentials or creds())
    if code is None:
        def fail(*a):
            raise HeadlessOAuthError("boom", "u", "<html>", [])
        monkeypatch.setattr(setup_flow, "get_oauth_code_headless", fail)
    else:
        monkeypatch.setattr(setup_flow, "get_oauth_code_headless", lambda *a: code)
    return setup_flow.start_login("com.psa.mym.mypeugeot", "a@b.pt", "pw", "PT")


def test_start_login_says_when_the_login_page_rejected_the_credentials(monkeypatch):
    monkeypatch.setattr(setup_flow, "fetch_app_credentials", lambda *a: creds())

    def rejected(*a):
        raise HeadlessOAuthError("Authentication failed: ['page text']", "u", "<html>", [], rejected=True)
    monkeypatch.setattr(setup_flow, "get_oauth_code_headless", rejected)
    result = setup_flow.start_login("com.psa.mym.mypeugeot", "a@b.pt", "pw", "PT")
    assert result.ok is False and result.manual_url  # the manual way stays open
    assert "recusou o email ou a palavra-passe" in result.error and "page text" not in result.error


def test_start_login_headless_failure_returns_manual_url_and_keeps_the_pending_login(monkeypatch):
    result = start(monkeypatch, code=None)
    assert result.ok is False and "HeadlessOAuthError" in result.error and "boom" not in result.error
    url = result.manual_url
    assert url.startswith("https://idpcvs.peugeot.com/am/oauth2/authorize?client_id=cid&")
    assert "redirect_uri=mymap%3A%2F%2Foauth2redirect%2Fpt" in url and "code_challenge_method=S256" in url
    assert setup_flow._pending.redirect_uri == "mymap://oauth2redirect/pt"
    assert not session_path().exists()  # nothing of a pending login on disk
    verifier = setup_flow._pending.code_verifier
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii")[:-1]
    assert f"code_challenge={challenge}&" in url
    http = use_http(monkeypatch, [token(), vehicles(CAR_A)])
    setup_flow.finish_login(CODE)  # the user finishes by hand with the code from the redirect
    body = http.calls[0][2]["data"]
    assert body == {"grant_type": "authorization_code", "code": CODE, "redirect_uri": "mymap://oauth2redirect/pt",
                    "code_verifier": verifier}
    assert load_session() is not None


def test_finish_login_without_start_raises():
    with pytest.raises(RuntimeError):
        setup_flow.finish_login(CODE)


def test_finish_login_checks_the_code_length_before_any_request(monkeypatch):
    start(monkeypatch, code=None)
    http = use_http(monkeypatch, [])
    with pytest.raises(ValueError, match="36"):
        setup_flow.finish_login("short")
    assert http.calls == []


def test_finish_login_writes_session_and_config(monkeypatch):
    http = use_http(monkeypatch, [token(), vehicles(CAR_A, CAR_B)])
    assert start(monkeypatch).ok
    data = load_session()
    assert (data.oauth_access, data.oauth_refresh) == ("acc", "ref")
    assert (data.client_id, data.client_secret, data.realm, data.brand, data.country_code, data.customer_id) == \
        ("cid", "cs", "clientsB2CPeugeot", "AP", "PT", "AP-1")
    assert data.vehicles == [{"vin": "VF3A", "id": "ida", "brand": "PEUGEOT", "label": "e-208"},  # from user info
                             {"vin": "VF3B", "id": "idb", "brand": "PEUGEOT", "label": "e-2008"}]
    assert data.otp is None and data.remote_refresh is None
    cfg = store.get_config()
    assert (cfg.vin, cfg.vins) == ("VF3A", ["VF3A", "VF3B"])
    assert http.calls[1][2]["headers"]["Authorization"] == "Bearer acc"
    assert setup_flow._pending is None


def test_finish_login_backfills_history_to_the_default_car(monkeypatch):
    store.add_battery_sample("x", datetime(2026, 1, 1, tzinfo=timezone.utc), 50, False)
    with store._session() as s:  # a row recorded before multi-car
        s.add(store.BatterySampleRow(at=datetime(2026, 1, 2, tzinfo=timezone.utc), soc=60, charging=False))
        s.commit()
    use_http(monkeypatch, [token(), vehicles(CAR_A, CAR_B)])
    assert start(monkeypatch).ok
    since = datetime(2025, 1, 1, tzinfo=timezone.utc)
    assert [b.soc for b in store.battery_samples("VF3A", since)] == [60]


OLD = {"client_id": "old-cid", "client_secret": "old-cs", "realm": "clientsB2CPeugeot", "brand": "AP",
       "country_code": "PT", "customer_id": "AP-1", "oauth_refresh": "old-ref", "oauth_access": "old-acc",
       "vehicles": [{"vin": "VF3A", "id": "old", "brand": "PEUGEOT", "label": "old"}],
       "remote_refresh": "rr", "remote_access": "ra", "remote_at": "2026-12-01T10:00:00+00:00",
       "otp": {"device_id": "dev", "Kiw": "k"}, "otp_used": ["2026-12-29T10:00:00+00:00"], "otp_rejections": 2,
       "otp_retry_at": "2026-12-31T10:00:00+00:00"}


def test_relogin_same_customer_keeps_otp_and_remote_tokens(monkeypatch):
    save_session(_from_json(OLD))
    use_http(monkeypatch, [token(), vehicles(CAR_A)])
    assert start(monkeypatch).ok
    data, old = load_session(), _from_json(OLD)
    for name in ("otp", "remote_refresh", "remote_access", "remote_at", "otp_used", "otp_rejections",
                 "otp_retry_at"):
        assert getattr(data, name) == getattr(old, name), name
    assert (data.client_id, data.client_secret, data.oauth_refresh) == ("cid", "cs", "ref")
    assert data.vehicles[0]["id"] == "ida"


def test_relogin_other_customer_drops_them(monkeypatch):
    save_session(_from_json(OLD))
    use_http(monkeypatch, [token(), vehicles(CAR_A)])
    assert start(monkeypatch, credentials=creds(customer_id="AP-2")).ok
    data = load_session()
    assert data.customer_id == "AP-2"
    assert (data.otp, data.remote_refresh, data.remote_access, data.remote_at) == (None, None, None, None)
    assert (data.otp_used, data.otp_rejections, data.otp_retry_at) == ([], 0, None)


def test_relogin_keeps_default_car(monkeypatch):
    cfg = store.get_config()
    cfg.vin, cfg.vins = "VF3B", ["VF3B", "VF3A"]
    store.save_config(cfg)
    use_http(monkeypatch, [token(), vehicles(CAR_A, CAR_B)])
    assert start(monkeypatch).ok
    cfg = store.get_config()
    assert (cfg.vin, cfg.vins) == ("VF3B", ["VF3B", "VF3A"])


def test_no_compatible_vehicle_raises_value_error(monkeypatch):
    save_session(_from_json(OLD))
    before = session_path().read_bytes()
    start(monkeypatch, code=None)
    use_http(monkeypatch, [token(), vehicles()])
    with pytest.raises(ValueError):
        setup_flow.finish_login(CODE)
    assert session_path().read_bytes() == before  # the old session stays usable
    assert setup_flow._pending is not None


@pytest.mark.parametrize("answer", [resp(400, {"error": "invalid_grant"}), resp(503, "down")])
def test_failed_finish_login_leaves_the_session_file_untouched(monkeypatch, answer):
    save_session(_from_json(OLD))
    before = session_path().read_bytes()
    start(monkeypatch, code=None)
    use_http(monkeypatch, [answer])
    with pytest.raises((LoginRequired, Transient)):
        setup_flow.finish_login(CODE)
    assert session_path().read_bytes() == before


def test_activate_otp_stores_state_resets_rejections_and_deletes_legacy_files(tmp_path, monkeypatch):
    save_session(_from_json(OLD))
    store.save_psa({"refresh_token": "legacy"})
    (tmp_path / "otp.bin").write_bytes(b"legacy")
    seen = []
    monkeypatch.setattr(setup_flow, "otp_activate",
                        lambda sms, pin, previous: seen.append((sms, pin, previous)) or {"device_id": "dev", "Kiw": 2})
    setup_flow.activate_otp("123456", "1234")
    assert seen == [("123456", "1234", OLD["otp"])]
    data = load_session()
    assert data.otp == {"device_id": "dev", "Kiw": 2}
    assert (data.otp_rejections, data.otp_retry_at) == (0, None)
    assert not (tmp_path / "psa.json").exists() and not (tmp_path / "otp.bin").exists()
    assert setup_flow.otp_ready()


@pytest.mark.parametrize("error", [ConfigException("x"), OtpServerError("ConnectionError")])
def test_failed_activate_otp_keeps_the_session_and_the_legacy_files(tmp_path, monkeypatch, error):
    save_session(_from_json(OLD))
    before = session_path().read_bytes()
    store.save_psa({"refresh_token": "legacy"})

    def fail(sms, pin, previous):
        raise error

    monkeypatch.setattr(setup_flow, "otp_activate", fail)
    with pytest.raises(type(error)):
        setup_flow.activate_otp("123456", "1234")
    assert session_path().read_bytes() == before and (tmp_path / "psa.json").exists()


def test_otp_ready_needs_a_session_with_an_activated_otp():
    assert setup_flow.otp_ready() is False
    save_session(_from_json({**OLD, "otp": None}))
    assert setup_flow.otp_ready() is False
    save_session(_from_json({**OLD, "otp": {}}))
    assert setup_flow.otp_ready() is False
    save_session(_from_json(OLD))
    assert setup_flow.otp_ready() is True


def test_request_sms_uses_access_token_and_raises_on_http_error(monkeypatch):
    save_session(_from_json({**OLD, "oauth_access": None}))  # no access token: refreshed (and saved) first
    http = use_http(monkeypatch, [token("fresh", "rotated"), resp(202)])
    setup_flow.request_sms()
    method, url, kw = http.calls[1]
    assert method == "POST"
    assert url == "https://api.groupe-psa.com/applications/cvs/v4/mobile/smsCode?client_id=old-cid"
    assert kw["headers"] == {"x-introspect-realm": "clientsB2CPeugeot", "accept": "application/hal+json",
                             "User-Agent": "okhttp/4.8.0", "Authorization": "Bearer fresh"}
    assert load_session().oauth_refresh == "rotated"
    use_http(monkeypatch, [resp(500, "nope")])
    with pytest.raises(setup_flow.SmsRequestError, match="HTTP 500"):
        setup_flow.request_sms()


def test_request_sms_saves_the_rotated_token_even_when_the_sms_request_fails(monkeypatch):
    save_session(_from_json({**OLD, "oauth_access": None}))
    use_http(monkeypatch, [token("fresh", "rotated"), resp(500)])
    with pytest.raises(setup_flow.SmsRequestError):
        setup_flow.request_sms()
    assert load_session().oauth_refresh == "rotated"


def test_request_sms_without_session_raises(monkeypatch):
    http = use_http(monkeypatch, [])
    with pytest.raises(RuntimeError):
        setup_flow.request_sms()
    assert http.calls == []


def test_legacy_psa_json_alone_means_not_configured(monkeypatch):
    built = stub_build(monkeypatch)
    store.save_psa({"refresh_token": "r", "client_id": "cid", "vehicles": [{"vin": "VF3A"}]})
    _set_default_vin("VF3A")
    assert setup_flow.load_gateways() is None
    assert setup_flow.otp_ready() is False
    assert built == []


def test_errors_never_carry_bodies_or_credentials(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    marks = ("MARK-EMAIL", "MARK-PASS", "MARK-BODY", "MARK-SMS", "MARK-PIN", "MARK-TOKEN", "MARK-SECRET")
    raised: list[str] = []

    def expect(exc_type, fn, *args):
        with pytest.raises(exc_type) as err:
            fn(*args)
        raised.append(str(err.value))

    # app credentials: the brand id login answers without a token, the user info call answers garbage
    class Apk:
        host_brandid_prod, site_code, culture, version = "https://brandid", "site", "pt-PT", "1"
        client_id, client_secret = "cid", "MARK-SECRET"

    monkeypatch.setattr(app_decoder, "get_content_from_apk", lambda filename, country: Apk())
    monkeypatch.setattr(app_decoder, "cert_paths", lambda: None)
    monkeypatch.setattr(app_decoder.requests, "post", lambda *a, **kw: resp(200, {"MARK-BODY": "MARK-TOKEN"}))
    expect(ConnectionError, app_decoder.fetch_app_credentials, "com.psa.mym.mypeugeot", "MARK-EMAIL", "MARK-PASS",
           "PT")
    answers = iter([resp(200, {"accessToken": "MARK-TOKEN"}), resp(500, "MARK-BODY MARK-EMAIL")])
    monkeypatch.setattr(app_decoder.requests, "post", lambda *a, **kw: next(answers))
    expect(ConnectionError, app_decoder.fetch_app_credentials, "com.psa.mym.mypeugeot", "MARK-EMAIL", "MARK-PASS",
           "PT")
    email, password = "MARK-" + "EMAIL", "MARK-" + "PASS"  # built, so a logged traceback's source lines lack them

    def leaky(*a, **kw):  # what requests raises: the URL, with the credentials in its query
        raise requests.ConnectionError(f"https://brandid/GetAccessToken?jsonRequest={email} {password}")

    monkeypatch.setattr(app_decoder.requests, "post", leaky)
    with pytest.raises(ConnectionError) as err:
        app_decoder.fetch_app_credentials("com.psa.mym.mypeugeot", email, password, "PT")
    raised.append(str(err.value))
    logging.getLogger("leak-check").error("raised", exc_info=err.value)  # as a caller logging the traceback would
    # login: the headless login fails with the credentials in its message, then the token endpoint answers garbage
    monkeypatch.setattr(setup_flow, "fetch_app_credentials",
                        lambda *a: AppCredentials("cid", "MARK-SECRET", "clientsB2CPeugeot", "AP", "PT", "AP-1", []))

    def headless(url, email, password, scheme):
        raise HeadlessOAuthError(f"{email} {password}", url, "<html>MARK-BODY</html>", [])

    monkeypatch.setattr(setup_flow, "get_oauth_code_headless", headless)
    result = setup_flow.start_login("com.psa.mym.mypeugeot", "MARK-EMAIL", "MARK-PASS", "PT")
    raised.append(result.error)
    use_http(monkeypatch, [resp(200, "MARK-BODY MARK-TOKEN")])
    expect(Transient, setup_flow.finish_login, "MARK-TOKEN" + "x" * 26)
    use_http(monkeypatch, [resp(400, {"error": "invalid_grant", "MARK-BODY": "MARK-TOKEN"})])
    expect(LoginRequired, setup_flow.finish_login, "MARK-TOKEN" + "x" * 26)
    use_http(monkeypatch, [resp(200, {"access_token": "MARK-TOKEN"}), resp(404, "MARK-BODY")])
    expect(requests.HTTPError, setup_flow.finish_login, "MARK-TOKEN" + "x" * 26)
    # SMS: the refresh hands out a token, the SMS endpoint fails with a body
    save_session(_from_json({**OLD, "client_secret": "MARK-SECRET", "oauth_refresh": "MARK-TOKEN",
                             "oauth_access": None}))
    use_http(monkeypatch, [token("MARK-TOKEN", "MARK-TOKEN"), resp(500, "MARK-BODY")])
    expect(setup_flow.SmsRequestError, setup_flow.request_sms)
    # OTP: the real activation, the OTP server refusing with its answer
    xml = '<?xml version="1.0"?><ActionSetup><err>MARK-BODY</err></ActionSetup>'
    monkeypatch.setattr(otp_mod.requests, "get", lambda *a, **kw: type("R", (), {"text": xml})())
    expect(ConfigException, setup_flow.activate_otp, "MARK-SMS", "MARK-PIN")

    def down(*a, **kw):
        raise requests.ConnectionError("MARK-BODY")

    monkeypatch.setattr(otp_mod.requests, "get", down)
    expect(OtpServerError, setup_flow.activate_otp, "MARK-SMS", "MARK-PIN")
    for mark in marks:
        assert mark not in caplog.text, mark
        for text in raised:
            assert mark not in text, (mark, text)


SESSION = {"client_id": "cid", "client_secret": "cs", "realm": "clientsB2CPeugeot", "brand": "peugeot",
           "country_code": "PT", "customer_id": "AP-1", "oauth_refresh": "r",
           "vehicles": [{"vin": "VF3A", "id": "ida", "brand": "PEUGEOT", "label": "e-208"},
                        {"vin": "VF3B", "id": "idb", "brand": "PEUGEOT", "label": "e-2008"}]}


class StubAccount:
    def __init__(self, data, notifier, auth_episode=None):
        self.data, self.notifier, self.auth_episode = data, notifier, auth_episode
        self.stops = 0

    def stop(self, timeout=5):
        self.stops += 1
        self.timeout = timeout


def stub_build(monkeypatch) -> list[StubAccount]:
    built: list[StubAccount] = []
    monkeypatch.setattr(setup_flow, "build_account",
                        lambda data, notifier=None, auth_episode=None:
                        built.append(StubAccount(data, notifier, auth_episode)) or built[-1])
    return built


def _set_default_vin(vin):
    cfg = store.get_config()
    cfg.vin = vin
    store.save_config(cfg)


def test_load_gateways_none_without_session_or_vin(monkeypatch):
    built = stub_build(monkeypatch)
    _set_default_vin("VF3A")
    assert setup_flow.load_gateways() is None  # no session file
    save_session(_from_json({**SESSION, "oauth_refresh": None}))
    assert setup_flow.load_gateways() is None
    save_session(_from_json({**SESSION, "vehicles": []}))
    assert setup_flow.load_gateways() is None
    save_session(_from_json(SESSION))
    _set_default_vin("")
    assert setup_flow.load_gateways() is None  # no default car configured
    assert built == []


def test_load_gateways_one_started_account_shared_by_every_car_default_first(monkeypatch):
    built = stub_build(monkeypatch)
    save_session(_from_json(SESSION))
    _set_default_vin("VF3B")
    notifier = object()
    gateways = setup_flow.load_gateways(notifier, auth_episode="login_required")
    assert list(gateways) == ["VF3B", "VF3A"]
    assert built[0].auth_episode == "login_required"  # carried over from the account this one replaces
    assert store.get_config().vins == ["VF3B", "VF3A"]  # stored from then on
    assert len(built) == 1 and built[0].notifier is notifier
    assert built[0].data.vehicles == SESSION["vehicles"]
    assert all(isinstance(g, PsaGateway) and g.account is built[0] and g.vin == vin for vin, g in gateways.items())


def test_load_gateways_builds_no_account_when_the_car_list_fails(monkeypatch):
    built = stub_build(monkeypatch)
    save_session(_from_json(SESSION))
    _set_default_vin("VF3A")

    def locked(data):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(setup_flow, "_car_vins", locked)
    with pytest.raises(RuntimeError):
        setup_flow.load_gateways()
    assert built == []


def test_load_gateways_stops_the_account_when_building_the_gateways_fails(monkeypatch):
    built = stub_build(monkeypatch)
    save_session(_from_json(SESSION))
    _set_default_vin("VF3A")

    def boom(account, vin):
        raise RuntimeError("boom")

    monkeypatch.setattr(setup_flow, "PsaGateway", boom)
    with pytest.raises(RuntimeError):
        setup_flow.load_gateways()
    assert len(built) == 1 and built[0].stops == 1
    assert built[0].timeout == SWAP_STOP_TIMEOUT_S  # as long as before a setup step


def test_load_gateways_skips_stored_vins_the_session_does_not_list(monkeypatch):
    built = stub_build(monkeypatch)
    save_session(_from_json(SESSION))
    cfg = store.get_config()
    cfg.vin, cfg.vins = "VF3A", ["VF3A", "VF3X"]
    store.save_config(cfg)
    assert list(setup_flow.load_gateways()) == ["VF3A"]
    assert store.get_config().vins == ["VF3A", "VF3X"]  # the stored config is not rewritten
    cfg.vin, cfg.vins = "VF3X", ["VF3X"]
    store.save_config(cfg)
    assert setup_flow.load_gateways() is None
    assert len(built) == 1  # no account for a session without any of the configured cars


def test_build_account_wires_one_clock_the_session_file_and_the_notifier(monkeypatch):
    from psacc.psa.otp.otp import generate_code

    monkeypatch.setattr(Account, "start", lambda self: None)  # no owner thread, no I/O
    sent = []
    data = _from_json(SESSION)
    account = setup_flow.build_account(data, notifier=lambda kind, msg: sent.append((kind, msg)),
                                       auth_episode="otp_required")
    assert account.auth_episode == "otp_required"
    session = account._session
    assert session.data is data
    assert session._clock is account._clock
    assert session._otp_code is generate_code
    assert account._rest.session is session and account._rest.http is session._http
    session._save(data)  # the save wrapper writes the session file while the account is not abandoned
    assert load_session() == data
    account._notifier("mqtt", "x")
    assert sent == [("mqtt", "x")]
    account.stop()


def test_stopped_account_sends_nothing_and_an_abandoned_one_never_saves(monkeypatch, caplog):
    monkeypatch.setattr(Account, "start", lambda self: None)
    http = FakeHttp([resp(200, {})])
    monkeypatch.setattr(setup_flow, "_http", lambda: http)
    data = _from_json(SESSION)
    account = setup_flow.build_account(data)
    session = account._session
    session._http("GET", "https://x")
    assert len(http.calls) == 1
    account.stop()
    with pytest.raises(requests.ConnectionError):
        session._http("GET", "https://x")
    assert len(http.calls) == 1  # nothing sent once stopping
    data.oauth_refresh = "in-flight"
    session._save(data)  # a job that finishes within the join still saves
    assert load_session().oauth_refresh == "in-flight"
    account.abandoned.set()
    before = session_path().read_bytes()
    data.oauth_refresh = "stale"
    session._save(data)
    session._save(data)
    assert session_path().read_bytes() == before
    assert sum("abandoned" in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING) == 1


def test_in_flight_refresh_that_ends_within_the_join_is_still_saved(monkeypatch):
    import threading

    from psacc.psa.constants import realm_info
    from psacc.psa.session import utcnow
    from tests.psa_fakes import FakeMqtt, HandlerHttp

    entered, release = threading.Event(), threading.Event()
    oauth_url = realm_info["clientsB2CPeugeot"]["oauth_url"]

    def handler(method, url, kw):
        assert url == oauth_url, url
        entered.set()
        release.wait(5)
        return token("a2", "r2")

    monkeypatch.setattr(setup_flow, "_http", lambda: HandlerHttp(handler))
    monkeypatch.setattr(setup_flow, "MqttLink", FakeMqtt)
    now = utcnow()
    data = _from_json({**SESSION, "oauth_access": "a1", "remote_access": "ra", "remote_refresh": "rr"})
    data.oauth_expires_at, data.remote_at = now.replace(year=now.year + 1), now  # nothing due at start
    save_session(data)
    account = setup_flow.build_account(load_session())
    session = account._session

    def refresh():
        session.invalidate_access()
        return session.access_token()

    caller = threading.Thread(target=account.call, args=(refresh,), kwargs={"timeout": 10})
    caller.start()
    assert entered.wait(5)
    result = []
    stopper = threading.Thread(target=lambda: result.append(account.stop(timeout=5)))
    stopper.start()
    threading.Timer(0.2, release.set).start()
    stopper.join(10)
    caller.join(10)
    assert result == [True]
    assert load_session().oauth_refresh == "r2"


def test_request_sms_refreshes_once_on_401(monkeypatch):
    save_session(_from_json(OLD))  # stored access token "old-acc", no expiry: used as it is
    http = use_http(monkeypatch, [resp(401), token("fresh", "rotated"), resp(202)])
    setup_flow.request_sms()
    assert [c[2]["headers"]["Authorization"] for c in http.calls if c[1].startswith(setup_flow.SMS_URL)] == \
        ["Bearer old-acc", "Bearer fresh"]
    assert load_session().oauth_refresh == "rotated"
    use_http(monkeypatch, [resp(401), token("fresh2", "rotated2"), resp(401)])
    with pytest.raises(setup_flow.SmsRequestError, match="HTTP 401"):
        setup_flow.request_sms()


def test_headless_login_with_psa_unreachable_says_so(monkeypatch):
    use_http(monkeypatch, [resp(503, "down")])
    result = start(monkeypatch)
    assert result.ok is False and result.manual_url
    assert result.error == "Não foi possível contactar a PSA. Tente novamente dentro de alguns minutos."
