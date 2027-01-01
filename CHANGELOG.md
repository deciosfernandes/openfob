# Changelog

All notable changes to OpenFob are listed here, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Each version is a
[GitHub release](https://github.com/deciosfernandes/openfob/releases) and a Docker image tag
(`deciosfernandes/openfob:X.Y.Z`).

## [Unreleased]

## [1.1.1] - 2027-01-01

### Changed

- The image now runs on Python 3.15 (was 3.12) and its frontend is built with Node 26 (was 22). Nothing to do on
  update.
- paho-mqtt 1.6.1 → 2.2.0, checked against a real PSA account: MQTT connection, sending a command and receiving
  the answer.

## [1.1.0] - 2027-01-01

### Added

- Forgot the app password? Set a new one from the server with one command (see "Forgot the password" in the
  README). Every browser is signed out.
- Charges: "set price" now takes the total you paid (the default, for a one-off public charger) or a price per
  kWh. A price entered by hand can be changed or removed later whatever the place, and "Recalculate costs" keeps it.
- Guided first-run setup: after you set the app password, a wizard walks you through region (date format, units,
  currency), the PSA account and creating Home from the car's position, and ends with what is left to check. The
  account and Home steps can be skipped; while the PSA account is not set up, a banner reopens the wizard.
- Choose how consumption is shown in Settings → Language & region (and in the first-run wizard): kWh/100 km
  (the default), Wh/km or km/kWh, per mile with imperial units. Display only: stored data does not change.

### Fixed

- Dashboard battery chart: the time axis shows a few whole-hour labels instead of one overlapping label per
  reading.
- Charge curve (Charges): the time axis shows a few labels on round times (every 5 minutes to every few hours,
  by the length of the charge) instead of one per reading.
- Start-up no longer logs six harmless `could not read the locale` warnings.
- Image build: the frontend is built once, on the builder's own platform, instead of once per target
  architecture. The release workflow hung on `npm ci` under arm64 emulation.

## [1.0.2] - 2027-01-01

### Added

- `/api/health` reports which build is running: `version` and `commit`.
- Publishing a GitHub release builds the `linux/amd64` + `linux/arm64` image and pushes it to Docker Hub.

### Changed

- urllib3 1.26 → 2.8 and pycryptodomex 3.23.0 → 3.24.2, checked against a real PSA account before release:
  login, SMS + PIN activation, token refresh, REST reads, MQTT connection and sending a command.
- `docker-compose.yml` passes `GIT_COMMIT` to the image build.

### Security

- The APK download path is normalised and checked against its destination folder.

## [1.0.1] - 2027-01-01

### Added

- Docker Hub image [`deciosfernandes/openfob`](https://hub.docker.com/r/deciosfernandes/openfob) for
  `linux/amd64` and `linux/arm64`.

### Changed

- `docker-compose.yml` names the published image: `docker compose pull && docker compose up -d` installs without
  building; `docker compose up -d --build` still builds the checkout.
- Frontend dependencies updated to the latest minor/patch versions, including vite 8.4.6 (fixes a
  development-server advisory; the image never ran vite). Backend lock file regenerated.
- Package versions (backend, frontend) follow the release number.

### Security

- The CI workflow token is read-only.
- The APK download refuses a path as file name.

## [1.0.0] - 2027-01-01

First release under the name **OpenFob** (previously PSACC; internal names stay `psacc`).

### Added

- Monitoring: battery, range, cable, location, mileage and battery health, on a dashboard of widgets the user
  arranges.
- Control: charge now, preconditioning, lock/unlock, lights and horn.
- Off-peak charging around the EDA (Azores) tri-hourly tariff, with a battery limit (default 80 %).
- History: charge sessions with cost per tariff period, trips and consumption.
- Several cars of the same PSA account, places (home / work / other), Discord notifications, log viewer.
- Interface in Portuguese and English, light and dark themes.
- Key fob logo, favicon, phone home-screen icons and web manifest.
- The browser tab shows the page name; on the dashboard, the car name and its charge.

[Unreleased]: https://github.com/deciosfernandes/openfob/compare/v1.1.1...HEAD
[1.1.1]: https://github.com/deciosfernandes/openfob/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/deciosfernandes/openfob/compare/v1.0.2...v1.1.0
[1.0.2]: https://github.com/deciosfernandes/openfob/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/deciosfernandes/openfob/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/deciosfernandes/openfob/releases/tag/v1.0.0
