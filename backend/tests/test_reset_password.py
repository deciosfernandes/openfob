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
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)  # the suite may itself run as root (containers)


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


def test_importing_the_store_first_logs_no_locale_warning(tmp_path):
    """The command imports the store before anything else: texts built while it is half imported use the defaults."""
    env = {**os.environ, "PSACC_DATA_DIR": str(tmp_path)}  # settings creates the data dir on import
    done = subprocess.run(
        [sys.executable, "-c", "import psacc.store"], capture_output=True, text=True, timeout=60, env=env
    )
    assert done.returncode == 0
    assert "could not read the locale" not in done.stdout + done.stderr


def test_done_message_warns_about_the_login_lockout(logged, capsys):
    """Whoever forgot the password has usually just failed five logins: the server locks logins for a while."""
    assert reset_password.main(answers(NEW, NEW)) == 0
    assert "5 min" in capsys.readouterr().out


def test_messages_before_the_database_is_open_come_in_both_languages(capsys):
    """No database read yet, so the stored language is unknown: an English install must not get Portuguese only."""
    assert reset_password.main(answers()) == 1
    err = capsys.readouterr().err
    assert "Base de dados não encontrada" in err and "No database found" in err


def test_refusing_root_says_so_in_both_languages(monkeypatch, capsys):
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    assert reset_password.main(answers()) == 2
    err = capsys.readouterr().err
    assert "Não execute este comando como root" in err and "Do not run this command as root" in err


def test_activity_line_is_not_a_car_command(logged):
    """source "control" would list it among the commands of every car on the Controlo page."""
    assert reset_password.main(answers(NEW, NEW)) == 0
    assert store.recent_activity(1)[0].source == "automation"
