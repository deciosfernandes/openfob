# PSACC — PSA account layer rewrite ("single account owner") — design

Date: 30/12/2026 · Status: draft for approval · Builds on `2026-11-12-psacc-rewrite-design.md` and
`2026-11-13-psacc-plan2-design.md`.

## 1. Intent

The PSA/Stellantis layer (`backend/psacc/psa/`, inherited from upstream and patched six or more times since
November) keeps failing in production. The owner wants it rewritten properly, with everything that depends on
it. Only the **frontend** and the **database** must survive, so that deploying on the production server loses no
history or configuration. Logging in to PSA again after the deploy (login + SMS + PIN) is acceptable.

Success = the app stays connected for weeks without the owner touching it; when it does need the owner, the
alert says exactly what to do; the Painel shows one coherent car state; charges (fast chargers included) are
recorded once, and the battery limit is enforced as well as the car allows.

## 2. Evidence (production, December 2026)

Facts:

- Discord: "sessão PSA expirada" on 19/12, 24/12, 28/12 (twice), "MQTT em baixo" 15 min later twice. Sometimes it
  recovered alone, sometimes the owner had to log in again.
- Container log 02–07/12 (Docker stopped capturing it on 07/12, cause unknown; later logs are lost):
  - OAuth token: 161 refreshes, **0 failures** (about 30 a day).
  - Remote (MQTT) token: `can't refresh_remote_token (invalid_grant)` 4 times in 5 days. The fallback (new token
    with an OTP code) worked twice; on 07/12 12:06:27 PSA rejected the OTP grant too (`invalid_grant`), which sets
    `auth_failed` and raises the "session expired" alert. Two remote refreshes ran 5 s apart at that moment.
  - `Vehicle.request.time.out` 97 times (up to 32 a day), `duplicate.message.key` 8 times.
- Database: battery samples drop on 19/12 and are **zero from 23/12** (app blind for a week; the fast charge of
  26/12 was lost for that reason). Every day has about 4 times more sample rows than distinct timestamps (the same
  sample stored 12–13 times). On 13/12 the SoC flips 40 ↔ 34 every ~65 minutes all day with the car parked and
  unplugged: a read at 40, then two minutes later a burst at 34. On 16/12 one charge was split into six sessions
  with impossible SoC values (51→43).

Reading of the code that explains part of it (`psa/RemoteClient.py`, `psa/oauth.py`, `gateway.py`, `poller.py`):

- Tokens are refreshed from several threads and paths: each car's poller, the paho network thread (on disconnect
  and on a 400 response), API requests, the REST 401 retry, the `oauth2_client` library's own 401 handling, and an
  8 h keepalive timer. Persistence is by callbacks plus `finally: save_psa` in three places.
- Every remote token refresh first refreshes (and so rotates) the OAuth token, needed or not.
- Any remote refresh response without `access_token` (whatever the reason) burns an OTP code; OTP codes are
  limited per day (the code assumes 6; not verified against an official source).
- `OAuthError`/`RemoteException` of any kind set `auth_failed`, so a passing error reads as a dead session.
- The 8 h keepalive wakes the car just to refresh a token.
- State: a REST read replaces the whole snapshot, an MQTT event patches SoC/range onto it, and neither checks
  which one is newer; every MQTT event calls the subscribers, which store a sample each time.
- A REST "unplugged" older than 60 min counts as unknown, so a parked car whose REST status is frozen is woken
  every hour, forever.

Not known: why PSA rejects the remote refresh token so often; PSA's real OTP and wake-up limits; whether the REST
block timestamps advance when PSA serves stale values; whether "defer" stops a DC fast charge (the settled fact in
`psa/NOTES.md` was observed on AC).

## 3. Goals

1. **No self-inflicted session loss.** Exactly one place refreshes tokens, one at a time, and persists the result
   before using it.
2. **Honest connection state.** A passing error is retried quietly; "login again" or "redo SMS/PIN" is raised
   only when PSA explicitly rejected the credentials and the automatic recovery is exhausted, and the alert names
   which of the two is needed.
3. **One coherent car state.** Per group of fields, the newest source timestamp wins; an older read never
   replaces a newer one; an unchanged state is not re-emitted (no duplicate samples, no split charge sessions).
4. **Wake-ups that make sense.** No wake-up to keep a token alive; back-off when waking brings nothing new;
   tighter reads while charging fast towards the battery limit.
5. **Diagnosable.** The app writes its own rotating log under `/data/logs/`, with the exact PSA error of every
   token operation.
6. **Deploy without data loss.** Same SQLite file, same schema, no migration step.

## 4. Non-goals

