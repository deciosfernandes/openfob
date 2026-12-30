import copy
import logging
from datetime import datetime, timedelta, timezone

import pytest
import requests

from psacc.psa.constants import REMOTE_URL
from psacc.psa.otp.otp import ConfigException
from psacc.psa.session import (
    LoginRequired,
    OtpRequired,
    REMOTE_KEEPALIVE_S,
    Session,
    Transient,
)
from tests.psa_fakes import FakeClock, FakeHttp, make_session_data, resp

T0 = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
URL = REMOTE_URL + "cid"
REMOTE_GOOD = {"access_token": "ra2", "refresh_token": "rr2"}
OAUTH_GOOD = {"access_token": "a2", "refresh_token": "r2", "expires_in": 3600}


def invalid_grant():
    return resp(400, {"error": "invalid_grant", "error_description": "expired"})


def build(script, otp_code=None, **data):
    """Session with a valid OAuth access token (valid until 401), a remote refresh token and an OTP state."""
    saved: list = []
    http = FakeHttp(script)
    clock = FakeClock(T0)
    otp_calls: list = []

    def fake_otp(state):
        otp_calls.append(state)
        n = state["n"] + 1
        return f"code{n}", {"n": n}

    data.setdefault("oauth_access", "a1")
    data.setdefault("oauth_refresh", "r1")
    data.setdefault("remote_refresh", "rr1")
    data.setdefault("otp", {"n": 0})
    s = Session(make_session_data(**data), http, clock, save=lambda d: saved.append(copy.deepcopy(d)),
                otp_code=otp_code or fake_otp)
    return s, http, saved, clock, otp_calls


def grants(http):
    return [kw["json"]["grant_type"] for _, url, kw in http.calls if url == URL]


def test_fresh_remote_token_makes_no_request():
    s, http, _, _, _ = build([], remote_access="ra1", remote_at=T0 - timedelta(seconds=800))
    assert s.remote_token() == "ra1"
    assert http.calls == []


def test_remote_refresh_rotates_and_saves_before_returning():
    s, http, saved, _, _ = build([resp(200, REMOTE_GOOD)], remote_access="ra1",
                                 remote_at=T0 - timedelta(seconds=900))
    assert s.remote_token() == "ra2"
    assert (saved[-1].remote_access, saved[-1].remote_refresh, saved[-1].remote_at) == ("ra2", "rr2", T0)
    method, url, kw = http.calls[0]
    assert (method, url) == ("POST", URL)
    assert kw["json"] == {"grant_type": "refresh_token", "refresh_token": "rr1"}
    assert kw["headers"] == {"x-introspect-realm": "clientsB2CPeugeot", "accept": "application/hal+json",
                             "User-Agent": "okhttp/4.8.0", "Authorization": "Bearer a1"}
    assert "data" not in kw


def test_remote_refresh_does_not_refresh_valid_oauth():
    s, http, _, _, _ = build([resp(200, REMOTE_GOOD)], oauth_expires_at=T0 + timedelta(hours=1))
    assert s.remote_token(force=True) == "ra2"
    assert [c[1] for c in http.calls] == [URL]


def test_remote_401_refreshes_oauth_once_then_retries():
    s, http, _, _, _ = build([resp(401, "{}"), resp(200, OAUTH_GOOD), resp(200, REMOTE_GOOD)])
    assert s.remote_token(force=True) == "ra2"
    assert [c[1] == URL for c in http.calls] == [True, False, True]
    assert http.calls[2][2]["headers"]["Authorization"] == "Bearer a2"


def test_remote_401_twice_is_transient():
    s, http, _, _, otp_calls = build([resp(401, "{}"), resp(200, OAUTH_GOOD), resp(401, "{}")])
    with pytest.raises(Transient):
        s.remote_token(force=True)
    assert len(http.calls) == 3 and otp_calls == [] and s.state == "degraded"


def test_passing_error_never_spends_an_otp_code():
    s, http, saved, _, otp_calls = build([resp(503, "x")])
    with pytest.raises(Transient):
        s.remote_token(force=True)
    assert otp_calls == [] and s.state == "degraded"
    assert s.data.remote_refresh == "rr1" and saved == []


@pytest.mark.parametrize("failure", [requests.ConnectionError(), requests.Timeout(), resp(429, "{}"),
                                     resp(200, "<html>"), resp(400, {"error": "invalid_request"})])
def test_other_failures_are_transient_without_otp(failure):
    s, _, _, _, otp_calls = build([failure])
    with pytest.raises(Transient):
        s.remote_token(force=True)
    assert otp_calls == []


