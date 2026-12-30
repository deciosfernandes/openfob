import copy
import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from psacc.psa import commands
from psacc.psa.account import Account, AccountBusy
from psacc.psa.constants import REMOTE_URL, realm_info
from psacc.psa.rest import BASE_URL, PsaRest
from psacc.psa.session import BACKOFF_S, Session
from tests.psa_fakes import FakeClock, FakeMqtt, HandlerHttp, make_session_data, resp

T0 = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
DATA = Path(__file__).parent / "data"
OAUTH_URL = realm_info["clientsB2CPeugeot"]["oauth_url"]
REMOTE_TOKEN_URL = REMOTE_URL + "cid"
STATUS_URL = BASE_URL + "/user/vehicles/id1/status"
RESPONSES = commands.RESPONSE_TOPIC + "AP-123/VehCharge/state"
EVENTS = commands.EVENT_TOPIC + "VIN1"
STATUS = json.loads((DATA / "status_real_2026_11.json").read_text())  # soc 51, updatedAt 2026-11-12T14:42:44Z


def event(soc=48, date="2026-11-12T15:00:00Z", **over) -> dict:
    data = json.loads((DATA / "mqtt_event_e208.json").read_text())
    data["vin"] = "VIN1"
    data["date"] = date
    data["charging_state"]["soc_batt"] = soc
    return {**data, **over}


class World:
    """The PSA servers: OAuth and remote token endpoints rotate their tokens, the status endpoint plays `status`."""

    def __init__(self, delay: float = 0.0):
        self.oauth_issued = 1
        self.remote_issued = 1
        self.status = resp(200, STATUS)
        self.on_status = None  # optional hook run inside the status call
        self.saved: list = []
        self.bad_request = None  # set by a handler check when a request used a token that was not saved first
        self.http = HandlerHttp(self.handle, delay)

    def handle(self, method, url, kw):
        if url == OAUTH_URL:
            if self.saved and kw["data"]["refresh_token"] != self.saved[-1].oauth_refresh:
                self.bad_request = kw["data"]["refresh_token"]
            self.oauth_issued += 1
            n = self.oauth_issued
            return resp(200, {"access_token": f"a{n}", "refresh_token": f"r{n}", "expires_in": 3600})
        if url == REMOTE_TOKEN_URL:
            if self.saved and kw["json"]["refresh_token"] != self.saved[-1].remote_refresh:
                self.bad_request = kw["json"]["refresh_token"]
            self.remote_issued += 1
            n = self.remote_issued
            return resp(200, {"access_token": f"ra{n}", "refresh_token": f"rr{n}"})
        if url == STATUS_URL:
            if self.on_status:
                self.on_status()
            return copy.copy(self.status)
        raise AssertionError(url)


@pytest.fixture
def make():
    accounts: list[Account] = []

    def _make(delay: float = 0.0, connect: bool = True, connect_errors=()):
        world = World(delay)
        clock = FakeClock(T0)
        data = make_session_data(customer_id="AP-123", oauth_access="a1", oauth_refresh="r1", remote_access="ra1",
                                 remote_refresh="rr1", remote_at=T0, otp={"n": 0},
                                 vehicles=[{"vin": "VIN0", "id": "id0", "brand": "peugeot", "label": "e-2008"},
                                           {"vin": "VIN1", "id": "id1", "brand": "peugeot", "label": "e-208"}])
        session = Session(data, world.http, clock, save=lambda d: world.saved.append(copy.deepcopy(d)))
        rest = PsaRest(session, world.http)
        holder: dict = {}
        # the wiring pattern: the link forwards its callbacks to the account built right after it
        mqtt = FakeMqtt(lambda: holder["a"].on_mqtt_connect(), lambda rc: holder["a"].on_mqtt_disconnect(rc),
                        lambda topic, payload: holder["a"].on_mqtt_message(topic, payload))
        mqtt.connect_errors = list(connect_errors)
        account = Account(session, rest, mqtt, clock)
        holder["a"] = account
        accounts.append(account)
        account.start()
        settle(account)
        if connect and not connect_errors:
            mqtt.fire_connect()
            settle(account)
        return SimpleNamespace(account=account, mqtt=mqtt, world=world, clock=clock, session=session)

    yield _make
    for account in accounts:
        account.stop()


