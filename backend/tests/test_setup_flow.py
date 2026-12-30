from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from psacc import settings, setup_flow, store
from psacc.gateway import PsaGateway
from psacc.psa.account import Account
from psacc.psa.session import _from_json, save_session
from psacc.psa.setup.headless_oauth import HeadlessOAuthError


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    monkeypatch.setattr(setup_flow, "_pending", None)
    store.init_db("sqlite://")


def fake_setup(monkeypatch):
    client = MagicMock()
    client.to_dict.return_value = {"refresh_token": "r", "vehicles": []}
    client.get_vehicles.return_value = []
    car = MagicMock(vin="VF3TEST")
    client.vehicles_list = [car]
    setup = MagicMock()
    setup.psacc.manager.generate_redirect_url.return_value = "https://auth.example/authorize"
    setup.psacc.manager.redirect_uri = "mymap://oauth2redirect/pt"
    setup.connect.return_value = client
    monkeypatch.setattr(setup_flow, "InitialSetup", MagicMock(return_value=setup))
    return setup


def test_start_login_headless_success_saves_psa(monkeypatch):
    setup = fake_setup(monkeypatch)
    headless = MagicMock(return_value="CODE123")
    monkeypatch.setattr(setup_flow, "get_oauth_code_headless", headless)
    result = setup_flow.start_login("com.psa.mym.mypeugeot", "a@b.pt", "pw", "PT")
    assert result == setup_flow.LoginResult(ok=True, manual_url=None, error=None)
    headless.assert_called_once_with("https://auth.example/authorize", "a@b.pt", "pw", "mymap")
    setup.connect.assert_called_once_with("CODE123")
    assert store.get_psa() == {"refresh_token": "r", "vehicles": []}
    assert store.get_config().vin == "VF3TEST"


def test_start_login_headless_failure_returns_manual_url(monkeypatch):
    setup = fake_setup(monkeypatch)
    monkeypatch.setattr(setup_flow, "get_oauth_code_headless",
                        MagicMock(side_effect=HeadlessOAuthError("boom", "u", "<html>", [])))
    result = setup_flow.start_login("com.psa.mym.mypeugeot", "a@b.pt", "pw", "PT")
    assert result.ok is False
    assert result.manual_url == "https://auth.example/authorize"
    assert "HeadlessOAuthError" in result.error
    assert "boom" not in result.error
    assert store.get_psa() is None
    # the user finishes manually with the code from the redirect
    monkeypatch.setattr(setup_flow, "_pending", setup)
    setup_flow.finish_login("MANUAL")
    setup.connect.assert_called_once_with("MANUAL")
    assert store.get_psa() is not None


def test_finish_login_without_start_raises():
    with pytest.raises(RuntimeError):
        setup_flow.finish_login("x")


SESSION = {"client_id": "cid", "client_secret": "cs", "realm": "clientsB2CPeugeot", "brand": "peugeot",
           "country_code": "PT", "customer_id": "AP-1", "oauth_refresh": "r",
           "vehicles": [{"vin": "VF3A", "id": "ida", "brand": "PEUGEOT", "label": "e-208"},
                        {"vin": "VF3B", "id": "idb", "brand": "PEUGEOT", "label": "e-2008"}]}


class StubAccount:
    def __init__(self, data, notifier):
        self.data, self.notifier = data, notifier
        self.stops = 0

    def stop(self, timeout=5):
        self.stops += 1


def stub_build(monkeypatch) -> list[StubAccount]:
    built: list[StubAccount] = []
    monkeypatch.setattr(setup_flow, "build_account",
                        lambda data, notifier=None: built.append(StubAccount(data, notifier)) or built[-1])
    return built


def _set_default_vin(vin):
    cfg = store.get_config()
    cfg.vin = vin
    store.save_config(cfg)


def test_load_gateways_none_without_a_usable_session(monkeypatch):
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
    gateways = setup_flow.load_gateways(notifier)
    assert list(gateways) == ["VF3B", "VF3A"]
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
    from psacc.psa.session import save_session as real_save

    monkeypatch.setattr(Account, "start", lambda self: None)  # no owner thread, no I/O
    sent = []
    data = _from_json(SESSION)
    account = setup_flow.build_account(data, notifier=lambda kind, msg: sent.append((kind, msg)))
    session = account._session
    assert session.data is data
    assert session._clock is account._clock
    assert session._save is real_save and session._otp_code is generate_code
    assert account._rest.session is session and account._rest.http is session._http
    account._notifier("mqtt", "x")
    assert sent == [("mqtt", "x")]
    account.stop()