def test_remote_transient_backs_off_without_http():
    s, http, _, clock, _ = build([resp(503, "x"), resp(503, "x"), resp(200, REMOTE_GOOD)])
    with pytest.raises(Transient) as err:
        s.remote_token(force=True)
    assert (err.value.retry_at - T0).total_seconds() == 30
    clock.advance(29)
    with pytest.raises(Transient):
        s.remote_token(force=True)
    assert len(http.calls) == 1
    clock.advance(1)
    with pytest.raises(Transient) as err:
        s.remote_token(force=True)
    assert (err.value.retry_at - clock()).total_seconds() == 120
    clock.advance(120)
    assert s.remote_token(force=True) == "ra2" and s.state == "ok"


def test_invalid_grant_uses_one_otp_code_and_recovers():
    s, http, _, _, otp_calls = build([invalid_grant(), resp(200, REMOTE_GOOD)])
    assert s.remote_token(force=True) == "ra2"
    assert len(s.data.otp_used) == 1 and s.state == "ok"
    assert otp_calls == [{"n": 0}] and s.data.otp == {"n": 1}
    assert http.calls[1][2]["json"] == {"grant_type": "password", "password": "code1"}
    assert s.data.remote_refresh == "rr2"


def test_missing_remote_refresh_goes_straight_to_otp():
    s, http, _, _, _ = build([resp(200, REMOTE_GOOD)], remote_refresh=None)
    assert s.remote_token() == "ra2"
    assert grants(http) == ["password"]


def test_otp_state_is_saved_before_the_grant_is_sent():
    seen = []
    s, http, saved, _, _ = build([invalid_grant(), resp(503, "x")])
    inner = s._http

    def spy(method, url, **kw):
        if kw["json"]["grant_type"] == "password":
            seen.append((saved[-1].otp, list(saved[-1].otp_used)))
        return inner(method, url, **kw)

    s._http = spy
    with pytest.raises(Transient):
        s.remote_token(force=True)
    assert seen == [({"n": 1}, [T0])]
    assert s.data.otp_used == [T0]  # a passing failure after the send still counts the code


def test_otp_rejected_retries_at_30min_then_2h_then_otp_required():
    s, http, saved, clock, otp_calls = build([invalid_grant(), invalid_grant()] * 3)
    with pytest.raises(Transient) as err:
        s.remote_token(force=True)
    assert err.value.retry_at == T0 + timedelta(seconds=1800)
    assert saved[-1].otp_rejections == 1 and saved[-1].otp_retry_at == T0 + timedelta(seconds=1800)
    assert s.state == "degraded"
    clock.advance(1800)
    with pytest.raises(Transient) as err:
        s.remote_token(force=True)
    assert err.value.retry_at == clock() + timedelta(seconds=7200)
    assert saved[-1].otp_rejections == 2
    clock.advance(7200)
    with pytest.raises(OtpRequired):
        s.remote_token(force=True)
    assert saved[-1].otp_rejections == 3 and len(otp_calls) == 3
    assert s.state == "otp_required"
    calls = len(http.calls)
    with pytest.raises(OtpRequired):
        s.remote_token(force=True)
    assert len(http.calls) == calls and len(otp_calls) == 3


def test_otp_success_resets_rejections_and_retry():
    s, _, saved, _, _ = build([invalid_grant(), resp(200, REMOTE_GOOD)], otp_rejections=1,
                              otp_retry_at=T0 - timedelta(seconds=1))
    assert s.remote_token(force=True) == "ra2"
    assert (saved[-1].otp_rejections, saved[-1].otp_retry_at) == (0, None)


def test_no_otp_attempt_before_retry_time():
    s, http, _, _, otp_calls = build([invalid_grant()], otp_rejections=1,
                                     otp_retry_at=T0 + timedelta(seconds=600))
    with pytest.raises(Transient) as err:
        s.remote_token(force=True)
    assert err.value.retry_at == T0 + timedelta(seconds=600)
    assert otp_calls == [] and grants(http) == ["refresh_token"] and s.state == "degraded"


def test_budget_of_4_codes_per_24h():
    used = [T0 - timedelta(hours=h) for h in (20, 10, 5, 1)]
    s, http, _, clock, otp_calls = build([invalid_grant(), invalid_grant(), resp(200, REMOTE_GOOD)],
                                         otp_used=used)
    with pytest.raises(Transient) as err:
        s.remote_token(force=True)
    assert err.value.retry_at == used[0] + timedelta(hours=24)
    assert otp_calls == [] and grants(http) == ["refresh_token"]
    clock.advance(4 * 3600 - 1)  # one second before the oldest code leaves the window: no HTTP at all
    with pytest.raises(Transient):
        s.remote_token(force=True)
    assert len(http.calls) == 1
    clock.advance(1)
    assert s.remote_token(force=True) == "ra2"
    assert len(otp_calls) == 1
    assert len(s.data.otp_used) == 4  # the expired entry is pruned


