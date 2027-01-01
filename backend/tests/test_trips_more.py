"""TripDetector edges: when a trip ends, what is too short to count, and what is unknown."""

import dataclasses
from datetime import UTC, datetime, timedelta

from psacc.history.trips import TripDetector
from psacc.places import Place
from tests.fakes import default_snapshot

T0 = datetime(2026, 11, 12, 8, 0, tzinfo=UTC)
HOME = Place(id=1, name="Casa", kind="home", lat=1.0, lon=1.0)
WORK = Place(id=2, name="Trabalho", kind="work", lat=2.0, lon=2.0)


def at(minutes):
    return T0 + timedelta(minutes=minutes)


def snap(minutes, km, soc=80.0, plugged=False, **kw):
    t = at(minutes)
    base = dict(at=t, energy_at=t, mileage_km=km, soc=soc, plugged=plugged, charging=False, latitude=1.0, longitude=1.0)
    return dataclasses.replace(default_snapshot(), **{**base, **kw})


def test_trip_ends_when_the_odometer_has_been_still_for_exactly_ten_minutes():
    d = TripDetector(46)
    assert d.feed(snap(0, 1000), "home", HOME) is None
    assert d.feed(snap(30, 1010, soc=75), "other", None) is None
    assert d.stop_check_at() == at(40)
    assert d.feed(snap(39, 1010, soc=75), "work", WORK) is None  # 9 minutes: may be a traffic light
    trip = d.feed(snap(40, 1010, soc=75), "work", WORK)
    assert trip is not None and trip.km == 10
    assert (trip.departed_at, trip.arrived_at) == (at(0), at(30))
    assert d.stop_check_at() is None


def test_trip_ends_at_once_on_a_plugged_in_read_that_brings_the_last_kilometres():
    d = TripDetector(46)
    d.feed(snap(0, 1000), "home", HOME)
    d.feed(snap(30, 1010, soc=75), "other", None)
    trip = d.feed(snap(45, 1020, soc=70, plugged=True, latitude=2.0, longitude=2.0), "work", WORK)
    assert trip is not None
    assert trip.km == 20 and trip.arrived_at == at(45)
    assert (trip.soc_start, trip.soc_end) == (80.0, 70.0)
    assert (trip.to_kind, trip.to_name, trip.to_lat, trip.to_lon) == ("work", "Trabalho", 2.0, 2.0)


def test_trip_of_exactly_half_a_kilometre_counts_and_a_shorter_one_does_not():
    d = TripDetector(46)
    d.feed(snap(0, 1000), "home", HOME)
    d.feed(snap(5, 1000.5), "other", None)
    trip = d.feed(snap(20, 1000.5), "other", None)
    assert trip is not None and trip.km == 0.5

    d = TripDetector(46)
    d.feed(snap(0, 1000), "home", HOME)
    d.feed(snap(5, 1000.25), "other", None)
    assert d.feed(snap(20, 1000.25), "other", None) is None


def test_odometer_going_backwards_abandons_the_trip_and_the_next_one_starts_from_that_read():
    d = TripDetector(46)
    d.feed(snap(0, 1000), "home", HOME)
    d.feed(snap(10, 1010), "other", None)
    assert d.feed(snap(20, 900), "work", WORK) is None  # reset or bad read: no trip of -100 km
    assert d.stop_check_at() is None
    assert d.feed(snap(30, 905, soc=78), "other", None) is None
    trip = d.feed(snap(45, 905, soc=78), "home", HOME)
    assert trip is not None
    assert (trip.km, trip.from_kind, trip.from_name, trip.to_kind) == (5, "work", "Trabalho", "home")
    assert trip.departed_at == at(20)


def test_trip_with_unknown_soc_at_arrival_is_kept_with_unknown_energy():
    d = TripDetector(46)
    d.feed(snap(0, 1000), "home", HOME)
    d.feed(snap(30, 1010, soc=None), "other", None)
    trip = d.feed(snap(45, 1010, soc=None), "other", None)
    assert trip is not None and trip.km == 10
    assert (trip.soc_start, trip.soc_end, trip.kwh, trip.kwh_100km) == (80.0, None, None, None)


def test_trip_with_unknown_soc_at_departure_is_kept_with_unknown_energy():
    d = TripDetector(46)
    d.feed(snap(0, 1000, soc=None), "home", HOME)
    d.feed(snap(30, 1010, soc=70), "other", None)
    trip = d.feed(snap(45, 1010, soc=70), "other", None)
    assert trip is not None
    assert (trip.soc_start, trip.soc_end, trip.kwh, trip.kwh_100km) == (None, 70.0, None, None)


def test_trip_between_unnamed_places_has_no_place_names():
    d = TripDetector(46)
    d.feed(snap(0, 1000), "other", None)
    d.feed(snap(30, 1010), "other", None)
    trip = d.feed(snap(45, 1010), "unknown", None)
    assert trip is not None
    assert (trip.from_kind, trip.from_name, trip.to_kind, trip.to_name) == ("other", None, "unknown", None)


def test_soc_gained_on_the_way_never_gives_negative_energy():
    d = TripDetector(46)
    d.feed(snap(0, 1000, soc=50), "home", HOME)
    d.feed(snap(30, 1010, soc=60), "other", None)  # charged somewhere in between
    trip = d.feed(snap(45, 1010, soc=60), "other", None)
    assert trip is not None and (trip.kwh, trip.kwh_100km) == (0.0, 0.0)
