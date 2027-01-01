# Security policy

OpenFob controls real cars (charging, and remote commands such as unlocking) and stores the tokens of a PSA
account. Security reports are taken seriously, and handled by a single maintainer in their spare time.

## Supported versions

Only the latest release is supported: the newest `X.Y.Z` on the
[releases page](https://github.com/deciosfernandes/openfob/releases), which is the `latest` tag of the
`deciosfernandes/openfob` image. A fix is published as a new patch version; older versions are not patched.
`http://<server>:3208/api/health` tells which version and commit you run.

## Reporting a vulnerability

**Do not open a public issue, discussion or pull request for a vulnerability.** Report it privately with GitHub's
private vulnerability reporting:

<https://github.com/deciosfernandes/openfob/security/advisories/new>

Please include:

- the `version` and `commit` from `/api/health`, and how the app is installed (published image, local build, source);
- what an attacker can do, and from where (unauthenticated on the network, with a valid session, with shell access
  to the host, through a malicious web page opened by the owner, …);
- the steps, request or proof of concept that shows it, ideally against demo mode (`PSACC_FAKE=1`), which needs no
  car and no PSA account;
- any fix you have in mind.

Redact your own data as you would in a public issue: no VIN, tokens, position, account email, or files from the
`data` folder. Test only on your own installation and your own car. Do not probe PSA's servers, and do not touch
other people's installations, accounts or cars.

## What to expect

- An acknowledgement within about a week. This is a best-effort project with one maintainer: there is no guaranteed
  time to a fix, but a report that lets someone control a car or read its tokens goes first.
- Questions in the private advisory if something is unclear, and a message when the report is accepted or declined,
  with the reason.
- A fix shipped as a new patch release, listed under "Security" in `CHANGELOG.md`, with the advisory published
  after the release. You are credited in it unless you prefer not to be.
- No bug bounty.

## Scope

How the app is meant to run matters for what counts as a vulnerability:

- **One password, local network only.** The app has a single password and no user accounts, and is built to be
  reached on a trusted LAN (or through a VPN). Do not expose it to the Internet. That an exposed instance can be
  attacked by guessing the password is known and documented; a way to get in *without* the password is a
  vulnerability.
- **Secrets live in `/data`.** The PSA session (`psa_session.json`: tokens and OTP secret), the database
  (`psacc.db`) and the client certificate (`certs/`) are readable only by the app's user inside the container.
  Whoever has shell access to the host or can read that folder owns the app by design (that is also how the
  password is reset). A way to read or write those files *through the app* is a vulnerability.
- **Logs.** At the default INFO level the application log is written without tokens, PIN, SMS code, VIN or
  position; finding one of them there is a vulnerability. DEBUG logging must never be enabled in production
  (HTTP-library debug logs can print the login request URL): what leaks with DEBUG switched on by the operator is
  not.

In scope, for example: bypassing the password or the session, cross-site request forgery or scripting against the
logged-in owner, reading or writing files outside what an endpoint is meant to serve, secrets exposed by an API
answer, the log or the published image, and sending car commands without a valid session.

Out of scope:

- The PSA / Stellantis Connected Car API, its servers, its mobile apps and the car itself. They are third-party,
  and OpenFob uses them through a reverse-engineered, unofficial interface. Report problems there to the
  manufacturer.
- Installations run against this guidance: exposed to the Internet, with DEBUG logging, with `PSACC_FAKE=1`, or
  with a `data` folder shared or made readable to others.
- Attacks that first need shell access to the host, the `data` folder or an unlocked browser session of the owner.
- A vulnerability in a dependency with no way to reach it through OpenFob (a plain dependency update is welcome as
  a normal pull request).
- Denial of service against your own instance from the local network.
