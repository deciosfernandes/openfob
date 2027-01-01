"""Tariff schedule edges: slot and window boundaries, short windows, planning horizon, time zones."""

from datetime import UTC, datetime, timedelta, tzinfo

import pytest

from psacc.settings import TZ
from psacc.tariff.model import Season, Slot, Tariff
from psacc.tariff.presets import EDA_TRI_SEMANAL
from psacc.tariff.schedule import Event, desired_mode, next_vazio_start, period_at, planned_events, vazio_windows


def local(d, h=0, mi=0):  # November 2026 (winter, UTC-1); the 12th is a Thursday
    return datetime(2026, 11, d, h, mi, tzinfo=TZ)


def daily(*slots) -> Tariff:
    """The same slots every day of the year."""
    day = [Slot(start=a, end=b, period=p) for a, b, p in slots]
    season = Season(name="S", months=list(range(1, 13)), days={"weekday": day, "saturday": day, "sunday": day})
    return Tariff(name="t", seasons=[season])


# vazio 22:00-24:00 only: one two-hour window per day, ending at midnight
EVENING = daily((0, 1320, "cheias"), (1320, 1440, "vazio"))
# a 30-minute window at 02:00 and the two-hour one at 22:00
SHORT_AND_LONG = daily((0, 120, "cheias"), (120, 150, "vazio"), (150, 1320, "cheias"), (1320, 1440, "vazio"))


def test_period_changes_exactly_at_the_slot_boundary():
    assert period_at(EDA_TRI_SEMANAL, local(12, 6, 59)) == "vazio"
    assert period_at(EDA_TRI_SEMANAL, local(12, 7, 0)) == "cheias"
    assert period_at(EDA_TRI_SEMANAL, local(12, 18, 29)) == "cheias"
    assert period_at(EDA_TRI_SEMANAL, local(12, 18, 30)) == "ponta"
    assert period_at(EDA_TRI_SEMANAL, local(12, 21, 29)) == "ponta"
    assert period_at(EDA_TRI_SEMANAL, local(12, 21, 30)) == "cheias"
    assert period_at(EDA_TRI_SEMANAL, local(12, 23, 59)) == "cheias"


def test_period_of_a_utc_instant_is_read_on_the_azores_clock():
    # 07:30 UTC is 06:30 in the Azores in winter: still vazio, although 07:30 would be cheias
    assert period_at(EDA_TRI_SEMANAL, datetime(2026, 11, 12, 7, 30, tzinfo=UTC)) == "vazio"
    # Saturday 00:30 UTC is still Friday 23:30 in the Azores: cheias, not Saturday's vazio
    assert period_at(EDA_TRI_SEMANAL, datetime(2026, 11, 14, 0, 30, tzinfo=UTC)) == "cheias"


class _NoOffset(tzinfo):
    """A tzinfo that knows no offset: such a datetime is as ambiguous as a naive one."""

    def utcoffset(self, dt):
        return None

    def dst(self, dt):
        return None

    def tzname(self, dt):
        return None


@pytest.mark.parametrize("when", [datetime(2026, 11, 12, 1, 0), datetime(2026, 11, 12, 1, 0, tzinfo=_NoOffset())])
def test_datetime_without_a_utc_offset_is_rejected(when):
    with pytest.raises(ValueError, match="^datetime must be timezone-aware$"):
        period_at(EDA_TRI_SEMANAL, when)
    with pytest.raises(ValueError, match="^datetime must be timezone-aware$"):
        desired_mode(EDA_TRI_SEMANAL, 10, when)


def test_window_that_runs_to_midnight_ends_at_0000_of_the_next_day():
    windows = vazio_windows(EVENING, local(12, 23), local(12, 23))
    assert windows == [(local(12, 22), local(13, 0))]


def test_windows_are_returned_in_azores_time():
    at = datetime(2026, 11, 12, 23, 30, tzinfo=UTC)  # 22:30 in the Azores
    ((start, end),) = vazio_windows(EVENING, at, at)
    assert start.tzinfo is TZ and end.tzinfo is TZ
    assert (start.hour, end.hour) == (22, 0)


def test_window_starting_exactly_at_the_end_of_the_range_is_included():
    assert vazio_windows(EVENING, local(12, 21), local(12, 22)) == [(local(12, 22), local(13, 0))]


def test_window_ending_exactly_at_the_start_of_the_range_is_left_out():
    assert vazio_windows(EVENING, local(13, 0), local(13, 1)) == []


