# PSA account owner — Plan 1: session and transport — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the PSA login/token/MQTT layer with one account owner thread that does all PSA I/O, classifies errors, persists every token before using it, and raises honest alerts; the app is deployable at the end.

**Architecture:** `psa/session.py` is a synchronous state machine for the two token pairs (injected HTTP and clock, no threads). `psa/account.py` owns one thread and an inbox; every REST call, token call and MQTT publish runs there. `PsaGateway(account, vin)` keeps the existing `CarGateway` protocol, so the engine, history, API routers and fake gateway are untouched.

**Tech Stack:** Python 3.12, FastAPI, requests, paho-mqtt 1.6, pycryptodomex, SQLModel/SQLite, pytest, ruff; Vite/React/TS + vitest for the one frontend change.

**Spec:** `docs/superpowers/specs/2026-12-30-psa-account-owner-design.md` (approved 30/12/2026). Plan 2 (spec 7.5 car state, 7.6 scheduling rule changes) is written after this one ships.

**When saved for execution:** copy this file to `docs/superpowers/plans/2026-12-30-psa-account-owner-plan1.md`.

## Deviation from the spec (decided while planning — owner to confirm)

Spec 7.1 says the per-car `Poller` disappears and the scheduler becomes a pure function in plan 1. This plan **keeps `Poller` as a per-car thread that does no PSA I/O itself**: it decides when to read or wake and asks the owner through the gateway. Reason: the engine holds its own lock while calling the gateway from timer and API threads; if the owner thread also called into the engine (to feed it, or to ask `verification_pending()`), the two would deadlock. With the poller outside the owner, the owner never waits on an engine. Every spec goal and anti-goal still holds (no PSA request or token write off the owner thread). The pure-function scheduler moves to plan 2, where its rules change anyway. Task 13 records this in the spec.

## Global Constraints

- All PSA I/O (token endpoints, REST, MQTT connect/publish, session file writes) happens on the account owner thread, or in a setup step that runs while the account is stopped. Nothing else.
- Every token response is saved to `/data/psa_session.json` (tmp + fsync + `os.replace`, mode 0600) **before** the new token is used.
- Never at INFO or above: tokens, passwords, PIN, SMS code, VIN, position, raw PSA bodies. Allowed: HTTP status, PSA `error` and `error_description`, exception type.
- No database schema change. `psacc/store.py` tables are not edited.
- Existing pt texts asserted by tests stay unchanged; every new text has `pt` and `en` in `psacc/i18n.py`.
- Facts in `backend/psacc/psa/NOTES.md` hold (program hour in Azores local time; `plugged`/`charging` from REST only).
- Constants (named, in `psa/session.py`): `ACCESS_MARGIN_S = 60`, `REMOTE_TTL_S = 890`, `REMOTE_KEEPALIVE_S = 6 * 3600`, `BACKOFF_S = (30, 120, 600, 1800)`, `OTP_BUDGET = 4` per rolling 24 h, `OTP_RETRY_S = (1800, 7200)`.
- Python line length 120; `ruff check psacc tests` clean; commands from `backend/` with `.venv/Scripts/python`.
- Commits: Conventional Commits, on branch `feat/psa-account-owner`, each ending with the `Co-Authored-By` line.

## Review Focus

1. Session file corrupt, truncated, or with unknown keys at startup → state `login_required`, the app starts, nothing raises. (Task 2)
2. Token response 200 without `refresh_token` or without `expires_in` → the previous refresh token is kept; a missing expiry means "valid until a 401". (Task 3)
3. Any exception inside an owner job (malformed MQTT JSON, event without `vin`, unknown `return_code`, a subscriber raising) → logged, the owner thread keeps running. (Task 8)
4. `Account.call()` when the account is stopped, or the owner is busy longer than the timeout → raises `AccountBusy`, which the API turns into its existing "command failed" answer; no request hangs. (Tasks 8, 10)
5. Wall clock jumps backwards → keepalive and back-off still fire (compare with "not before" times, never with elapsed-since on a value from the future). (Task 4)

---

## File map

Create (all under `backend/`):
- `psacc/psa/session.py` — `SessionData`, load/save, `Session` (both token pairs, error classes, state).
- `psacc/psa/commands.py` — pure builders of MQTT command messages (port of `mqtt_request.py` + the payloads in `RemoteClient.py`).
- `psacc/psa/mqtt.py` — `MqttLink`, thin paho wrapper whose callbacks only forward.
- `psacc/psa/account.py` — `Account` (owner thread, inbox, health).
- `tests/psa_fakes.py` — `FakeHttp`, `FakeMqtt`, `FakeClock`, `make_session_data()`.
- `tests/test_session_store.py`, `test_session_oauth.py`, `test_session_remote.py`, `test_otp_state.py`, `test_commands.py`, `test_account.py`, `test_account_health.py`.

Modify:
- `psacc/main.py` (file log), `psacc/psa/rest.py`, `psacc/psa/otp/otp.py`, `psacc/psa/setup/app_decoder.py`, `psacc/gateway.py`, `psacc/poller.py`, `psacc/setup_flow.py`, `psacc/api/__init__.py`, `psacc/api/setup.py`, `psacc/api/status.py`, `psacc/i18n.py`, `psacc/notify.py`, `pyproject.toml`, `requirements.lock`, `CLAUDE.md`, `README.md`.
- `frontend/src/components/SetupWizard.tsx`, `frontend/src/layout/Shell.tsx`, `frontend/src/api.ts`, `frontend/src/i18n/*` (+ their tests).

Delete (Task 13): `psacc/psa/RemoteClient.py`, `oauth.py`, `RemoteCredentials.py`, `AccountInformation.py`, `mqtt_request.py`, `psacc/psa_client.py`, `psacc/spike_report.py`, `scripts/spike_deferred.py`, and tests `test_oauth.py`, `test_psa_client.py`, `test_refresh_remote_token.py`, `test_remote_client_mqtt.py`, `test_sms_otp_code.py`, `test_spike_*.py`; `psacc/car.py`, `car_model.py`, `car_model_repository.py` only if nothing imports them by then.

