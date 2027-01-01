<!-- Title: Conventional Commits, e.g. "fix(engine): a battery-limit defer never lets the car start on its own" -->

## What and why

<!-- What changes for the user or operator, and why it is needed. -->

Closes #

## How it was tested

<!-- Tests added or changed, and what you checked by hand: demo mode (PSACC_FAKE=1) or a real car (brand, model, year; never the VIN). -->

## Checklist

- [ ] Tests added or updated for the change (written first where practical)
- [ ] Backend: `python -m pytest -q --cov` and `python -m ruff check psacc tests` pass
- [ ] Frontend: `npm run coverage`, `npm run lint` and `npm run build` pass
- [ ] Every new or changed user-facing text exists in Portuguese and English (`frontend/src/i18n`, `backend/psacc/i18n.py`)
- [ ] A line under `[Unreleased]` in `CHANGELOG.md` if a user or operator would notice the change
- [ ] No secrets, VIN, position or account details in the code, test data, logs or screenshots
- [ ] Screenshots attached (interface changes only)

## Screenshots

<!-- Interface changes only: delete this section otherwise. Use demo mode so that no real car data shows. -->

| Mobile | Tablet | Desktop |
| ------ | ------ | ------- |
|        |        |         |
