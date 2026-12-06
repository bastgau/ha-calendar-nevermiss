"""Builders shared by the tests of the pure modules (no Home Assistant instance)."""

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
import json
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from custom_components.calendar_nevermiss.const import DOMAIN, CatchUp, KindMode, Outcome
from custom_components.calendar_nevermiss.models import (
    AllDayRule,
    CalendarEventData,
    DefaultTexts,
    LedgerEntry,
    MissedNotice,
    NotifierConfig,
    NotifierState,
    PendingItem,
    ReminderRule,
    event_key,
)

TZ = ZoneInfo("Europe/Paris")
CALENDAR = "calendar.test"
FIXTURES = Path(__file__).parent / "fixtures"
COMPONENT = Path(__file__).parent.parent / "custom_components" / DOMAIN
# The translation files by name: ``strings`` is the source, ``en`` and ``fr`` the translations.
TRANSLATION_FILES = {
    "strings": COMPONENT / "strings.json",
    "en": COMPONENT / "translations" / "en.json",
    "fr": COMPONENT / "translations" / "fr.json",
}

DEFAULT_TEXTS = DefaultTexts(
    reminder_before="Soon: {event_name}",
    reminder_start="Now: {event_name}",
    all_day_before="Tomorrow: {event_name}",
    all_day_start="Today: {event_name}",
    ongoing="Started: {event_name}",
    past="Over: {event_name}",
    missed="Missed: {event_name} ({missed_by})",
    test_title="Test",
    test_message="Test message",
)

BASE_CONFIG = NotifierConfig(
    calendar_entity_id=CALENDAR,
    recipients=("alice",),
    fallback_recipients=(),
    reminders=(ReminderRule(-15, "before"), ReminderRule(0, "start")),
    timed_mode=KindMode.NOTIFY,
    timed_ignored_log=False,
    all_day_mode=KindMode.NOTIFY,
    all_day_ignored_log=False,
    all_day_time=time(8, 0),
    all_day_reminders=(AllDayRule(1, "tomorrow"), AllDayRule(0, "today")),
    expiry_minutes=30,
    missed_expiry_minutes=1440,
    missed_enabled=True,
    group=False,
    catch_up=CatchUp.LATEST_ONLY,
    title_text="{calendar_name}",
    ongoing_text="ongoing",
    past_text="past",
    missed_text="missed",
)


def make_config(**changes: Any) -> NotifierConfig:
    """Return the base configuration with some fields replaced."""
    return replace(BASE_CONFIG, **changes)


def make_event(
    start: datetime | date,
    end: datetime | date | None = None,
    summary: str = "Meeting",
    *,
    all_day: bool = False,
    **fields: Any,
) -> CalendarEventData:
    """Return an event; an all-day one takes dates and lasts one day by default."""
    if all_day:
        assert isinstance(start, date)
        stop = end if isinstance(end, date) else start + timedelta(days=1)
        return CalendarEventData(
            summary=summary,
            start=datetime.combine(start, time(0), tzinfo=TZ),
            end=datetime.combine(stop, time(0), tzinfo=TZ),
            all_day=True,
            **fields,
        )
    assert isinstance(start, datetime)
    stop_at = end if isinstance(end, datetime) else start + timedelta(hours=1)
    return CalendarEventData(summary=summary, start=start, end=stop_at, all_day=False, **fields)


def load_fixture(name: str) -> dict[str, Any]:
    """Return the JSON of a file of ``tests/fixtures``."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def load_translation(name: str) -> dict[str, Any]:
    """Return the content of one translation file (``strings``, ``en`` or ``fr``)."""
    return json.loads(TRANSLATION_FILES[name].read_text(encoding="utf-8"))


def load_common(name: str) -> dict[str, str]:
    """Return the ``common`` section (the default texts) of one translation file."""
    return load_translation(name)["common"]


def timed_items(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    """Return the items of the timed reminders field, as the object selector submits them."""
    return [{"offset": left, "text": text} for left, text in pairs]


def all_day_items(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    """Return the items of the all-day reminders field, as the object selector submits them."""
    return [{"days": left, "text": text} for left, text in pairs]


def at(text: str) -> datetime:
    """Return an instant given as ``YYYY-MM-DD HH:MM:SS+00:00``."""
    return datetime.fromisoformat(text)


# The event of the state builders below: 09:00 in Paris, the instant ``START``; every builder times its items in
# minutes from it.
START = datetime(2027, 3, 10, 8, 0, tzinfo=UTC)
EVENT = make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ), summary="Dentist")
KEY = event_key(CALENDAR, EVENT)
MISSED_EXPIRY = timedelta(hours=24)


def after_start(minutes: float) -> datetime:
    """Return the instant ``minutes`` after the start of the event."""
    return START + timedelta(minutes=minutes)


def pending(
    step_id: str,
    notify_minutes: float,
    recipient: str = "alice",
    *,
    event: CalendarEventData = EVENT,
    expiry: float = 30,
    **fields: Any,
) -> PendingItem:
    """Return a queued item of an event, due at a number of minutes from the start."""
    return PendingItem(
        event_key=event_key(CALENDAR, event),
        step_id=step_id,
        recipient=recipient,
        notify_at=after_start(notify_minutes),
        expire_at=after_start(notify_minutes + expiry),
        event=event,
        created_at=after_start(notify_minutes),
        **fields,
    )


def notice(
    recipient: str = "alice",
    *,
    step_id: str = "o0",
    is_fallback: bool = False,
    created: float = 30,
    event: CalendarEventData = EVENT,
    missed_by: tuple[str, ...] = (),
) -> MissedNotice:
    """Return a queued "missed" notice."""
    return MissedNotice(
        event_key=event_key(CALENDAR, event),
        step_id=step_id,
        recipient=recipient,
        event=event,
        created_at=after_start(created),
        expire_at=after_start(created) + MISSED_EXPIRY,
        is_fallback=is_fallback,
        missed_by=missed_by or (recipient,),
    )


def ledger(step_id: str, outcome: Outcome, recipient: str = "alice", *, event_key_: str = KEY) -> LedgerEntry:
    """Return a ledger entry."""
    return LedgerEntry(event_key_, step_id, recipient, outcome, after_start(0), after_start(0) + timedelta(days=9))


def state_with(
    *items: PendingItem | MissedNotice | LedgerEntry,
    last_scan_at: datetime | None = None,
) -> NotifierState:
    """Return a state holding the given items."""
    state = NotifierState.empty()
    state.last_scan_at = last_scan_at
    for item in items:
        if isinstance(item, PendingItem):
            state.pending[item.key] = item
        elif isinstance(item, MissedNotice):
            state.missed[item.key] = item
        else:
            state.ledger[(item.event_key, item.step_id, item.recipient)] = item
    return state