Kept as is: `psacc/psa/models.py`, `constants.py`, `psa/setup/apk_parser.py`, `github.py`, `headless_oauth.py`, `paths.py`, `psa/otp/load.py`, `oaep.py`, `tokenizer.py`, `fake_gateway.py`, everything in `automation/`, `history/`, `tariff/`, `store.py`.

---

### Task 1: Branch, spec commit, rotating file log

**Files:** Modify `psacc/main.py`; Test `tests/test_logging.py`.

**Interfaces:** Produces `configure_logging()` that also writes `<DATA_DIR>/logs/psacc.log`.

- [ ] **Step 1:** `git checkout -b feat/psa-account-owner`; `git add docs/superpowers/specs/2026-12-30-psa-account-owner-design.md`; commit `docs: design for the PSA account owner rewrite`.
- [ ] **Step 2: Failing test** in `tests/test_logging.py`:

```python
def test_file_log_rotates_under_data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    handler = main.file_log_handler()
    assert Path(handler.baseFilename) == tmp_path / "logs" / "psacc.log"
    assert (handler.maxBytes, handler.backupCount) == (2_000_000, 4)
    assert handler.level == logging.INFO
```

- [ ] **Step 3:** Run `.venv/Scripts/python -m pytest tests/test_logging.py -q` → FAIL (`file_log_handler` missing).
- [ ] **Step 4:** Add `file_log_handler() -> RotatingFileHandler` to `psacc/main.py` (creates the `logs` dir, `LOG_FORMAT`) and attach it in `configure_logging()`; a failure to open the file logs a warning to stdout and continues.
- [ ] **Step 5:** Run the test → PASS. Commit `feat: rotating application log under the data dir`.

### Task 2: Session data and persistence

**Files:** Create `psacc/psa/session.py`, `tests/psa_fakes.py`, `tests/test_session_store.py`.

**Interfaces — Produces:**

```python
@dataclass
class SessionData:
    client_id: str; client_secret: str; realm: str; brand: str; country_code: str; customer_id: str
    vehicles: list[dict] = field(default_factory=list)      # {"vin","id","brand","label"}
    oauth_refresh: str | None = None; oauth_access: str | None = None; oauth_expires_at: datetime | None = None
    remote_refresh: str | None = None; remote_access: str | None = None; remote_at: datetime | None = None
    otp: dict | None = None                                  # activated OTP state (Task 5)
    otp_used: list[datetime] = field(default_factory=list)   # codes generated, for the budget
    otp_rejections: int = 0; otp_retry_at: datetime | None = None
def session_path() -> Path                    # settings.DATA_DIR / "psa_session.json"
def load_session(path: Path | None = None) -> SessionData | None
def save_session(data: SessionData, path: Path | None = None) -> None
```

`tests/psa_fakes.py`: `make_session_data(**over) -> SessionData` with dummy credentials; `FakeClock(start)` callable with `.advance(seconds)`.

- [ ] **Step 1: Failing tests:**

```python
def test_round_trip_keeps_every_field_and_utc(tmp_path):
    data = make_session_data(oauth_refresh="r1", oauth_expires_at=datetime(2026, 12, 30, 12, tzinfo=UTC),
                             otp={"k": "v"}, otp_used=[datetime(2026, 12, 30, 11, tzinfo=UTC)])
    save_session(data, tmp_path / "s.json")
    assert load_session(tmp_path / "s.json") == data

def test_file_is_owner_only_and_no_tmp_left(tmp_path):      # skip the mode assert on Windows
    save_session(make_session_data(), tmp_path / "s.json")
    assert [p.name for p in tmp_path.iterdir()] == ["s.json"]

@pytest.mark.parametrize("text", ["", "{", "[]", '{"client_id": "x"}'])
def test_corrupt_or_incomplete_file_is_no_session(tmp_path, text):
    (tmp_path / "s.json").write_text(text)
    assert load_session(tmp_path / "s.json") is None

def test_unknown_keys_are_ignored(tmp_path): ...            # extra key in the JSON -> loads, key dropped
def test_missing_file_is_no_session(tmp_path): ...
```

- [ ] **Step 2:** Run → FAIL (module missing).
- [ ] **Step 3:** Implement. JSON with ISO-8601 UTC datetimes; write = tmp file opened with `os.open(..., 0o600)`, flush, `os.fsync`, `os.replace` (the pattern of `store.save_psa`).
- [ ] **Step 4:** Run → PASS. Commit `feat(psa): session file`.

### Task 3: Session — OAuth pair

**Files:** Modify `psacc/psa/session.py`, `tests/psa_fakes.py`; Create `tests/test_session_oauth.py`.

**Interfaces — Produces:**

```python
class Transient(Exception): ...        # passing error; .retry_at: datetime
class LoginRequired(Exception): ...
class OtpRequired(Exception): ...
Http = Callable[..., requests.Response]   # same call shape as requests.Session().request(method, url, **kw)

class Session:
    def __init__(self, data: SessionData, http: Http, clock: Callable[[], datetime] = utcnow,
                 save: Callable[[SessionData], None] = save_session,
                 otp_code: Callable[[dict], tuple[str, dict]] | None = None): ...
    data: SessionData
    def access_token(self) -> str            # valid OAuth access token; refreshes when needed
    def invalidate_access(self) -> None      # caller got a 401 with it
    def login_with_code(self, code: str, code_verifier: str, redirect_uri: str) -> None
```

`tests/psa_fakes.py`: `FakeHttp(script)` — a callable taking a list of responses (`resp(status, json_or_text)`) or exceptions, recording `.calls` (method, url, kwargs); `resp()` builds a `requests.Response`.

Request shapes are the ones the current code sends — read `oauth2_client/credentials_manager.py` (`_token_request`, `_refresh_token`) in the venv and `psacc/psa/oauth.py`, and reproduce them exactly with plain `http("POST", realm_info[realm]["oauth_url"], ...)`: HTTP basic auth with client id/secret, form body with `grant_type`, `refresh_token` or `code` + `redirect_uri` + `code_verifier`, `scope` as today. Timeout 20 s.