def settle(account: Account) -> None:
    account.call(lambda: None)


def payload(published_item) -> dict:
    return json.loads(published_item[1])


# --- read ---------------------------------------------------------------------------------------------------------

def test_read_returns_and_stores_snapshot(make):
    env = make()
    snap = env.account.read("VIN1")
    assert snap.soc == 51.0 and snap.vin == "VIN1"
    assert env.account.latest("VIN1") == snap
    assert env.account.last_rest_ok("VIN1") == T0
    assert env.account.latest("VIN0") is None and env.account.last_rest_ok("VIN0") is None


def test_read_with_wake_publishes_wakeup_first(make):
    env = make()
    published_before_status: list = []
    env.world.on_status = lambda: published_before_status.append(len(env.mqtt.published))
    env.account.read("VIN1", wake=True)
    assert published_before_status == [1]
    [item] = env.mqtt.published
    assert item[0].endswith("/VehCharge/state") and payload(item)["vin"] == "VIN1"


def test_wake_limit_skips_the_wakeup_and_still_reads(make, caplog):
    env = make()
    for _ in range(6):
        env.account.read("VIN1", wake=True)
        env.clock.advance(6)
    caplog.set_level(logging.WARNING, logger="psacc.psa.account")
    assert env.account.read("VIN1", wake=True).soc == 51.0
    assert len(env.mqtt.published) == 6
    assert any("wake-up limit" in r.getMessage() for r in caplog.records)
    env.clock.advance(20 * 60)
    assert env.account.send(commands.wakeup("VIN1")) is True


def test_rest_failure_raises_psa_status_unavailable(make):
    env = make()
    env.world.status = resp(404, {"error": "nope"})
    with pytest.raises(RuntimeError, match="PSA status unavailable"):
        env.account.read("VIN1")
    with pytest.raises(RuntimeError, match="PSA status unavailable"):
        env.account.read("UNKNOWN")
    assert env.account.last_rest_ok("VIN1") is None


def test_newer_mqtt_lock_state_wins_over_rest(make):
    env = make()
    env.mqtt.fire_message(EVENTS, event(doors_state={"doors_locking_state": 1}))
    snap = env.account.read("VIN1")
    assert snap.locked is True
    assert env.account.lock_state("VIN1") == (True, datetime(2026, 11, 12, 15, tzinfo=timezone.utc))


# --- send ---------------------------------------------------------------------------------------------------------

def test_send_publishes_with_remote_token_and_returns_true(make):
    env = make()
    assert env.account.send(commands.charge("VIN1", 0, 10, "defer")) is True
    [(topic, _)] = env.mqtt.published
    body = payload(env.mqtt.published[0])
    assert topic == commands.REQUEST_TOPIC + "AP-123/VehCharge"
    assert body["access_token"] == "ra1" and body["vin"] == "VIN1"


def test_same_command_twice_within_5s_is_sent_once(make):
    env = make()
    assert env.account.send(commands.wakeup("VIN1")) is True
    assert env.account.send(commands.wakeup("VIN1")) is False
    assert len(env.mqtt.published) == 1
    assert env.account.send(commands.wakeup("VIN0")) is True  # another car
    env.clock.advance(5)
    assert env.account.send(commands.wakeup("VIN1")) is True


def test_send_while_mqtt_disconnected_is_refused_and_not_remembered(make):
    env = make(connect=False)
    assert env.account.send(commands.wakeup("VIN1")) is False
    assert env.mqtt.published == []
    env.mqtt.fire_connect()
    settle(env.account)
    assert env.account.send(commands.wakeup("VIN1")) is True  # the refused one did not open the 5 s window
    env.mqtt.fire_message(RESPONSES, {"return_code": "400", "correlation_id": None})
    settle(env.account)
    assert len(env.mqtt.published) == 2  # the published one is the pending one, re-sent


