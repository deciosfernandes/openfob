import logging
from datetime import datetime, timezone
from types import SimpleNamespace

from psacc import i18n
from psacc.i18n import t
from psacc.notify import NOTIFICATION_TYPES
from psacc.psa.account import Account
from tests.psa_fakes import FakeClock

T0 = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
H = 3600


class FakeNotifier:
    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    def __call__(self, kind: str, msg: str) -> None:
        self.sent.append((kind, msg))


class Env:
    def __init__(self, vins=("VIN0", "VIN1"), notifier=True, otp=True, auth_episode=None):
        self.clock = FakeClock(T0)
        self.session = SimpleNamespace(state="ok", data=SimpleNamespace(vehicles=[{"vin": v} for v in vins],
                                                                        otp={"state": 1} if otp else None))
        self.mqtt_up = True
        self.mqtt = SimpleNamespace(connected=lambda: self.mqtt_up)
        self.notifier = FakeNotifier() if notifier else None
        self.account = Account(self.session, None, self.mqtt, self.clock, notifier=self.notifier,
                               auth_episode=auth_episode)

    def tick(self, seconds=0.0):
        self.clock.advance(seconds)
        self.account._health(self.clock())

    def success(self, *vins):
        for vin in vins:
            self.account._last_rest_ok = {**self.account._last_rest_ok, vin: self.clock()}

    @property
    def sent(self):
        return self.notifier.sent


def test_login_required_alerts_once_with_existing_text():
    env = Env()
    env.session.state = "login_required"
    for _ in range(3):
        env.tick(60)
    assert env.sent == [("psa_auth", t("alert.psa_auth"))]


def test_otp_required_alerts_with_its_own_text():
    env = Env()
    env.session.state = "otp_required"
    env.tick()
    env.tick(60)
    assert env.sent == [("psa_auth", t("alert.psa_otp"))]


def test_restored_message_once_after_an_episode():
    env = Env()
    env.session.state = "login_required"
    env.tick()
    env.session.state = "ok"
    env.tick(60)
    env.tick(60)
    assert env.sent == [("psa_auth", t("alert.psa_auth")), ("psa_auth", t("alert.psa_restored"))]


def test_restored_not_sent_without_an_episode():
    env = Env()
    env.tick(60)
    assert env.sent == []


def test_degraded_alone_is_silent():
    env = Env()
    env.session.state = "degraded"
    env.tick(60)
    env.tick(60)
    env.session.state = "ok"
    env.tick(60)
    assert env.sent == []


def test_degraded_between_episode_and_ok_restores_once_at_ok():
    env = Env()
    env.session.state = "login_required"
    env.tick()
    env.session.state = "degraded"
    env.tick(60)
    assert len(env.sent) == 1
    env.session.state = "ok"
    env.tick(60)
    assert env.sent[1:] == [("psa_auth", t("alert.psa_restored"))]


def test_login_required_then_otp_required_are_two_episodes():
    env = Env()
    env.session.state = "login_required"
    env.tick()
    env.session.state = "otp_required"
    env.tick(60)
    env.session.state = "ok"
    env.tick(60)
    assert env.sent == [("psa_auth", t("alert.psa_auth")), ("psa_auth", t("alert.psa_otp")),
                        ("psa_auth", t("alert.psa_restored"))]


def rebuilt(env, state, **kw):
    """The account rebuilt after a setup step, carrying the last alerted auth state over (same notifier)."""
    new = Env(auth_episode=env.account.auth_episode, **kw)
    new.notifier = env.notifier
    new.account._notifier = env.notifier
    new.session.state = state
    return new


def test_auth_episode_is_exposed():
    env = Env()
    assert env.account.auth_episode is None
    env.session.state = "login_required"
    env.tick()
    assert env.account.auth_episode == "login_required"


def test_same_auth_state_after_a_rebuild_is_not_alerted_again():
    env = Env()
    env.session.state = "otp_required"
    env.tick()
    new = rebuilt(env, "otp_required")
    new.tick(60)
    assert env.sent == [("psa_auth", t("alert.psa_otp"))]
    assert new.account.auth_episode == "otp_required"


