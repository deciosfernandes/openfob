"""The account owner: one thread through which all PSA I/O of the account goes (tokens, REST, MQTT)."""
import dataclasses
import json
import logging
import queue
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, TimeoutError as FutureTimeout
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TypeVar

from psacc.gateway import CarSnapshot, merge_mqtt_event, snapshot_from_status
from psacc.i18n import t
from psacc.psa import commands
from psacc.psa.commands import Command
from psacc.psa.constants import DEFAULT_PRECONDITIONING_PROGRAM
from psacc.psa.mqtt import MqttLink
from psacc.psa.rest import PsaRest
from psacc.psa.session import BACKOFF_S, LoginRequired, OtpRequired, Session, Transient, utcnow

logger = logging.getLogger(__name__)

T = TypeVar("T")

CALL_TIMEOUT_S = 45
MAX_SLEEP_S = 60  # the owner wakes at least this often
MIN_TICK_GAP_S = 5  # after a tick that left the session due, do not tick again sooner
MIN_IDLE_SLEEP_S = 0.05  # the shortest wait after a pass that had no job
MIN_FORCED_REFRESH_S = 120  # a remote token younger than this is not refreshed again on a rejection
WAKEUP_LIMIT = 6  # wake-ups per window, for the whole account (as the old process-wide decorator)
WAKEUP_WINDOW_S = 20 * 60
DUPLICATE_S = 5  # the same command kind for the same car within this is refused
CONNECT_GRACE_S = 5.0  # a command sent this soon after connect() waits for the broker's answer
RESEND_MAX_AGE_S = 30  # a command answered "token expired" is re-sent only while younger than this
# mqtt reports the lock state as an int; only these two values have been observed on real cars
MQTT_DOORS_LOCKING_STATE = {1: True, 3: False}  # 1 = Locked, 3 = Unlocked
MQTT_DOWN_ALERT_AFTER = timedelta(minutes=15)
NO_DATA_ALERT_AFTER = timedelta(hours=6)
HEARTBEAT_EVERY = timedelta(hours=1)
# scalar charging fields of an mqtt event logged in the "obs mqtt" line (evidence for merging REST and MQTT state)
OBS_MQTT_FIELDS = ("available", "cable_detected", "mode", "type", "hmi_state", "rate", "remaining_time", "aff")
_AUTH_STATES = ("login_required", "otp_required")
_AUTH_ALERT = {"login_required": "alert.psa_auth", "otp_required": "alert.psa_otp"}
_SESSION_ERRORS = (Transient, LoginRequired, OtpRequired)
_STOP = object()

Notifier = Callable[[str, str], None]  # (notification kind, message)


class AccountBusy(RuntimeError):
    """The account is stopped (or never started), or the owner did not answer in time."""


@dataclass(frozen=True)
class _Pending:
    cmd: Command
    correlation_id: str
    sent_at: datetime
    resent: bool = False


def _event_date(value, now: datetime) -> datetime:
    """UTC timestamp of an mqtt event ('2022-03-30T12:00:52Z'), now when missing or malformed."""
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return now


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _stamp(at: datetime) -> str:
    return at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _scalar(value) -> str:
    """A number, bool or short code word as is (12 chars at most: never a 17-char VIN); anything else (missing,
    free text, sub-objects) is "-"."""
    if isinstance(value, (bool, int, float)) or (isinstance(value, str) and value.isalnum() and len(value) <= 12):
        return str(value)
    return "-"