- Frontend changes beyond the minimal one of 7.8 (accepted by the owner); the API stays backward compatible.
- Cleaning history already stored wrong (duplicate samples, the split sessions of 16/12).
- Migrating `psa.json` / `otp.bin`: the owner logs in again.
- New car commands, other manufacturers, changes to tariff/automation policy (`automation/decide.py`).
- Finding a different protocol or library: the OAuth, OTP and MQTT protocol is dictated by Stellantis.

## 5. Anti-goals

- A token refresh, token write or PSA request issued from any thread other than the owner's.
- An alert asking for a new login when none is needed.
- Waking an idle, unplugged car more often than today.
- Tokens, passwords, PIN, SMS code, VIN, position or raw PSA bodies in logs at INFO or above.

## 6. Approaches considered

- **A — single account owner (chosen by the owner).** One thread does all PSA I/O: both token pairs, REST reads
  for every car, MQTT connect/publish. Everyone else sends it requests and reads a consolidated state. Races are
  impossible by construction and tokens are written in one place. Cost: `psa/`, `psa_client.py`, `gateway.py`,
  `poller.py`, `setup_flow.py` are replaced; engine and API adapt at the edges.
- **B — same shape with locks.** Rewrite `psa/` but keep one poller per car and a shared client behind locks.
  Less code touched, but it is the shape that already failed, races return with any later change, and the state
  and duplicate problems still need the poller rewritten.
- **C — patch** (a lock on refresh, error classes, dedupe). Days instead of weeks; it is what was done repeatedly
  since November, and the owner asked for the opposite.

## 7. Design

### 7.1 Shape

```
API threads ─┐                       ┌─ REST  (api.groupe-psa.com)
Engine(s) ───┼─► Account (owner) ────┼─ token endpoints (OAuth, remote, OTP)
paho thread ─┘   one thread, one     └─ MQTT  (mwa.mpsa.com:8885)
  (enqueue only)  inbox queue
                     │
                     ├─ Session   tokens + connection state, persisted to /data/psa_session.json
                     ├─ CarState  one per VIN (pure merge of observations)
                     └─ Scheduler pure: (now, states, config) -> next reads / wake-ups
```

- `Account` owns one thread and one inbox. Inbox items: timer ticks, commands (with a future for the result),
  MQTT messages and connection events (the paho callbacks only enqueue), stop.
- Per car, a thin `CarGateway` view over the account keeps the **existing `CarGateway` protocol**
  (`gateway.py`: `name`, `snapshot`, `set_charge_mode`, `precondition`, `lock`, `horn`, `lights`,
  `mqtt_connected`, `auth_ok`, `subscribe`) so `automation/engine.py`, `history/`, the API routers and
  `fake_gateway.py` keep working. `CarSnapshot` keeps its fields.
- The per-car `Poller` disappears. What the API uses from it (`latest()`, `start()`, `stop()`, the wake-up
  button's poke) is provided by the account/gateway; `app.state.cars` keeps its `vin -> runtime` shape.
- **Deviation (decided while planning plan 1, built so):** the per-car `Poller` stays, as a thread that does no
  PSA I/O itself: it decides when to read or wake and asks the owner through the gateway. Reason: the engine holds
  its own lock while calling the gateway from timer and API threads; if the owner thread also called into the engine
  (to feed it, or to ask `verification_pending()`), the two would deadlock. With the poller outside the owner, the
  owner never waits on an engine. Every goal and anti-goal still holds (no PSA request or token write off the owner
  thread). The pure-function scheduler moves to plan 2, where its rules change anyway.
- Engines are still fed after each emitted snapshot, as the poller did. A command issued from the owner thread
  itself (engine reacting to a snapshot) runs inline instead of waiting on its own inbox.

### 7.2 Session and tokens

State: `ok | degraded | login_required | otp_required`.

- **OAuth pair** (access + refresh). The access token and its expiry are kept (and persisted); it is refreshed
  only when about to expire or after a 401, never as a side effect of something else. Plain `requests` calls to
  the realm's token endpoint; the `oauth2-client` dependency is removed (its hidden refresh on 401 is one of today's
  uncontrolled paths).
- **Remote pair** (MQTT access token, about 15 min; refresh token, about 24 h, rotates on every use). Refreshed
  when a connect or publish needs it, and by a timer every 6 h so the chain never lapses — a plain HTTP refresh,
  **not a car wake-up**. It uses the current OAuth access token.
- **Persist before use.** Each token response is written atomically (tmp + fsync + replace, 0600) to
  `/data/psa_session.json` before the new token is used anywhere. One writer: the owner thread.
