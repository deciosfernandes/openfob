"""Formatters and text lookup of psacc.i18n, called directly with a locale or through the stored one."""

import logging
from datetime import UTC, date, datetime

import pytest

from psacc import settings, store
from psacc.i18n import (
    Locale,
    currency_symbol,
    current_locale,
    fmt_date,
    fmt_distance,
    fmt_duration,
    fmt_kwh,
    fmt_money,
    fmt_num,
    fmt_pct,
    fmt_time,
    t,
    use_language,
)

PT = Locale()
EN = Locale(language="en")


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    store.init_db("sqlite://")
    yield
    store.init_db("sqlite://")  # a fresh default database: the locale saved here must not leak into other tests


def save_locale(**fields):
    store.save_config(store.get_config().model_copy(update=fields))


# ---- numbers -----------------------------------------------------------------------------------------------


def test_number_without_decimals_given_shows_only_the_digits_it_needs():
    assert fmt_num(1.5, loc=PT) == "1,5"
    assert fmt_num(2.0, loc=PT) == "2"
    assert fmt_num(0.1234567, loc=EN) == "0.123457"  # at most six
    assert fmt_num(100, loc=PT) == "100"
    assert fmt_num(0.0, loc=PT) == "0"


def test_number_that_rounds_to_zero_never_shows_a_minus_sign():
    assert fmt_num(-0.004, 2, PT) == "0,00"
    assert fmt_num(-0.0000001, loc=EN) == "0"
    assert fmt_num(-0.005001, 2, EN) == "-0.01"


def test_percent_uses_the_decimals_and_the_locale_it_is_given():
    assert fmt_pct(79.6, loc=PT) == "80 %"
    assert fmt_pct(80.5, 1, PT) == "80,5 %"
    assert fmt_pct(80.5, 1, EN) == "80.5%"
    assert fmt_pct(None, loc=EN) == "?"


def test_kwh_uses_one_decimal_by_default_and_the_locale_it_is_given():
    assert fmt_kwh(12.34, loc=PT) == "12,3 kWh"
    assert fmt_kwh(12.34, loc=EN) == "12.3 kWh"
    assert fmt_kwh(12.346, 2, EN) == "12.35 kWh"
    assert fmt_kwh(None, loc=EN) == "? kWh"


# ---- money -------------------------------------------------------------------------------------------------


def test_money_puts_the_symbol_after_in_pt_and_before_in_en():
    assert fmt_money(12.346, loc=PT) == "12,35 €"
    assert fmt_money(0.5, loc=PT) == "0,50 €"
    assert fmt_money(0.5, loc=EN) == "€0.50"
    assert fmt_money(0, loc=PT) == "0,00 €"
    assert fmt_money(3, 0, Locale(language="en", currency="GBP")) == "£3"


def test_negative_money_keeps_its_sign_before_the_symbol():
    assert fmt_money(-1.5, loc=PT) == "-1,50 €"
    assert fmt_money(-1.5, loc=EN) == "-€1.50"
    assert fmt_money(-0.5, loc=EN) == "-€0.50"


def test_negative_amount_that_rounds_to_zero_shows_no_sign():
    assert fmt_money(-0.001, loc=PT) == "0,00 €"
    assert fmt_money(-0.001, loc=EN) == "€0.00"


def test_unknown_currency_is_shown_by_its_code():
    chf = Locale(currency="CHF")
    assert currency_symbol(chf) == "CHF"
    assert fmt_money(5, loc=chf) == "5,00 CHF"
    assert currency_symbol(Locale(currency="USD")) == "$"


# ---- distance, dates, times --------------------------------------------------------------------------------


def test_distance_uses_the_decimals_and_the_locale_it_is_given():
    assert fmt_distance(12.5, 1, EN) == "12.5 km"
    assert fmt_distance(12.5, 1, PT) == "12,5 km"
    assert fmt_distance(16.09344, 1, Locale(language="en", units="imperial")) == "10.0 mi"
    assert fmt_distance(160.9344, loc=Locale(units="imperial")) == "100 mi"


