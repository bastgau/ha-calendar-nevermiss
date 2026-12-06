"""Planning of the reminder steps of the Calendar NeverMiss integration.

The window of the calendar to read, the steps of each event, the status of an event and the choice of the text. Pure
module: it imports nothing from Home Assistant; the time zone and the current time are arguments.

"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import TYPE_CHECKING, Final

from .const import OUTAGE_LOOKBACK_CAP, EventStatus, KindMode
from .models import AllDayRule, ReminderRule, Step, event_key

if TYPE_CHECKING:
    from collections.abc import Iterable

    from .models import CalendarEventData, NotifierConfig

_START_STEP_IDS: Final = frozenset({"o0", "d0"})
_ONE_MINUTE: Final = timedelta(minutes=1)
_ONE_DAY: Final = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class ReadWindow:
    """The part of the calendar to read.

    Attributes:
        start (datetime): Lower bound, applied to the end of an event (exclusive).
        end (datetime): Upper bound, applied to the start of an event (exclusive).

    """

    start: datetime
    end: datetime

    def covers(self, event: CalendarEventData) -> bool:
        """Tell whether a read of this window would return the event.

        Args:
            event (CalendarEventData): The event.

        Returns:
            bool: True when the event ends after the window start and starts before the window end.

        """
        # In UTC, so a comparison between datetimes sharing a time zone is never a wall-clock one (autumn fold).
        start = self.start.astimezone(UTC)
        end = self.end.astimezone(UTC)
        return event.end.astimezone(UTC) > start and event.start.astimezone(UTC) < end


def _local_midnight(day: date, tz: tzinfo) -> datetime:
    """Return midnight of a day in a time zone.

    Args:
        day (date): The day.
        tz (tzinfo): The time zone.

    Returns:
        datetime: Aware midnight.

    """
    return datetime.combine(day, time(0), tzinfo=tz)


def read_window(config: NotifierConfig, now: datetime, last_scan_at: datetime | None, tz: tzinfo) -> ReadWindow:
    """Compute the window of the calendar to read.

    The window covers every event that can have a step with ``notify_at <= now < expire_at``. After an outage it
    extends back to the last successful scan, so the steps that became due meanwhile are seen; the extension is capped
    at ``OUTAGE_LOOKBACK_CAP``. That cap is a limit of the read window, not an expiry.

    Args:
        config (NotifierConfig): The configuration.
        now (datetime): The current time, aware.
        last_scan_at (datetime | None): The last pass whose calendar read succeeded, if any.
        tz (tzinfo): The time zone of Home Assistant.

    Returns:
        ReadWindow: The window.

    """
    # Arithmetic on aware datetimes that share a zone is wall-clock; do it in UTC so it is exact across a DST change.
    now = now.astimezone(UTC)
    if last_scan_at is not None:
        last_scan_at = last_scan_at.astimezone(UTC)
    # The reminders of an ignored kind do not widen the window.
    offsets = [rule.offset for rule in config.reminders] if config.timed_mode == KindMode.NOTIFY else []
    max_before = max(0, -min(offsets)) if offsets else 0
    max_after = max(0, *offsets) if offsets else 0

    end = now + timedelta(minutes=max_before) + _ONE_MINUTE
    start = now - config.expiry - timedelta(minutes=max_after)

    if config.all_day_mode == KindMode.NOTIFY and config.all_day_reminders:
        today = now.astimezone(tz).date()
        max_days = max(rule.days for rule in config.all_day_reminders)
        end = max(end, _local_midnight(today + timedelta(days=max_days + 1), tz).astimezone(UTC))
        # The d0 step of yesterday may still be due.
        start = min(start, _local_midnight(today - _ONE_DAY, tz).astimezone(UTC) - config.expiry)

    if last_scan_at is not None and last_scan_at < start:
        extended = last_scan_at - config.expiry - timedelta(minutes=max_after)
        start = min(start, max(extended, now - OUTAGE_LOOKBACK_CAP))
    return ReadWindow(start=start, end=end)


def all_day_notify_at(start_date: date, days_before: int, at: time, tz: tzinfo) -> datetime:
    """Compute when a reminder of an all-day event is sent.

    Days are counted in calendar dates, never as blocks of 24 hours. A time that does not exist (a spring-forward gap)
    lands after the gap; an ambiguous time (an autumn fold) is the first occurrence.

    Args:
        start_date (date): The first day of the event.
        days_before (int): The number of days before the start date.
        at (time): The local time of day at which the reminder is sent.
        tz (tzinfo): The time zone of Home Assistant.

    Returns:
        datetime: The instant, in UTC.

    """
    day = start_date - timedelta(days=days_before)
    local = datetime.combine(day, at.replace(tzinfo=None, fold=0), tzinfo=tz)
    return local.astimezone(UTC)


def is_start_step(step_id: str) -> bool:
    """Tell whether a step is the start step of an event.

    Args:
        step_id (str): A step identifier.

    Returns:
        bool: True for ``o0`` and ``d0``.

    """
    return step_id in _START_STEP_IDS


def build_steps(events: Iterable[CalendarEventData], config: NotifierConfig, tz: tzinfo) -> list[Step]:
    """Plan the steps of events.

    A timed event gets one step per timed rule, only when timed events are notified. An all-day event gets one step per
    all-day rule, only when all-day events are notified; a multi-day event uses its first day only, so ``d0`` happens
    once. An event of an ignored kind gets no step. The step expires ``config.expiry`` after it is due.

    Args:
        events (Iterable[CalendarEventData]): The events read from the calendar.
        config (NotifierConfig): The configuration.
        tz (tzinfo): The time zone of Home Assistant.

    Returns:
        list[Step]: The steps, grouped by event in the order of ``events``.

    """
    expiry = config.expiry
    steps: list[Step] = []
    for event in events:
        key = event_key(config.calendar_entity_id, event)
        planned: list[tuple[str, datetime]] = []
        if event.all_day:
            if config.all_day_mode == KindMode.NOTIFY:
                start_date = event.start.astimezone(tz).date()
                planned = [
                    (rule.step_id, all_day_notify_at(start_date, rule.days, config.all_day_time, tz))
                    for rule in config.all_day_reminders
                ]
        elif config.timed_mode == KindMode.NOTIFY:
            start = event.start.astimezone(UTC)
            planned = [(rule.step_id, start + timedelta(minutes=rule.offset)) for rule in config.reminders]

        seen: set[str] = set()
        for step_id, notify_at in planned:
            if step_id in seen:
                continue
            seen.add(step_id)
            steps.append(
                Step(
                    event_key=key,
                    step_id=step_id,
                    is_start=is_start_step(step_id),
                    notify_at=notify_at,
                    expire_at=notify_at + expiry,
                    event=event,
                )
            )
    return steps


def ignored_events(
    events: Iterable[CalendarEventData], config: NotifierConfig, seen: set[str]
) -> list[CalendarEventData]:
    """Pick the events to log because their kind is ignored, once per event key.

    An event is picked when its kind (timed or all-day) is ignored, the "log ignored events" option of that kind is on
    and its key is not in ``seen``; the key of each event picked is then added to ``seen``, so the next call skips it.

    Args:
        events (Iterable[CalendarEventData]): The events read from the calendar.
        config (NotifierConfig): The configuration.
        seen (set[str]): The keys of the events already logged; changed in place.

    Returns:
        list[CalendarEventData]: The events to log, in the order of ``events``; empty when there is nothing to log.

    """
    picked: list[CalendarEventData] = []
    for event in events:
        if event.all_day:
            wanted = config.all_day_mode == KindMode.IGNORE and config.all_day_ignored_log
        else:
            wanted = config.timed_mode == KindMode.IGNORE and config.timed_ignored_log
        if not wanted:
            continue
        key = event_key(config.calendar_entity_id, event)
        if key in seen:
            continue
        seen.add(key)
        picked.append(event)
    return picked


def event_status(event: CalendarEventData, now: datetime) -> EventStatus:
    """Tell where an event stands at a given time.

    The end is exclusive, also for an all-day event (whose end is a local midnight).

    Args:
        event (CalendarEventData): The event.
        now (datetime): The time to check, aware.

    Returns:
        EventStatus: ``FUTURE`` before the start, ``ONGOING`` from the start until the end, then ``PAST``.

    """
    now = now.astimezone(UTC)
    if now < event.start.astimezone(UTC):
        return EventStatus.FUTURE
    if now < event.end.astimezone(UTC):
        return EventStatus.ONGOING
    return EventStatus.PAST


def _is_early_step(step_id: str) -> bool:
    """Tell whether a step is sent before the start of the event.

    Args:
        step_id (str): A step identifier such as ``o-15``, ``o30``, ``d1`` or ``d0``.

    Returns:
        bool: True for a negative offset or for one or more days; False for the start step, a positive offset or an
        identifier that cannot be read.

    """
    try:
        number = int(step_id[1:])
    except ValueError:
        return False
    if step_id.startswith("o"):
        return number < 0
    if step_id.startswith("d"):
        return number >= 1
    return False


def choose_text(step_id: str, status: EventStatus, config: NotifierConfig) -> str:
    """Choose the text of a step at send time.

    The rule's own text is used before the event and, once it has started, for the start step and later; a reminder
    that arrives after the start uses the ongoing text, and any step after the end uses the past text. "Missed"
    notices always use ``config.missed_text`` and do not go through this function.

    Args:
        step_id (str): The step identifier.
        status (EventStatus): The status of the event at send time.
        config (NotifierConfig): The configuration.

    Returns:
        str: The template; empty when the step has no rule (and the event is not over).

    """
    if status == EventStatus.PAST:
        return config.past_text
    if status == EventStatus.ONGOING and _is_early_step(step_id):
        return config.ongoing_text
    rule = config.rule_for(step_id)
    if isinstance(rule, ReminderRule | AllDayRule):
        return rule.text
    return ""