def test_precondition_uses_programs_from_the_last_event(make):
    env = make()
    programs = {"program1": {"hour": 7, "minute": 30, "on": 1, "day": [1, 1, 1, 1, 1, 0, 0]}}
    env.mqtt.fire_message(EVENTS, event(precond_state={"programs": programs}))
    assert env.account.send(commands.precondition("VIN1", True, None)) is True
    assert payload(env.mqtt.published[0])["req_parameters"]["programs"] == programs


# --- responses ----------------------------------------------------------------------------------------------------

def test_response_400_refreshes_token_and_resends_once_with_new_id(make):
    env = make()
    env.account.send(commands.wakeup("VIN1"))
    first = payload(env.mqtt.published[0])["correlation_id"]
    env.mqtt.fire_message(RESPONSES, {"return_code": "400", "correlation_id": first})
    settle(env.account)
    assert env.mqtt.tokens == ["ra2"]
    assert len(env.mqtt.published) == 2
    second = payload(env.mqtt.published[1])
    assert second["correlation_id"] != first and second["access_token"] == "ra2"
    env.mqtt.fire_message(RESPONSES, {"return_code": "400", "correlation_id": second["correlation_id"]})
    settle(env.account)
    assert env.mqtt.tokens == ["ra2", "ra3"]
    assert len(env.mqtt.published) == 2  # once


def test_response_400_for_old_or_unknown_request_is_not_resent(make):
    env = make()
    env.account.send(commands.wakeup("VIN1"))
    first = payload(env.mqtt.published[0])["correlation_id"]
    env.mqtt.fire_message(RESPONSES, {"return_code": "400", "correlation_id": "someone-else"})
    settle(env.account)
    assert len(env.mqtt.published) == 1 and env.mqtt.tokens == ["ra2"]
    env.clock.advance(30)
    env.mqtt.fire_message(RESPONSES, {"return_code": "400", "correlation_id": first})
    settle(env.account)
    assert len(env.mqtt.published) == 1
    env.mqtt.fire_message(RESPONSES, {"return_code": "400", "correlation_id": first})  # answered: not pending
    settle(env.account)
    assert len(env.mqtt.published) == 1


def test_response_codes_are_logged_with_the_command_kind(make, caplog):
    env = make()
    caplog.set_level(logging.INFO, logger="psacc.psa.account")
    env.account.send(commands.lock("VIN1", True))
    cid = payload(env.mqtt.published[0])["correlation_id"]
    env.mqtt.fire_message(RESPONSES, {"return_code": "0", "correlation_id": cid})
    env.account.send(commands.horn("VIN1", 2))
    env.mqtt.fire_message(RESPONSES, {"return_code": "300", "reason": "busy"})
    settle(env.account)
    messages = [r.getMessage() for r in caplog.records]
    assert any("lock accepted" in m for m in messages)
    assert any("horn failed: 300 busy" in m for m in messages)


def test_disconnect_rc7_refreshes_remote_token_and_sets_it(make):
    env = make()
    env.mqtt.fire_disconnect(7)
    settle(env.account)
    assert env.mqtt.tokens == ["ra2"]
    assert env.world.saved[-1].remote_access == "ra2"
    env.mqtt.fire_disconnect(0)  # a clean disconnect is no token problem
    settle(env.account)
    assert env.mqtt.tokens == ["ra2"]
    assert len(env.mqtt.connects) == 1  # paho reconnects by itself


# --- events -------------------------------------------------------------------------------------------------------

def test_mqtt_event_merges_soc_and_notifies_subscriber(make):
    env = make()
    got: list = []
    env.account.subscribe("VIN1", got.append)
    env.account.subscribe("VIN0", lambda snap: got.append(("wrong car", snap)))
    env.account.read("VIN1")
    env.mqtt.fire_message(EVENTS, event(soc=48))
    settle(env.account)
    assert [s.soc for s in got] == [48.0]
    assert env.account.latest("VIN1").soc == 48.0
    assert env.account.latest("VIN1").range_km == 134.0


