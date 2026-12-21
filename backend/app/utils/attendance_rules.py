"""The one place that decides what a day of attendance was worth.

There used to be two. The timesheet generator classified days one way and
wrote the wage from it; the attendance screens classified the same days
another way and showed that to HR. They disagreed about hardcoded thresholds,
about gross versus net hours, about which timezone a day belongs to, and --
worst -- about whether somebody who checked in and never checked out had been
absent. One of those answers was on a payslip and the other was on a screen,
and nothing reconciled them.

So the rules live here, as pure functions over plain data, and both the
generator and the API that feeds the screens call them. No database, no
request, nothing to mock: give it events and a policy and it tells you what
the day was.

The verdicts are the DayStatus enum, decided in this order:

    holiday      a company holiday
    on_leave     approved leave covers the day
    absent       a working day, after enrolment, with nothing recorded
    full_day     net hours reached the policy's working day
    early_leave  more than half a day but short of a full one
    half_day     half a day or less

Nobody the system recorded on site is ever called absent. Absence means we
hold nothing at all for a day we could have held something.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Iterable, Optional, Sequence

try:                                    # pragma: no cover - import shim
    from zoneinfo import ZoneInfo
except ImportError:                     # pragma: no cover
    ZoneInfo = None                     # type: ignore[assignment]


# ── Policy ───────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class PolicyRules:
    """An attendance policy, normalised and safe to compute with."""

    id: Optional[int]
    name: str
    work_hours_per_day: float
    shift_start: Optional[str]          # "HH:MM" local to `timezone`
    shift_end: Optional[str]
    timezone: str
    late_grace_minutes: int
    early_departure_grace_minutes: int
    late_strike_action: str             # none | half_day | full_day
    consecutive_late_limit: int
    # Unpaid break in a shift, taken off when no break was recorded or answered.
    break_minutes: int = 0
    # Overtime pay per hour, in overtime_currency; None records overtime without paying it.
    overtime_rate: Optional[float] = None
    overtime_currency: str = "USD"
    # Every hour on a weekend or holiday is overtime, not only those past a full day.
    off_day_overtime: bool = False


FALLBACK_POLICY = PolicyRules(
    id=None,
    name="Default (no policy configured)",
    work_hours_per_day=8.0,
    shift_start=None,
    shift_end=None,
    timezone="UTC",
    late_grace_minutes=15,
    early_departure_grace_minutes=15,
    late_strike_action="none",
    consecutive_late_limit=3,
)

DEFAULT_EVENT_TIMEZONE = "Asia/Karachi"


def _positive(value: Any, fallback: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    return number if number >= 0 else fallback


def _clock(value: Any) -> Optional[str]:
    text = str(value or "").strip()
    if len(text) != 5 or text[2] != ":":
        return None
    try:
        hours, minutes = int(text[:2]), int(text[3:])
    except ValueError:
        return None
    return text if 0 <= hours <= 23 and 0 <= minutes <= 59 else None


def policy_rules_from(policy: Any) -> PolicyRules:
    """Normalise a policy row. Nonsense values fall back rather than spread.

    A zero-hour working day is the one that matters: left alone it would make
    every single attended day a full day, and every absence unremarkable.
    """
    if policy is None:
        return FALLBACK_POLICY

    hours = _positive(getattr(policy, "work_hours_per_day", None),
                      FALLBACK_POLICY.work_hours_per_day)
    action = str(getattr(policy, "late_strike_action", "") or "none")
    return PolicyRules(
        id=getattr(policy, "id", None),
        name=str(getattr(policy, "name", None) or FALLBACK_POLICY.name),
        work_hours_per_day=hours or FALLBACK_POLICY.work_hours_per_day,
        shift_start=_clock(getattr(policy, "shift_start_time", None)),
        shift_end=_clock(getattr(policy, "shift_end_time", None)),
        timezone=str(getattr(policy, "timezone", None) or "UTC"),
        late_grace_minutes=int(_positive(
            getattr(policy, "late_arrival_grace_minutes", None),
            FALLBACK_POLICY.late_grace_minutes)),
        early_departure_grace_minutes=int(_positive(
            getattr(policy, "early_departure_grace_minutes", None),
            FALLBACK_POLICY.early_departure_grace_minutes)),
        late_strike_action=action if action in {"none", "half_day", "full_day"} else "none",
        consecutive_late_limit=max(1, int(_positive(
            getattr(policy, "consecutive_late_limit", None),
            FALLBACK_POLICY.consecutive_late_limit))),
        break_minutes=min(240, int(_positive(getattr(policy, "break_minutes", None), 0))),
        overtime_rate=_overtime_rate(getattr(policy, "overtime_rate_per_hour", None)),
        overtime_currency=str(getattr(policy, "overtime_currency", None) or "USD"),
        off_day_overtime=bool(getattr(policy, "off_day_overtime", False)),
    )


def _overtime_rate(value: Any) -> Optional[float]:
    rate = _positive(value, 0.0) if value is not None else 0.0
    return rate if rate > 0 else None


def resolve_policy(
    policies: Sequence[Any],
    assignment_policy_id: Optional[int],
    role: Optional[str],
) -> PolicyRules:
    """Most specific policy first: assignment, then role, then the default.

    Inactive policies are never used, so switching one off takes effect
    without having to unpick every assignment pointing at it.
    """
    active = [p for p in policies if getattr(p, "is_active", True)]

    if assignment_policy_id is not None:
        for policy in active:
            if getattr(policy, "id", None) == assignment_policy_id:
                return policy_rules_from(policy)

    if role:
        for policy in active:
            if role in (getattr(policy, "applicable_roles", None) or []):
                return policy_rules_from(policy)

    for policy in active:
        if getattr(policy, "is_default", False):
            return policy_rules_from(policy)

    return FALLBACK_POLICY


# ── Reading events ───────────────────────────────────────────────────────────

CHECK_IN = "check_in"
CHECK_OUT = "check_out"
BREAK_START = "break_start"
BREAK_END = "break_end"


def event_type_of(event: Any) -> str:
    value = getattr(event, "event_type", None)
    return str(getattr(value, "value", value) or "")


def event_timezone_of(event: Any, fallback: str = DEFAULT_EVENT_TIMEZONE) -> str:
    return str(getattr(event, "timezone", None) or fallback)


def to_local(moment: datetime, timezone_name: str) -> datetime:
    """Read a stored naive-UTC timestamp in a given zone.

    An unknown zone falls back to UTC rather than raising: a mistyped label on
    one device must not take out a whole month's payroll run.
    """
    if moment is None:
        return moment
    if ZoneInfo is None:                                # pragma: no cover
        return moment
    try:
        zone = ZoneInfo(timezone_name)
    except Exception:
        try:
            zone = ZoneInfo("UTC")
        except Exception:                               # pragma: no cover
            return moment
    aware = moment if moment.tzinfo else moment.replace(tzinfo=ZoneInfo("UTC"))
    return aware.astimezone(zone)


def known_timezone(name: Optional[str]) -> Optional[str]:
    """The zone name if it is a real IANA zone, else None."""
    cleaned = (name or "").strip()
    if not cleaned or ZoneInfo is None:
        return None
    try:
        ZoneInfo(cleaned)
    except Exception:
        return None
    return cleaned


def utc_from_local(local: datetime, timezone_name: str) -> datetime:
    """A wall-clock time where the employee was, as the naive UTC we store."""
    zone = ZoneInfo(timezone_name)
    aware = local.replace(tzinfo=zone) if local.tzinfo is None else local
    return aware.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


#: Real zones run up to about three hours from sun time (western China, Spain).
ZONE_LOCATION_TOLERANCE_HOURS = 3.5


def zone_disagrees_with_location(timezone_name: Optional[str], longitude: Optional[float],
                                 at: datetime) -> bool:
    """True when a device's zone cannot be where its location says it was.

    Sun time at a longitude is longitude / 15 hours from UTC. A phone whose
    clock is set to Karachi (+5) while it stands in Texas (about -6.5) is out
    by eleven hours, and its scan is filed on the wrong day. Without a
    location, or with a zone we cannot read, nothing is claimed.
    """
    zone = known_timezone(timezone_name)
    if zone is None or longitude is None:
        return False
    aware = at if at.tzinfo else at.replace(tzinfo=ZoneInfo("UTC"))
    offset = aware.astimezone(ZoneInfo(zone)).utcoffset().total_seconds() / 3600.0
    gap = abs(offset - longitude / 15.0) % 24
    return min(gap, 24 - gap) > ZONE_LOCATION_TOLERANCE_HOURS


def local_date_of(event: Any, fallback_timezone: str = DEFAULT_EVENT_TIMEZONE) -> Optional[date]:
    """The calendar day an event belongs to, where the employee was standing.

    Not the UTC day. Karachi is UTC+5, so bucketing by the stored instant puts
    anything before 05:00 local on the previous day -- squarely inside a
    6PM-3AM shift.
    """
    moment = getattr(event, "event_time", None)
    if not isinstance(moment, datetime):
        return None
    return to_local(moment, event_timezone_of(event, fallback_timezone)).date()


def group_by_local_date(
    events: Iterable[Any],
    fallback_timezone: str = DEFAULT_EVENT_TIMEZONE,
) -> dict[date, list[Any]]:
    grouped: dict[date, list[Any]] = {}
    for event in events:
        day = local_date_of(event, fallback_timezone)
        if day is None:
            continue
        grouped.setdefault(day, []).append(event)
    for bucket in grouped.values():
        bucket.sort(key=lambda e: getattr(e, "event_time", None) or datetime.min)
    return grouped


def break_seconds(day_events: Sequence[Any]) -> float:
    """Each break_start paired with the break_end that follows it.

    An unclosed break contributes nothing. Taking the span from the first
    start to the last end -- which is what the generator used to do -- turns
    two ten-minute breaks either side of lunch into a four-hour one.
    """
    total = 0.0
    opened_at: Optional[datetime] = None
    for event in day_events:
        moment = getattr(event, "event_time", None)
        if not isinstance(moment, datetime):
            continue
        kind = event_type_of(event)
        if kind == BREAK_START and opened_at is None:
            opened_at = moment
        elif kind == BREAK_END and opened_at is not None:
            total += max(0.0, (moment - opened_at).total_seconds())
            opened_at = None
    return total


def day_break_seconds(day_events: Sequence[Any], check_outs: Sequence[Any],
                      policy_break_minutes: int) -> tuple[float, bool]:
    """The break to take off a day's hours, and whether it is the policy's.

    Breaks marked with Start/End break count as they are. Otherwise the break
    each check-out says was taken (0 when there was none, so all the hours
    count). With neither, the policy's break is assumed.
    """
    recorded = break_seconds(day_events)
    answered = [o.break_minutes for o in check_outs if getattr(o, "break_minutes", None) is not None]
    if recorded or answered:
        return recorded + sum(answered) * 60.0, False
    return policy_break_minutes * 60.0, policy_break_minutes > 0


# ── The verdict ──────────────────────────────────────────────────────────────

FULL_DAY = "full_day"
HALF_DAY = "half_day"
EARLY_LEAVE = "early_leave"
ABSENT = "absent"
ON_LEAVE = "on_leave"
HOLIDAY = "holiday"

#: Statuses that mean the employee was at work in some measure.
ATTENDED_STATUSES = frozenset({FULL_DAY, EARLY_LEAVE, HALF_DAY})

#: A shift is assumed to fit inside this; past it, a check-out is another day's.
MAX_SHIFT = timedelta(hours=16)

NO_CHECK_OUT_NOTE = "No check-out recorded; hours could not be verified"
# Work on a day off counts its hours, and is paid once HR approves it.
WEEKEND = "weekend"
HOLIDAY_WORK = "holiday"
OFF_DAY_NOTES = {
    WEEKEND: "Worked on a weekend; HR approves before it is paid",
    HOLIDAY_WORK: "Worked on a holiday; HR approves before it is paid",
}


@dataclass(frozen=True)
class DayVerdict:
    day: date
    status: str
    hours_worked: float
    is_late: bool
    late_minutes: float
    is_early_departure: bool
    early_departure_minutes: float
    late_strike: bool
    open_shift: bool
    check_in_local: Optional[str]
    check_out_local: Optional[str]
    check_out_next_day: bool
    event_count: int
    needs_review: bool
    note: Optional[str]
    # "weekend" or "holiday" when this is work on a day off, held for HR approval.
    off_day: Optional[str] = None
    # The zone check_in_local is in; check_out_timezone only when the check-out
    # was made in another zone (its time is shown in that zone).
    timezone: Optional[str] = None
    check_out_timezone: Optional[str] = None
    event_ids: tuple[int, ...] = ()

    @property
    def attended(self) -> bool:
        return self.status in ATTENDED_STATUSES


def _hhmm(moment: Optional[datetime], timezone_name: str) -> Optional[str]:
    if not isinstance(moment, datetime):
        return None
    return to_local(moment, timezone_name).strftime("%H:%M")


def _minutes_past_midnight(clock: Optional[str]) -> Optional[int]:
    if not clock:
        return None
    return int(clock[:2]) * 60 + int(clock[3:])


def _shifts_by_day(events: Iterable[Any], fallback_timezone: str) -> tuple[dict[date, list[dict]], dict[date, list[Any]]]:
    """Pair scans into shifts, on their instants rather than their calendar day.

    Every check-out and break belongs to the most recent check-in within
    MAX_SHIFT; the last check-out before the next check-in closes the shift. A
    shift belongs to the day it started, where it started. A night worker's
    morning check-out therefore closes last night's shift, and is never paired
    with the evening check-in that follows it on the same date.

    Returns (shifts by day, loose scans by day): a loose scan had no check-in
    to belong to -- a check-out with nothing open, say.
    """
    timed = sorted((e for e in events if isinstance(getattr(e, "event_time", None), datetime)),
                   key=lambda e: e.event_time)
    shifts: dict[date, list[dict]] = {}
    loose: dict[date, list[Any]] = {}
    current: Optional[dict] = None
    for event in timed:
        kind = event_type_of(event)
        if kind == CHECK_IN:
            current = {"in": event, "out": None, "events": [event]}
            shifts.setdefault(local_date_of(event, fallback_timezone), []).append(current)
            continue
        if current is not None and event.event_time - current["in"].event_time <= MAX_SHIFT:
            current["events"].append(event)
            if kind == CHECK_OUT:
                current["out"] = event
            continue
        loose.setdefault(local_date_of(event, fallback_timezone), []).append(event)
    return shifts, loose


def classify_range(
    days: Sequence[date],
    events: Iterable[Any],
    policy: PolicyRules,
    *,
    holidays: Optional[set[date]] = None,
    leave_days: Optional[set[date]] = None,
    today: Optional[date] = None,
    enrolled_from: Optional[date] = None,
    weekend_weekdays: frozenset[int] = frozenset({5, 6}),
    now: Optional[datetime] = None,
    calendar: bool = False,
) -> list[DayVerdict]:
    """Classify every day in `days` for one employee.

    `days` should already exclude nothing: weekends come back as None so the
    caller can decide whether to store them. Days the employee could not have
    been recorded on -- before `enrolled_from`, or still in progress -- come
    back as None too, because a verdict we cannot justify is worse than no row.

    `calendar` is for screens, never payroll: it also returns the holidays and
    approved leave that are known on days nothing can be recorded for - still
    to come, before enrolment, or a holiday on a weekend.

    Returns one entry per day that has a verdict; days with no verdict are
    omitted, and the caller can tell which by date.
    """
    holidays = holidays or set()
    leave_days = leave_days or set()
    today = today or date.today()

    fallback_zone = policy.timezone or DEFAULT_EVENT_TIMEZONE
    shifts_on, loose_on = _shifts_by_day(events, fallback_zone)
    ordered = sorted(days)
    # Stored instants are naive UTC.
    now = now or datetime.utcnow()

    full_day_seconds = policy.work_hours_per_day * 3600.0
    early_grace_seconds = policy.early_departure_grace_minutes * 60.0
    shift_start_minutes = _minutes_past_midnight(policy.shift_start)

    verdicts: list[DayVerdict] = []
    late_run = 0

    for day in ordered:
        weekend = day.weekday() in weekend_weekdays
        if day > today or (enrolled_from and day < enrolled_from):
            if calendar and day in holidays:
                verdicts.append(_plain(day, HOLIDAY, []))
            elif calendar and day in leave_days and not weekend:
                verdicts.append(_plain(day, ON_LEAVE, []))
            continue

        day_shifts = shifts_on.get(day, [])
        loose = loose_on.get(day, [])
        day_events = sorted([e for s in day_shifts for e in s["events"]] + loose, key=lambda e: e.event_time)
        # First check-in to last check-out of the shifts started today. A
        # check-out with no check-in stands for the day only when nothing
        # started on it.
        check_in = day_shifts[0]["in"] if day_shifts else None
        closed = [s["out"] for s in day_shifts if s["out"] is not None]
        if day_shifts:
            check_out = closed[-1] if closed else None
        else:
            check_out = next((e for e in reversed(loose) if event_type_of(e) == CHECK_OUT), None)
        attended = check_in is not None or check_out is not None

        # A weekend or holiday is a day off, unless someone worked it: then it
        # counts its hours like any day, held for HR to approve before pay.
        off_day: Optional[str] = None
        if weekend:
            if not attended:
                if calendar and day in holidays:
                    verdicts.append(_plain(day, HOLIDAY, day_events))
                continue
            off_day = WEEKEND
        if day in holidays:
            if not attended:
                verdicts.append(_plain(day, HOLIDAY, day_events))
                continue
            off_day = HOLIDAY_WORK
        if day in leave_days:
            verdicts.append(_plain(day, ON_LEAVE, day_events))
            continue

        if not attended:
            # Still inside the day: nothing has been recorded yet, which is
            # not the same as not turning up.
            if day == today:
                continue
            verdicts.append(_plain(day, ABSENT, day_events))
            late_run = 0
            continue

        # A shift that is open while the day is still running is simply in
        # progress, and gets no verdict until it closes.
        if check_out is None and (day >= today or now - day_shifts[-1]["in"].event_time < MAX_SHIFT):
            continue

        zone = event_timezone_of(check_in or check_out, fallback_zone)
        out_zone = event_timezone_of(check_out, fallback_zone) if check_out is not None else zone
        check_in_local = _hhmm(getattr(check_in, "event_time", None), zone)
        check_out_local = _hhmm(getattr(check_out, "event_time", None), out_zone)
        check_out_next_day = check_in is not None and check_out is not None \
            and to_local(check_out.event_time, out_zone).date() > day

        note: Optional[str] = None
        open_shift = check_out is None

        if open_shift:
            # Past day, never closed. We know they came and nothing more, so
            # the day is recorded conservatively and flagged for HR rather
            # than guessed at in either direction.
            hours_worked = 0.0
            status = HALF_DAY
            note = NO_CHECK_OUT_NOTE
        else:
            gross = (check_out.event_time - check_in.event_time).total_seconds() \
                if check_in is not None else 0.0
            brk, assumed = day_break_seconds(day_events, closed, policy.break_minutes) \
                if check_in is not None else (0.0, False)
            worked = max(0.0, gross - brk)
            hours_worked = round(worked / 3600.0, 2)
            if assumed:
                note = "No break recorded; the policy's {}-minute break was taken off".format(policy.break_minutes)
            if check_in is None:
                # Checked out with no check-in: they were here, but the hours
                # cannot be trusted.
                status = HALF_DAY
                hours_worked = 0.0
                note = "No check-in recorded; hours could not be verified"
            elif worked + early_grace_seconds >= full_day_seconds:
                status = FULL_DAY
            elif worked > full_day_seconds / 2:
                status = EARLY_LEAVE
            else:
                status = HALF_DAY

        is_late, late_minutes = _lateness(check_in_local, shift_start_minutes,
                                          policy.late_grace_minutes)
        is_early, early_minutes = _early_departure(check_out, policy)
        if off_day:
            # No shift on a day off: nobody is late or early, and the late run
            # carries on untouched to the next working day.
            is_late, late_minutes, is_early, early_minutes = False, 0.0, False, 0.0
            note = "; ".join(n for n in (note, OFF_DAY_NOTES[off_day]) if n)

        late_strike = False
        if off_day:
            pass
        elif is_late:
            late_run += 1
            if late_run >= policy.consecutive_late_limit and policy.late_strike_action != "none":
                late_strike = True
                late_run = 0
        else:
            late_run = 0

        if late_strike:
            status = ABSENT if policy.late_strike_action == "full_day" else HALF_DAY
            note = (
                "Policy '{}': {} consecutive late arrivals reached the limit of {}"
                .format(policy.name, policy.consecutive_late_limit, policy.consecutive_late_limit)
            )

        verdicts.append(DayVerdict(
            day=day,
            status=status,
            hours_worked=hours_worked,
            is_late=is_late,
            late_minutes=late_minutes,
            is_early_departure=is_early,
            early_departure_minutes=early_minutes,
            late_strike=late_strike,
            open_shift=open_shift,
            check_in_local=check_in_local,
            check_out_local=check_out_local,
            check_out_next_day=check_out_next_day,
            event_count=len(day_events),
            needs_review=any(
                str(getattr(getattr(e, "verification_status", None), "value",
                            getattr(e, "verification_status", ""))) == "needs_review"
                for e in day_events
            ),
            note=note,
            off_day=off_day,
            timezone=zone,
            check_out_timezone=out_zone if out_zone != zone else None,
            event_ids=tuple(getattr(e, "id", None) for e in day_events),
        ))

    return verdicts


def _plain(day: date, status: str, day_events: Sequence[Any]) -> DayVerdict:
    return DayVerdict(
        day=day, status=status, hours_worked=0.0,
        is_late=False, late_minutes=0.0,
        is_early_departure=False, early_departure_minutes=0.0,
        late_strike=False, open_shift=False,
        check_in_local=None, check_out_local=None, check_out_next_day=False,
        event_count=len(day_events), needs_review=False, note=None,
    )


def _lateness(
    check_in_local: Optional[str],
    shift_start_minutes: Optional[int],
    grace_minutes: int,
) -> tuple[bool, float]:
    """Late only when the shift start is pinned; otherwise unknowable."""
    if check_in_local is None or shift_start_minutes is None:
        return False, 0.0
    arrived = _minutes_past_midnight(check_in_local)
    if arrived is None:
        return False, 0.0
    deadline = shift_start_minutes + grace_minutes
    # An overnight shift starting at 18:00 is not "late" because somebody
    # arrived at 02:00 -- that is the far side of midnight, not 16 hours late.
    if arrived < shift_start_minutes - 720:
        return False, 0.0
    return (True, float(arrived - deadline)) if arrived > deadline else (False, 0.0)


def _early_departure(check_out: Any, policy: PolicyRules) -> tuple[bool, float]:
    if check_out is None or not policy.shift_end:
        return False, 0.0
    moment = getattr(check_out, "event_time", None)
    if not isinstance(moment, datetime):
        return False, 0.0

    zone = event_timezone_of(check_out, policy.timezone or DEFAULT_EVENT_TIMEZONE)
    local_out = to_local(moment, zone)
    end_hours, end_minutes = int(policy.shift_end[:2]), int(policy.shift_end[3:])
    shift_end = local_out.replace(hour=end_hours, minute=end_minutes,
                                  second=0, microsecond=0)

    # An overnight shift ends on the following day.
    if policy.shift_start:
        start_total = int(policy.shift_start[:2]) * 60 + int(policy.shift_start[3:])
        if (end_hours * 60 + end_minutes) < start_total and local_out.hour >= end_hours:
            shift_end += timedelta(days=1)

    deadline = shift_end - timedelta(minutes=policy.early_departure_grace_minutes)
    if local_out < deadline:
        return True, round((shift_end - local_out).total_seconds() / 60.0, 1)
    return False, 0.0


def wage_for(status: str, daily_rate: float) -> float:
    """What a day of each kind earns before policy deductions.

    Half pay for a half day; a day cut short but still past the halfway mark
    keeps full pay and carries the early-departure flag instead, which is the
    behaviour the generator already had.
    """
    if status == FULL_DAY or status == EARLY_LEAVE:
        return daily_rate
    if status == HALF_DAY:
        return daily_rate * 0.5
    return 0.0


#: Less than this past a full day is not overtime: clocking out a few minutes late is not.
OVERTIME_MINIMUM_HOURS = 0.25


def overtime_hours_for(verdict: DayVerdict, policy: PolicyRules) -> float:
    """Hours worked past the policy's full day, or every hour of a weekend or
    holiday when the policy says so. Under 15 minutes is none; above it, all of it.
    """
    worked = float(verdict.hours_worked or 0)
    extra = worked if (verdict.off_day and policy.off_day_overtime) else worked - policy.work_hours_per_day
    extra = round(extra, 2)
    return extra if extra >= OVERTIME_MINIMUM_HOURS else 0.0


def deduction_for(verdict: DayVerdict, policy: PolicyRules, daily_rate: float) -> float:
    if not verdict.late_strike:
        return 0.0
    if policy.late_strike_action == "full_day":
        return daily_rate
    if policy.late_strike_action == "half_day":
        return daily_rate * 0.5
    return 0.0
