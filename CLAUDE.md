# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

OpenFob (display name; code, package, env vars and files stay `psacc`): single-user app that controls the cars of one PSA account (e.g. a Peugeot e-208) through PSA's reverse-engineered Connected Car v4 REST API
and MQTT remote broker, and automates charging around the EDA (Azores) tri-hourly tariff: start at the
beginning of the off-peak period (+offset), defer before it ends. `backend/` (Python package `psacc`, FastAPI) +
`frontend/` (Vite/React/TS). One Docker image; all state in `/data`. UI text is pt-PT by default or English (`frontend/src/i18n`, `backend/psacc/i18n.py`;
language, date format, units and currency symbol are user settings; 24 h times; amounts never converted);
scheduling timezone `Atlantic/Azores`, timestamps stored in UTC. The legacy Flask/Dash app was removed.

## Commands

Backend (from `backend/`, venv at `backend/.venv`; Windows paths shown, use `.venv/bin/` elsewhere):

```bash
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m pytest tests/test_decide.py::test_name -q     # single test
.venv/Scripts/python -m ruff check psacc tests
.venv/Scripts/python -m pytest -q --cov                               # coverage (branch); fails under fail_under = 85 in pyproject.toml
# mutation tests of the pure logic (mutmut needs fork: on Windows run it in a container), from the repo root:
MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W)/backend:/src:ro" python:3.12 bash /src/tests/mutation_docker.sh
# Linux/macOS, from backend/: pip install -c requirements.lock -e '.[dev,mutation]' && mutmut run && mutmut export-cicd-stats && python tests/mutation_score.py
PSACC_FAKE=1 .venv/Scripts/python -m uvicorn psacc.main:app --port 8000   # demo mode, fake in-memory car
```

Settled facts about the owner's car, measured on it and recorded in `psa/NOTES.md`, must be respected:
defer stops an ongoing charge; `charging.nextDelayedTime` is the programmed time of day as an ISO-8601
duration (`PT10M` = 00:10), not a countdown; the car reads the program hour in **Azores local time** (no UTC
conversion); MQTT `charging_state.cable_detected` is unreliable (0 while plugged) and MQTT `soc_batt` goes stale
for hours while charging (fresh event date, old value), so SoC, range, `plugged` and `charging` come from REST
only: MQTT events are logged (`obs mqtt`) and never change the snapshot.

Dependencies: `pyproject.toml` lists them unpinned; `backend/requirements.lock` pins the versions the image
installs (`pip install -c requirements.lock ./backend`). After changing dependencies, regenerate it from a
working venv: `.venv/Scripts/python -m pip freeze --exclude-editable > requirements.lock`, drop Windows-only
packages (`colorama`, `win32_setctime`) and re-add the two header comment lines.

Tests never reach the network: `tests/conftest.py` has an autouse fixture that makes any non-loopback
`socket.connect`/`connect_ex` raise `RuntimeError("network access in tests")`. A test that needs a PSA/Discord/GitHub
answer stubs the transport (`tests/psa_fakes.py`: `FakeHttp`, `FakeMqtt`, `FakeClock`).

Frontend (from `frontend/`):

```bash
npm ci
npm test            # vitest
npm run lint        # oxlint
npm run build       # tsc -b && vite build -> dist/
npm run dev         # vite; /api proxied to http://127.0.0.1:8000
npm run coverage    # vitest + v8 coverage -> coverage/; thresholds in vite.config.ts
npm run mutation    # StrykerJS on src/lib/** and src/format.ts -> reports/mutation/mutation.html; breaks under 95 %
```

Coverage and mutation testing: CI (`test.yml`) fails under the coverage thresholds (`[tool.coverage.report]` in
`backend/pyproject.toml`, `test.coverage.thresholds` in `frontend/vite.config.ts`) and builds the image for amd64 and
smoke-tests `/api/health` without pushing. `mutation.yml` (weekly + manual) mutates only the pure logic: backend
`[tool.mutmut]` (decide, tariff, history, places, i18n formatters, auth; gate 95 % in `tests/mutation_score.py`),
frontend `stryker.config.mjs` (`src/lib/**`, `src/format.ts`; `thresholds.break` 95). A surviving mutant means a
behaviour no test checks: add a test that fails on it, or leave it if the change is not observable. New tests for
those modules go in `tests/test_<area>_more.py` / next to the code, and the test file must be listed in
`pytest_add_cli_args_test_selection` to count.