Rules: refresh when `oauth_access` is None, or `oauth_expires_at` is within `ACCESS_MARGIN_S`, or after `invalidate_access()`. Response `expires_in` missing → `oauth_expires_at = None` (valid until a 401). Response without `refresh_token` → keep the previous one. Save, then return. Network error / timeout / 5xx / 429 / non-JSON → `Transient` with `retry_at = now + BACKOFF_S[n]` (n grows per consecutive failure, capped, reset on success); until `retry_at`, calls raise `Transient` without any HTTP. JSON `error == "invalid_grant"`, or 400/401 with an `error` field → set a persistent login-required flag (in memory) and raise `LoginRequired`; later calls raise it without HTTP until `login_with_code` succeeds. Every outcome logs one INFO/ERROR line: token name, class, HTTP status, `error`, `error_description`.

- [ ] **Step 1: Failing tests** (each builds `Session(make_session_data(oauth_refresh="r1"), FakeHttp([...]), FakeClock(T0), save=saved.append)`):

```python
def test_refresh_saves_before_returning():
    # FakeHttp returns {"access_token":"a2","refresh_token":"r2","expires_in":3600}
    assert s.access_token() == "a2"
    assert saved[-1].oauth_refresh == "r2" and saved[-1].oauth_access == "a2"
    assert saved[-1].oauth_expires_at == T0 + timedelta(seconds=3600)

def test_valid_token_makes_no_request(): ...        # oauth_access set, expires in 10 min -> http.calls == []
def test_expiring_within_margin_refreshes(): ...    # expires in 30 s -> one call
def test_invalidate_forces_refresh(): ...
def test_response_without_refresh_token_keeps_previous(): ...   # saved[-1].oauth_refresh == "r1"
def test_response_without_expires_in_is_valid_until_401(): ...  # second access_token() makes no call

@pytest.mark.parametrize("failure", [requests.ConnectionError(), requests.Timeout(), resp(503, "x"), resp(429, "{}"), resp(200, "<html>")])
def test_passing_errors_are_transient_and_keep_tokens(failure):
    with pytest.raises(Transient): s.access_token()
    assert s.data.oauth_refresh == "r1" and saved == []

def test_transient_backs_off_30s_2min_10min_30min(): ...   # no HTTP before retry_at; delays 30,120,600,1800,1800
def test_invalid_grant_is_login_required_and_sticky():
    # resp(400, {"error":"invalid_grant","error_description":"..."})
    with pytest.raises(LoginRequired): s.access_token()
    with pytest.raises(LoginRequired): s.access_token()
    assert len(http.calls) == 1

def test_login_with_code_clears_login_required_and_saves(): ...
def test_log_lines_never_contain_tokens(caplog): ...   # "r1", "a2", "r2" absent from caplog.text; "invalid_grant" present
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS. Commit `feat(psa): session OAuth tokens with error classes`.

### Task 4: Session — remote pair, OTP recovery, state

**Files:** Modify `psacc/psa/session.py`; Create `tests/test_session_remote.py`.

**Interfaces — Consumes:** Task 3. `otp_code(state: dict) -> tuple[str, dict]` returns a fresh code and the advanced OTP state, raises `ConfigException` (from `psacc.psa.otp.otp`) when the state is unusable. **Produces:**

```python
class Session:
    def remote_token(self, force: bool = False) -> str   # MQTT access token
    def otp_activated(self, otp: dict) -> None           # new OTP state from the wizard: resets rejections/retry, saves
    @property
    def state(self) -> Literal["ok", "degraded", "login_required", "otp_required"]
    def next_due(self) -> datetime                       # when tick() next has something to do
    def tick(self) -> None                               # keepalive refresh / due retry; never raises
```

Requests (shapes from `RemoteClient._refresh_remote_token`, `_get_remote_access_token`): `POST REMOTE_URL + client_id`, headers `x-introspect-realm`, `accept: application/hal+json`, `User-Agent: okhttp/4.8.0`, `Authorization: Bearer <access_token()>`, JSON `{"grant_type":"refresh_token","refresh_token":...}` or `{"grant_type":"password","password": <otp code>}`.

Rules:
- `remote_token()` returns `remote_access` if `remote_at` is younger than `REMOTE_TTL_S` and not `force`; otherwise refreshes. It calls `access_token()` first and **does not** force an OAuth refresh.
- Remote answer 401 → `invalidate_access()`, one retry; still 401 → `Transient`.
- Passing errors → `Transient` with the same back-off ladder (own counter).
- Refresh answered `invalid_grant` (or `remote_refresh` is None) → OTP grant, if allowed: `otp` present, fewer than `OTP_BUDGET` entries of `otp_used` in the last 24 h, and `now >= otp_retry_at`. Not allowed by budget or retry time → `Transient(retry_at=when it frees up)`. `otp` is None or `otp_code` raises `ConfigException` → OTP-required flag, raise `OtpRequired`.
- OTP grant: append `now` to `otp_used` and store the advanced OTP state, **save**, then send. Success → `otp_rejections = 0`, tokens saved. `invalid_grant` → `otp_rejections += 1`; 1st → `otp_retry_at = now + 1800`, 2nd → `now + 7200`, 3rd → OTP-required flag; save; raise `Transient` (1st, 2nd) or `OtpRequired` (3rd).
- `state`: `login_required` if that flag; else `otp_required` if that flag; else `degraded` if the last OAuth or remote operation failed or an OTP retry is pending; else `ok`.
- `next_due()` = earliest of: `remote_at + REMOTE_KEEPALIVE_S` (now if `remote_at` is None and `remote_refresh` or `otp` exists), any pending `retry_at`. `tick()` calls `remote_token(force=True)` when due and swallows the three exceptions.
- A stored time later than `now` (clock went back) counts as due now.

- [ ] **Step 1: Failing tests:**

```python
def test_fresh_remote_token_makes_no_request(): ...
def test_remote_refresh_rotates_and_saves_before_returning(): ...
def test_remote_refresh_does_not_refresh_valid_oauth():
    # oauth_access valid; one remote call only
    assert [c.url for c in http.calls] == [REMOTE_URL + "cid"]
