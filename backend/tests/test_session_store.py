import json
import logging
import os
import stat
from datetime import datetime, timezone

import pytest

from psacc.psa import session
from psacc.psa.session import load_session, save_session
from tests.psa_fakes import FakeClock, make_session_data

UTC = timezone.utc


def test_round_trip_keeps_every_field_and_utc(tmp_path):
    data = make_session_data(oauth_refresh="r1", oauth_expires_at=datetime(2026, 12, 30, 12, tzinfo=UTC),
                             otp={"k": "v"}, otp_used=[datetime(2026, 12, 30, 11, tzinfo=UTC)],
                             vehicles=[{"vin": "V", "id": "1", "brand": "peugeot", "label": "e-208"}],
                             otp_rejections=2, otp_retry_at=datetime(2026, 12, 30, 13, tzinfo=UTC))
    save_session(data, tmp_path / "s.json")
    loaded = load_session(tmp_path / "s.json")
    assert loaded == data
    assert loaded.oauth_expires_at.tzinfo is not None


def test_file_is_owner_only_and_no_tmp_left(tmp_path):
    save_session(make_session_data(), tmp_path / "s.json")
    assert [p.name for p in tmp_path.iterdir()] == ["s.json"]
    if os.name != "nt":
        assert stat.S_IMODE((tmp_path / "s.json").stat().st_mode) == 0o600


@pytest.mark.parametrize("content", [b"", b"{", b"[]", b'{"client_id": "x"}', b"\xff\xfe\x00"])
def test_corrupt_or_incomplete_file_is_no_session(tmp_path, content):
    (tmp_path / "s.json").write_bytes(content)
    assert load_session(tmp_path / "s.json") is None


def test_wrong_typed_value_is_no_session_and_warns_without_contents(tmp_path, caplog):
    save_session(make_session_data(), tmp_path / "s.json")
    raw = json.loads((tmp_path / "s.json").read_text())
    raw["oauth_expires_at"] = "not a date"
    raw["client_secret"] = "TOPSECRET"
    raw["otp_rejections"] = "x"
    (tmp_path / "s.json").write_text(json.dumps(raw))
    with caplog.at_level(logging.WARNING):
        assert load_session(tmp_path / "s.json") is None
    assert len(caplog.records) == 1
    assert "TOPSECRET" not in caplog.text


def test_unknown_keys_are_ignored(tmp_path):
    data = make_session_data()
    save_session(data, tmp_path / "s.json")
    raw = json.loads((tmp_path / "s.json").read_text())
    raw["extra"] = 1
    (tmp_path / "s.json").write_text(json.dumps(raw))
    assert load_session(tmp_path / "s.json") == data


def test_missing_optional_fields_take_defaults_and_naive_datetime_is_utc(tmp_path):
    raw = {k: "x" for k in ("client_id", "client_secret", "realm", "brand", "country_code", "customer_id")}
    raw["remote_at"] = "2026-12-30T12:00:00"
    (tmp_path / "s.json").write_text(json.dumps(raw))
    loaded = load_session(tmp_path / "s.json")
    assert loaded.remote_at == datetime(2026, 12, 30, 12, tzinfo=UTC)
    assert loaded.vehicles == [] and loaded.otp is None and loaded.otp_used == [] and loaded.otp_rejections == 0


def test_missing_file_is_no_session(tmp_path, caplog):
    with caplog.at_level(logging.WARNING):
        assert load_session(tmp_path / "nope.json") is None
    assert not caplog.records


def test_default_path_is_under_data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(session.settings, "DATA_DIR", tmp_path)
    save_session(make_session_data())
    assert (tmp_path / "psa_session.json").exists()
    assert load_session() == make_session_data()


def test_fake_clock_advances():
    clock = FakeClock()
    start = clock()
    clock.advance(90)
    assert (clock() - start).total_seconds() == 90