def test_event_before_first_rest_read_is_ignored(make):
    env = make()
    got: list = []
    env.account.subscribe("VIN1", got.append)
    env.mqtt.fire_message(EVENTS, event(soc=48))
    settle(env.account)
    assert got == [] and env.account.latest("VIN1") is None


# --- thread safety ------------------------------------------------------------------------------------------------

def test_token_requests_are_never_concurrent(make):
    env = make(delay=0.03)
    errors: list = []

    def worker(i):
        try:
            for j in range(3):
                env.clock.advance(6)  # opens the 5 s window again
                if (i + j) % 2:
                    env.account.send(commands.wakeup(("VIN0", "VIN1")[i % 2]))
                else:
                    env.account.read("VIN1")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for _ in range(3):
        env.mqtt.fire_disconnect(7)
        env.mqtt.fire_message(RESPONSES, {"return_code": "400"})
    for t in threads:
        t.join(30)
    settle(env.account)
    assert errors == []
    assert env.world.remote_issued > 1  # forced refreshes did happen
    assert env.world.http.max_in_flight == 1


def test_every_rotation_is_saved_before_the_next_request(make):
    env = make()
    for _ in range(4):
        env.mqtt.fire_disconnect(7)
        env.session.invalidate_access()
        env.mqtt.fire_message(RESPONSES, {"return_code": "400"})
    settle(env.account)
    assert env.world.bad_request is None
    assert env.world.saved[-1].remote_refresh == f"rr{env.world.remote_issued}"
    assert env.world.saved[-1].oauth_refresh == f"r{env.world.oauth_issued}"


# --- robustness ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw", [b"not json", b"{}", b'{"return_code": "999"}', b'{"vin": null}',
                                 b'{"charging_state": 5, "vin": "VIN1"}', b"[1, 2]",
                                 b'{"vin": "VIN1", "doors_state": {"doors_locking_state": [1]}}',
                                 b'{"vin": "VIN1", "precond_state": 3}'])
def test_bad_messages_do_not_kill_the_owner(make, raw):
    env = make()
    env.account.read("VIN1")
    env.mqtt.fire_message(RESPONSES, raw)
    env.mqtt.fire_message(EVENTS, raw)
    settle(env.account)
    assert env.account.read("VIN1") is not None


def test_raising_subscriber_does_not_kill_the_owner(make):
    env = make()
    got: list = []

    def boom(_snap):
        raise ValueError("boom")

    env.account.subscribe("VIN1", boom)
    env.account.subscribe("VIN1", got.append)
    env.account.read("VIN1")
    env.mqtt.fire_message(EVENTS, event(soc=48))
    settle(env.account)
    assert [s.soc for s in got] == [48.0]
    assert env.account.read("VIN1") is not None


def test_call_after_stop_raises_account_busy(make):
    env = make()
    env.account.stop()
    with pytest.raises(AccountBusy):
        env.account.call(lambda: 1)
    assert env.account.send(commands.wakeup("VIN1")) is False
    assert env.mqtt.stopped is True


def test_call_before_start_raises_account_busy():
    account = Account(None, None, None)
    with pytest.raises(AccountBusy):
        account.call(lambda: 1)


def test_call_times_out_with_account_busy(make):
    env = make()
    entered, release = threading.Event(), threading.Event()

    def slow():
        entered.set()
        release.wait(5)

    env.world.on_status = slow
    reader = threading.Thread(target=env.account.read, args=("VIN1",))
    reader.start()
    assert entered.wait(5)
    with pytest.raises(AccountBusy):
        env.account.call(lambda: None, timeout=0.1)
    release.set()
    reader.join(5)
    assert env.account.call(lambda: 42) == 42