def test_aware_datetime_is_shown_on_the_azores_clock():
    late = datetime(2026, 11, 13, 0, 30, tzinfo=UTC)  # 23:30 on the 12th in the Azores (winter, UTC-1)
    assert fmt_date(late, PT) == "12/11/2026"
    assert fmt_time(late) == "23:30"
    assert fmt_time(datetime(2026, 7, 13, 0, 5, tzinfo=UTC)) == "00:05"  # summer: UTC+0


def test_naive_datetime_and_plain_date_are_shown_as_they_are():
    assert fmt_date(datetime(2026, 11, 12, 0, 30), PT) == "12/11/2026"
    assert fmt_time(datetime(2026, 11, 12, 0, 30)) == "00:30"
    assert fmt_date(date(2026, 1, 2), PT) == "02/01/2026"
    assert fmt_time((7, 5)) == "07:05"


def test_date_follows_the_date_format_of_the_locale():
    day = date(2026, 1, 2)
    assert fmt_date(day, Locale(date_format="ymd")) == "2026-01-02"
    assert fmt_date(day, Locale(date_format="mdy")) == "01/02/2026"
    assert fmt_date(day, Locale(date_format="dmy")) == "02/01/2026"


def test_duration_is_whole_minutes_never_negative():
    assert fmt_duration(125.9, PT) == "2h05"
    assert fmt_duration(125.9, EN) == "2h 05m"
    assert fmt_duration(59, PT) == "0h59"
    assert fmt_duration(-5, EN) == "0h 00m"


# ---- stored locale and text lookup -------------------------------------------------------------------------


def test_formatters_without_a_locale_follow_the_stored_settings(db):
    save_locale(language="en", date_format="ymd", units="imperial", currency="GBP")
    assert current_locale() == Locale("en", "ymd", "imperial", "GBP")
    assert fmt_date(date(2026, 1, 2)) == "2026-01-02"
    assert fmt_distance(160.9344) == "100 mi"
    assert fmt_money(1.5) == "£1.50"
    assert fmt_pct(80.5, 1) == "80.5%"
    assert fmt_kwh(12.34) == "12.3 kWh"
    assert t("reason.unplugged") == "Cable unplugged"


def test_use_language_overrides_only_the_language_and_only_inside_the_block(db):
    save_locale(language="en", date_format="mdy")
    with use_language("pt"):
        assert current_locale() == Locale("pt", "mdy", "metric", "EUR")
        assert t("reason.unplugged") == "Cabo desligado"
    assert t("reason.unplugged") == "Cable unplugged"
    with use_language("xx"):  # not a language we have: the stored one stays
        assert t("reason.unplugged") == "Cable unplugged"


def test_unreadable_settings_fall_back_to_the_defaults_and_are_logged_without_details(db, monkeypatch, caplog):
    def broken():
        raise RuntimeError("secret path /data/psacc.db")

    with monkeypatch.context() as patched, caplog.at_level(logging.WARNING, logger="psacc.i18n"):
        patched.setattr(store, "get_config", broken)
        assert current_locale() == Locale()
        assert t("reason.unplugged") == "Cabo desligado"
    assert caplog.messages[0] == "could not read the locale: RuntimeError"


def test_unknown_text_key_comes_back_as_the_key_and_is_logged(caplog):
    with caplog.at_level(logging.WARNING, logger="psacc.i18n"):
        assert t("no.such.key", n=1) == "no.such.key"
    assert caplog.messages == ["missing text 'no.such.key'"]


def test_placeholders_are_filled_from_the_parameters_and_left_alone_without_any():
    assert t("reason.limit", PT, pct="80 %") == "Limite de 80 % atingido"
    assert t("reason.limit", EN, pct="80%") == "Limit of 80% reached"
    assert t("reason.limit", PT) == "Limite de {pct} atingido"