def test_future_otp_stamps_still_count_against_the_budget():
    used = [T0 + timedelta(hours=h) for h in (1, 2, 3, 4)]  # the clock went back
    s, http, _, _, otp_calls = build([invalid_grant()], otp_used=used)
    with pytest.raises(Transient) as err:
        s.remote_token(force=True)
    assert err.value.retry_at == T0 + timedelta(hours=24)  # counted as now: blocks at most 24 h
    assert otp_calls == [] and grants(http) == ["refresh_token"]
    assert s.data.otp_used == used


def test_refresh_success_after_otp_rejection_clears_the_retry():
    s, http, saved, clock, _ = build([invalid_grant(), invalid_grant(), resp(200, REMOTE_GOOD)])
    with pytest.raises(Transient):
        s.remote_token(force=True)
    clock.advance(1800)
    assert s.remote_token(force=True) == "ra2"
    assert grants(http) == ["refresh_token", "password", "refresh_token"]
    assert (saved[-1].otp_retry_at, saved[-1].otp_rejections) == (None, 0)
    assert s.state == "ok"
    assert s.next_due() == clock() + timedelta(seconds=REMOTE_KEEPALIVE_S)


def test_otp_code_server_error_is_transient_and_spends_nothing():
    calls = []

    def flaky(state):
        calls.append(state)
        if len(calls) == 1:
            raise RuntimeError("otp server down")
        return "code1", {"n": 1}

    s, http, saved, clock, _ = build([invalid_grant(), invalid_grant(), resp(200, REMOTE_GOOD)], otp_code=flaky)
    with pytest.raises(Transient) as err:
        s.remote_token(force=True)
    assert s.data.otp_used == [] and s.data.otp == {"n": 0} and saved == []
    assert grants(http) == ["refresh_token"] and s.state == "degraded"
    assert s.next_due() == err.value.retry_at == T0 + timedelta(seconds=30)
    clock.advance(29)
    with pytest.raises(Transient):
        s.remote_token(force=True)
    assert len(http.calls) == 1 and len(calls) == 1
    clock.advance(1)
    assert s.remote_token(force=True) == "ra2"
    assert len(calls) == 2 and s.data.otp_used == [clock()]


def test_missing_otp_state_is_otp_required_at_once():
    s, http, _, _, otp_calls = build([invalid_grant()], otp=None)
    with pytest.raises(OtpRequired):
        s.remote_token(force=True)
    assert s.state == "otp_required" and otp_calls == []
    with pytest.raises(OtpRequired):
        s.remote_token(force=True)
    assert len(http.calls) == 1


def test_config_exception_is_otp_required():
    def broken(_state):
        raise ConfigException("bad otp")

    s, http, saved, _, _ = build([invalid_grant()], otp_code=broken)
    with pytest.raises(OtpRequired):
        s.remote_token(force=True)
    assert s.state == "otp_required" and grants(http) == ["refresh_token"]
    assert all(not d.otp_used for d in saved)


def test_oauth_errors_propagate_unchanged():
    s, http, _, _, _ = build([], oauth_access=None, oauth_refresh=None)
    with pytest.raises(LoginRequired):
        s.remote_token(force=True)
    s2, _, _, _, otp_calls = build([requests.Timeout()], oauth_access=None)
    with pytest.raises(Transient):
        s2.remote_token(force=True)
    assert otp_calls == []


def test_keepalive_due_every_6h_and_tick_refreshes():
    s, http, _, clock, _ = build([resp(200, REMOTE_GOOD)], remote_access="ra1", remote_at=T0)
    assert s.next_due() == T0 + timedelta(seconds=REMOTE_KEEPALIVE_S)
    clock.advance(REMOTE_KEEPALIVE_S - 1)
    s.tick()
    assert http.calls == []
    clock.advance(1)
    s.tick()
    assert grants(http) == ["refresh_token"] and s.data.remote_at == clock()
    assert s.next_due() == clock() + timedelta(seconds=REMOTE_KEEPALIVE_S)


def test_never_fetched_remote_token_is_due_now():
    s, _, _, clock, _ = build([])
    assert s.next_due() == clock()
    s2, _, _, clock2, _ = build([], remote_refresh=None, otp=None)
    assert s2.next_due() > clock2()


def test_pending_retry_moves_next_due():
    s, _, _, clock, _ = build([resp(503, "x")])
    s.tick()
    assert s.next_due() == clock() + timedelta(seconds=30)