Docker (repo root):

```bash
docker build -t psacc .
docker run -p 5000:5000 -v ./data:/data psacc      # GET /api/health -> {"ok": true, "fake": false, "version": "1.0.1", "commit": "unknown"}
GIT_COMMIT=$(git rev-parse --short HEAD) docker compose up -d --build   # host port 3208 -> container 5000
docker compose pull && docker compose up -d         # published image deciosfernandes/openfob (amd64, arm64)
```

## Releases

Every change that lands on `main` and alters what the image runs (backend or frontend code, dependencies,
`Dockerfile`, `docker-entrypoint.sh`) ends with a release: version bump, Docker image, git tag, GitHub release.
Docs-only and CI-only changes do not. Every change a user or operator would notice gets a line under
`[Unreleased]` in `CHANGELOG.md` (Keep a Changelog sections: Added, Changed, Fixed, Security, Removed; English;
written for the user, not a commit list) in the same commit as the change. Group the commits of one piece of work into one release. Pushing the
image and publishing the release are outward-facing: do them when the user asked for the change to be shipped,
otherwise finish the work and ask.

Version: semver, `X.Y.Z` (patch = fixes, dependencies, packaging; minor = new features; major = breaking for an
existing install, e.g. a manual step on update). The same number goes in `backend/pyproject.toml` (`version`),
`frontend/package.json` and `frontend/package-lock.json` (twice: top level and `packages[""]`).

Steps, in this order, from a clean tree on `main` with tests, lint and build passing:

```bash
# 1. bump the three version fields, move the `[Unreleased]` entries of CHANGELOG.md under `[X.Y.Z] - YYYY-MM-DD`
#    (and update its compare links), commit (`chore(release): X.Y.Z`), push, wait for the `test` workflow
# 2. tag that commit and publish the release: this is what builds and pushes the image
git tag vX.Y.Z && git push origin vX.Y.Z
gh release create vX.Y.Z --verify-tag --title "OpenFob X.Y.Z" --notes-file notes.md
# 3. the `release` workflow builds amd64 + arm64 and pushes X.Y.Z and latest: wait for it, then check
gh run watch "$(gh run list --workflow release --limit 1 --json databaseId -q '.[0].databaseId')" --exit-status
docker buildx imagetools inspect deciosfernandes/openfob:X.Y.Z       # both platforms
docker run -d --rm --pull always --name openfob-smoke -p 127.0.0.1:5055:5000 deciosfernandes/openfob:X.Y.Z
curl -s http://127.0.0.1:5055/api/health      # ok, and version/commit must be this release; then docker stop openfob-smoke
```

`.github/workflows/release.yml` runs when a release is published: it refuses a tag that differs from the
`pyproject.toml` version, builds from the tag (so tag, release and image are always the same commit), passes the
commit as `GIT_COMMIT` and skips `latest` for a pre-release. It needs the repository secret `DOCKERHUB_TOKEN`
(a Docker Hub access token with write access; the user creates it, never ask for its value). A release is not done
until that run is green and the image is checked. Create and push the tag first
(`gh release create --target <short sha>` is refused). Release notes are written by hand, in English: what changed
for the user, what was held back, and the update commands (`cp -r data data-backup`, `git pull`,
`docker compose pull && docker compose up -d`). The arm64 build runs under emulation and takes several minutes.
Never move or reuse a published version tag, on git or on Docker Hub: a fix is a new patch version.

Building by hand is the fallback when the workflow cannot run (builder created once with
`docker buildx create --name openfob-multi --driver docker-container`):

```bash
docker buildx build --builder openfob-multi --platform linux/amd64,linux/arm64 \
  --build-arg GIT_COMMIT=$(git rev-parse --short HEAD) \
  -t deciosfernandes/openfob:X.Y.Z -t deciosfernandes/openfob:latest --push .
```