def test_remote_401_refreshes_oauth_once_then_retries(): ...
def test_passing_error_never_spends_an_otp_code():
    # resp(503) on the remote refresh
    with pytest.raises(Transient): s.remote_token(force=True)
    assert otp_calls == [] and s.state == "degraded"
def test_invalid_grant_uses_one_otp_code_and_recovers():
    # refresh -> invalid_grant ; password grant -> tokens
    assert s.remote_token(force=True) == "ra2"
    assert len(s.data.otp_used) == 1 and s.state == "ok"
def test_otp_state_is_saved_before_the_grant_is_sent(): ...   # saved[-1].otp == advanced state when http sees the password grant
def test_otp_rejected_retries_at_30min_then_2h_then_otp_required():
    # three invalid_grant answers to the password grant, clock advanced past each retry
    ...
    assert s.state == "otp_required"
    with pytest.raises(OtpRequired): s.remote_token(force=True)
def test_no_otp_attempt_before_retry_time(): ...     # Transient, otp_calls unchanged
def test_budget_of_4_codes_per_24h(): ...            # 5th within 24 h -> Transient, no otp call; allowed again after 24 h
def test_missing_otp_state_is_otp_required_at_once(): ...
def test_config_exception_is_otp_required(): ...
def test_keepalive_due_every_6h_and_tick_refreshes(): ...   # next_due() == remote_at + 6 h; tick() at that time makes the call
def test_tick_never_raises(): ...
def test_clock_going_backwards_still_fires_keepalive(): ...  # remote_at in the future -> next_due() <= now
def test_otp_activated_resets_rejections(): ...
def test_oauth_login_required_wins_in_state(): ...
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS. Commit `feat(psa): remote token with budgeted OTP recovery and session state`.

### Task 5: OTP state as JSON

**Files:** Modify `psacc/psa/otp/otp.py`; Create `tests/test_otp_state.py`.

**Interfaces — Produces:**

```python
def activate(sms_code: str, pin: str, previous: dict | None = None) -> dict   # new activated OTP state
def generate_code(state: dict) -> tuple[str, dict]                              # (code, advanced state); ConfigException if unusable
```

The arithmetic in `Otp`, `load.py`, `oaep.py`, `tokenizer.py` is **not changed**. Add `Otp.to_dict()` / `Otp.from_dict()` covering every attribute `__getstate__` pickles today (including the nested `IWData`), with `cipher` rebuilt as `__setstate__` does. `activate` is `new_otp_session` without `save_otp` (it reuses `previous["device_id"]`); `generate_code` is `from_dict` → `get_otp_code()` → `to_dict`. `save_otp`, `load_otp`, `otp_path`, `RenameUnpickler` and the `pickle` import stay until Task 13 (the old code still uses them).

- [ ] **Step 1: Failing tests.** Stub `requests.get` in `psacc.psa.otp.otp` with recorded-shape XML answers (reuse the fixtures of `tests/test_sms_otp_code.py` / `tests/data` if they contain them; otherwise build an `Otp`, fill `Kfact`/`Kiw`/`data` fields by hand, and stub `activation_start`/`activation_finalyze`):

```python
def test_dict_round_trip_equals_pickle_round_trip():
    otp = make_activated_otp()                     # deterministic fields
    via_pickle = pickle.loads(pickle.dumps(otp))
    via_dict = Otp.from_dict(json.loads(json.dumps(otp.to_dict())))
    assert via_dict.__getstate__() == via_pickle.__getstate__()
    assert via_dict._get_otp_code() == via_pickle._get_otp_code()

def test_generate_code_matches_old_object_and_advances_state(): ...
    # same starting state: old `otp.get_otp_code()` and `generate_code(state)[0]` agree; returned state != input state
def test_generate_code_on_garbage_raises_config_exception(): ...   # {} and {"Kiw": None}
def test_state_dict_is_json_serialisable(): ...
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS. Commit `feat(psa): OTP state as a plain dict`.

### Task 6: REST client on the session

**Files:** Modify `psacc/psa/rest.py`, `tests/test_psa_rest.py`.

**Interfaces — Produces:** `PsaRest(session: Session, http: Http, base_url: str = BASE_URL)` with `vehicles() -> list[VehicleRef]`, `status(vehicle_id: str) -> VehicleStatus`. Raises `Transient`, `LoginRequired` (from the session) or `requests.HTTPError`.

- [ ] **Step 1: Rewrite the tests** of `tests/test_psa_rest.py` against the new constructor, keeping every payload assertion, and add:

```python
def test_401_invalidates_and_retries_once():
    # status 401 then 200; session.access_token returns "a1" then "a2"
    assert rest.status("id1") is not None
    assert [c.kwargs["headers"]["Authorization"] for c in http.calls] == ["Bearer a1", "Bearer a2"]
def test_second_401_raises_http_error_without_third_call(): ...
def test_5xx_retried_once(): ...
def test_client_id_and_realm_come_from_session_data(): ...
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement (same URL, params and headers as today). **Step 4:** Run → PASS. Commit `refactor(psa): REST client uses the session`.

### Task 7: MQTT command builders and link

**Files:** Create `psacc/psa/commands.py`, `psacc/psa/mqtt.py`, `tests/test_commands.py`.

**Interfaces — Produces:**

```python
# commands.py
@dataclass(frozen=True)
class Command:
    kind: str            # "wakeup" | "charge" | "precondition" | "lock" | "horn" | "lights"
    vin: str
    topic: str           # suffix, e.g. "/VehCharge/state"
    params: dict
def wakeup(vin) -> Command; def charge(vin, hour, minute, mode: Literal["charge", "defer"]) -> Command
def precondition(vin, on: bool, programs: dict | None) -> Command; def lock(vin, locked: bool) -> Command
def horn(vin, count: int) -> Command; def lights(vin, duration_s: int) -> Command
def encode(cmd: Command, customer_id: str, token: str, now: datetime) -> tuple[str, str, str]   # (full topic, json payload, correlation_id)
def mqtt_customer_id(data: SessionData) -> str        # AccountInformation.get_mqtt_customer_id, same result
RESPONSE_TOPIC = "psa/RemoteServices/to/cid/"; EVENT_TOPIC = "psa/RemoteServices/events/MPHRTServices/"

# mqtt.py
class MqttLink:
    def __init__(self, on_connect: Callable[[], None], on_disconnect: Callable[[int], None],
                 on_message: Callable[[str, bytes], None]): ...
    def connect(self, token: str, topics: list[str]) -> None    # async; subscribes on CONNACK, then calls on_connect
    def set_token(self, token: str) -> None                      # used by paho's next reconnect
    def publish(self, topic: str, payload: str) -> None
    def connected(self) -> bool
    def stop(self) -> None
```

