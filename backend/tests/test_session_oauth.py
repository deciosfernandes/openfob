import logging
from datetime import datetime, timedelta, timezone

import pytest
import requests

from psacc.psa.session import BACKOFF_S, LoginRequired, Session, Transient
from tests.psa_fakes import FakeClock, FakeHttp, make_session_data, resp

T0 = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
GOOD = {"access_token": "a2", "refresh_token": "r2", "expires_in": 3600}


def build(script, clock=None, **data):
    saved: list = []
    http = FakeHttp(script)
    clock = clock or FakeClock(T0)
    data.setdefault("oauth_refresh", "r1")
    return Session(make_session_data(**data), http, clock, save=saved.append), http, saved, clock


def test_refresh_saves_before_returning():
    s, http, saved, _ = build([resp(200, GOOD)])
    assert s.access_token() == "a2"
    assert saved[-1].oauth_refresh == "r2" and saved[-1].oauth_access == "a2"
    assert saved[-1].oauth_expires_at == T0 + timedelta(seconds=3600)


def test_request_shape():
    s, http, _, _ = build([resp(200, GOOD)])
    s.access_token()
    method, url, kw = http.calls[0]
    assert (method, url) == ("POST", "https://idpcvs.peugeot.com/am/oauth2/access_token")
    assert kw["auth"] == ("cid", "secret") and kw["timeout"] == 20
    assert kw["data"] == {"grant_type": "refresh_token", "scope": "openid profile", "refresh_token": "r1"}


def test_save_failure_propagates_and_token_not_returned():
    def boom(_):
        raise OSError("disk full")

    s = Session(make_session_data(oauth_refresh="r1"), FakeHttp([resp(200, GOOD)]), FakeClock(T0), save=boom)
    with pytest.raises(OSError):
        s.access_token()


def test_valid_token_makes_no_request():
    s, http, _, _ = build([], oauth_access="a1", oauth_expires_at=T0 + timedelta(minutes=10))
    assert s.access_token() == "a1"
    assert http.calls == []


def test_expiring_within_margin_refreshes():
    s, http, _, _ = build([resp(200, GOOD)], oauth_access="a1", oauth_expires_at=T0 + timedelta(seconds=30))
    assert s.access_token() == "a2"
    assert len(http.calls) == 1


def test_invalidate_forces_refresh():
    s, http, _, _ = build([resp(200, GOOD)], oauth_access="a1", oauth_expires_at=T0 + timedelta(minutes=10))
    s.invalidate_access()
    assert s.access_token() == "a2"
    assert len(http.calls) == 1


def test_response_without_refresh_token_keeps_previous():
    s, _, saved, _ = build([resp(200, {"access_token": "a2", "expires_in": 3600})])
    s.access_token()
    assert saved[-1].oauth_refresh == "r1"


def test_response_without_expires_in_is_valid_until_401():
    s, http, saved, _ = build([resp(200, {"access_token": "a2", "refresh_token": "r2"})])
    assert s.access_token() == "a2"
    assert saved[-1].oauth_expires_at is None
    assert s.access_token() == "a2"
    assert len(http.calls) == 1


@pytest.mark.parametrize("failure", [requests.ConnectionError(), requests.Timeout(), resp(503, "x"),
                                     resp(429, "{}"), resp(200, "<html>")])
def test_passing_errors_are_transient_and_keep_tokens(failure):
    s, _, saved, _ = build([failure])
    with pytest.raises(Transient):
        s.access_token()
    assert s.data.oauth_refresh == "r1" and saved == []


def test_transient_backs_off_30s_2min_10min_30min():
    s, http, _, clock = build([requests.Timeout()] * 5 + [resp(200, GOOD)])
    delays = []
    for _ in range(5):
        with pytest.raises(Transient) as err:
            s.access_token()
        retry_at = err.value.retry_at
        delays.append((retry_at - clock()).total_seconds())
        calls = len(http.calls)
        clock.advance(delays[-1] - 1)  # still backing off: same retry_at, no HTTP
        with pytest.raises(Transient) as again:
            s.access_token()
        assert again.value.retry_at == retry_at and len(http.calls) == calls
        clock.advance(1)
    assert delays == [30, 120, 600, 1800, 1800] == list(BACKOFF_S) + [BACKOFF_S[-1]]
    assert s.access_token() == "a2"


