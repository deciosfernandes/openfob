"""Cost of a charge: the cases the period split and the kWh fallback have to get right."""

from datetime import UTC, date, datetime

import pytest

from psacc.history.charges import ChargeSample, ChargeSession
from psacc.history.cost import session_cost
from psacc.settings import TZ
from psacc.tariff.model import Price
from psacc.tariff.presets import EDA_TRI_SEMANAL

TARIFF = EDA_TRI_SEMANAL.model_copy(
    update={
        "prices": [
            Price(period="vazio", eur_kwh=0.10, valid_from=date(2026, 1, 1)),
            Price(period="cheias", eur_kwh=0.20, valid_from=date(2026, 1, 1)),
            Price(period="ponta", eur_kwh=0.40, valid_from=date(2026, 1, 1)),
        ],
        "vat_pct": 0,
    }
)
CAPACITY = 46.0


def local(h, m, day=12):  # Thursday 12/11/2026, winter weekday: vazio until 07:00, then cheias
    return datetime(2026, 11, day, h, m, tzinfo=TZ).astimezone(UTC)


def make(kind="home", **kw):
    base = dict(started_at=local(0, 10), ended_at=local(7, 30), place_kind=kind, soc_start=20, soc_end=70, kwh=23.0)
    return ChargeSession(**{**base, **kw})


def sample(h, m, soc):
    return ChargeSample(session_id=1, at=local(h, m), soc=soc, rate_kmh=30)


def test_home_charge_without_samples_is_priced_at_the_period_it_started_in():
    assert session_cost(make(), [], TARIFF, CAPACITY) == pytest.approx(23.0 * 0.10)
    assert session_cost(make(started_at=local(8, 0)), [], TARIFF, CAPACITY) == pytest.approx(23.0 * 0.20)


def test_home_charge_with_one_sample_is_priced_at_the_period_it_started_in():
    assert session_cost(make(), [sample(8, 0, 20)], TARIFF, CAPACITY) == pytest.approx(23.0 * 0.10)


def test_home_charge_with_two_samples_is_priced_at_the_period_of_their_midpoint():
    # 06:00 -> 08:00: the midpoint 07:00 is already cheias (a third of the way, 06:40, would still be vazio)
    samples = [sample(6, 0, 20), sample(8, 0, 70)]
    assert session_cost(make(started_at=local(6, 0)), samples, TARIFF, CAPACITY) == pytest.approx(23.0 * 0.20)


def test_home_charge_that_added_nothing_costs_nothing():
    assert session_cost(make(soc_end=20, kwh=0.0), [], TARIFF, CAPACITY) == 0.0
    assert session_cost(make(soc_end=20, kwh=0.0), [sample(0, 10, 20), sample(1, 0, 20)], TARIFF, CAPACITY) == 0.0


def test_home_cost_is_scaled_up_to_the_session_kwh_when_the_samples_show_a_smaller_rise():
    # the samples saw 1 % (0.46 kWh) but the session gained 2 % (0.92 kWh): the cost is for all of it
    samples = [sample(1, 0, 20), sample(2, 0, 21)]
    session = make(soc_start=20, soc_end=22, kwh=0.92)
    assert session_cost(session, samples, TARIFF, CAPACITY) == pytest.approx(0.92 * 0.10)


def test_home_price_is_the_one_in_force_on_the_azores_day_of_the_charge():
    # 23:30 on the 12th in the Azores is already 00:30 UTC on the 13th, when the new price starts
    tariff = TARIFF.model_copy(
        update={"prices": [*TARIFF.prices, Price(period="cheias", eur_kwh=0.50, valid_from=date(2026, 11, 13))]}
    )
    late = make(started_at=local(23, 30), ended_at=local(23, 50), soc_start=20, soc_end=30, kwh=4.6)
    assert late.started_at.date() == date(2026, 11, 13)  # the UTC day is the wrong one to use
    assert session_cost(late, [], tariff, CAPACITY) == pytest.approx(4.6 * 0.20)
    next_day = make(started_at=local(23, 30, day=13), ended_at=local(23, 50, day=13), soc_start=20, soc_end=30, kwh=4.6)
    assert session_cost(next_day, [], tariff, CAPACITY) == pytest.approx(4.6 * 0.50)


def test_stored_kwh_wins_over_the_soc_difference():
    # 20 -> 70 % of 46 kWh would be 23 kWh, but the session says 10
    assert session_cost(make("other", kwh=10.0), [], TARIFF, CAPACITY, place_price=0.5) == pytest.approx(5.0)


def test_kwh_is_derived_from_the_soc_rise_when_the_session_has_none():
    assert session_cost(make("other", kwh=None), [], TARIFF, CAPACITY, place_price=0.5) == pytest.approx(11.5)
    assert session_cost(make("other", kwh=None, price_override_eur_kwh=0.3), [], TARIFF, CAPACITY) == pytest.approx(6.9)
    assert session_cost(make("home", kwh=None), [], TARIFF, CAPACITY) == pytest.approx(23.0 * 0.10)


def test_cost_is_unknown_while_neither_kwh_nor_the_final_soc_is_known():
    open_session = make("other", kwh=None, soc_end=None, ended_at=None)
    assert session_cost(open_session, [], TARIFF, CAPACITY, place_price=0.5) is None
    assert session_cost(open_session.model_copy(update={"place_kind": "home"}), [], TARIFF, CAPACITY) is None
    override = open_session.model_copy(update={"price_override_eur_kwh": 0.3})
    assert session_cost(override, [], TARIFF, CAPACITY, place_price=0.5) is None


def test_work_charge_is_free_even_before_its_kwh_is_known():
    assert session_cost(make("work", kwh=None, soc_end=None, ended_at=None), [], TARIFF, CAPACITY) == 0.0


def test_price_override_wins_over_the_place_and_the_tariff():
    assert session_cost(make("work", price_override_eur_kwh=0.3), [], TARIFF, CAPACITY) == pytest.approx(6.9)
    assert session_cost(make("home", price_override_eur_kwh=0.0), [], TARIFF, CAPACITY) == 0.0
    assert session_cost(make("other", price_override_eur_kwh=0.3), [], TARIFF, CAPACITY, 0.5) == pytest.approx(6.9)