- **Error classes**, the only thing that decides the state:

  | What happened | Class | Effect |
  |---|---|---|
  | Timeout, connection error, 5xx, 429, non-JSON body | transient | keep tokens, retry with back-off (30 s, 2 min, 10 min, then every 30 min); state `degraded` |
  | OAuth refresh answered `invalid_grant` (or 400/401 with an OAuth error) | rejected | `login_required` |
  | Remote refresh answered `invalid_grant` | rejected | one OTP grant, within the OTP budget |
  | OTP grant answered `invalid_grant` | rejected, maybe passing (it recovered alone in production) | retry after 30 min and after 2 h; the third rejection in a row gives `otp_required` |
  | Local OTP state missing or unusable | — | `otp_required` at once |

  OTP budget: at most 4 codes per rolling 24 h; when spent, stay `degraded` until it frees up. All the numbers in
  this table are named constants.
- A refresh whose response is lost may have rotated the token on PSA's side; the next attempt is then rejected and
  follows the table. This cannot be avoided from our side; it is logged as such.
- Every token operation logs: which token, the class, the HTTP status and PSA's `error` / `error_description`.
- Legacy `psa.json` and `otp.bin` are ignored. With no session file the state is `login_required` and the setup
  wizard runs. After the first successful login + OTP activation with the new code, the legacy files are deleted.
- A new login while in `login_required` keeps the OTP state and the remote pair and tries them (my call); if PSA
  rejects them the table above leads to `otp_required`.
- `otp_ready` (in `/api/setup/state`) = the session file holds an activated OTP state.

### 7.3 Setup (login, SMS, PIN, app credentials)

Same user-visible flow and the same endpoints (`POST /api/setup/login|code|sms|otp`, `GET /api/setup/state`).
The steps run through the account owner and write the new session file.

**My call, for the owner to veto:** three pieces are *moved and tidied, not re-derived*, because no failure
points at them and they encode Stellantis' protocol, where a subtle difference only shows on a real account:
the OTP arithmetic (`psa/otp/`: inWebo activation and code generation), the APK credential extraction
(`psa/setup/apk_parser.py`, `app_decoder.py`, `github.py`) and the headless browser login
(`psa/setup/headless_oauth.py`). What changes in them: the OTP state is stored as JSON inside the session file
(no pickle), their errors map to the classes of 7.2, and they take their HTTP through the owner. Before the old
OTP code is deleted, a test feeds old and new implementations the same recorded inputs (fixed randomness, stubbed
HTTP) and compares the outputs.

### 7.4 MQTT