Env: `PSACC_DATA_DIR` (default `./data`), `PSACC_STATIC_DIR` (built SPA, set in the image), `PSACC_FAKE=1`
(dev only, never in the image), `PSACC_COMMIT` (set by the image build from the `GIT_COMMIT` build arg; `/api/health`
reports it as `commit`, with the package `version`: that is how to tell which build a server runs). Python line length 120, ruff lint.

Image runtime: the entrypoint (root) fixes `/data` ownership, sets it to 0700, `umask 077`, `HOME=/home/psacc`,
`cd /data`, then drops to `psacc` (uid 10001). Secrets under `/data` (`psa_session.json`, `psacc.db`,
`certs/`) are owner-only; the APK downloaded during setup goes to `/data/apk/`. The log is `/data/logs/psacc.log`
(rotating, 2 MB × 5, INFO, each line timestamped; stdout lines are not); never enable DEBUG logging in production:
HTTP-library debug logs can print the login request URL.

Community files: `CONTRIBUTING.md` (setup, conventions, commit/changelog/PR rules: keep it in step with this file),
`SECURITY.md` (private vulnerability reporting, latest release only), `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1),
`.github/ISSUE_TEMPLATE/` (forms `bug_report`, `feature_request`, `car_compatibility`; blank issues off),
`.github/PULL_REQUEST_TEMPLATE.md` (checklist + Mobile/Tablet/Desktop screenshots table), `.github/CODEOWNERS` and
`.github/dependabot.yml` (weekly, minor+patch grouped per ecosystem, `chore(deps)` commits; a merged Dependabot PR that
changes what the image runs still needs a CHANGELOG line and a release).

## Architecture (backend/psacc)

- `psa/`: PSA protocol layer. All PSA I/O (token endpoints, REST, MQTT connect/publish, session file writes) runs on
  one owner thread, `psa-account`, inside `account.Account` (one live `Account` at a time: stop it, run a setup step,
  start a new one; a stopped account can neither send nor save). `session.py`: `SessionData` and the session file
  `/data/psa_session.json` (OAuth and remote token pairs, OTP state, customer id, vehicles; mode 0600, written to a
  temp file, fsynced and `os.replace`d; every token response is saved before the new token is used), `Session`
  (token refresh, backoff `BACKOFF_S`, OTP budget `OTP_BUDGET` per 24 h, reset by a new
  activation `otp_activated()`, `OTP_RETRY_S`) and its `state`:
  `ok | degraded | login_required | otp_required` (exposed as `psa_state` in `/api/status` and `/api/setup/state`).
  `rest.py` (`PsaRest`, bearer from the session, one retry on 401 after invalidating the access token, one on 5xx) +
  `models.py`: hand-written REST models (API v4.17, spec in `psa/api-b2c-v4.17.2.yaml`) that are deliberately
  lenient — a wrong-typed leaf becomes `None` instead of rejecting the whole status (the real API differs from the
  spec, e.g. `charging.schedule` arrives as a list). Downstream code must treat `None` as unknown, never as
  unplugged/not charging. `commands.py`: pure builders of the MQTT command messages (a new correlation id per send);
  `mqtt.py`: `MqttLink`, a thin paho-mqtt wrapper (2.x, still on the version 1 callback API) whose callbacks only enqueue to the account. `Account` also
  holds the health: the `psa_auth`/OTP alerts (once per episode; the state last alerted, `Account.auth_episode`, is
  carried by the runtime via `app.state.psa_auth_episode` into the account built after a setup step, so a rebuild
  neither repeats the alert nor loses the "restored" message; `otp_required` with no OTP state ever activated alerts
  nothing), the MQTT-down alert and the no-data watchdog (no successful REST read of a car
  for 6 h) live there, with an hourly `account alive` heartbeat in the log and an INFO `obs rest|mqtt` line per
  change of what a source reports (SoC; REST charge status and plugged; the MQTT `charging_state` scalars in
  `OBS_MQTT_FIELDS`; unknown `-`; `car<index>`, never VIN or position); it re-sends the pending command once
  after a 400 (new correlation id, only while it is younger than 30 s), and refuses the same command kind for the same car within 5 s. `otp/`, `setup/` handle SMS OTP and app
  credential extraction (APK and client certificate under the data dir, `setup/paths.py`).
- Multi-car: all cars come from the same PSA account (one session, one `Account`, one MQTT link).
  `AppConfig.vins` lists them (default car first, `AppConfig.vin` = default); tariff, places and global settings
  (refresh, Discord, password) are shared. Per car: `CarConfig` (automation, offset, battery limit, capacity) in
  `StateRow` `car:<vin>`, seeded on first read from the legacy `AppConfig` fields for the default car (defaults for
  others); state keys `override|last_command|position_fix|work_episode:<vin>` (the default car falls back to the
  legacy un-suffixed key, which is deleted on the first per-car write); history rows carry `vin` (activity: NULL =
  global), backfilled to the default vin at `init_db`/after login (health samples keyed by (vin, day), old rows
  `""` until backfilled). `store.for_car(vin)` returns a `CarStore` with the per-car functions bound to that car.
- `gateway.py`: `PsaGateway(account, vin)`, the facade the rest of the app uses to read one car's state and send
  commands; one per car, sharing the account (`fake_gateway.py` is the in-memory stand-in; `PSACC_FAKE=1` gives two
  fake cars `FAKEVIN1`/`FAKEVIN2`). `CarSnapshot.energy_at` is the electric
  block timestamp (freshness of `charging`), `at` the status timestamp; snapshots are REST-only
  (`subscribe` and the poller's push queue are unused leftovers). `setup_flow.py` is the login/SMS/PIN flow: each step runs while the account is stopped and saves the session file;
  `build_account` makes the started account for a stored session.
- `tariff/`: `model.py` (seasons by month, Winter Nov-May / Summer Jun-Oct, day types, period slots, dated
  prices without IVA plus `vat_pct` (default 16 %) that `price_at` adds, validation), `presets.py` (built-in "EDA
  tri-horario semanal" with the EDA 2026 BTN tri-horaria prices; "Repor" keeps the user's prices and IVA and only adds
  missing preset ones), `schedule.py` (period at a time,
  desired mode, next vazio start, planned charge/defer events).
- `places.py`: places (kind home/work/other, radius 25–2000 m, default 150 m; price only for other), pure helpers.
  `update_fix()` stores a newer position fix; `locate()` returns home/work/other/unknown/unset. A fix older than
  60 min counts only if both odometers are known and unchanged, else "unknown".
- `automation/decide.py`: pure policy (state in, command out; takes the car's `CarConfig`). `automation/engine.py`
  (one per car, using its `CarStore`) applies it, stores the
  program hour sent with each command (re-sends defer when the next vazio start changes; a battery-limit defer programs an hour that has just passed and
  is re-sent when that hour is less than 2 h away, so the car never starts on its own above the limit), verifies the effect
  after a ~20 s settle following a wakeup, retries (60/180/600 s), alerts once per failure episode; manual
  "Carregar agora" override is persisted and cleared on unplug. `Engine.close()` is terminal. The battery limit
  (default 80%) applies everywhere while charging (independent of the tariff automation switch; controlled by its own
  limit switch); tariff rules apply only at Casa; at Trabalho "charge" is sent once per plug-in episode below the limit;
  outside Casa "defer" is sent only to enforce the battery limit; "Carregar agora" works everywhere. The engine locates
  the car once per snapshot (`engine.last_where`/`last_place`).
- `history/`: `charges.py` (ChargeDetector: sessions, `partial` when already charging on first sight), `cost.py`
  (home split per tariff period; work 0 €; other = place price; unknown = null), `trips.py` (TripDetector from
  the odometer; MQTT-only updates ignored; a trip ends 10 min after the last odometer rise or on a fresh plugged-in read (PSA can freeze the status for hours while charging); departure backed off from the first moving read at the speed of the rest of the trip, never before the last parked read; kWh from the SoC drop, approximate; saving a place fills unnamed "other" trip
  ends inside its radius via `store.label_trips`, never named or "unknown" ends). Fed from `Engine.on_status` with
  that evaluation's place; failures are logged only; its only wake-up is the poller's stop check. History is kept forever. Usable capacity
  `AppConfig.battery_capacity_kwh` defaults to 46 kWh. Charge kWh and cost are frozen when the session ends (capacity
  and the "other" place price in force then, stored on the row); reads never recompute, only a price override edit
  does; changing the capacity later does not rewrite history (like trips), except the explicit
  `POST /api/charges/recalculate {since}` (Cargas button), which re-runs `refresh_session_cost` on ended sessions since
  that Azores day (overrides kept). A session's override is either EUR/kWh (`price_override_eur_kwh`) or the total paid
  (`cost_override_eur`, which is the cost whatever the kWh and place): `PUT /api/charges/{id}/price` takes exactly one of
  `{eur_kwh}` / `{total_eur}`, one replaces the other, null clears both. IVA applies to tariff prices only, not to "other" place prices or overrides.
- `poller.py`: background thread, one per car, doing no PSA I/O itself: it decides when to read or wake the car and
  asks the account through the gateway (tokens and health alerts belong to the account). It reads state (REST + MQTT
  pushes, MQTT handled off the paho thread) and feeds the engine at planned events. It wakes the car only when plugged
  in/unknown and near a planned event (plus one follow-up 3 min after each), while a verification is pending, once 10 min after the last odometer rise of an open trip (even unplugged),
  right after plug-in, or when the state is older than 60 min (a REST "unplugged" older than 60 min counts as
  unknown); while charging below an enabled battery limit, older than 15 min, and every poll within 8 % of it.
  `notify.py`: Discord webhook messages via a background queue; one entry point `send(kind, msg)` checks the
  per-type switch at send time (`NOTIFICATION_TYPES` catalog with defaults; global `AppConfig.notifications`; legacy
  `discord_info` only seeds `command_ok`). The engine sends charge start/end, cable, manual-end and battery-limit events.
- `store.py`: SQLModel/SQLite persistence under the data dir (config, events, last command, status history,
  places, position fix, charge sessions, trips).
- `i18n.py`: server texts in pt and en. Catalogue `{key: {"pt", "en"}}`; `t(key, **params)` reads the global
  `AppConfig.language` when called (no DB open: pt; `use_language()` overrides per context, used by first-run setup).
  Every human-readable server text goes through it: HTTP `detail`s, the validation mapper (`validation_detail`,
  `field.*` labels; `pt_detail` is an alias), tariff/place validation errors, activity lines, decision reasons,
  Discord messages and the notification catalogue (`NotificationType.label/description/group` are properties).
  Stored texts (activity, `LastCommand.reason`) keep the language they were written in. Locale settings are global
  (`AppConfig.language` pt|en, `date_format` dmy|ymd|mdy, `units` metric|imperial, `currency` EUR|GBP|USD, `consumption`
  per_100|wh_per_unit|efficiency = kWh/100 km, Wh/km, km/kWh, in mi when imperial: display only, converted by the
  frontend, the API always serves `kwh_100km`, no server text shows consumption; defaults pt/dmy/metric/EUR/per_100;
  a stored config without a key reads as its default): helpers `fmt_num/fmt_pct/fmt_kwh/fmt_money/fmt_distance/fmt_date/fmt_time/fmt_duration` (decimal
  comma for pt; currency symbol only, never converted; miles for display only). `GET /api/auth/state` adds `language`
  (public), `POST /api/auth/setup` takes optional `language`, `GET/PUT /api/settings` has a partial `locale` object
  (the five keys above; unknown keys and bad values: 422). Keep pt texts unchanged where tests assert them; add both languages per key.
- `api/`: FastAPI routers (`auth`, `status`, `automation`, `control`, `setup`, `places`, `history`). `api/__init__`
  builds `app.state.cars` (vin -> `CarRuntime(gateway, engine, poller)`, default first; `app.state.gateway/engine/
  poller` = default car) and resolves the car of a request from the `X-PSACC-VIN` header, else the car selected in
  the stored interface preferences (what the frontend relies on), else the default car (`selected_vin`, `require_car`, `require_gateway`, `require_engine`). Every car-specific endpoint (status,
  automation, settings capacity, control, places from-car, history, battery, activity = car + global rows) is about
  the selected car; another car's charge id gives 404. `GET /api/cars` -> `[{vin, name, soc, plugged, charging,
  default}]`; `/api/setup/state` adds `vins`. With several cars, the engine's Discord messages are prefixed with the
  car name (`CarNotifier`). `/api/status`
  adds `where`, `place_name`, `mileage_km`, `position_age_min` and reports `mqtt_connected` and `psa_connected`
  (gateway auth OK). `/api/places` (+ `from-car`), `/api/charges` and `/api/trips` (`limit`/`offset`, optional Azores `month=YYYY-MM`; `DELETE /api/trips/{id}` for wrong trips),
  `/api/consumption?start&end` (Azores days, default last 30; totals, charging/cost, day or month series),
  `/api/battery-health` (daily series; `car.battery_health` in status). `/api/logs?start&end&level&limit` and
  `GET/PUT /api/ui` (`api/ui.py`, `store.UiPrefs` in `StateRow` `ui`): interface preferences shared by every browser:
  `theme` (system|light|dark, also public in `/api/auth/state`), `selected_vin`, `dashboard` (Painel layout per screen
  size `lg|md|sm`, items `{i, x, y, w, h}`); PUT is partial, `dashboard` merges per size (null drops a size).
  `/api/logs/download?start&end` (`api/logs.py`) read the rotating file log for the Settings "Registos" tab: entries oldest
  first, a line without a timestamp stays with the entry above, `start`/`end` are log (Azores) time to the minute. `main.py` builds the app
  (`create_app`, lazy `psacc.main:app`), serves the SPA, and enforces CSRF: mutating `/api` requests need the
  `X-PSACC` header. `auth.py`: single password, signed session cookie carrying a session epoch; changing the
  password bumps the epoch and invalidates existing sessions.

## Architecture (frontend/src)

UI is Material UI (MUI v9, Emotion; no Tailwind): `theme.ts` (near-black dark / light schemes, `colorSchemeSelector:
'class'`, user picks auto/light/dark in the sidebar car card; nothing is kept in the browser but the session
cookie: theme and selected car are saved with `PUT /api/ui`, `ThemeSync.tsx` applies the stored theme), `styles.css` only mirrors the palette as CSS vars for
recharts/leaflet. `main.tsx`/`App.tsx` (theme, router, react-query), `api.ts` (fetch wrapper adding `X-PSACC`),
`useStatus.ts`, `layout/` (Shell: top bar + temporary drawer below `md`, permanent drawer above; PSA banner, never on
Definições: `otp_required` → redo SMS/PIN, `login_required` with car data → session expired, without car data → account
not set up; Sidebar with the car card: name, SoC, range, data age, MQTT, wake-up, theme), `pages/` (Painel: a grid of widgets, `components/DashboardGrid.tsx` on react-grid-layout + `lib/dashboard.ts`
(widget catalogue, default sizes, `layoutFor`): "Personalizar" opens edit mode to drag, resize, remove and add
widgets; the layout of the screen size being edited is saved on the server, a size never arranged is derived from the
desktop one; Automacao and Definicoes with tabs kept in
`?tab=`, Controlo, Login, Cargas, Viagens, Consumo; Cargas/Viagens switch to card lists on phones; Welcome: first-run wizard at
`/bem-vindo`, outside the Shell, reached after the first-run password setup on Login and from the Shell's "account not
set up" banner: MUI Stepper over region (`components/LocaleFields.tsx`, shared with Definicoes; partial `PUT
/api/settings {locale}`), PSA account (`SetupWizard`; "Continue" once `/api/setup/state` says connected with OTP ready),
Home (`POST /api/places/from-car`) and a summary; steps are skippable, nothing records that it was finished), `components/`
(`ui.tsx` shared primitives: PageHeader, Section, StatCard, CardGrid, Segmented, ConfirmButton, Hint; TariffEditor,
SetupWizard, PlacesEditor, MiniMap, charts, lists), `lib/` (tariff, slots, period, paging, pill helpers; `ticks.ts`: `timeTicks`/`hourTicks`, the explicit ticks
of the numeric time axes of BatteryChart and ChargeCurve), `format.ts`
(formatting in the active locale; consumption arrives as kWh/100 km and goes through `consumptionValue` (charts, null
when distance per kWh has no value), `fmtConsumptionValue`/`fmtConsumption` and `consumptionUnit()`, which follow the
`consumption` and `units` settings; `per100Value` is for cost per 100 km/mi only). MiniMap uses plain leaflet on purpose: react-leaflet is not used because its Hippocratic License
conflicts with this project's GPL-3.0. Tests are vitest + Testing Library next to the code.
