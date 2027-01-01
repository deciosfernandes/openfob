# Contributing to OpenFob

Thank you for helping. OpenFob is a small self-hosted app kept by one maintainer
([@deciosfernandes](https://github.com/deciosfernandes)) in their spare time, so reviews can take a while, and
small, focused changes get merged soonest. By taking part you agree to the [Code of Conduct](CODE_OF_CONDUCT.md).

## Ways to help

- **Report how your car behaves.** The app's rules were measured on one car (a Peugeot e-208 in the Azores). If
  another model, brand, year or country behaves differently, or works fine, open a
  [car compatibility report](https://github.com/deciosfernandes/openfob/issues/new?template=car_compatibility.yml).
  This is the most valuable contribution, and it needs no code.
- **Report a bug** with the [bug form](https://github.com/deciosfernandes/openfob/issues/new?template=bug_report.yml).
- **Propose a feature**, for example another electricity tariff or country, with the
  [feature form](https://github.com/deciosfernandes/openfob/issues/new?template=feature_request.yml).
- **Improve the translations** (Portuguese and English) or the documentation.
- **Fix something**: issues labelled `good first issue` or `help wanted` are a good start.

For a question about your own installation, open a blank issue (it gets the `question` label). Security problems are
reported privately: see [SECURITY.md](SECURITY.md).

## Before you start

- **Features and behaviour changes: open an issue first** and wait for an answer before writing code. The app
  controls real cars, and a change that looks harmless can start or stop a charge at the wrong time. A pull
  request for a feature nobody agreed on may be declined.
- Bug fixes, translations and documentation fixes need no issue; a short description in the pull request is enough.
- One subject per pull request. Do not mix a fix with refactoring or formatting of code you did not need to touch.
- You may use AI tools, but you must understand, have run and be able to explain everything you submit. Say in the
  pull request how it was tested.

## Development setup

**You never need a car, a PSA account or real credentials to contribute.** Demo mode (`PSACC_FAKE=1`) runs two
simulated in-memory cars, and the test suite never touches the network: a test that tries to connect to anything
but the local machine fails with `network access in tests`.

Requirements: Python 3.11 or newer (CI and the image use 3.12), Node 22, git. Docker only if you want to build the
image.

Backend, from `backend/` (on Linux and macOS use `.venv/bin/` instead of `.venv/Scripts/`):

```bash
python -m venv .venv
.venv/Scripts/pip install -e '.[dev]'
.venv/Scripts/python -m pytest -q --cov                               # what CI runs: fails under 85 % coverage
.venv/Scripts/python -m pytest tests/test_decide.py::test_name -q     # one test
.venv/Scripts/python -m ruff check psacc tests
PSACC_FAKE=1 .venv/Scripts/python -m uvicorn psacc.main:app --port 8000   # demo mode
```

In PowerShell, set the variable first: `$env:PSACC_FAKE = '1'`. Demo mode is for development only and is never
set in the image.

Frontend, from `frontend/`:

```bash
npm ci
npm run dev         # http://localhost:5173, /api proxied to http://127.0.0.1:8000
npm test            # vitest
npm run coverage    # what CI runs: the same tests plus the coverage thresholds
npm run lint        # oxlint
npm run build       # tsc -b && vite build
```

With the backend in demo mode and `npm run dev` running, the whole app works in the browser. To check the image:
`docker build -t psacc .` then `docker run -p 5000:5000 -v ./data:/data psacc`.

## Project layout

```text
backend/psacc/        Python package (FastAPI)
  psa/                PSA protocol: session and tokens, REST, MQTT, command builders; NOTES.md = facts measured on the car
  automation/         decide.py (pure policy: state in, command out) and engine.py (applies it, verifies, retries)
  tariff/             seasons, periods, prices, planned charge and defer events
  history/            charge sessions, cost, trips
  api/                FastAPI routers
  store.py, i18n.py   SQLite persistence; server texts in pt and en
backend/tests/        pytest; psa_fakes.py has FakeHttp, FakeMqtt, FakeClock
frontend/src/         React + TypeScript + Material UI: pages/, components/, layout/, lib/, i18n/; tests next to the code
Dockerfile            one image: the built frontend served by the backend; all state in /data
```

[`CLAUDE.md`](CLAUDE.md) describes the architecture in detail and is the reference for how the parts fit.

## Conventions

- **Python**: line length 120, `ruff check` clean.
- **TypeScript**: `oxlint` clean, `tsc -b` clean.
- **Every user-facing text exists in Portuguese and English** and goes through i18n: `frontend/src/i18n` for the
  interface, `backend/psacc/i18n.py` for server texts (HTTP errors, activity lines, notifications). Both languages
  must have the same keys. Do not change an existing Portuguese text that a test asserts without updating the test.
- **PSA models are lenient on purpose** (`psa/models.py`): the real API differs from its specification, so a field
  of the wrong type becomes `None` and the rest of the answer is kept. `None` means *unknown*: never treat it as
  "unplugged" or "not charging".
- **Facts measured on the car are settled** (`backend/psacc/psa/NOTES.md`): for example, a deferred start stops an
  ongoing charge, the program hour is local time, and MQTT never changes the car snapshot. A change that
  contradicts them needs evidence from a real car, in an issue first.
- **Interface**: Material UI only (no Tailwind or other component library). The map uses plain `leaflet`:
  `react-leaflet` must not be added, because its Hippocratic License conflicts with this project's GPL-3.0.
- **Dependencies**: add one only when needed and say why in the pull request; its licence must be compatible with
  GPL-3.0. Backend dependencies are pinned in `backend/requirements.lock`, frontend ones in `package-lock.json`.
- **Logging**: never log tokens, PIN, SMS code, VIN, position or the account email. Cars are `car0`, `car1` in logs.
- Times are stored in UTC; scheduling uses the `Atlantic/Azores` time zone.

## Tests

Every change comes with tests, written first where practical: a bug fix starts with a test that fails without
the fix. Backend tests stub the transport (`tests/psa_fakes.py`) and must not reach the network. Frontend tests
use vitest and Testing Library and live next to the code they cover. Test data must be invented: no real VIN,
token, position or account.

## Mutation tests

Coverage says which lines ran; mutation testing says whether a test would notice if they were wrong. It runs weekly
in CI (`mutation` workflow, also startable by hand) on the pure logic only, and fails under 95 %.

Frontend (from `frontend/`, about a minute):

    npm run mutation          # report: reports/mutation/mutation.html

Backend: mutmut needs `fork`, so on Windows run it in a container (from the repository root, about two minutes):

    # Git Bash
    MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W)/backend:/src:ro" python:3.12 bash /src/tests/mutation_docker.sh
    # PowerShell
    docker run --rm -v "${PWD}\backend:/src:ro" python:3.12 bash /src/tests/mutation_docker.sh

On Linux or macOS, from `backend/`:

    pip install -c requirements.lock -e '.[dev,mutation]'
    mutmut run && mutmut export-cicd-stats && python tests/mutation_score.py
    mutmut results            # the survivors; `mutmut show <name>` prints one as a diff

The container prints every surviving mutant as a diff, then the score. For each survivor: if the change alters
behaviour, write a test that fails with it; if nothing observable changes (an equivalent mutant), leave it.

## Commits

[Conventional Commits](https://www.conventionalcommits.org/), as in `git log`: `type(scope): what changes`, with
the subject saying what is now true for the user rather than what you did.

```text
fix(engine): a battery-limit defer never lets the car start on its own
feat(api): /api/health tells which build is running (version and commit)
docs: README covers the widget dashboard, log viewer and server-side preferences
```

Types in use: `feat`, `fix`, `docs`, `build`, `ci`, `chore(deps)`, plus `refactor` and `test` when nothing
changes for the user. Scopes are the area touched (`engine`, `account`, `setup`, `api`, `ui`, `auth`, `i18n`,
`security`, …).

## Changelog

Anything a user or operator would notice gets a line under `[Unreleased]` in [`CHANGELOG.md`](CHANGELOG.md), in
the same commit as the change, in the right section (Added, Changed, Fixed, Security, Removed). Write it in
English, for the user: what is different for them, not a commit message. Do not bump the version.

## Pull requests

Fork, branch from `main`, and open the pull request against `main`. The template asks for:

- what changes and why, and the issue it closes;
- how it was tested (tests, demo mode, or a real car: brand, model and year, never the VIN);
- tests added; backend `pytest --cov` and `ruff` passing; frontend `npm run coverage`, `npm run lint` and `npm run build` passing
  (the `test` workflow runs the same commands);
- Portuguese and English texts; a `CHANGELOG.md` line if the change is user-visible;
- no secrets, VIN, position or account details in code, test data, logs or screenshots;
- for interface changes, screenshots at phone, tablet and desktop width, taken in demo mode.

The maintainer reviews every pull request and may ask for changes or push small fixes to your branch.

## Releases

Releases are made by the maintainer only: version bump, changelog section, git tag and GitHub release, which
builds and publishes the Docker image. Contributors do not change version numbers, tags or the release workflow.

## Licence

OpenFob is licensed under [GPL-3.0](LICENSE). By submitting a contribution you agree that it is licensed under the
same terms (inbound = outbound), and you confirm that you wrote it or have the right to submit it. There is no
contributor licence agreement to sign.

## Sharing car and API details safely

Issues, discussions and pull requests are public and stay indexed. When you report how your car or the PSA API
behaves:

- **Never post**: the VIN, access or refresh tokens, the OTP secret, the SMS code, the PIN, the car's position or
  your address, your PSA account email or customer id, your Discord webhook URL, or any file from the `data`
  folder (`psa_session.json`, `psacc.db`, `certs/`, the downloaded APK).
- **Logs**: take them from Settings → Logs or `data/logs/psacc.log` and paste only the minutes around the event.
  The app log is written without tokens, PIN, SMS code, VIN or position, and names cars `car0`, `car1`; read what
  you paste anyway. Container output (`docker compose logs`) and anything captured with DEBUG logging are not
  filtered: do not share DEBUG logs at all.
- **API answers and browser captures** (`/api/status`, network tab, HAR files) contain the VIN and position. Share
  only the fields that matter and replace the rest with placeholders that keep the shape: `<VIN>`, `<TOKEN>`,
  `<LAT>`, `<LON>`, `<EMAIL>`.
- **Screenshots**: take them in demo mode when you can; otherwise crop out the map, addresses and the car name if
  it identifies you.
- If you posted something by mistake, edit it out and say so in the issue so the maintainer can delete the edit
  history; if it was a token or the session file, log in to the PSA account again in Settings to replace it.
