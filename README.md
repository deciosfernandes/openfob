<p align="center">
  <img src="frontend/public/favicon.svg" alt="OpenFob logo" width="96" height="96">
</p>

<h1 align="center">OpenFob</h1>

<p align="center">Self-hosted key fob for your PSA/Stellantis electric car: monitor, control and charge off-peak.</p>

Personal web app to monitor and control PSA/Stellantis electric cars (tested with a Peugeot e-208) and
**charge automatically only during off-peak ("vazio") hours** of the EDA — Electricidade dos Açores tariff
(tri-hourly, weekly cycle).

> Based on [**psa_car_controller**](https://github.com/flobz/psa_car_controller) by
> [**flobz**](https://github.com/flobz), the original author. All of the PSA integration (OAuth login, OTP code,
> remote commands over MQTT) builds on that project's reverse-engineering work. This version is a rewrite for
> personal use, with a new interface, a new architecture and tariff-driven automation. Many thanks to the
> author and all contributors of the original project.

## Features

### Cars and automation
- **Several cars** — every car of the same PSA account (one login, one MQTT link). Pick the car in the sidebar
  card; every page shows the selected car. Tariff, prices and places are shared; automation, offset, battery
  limit and battery capacity are set per car.
- **Charging automation** — drives the car's deferred-charging mode:
  - turns deferred charging off at the start of off-peak (+ offset, 10 min by default → `00:10`);
  - turns it back on before off-peak ends (− offset → `06:50`);
  - merges back-to-back off-peak windows (e.g. Saturday 23:00 → Monday 07:00) with no commands at midnight;
  - verifies every command, retries, and alerts on failure.
- **Battery limit** (80 % by default, its own switch) — enforced everywhere whenever the car is charging, even
  with the tariff automation off.
- **Location-aware rules** — named places (home, work, other; radius 25–2000 m, default 150 m). Tariff rules
  apply only at home; at work the car is charged once per plug-in below the limit; elsewhere "defer" is sent
  only to enforce the limit; "Charge now" works everywhere. A position older than 60 min is trusted only while
  the odometer shows the car has not moved.

### Pages
- **Dashboard** — a grid of widgets: battery and range, automation state, 30-day charging cost (and cost per
  100 km), cable, mileage, battery health, quick actions, a map with the car's position, today's tariff strip,
  last-24 h battery chart and activity. "Customise" lets you drag, resize, remove and add widgets; each screen
  size (wide, medium, narrow) keeps its own layout, and a size you never arranged follows the wide one.
- **Automation** — tabs for *Rules* (switches, offset, battery-limit slider, what happens at each place, next
  events), *Tariff* (weekly grid in 15-minute blocks, summer June–October / winter November–May, "Reset EDA"),
  *Prices* (per-period prices with an effective-from date, plus VAT — 16 % by default) and *Activity*.
- **Charges** — month by month: energy, cost (home split per tariff period, work free, other places at their
  own price), work/home share; tap a charge to see its curve. A tucked-away "Recalculate costs" re-prices past
  charges from a date with the current tariff, VAT, capacity and place prices.
- **Trips** — month by month, derived from odometer changes, with approximate energy and consumption; tap a
  trip for a map (start/end) and details. An unnamed coordinate can be turned into a place, which also names
  past trips inside its radius.
- **Consumption** — any date range (7 days to last year, or custom): average consumption, distance, energy
  used and charged (by place), charging cost and cost per 100 km, with daily or monthly charts.
- **Control** — state of each function with only the actions that change it: "Charge now" (overrides the
  automation until the limit or unplug), climate control, locks, lights and horn; recent commands.
- **Settings** — tabs for *PSA account*, *Car* (battery capacity, refresh interval), *Places* (map editor),
  *Notifications*, *Language & region*, *Security* (password) and *Logs* (the application log, filtered by
  date/time and level, with a download button — handy for debugging).

### Interface and notifications
- **Responsive** — works on phones (top bar + slide-out menu, card lists) and on wide screens.
- **Sidebar car card** — car name, battery, range, charging state, data age, MQTT link, wake-up button and
  the auto / light / dark theme switch.
- **Preferences live on the server** — theme, selected car and dashboard layouts are the same on every device;
  the browser keeps only the session cookie.
- **Portuguese (pt-PT) or English**, chosen at first run and changeable later; date format (DD/MM/YYYY,
  YYYY-MM-DD, MM/DD/YYYY), metric or imperial units (display only), consumption shown as kWh/100 km, Wh/km or
  km/kWh (per mile with imperial units) and currency symbol (€, £, $ — amounts are
  never converted). 24-hour clock, `Atlantic/Azores` timezone.
- **Discord notifications** with a switch per type: PSA session lost, MQTT down, command failed or confirmed,
  charge started/ended (energy, cost, final battery, duration), battery limit reached, cable plugged/unplugged
  and manual charge ended. Failures and charge start/end are on by default.

The built-in "EDA tri-horário semanal" preset ships with the EDA 2026 BTN tri-hourly prices (from
01/10/2026, before VAT). Battery capacity (default 46 kWh, usable) drives the energy and cost figures.

## Important warnings

- **Use on your local network (LAN) only.** The app controls real cars (including unlocking them) and is
  protected by a single password. Do not expose it to the Internet.
- Deferred mode stops an ongoing charge and the car reads the programmed hour in Azores local time (measured on
  the owner's car, see [Car behaviour notes](#car-behaviour-notes)); check that your own car behaves the same.
- The PSA API is not officially intended for this use and may change without notice.

## Installation (Docker)

Requirements: Docker with Docker Compose. The image is published on Docker Hub as
[`deciosfernandes/openfob`](https://hub.docker.com/r/deciosfernandes/openfob) for `linux/amd64` and `linux/arm64`.

```bash
git clone https://github.com/deciosfernandes/openfob.git
cd openfob
docker compose pull && docker compose up -d
```

To build the image from the checkout instead of pulling it (needed on other architectures, or to run your own
changes), use `GIT_COMMIT=$(git rev-parse --short HEAD) docker compose up -d --build`.

`http://<server>:3208/api/health` tells which build is running: `version` and `commit`.

Without cloning, a `docker-compose.yml` with this content is enough:

```yaml
services:
  openfob:
    image: deciosfernandes/openfob:latest
    restart: unless-stopped
    ports:
      - "3208:5000"
    volumes:
      - ./data:/data
    environment:
      - TZ=Atlantic/Azores
```

Open `http://<server>:3208` (host port set in `docker-compose.yml`; the container listens on 5000).

### First run

Open the app: after you choose the language and set the app password, a guided setup takes you through the rest.
The PSA account and Home steps can be skipped and done later in Settings.

1. **Region**: date format, units, consumption unit and currency symbol.
2. **PSA account**: pick the app (MyPeugeot, MyCitroën, …), country and account credentials, then request the SMS
   code and enter it together with your mobile app PIN. Every car of the account is added. If the automatic login
   fails, the app shows a link to finish the login manually, with step-by-step instructions: paste the `mymap://…`
   address the PSA page redirects to (or just its code). If it says the PSA login page rejected the email or
   password, go back and check them.
3. **Home**: with the car parked at home, create the Home place from its current position. Tariff automation only
   acts at Home. Work and other places are added in **Settings → Places**.
4. The last step links to what is left: **Automation** (offset, battery limit of 80 %, tariff hours, prices and
   VAT) and **Settings → Notifications** (optional: paste the Discord webhook, use "Send test", pick the types).

Closed the tab half-way? While the PSA account is not set up, a banner in the app reopens the guided setup.

### Forgot the password

There is no reset from the browser: the proof that you own the app is shell access to the server. Run

```bash
docker compose exec -u psacc psacc python -m psacc.reset_password
```

(without Compose: `docker exec -it -u psacc <container> python -m psacc.reset_password`). It asks for the new
password twice and needs no restart. Nothing else changes (PSA account, history and settings are kept) and every
browser is signed out. If you had just failed several logins, signing in answers "too many failed attempts" for up
to 5 minutes, even with the new password: wait and try again.

### Data and backups

Everything lives in `./data` (mounted at `/data` in the container): database, configuration, the PSA session
(`psa_session.json`: tokens and OTP secret) and certificates. The folder is created and restricted automatically
so only the app can read it; the app runs as a non-root user. Back up this folder and never share it.

The application log is `./data/logs/psacc.log` (rotated: 2 MB, 5 files), also readable in **Settings → Logs**.
It never contains tokens, PIN, SMS code, VIN or position. Keep the log level at INFO in production: never enable DEBUG logging there, because HTTP-library
debug logs can print the login request URL.

### Updating

```bash
cp -r data data-backup   # recommended: new versions may migrate the database on start
git pull
docker compose pull && docker compose up -d   # or: docker compose up -d --build
```

Data in `./data` is kept and migrated automatically (for example, history recorded before multi-car support is
assigned to the account's first car).

**First start after the PSA account rewrite:** the database (history, places, tariff, settings) is kept, but the
PSA session moved to a new file (`psa_session.json`), so you must log in again once: **Settings → PSA account**,
login, SMS code and PIN. The old `psa.json` and `otp.bin` files are deleted when the new OTP is activated. Back up
`./data` before updating, rebuild (`docker compose up -d --build`), log in again, then check
`./data/logs/psacc.log` for the `account alive` line.

## Car behaviour notes

How the car reads the program hour (Azores local time), what a deferred start does to an ongoing charge and which
MQTT fields are unreliable were measured on a real car; see
[`backend/psacc/psa/NOTES.md`](backend/psacc/psa/NOTES.md).

## Development

Backend (Python 3.12, FastAPI, SQLModel/SQLite):

```bash
cd backend
python -m venv .venv
.venv/Scripts/pip install -e '.[dev]'
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m ruff check psacc tests
PSACC_FAKE=1 .venv/Scripts/python -m uvicorn psacc.main:app --port 8000
```

`PSACC_FAKE=1` runs two simulated in-memory cars (demo mode, with a visible banner in the UI). Never use it in
production.

Frontend (Node 22, Vite + React + TypeScript + Material UI):

```bash
cd frontend
npm ci
npm run dev     # http://localhost:5173, /api proxied to http://127.0.0.1:8000
npm test
npm run lint
npm run build
```

Translations live in `frontend/src/i18n` (interface) and `backend/psacc/i18n.py` (server messages); both
languages must have the same keys. Architecture and developer commands are in [`CLAUDE.md`](CLAUDE.md); the
original design is in [`docs/superpowers/specs/`](docs/superpowers/specs/).

## Contributing

Bug reports, feature ideas and, above all, reports of how other cars, brands and countries behave are welcome:
use the [issue forms](https://github.com/deciosfernandes/openfob/issues/new/choose). You need no car and no PSA
account to work on the code: demo mode (`PSACC_FAKE=1`) simulates two cars and the tests never touch the network.
Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request, and the
[Code of Conduct](CODE_OF_CONDUCT.md). Never post a VIN, token, position or anything from the `data` folder.
Security problems are reported privately: see [SECURITY.md](SECURITY.md).

## Credits and license

- Original project: [flobz/psa_car_controller](https://github.com/flobz/psa_car_controller), by
  [flobz](https://github.com/flobz) and contributors.
- Tariff hours: "Ciclo Semanal" leaflet from [EDA — Electricidade dos Açores](https://www.eda.pt); prices from
  the EDA "Preçário 2026".

Licensed under **GPL-3.0**, like the original project — see [`LICENSE`](LICENSE).
