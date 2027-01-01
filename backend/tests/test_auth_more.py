"""Password hashing, the login rate limiter and the session guard, without the HTTP layer."""

import hashlib
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from psacc import settings, store
from psacc.auth import (
    FAILURE_WINDOW_S,
    MAX_FAILURES,
    LoginRateLimiter,
    hash_password,
    is_logged_in,
    require_login,
    start_session,
    verify_password,
)

SALT = bytes(range(16))


def stored_hash(password: str, n: int = 2**14, scheme: str = "scrypt") -> str:
    """A stored value built straight from hashlib, independent of ``hash_password``."""
    digest = hashlib.scrypt(password.encode(), salt=SALT, n=n, r=8, p=1, maxmem=128 * 1024 * 1024, dklen=32)
    return f"{scheme}${n}$8$1${SALT.hex()}${digest.hex()}"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


# ---- passwords ---------------------------------------------------------------------------------------------


def test_hash_has_the_scrypt_parameters_a_16_byte_salt_and_a_32_byte_digest():
    scheme, n, r, p, salt, digest = hash_password("segredo123").split("$")
    assert (scheme, n, r, p) == ("scrypt", "16384", "8", "1")
    assert len(bytes.fromhex(salt)) == 16
    assert len(bytes.fromhex(digest)) == 32


def test_same_password_hashes_differently_each_time_and_both_verify():
    a, b = hash_password("segredo123"), hash_password("segredo123")
    assert a != b
    assert verify_password("segredo123", a) and verify_password("segredo123", b)


def test_wrong_password_is_refused():
    stored = hash_password("segredo123")
    assert verify_password("segredo124", stored) is False
    assert verify_password("", stored) is False


def test_hash_stored_by_an_earlier_run_still_verifies():
    stored = stored_hash("pâssword €")  # non-ASCII: the password is hashed as UTF-8
    assert verify_password("pâssword €", stored) is True
    assert verify_password("password", stored) is False


def test_hash_stored_with_a_higher_cost_still_verifies():
    # n = 2**15 needs 32 MiB, more than hashlib's default limit
    assert verify_password("segredo123", stored_hash("segredo123", n=2**15)) is True


def test_hash_of_another_scheme_is_refused_even_when_the_digest_matches():
    assert verify_password("segredo123", stored_hash("segredo123", scheme="bcrypt")) is False
    assert verify_password("segredo123", stored_hash("segredo123", scheme="SCRYPT")) is False


@pytest.mark.parametrize(
    "stored",
    [None, "", "scrypt", "not a hash", "scrypt$16384$8$1$zz$zz", "scrypt$x$8$1$00$00", "scrypt$16384$8$1$00$00$extra"],
)
def test_missing_or_malformed_stored_hash_is_refused(stored):
    assert verify_password("segredo123", stored) is False


# ---- rate limiter ------------------------------------------------------------------------------------------


def fail(limiter: LoginRateLimiter, times: int = 1) -> None:
    for _ in range(times):
        assert limiter.try_acquire() is True
        limiter.release(False)


def test_sixth_attempt_is_refused_after_five_failures():
    limiter = LoginRateLimiter(Clock())
    fail(limiter, MAX_FAILURES)
    assert limiter.try_acquire() is False


def test_attempts_still_being_checked_count_towards_the_limit():
    limiter = LoginRateLimiter(Clock())
    assert [limiter.try_acquire() for _ in range(MAX_FAILURES + 1)] == [True] * MAX_FAILURES + [False]
    limiter.release(False)  # one of them finished (and failed): still five on record
    assert limiter.try_acquire() is False


def test_finished_attempts_free_their_slot():
    limiter = LoginRateLimiter(Clock())
    for _ in range(3 * MAX_FAILURES):  # successes never add up
        assert limiter.try_acquire() is True
        limiter.release(True)
    fail(limiter, MAX_FAILURES - 1)
    assert limiter.try_acquire() is True  # four failures and nothing in flight: the fifth attempt is allowed
    limiter.release(False)
    assert limiter.try_acquire() is False


def test_successful_login_forgets_earlier_failures():
    limiter = LoginRateLimiter(Clock())
    fail(limiter, MAX_FAILURES - 1)
    assert limiter.try_acquire() is True
    limiter.release(True)
    fail(limiter, MAX_FAILURES)  # a full new budget
    assert limiter.try_acquire() is False


def test_failure_stops_counting_exactly_when_the_window_has_passed():
    clock = Clock()
    limiter = LoginRateLimiter(clock)
    fail(limiter, MAX_FAILURES)
    clock.now += FAILURE_WINDOW_S - 1
    assert limiter.try_acquire() is False
    clock.now += 1
    assert limiter.try_acquire() is True


def test_only_the_failures_older_than_the_window_are_forgotten():
    clock = Clock()
    limiter = LoginRateLimiter(clock)
    fail(limiter, 1)
    clock.now += 200
    fail(limiter, MAX_FAILURES - 1)
    assert limiter.try_acquire() is False
    clock.now += FAILURE_WINDOW_S - 200  # the first failure is now out of the window, the other four are not
    assert limiter.try_acquire() is True
    limiter.release(False)
    assert limiter.try_acquire() is False


# ---- session -----------------------------------------------------------------------------------------------


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    store.init_db("sqlite://")
    yield
    store.init_db("sqlite://")  # a fresh default database: the epoch saved here must not leak into other tests


def request_with(session: dict) -> SimpleNamespace:
    return SimpleNamespace(session=session)


def test_start_session_drops_what_the_cookie_held_and_marks_it_logged_in(db):
    request = request_with({"leftover": 1, "auth": False})
    start_session(request, 0)
    assert request.session == {"auth": True, "epoch": 0}
    assert is_logged_in(request) is True
    require_login(request)  # does not raise


def test_session_of_an_earlier_password_epoch_is_not_logged_in(db):
    cfg = store.get_config()
    store.save_config(cfg.model_copy(update={"session_epoch": cfg.session_epoch + 1}))
    assert is_logged_in(request_with({"auth": True, "epoch": cfg.session_epoch})) is False
    assert is_logged_in(request_with({"auth": True, "epoch": cfg.session_epoch + 1})) is True


def test_session_needs_the_login_mark_itself_not_just_the_epoch(db):
    assert is_logged_in(request_with({"epoch": 0})) is False
    assert is_logged_in(request_with({"auth": "yes", "epoch": 0})) is False
    assert is_logged_in(request_with({})) is False


def test_require_login_answers_401_with_the_invalid_session_text(db):
    with pytest.raises(HTTPException) as exc:
        require_login(request_with({}))
    assert (exc.value.status_code, exc.value.detail) == (401, "Sessão inválida, inicie sessão")
