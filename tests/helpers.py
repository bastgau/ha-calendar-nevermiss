"""Builders shared by the tests of the pure modules (no Home Assistant instance)."""

from dataclasses import replace
from datetime import date, datetime, time, timedelta
import json
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from custom_components.calendar_nevermiss.const import DOMAIN, CatchUp, KindMode
from custom_components.calendar_nevermiss.models import (
    AllDayRule,
    CalendarEventData,
    DefaultTexts,
    NotifierConfig,
    ReminderRule,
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
