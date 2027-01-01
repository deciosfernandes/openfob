import os
import subprocess
import sys

import pytest

from psacc import reset_password, settings, store
from psacc.auth import MAX_PASSWORD_LEN, MIN_PASSWORD_LEN
from psacc.i18n import t
from tests.test_api import make_client

OLD = "old-password"
NEW = "new-password"


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    monkeypatch.delenv("PSACC_STATIC_DIR", raising=False)


@pytest.fixture
def client():
    with make_client() as c:
        yield c


@pytest.fixture
def logged(client):
    assert client.post("/api/auth/setup", json={"password": OLD}).status_code == 200
    return client


def answers(*values):
    """A stand-in for getpass: returns the queued answers, raises the queued exceptions."""
    queue = list(values)
    asked = []

    def ask(prompt: str) -> str:
        asked.append(prompt)
        value = queue.pop(0)
        if isinstance(value, BaseException):
            raise value
        return value

    ask.asked = asked
    return ask


def login(client, password: str) -> int:
    return client.post("/api/auth/login", json={"password": password}).status_code


def test_reset_replaces_the_password(logged):
    assert reset_password.main(answers(NEW, NEW)) == 0
    assert login(logged, OLD) == 401
    assert login(logged, NEW) == 200


def test_reset_revokes_existing_sessions(logged):
    assert logged.get("/api/status").status_code == 200
    assert reset_password.main(answers(NEW, NEW)) == 0
    assert logged.get("/api/status").status_code == 401


def test_reset_logs_one_activity_line_without_the_password(logged):
    before = len(store.recent_activity(500))
    assert reset_password.main(answers(NEW, NEW)) == 0
    rows = store.recent_activity(500)
    assert len(rows) == before + 1
    assert rows[0].message == t("activity.password_reset")
    assert not any(NEW in r.message for r in rows)


@pytest.mark.parametrize(
    "first, second",
    [
        (NEW, NEW + "x"),  # mismatch
        ("a" * (MIN_PASSWORD_LEN - 1),) * 2,  # too short
        ("a" * (MAX_PASSWORD_LEN + 1),) * 2,  # too long
        (EOFError(), NEW),  # Ctrl-D
        (KeyboardInterrupt(), NEW),  # Ctrl-C
        (NEW, EOFError()),
    ],
)
def test_refused_input_changes_nothing(logged, first, second):
    epoch = store.get_config().session_epoch
    assert reset_password.main(answers(first, second)) == 1
    assert store.get_config().session_epoch == epoch
    assert logged.get("/api/status").status_code == 200
    assert login(logged, OLD) == 200


@pytest.mark.parametrize("password", ["a" * MIN_PASSWORD_LEN, "a" * MAX_PASSWORD_LEN, "pàsswörd-çã"])
def test_boundary_lengths_and_unicode(logged, password):
    assert reset_password.main(answers(password, password)) == 0
    assert login(logged, password) == 200


def test_no_database_creates_none(tmp_path):
    ask = answers(NEW, NEW)
    assert reset_password.main(ask) == 1
    assert list(tmp_path.iterdir()) == []
    assert ask.asked == []


def test_refuses_root(logged, tmp_path, monkeypatch):
    stored = store.get_config().password_hash
    files = sorted(p.name for p in tmp_path.iterdir())
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    ask = answers(NEW, NEW)
    assert reset_password.main(ask) == 2
    assert ask.asked == []
    assert store.get_config().password_hash == stored
    assert sorted(p.name for p in tmp_path.iterdir()) == files


def test_sets_password_when_none_was_set(client):
    assert store.get_config().password_hash is None
    assert reset_password.main(answers(NEW, NEW)) == 0
    assert login(client, NEW) == 200


def test_messages_never_contain_the_password(logged, capsys):
    assert reset_password.main(answers(NEW, NEW)) == 0
    out = capsys.readouterr()
    assert NEW not in out.out + out.err
    assert t("reset.done") in out.out


def test_importing_the_store_first_logs_no_locale_warning():
    """The command imports the store before anything else: texts built while it is half imported use the defaults."""
    done = subprocess.run([sys.executable, "-c", "import psacc.store"], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0
    assert "could not read the locale" not in done.stdout + done.stderr
