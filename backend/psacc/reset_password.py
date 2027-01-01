"""Set a new application password from the server: ``python -m psacc.reset_password``.

For the owner who forgot it. There is no reset over HTTP: shell access to the container is the proof of ownership.
The running server reads the configuration on each request, so it needs no restart; every session is signed out.
"""

import getpass
import os
import sys
from collections.abc import Callable

from . import settings, store
from .auth import MAX_PASSWORD_LEN, MIN_PASSWORD_LEN, hash_password
from .i18n import LANGUAGES, t, use_language


def _refuse(message: str, code: int = 1) -> int:
    print(message, file=sys.stderr)
    return code


def _every_language(key: str, **params: object) -> str:
    """Before the database is open the stored language is unknown: say it in each one."""
    lines = []
    for language in LANGUAGES:
        with use_language(language):
            lines.append(t(key, **params))
    return "\n".join(lines)


def main(ask: Callable[[str], str] = getpass.getpass) -> int:
    """0: password changed; 1: refused, nothing changed; 2: run as root."""
    # root would leave files in the data dir that the app (user psacc) can no longer write
    if getattr(os, "geteuid", lambda: 1)() == 0:
        return _refuse(_every_language("reset.as_root"), 2)
    db = settings.DATA_DIR / "psacc.db"
    if not db.is_file():  # wrong container or data dir: init_db would create an empty database there
        return _refuse(_every_language("reset.no_database", path=db))
    store.init_db()
    try:
        new = ask(t("reset.prompt_new"))
        repeat = ask(t("reset.prompt_repeat"))
    except (EOFError, KeyboardInterrupt):
        return _refuse("\n" + t("reset.cancelled"))
    if len(new) < MIN_PASSWORD_LEN:
        return _refuse(t("auth.password_too_short", n=MIN_PASSWORD_LEN))
    if len(new) > MAX_PASSWORD_LEN:
        return _refuse(t("auth.password_too_long", n=MAX_PASSWORD_LEN))
    if new != repeat:
        return _refuse(t("reset.mismatch"))
    hashed = hash_password(new)  # slow on purpose: before the read, so a setting saved meanwhile is not overwritten
    cfg = store.get_config()
    cfg.password_hash = hashed
    cfg.session_epoch += 1  # signs out every browser
    store.save_config(cfg)
    store.log_activity("action", t("activity.password_reset"))
    print(t("reset.done"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
