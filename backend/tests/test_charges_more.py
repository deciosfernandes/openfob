"""ChargeDetector: what each event carries, and the edges of starting and ending a session."""

import dataclasses
from datetime import UTC, datetime, timedelta

from psacc.history.charges import ChargeDetector, ChargeSample, ChargeSession
from psacc.places import Place
from tests.fakes import default_snapshot

T0 = datetime(2026, 11, 12, 1, 0, tzinfo=UTC)
HOME = Place(id=1, name="Casa", kind="home", lat=1.0, lon=1.0)


def at(minutes):
    return T0 + timedelta(minutes=minutes)


def snap(minutes, soc, charging=True, plugged=True, rate=30, **kw):
    t = at(minutes)
    base = dict(at=t, energy_at=t, soc=soc, charging=charging, plugged=plugged, charge_rate_kmh=rate)
    return dataclasses.replace(default_snapshot(), **{**base, **kw})


def charging_detector(soc=50.0) -> ChargeDetector:
    """A detector with a session it saw start at minute 10."""
    d = ChargeDetector()
    d.feed(snap(0, soc, charging=False), "home", HOME)
    d.feed(snap(10, soc), "home", HOME)
    return d


def test_start_event_describes_the_session_and_comes_with_its_first_sample():
    d = ChargeDetector()
    d.feed(snap(0, 50, charging=False), "home", HOME)
    start, first = d.feed(snap(10, 51, rate=28), "home", HOME)
    assert start.kind == "start" and start.sample is None
    assert start.session == ChargeSession(
        started_at=at(10), place_kind="home", place_name="Casa", soc_start=51, soc_end=51, partial=False
    )
    assert first.kind == "sample" and first.session is start.session
    assert first.sample == ChargeSample(at=at(10), soc=51, rate_kmh=28)
    assert d.current is start.session


def test_session_started_away_from_any_place_has_no_place_name():
    d = ChargeDetector()
    start, _ = d.feed(snap(0, 50), "other", None)
    assert (start.session.place_kind, start.session.place_name) == ("other", None)


def test_each_charging_read_gives_a_sample_and_moves_the_session_soc():
    d = charging_detector()
    (ev,) = d.feed(snap(20, 55, rate=31), "home", HOME)
    assert ev.kind == "sample" and ev.session is d.current
    assert ev.sample == ChargeSample(at=at(20), soc=55, rate_kmh=31)
    assert d.current.soc_end == 55


def test_first_stop_read_gives_a_closing_sample_and_keeps_the_session_open():
    d = charging_detector()
    (ev,) = d.feed(snap(20, 56, charging=False, rate=0), "home", HOME)
    assert ev.kind == "sample" and ev.session is d.current
    assert ev.sample == ChargeSample(at=at(20), soc=56, rate_kmh=0)
    assert d.current is not None and d.current.ended_at is None
    assert d.current.soc_end == 56


def test_second_stop_read_ends_the_session_at_that_read():
    d = charging_detector()
    session = d.current
    d.feed(snap(20, 56, charging=False), "home", HOME)
    sample, end = d.feed(snap(30, 57, charging=False), "home", HOME)
    assert (sample.kind, end.kind) == ("sample", "end")
    assert end.session is session
    assert (session.ended_at, session.soc_end) == (at(30), 57)
    assert d.current is None


def test_unplug_ends_the_session_with_a_closing_sample_and_the_soc_of_that_read():
    d = charging_detector()
    session = d.current
    d.feed(snap(20, 60), "home", HOME)
    sample, end = d.feed(snap(30, 62, charging=False, plugged=False, rate=0), "home", HOME)
    assert sample.kind == "sample" and sample.session is session
    assert sample.sample == ChargeSample(at=at(30), soc=62, rate_kmh=0)
    assert end.kind == "end" and end.session is session
    assert (session.ended_at, session.soc_end) == (at(30), 62)


def test_unplug_with_unknown_soc_keeps_the_last_soc_seen_and_adds_no_sample():
    d = charging_detector()
    session = d.current
    d.feed(snap(20, 60), "home", HOME)
    (end,) = d.feed(snap(30, None, charging=None, plugged=False), "home", HOME)
    assert end.kind == "end"
    assert (session.ended_at, session.soc_end) == (at(30), 60)


def test_unplug_seen_only_in_the_status_time_ends_the_session_at_the_status_time_with_its_soc():
    d = charging_detector()
    session = d.current
    d.feed(snap(20, 60), "home", HOME)
    # the electric block is still the one of minute 20, but the status is newer and says unplugged
    stale = snap(40, 61, charging=False, plugged=False, energy_at=at(20))
    (end,) = d.feed(stale, "home", HOME)
    assert end.kind == "end" and end.session is session
    assert (session.ended_at, session.soc_end) == (at(40), 61)


def test_soc_rise_of_exactly_one_percent_while_plugged_starts_a_session_from_the_previous_read():
    d = ChargeDetector()
    assert d.feed(snap(0, 50, charging=None, rate=12), "home", HOME) == []
    start, before, now = d.feed(snap(30, 51, charging=None, rate=25), "home", HOME)
    assert start.kind == "start"
    assert start.session == ChargeSession(
        started_at=at(0), place_kind="home", place_name="Casa", soc_start=50, soc_end=51, partial=False
    )
    assert before.kind == "sample" and before.session is start.session
    assert before.sample == ChargeSample(at=at(0), soc=50, rate_kmh=12)
    assert now.kind == "sample" and now.session is start.session
    assert now.sample == ChargeSample(at=at(30), soc=51, rate_kmh=25)


def test_soc_rise_below_one_percent_or_a_drop_does_not_start_a_session():
    d = ChargeDetector()
    d.feed(snap(0, 50, charging=None), "home", HOME)
    assert d.feed(snap(30, 50.9, charging=None), "home", HOME) == []
    assert d.feed(snap(60, 40, charging=None), "home", HOME) == []
    assert d.current is None


def test_session_resumed_after_a_restart_continues_instead_of_starting_again():
    resumed = ChargeSession(started_at=at(-60), place_kind="home", place_name="Casa", soc_start=30, soc_end=45)
    d = ChargeDetector(open_session=resumed)
    assert d.current is resumed
    (ev,) = d.feed(snap(0, 50), "home", HOME)
    assert ev.kind == "sample" and ev.session is resumed
    assert resumed.soc_end == 50


def test_session_resumed_after_a_restart_still_needs_two_stop_reads_to_end():
    resumed = ChargeSession(started_at=at(-60), place_kind="home", place_name="Casa", soc_start=30, soc_end=45)
    d = ChargeDetector(open_session=resumed)
    assert [e.kind for e in d.feed(snap(0, 50, charging=False), "home", HOME)] == ["sample"]
    assert d.current is resumed
    assert [e.kind for e in d.feed(snap(10, 50, charging=False), "home", HOME)] == ["sample", "end"]
