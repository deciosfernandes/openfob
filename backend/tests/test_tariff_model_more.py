"""Tariff validation messages and helpers: what the user is told when a tariff is rejected."""

from datetime import date

import pytest
from pydantic import ValidationError

from psacc.tariff.model import Price, Season, Slot, Tariff, hhmm
from psacc.tariff.presets import EDA_TRI_SEMANAL

FLAT = [Slot(start=0, end=1440, period="vazio")]
ALL_MONTHS = list(range(1, 13))


def day(*slots):
    return [Slot(start=a, end=b, period=p) for a, b, p in slots]


def rejection(weekday) -> str:
    """The message shown for a tariff whose weekday slots are ``weekday``."""
    season = Season(name="Inverno", months=ALL_MONTHS, days={"weekday": weekday, "saturday": FLAT, "sunday": FLAT})
    with pytest.raises(ValidationError) as exc:
        Tariff(name="t", seasons=[season])
    errors = exc.value.errors()
    assert len(errors) == 1
    return errors[0]["msg"].removeprefix("Value error, ")


def test_hhmm_formats_minutes_of_the_day_as_a_24h_clock():
    assert hhmm(0) == "00:00"
    assert hhmm(61) == "01:01"
    assert hhmm(18 * 60 + 30) == "18:30"
    assert hhmm(1440) == "24:00"


def test_slot_that_ends_before_it_starts_is_rejected_with_its_span():
    msg = rejection(day((0, 600, "vazio"), (900, 600, "cheias"), (900, 1440, "vazio")))
    assert msg == "Inverno / dias úteis: intervalo inválido 15:00–10:00"


def test_zero_length_slot_is_rejected():
    msg = rejection(day((0, 420, "vazio"), (420, 420, "ponta"), (420, 1440, "cheias")))
    assert msg == "Inverno / dias úteis: intervalo inválido 07:00–07:00"


def test_slot_past_midnight_is_rejected():
    msg = rejection(day((0, 1455, "vazio")))
    assert msg == "Inverno / dias úteis: intervalo inválido 00:00–24:15"


def test_slot_off_the_15_minute_grid_is_rejected_naming_the_day():
    msg = rejection(day((0, 425, "vazio"), (425, 1440, "cheias")))
    assert msg == "Inverno / dias úteis: os intervalos têm de ser múltiplos de 15 minutos"


def test_overlapping_slot_is_rejected_with_its_span():
    msg = rejection(day((0, 600, "vazio"), (540, 1440, "cheias")))
    assert msg == "Inverno / dias úteis: o intervalo 09:00–24:00 sobrepõe-se ao anterior"


def test_gap_between_slots_is_rejected_with_the_missing_span():
    msg = rejection(day((0, 420, "vazio"), (480, 1440, "cheias")))
    assert msg == "Inverno / dias úteis: falta o intervalo 07:00–08:00"


def test_day_that_stops_before_midnight_is_rejected_with_the_missing_span():
    msg = rejection(day((0, 600, "vazio")))
    assert msg == "Inverno / dias úteis: falta o intervalo 10:00–24:00"


def test_season_for_a_month_no_season_has_says_which_month():
    with pytest.raises(ValueError, match="^O mês 13 não pertence a nenhuma estação$"):
        EDA_TRI_SEMANAL.season_for(13)


def test_season_for_picks_the_season_that_lists_the_month():
    assert EDA_TRI_SEMANAL.season_for(5).name == "Inverno"
    assert EDA_TRI_SEMANAL.season_for(6).name == "Verão"
    assert EDA_TRI_SEMANAL.season_for(10).name == "Verão"
    assert EDA_TRI_SEMANAL.season_for(11).name == "Inverno"


def test_price_applies_from_its_first_day_and_adds_vat():
    tariff = EDA_TRI_SEMANAL.model_copy(
        update={
            "prices": [
                Price(period="vazio", eur_kwh=0.10, valid_from=date(2026, 1, 1)),
                Price(period="vazio", eur_kwh=0.20, valid_from=date(2026, 7, 1)),
                Price(period="ponta", eur_kwh=0.90, valid_from=date(2026, 1, 1)),
            ],
            "vat_pct": 16,
        }
    )
    assert tariff.price_at("vazio", date(2025, 12, 31)) is None  # nothing in force yet
    assert tariff.price_at("vazio", date(2026, 6, 30)) == pytest.approx(0.116)
    assert tariff.price_at("vazio", date(2026, 7, 1)) == pytest.approx(0.232)  # the new price's own first day
    assert tariff.price_at("cheias", date(2026, 7, 1)) is None  # another period's price never applies