- paho-mqtt 1.x stays. Callbacks only enqueue to the owner.
- Connect with the remote access token. Disconnect with rc 1 or 7, or a command response `400`, means "token
  expired": the owner refreshes the remote token (7.2) and reconnects; the pending command is re-sent **once**,
  under a new correlation id, only if it is still recent (today's rule, kept).
- Message formats, topics, the charge/precondition/lock/horn/lights/wake-up payloads and the facts in
  `psa/NOTES.md` are unchanged.
- The owner never sends the same command to the same car twice within a short window (candidate cause of
  `duplicate.message.key`: the startup keepalive and the first poll both waking the car).
- A command still returns "sent" (the engine verifies the effect on the state, as today). Responses are logged
  with the command kind and outcome; wake-up time-outs feed the back-off of 7.6.

### 7.5 Car state

Pure module. An observation = source (`rest` | `mqtt`), field group, values, **source timestamp**. Groups: energy
(SoC, range), charging (plugged, status, rate, next delayed time), position, odometer, doors, preconditioning,
battery health.

- Per group, an observation is applied only if its source timestamp is newer than the one held.
- **SoC and range come from REST only, for now.** On 13/12 the same car (one VIN) had 34 % in 286 rows over 33
  distinct timestamps (repeated reads of one timestamp: the REST pattern) and 40 % in 51 rows with 51 distinct
  timestamps (the MQTT event pattern), both series advancing every hour. "Newest wins" would keep flipping, and
  which value is the true one is not known. Plan 1 logs every observation with its source at INFO (SoC, source,
  source timestamp; no VIN, no position); the final SoC rule is decided in plan 2 from that log, with the owner
  comparing against the car's dashboard. Until then MQTT SoC/range are logged, not applied.
- MQTT still contributes the lock state. `plugged` / `charging` come from REST only (`cable_detected` is
  unreliable).
- `None` still means unknown, never unplugged / not charging.
- `CarSnapshot.at` = newest timestamp of any group; `energy_at` = timestamp of the charging group.
- Subscribers (engine, history) are called only when the resulting snapshot differs from the last one emitted.
- When two sources disagree on a value, the conflict is logged at DEBUG (source, timestamps, values) so the open
  question about REST timestamps can be answered from the log.

### 7.6 Scheduler (reads and wake-ups)

Pure function of (now, car states, config, tariff events, wake history); the owner executes its output. REST
reads without a wake-up stay cheap and periodic (`refresh_min`). The existing wake-up rules (CLAUDE.md, "poller")
are kept, with these changes:

1. **No keepalive wake-up** (7.2 replaces it).
2. **Back-off when waking brings nothing.** If, after a wake-up and the settle time, the REST charging block's
   timestamp did not advance, the "stale" wake interval for that car doubles (60 min → 2 h → 4 h, cap 6 h). It
   resets when REST advances or when the car sends an MQTT event that is not the answer to our own wake-up (the
   car is doing something: read REST now).
3. **Charging towards the limit.** While charging below an enabled battery limit, the next wake-up is planned from
   the observed charging speed (last SoC readings): at half the estimated time to the limit, never closer than the
   wake-up rate limit allows (today 6 per 20 min). This replaces the fixed "15 min / every poll within 8 %". At
   about 1.3 %/min (the fast charge of 12/12) the worst-case overshoot is a few percent.
4. Planned-event, plug-in, pending-verification and open-trip wake-ups are unchanged.

Limit on fast chargers is **best effort**: whether "defer" stops a DC charge is unknown. The outcome of the first
real attempt is logged and recorded in `psa/NOTES.md`.

### 7.7 Alerts and health

- `psa_auth` Discord alert: once per episode, only for `login_required` or `otp_required`, with a different text
  for each (the existing Portuguese text stays for the login case; a new i18n key, pt + en, for SMS/PIN).
- One "PSA connection restored" message when an episode ends.
- `degraded` alone raises nothing; the existing "MQTT down for more than 15 min" alert stays.
- Account-wide alerts are raised by the account (no more "default car's poller").
- **Watchdog (my call):** the app was blind from 23/12 to 30/12. The owner did not log in again in that period and
  MQTT is still down, which fits a dead session, but the logs are lost and it is not proven. Whatever the state
  says, if no REST read of a car succeeded for 6 h, one alert per episode says so ("no data from PSA
  for N hours"), with a new notification type, on by default. The owner thread also logs a heartbeat line hourly.

### 7.8 API

No endpoint removed or changed in shape. `psa_connected` (in `/api/status` and `/api/setup/state`) stays and is
true for `ok` and `degraded`. A new field `psa_state` carries the four-value state.

Frontend, minimal change accepted by the owner (today `SetupWizard.tsx` opens on the SMS/PIN step only when
`psa_connected && !otp_ready`, and the `Shell.tsx` banner shows only when `!psa_connected`, so "redo SMS/PIN only"
cannot be expressed): the wizard opens on the SMS/PIN step when `psa_state == "otp_required"`, the banner shows
for `login_required` and `otp_required` with a text for each (pt + en). Nothing else in the frontend changes.

### 7.9 Logging

`logging.handlers.RotatingFileHandler` on `/data/logs/psacc.log` (5 files × 2 MB), INFO, in addition to stdout.
Same redaction rules as today (tests in `test_logging.py` extended to the new modules).

### 7.10 Database and deploy

- No schema change. New per-account runtime facts that must survive a restart (OTP budget, back-off) go in the
  session file or existing `StateRow` keys.
- Deploy: back up `./data`, build, `docker compose up -d --build`, then login + SMS + PIN in Definições.
- `scripts/spike_deferred.py`, `spike_report.py` and their tests are deleted (their findings live in
  `psa/NOTES.md`; the new log replaces them as the diagnostic).

## 8. Testing

- Session: pure state machine with injected HTTP and clock. One test per row of the table in 7.2, persist-before-
  use ordering, lost response, OTP budget, the 6 h remote refresh.
- Owner: with fake transports, concurrent API commands + timers + MQTT events never produce two token requests in
  flight, and every rotation is on disk before the next request.
- Car state: the 13/12 scenario (REST 34 and MQTT 40 alternating → the snapshot stays 34 and is emitted once),
  a REST read with an unchanged timestamp emits nothing, `None` handling.
- Scheduler: pure tests for each rule of 7.6, including the back-off reset.
- OTP: old-versus-new comparison (7.3).
- Acceptance: the existing engine, API, history, tariff, places, store and multi-car tests pass, changed only where
  they construct the old poller/client. Tests of deleted modules are replaced, not ported one to one.

## 9. Delivery

One design, two plans, in order:

1. **Session and transport**: session, owner, REST, MQTT, setup flow, gateway view, logging, alerts. The
   scheduler stays in the per-car `Poller` thread with today's rules (minus the keepalive wake-up), see the
   deviation note in 7.1; the pure-function scheduler moves to plan 2. The app is deployable after this plan.
2. **State and scheduling**: 7.5 and the rule changes of 7.6.

## 10. Left to the builder

File and class layout inside `psacc/psa/`; the inbox mechanics; whether engines run on the owner thread or their
own (given 7.1's inline rule and the anti-goal on PSA I/O); the exact back-off numbers within the stated
ranges; how the pure scheduler is fed wake history; test fixtures.