def test_restored_sent_once_by_the_rebuilt_account():
    env = Env()
    env.session.state = "login_required"
    env.tick()
    new = rebuilt(env, "ok")
    new.tick(60)
    new.tick(60)
    assert env.sent == [("psa_auth", t("alert.psa_auth")), ("psa_auth", t("alert.psa_restored"))]


def test_login_required_then_otp_required_after_a_rebuild_are_two_episodes():
    env = Env()
    env.session.state = "login_required"
    env.tick()
    new = rebuilt(env, "otp_required")
    new.tick(60)
    assert env.sent == [("psa_auth", t("alert.psa_auth")), ("psa_auth", t("alert.psa_otp"))]


def test_otp_required_without_otp_state_is_silent_and_opens_no_episode():
    env = Env(otp=False)  # first-time setup: logged in, OTP never activated
    env.session.state = "otp_required"
    env.tick()
    env.tick(60)
    env.session.state = "ok"
    env.tick(60)
    assert env.sent == []
    assert env.account.auth_episode is None


def test_otp_required_without_otp_state_keeps_an_open_login_episode():
    env = Env()
    env.session.state = "login_required"
    env.tick()
    new = rebuilt(env, "otp_required", otp=False)  # signed in again, OTP not redone yet
    new.tick(60)
    new.session.state = "ok"
    new.tick(60)
    assert env.sent == [("psa_auth", t("alert.psa_auth")), ("psa_auth", t("alert.psa_restored"))]


def test_mqtt_down_15_min_alerts_once():
    env = Env()
    env.success("VIN0", "VIN1")
    env.mqtt_up = False
    env.tick()
    env.tick(14 * 60)
    assert env.sent == []
    env.tick(60)
    env.tick(60)
    assert env.sent == [("mqtt", t("alert.mqtt"))]
    env.mqtt_up = True
    env.tick(60)
    env.mqtt_up = False
    env.tick(60)
    env.tick(15 * 60)  # a new episode alerts again
    assert env.sent == [("mqtt", t("alert.mqtt"))] * 2


def test_mqtt_timer_counts_from_account_start():
    env = Env()
    env.mqtt_up = False
    env.tick(15 * 60)
    assert env.sent == [("mqtt", t("alert.mqtt"))]


def test_mqtt_silent_and_timer_paused_while_login_is_required():
    env = Env()
    env.mqtt_up = False
    env.session.state = "login_required"
    env.tick()
    env.tick(30 * 60)
    assert env.sent == [("psa_auth", t("alert.psa_auth"))]
    env.session.state = "ok"
    env.tick(60)  # timer restarts here
    assert [k for k, _ in env.sent] == ["psa_auth", "psa_auth"]
    env.tick(14 * 60)
    assert [k for k, _ in env.sent] == ["psa_auth", "psa_auth"]
    env.tick(60)
    assert env.sent[-1] == ("mqtt", t("alert.mqtt"))


def test_no_data_for_6h_alerts_once_and_resets_on_success():
    env = Env()
    env.tick(6 * H - 60)
    assert env.sent == []
    env.tick(60)
    env.tick(H)
    assert env.sent == [("no_data", t("alert.no_data", hours=6))]  # one alert for both cars, 6 h from start
    # alerted: a success on one car only does not end the episode
    env.success("VIN0")
    env.tick(60)
    env.tick(H)
    assert len(env.sent) == 1
    env.success("VIN1")
    env.tick(60)
    env.tick(7 * H)  # new episode: both cars old again
    assert env.sent[1] == ("no_data", t("alert.no_data", hours=8))


def test_no_data_hours_is_largest_age_rounded_down():
    env = Env()
    env.tick(H)
    env.success("VIN1")
    env.tick(6 * H + 1800)  # VIN0 never read: 7 h 30 min since start; VIN1: 6 h 30 min
    assert env.sent == [("no_data", t("alert.no_data", hours=7))]


def test_no_data_uses_last_success_not_start():
    env = Env()
    env.tick(5 * H)
    env.success("VIN0", "VIN1")
    env.tick(5 * H)
    assert env.sent == []
    env.tick(H)
    assert [k for k, _ in env.sent] == ["no_data"]