Payloads, topics, correlation-id format and the host/port (`mwa.mpsa.com:8885`, TLS, MQTT 3.1.1, username `IMA_OAUTH_ACCESS_TOKEN`) are copied from `RemoteClient.py` / `mqtt_request.py` / `constants.py`. `MqttLink` callbacks do nothing but forward; it has no token or retry logic (no unit test: it is exercised through `FakeMqtt` in Task 8 and on the real car in Task 13).

- [ ] **Step 1: Failing tests** — port the payload assertions of `tests/test_remote_client_mqtt.py`:

```python
def test_charge_defer_payload():
    cmd = commands.charge("VIN1", 0, 10, "defer")
    assert (cmd.topic, cmd.params) == ("/VehCharge", {"program": {"hour": 0, "minute": 10}, "type": "delayed"})
def test_charge_now_is_immediate(): ...
def test_wakeup_payload(): ...        # "/VehCharge/state", {"action": "state"}
def test_lock_unlock_horn_lights_precondition_payloads(): ...   # precondition without programs uses DEFAULT_PRECONDITIONING_PROGRAM
def test_encode_has_token_customer_vin_and_fresh_correlation_id():
    topic, payload, cid = commands.encode(cmd, "AP-123", "tok", NOW)
    body = json.loads(payload)
    assert topic == "psa/RemoteServices/from/cid/AP-123/VehCharge"
    assert body["access_token"] == "tok" and body["vin"] == "VIN1" and body["correlation_id"] == cid
    assert commands.encode(cmd, "AP-123", "tok", NOW)[2] != cid
def test_mqtt_customer_id_matches_old_account_information(): ...   # for brands AP, AC, DS, OP, VX
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS. Commit `feat(psa): MQTT command builders and link`.

### Task 8: Account owner

**Files:** Create `psacc/psa/account.py`, `tests/test_account.py`; Modify `tests/psa_fakes.py` (`FakeMqtt`: records `connect/set_token/publish`, methods `fire_connect()`, `fire_disconnect(rc)`, `fire_message(topic, dict_or_bytes)`).

**Interfaces — Consumes:** `Session` (3, 4), `PsaRest` (6), `commands`, `MqttLink` (7), `snapshot_from_status`, `merge_mqtt_event`, `CarSnapshot` from `psacc.gateway`. **Produces:**

```python
class AccountBusy(Exception): ...      # stopped, or the owner did not answer in time

class Account:
    def __init__(self, session: Session, rest: PsaRest, mqtt: MqttLink, clock: Callable[[], datetime] = utcnow): ...
    def start(self) -> None; def stop(self, timeout: float = 5) -> None      # stop is terminal
    def call(self, fn: Callable[[], T], timeout: float = 45) -> T            # run fn on the owner thread; inline if already there
    # thread-safe wrappers over call():
    def read(self, vin: str, wake: bool = False) -> CarSnapshot              # REST status (after sending a wake-up if asked)
    def send(self, cmd: Command) -> bool                                      # True = published
    # lock-free reads:
    def latest(self, vin: str) -> CarSnapshot | None
    def state(self) -> str                                                    # session.state
    def mqtt_connected(self) -> bool
    def vehicle(self, vin: str) -> dict | None                                # entry of session.data.vehicles
    def lock_state(self, vin: str) -> tuple[bool, datetime] | None
    def subscribe(self, vin: str, cb: Callable[[CarSnapshot], None]) -> None  # MQTT-merged snapshots; cb must not block
    def last_rest_ok(self, vin: str) -> datetime | None