def test_request_sms_on_stored_client_refreshes_access_token_first(monkeypatch):
    """R8: a client rebuilt from the stored dict has a refresh token but no access token (no session)."""
    from psacc.psa.oauth import OpenIdCredentialManager

    store.save_psa({"refresh_token": "stored-refresh", "client_id": "cid", "client_secret": "cs",
                    "remote_refresh_token": None, "customer_id": "AP-1", "realm": "clientsB2CPeugeot",
                    "country_code": "PT", "brand": None, "vehicles": []})
    refreshes, posts = [], []

    def fake_refresh(self):  # stands in for the token endpoint: never contact PSA
        refreshes.append(self.refresh_token)
        self._access_token = "fresh-access"

    def fake_post(self, url, **kwargs):
        posts.append((url, self.headers.get("Authorization")))
        return MagicMock(ok=True, status_code=202)

    monkeypatch.setattr(OpenIdCredentialManager, "_refresh_token", fake_refresh)
    monkeypatch.setattr("requests.Session.post", fake_post)
    setup_flow.request_sms()
    assert refreshes == ["stored-refresh"]
    assert len(posts) == 1 and "smsCode" in posts[0][0] and posts[0][1] == "Bearer fresh-access"


def test_request_sms_without_access_token_and_failed_refresh_raises(monkeypatch):
    from psacc.psa.oauth import OpenIdCredentialManager
    from psacc.psa.RemoteClient import RemoteException

    store.save_psa({"refresh_token": "stored-refresh", "client_id": "cid", "client_secret": "cs",
                    "remote_refresh_token": None, "customer_id": "AP-1", "realm": "clientsB2CPeugeot",
                    "country_code": "PT", "brand": None, "vehicles": []})
    monkeypatch.setattr(OpenIdCredentialManager, "refresh_token_now", lambda self: False)
    post = MagicMock()
    monkeypatch.setattr("requests.Session.post", post)
    with pytest.raises(RemoteException, match="no PSA access token"):
        setup_flow.request_sms()
    post.assert_not_called()


STORED = {"refresh_token": "stored-refresh", "client_id": "cid", "client_secret": "cs",
          "remote_refresh_token": "stored-remote", "customer_id": "AP-1", "realm": "clientsB2CPeugeot",
          "country_code": "PT", "brand": None, "vehicles": []}


@pytest.mark.parametrize("post_ok", [True, False])
def test_request_sms_persists_rotated_tokens(monkeypatch, post_ok):
    """PSA rotates the refresh token on refresh: the new one must be stored even if the SMS request fails."""
    from psacc.psa.oauth import OpenIdCredentialManager

    store.save_psa(STORED)

    def fake_refresh(self):
        self.refresh_token = "rotated-refresh"
        self._access_token = "fresh-access"
        return True

    monkeypatch.setattr(OpenIdCredentialManager, "refresh_token_now", fake_refresh)
    monkeypatch.setattr("requests.Session.post",
                        lambda self, url, **kw: MagicMock(ok=post_ok, status_code=202 if post_ok else 500))
    if post_ok:
        setup_flow.request_sms()
    else:
        with pytest.raises(Exception):
            setup_flow.request_sms()
    assert store.get_psa()["refresh_token"] == "rotated-refresh"


def test_finish_login_stores_every_car_and_backfills_history(monkeypatch):
    setup = fake_setup(monkeypatch)
    setup.connect.return_value.vehicles_list = [MagicMock(vin="VF3A"), MagicMock(vin="VF3B")]
    store.add_battery_sample("x", datetime(2026, 1, 1, tzinfo=timezone.utc), 50, False)
    with store._session() as s:  # a row recorded before multi-car
        s.add(store.BatterySampleRow(at=datetime(2026, 1, 2, tzinfo=timezone.utc), soc=60, charging=False))
        s.commit()
    monkeypatch.setattr(setup_flow, "get_oauth_code_headless", MagicMock(return_value="CODE"))
    assert setup_flow.start_login("com.psa.mym.mypeugeot", "a@b.pt", "pw", "PT").ok
    cfg = store.get_config()
    assert (cfg.vin, cfg.vins) == ("VF3A", ["VF3A", "VF3B"])
    since = datetime(2025, 1, 1, tzinfo=timezone.utc)
    assert [b.soc for b in store.battery_samples("VF3A", since)] == [60]