def test_no_data_suppressed_while_login_required_but_alerts_after():
    env = Env()
    env.session.state = "login_required"
    env.tick(7 * H)
    assert [k for k, _ in env.sent] == ["psa_auth"]
    env.session.state = "ok"
    env.tick(60)
    assert [k for k, _ in env.sent] == ["psa_auth", "psa_auth", "no_data"]


def test_no_data_without_vehicles_is_silent():
    env = Env(vins=())
    env.tick(10 * H)
    assert env.sent == []


def test_clock_going_backwards_neither_alerts_nor_crashes():
    env = Env()
    env.success("VIN0", "VIN1")
    env.mqtt_up = False
    env.tick(-2 * H)
    env.tick(60)
    assert env.sent == []


def test_heartbeat_logged_hourly(caplog):
    env = Env()
    caplog.set_level(logging.INFO, logger="psacc.psa.account")

    def beats():
        return [r.getMessage() for r in caplog.records if r.getMessage().startswith("account alive")]

    env.tick(59 * 60)
    assert beats() == []
    env.tick(60)
    assert beats() == ["account alive state=ok mqtt=True last_rest_ok=never"]
    env.tick(30 * 60)
    env.success("VIN0")
    env.tick(30 * 60)
    env.tick(10 * 60)
    env.success("VIN1")
    env.tick(60 * 60)
    got = beats()
    assert len(got) == 3
    assert got[1] == "account alive state=ok mqtt=True last_rest_ok=30"
    assert got[2] == "account alive state=ok mqtt=True last_rest_ok=60"
    assert not any("VIN" in b for b in got)


def test_notifier_failure_does_not_stop_health(caplog):
    env = Env()

    def boom(kind, msg):
        raise RuntimeError("secret-webhook")

    env.account._notifier = boom
    caplog.set_level(logging.WARNING, logger="psacc.psa.account")
    env.session.state = "login_required"
    env.tick()
    env.tick(60)  # counted as alerted: no storm
    assert [r.getMessage() for r in caplog.records].count("PSA account: alert psa_auth failed (RuntimeError)") == 1
    assert "secret-webhook" not in caplog.text
    env.account._notifier = env.notifier
    env.session.state = "ok"
    env.mqtt_up = False
    env.tick(60)
    env.tick(15 * 60)
    assert env.sent[-1] == ("mqtt", t("alert.mqtt"))  # health still works afterwards


def test_no_notifier_still_runs():
    env = Env(notifier=False)
    env.session.state = "login_required"
    env.tick()
    env.tick(7 * H)


def test_no_alert_once_the_account_is_stopping():
    env = Env()
    env.account.stop()  # never started: only marks it stopping
    env.session.state = "login_required"
    env.mqtt_up = False
    env.tick(24 * 3600)
    assert env.sent == []


def test_new_texts_exist_in_pt_and_en():
    for key in ("alert.psa_otp", "alert.psa_restored", "alert.no_data", "notif.no_data.label",
                "notif.no_data.description"):
        assert set(i18n.CATALOGUE[key]) == {"pt", "en"}
    assert ("no_data", "failures", True) in [(n.key, n.group_key, n.default) for n in NOTIFICATION_TYPES]
    with i18n.use_language("pt"):
        assert t("alert.psa_otp") == "🔑 OpenFob: a PSA pede nova validação. Refaça só o SMS e o PIN em Definições."
        assert t("alert.psa_restored") == "✅ OpenFob: ligação à PSA reposta."
        assert t("alert.no_data", hours=7) == "⚠️ OpenFob: sem dados da PSA há 7 h."
    with i18n.use_language("en"):
        assert t("alert.psa_otp") == "🔑 OpenFob: PSA needs a new validation. Redo only the SMS and PIN in Settings."
        assert t("alert.psa_restored") == "✅ OpenFob: PSA connection restored."
        assert t("alert.no_data", hours=7) == "⚠️ OpenFob: no data from PSA for 7 h."