def test_call_from_owner_thread_runs_inline(make):
    env = make()
    inner = env.account.call(lambda: env.account.call(lambda: threading.current_thread().name))
    assert inner == "psa-account"


def test_mqtt_connect_retried_after_transient():
    holder: dict = {}
    world = World()
    world.status = resp(200, STATUS)
    fail = {"n": 1}

    def handler(method, url, kw):
        if url == REMOTE_TOKEN_URL and fail["n"]:
            fail["n"] -= 1
            return resp(503)
        return world.handle(method, url, kw)

    world.http._handler = handler
    clock = FakeClock(T0)
    data = make_session_data(customer_id="AP-123", oauth_access="a1", oauth_refresh="r1", remote_refresh="rr1",
                             otp={"n": 0}, vehicles=[{"vin": "VIN1", "id": "id1", "brand": "p", "label": "x"}])
    session = Session(data, world.http, clock, save=lambda d: world.saved.append(copy.deepcopy(d)))
    mqtt = FakeMqtt(lambda: holder["a"].on_mqtt_connect(), lambda rc: holder["a"].on_mqtt_disconnect(rc),
                    lambda topic, payload: holder["a"].on_mqtt_message(topic, payload))
    account = holder["a"] = Account(session, PsaRest(session, world.http), mqtt, clock)
    account.start()
    try:
        settle(account)
        assert mqtt.connects == []
        clock.advance(BACKOFF_S[0] - 1)
        settle(account)
        assert mqtt.connects == []
        clock.advance(1)
        settle(account)
        [(token, topics)] = mqtt.connects
        assert token == "ra2"
        assert topics == [commands.RESPONSE_TOPIC + "AP-123/#", commands.EVENT_TOPIC + "VIN1"]
    finally:
        account.stop()


def test_mqtt_connect_oserror_is_retried_with_backoff(make):
    env = make(connect_errors=[OSError("network down"), OSError("still down")])
    assert len(env.mqtt.connects) == 1
    env.clock.advance(BACKOFF_S[0])
    settle(env.account)
    assert len(env.mqtt.connects) == 2
    env.clock.advance(BACKOFF_S[1] - 1)
    settle(env.account)
    assert len(env.mqtt.connects) == 2
    env.clock.advance(1)
    settle(env.account)
    assert len(env.mqtt.connects) == 3
    env.clock.advance(3600)
    settle(env.account)
    assert len(env.mqtt.connects) == 3  # connect() returned: reconnecting is paho's job now
    env.mqtt.fire_connect()
    settle(env.account)
    assert env.account.mqtt_connected() is True
    assert env.account.read("VIN1") is not None


def test_observation_logged_once_per_change_without_vin(make, caplog):
    env = make()
    caplog.set_level(logging.DEBUG, logger="psacc.psa.account")
    env.account.read("VIN1")
    env.account.read("VIN1")
    env.mqtt.fire_message(EVENTS, event(soc=48))
    env.mqtt.fire_message(EVENTS, event(soc=48))
    env.mqtt.fire_message(EVENTS, event(soc=47, date="2026-11-12T15:05:00Z"))
    settle(env.account)
    obs = [r.getMessage() for r in caplog.records if r.getMessage().startswith("obs ")]
    assert obs == ["obs rest soc=51 at=2026-11-12T14:42:37Z car1",
                   "obs mqtt soc=48 at=2026-11-12T15:00:00Z car1",
                   "obs mqtt soc=47 at=2026-11-12T15:05:00Z car1"]
    assert all(r.levelno == logging.INFO for r in caplog.records if r.getMessage().startswith("obs "))
    assert not any("VIN1" in r.getMessage() for r in caplog.records if r.levelno >= logging.INFO)


def test_state_vehicle_and_mqtt_connected(make):
    env = make()
    assert env.account.state() == "ok"
    assert env.account.vehicle("VIN1")["id"] == "id1" and env.account.vehicle("X") is None
    assert env.account.mqtt_connected() is True
    env.mqtt.fire_disconnect(0)
    assert env.account.mqtt_connected() is False