def test_after_otp_rejection_tick_waits_for_retry_time():
    s, http, _, clock, _ = build([invalid_grant(), invalid_grant()], remote_at=T0 - timedelta(hours=7))
    s.tick()
    assert s.next_due() == T0 + timedelta(seconds=1800)
    s.tick()
    assert len(http.calls) == 2


def test_oauth_retry_without_remote_side_is_not_a_tick():
    s, http, _, _, _ = build([requests.Timeout()], oauth_access=None, remote_refresh=None, otp=None)
    with pytest.raises(Transient):
        s.access_token()
    assert s.next_due() == T0 + timedelta(seconds=REMOTE_KEEPALIVE_S)
    assert s.state == "degraded"


def test_tick_never_raises(caplog):
    def boom(_state):
        raise RuntimeError("unexpected")

    for script, kw in [([resp(503, "x")], {}), ([invalid_grant()], {"otp": None}),
                       ([], {"oauth_access": None, "oauth_refresh": None}),
                       ([invalid_grant()], {"otp_code": boom}), ([RuntimeError("unexpected")], {})]:
        s, _, _, _, _ = build(script, **kw)
        s.tick()
    assert "unexpected" in caplog.text


def test_tick_does_nothing_when_login_or_otp_required():
    s, http, _, _, _ = build([], oauth_access=None, oauth_refresh=None)
    s.tick()
    assert s.state == "login_required"
    s.tick()
    assert http.calls == [] and s.next_due() > s._clock()
    s2, http2, _, _, _ = build([invalid_grant()], otp=None)
    s2.tick()
    s2.tick()
    assert s2.state == "otp_required" and len(http2.calls) == 1 and s2.next_due() > s2._clock()


def test_clock_going_backwards_still_fires_keepalive():
    s, http, _, clock, _ = build([resp(200, REMOTE_GOOD)], remote_access="ra1",
                                 remote_at=T0 + timedelta(days=2))
    assert s.next_due() <= clock()
    assert s.remote_token() == "ra2"  # a future remote_at is not a fresh token either


def test_otp_activated_resets_rejections():
    s, _, saved, _, _ = build([invalid_grant()], otp=None, otp_rejections=2,
                              otp_retry_at=T0 + timedelta(hours=1))
    with pytest.raises(OtpRequired):
        s.remote_token(force=True)
    s.otp_activated({"n": 5})
    assert (saved[-1].otp, saved[-1].otp_rejections, saved[-1].otp_retry_at) == ({"n": 5}, 0, None)
    assert s.state == "ok"


def test_otp_activated_resets_the_otp_budget():
    used = [T0 - timedelta(hours=h) for h in (20, 10, 5, 1)]
    s, http, saved, _, otp_calls = build([invalid_grant(), invalid_grant(), resp(200, REMOTE_GOOD)], otp_used=used)
    with pytest.raises(Transient):
        s.remote_token(force=True)  # the budget is spent
    s.otp_activated({"n": 5})  # the owner redid SMS + PIN
    assert saved[-1].otp_used == [] and saved[-1].otp == {"n": 5}  # one save
    assert s.remote_token(force=True) == "ra2"  # a new activation may spend a code at once
    assert otp_calls == [{"n": 5}]


def test_three_rejections_survive_a_restart():
    s, http, _, _, otp_calls = build([], otp_rejections=3)
    assert s.state == "otp_required"
    with pytest.raises(OtpRequired):
        s.remote_token(force=True)
    assert http.calls == [] and otp_calls == []


def test_oauth_login_required_wins_in_state():
    s, _, _, _, _ = build([invalid_grant()], oauth_access=None, otp=None, otp_rejections=3)
    assert s.state == "otp_required"
    with pytest.raises(LoginRequired):
        s.access_token()
    assert s.state == "login_required"


def test_successful_login_leaves_remote_fields_alone():
    s, _, saved, _, _ = build([resp(200, OAUTH_GOOD)], remote_access="ra1", remote_at=T0, otp_rejections=1,
                              otp_used=[T0])
    s.login_with_code("c", "v", "r")
    d = saved[-1]
    assert (d.remote_access, d.remote_refresh, d.remote_at, d.otp, d.otp_used, d.otp_rejections) == (
        "ra1", "rr1", T0, {"n": 0}, [T0], 1)


def test_remote_logs_never_contain_secrets(caplog):
    caplog.set_level(logging.DEBUG)
    good = {"access_token": "SECRET-RA", "refresh_token": "SECRET-RR2"}
    s, _, _, _, _ = build([invalid_grant(), resp(200, good)], oauth_access="SECRET-A", remote_refresh="SECRET-RR1")
    s.remote_token(force=True)
    for secret in ("SECRET", "code1"):
        assert secret not in caplog.text
    assert "class=rejected" in caplog.text and "invalid_grant" in caplog.text