def test_success_resets_backoff():
    s, _, _, clock = build([requests.Timeout(), resp(200, GOOD), requests.Timeout()])
    with pytest.raises(Transient):
        s.access_token()
    clock.advance(30)
    s.access_token()
    s.invalidate_access()
    with pytest.raises(Transient) as err:
        s.access_token()
    assert (err.value.retry_at - clock()).total_seconds() == 30


def test_invalid_grant_is_login_required_and_sticky():
    s, http, saved, _ = build([resp(400, {"error": "invalid_grant", "error_description": "expired"})])
    with pytest.raises(LoginRequired):
        s.access_token()
    with pytest.raises(LoginRequired):
        s.access_token()
    assert len(http.calls) == 1 and saved == []


def test_401_with_error_field_is_login_required():
    s, _, _, _ = build([resp(401, {"error": "invalid_client"})])
    with pytest.raises(LoginRequired):
        s.access_token()


def test_login_with_code_clears_login_required_and_saves():
    s, http, saved, _ = build([resp(400, {"error": "invalid_grant"}), resp(200, GOOD)])
    with pytest.raises(LoginRequired):
        s.access_token()
    s.login_with_code("code", "verifier", "mymap://oauth2redirect/pt")
    assert http.calls[1][2]["data"] == {"grant_type": "authorization_code", "code": "code",
                                        "redirect_uri": "mymap://oauth2redirect/pt", "code_verifier": "verifier"}
    assert saved[-1].oauth_refresh == "r2"
    assert s.access_token() == "a2"
    assert len(http.calls) == 2


def test_login_with_code_errors():
    s, _, _, _ = build([requests.Timeout(), resp(400, {"error": "invalid_grant"})])
    with pytest.raises(Transient):
        s.login_with_code("c", "v", "u")
    with pytest.raises(LoginRequired):
        s.login_with_code("c", "v", "u")


def test_log_lines_never_contain_tokens(caplog):
    caplog.set_level(logging.INFO)
    s, _, _, clock = build([resp(200, GOOD), resp(400, {"error": "invalid_grant", "error_description": "gone"})])
    s.access_token()
    s.invalidate_access()
    with pytest.raises(LoginRequired):
        s.access_token()
    for secret in ("r1", "a2", "r2"):
        assert secret not in caplog.text
    assert "invalid_grant" in caplog.text


def test_rejected_code_is_not_sticky_and_keeps_tokens():
    s, http, saved, _ = build([resp(400, {"error": "invalid_grant"}), resp(200, GOOD)],
                              oauth_access="a1", oauth_expires_at=T0 + timedelta(minutes=10))
    with pytest.raises(LoginRequired):
        s.login_with_code("bad", "v", "u")
    assert saved == [] and s.data.oauth_refresh == "r1"
    assert s.access_token() == "a1"
    s.invalidate_access()
    assert s.access_token() == "a2"  # refreshes normally


def test_no_refresh_token_is_login_required_without_http():
    s, http, _, _ = build([], oauth_refresh=None)
    for _ in range(2):
        with pytest.raises(LoginRequired):
            s.access_token()
    assert http.calls == []


def test_transient_log_names_class_and_status(caplog):
    caplog.set_level(logging.INFO)
    s, _, _, _ = build([resp(503, "x"), requests.Timeout()])
    with pytest.raises(Transient):
        s.access_token()
    assert "class=transient" in caplog.text and "status=503" in caplog.text and "ValueError" not in caplog.text
    s2, _, _, _ = build([requests.Timeout()])
    with pytest.raises(Transient):
        s2.access_token()
    assert "Timeout" in caplog.text


def test_rejection_log_class(caplog):
    caplog.set_level(logging.INFO)
    s, _, _, _ = build([resp(400, {"error": "invalid_grant"})])
    with pytest.raises(LoginRequired):
        s.access_token()
    assert "class=rejected" in caplog.text
