"""Places: great-circle distances against independent reference values, and the edges of a usable fix."""

import dataclasses
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from psacc.places import Place, PositionFix, distance_m, fix_is_stale, locate, place_at, update_fix
from tests.fakes import default_snapshot

NOW = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)
HOME = Place(id=1, name="Casa", kind="home", lat=10.0, lon=20.0)


def car(**kw):
    return dataclasses.replace(default_snapshot(), **{"mileage_km": 1000.0, **kw})


def test_distance_matches_reference_values_in_every_direction():
    # references from the spherical law of cosines with the same Earth radius (6371 km)
    assert distance_m(0, 0, 1, 0) == pytest.approx(111_194.93, rel=1e-6)  # one degree of latitude
    assert distance_m(0, 0, 0, 1) == pytest.approx(111_194.93, rel=1e-6)  # one degree of longitude at the equator
    assert distance_m(60, 0, 60, 1) == pytest.approx(55_596.93, rel=1e-6)  # half of that at 60° N
    assert distance_m(0, 0, 0, 90) == pytest.approx(10_007_543.4, rel=1e-6)  # a quarter of the equator
    assert distance_m(38.5, -28.0, 37.7, -25.7) == pytest.approx(220_031.19, rel=1e-6)  # Faial -> São Miguel


def test_distance_is_the_same_both_ways():
    assert distance_m(38.5, -28.0, 37.7, -25.7) == pytest.approx(distance_m(37.7, -25.7, 38.5, -28.0))


def test_two_places_on_the_same_spot_resolve_to_the_first_one_listed():
    twin = Place(id=9, name="Garagem", kind="other", lat=10.0, lon=20.0)
    assert place_at(10.0, 20.0, [HOME, twin]) == HOME
    assert place_at(10.0, 20.0, [twin, HOME]) == twin


def test_position_time_in_another_zone_is_compared_as_an_instant():
    azores = timezone(timedelta(hours=-1))
    fix = PositionFix(lat=10.0, lon=20.0, at=datetime(2026, 11, 12, 11, 0), mileage_km=1000.0)  # naive: 11:00 UTC
    newer = car(latitude=10.1, longitude=20.1, position_at=datetime(2026, 11, 12, 10, 30, tzinfo=azores))  # 11:30 UTC
    assert update_fix(newer, fix) == PositionFix(lat=10.1, lon=20.1, at=newer.position_at, mileage_km=1000.0)
    older = car(latitude=10.1, longitude=20.1, position_at=datetime(2026, 11, 12, 9, 30, tzinfo=azores))  # 10:30 UTC
    assert update_fix(older, fix) is None


def test_fix_of_exactly_sixty_minutes_is_still_fresh_and_one_second_more_needs_the_odometers():
    fix = PositionFix(lat=10.0, lon=20.0, at=NOW - timedelta(minutes=60), mileage_km=None)
    assert fix_is_stale(NOW, fix, None) is False
    assert fix_is_stale(NOW + timedelta(seconds=1), fix, None) is True


def test_old_fix_holds_while_the_odometer_moved_no_more_than_100_metres():
    fix = PositionFix(lat=10.0, lon=20.0, at=NOW - timedelta(hours=5), mileage_km=0.0)
    assert fix_is_stale(NOW, fix, 0.0) is False
    assert fix_is_stale(NOW, fix, 0.1) is False  # exactly the tolerance
    assert fix_is_stale(NOW, fix, 0.2) is True
    assert fix_is_stale(NOW, fix, None) is True  # cannot prove the car stayed


def test_old_fix_with_a_moved_odometer_locates_the_car_as_unknown_even_at_home():
    fix = PositionFix(lat=10.0, lon=20.0, at=NOW - timedelta(hours=5), mileage_km=1000.0)
    assert locate(NOW, car(mileage_km=1000.0), fix, [HOME]) == ("home", HOME)
    assert locate(NOW, car(mileage_km=1012.0), fix, [HOME]) == ("unknown", None)


def test_a_price_is_only_accepted_on_other_places():
    assert Place(name="Posto", kind="other", lat=0, lon=0, price_eur_kwh=0.45).price_eur_kwh == 0.45
    for kind in ("home", "work"):
        with pytest.raises(ValidationError) as exc:
            Place(name="x", kind=kind, lat=0, lon=0, price_eur_kwh=0.45)
        assert exc.value.errors()[0]["msg"] == "Value error, Preço: só se aplica a locais do tipo outro"