def test_mode_is_charge_from_window_start_plus_offset_until_window_end_minus_offset():
    assert desired_mode(EVENING, 10, local(12, 22, 9)) == "defer"
    assert desired_mode(EVENING, 10, local(12, 22, 10)) == "charge"
    assert desired_mode(EVENING, 10, local(12, 23, 49)) == "charge"
    assert desired_mode(EVENING, 10, local(12, 23, 50)) == "defer"


def test_without_offset_the_mode_is_charge_at_the_very_start_of_the_window_and_defer_at_its_end():
    assert desired_mode(EVENING, 0, local(12, 21, 59)) == "defer"
    assert desired_mode(EVENING, 0, local(12, 22, 0)) == "charge"
    assert desired_mode(EVENING, 0, local(13, 0, 0)) == "defer"


def test_window_no_longer_than_twice_the_offset_is_not_planned_and_later_windows_still_are():
    # offset 15: the 30-minute window would start and stop at the same instant
    assert planned_events(SHORT_AND_LONG, 15, local(12), days=1) == [
        Event(local(12, 22, 15), "charge"),
        Event(local(12, 23, 45), "defer"),
    ]


def test_window_longer_than_twice_the_offset_is_planned():
    # offset 45: 120 minutes leave 30 to charge (the 30-minute window leaves nothing)
    assert planned_events(SHORT_AND_LONG, 45, local(12), days=1) == [
        Event(local(12, 22, 45), "charge"),
        Event(local(12, 23, 15), "defer"),
    ]


def test_event_at_the_very_instant_asked_for_is_still_listed():
    events = planned_events(EVENING, 15, local(12, 22, 15), days=1)
    assert events[0] == Event(local(12, 22, 15), "charge")
    assert planned_events(EVENING, 15, local(12, 22, 16), days=1)[0] == Event(local(12, 23, 45), "defer")


def test_events_are_planned_seven_days_ahead_by_default():
    events = planned_events(EVENING, 15, local(12))
    assert events == planned_events(EVENING, 15, local(12), days=7)
    assert [e.at for e in events if e.action == "charge"] == [local(12 + n, 22, 15) for n in range(7)]


def test_events_come_in_azores_time_sorted_by_instant():
    events = planned_events(EDA_TRI_SEMANAL, 10, datetime(2026, 11, 12, 12, 0, tzinfo=UTC), days=3)
    assert all(e.at.tzinfo is TZ for e in events)
    assert [e.at for e in events] == sorted(e.at for e in events)
    assert events[0] == Event(local(13, 0, 10), "charge")  # Thursday's cheias run to midnight
    assert events[1] == Event(local(13, 6, 50), "defer")


def test_next_vazio_start_is_strictly_after_the_instant_asked_for():
    assert next_vazio_start(EVENING, 15, local(12, 22, 14)) == local(12, 22, 15)
    assert next_vazio_start(EVENING, 15, local(12, 22, 15)) == local(13, 22, 15)
    assert next_vazio_start(EVENING, 15, local(12, 22, 15)).tzinfo is TZ


def test_next_vazio_start_fails_when_no_window_is_long_enough_for_the_offset():
    only_short = daily((0, 120, "cheias"), (120, 150, "vazio"), (150, 1440, "cheias"))
    with pytest.raises(ValueError, match="^no usable vazio window in the next days$"):
        next_vazio_start(only_short, 15, local(12))
    assert next_vazio_start(only_short, 14, local(12)) == local(12, 2, 14)


def test_saturday_night_to_monday_morning_is_one_window():
    # Sat 23:00-24:00, all of Sunday and Mon 00:00-07:00 are vazio: merged with the true bounds
    assert vazio_windows(EDA_TRI_SEMANAL, local(15, 12), local(15, 12)) == [(local(14, 23), local(16, 7))]
    # the next start after it is Tuesday 00:00 (Monday 21:30-24:00 is cheias)
    assert next_vazio_start(EDA_TRI_SEMANAL, 10, local(14, 23, 10)) == local(17, 0, 10)


def test_tariff_that_is_always_vazio_is_one_endless_window_and_always_charges():
    always = daily((0, 1440, "vazio"))
    assert desired_mode(always, 10, local(12, 12)) == "charge"
    ((start, end),) = vazio_windows(always, local(12, 12), local(12, 13))
    assert start < local(12, 12) - timedelta(days=7) and end > local(12, 13) + timedelta(days=7)