```

Behaviour:
- One daemon thread `psa-account`. Loop: wait on the inbox until the next due time (`session.next_due()`, capped at 60 s), run jobs, then `session.tick()` and the health hook (Task 9). **Every job and hook runs inside `try/except Exception` with `logger.exception`; the loop never exits except on stop.**
- `start()`: enqueue "connect MQTT" (`session.remote_token()` → `mqtt.connect(token, topics)`; topics = response topic for `mqtt_customer_id` + `/#`, and one event topic per vehicle VIN). A `Transient`/`OtpRequired`/`LoginRequired` here is logged and retried on later ticks while not connected.
- `read()`: optional wake-up (`send(commands.wakeup(vin))`, skipped with a warning when the 6-per-20-min wake limit is reached — keep that limit, a module constant), then `rest.status(vehicle id)` → `snapshot_from_status` → newer MQTT lock state wins (today's rule in `PsaGateway.snapshot`) → stored as latest, `last_rest_ok` set. REST failure raises `RuntimeError("PSA status unavailable")` as today.
- `send()`: refuse (return False, log) the **same kind for the same VIN within 5 s** of the previous one; `session.remote_token()` → `commands.encode` → `mqtt.publish`; remember it as pending (cmd, correlation id, sent at). Session exceptions → False.
- paho callbacks enqueue only. On message: response topic → match `correlation_id` with the pending command (a response without id answers it); `return_code "0"` → log `"<kind> accepted"`; `"400"` → token expired: `remote_token(force=True)`, `mqtt.set_token`, and re-send the pending command **once**, under a new correlation id, only if it answers the pending one and was sent less than 30 s ago; other codes → log `"<kind> failed: <code> <reason>"`. Event topic → remember preconditioning programs and lock state per VIN, `merge_mqtt_event(latest, data)`, store, call that VIN's subscribers.
- On disconnect rc 1 or 7: `remote_token(force=True)` → `mqtt.set_token` (paho reconnects itself); the session's back-off keeps this from hammering.
- Observation log (spec 7.5): one INFO line per **changed** (source, SoC, source timestamp) per car: `obs rest soc=34 at=2026-12-13T00:57:18Z` / `obs mqtt soc=40 at=...` — no VIN (use the car's index in `vehicles`).
- `call()` from another thread waits on a future up to `timeout` → `AccountBusy`; after `stop()` → `AccountBusy` at once. ponytail: REST calls block the owner for up to 20 s each; fine for one user, split I/O per car if that ever matters.

- [ ] **Step 1: Failing tests** (real thread, fakes for I/O; a helper `settle(account)` = `account.call(lambda: None)` to wait for the inbox):

```python
def test_read_returns_and_stores_snapshot(): ...             # latest(vin) == read(vin); last_rest_ok set
def test_read_with_wake_publishes_wakeup_first(): ...
def test_rest_failure_raises_psa_status_unavailable(): ...
def test_send_publishes_with_remote_token_and_returns_true(): ...
def test_same_command_twice_within_5s_is_sent_once():
    assert account.send(commands.wakeup("VIN1")) is True
    assert account.send(commands.wakeup("VIN1")) is False
    assert len(mqtt.published) == 1
def test_response_400_refreshes_token_and_resends_once_with_new_id(): ...
def test_response_400_for_old_or_unknown_request_is_not_resent(): ...
def test_disconnect_rc7_refreshes_remote_token_and_sets_it(): ...
def test_mqtt_event_merges_soc_and_notifies_subscriber(): ...
def test_event_before_first_rest_read_is_ignored(): ...

def test_token_requests_are_never_concurrent():
    # FakeHttp handler sleeps 50 ms and counts in-flight calls; 8 threads call account.send / account.read
    # while mqtt.fire_disconnect(7) and fire_message(400 response) are injected
    assert http.max_in_flight == 1
def test_every_rotation_is_saved_before_the_next_request(): ...   # saved tokens always include the last response's refresh token

@pytest.mark.parametrize("payload", [b"not json", b"{}", b'{"return_code": "999"}', b'{"vin": null}', b'{"charging_state": 5, "vin": "VIN1"}'])
def test_bad_messages_do_not_kill_the_owner(payload):
    mqtt.fire_message(commands.RESPONSE_TOPIC + "AP-123/x", payload); mqtt.fire_message(commands.EVENT_TOPIC + "VIN1", payload)
    assert account.read("VIN1") is not None
def test_raising_subscriber_does_not_kill_the_owner(): ...
def test_call_after_stop_raises_account_busy(): ...
def test_call_times_out_with_account_busy(): ...               # owner blocked in a slow fake; call(timeout=0.1)
def test_call_from_owner_thread_runs_inline(): ...
def test_mqtt_connect_retried_after_transient(): ...
def test_observation_logged_once_per_change_without_vin(caplog): ...
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS (run the file 20 times: `pytest tests/test_account.py -q --count 20` if `pytest-repeat` is present, else a shell loop; no flake allowed). Commit `feat(psa): account owner thread`.

### Task 9: Health, alerts, watchdog

**Files:** Modify `psacc/psa/account.py`, `psacc/i18n.py`, `psacc/notify.py`; Create `tests/test_account_health.py`; Modify `tests/test_i18n.py`, `tests/test_notify.py` if they enumerate keys.

**Interfaces — Produces:** `Account(..., notifier: Notifier | None = None)`; health check runs on each owner tick. New i18n keys (pt / en), `alert.psa_auth` unchanged:

- `alert.psa_otp`: "🔑 PSACC: a PSA pede nova validação. Refaça só o SMS e o PIN em Definições." / "🔑 PSACC: PSA needs a new validation. Redo only the SMS and PIN in Settings."
- `alert.psa_restored`: "✅ PSACC: ligação à PSA reposta." / "✅ PSACC: PSA connection restored."
- `alert.no_data`: "⚠️ PSACC: sem dados da PSA há {hours} h." / "⚠️ PSACC: no data from PSA for {hours} h."

New notification type in `NOTIFICATION_TYPES`: `NotificationType("no_data", "failures", True)` with label/description keys in both languages. `alert.psa_otp` and `alert.psa_restored` are sent under the existing `psa_auth` type.

Rules: `login_required` → `alert.psa_auth` once per episode; `otp_required` → `alert.psa_otp` once per episode; back to `ok` after either → `alert.psa_restored` once. `degraded` alone sends nothing. MQTT not connected for 15 min → `alert.mqtt` once per episode (rule moved from `Poller._check_mqtt`). Watchdog: for a car, no successful REST read for `NO_DATA_ALERT_AFTER = 6 h` since start or since the last success → `alert.no_data` once per episode (hours rounded down), reset on the next success. Heartbeat: one INFO line per hour: `account alive state=<state> mqtt=<bool> last_rest_ok=<age min>`.

- [ ] **Step 1: Failing tests** (drive `account._health(now)` directly with a `FakeNotifier` recording `(kind, msg)`):

```python
def test_login_required_alerts_once_with_existing_text(): ...     # ("psa_auth", t("alert.psa_auth")) exactly once over 3 ticks
def test_otp_required_alerts_with_its_own_text(): ...
def test_restored_message_once_after_an_episode(): ...
def test_degraded_alone_is_silent(): ...
def test_login_required_then_otp_required_are_two_episodes(): ...
def test_mqtt_down_15_min_alerts_once(): ...
def test_no_data_for_6h_alerts_once_and_resets_on_success(): ...
def test_heartbeat_logged_hourly(caplog): ...
def test_notifier_failure_does_not_stop_health(): ...
def test_new_texts_exist_in_pt_and_en(): ...
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS. Commit `feat(psa): honest connection alerts and no-data watchdog`.

### Task 10: Gateway view, poller without PSA concerns, runtime wiring

**Files:** Modify `psacc/gateway.py`, `psacc/poller.py`, `psacc/api/__init__.py`, `psacc/api/status.py`, `psacc/api/control.py` (only if needed for `AccountBusy`); Tests `tests/test_gateway.py`, `tests/test_poller.py`, `tests/test_api.py`, `tests/test_multi_car.py`.

**Interfaces — Consumes:** `Account` (8, 9), `commands` (7). **Produces:**

```python
class PsaGateway:                       # still satisfies CarGateway
    def __init__(self, account: Account, vin: str): ...
    account: Account
    def psa_state(self) -> str          # account.state()
```

`CarGateway` gains `psa_state() -> str`; `FakeGateway.psa_state()` returns `"ok"`. Mapping: `name()` from `account.vehicle(vin)` (same formatting as today); `snapshot(refresh)` → `account.read(vin, wake=refresh)`; `set_charge_mode` / `precondition` / `lock` / `horn` / `lights` → `account.send(commands....)`; `mqtt_connected()` → account; `auth_ok()` → `account.state() in ("ok", "degraded")`; `subscribe(cb)` → `account.subscribe(vin, cb)`. `AccountBusy` inside a command → return False; inside `snapshot` → `RuntimeError("PSA status unavailable")`. `snapshot_from_status`, `merge_mqtt_event`, `CarSnapshot`, `parse_psa_datetime` are unchanged.

`Poller`: remove `save_tokens`, `psa_token_saver`, `health_alerts`, `_check_auth`, `_check_mqtt`, `AUTH_ERRORS` and the imports of `RemoteException` / `OAuthError`; scheduling rules untouched.

`api/__init__.py`: `Poller(gateway, engine, state.notifier, cars=car_store)`; `_close_gateways` stops each distinct `gateway.account`; `start_car` unchanged otherwise. `api/status.py` and `/api/setup/state` add `"psa_state"` (gateway None → `"login_required"`).

- [ ] **Step 1: Rewrite `tests/test_gateway.py`** for `PsaGateway(account, vin)` with a stub account (keep every `snapshot_from_status` / `merge_mqtt_event` test as is), adding:

```python
def test_auth_ok_true_for_ok_and_degraded_false_otherwise(): ...
def test_commands_map_to_builders():       # set_charge_mode("defer", (0, 10)) -> account.send(commands.charge(vin, 0, 10, "defer"))
def test_account_busy_makes_commands_false_and_snapshot_unavailable(): ...
```

  In `tests/test_poller.py` delete the token-saver / auth-alert / MQTT-alert tests (moved to Task 9) and drop the removed constructor arguments; every scheduling test must pass unchanged. In `tests/test_api.py`: `psa_state` present in `/api/status` and `/api/setup/state`.
- [ ] **Step 2:** Run those four files → FAIL. **Step 3:** Implement. **Step 4:** Run `.venv/Scripts/python -m pytest -q` → all pass except tests of modules scheduled for deletion that import `PSAClient` wiring (list them in the commit body; they go in Task 13). Commit `refactor: gateway and poller on the account owner`.

### Task 11: Setup flow on the session

**Files:** Modify `psacc/setup_flow.py`, `psacc/psa/setup/app_decoder.py`, `psacc/api/setup.py`; Tests `tests/test_setup_flow.py`, `tests/test_api.py`.

**Interfaces — Produces:**

```python
# psa/setup/app_decoder.py
@dataclass(frozen=True)
class AppCredentials:
    client_id: str; client_secret: str; realm: str; brand: str; country_code: str; customer_id: str
    user_vehicles: list[dict]            # raw "vehicles" of the user-info answer (for labels)
def fetch_app_credentials(package_name: str, email: str, password: str, country_code: str) -> AppCredentials

# setup_flow.py
def start_login(app_name, email, password, country) -> LoginResult       # unchanged signature and result
def finish_login(code: str) -> None
def request_sms() -> None
def activate_otp(sms_code: str, pin: str) -> None
def otp_ready() -> bool                                                   # session file has an activated OTP state
def load_gateways() -> dict[str, PsaGateway] | None                       # builds Session, PsaRest, MqttLink, Account(notifier), starts it
```

`fetch_app_credentials` is `InitialSetup.__init__` + `__fetch_user_info` with the same requests, minus the `PSAClient` construction. PKCE (`generate_sha256_pkce`), the authorize URL and `redirect_uri` (`<scheme>://oauth2redirect/<country>`) move from `oauth.py` into `setup_flow.py` unchanged; the 36-character code check stays.

`finish_login`: `Session.login_with_code` → `PsaRest.vehicles()` (none → `ValueError`, as today) → labels from `user_vehicles` (today's rule in `InitialSetup.connect`) → **if a session file exists for the same `customer_id`, keep its `otp`, `remote_*` and `otp_*` fields** → save → update `AppConfig.vin/vins` and `store.backfill_vin` exactly as today. `activate_otp`: `otp.activate(sms, pin, previous=data.otp)` → `Session.otp_activated` → delete legacy `psa.json` and `otp.bin` from the data dir if present. `request_sms`: `Session.access_token()` then the same POST as `RemoteClient.get_sms_otp_code`.

`api/setup.py`: every mutating setup endpoint calls `stop_car(request.app)` **before** the flow step and `start_car(request.app)` after it, success or failure (one writer of the session file at a time). `/api/setup/sms` 503 check uses `load_session() is None`. `/api/setup/state`: `otp_ready` from `setup_flow.otp_ready()`. `load_gateways` receives the notifier (change `gateway_factory` to take it, or read `app.state.notifier` in the wiring — whichever touches fewer lines).

- [ ] **Step 1: Rewrite `tests/test_setup_flow.py`** with `FakeHttp`, stubbed `fetch_app_credentials` and headless login:

```python
def test_finish_login_writes_session_and_config(): ...             # session file has oauth tokens + vehicles; cfg.vin / cfg.vins set
def test_relogin_same_customer_keeps_otp_and_remote_tokens(): ...
def test_relogin_other_customer_drops_them(): ...
def test_relogin_keeps_default_car(): ...                           # existing behaviour
def test_no_compatible_vehicle_raises_value_error(): ...
def test_activate_otp_stores_state_resets_rejections_and_deletes_legacy_files(tmp_path): ...
def test_request_sms_uses_access_token_and_raises_on_http_error(): ...
def test_load_gateways_none_without_session_or_vin(): ...
def test_legacy_psa_json_alone_means_not_configured(): ...          # psa.json present, no psa_session.json -> load_gateways() is None
def test_setup_endpoints_stop_then_restart_the_runtime(): ...       # in test_api.py: order of stop_car / flow step / start_car, also when the step raises
def test_errors_never_carry_bodies_or_credentials(caplog): ...
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run the full backend suite → same result as Task 10 Step 4. Commit `feat: PSA setup flow on the new session`.

### Task 12: Frontend — open on SMS/PIN, two banner texts

**Files:** Modify `frontend/src/components/SetupWizard.tsx` (lines ~19-21, 121-123), `frontend/src/layout/Shell.tsx` (line ~26), `frontend/src/api.ts` (status type), `frontend/src/i18n/` (pt + en), `SetupWizard.test.tsx`, the Shell banner test.

**Interfaces — Consumes:** `psa_state: 'ok' | 'degraded' | 'login_required' | 'otp_required'` in `/api/status` and `/api/setup/state` (optional in the types: an old backend omits it).

- Wizard step: `chosen ?? (psa_state === 'otp_required' || (psa_connected && !otp_ready) ? 3 : 1)`; `done` additionally requires `psa_state` not to be `otp_required`.
- Shell banner: shown when `psa_state` is `login_required` or `otp_required` (fallback to `!psa_connected` when the field is absent), keeping the existing hide conditions (`data.car`, the Definições page) for the login case only as they are today; text for `otp_required`: pt "A PSA pede nova validação: refaça o SMS e o PIN em Definições." / en "PSA needs a new validation: redo the SMS and PIN in Settings."

- [ ] **Step 1: Failing tests:**

```tsx
it('opens on the SMS/PIN step when PSA asks for OTP only', ...)      // { psa_connected: false, otp_ready: true, psa_state: 'otp_required', vin: 'V1' } -> step 3 visible
it('still opens on login when login is required', ...)
it('shows the SMS/PIN banner for otp_required', ...)
it('behaves as before when psa_state is missing', ...)
```

- [ ] **Step 2:** `npm test` → FAIL. **Step 3:** Implement. **Step 4:** `npm test && npm run lint && npm run build` → all pass. Commit `feat(ui): say when only SMS/PIN must be redone`.

### Task 13: Remove the old layer, dependencies, docs, full verification

**Files:** the Delete list of the file map; Modify `psacc/psa/otp/otp.py` (remove `save_otp`, `load_otp`, `otp_path`, `RenameUnpickler`, `pickle`), `pyproject.toml` (drop `oauth2-client`), `requirements.lock`, `tests/test_imports.py`, `tests/test_setup_paths.py` if it names `otp.bin`, `CLAUDE.md`, `README.md`, `docs/superpowers/specs/2026-12-30-psa-account-owner-design.md` (note the deviation above in 7.1 and 9).

- [ ] **Step 1: Failing test** in `tests/test_imports.py`:

```python
def test_old_psa_layer_is_gone():
    for name in ("psacc.psa.RemoteClient", "psacc.psa.oauth", "psacc.psa_client", "psacc.psa.mqtt_request", "oauth2_client", "pickle"):
        assert not any(name in line for path in Path("psacc").rglob("*.py") for line in path.read_text(encoding="utf-8").splitlines()
                       if line.startswith(("import ", "from ")))
```

- [ ] **Step 2:** Run → FAIL. **Step 3:** Delete the files and their tests; `grep -rn "car_model\|from psacc.car\|psacc.utils"` and delete `car.py`, `car_model.py`, `car_model_repository.py` and unused helpers of `utils.py` only when nothing imports them.
- [ ] **Step 4:** Regenerate the lock as CLAUDE.md says (`pip uninstall -y oauth2-client`, `pip freeze --exclude-editable > requirements.lock`, drop `colorama` / `win32_setctime`, re-add the two header lines).
- [ ] **Step 5:** Update `CLAUDE.md` (architecture: `psa/session.py`, `psa/account.py`, `psa/commands.py`, `psa/mqtt.py`, the owner rule, session file, log file, alerts, watchdog, `psa_state`; remove `spike_deferred`, `psa.json`, `otp.bin`, "only the default car's poller saves rotated tokens") and the README's setup/deploy section (back up `./data`, rebuild, log in again: login + SMS + PIN; where the log is).
- [ ] **Step 6: Verify, all must pass:**

```bash
cd backend && .venv/Scripts/python -m pytest -q && .venv/Scripts/python -m ruff check psacc tests
cd ../frontend && npm test && npm run lint && npm run build
cd .. && docker build -t psacc .
```

  Then demo mode: `PSACC_FAKE=1 .venv/Scripts/python -m uvicorn psacc.main:app --port 8000`, `GET /api/health` → `{"ok": true, "fake": true}`, `GET /api/status` has `psa_state`.
- [ ] **Step 7: Database safety check:** copy a database produced by `main` (run `main` in fake mode once into a temp data dir), start this branch on that data dir, and compare `sqlite3 psacc.db .schema` before and after → identical; row counts of every table unchanged.
- [ ] **Step 8:** Commit `refactor!: remove the legacy PSA client layer`.
- [ ] **Step 9 (owner, on the real car — not automatable):** deploy on the server (back up `./data` first), log in + SMS + PIN, then confirm in `/data/logs/psacc.log`: `account alive` heartbeat, `obs rest` / `obs mqtt` lines, a wake-up accepted, a "Carregar agora" / defer accepted. Leave it running 48 h and check there was no `psa_auth` alert and that the remote token was refreshed about every 6 h.

---

## Self-review notes

- Spec coverage: 7.2 → Tasks 2-4; 7.3 → 5, 11; 7.4 → 7, 8; 7.5 (logging part only) → 8; 7.7 → 9; 7.8 → 10, 12; 7.9 → 1; 7.10 → 11, 13. Spec 7.5 merge rules and 7.6 are plan 2. The keepalive wake-up is gone because nothing sends it any more (Task 8 has no timer wake-up; Task 4's keepalive is HTTP only).
- Not covered by an automated test, by nature: the real PSA endpoints, OTP against the real server, paho against the real broker — Task 13 Step 9.
