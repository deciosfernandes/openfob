# Application password reset (short design)

## Intent

The app has one password and no email. Someone who forgets it is locked out today: `POST /api/auth/password`
needs the current password. The owner of the server must be able to set a new one; nobody else must.

## Goals / non-goals

- Goal: a person with shell access to the container sets a new password in one command, without a restart,
  keeping all data (PSA session, history, settings).
- Goal: every existing browser session stops working after the reset.
- Non-goal: reset from the web UI, by email, by a file in `/data` or by an environment variable.
- Anti-goal: any moment where the app is reachable with no password (someone else on the network could claim it).

## Approaches

| | How | Trade-off |
|---|---|---|
| **A. Command in the container (chosen by the owner)** | `docker compose exec` runs a module of `psacc` | Needs shell access to the host; no new web surface |
| B. Marker file in `/data` | read at start-up | works with file-only access (NAS), needs a restart |
| C. Environment variable | read at start-up | easily left set: resets on every start |

## Design

- New module `backend/psacc/reset_password.py`, run as `python -m psacc.reset_password`. Documented command:
  `docker compose exec -u psacc <service> python -m psacc.reset_password`.
- It asks for the new password twice with `getpass` (nothing on the command line, nothing in shell history),
  applies the same rules as the API (`MIN_PASSWORD_LEN`, `MAX_PASSWORD_LEN`), stores `hash_password(new)` and does
  `session_epoch += 1`. Exit code 0 on success, non-zero with a one-line message otherwise (mismatch, too short,
  no database found in `PSACC_DATA_DIR`).
- **My call, differs from what was first described** ("erase the hash, back to the first-run screen"): the command
  sets the new password itself. Erasing the hash would leave the app claimable by anyone who reaches it until the
  owner sets a password (the anti-goal above).
- The running server reads the config from the database on each request, so no restart is needed.
- It writes one activity line ("password reset from the command line"; pt and en through `i18n.t`) and nothing
  that contains the password.
- Login screen: a short hint under the form ("Forgot the password? See the README"), pt and en. README gets a
  "Forgot the password" section with the command.
- `CHANGELOG.md`: one line under Added.

## Left to the builder

- Running the command as root (plain `docker exec` without `-u psacc`) must not leave root-owned files in `/data`
  that the app can no longer write: either refuse to run as root with a message giving the right command, or drop
  to the owner of the database file. Pick the smaller one and test it.
- Tests (backend, no network): after a reset the old password is refused, the new one logs in, a cookie issued
  before the reset is rejected; mismatch and too-short input change nothing.
