"""The "Test a reminder" page of the options: its choices, its fictitious event and its messages.

A chosen reminder is rendered as a real delivery of a single item would be, with a fictitious event placed so that the
reminder is due now. Pure module: it imports nothing from Home Assistant; the current time, the time zone, the name of
the calendar and the language are arguments.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from typing import TYPE_CHECKING, Final

from .const import DURATION_PLACEHOLDER, TEST_CHOICE_MISSED, KindMode
from .models import AllDayRule, CalendarEventData, ReminderRule, local_midnight
from .planner import choose_text, event_status
from .templates import build_context, render_message, render_title
from .validation import format_days, format_duration_minutes

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .models import NotifierConfig, SampleLabels

_EVENT_LENGTH: Final = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class SampleMessage:
    """One message of a test, for one recipient.

    Attributes:
        recipient (str): The notify entity id.
        title (str): The rendered title.
        message (str): The rendered message.

    """

    recipient: str
    title: str
    message: str


def _offered_rules(config: NotifierConfig) -> list[ReminderRule | AllDayRule]:
    """Return the rules of the notified kinds, in the order of the reminder lists.

    Args:
        config (NotifierConfig): The configuration.

    Returns:
        list[ReminderRule | AllDayRule]: The timed rules (offsets ascending) when timed events are notified, then the
        all-day rules (days descending) when all-day events are notified.

    """
    rules: list[ReminderRule | AllDayRule] = []
    if config.timed_mode == KindMode.NOTIFY:
        rules.extend(config.reminders)
    if config.all_day_mode == KindMode.NOTIFY:
        rules.extend(config.all_day_reminders)
    return rules


def _missed_offered(config: NotifierConfig) -> bool:
    """Tell whether the missed notice can be tested.

    Args:
        config (NotifierConfig): The configuration.

    Returns:
        bool: True when missed notices are on and at least one kind of event is notified.

    """
    return config.missed_enabled and KindMode.NOTIFY in {config.timed_mode, config.all_day_mode}


def _label(rule: ReminderRule | AllDayRule, labels: SampleLabels) -> str:
    """Return the label of a rule in the dropdown.

    Args:
        rule (ReminderRule | AllDayRule): The rule.
        labels (SampleLabels): The words of the page.

    Returns:
        str: The label, with the compact duration of the reminder lists.

    """
    if isinstance(rule, ReminderRule):
        if rule.offset < 0:
            return labels.timed_before.replace(DURATION_PLACEHOLDER, format_duration_minutes(-rule.offset))
        if rule.offset == 0:
            return labels.timed_start
        return labels.timed_after.replace(DURATION_PLACEHOLDER, format_duration_minutes(rule.offset))
    if rule.days == 0:
        return labels.all_day_same_day
    return labels.all_day_before.replace(DURATION_PLACEHOLDER, format_days(rule.days))


def sample_choices(config: NotifierConfig, labels: SampleLabels) -> list[tuple[str, str]]:
    """Return what the test page offers, without the "back" choice (added by the flow).

    Args:
        config (NotifierConfig): The configuration to test (the values of the options flow).
        labels (SampleLabels): The words of the page.

    Returns:
        list[tuple[str, str]]: ``(value, label)`` pairs: the step id of each rule of the notified kinds, then
        ``missed`` when missed notices are on.

    """
    choices = [(rule.step_id, _label(rule, labels)) for rule in _offered_rules(config)]
    if _missed_offered(config):
        choices.append((TEST_CHOICE_MISSED, labels.missed))
    return choices


def _timed_event(start: datetime, end: datetime, name: str) -> CalendarEventData:
    """Build a fictitious timed event.

    Args:
        start (datetime): The start, aware.
        end (datetime): The end, aware.
        name (str): The summary.

    Returns:
        CalendarEventData: The event, without description nor location.

    """
    return CalendarEventData(summary=name, start=start, end=end, all_day=False)


def _all_day_event(now: datetime, days: int, tz: tzinfo, name: str) -> CalendarEventData:
    """Build a fictitious one-day all-day event.

    Args:
        now (datetime): The current time, aware.
        days (int): How many days after today the event is.
        tz (tzinfo): The time zone of Home Assistant.
        name (str): The summary.

    Returns:
        CalendarEventData: The event, from the local midnight of its day to the next one.

    """
    day = now.astimezone(tz).date() + timedelta(days=days)
    return CalendarEventData(
        summary=name,
        start=local_midnight(day, tz),
        end=local_midnight(day + timedelta(days=1), tz),
        all_day=True,
    )


def _rule_of(value: str, config: NotifierConfig) -> ReminderRule | AllDayRule | None:
    """Return the offered rule whose step id is ``value``.

    Args:
        value (str): A dropdown value.
        config (NotifierConfig): The configuration.

    Returns:
        ReminderRule | AllDayRule | None: The rule, or None when no offered rule has this step id.

    """
    return next((rule for rule in _offered_rules(config) if rule.step_id == value), None)


def sample_event(value: str, config: NotifierConfig, now: datetime, tz: tzinfo, name: str) -> CalendarEventData:
    """Build the fictitious event of a test, placed so that the chosen reminder is due now.

    Args:
        value (str): A value of ``sample_choices`` (a step id, or ``missed``).
        config (NotifierConfig): The configuration.
        now (datetime): The current time, aware; truncated to the minute.
        tz (tzinfo): The time zone of Home Assistant.
        name (str): The summary of the event.

    Returns:
        CalendarEventData: The event.

    Raises:
        ValueError: ``value`` is not offered by ``sample_choices`` for this configuration.

    """
    now = now.astimezone(UTC).replace(second=0, microsecond=0)
    if value == TEST_CHOICE_MISSED:
        if not _missed_offered(config):
            msg = f"Not a reminder that can be tested: {value}"
            raise ValueError(msg)
        if config.timed_mode == KindMode.NOTIFY:
            return _timed_event(now - config.expiry, now + _EVENT_LENGTH, name)
        return _all_day_event(now, 0, tz, name)
    rule = _rule_of(value, config)
    if rule is None:
        msg = f"Not a reminder that can be tested: {value}"
        raise ValueError(msg)
    if isinstance(rule, AllDayRule):
        return _all_day_event(now, rule.days, tz, name)
    start = now - timedelta(minutes=rule.offset)
    return _timed_event(start, max(start, now) + _EVENT_LENGTH, name)


def sample_messages(  # noqa: PLR0913, PLR0917 # pylint: disable=too-many-arguments,too-many-positional-arguments
    value: str,
    config: NotifierConfig,
    now: datetime,
    tz: tzinfo,
    calendar_name: str,
    lang: str,
    event_name: str,
    *,
    names: Mapping[str, str],
) -> list[SampleMessage]:
    """Render the messages of a test, as a real delivery of this single item would be.

    A reminder goes to each recipient; the missed notice goes to each recipient (naming that recipient) and to each
    fallback recipient (naming every recipient). The names in ``{missed_by}`` come from ``names``, the entity id
    when absent. A value that is not offered by ``sample_choices`` for this
    configuration raises the ``ValueError`` of ``sample_event``.

    Args:
        value (str): A value of ``sample_choices`` (a step id, or ``missed``).
        config (NotifierConfig): The configuration.
        now (datetime): The current time, aware; truncated to the minute.
        tz (tzinfo): The time zone of Home Assistant.
        calendar_name (str): The name of the calendar.
        lang (str): The language of Home Assistant.
        event_name (str): The summary of the fictitious event.
        names (Mapping[str, str]): The display name of each notify entity id, for ``{missed_by}``.

    Returns:
        list[SampleMessage]: One message per recipient; empty when nobody would receive it.

    """
    now = now.astimezone(UTC).replace(second=0, microsecond=0)
    event = sample_event(value, config, now, tz, event_name)
    calendar_context = {"calendar_name": calendar_name}
    if value == TEST_CHOICE_MISSED:
        title = render_title(config.title_text, calendar_context)
        targets: list[tuple[str, tuple[str, ...]]] = [(recipient, (recipient,)) for recipient in config.recipients]
        targets.extend((recipient, config.recipients) for recipient in config.fallback_recipients)
        return [
            SampleMessage(
                recipient=recipient,
                title=title,
                message=render_message(
                    config.missed_text,
                    build_context(
                        event,
                        now,
                        tz,
                        calendar_name,
                        lang,
                        tuple(names.get(missed, missed) for missed in missed_by),
                        titles=config.titles,
                    ),
                ),
            )
            for recipient, missed_by in targets
        ]
    context = build_context(event, now, tz, calendar_name, lang, titles=config.titles)
    title = render_title(config.title_text, calendar_context if config.group else context)
    message = render_message(choose_text(value, event_status(event, now), config), context)
    return [SampleMessage(recipient=recipient, title=title, message=message) for recipient in config.recipients]
