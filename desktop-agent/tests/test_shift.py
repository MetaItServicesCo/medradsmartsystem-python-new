"""The work-day boundary.

A report is filed under the date on the employee's OWN laptop. `work_day` takes a
local-time moment and applies the cutoff, so the boundary follows each machine's
local clock: a daytime shift lands on its own calendar date, and only pre-cutoff
early-morning work rolls back to the previous day.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

from medrad_agent.storage import local_shift_day, work_day

CUTOFF = 4  # 4am
KHI = timezone(timedelta(hours=5))  # a UTC+5 laptop (e.g. Pakistan)
PST = timezone(timedelta(hours=-8))  # a UTC-8 laptop


def test_evening_is_the_same_local_day():
    # 9:27pm on the laptop is still that laptop's calendar date.
    assert work_day(datetime(2026, 8, 13, 21, 27, tzinfo=KHI), CUTOFF) == date(2026, 8, 13)


def test_a_daytime_shift_lands_on_one_date():
    for hour in (6, 10, 16):  # a 6am-4pm local shift
        assert work_day(datetime(2026, 8, 14, hour, 0, tzinfo=KHI), CUTOFF) == date(2026, 8, 14)


def test_the_cutoff_rolls_early_morning_back():
    assert work_day(datetime(2026, 8, 13, 3, 59, tzinfo=KHI), CUTOFF) == date(2026, 8, 12)
    assert work_day(datetime(2026, 8, 13, 4, 0, tzinfo=KHI), CUTOFF) == date(2026, 8, 13)


def test_boundary_follows_each_laptop_not_a_fixed_zone():
    # The SAME instant is a different work day on two laptops in different zones —
    # each files under its own local date. That is the whole point of this choice.
    instant = datetime(2026, 8, 13, 6, 0, tzinfo=UTC)
    assert work_day(instant.astimezone(KHI), CUTOFF) == date(2026, 8, 13)  # 11:00 local
    assert work_day(instant.astimezone(PST), CUTOFF) == date(2026, 8, 12)  # 22:00 previous day


def test_local_shift_day_uses_the_os_clock():
    # Smoke: reads the machine's own local time, so it just returns a date.
    assert isinstance(local_shift_day(CUTOFF), date)