class Account:
    """Owns the PSA session of the account on one daemon thread, ``psa-account``.

    Everything that talks to PSA runs on that thread: callers hand it jobs through ``call()`` (``read``/``send``
    wrap it) and paho's callbacks only enqueue. The lock-free reads ``latest``, ``lock_state`` and ``last_rest_ok``
    read dicts that only the owner writes, always replaced whole; ``state()`` and ``vehicle()`` read session fields
    that the owner mutates in place (benign under the GIL: a read sees the old or the new value);
    ``mqtt_connected()`` asks the link.

    MQTT wiring: the link is built first with callbacks that forward to this account's ``on_mqtt_connect``,
    ``on_mqtt_disconnect`` and ``on_mqtt_message`` (late-bound lambdas, see ``tests/test_account.py``); paho only
    fires them after ``connect()``, which the owner calls once started.
    """

    def __init__(self, session: Session, rest: PsaRest, mqtt: MqttLink, clock: Callable[[], datetime] = utcnow,
                 notifier: Notifier | None = None, auth_episode: str | None = None):
        self._session = session
        self._rest = rest
        self._mqtt = mqtt
        self._clock = clock
        self._notifier = notifier
        self._inbox: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stopped = threading.Event()
        self.stopping = threading.Event()  # stop() was called: no new PSA request, no alert
        self.abandoned = threading.Event()  # the owner outlived stop()'s wait: it must never save again
        self._gate = threading.Lock()  # start, call's enqueue and the shutdown drain
        self._subscribers_lock = threading.Lock()
        self._subscribers: dict[str, tuple[Callable[[CarSnapshot], None], ...]] = {}
        # owner-written state
        self._latest: dict[str, CarSnapshot] = {}
        self._last_rest_ok: dict[str, datetime] = {}
        self._lock_state: dict[str, tuple[bool, datetime]] = {}
        self._programs: dict[str, dict] = {}
        self._last_sent: dict[tuple[str, str], datetime] = {}
        self._pending: _Pending | None = None
        self._wakeups: tuple[datetime, ...] = ()
        self._observed: dict[tuple[str, str], tuple[str, datetime]] = {}
        self._tick_gate: datetime | None = None
        self._mqtt_started = False  # connect() returned once: from then on reconnecting is paho's job
        self._connect_started: float | None = None  # time.monotonic() of that connect()
        self._connect_failures = 0
        self._connect_retry_at: datetime | None = None
        self._connect_wait_state: str | None = None  # login_required / otp_required: wait until it changes
        # health (owner thread only)
        self._started_at = clock()
        # the auth state that was last alerted, set until "ok" restores; carried over from the account this one
        # replaces (setup steps rebuild the account), so a rebuild neither repeats nor forgets an episode
        self._auth_episode: str | None = auth_episode
        self._mqtt_ref: datetime | None = self._started_at
        self._mqtt_alerted = False
        self._no_data_alerted = False
        self._next_heartbeat = self._started_at + HEARTBEAT_EVERY

    # --- lifecycle ------------------------------------------------------------------------------------------------

    def start(self) -> None:
        """Starts the owner once; a second call does nothing, a call after ``stop()`` raises RuntimeError."""
        with self._gate:
            if self._stopped.is_set():
                raise RuntimeError("PSA account stopped")
            if self._thread is not None:
                return
            self._thread = threading.Thread(target=self._run, name="psa-account", daemon=True)
            self._thread.start()
            self._inbox.put((self._maybe_connect, None))

    def stop(self, timeout: float = 5) -> bool:
        """Terminal: pending and later calls get AccountBusy. Sets ``stopping`` first (the wiring then refuses new
        requests and the health checks go quiet), asks the owner to end and waits up to ``timeout``. An owner still
        alive after the wait is marked ``abandoned`` (the wiring then never saves the session file for it again).
        True when the owner thread has ended (or never started)."""
        self.stopping.set()
        self._stopped.set()
        thread = self._thread
        if thread is None:
            return True
        self._inbox.put(_STOP)
        if thread is threading.current_thread():
            return False
        thread.join(timeout)
        if thread.is_alive():
            self.abandoned.set()
            logger.error("PSA account owner outlived its stop (%ss): abandoned, it can no longer save", timeout)
            return False
        return True

    def call(self, fn: Callable[[], T], timeout: float = CALL_TIMEOUT_S) -> T:
        """Run ``fn`` on the owner thread and return its result (or raise its exception); inline when already on it.
        A job whose caller timed out stays queued and may still run later: acceptable, every job is idempotent
        enough (a read, or a send that the 5 s duplicate window covers)."""
        thread = self._thread
        if thread is not None and threading.current_thread() is thread:
            return fn()
        future: Future = Future()
        with self._gate:  # against the drain at shutdown: a job is either drained or refused here
            if thread is None or self._stopped.is_set() or not thread.is_alive():
                raise AccountBusy("PSA account not running")
            self._inbox.put((fn, future))
        try:
            return future.result(timeout)
        except FutureTimeout:
            raise AccountBusy("PSA account busy") from None

    def _run(self) -> None:
        clean = False
        try:
            idle = False
            while not self._stopped.is_set():
                timeout = self._guard(self._sleep_s, MAX_SLEEP_S)
                if idle:  # safety net: a pass without a job never follows another one at once
                    timeout = max(timeout, MIN_IDLE_SLEEP_S)
                try:
                    item = self._inbox.get(timeout=timeout)
                except queue.Empty:
                    item = None
                if item is _STOP:
                    break
                idle = item is None
                self._guard(self._housekeeping)
                if item is not None:
                    self._run_job(*item)
            clean = True
        finally:
            if not clean:
                logger.critical("PSA account owner thread died: the account is stopped")
            self._shutdown()

    def _shutdown(self) -> None:
        try:
            with self._gate:
                self._stopped.set()
                while True:  # nobody will run these any more
                    try:
                        item = self._inbox.get_nowait()
                    except queue.Empty:
                        break
                    if item is not _STOP and item[1] is not None:
                        item[1].set_exception(AccountBusy("PSA account stopped"))
        finally:
            self._guard(self._mqtt.stop)

    def _guard(self, fn: Callable[[], T], default: T | None = None) -> T | None:
        """Run ``fn``; nothing it raises reaches the owner loop."""
        try:
            return fn()
        except Exception:
            logger.exception("PSA account: %s failed", getattr(fn, "__name__", "job"))
        except BaseException as exc:  # SystemExit and the like: this thread must not die of a job
            logger.error("PSA account: %s raised %s", getattr(fn, "__name__", "job"), type(exc).__name__)
        return default

    def _run_job(self, fn: Callable, future: Future | None) -> None:
        if future is None:
            self._guard(fn)
            return
        if not future.set_running_or_notify_cancel():
            return
        try:
            future.set_result(fn())
        except BaseException as exc:  # the caller gets it; the owner goes on
            if not isinstance(exc, Exception):
                logger.error("PSA account: a job raised %s", type(exc).__name__)
            future.set_exception(exc)

    def _active(self, gate: datetime | None, now: datetime, longest_s: float) -> bool:
        """A gate holds while in the future, but not further than it can ever be set (the clock went back)."""
        return gate is not None and now < gate <= now + timedelta(seconds=longest_s)

    def _sleep_s(self) -> float:
        now = self._clock()
        due = self._session.next_due()
        if self._active(self._tick_gate, now, MIN_TICK_GAP_S):
            due = max(due, self._tick_gate)
        deadline = min(due, now + timedelta(seconds=MAX_SLEEP_S))
        if not self._mqtt_started and self._active(self._connect_retry_at, now, max(BACKOFF_S)):
            deadline = min(deadline, self._connect_retry_at)
        return min(max((deadline - now).total_seconds(), 0.0), MAX_SLEEP_S)

    def _housekeeping(self) -> None:
        self._guard(self._maybe_connect)
        now = self._clock()
        if not self._active(self._tick_gate, now, MIN_TICK_GAP_S) and self._session.next_due() <= now:
            self._session.tick()
            still_due = self._session.next_due() <= self._clock()
            self._tick_gate = now + timedelta(seconds=MIN_TICK_GAP_S) if still_due else None
        self._guard(lambda: self._health(now))

    def _health(self, now: datetime) -> None:
        """Honest alerts, once per episode, and an hourly heartbeat. No I/O besides the notifier call."""
        if self.stopping.is_set():  # a stopping account's failures are its own shutdown, not news
            return
        state = self._session.state
        mqtt_up = self._mqtt.connected()
        self._check_auth(state)
        self._check_mqtt(state, mqtt_up, now)
        last_ok = self._check_no_data(state, now)
        if self._next_heartbeat > now + HEARTBEAT_EVERY:  # the clock went back
            self._next_heartbeat = now + HEARTBEAT_EVERY
        if now >= self._next_heartbeat:
            self._next_heartbeat = now + HEARTBEAT_EVERY
            age = "never" if last_ok is None else int(max((now - last_ok).total_seconds(), 0) // 60)
            logger.info("account alive state=%s mqtt=%s last_rest_ok=%s", state, mqtt_up, age)

    def _alert(self, kind: str, key: str, **params) -> None:
        """Send the text (read now, the language is a user setting); a failing notifier never reaches the loop."""
        if self._notifier is None:
            return
        try:
            self._notifier(kind, t(key, **params))
        except Exception as exc:
            logger.warning("PSA account: alert %s failed (%s)", kind, type(exc).__name__)

    def _check_auth(self, state: str) -> None:
        if state == "otp_required" and not self._session.data.otp:
            return  # OTP never activated: the normal middle of first-time setup, the UI guides the owner
        if state in _AUTH_STATES:
            if state != self._auth_episode:
                self._auth_episode = state
                self._alert("psa_auth", _AUTH_ALERT[state])
        elif state == "ok" and self._auth_episode is not None:  # "degraded" neither opens nor closes an episode
            self._auth_episode = None
            self._alert("psa_auth", "alert.psa_restored")

    def _check_mqtt(self, state: str, mqtt_up: bool, now: datetime) -> None:
        """The reference time is the account start or the last pass that saw mqtt up (or that left an auth state)."""
        if mqtt_up:
            self._mqtt_ref, self._mqtt_alerted = now, False
        elif state in _AUTH_STATES:  # no session, no mqtt: the auth alert says what to do; the timer restarts later
            self._mqtt_ref = None
        else:
            if self._mqtt_ref is None:
                self._mqtt_ref = now
            if not self._mqtt_alerted and now - self._mqtt_ref >= MQTT_DOWN_ALERT_AFTER:
                self._mqtt_alerted = True
                self._alert("mqtt", "alert.mqtt")

    def _check_no_data(self, state: str, now: datetime) -> datetime | None:
        """Watchdog over the cars' last successful REST read; returns the freshest one (None: never)."""
        vins = [v.get("vin") for v in self._session.data.vehicles]
        freshest = max((self._last_rest_ok[v] for v in vins if v in self._last_rest_ok), default=None)
        ages = [max((now - self._last_rest_ok.get(v, self._started_at)).total_seconds(), 0) for v in vins]
        limit = NO_DATA_ALERT_AFTER.total_seconds()
        if not ages or max(ages) < limit:
            self._no_data_alerted = False
        elif not self._no_data_alerted and state not in _AUTH_STATES:
            self._no_data_alerted = True
            self._alert("no_data", "alert.no_data", hours=int(max(ages) // 3600))
        return freshest

    def _maybe_connect(self) -> None:
        if self._mqtt_started:
            return
        now = self._clock()
        if self._active(self._connect_retry_at, now, max(BACKOFF_S)):
            return
        if self._connect_wait_state is not None and self._session.state == self._connect_wait_state:
            return
        self._connect_retry_at = None
        self._connect_wait_state = None
        try:
            token = self._session.remote_token()
        except Transient as exc:
            self._connect_retry_at = min(exc.retry_at, now + timedelta(seconds=max(BACKOFF_S)))
            logger.info("MQTT connect postponed: %s", type(exc).__name__)
            return
        except (LoginRequired, OtpRequired) as exc:
            self._connect_wait_state = self._session.state
            logger.info("MQTT connect postponed: %s", type(exc).__name__)
            return
        except Exception as exc:  # a bug: back off like a failed connect rather than retry on every pass
            self._connect_backoff(now, "MQTT connect: remote token failed", exc)
            return
        try:
            self._mqtt.connect(token, self._topics())
        except Exception as exc:  # DNS, network down, refused: paho's loop never started, so retry here
            self._connect_backoff(now, "MQTT connect failed", exc)
            return
        self._mqtt_started = True
        self._connect_started = time.monotonic()
        self._connect_failures = 0

    def _connect_backoff(self, now: datetime, what: str, exc: Exception) -> None:
        delay = BACKOFF_S[min(self._connect_failures, len(BACKOFF_S) - 1)]
        self._connect_failures += 1
        self._connect_retry_at = now + timedelta(seconds=delay)
        logger.warning("%s (%s), retrying in %d s", what, type(exc).__name__, delay)

    def _topics(self) -> list[str]:
        data = self._session.data
        return ([commands.RESPONSE_TOPIC + commands.mqtt_customer_id(data) + "/#"]
                + [commands.EVENT_TOPIC + v["vin"] for v in data.vehicles if isinstance(v.get("vin"), str)])

    # --- public API -----------------------------------------------------------------------------------------------

    def read(self, vin: str, wake: bool = False) -> CarSnapshot:
        """REST status of the car (after a wake-up if asked); RuntimeError("PSA status unavailable") on failure."""
        return self.call(lambda: self._read(vin, wake))

    def send(self, cmd: Command) -> bool:
        """True when the command was published. Never raises."""
        try:
            return self.call(lambda: self._send(cmd))
        except AccountBusy as exc:
            logger.warning("%s not sent: %s", cmd.kind, exc)
            return False

    def latest(self, vin: str) -> CarSnapshot | None:
        return self._latest.get(vin)

    def state(self) -> str:
        return self._session.state

    @property
    def auth_episode(self) -> str | None:
        """The auth state last alerted (login_required / otp_required), None when none is open."""
        return self._auth_episode

    def mqtt_connected(self) -> bool:
        return self._mqtt.connected()

    def vehicle(self, vin: str) -> dict | None:
        return next((v for v in self._session.data.vehicles if v.get("vin") == vin), None)

    def lock_state(self, vin: str) -> tuple[bool, datetime] | None:
        return self._lock_state.get(vin)

    def subscribe(self, vin: str, cb: Callable[[CarSnapshot], None]) -> None:
        """``cb`` gets each MQTT-merged snapshot of the car, on the owner thread: it must not block."""
        with self._subscribers_lock:
            self._subscribers = {**self._subscribers, vin: (*self._subscribers.get(vin, ()), cb)}

    def last_rest_ok(self, vin: str) -> datetime | None:
        return self._last_rest_ok.get(vin)

    # --- jobs (owner thread) --------------------------------------------------------------------------------------

    def _car(self, vin: str) -> str:
        for i, v in enumerate(self._session.data.vehicles):
            if v.get("vin") == vin:
                return f"car{i}"
        return "car?"

    def _read(self, vin: str, wake: bool) -> CarSnapshot:
        car = self._car(vin)
        vehicle = self.vehicle(vin)
        if vehicle is None:
            logger.warning("PSA status of an unknown car requested")
            raise RuntimeError("PSA status unavailable")
        if wake:
            self._send(commands.wakeup(vin))
        try:
            status = self._rest.status(vehicle["id"])
        except Exception as exc:
            logger.warning("%s PSA status failed: %s", car, type(exc).__name__)
            raise RuntimeError("PSA status unavailable") from exc
        snap = snapshot_from_status(vin, status)
        lock = self._lock_state.get(vin)
        if lock is not None and lock[1] > snap.at:  # mqtt is live while the REST api lags behind
            snap = dataclasses.replace(snap, locked=lock[0])
        self._latest = {**self._latest, vin: snap}
        self._last_rest_ok = {**self._last_rest_ok, vin: self._clock()}
        self._observe("rest", vin, snap.soc, snap.energy_at or snap.at,
                      f"status={_scalar(snap.charge_status)} plugged={_scalar(snap.plugged)}")
        return snap

    def _send(self, cmd: Command) -> bool:
        try:
            return self._publish_new(cmd)
        except Exception:
            logger.exception("%s %s not sent", self._car(cmd.vin), cmd.kind)
            return False

    def _publish_new(self, cmd: Command) -> bool:
        car, now = self._car(cmd.vin), self._clock()
        if cmd.kind == "wakeup":
            window = timedelta(seconds=WAKEUP_WINDOW_S)
            self._wakeups = tuple(t for t in self._wakeups if timedelta(0) <= now - t < window)
            if len(self._wakeups) >= WAKEUP_LIMIT:
                logger.warning("%s wake-up skipped: wake-up limit reached (%d per %d min)", car, WAKEUP_LIMIT,
                               WAKEUP_WINDOW_S // 60)
                return False
        last = self._last_sent.get((cmd.vin, cmd.kind))
        if last is not None and timedelta(0) <= now - last < timedelta(seconds=DUPLICATE_S):
            logger.info("%s %s not sent: same command less than %d s ago", car, cmd.kind, DUPLICATE_S)
            return False
        if cmd.kind == "precondition" and cmd.params.get("programs") == DEFAULT_PRECONDITIONING_PROGRAM \
                and cmd.vin in self._programs:
            cmd = dataclasses.replace(cmd, params={**cmd.params, "programs": self._programs[cmd.vin]})
        correlation_id = self._publish(cmd, now)
        if correlation_id is None:
            return False
        if cmd.kind == "wakeup":
            self._wakeups = (*self._wakeups, now)
        self._last_sent = {**self._last_sent, (cmd.vin, cmd.kind): now}
        self._pending = _Pending(cmd, correlation_id, now)
        logger.info("%s %s sent", car, cmd.kind)
        return True

    def _publish(self, cmd: Command, now: datetime) -> str | None:
        """Publish under a new correlation id; None (logged) when MQTT is down or the session has no token."""
        car = self._car(cmd.vin)
        self._await_first_connect()
        if not self._mqtt.connected():  # the link drops a publish silently while disconnected
            logger.warning("%s %s not sent: MQTT not connected", car, cmd.kind)
            return None
        try:
            token = self._session.remote_token()
        except _SESSION_ERRORS as exc:
            logger.warning("%s %s not sent: %s", car, cmd.kind, type(exc).__name__)
            return None
        topic, payload, correlation_id = commands.encode(cmd, commands.mqtt_customer_id(self._session.data), token,
                                                         now)
        logger.debug("mqtt publish %s %s", topic, cmd.params)  # never the payload: it embeds the token
        self._mqtt.publish(topic, payload)
        return correlation_id

    def _await_first_connect(self) -> None:
        """Right after ``connect()`` the broker has not answered yet: give it ``CONNECT_GRACE_S`` (counted from the
        connect) before a command is refused, so the first wake-up after a start is not dropped. Later, a link that
        is down is refused at once."""
        if self._connect_started is None:
            return
        deadline = self._connect_started + CONNECT_GRACE_S
        while not self._mqtt.connected() and time.monotonic() < deadline and not self.stopping.is_set():
            time.sleep(0.05)

    # --- MQTT callbacks (paho thread: enqueue only) ---------------------------------------------------------------

    def on_mqtt_connect(self) -> None:
        self._inbox.put((lambda: logger.info("MQTT connected"), None))

    def on_mqtt_disconnect(self, rc: int) -> None:
        self._inbox.put((lambda: self._on_disconnect(rc), None))

    def on_mqtt_message(self, topic: str, payload: bytes) -> None:
        self._inbox.put((lambda: self._on_message(topic, payload), None))

    # --- MQTT handling (owner thread) -----------------------------------------------------------------------------

    def _on_disconnect(self, rc: int) -> None:
        logger.info("MQTT disconnected (rc=%s)", rc)
        if rc not in (1, 7):
            return
        # the broker drops the socket without CONNACK on an expired token: paho would retry it forever
        try:
            token = self._token_after_rejection()
        except _SESSION_ERRORS as exc:
            logger.info("MQTT token refresh after disconnect: %s", type(exc).__name__)
            return
        self._mqtt.set_token(token)

    def _token_after_rejection(self) -> str:
        """The remote token to use after the broker rejected one: refreshed, unless it was refreshed less than
        MIN_FORCED_REFRESH_S ago (a token from the future, clock gone back, counts as old)."""
        remote_at, now = self._session.data.remote_at, self._clock()
        fresh = remote_at is not None and timedelta(0) <= now - remote_at < timedelta(seconds=MIN_FORCED_REFRESH_S)
        return self._session.remote_token(force=not fresh)

    def _on_message(self, topic: str, payload: bytes) -> None:
        logger.debug("mqtt message %s %s", topic, payload)  # payload holds VIN and position
        try:
            data = json.loads(payload)
        except (ValueError, TypeError):
            logger.debug("mqtt message is not JSON")
            return
        if not isinstance(data, dict):
            return
        if topic.startswith(commands.RESPONSE_TOPIC):
            self._on_response(data)
        elif topic.startswith(commands.EVENT_TOPIC):
            self._on_event(data)

    def _on_response(self, data: dict) -> None:
        """Only the pending request (same correlation id; any, when the response has none) is re-sent once on an
        expired token, while recent and under a new correlation id: PSA rejects a replay as duplicate."""
        if "return_code" not in data:
            return
        code, correlation_id = str(data["return_code"]), data.get("correlation_id")
        pending = self._pending
        answers = pending is not None and correlation_id in (None, pending.correlation_id)
        if answers:
            self._pending = None
        kind = pending.cmd.kind if answers else "command"
        if code == "0":
            logger.info("%s accepted", kind)
        elif code == "400":
            logger.info("%s: remote token expired", kind)
            try:
                token = self._token_after_rejection()
            except _SESSION_ERRORS as exc:
                logger.warning("remote token refresh failed: %s", type(exc).__name__)
                return
            self._mqtt.set_token(token)
            now = self._clock()
            if answers and not pending.resent and now - pending.sent_at < timedelta(seconds=RESEND_MAX_AGE_S):
                correlation_id = self._publish(pending.cmd, now)
                if correlation_id is not None:
                    self._pending = dataclasses.replace(pending, correlation_id=correlation_id, resent=True)
                    logger.info("%s sent again", kind)
            else:
                logger.info("%s not sent again (not pending, already re-sent or too old)", kind)
        else:
            logger.info("%s failed: %s %s", kind, code, data.get("reason", "?"))

    def _on_event(self, data: dict) -> None:
        vin = data.get("vin")
        if not isinstance(vin, str) or self.vehicle(vin) is None:
            return
        now = self._clock()
        programs = _dict(data.get("precond_state")).get("programs")
        if isinstance(programs, dict) and programs:
            self._programs = {**self._programs, vin: programs}
        locking = _dict(data.get("doors_state")).get("doors_locking_state")
        if isinstance(locking, int) and not isinstance(locking, bool):
            locked = MQTT_DOORS_LOCKING_STATE.get(locking)
            if locked is None:
                logger.warning("unknown doors_locking_state %s", locking)
            else:
                self._lock_state = {**self._lock_state, vin: (locked, _event_date(data.get("date"), now))}
        last = self._latest.get(vin)
        if last is None:
            return  # nothing to merge into before the first REST read: the next poll catches up
        charging_state = _dict(data.get("charging_state"))
        snap = merge_mqtt_event(last, {**data, "charging_state": charging_state})
        if snap is None:
            return
        self._latest = {**self._latest, vin: snap}
        self._observe("mqtt", vin, snap.soc, snap.at,
                      " ".join(f"{k}={_scalar(charging_state.get(k))}" for k in OBS_MQTT_FIELDS))
        for cb in self._subscribers.get(vin, ()):
            try:
                cb(snap)
            except Exception:
                logger.exception("snapshot subscriber failed")

    def _observe(self, source: str, vin: str, soc: float | None, at: datetime, fields: str) -> None:
        """One INFO line per change of any logged value (SoC, charging ``fields``, source timestamp) per source and
        car. Scalars only: never the VIN, the position or a sub-object."""
        key = (source, vin)
        line = f"soc={'?' if soc is None else f'{soc:g}'} {fields}"
        if self._observed.get(key) == (line, at):
            return
        self._observed = {**self._observed, key: (line, at)}
        logger.info("obs %s %s at=%s %s", source, line, _stamp(at), self._car(vin))
