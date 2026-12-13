"""Data models of the Calendar NeverMiss integration.

Dataclasses, (de)serialisation of the persisted state, parsing of the ``calendar.get_events`` response and the event
key. Pure module: it imports nothing from Home Assistant.

All datetimes in memory are timezone-aware. In the Store they are ISO 8601 strings in UTC; dates are ``YYYY-MM-DD``.

"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from enum import Enum
import hashlib
import logging
from typing import Any, cast

from .const import (
    CONF_ALL_DAY_IGNORED_LOG,
    CONF_ALL_DAY_MODE,
    CONF_ALL_DAY_REMINDERS,
    CONF_ALL_DAY_TIME,
    CONF_CALENDAR_ENTITY,
    CONF_EXPIRY_MINUTES,
    CONF_FALLBACK_RECIPIENTS,
    CONF_GROUP,
    CONF_HIDDEN_PATTERN,
    CONF_HIDDEN_WORDS,
    CONF_MISSED_ENABLED,
    CONF_MISSED_EXPIRY_MINUTES,
    CONF_MISSED_TEXT,
    CONF_ONGOING_TEXT,
    CONF_PAST_TEXT,
    CONF_RECIPIENTS,
    CONF_REMINDERS,
    CONF_REPLACEMENTS,
    CONF_TIMED_IGNORED_LOG,
    CONF_TIMED_MODE,
    CONF_TITLE_TEXT,
    DEFAULT_ALL_DAY_DAYS,
    DEFAULT_ALL_DAY_IGNORED_LOG,
    DEFAULT_ALL_DAY_MODE,
    DEFAULT_ALL_DAY_TIME,
    DEFAULT_EXPIRY_MINUTES,
    DEFAULT_GROUP,
    DEFAULT_MISSED_ENABLED,
    DEFAULT_MISSED_EXPIRY_MINUTES,
    DEFAULT_REMINDER_OFFSETS,
    DEFAULT_TEXT_KEYS,
    DEFAULT_TIMED_IGNORED_LOG,
    DEFAULT_TIMED_MODE,
    DEFAULT_TITLE_TEXT,
    EVENT_FIELD_MAX_LEN,
    MISSING_TEXT_FALLBACK,
    TEST_LABEL_KEYS,
    TK_ALL_DAY_BEFORE,
    TK_ALL_DAY_START,
    TK_MISSED,
    TK_ONGOING,
    TK_PAST,
    TK_REMINDER_BEFORE,
    TK_REMINDER_START,
    TK_TEST_EVENT_NAME,
    TK_TEST_LABEL_ALL_DAY_BEFORE,
    TK_TEST_LABEL_ALL_DAY_SAME_DAY,
    TK_TEST_LABEL_BACK,
    TK_TEST_LABEL_MISSED,
    TK_TEST_LABEL_TIMED_AFTER,
    TK_TEST_LABEL_TIMED_BEFORE,
    TK_TEST_LABEL_TIMED_START,
    TK_TEST_MESSAGE,
    TK_TEST_TITLE,
    KindMode,
    Outcome,
)
from .titles import TitleRules

_LOGGER = logging.getLogger(__name__)

type ItemKey = tuple[str, str, str]

_ISO_DATE_LEN = 10


STEP_TIMED = "o"
STEP_ALL_DAY = "d"


class ModelError(Exception):
    """A record or a response is structurally invalid."""


def step_kind(step_id: str) -> str:
    """Return the kind prefix of a step identifier.

    Args:
        step_id (str): A step identifier such as ``o-15`` or ``d1``.

    Returns:
        str: The first character: ``STEP_TIMED`` for a timed rule, ``STEP_ALL_DAY`` for an all-day rule; whatever the
        identifier starts with otherwise (empty for an empty identifier).

    """
    return step_id[:1]


def parse_step_id(step_id: str) -> tuple[str, int] | None:
    """Read a step identifier.

    The grammar is the one of ``ReminderRule.step_id`` and ``AllDayRule.step_id``: ``o`` and an integer offset in
    minutes, or ``d`` and an integer number of days.

    Args:
        step_id (str): A step identifier such as ``o-15``, ``o0`` or ``d1``.

    Returns:
        tuple[str, int] | None: ``(STEP_TIMED, offset)`` or ``(STEP_ALL_DAY, days)``; None when the identifier cannot be
        read.

    """
    kind = step_kind(step_id)
    if kind not in (STEP_TIMED, STEP_ALL_DAY):
        return None
    try:
        return kind, int(step_id[1:])
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class ReminderRule:
    """A reminder of a timed event.

    Attributes:
        offset (int): Minutes from the start; negative before, 0 at the start, positive after.
        text (str): Text of the reminder.

    """

    offset: int
    text: str

    @property
    def step_id(self) -> str:
        """Return the identifier of the step this rule produces.

        Returns:
            str: ``o`` followed by the offset, e.g. ``o-15``, ``o0``, ``o30``.

        """
        return f"{STEP_TIMED}{self.offset}"


@dataclass(frozen=True, slots=True)
class AllDayRule:
    """A reminder of an all-day event.

    Attributes:
        days (int): Days before the start date, 0 or more.
        text (str): Text of the reminder.

    """

    days: int
    text: str

    @property
    def step_id(self) -> str:
        """Return the identifier of the step this rule produces.

        Returns:
            str: ``d`` followed by the number of days, e.g. ``d1``, ``d0``.

        """
        return f"{STEP_ALL_DAY}{self.days}"


@dataclass(frozen=True, slots=True)
class DefaultTexts:  # pylint: disable=too-many-instance-attributes
    """The default texts of one language.

    Attributes:
        reminder_before (str): Default text of a rule with a negative offset or one or more days.
        reminder_start (str): Default text of the rule at offset 0.
        all_day_before (str): Default text of an all-day rule with one or more days.
        all_day_start (str): Default text of the all-day rule at 0 days.
        ongoing (str): Default text of a reminder that arrives after the start.
        past (str): Default text of a reminder that arrives after the end.
        missed (str): Default text of the "missed" notice.
        test_title (str): Title of the test notification.
        test_message (str): Message of the test notification.

    """

    reminder_before: str
    reminder_start: str
    all_day_before: str
    all_day_start: str
    ongoing: str
    past: str
    missed: str
    test_title: str
    test_message: str

    @classmethod
    def from_translations(cls, flat: Mapping[str, str], domain: str) -> DefaultTexts:
        """Build the default texts from the flat translations of Home Assistant.

        A key missing from the translations is replaced by ``MISSING_TEXT_FALLBACK``; the caller logs a warning.

        Args:
            flat (Mapping[str, str]): The translations, keyed ``component.<domain>.common.<key>``.
            domain (str): The integration domain.

        Returns:
            DefaultTexts: The texts.

        """
        values = {key: flat.get(f"component.{domain}.common.{key}", MISSING_TEXT_FALLBACK) for key in DEFAULT_TEXT_KEYS}
        return cls(
            reminder_before=values[TK_REMINDER_BEFORE],
            reminder_start=values[TK_REMINDER_START],
            all_day_before=values[TK_ALL_DAY_BEFORE],
            all_day_start=values[TK_ALL_DAY_START],
            ongoing=values[TK_ONGOING],
            past=values[TK_PAST],
            missed=values[TK_MISSED],
            test_title=values[TK_TEST_TITLE],
            test_message=values[TK_TEST_MESSAGE],
        )


@dataclass(frozen=True, slots=True)
class SampleLabels:  # pylint: disable=too-many-instance-attributes
    """The words of the "Test a reminder" page of the options, in one language.

    Attributes:
        event_name (str): Summary of the fictitious event.
        timed_before (str): Label of a timed reminder before the start; holds ``{duration}``.
        timed_start (str): Label of the timed reminder at the start.
        timed_after (str): Label of a timed reminder after the start; holds ``{duration}``.
        all_day_before (str): Label of an all-day reminder one or more days before; holds ``{duration}``.
        all_day_same_day (str): Label of the all-day reminder on the day.
        missed (str): Label of the missed notice.
        back (str): Label of the choice that goes back to the menu without sending.

    """

    event_name: str
    timed_before: str
    timed_start: str
    timed_after: str
    all_day_before: str
    all_day_same_day: str
    missed: str
    back: str

    @classmethod
    def from_translations(cls, flat: Mapping[str, str], domain: str) -> SampleLabels:
        """Build the labels from the flat translations of Home Assistant.

        A key missing from the translations is replaced by the key itself; the caller logs a warning.

        Args:
            flat (Mapping[str, str]): The translations, keyed ``component.<domain>.common.<key>``.
            domain (str): The integration domain.

        Returns:
            SampleLabels: The labels.

        """
        values = {key: flat.get(f"component.{domain}.common.{key}", key) for key in TEST_LABEL_KEYS}
        return cls(
            event_name=values[TK_TEST_EVENT_NAME],
            timed_before=values[TK_TEST_LABEL_TIMED_BEFORE],
            timed_start=values[TK_TEST_LABEL_TIMED_START],
            timed_after=values[TK_TEST_LABEL_TIMED_AFTER],
            all_day_before=values[TK_TEST_LABEL_ALL_DAY_BEFORE],
            all_day_same_day=values[TK_TEST_LABEL_ALL_DAY_SAME_DAY],
            missed=values[TK_TEST_LABEL_MISSED],
            back=values[TK_TEST_LABEL_BACK],
        )


def _default_rules(defaults: DefaultTexts) -> list[dict[str, Any]]:
    """Return the default timed rules in stored form.

    Args:
        defaults (DefaultTexts): The default texts.

    Returns:
        list[dict[str, Any]]: One dictionary per default rule, offsets ascending.

    """
    return [
        {"offset": offset, "text": defaults.reminder_start if offset == 0 else defaults.reminder_before}
        for offset in sorted(DEFAULT_REMINDER_OFFSETS)
    ]


def _default_all_day_rules(defaults: DefaultTexts) -> list[dict[str, Any]]:
    """Return the default all-day rules in stored form.

    Args:
        defaults (DefaultTexts): The default texts.

    Returns:
        list[dict[str, Any]]: One dictionary per default rule, days descending.

    """
    return [
        {"days": days, "text": defaults.all_day_start if days == 0 else defaults.all_day_before}
        for days in sorted(DEFAULT_ALL_DAY_DAYS, reverse=True)
    ]


def _parse_rules(raw: Any, default: list[dict[str, Any]], key: str, text_default: str) -> list[dict[str, Any]]:
    """Return the valid rule dictionaries of an option, or the default when the option is absent.

    Args:
        raw (Any): The stored option, or None when absent.
        default (list[dict[str, Any]]): The default rules.
        key (str): ``offset`` or ``days``, the numeric key of a rule.
        text_default (str): The text of a rule stored without text.

    Returns:
        list[dict[str, Any]]: The rules, each with an integer under ``key`` and a string under ``text``.

    """
    if raw is None:
        return default
    rules: list[dict[str, Any]] = []
    if not isinstance(raw, list | tuple):
        return rules
    for item in cast("list[Any]", raw):
        if not isinstance(item, Mapping):
            continue
        rule = cast("Mapping[str, Any]", item)
        number = rule.get(key)
        if isinstance(number, bool) or not isinstance(number, int):
            continue
        text = rule.get("text")
        rules.append({key: number, "text": text if isinstance(text, str) else text_default})
    return rules


def recipient_ids(raw: Any) -> list[str]:
    """Return a list of recipients (notify entity ids) as chosen in the forms or stored.

    The ids are kept as they are (they come from an entity selector; the sender reports anything that is not a notify
    entity); items that are not a non-empty string are dropped, and so are duplicates, keeping the first occurrence
    and the order.

    Args:
        raw (Any): The value of the field or of the stored option.

    Returns:
        list[str]: The entity ids; empty when the value is absent or not a list.

    """
    if not isinstance(raw, list | tuple):
        return []
    return list(dict.fromkeys(name for name in cast("list[Any]", raw) if isinstance(name, str) and name))


def _as_names(raw: Any) -> tuple[str, ...]:
    """Return a stored list of recipients as a tuple.

    Args:
        raw (Any): The stored option.

    Returns:
        tuple[str, ...]: The entity ids (see ``recipient_ids``), empty when the option is absent or malformed.

    """
    return tuple(recipient_ids(raw))


def _as_minutes(raw: Any, default: int) -> int:
    """Return a stored number of minutes.

    Args:
        raw (Any): The stored option.
        default (int): The value used when the option is absent or not an integer (a value of an old format, such as a
        number of hours, is not read).

    Returns:
        int: The number of minutes.

    """
    if isinstance(raw, bool) or not isinstance(raw, int):
        return default
    return raw


def _as_enum[EnumT: Enum](raw: Any, enum_cls: type[EnumT], default: EnumT) -> EnumT:
    """Return a stored option as a member of an enum.

    Args:
        raw (Any): The stored option.
        enum_cls (type[EnumT]): The enum to read it as.
        default (EnumT): The value used when the option is absent or not a member of the enum.

    Returns:
        EnumT: The member.

    """
    try:
        return enum_cls(raw)
    except ValueError:
        return default


def _as_flag(raw: Any, default: bool) -> bool:
    """Return a stored boolean option.

    Args:
        raw (Any): The stored option.
        default (bool): The value used when the option is absent or not a boolean.

    Returns:
        bool: The flag.

    """
    return raw if isinstance(raw, bool) else default


def _as_time(raw: Any) -> time:
    """Return a stored ``HH:MM:SS`` string as a time.

    Args:
        raw (Any): The stored option.

    Returns:
        time: The time, or the default all-day time when the option is absent or malformed.

    """
    if isinstance(raw, time):
        return raw.replace(tzinfo=None, fold=0)
    if isinstance(raw, str):
        try:
            return time.fromisoformat(raw).replace(tzinfo=None, fold=0)
        except ValueError:
            pass
    return time.fromisoformat(DEFAULT_ALL_DAY_TIME)


def _as_text(raw: Any, default: str) -> str:
    """Return a stored text option.

    Args:
        raw (Any): The stored option.
        default (str): The value used when the option is absent or not a string.

    Returns:
        str: The text.

    """
    return raw if isinstance(raw, str) else default


@dataclass(frozen=True, slots=True)
class NotifierConfig:  # pylint: disable=too-many-instance-attributes
    """The configuration of one notifier, resolved from a config entry.

    Attributes:
        calendar_entity_id (str): The calendar entity to read.
        recipients (tuple[str, ...]): Notify entity ids, e.g. ``notify.mobile_app_pixel``.
        fallback_recipients (tuple[str, ...]): Notify entities that receive the "missed" notices at once.
        reminders (tuple[ReminderRule, ...]): The reminders of timed events.
        timed_mode (KindMode): Whether timed events are notified or ignored.
        timed_ignored_log (bool): Whether an ignored timed event is logged when it is detected.
        all_day_mode (KindMode): Whether all-day events are notified or ignored.
        all_day_ignored_log (bool): Whether an ignored all-day event is logged when it is detected.
        all_day_time (time): Local time at which all-day reminders are sent.
        all_day_reminders (tuple[AllDayRule, ...]): The reminders of all-day events.
        expiry_minutes (int): Lifetime of a step, in minutes, from its send moment.
        missed_expiry_minutes (int): Lifetime of a "missed" notice, in minutes.
        missed_enabled (bool): Whether "missed" notices are created.
        group (bool): Whether the steps of a recipient are grouped in one message.
        title_text (str): Template of the notification title.
        ongoing_text (str): Template of a reminder that arrives after the start.
        past_text (str): Template of a reminder that arrives after the end.
        missed_text (str): Template of the "missed" notice.
        titles (TitleRules): The hidden words and pattern and the word replacements of the event titles.

    """

    calendar_entity_id: str
    recipients: tuple[str, ...]
    fallback_recipients: tuple[str, ...]
    reminders: tuple[ReminderRule, ...]
    timed_mode: KindMode
    timed_ignored_log: bool
    all_day_mode: KindMode
    all_day_ignored_log: bool
    all_day_time: time
    all_day_reminders: tuple[AllDayRule, ...]
    expiry_minutes: int
    missed_expiry_minutes: int
    missed_enabled: bool
    group: bool
    title_text: str
    ongoing_text: str
    past_text: str
    missed_text: str
    titles: TitleRules = field(default_factory=TitleRules)

    @property
    def expiry(self) -> timedelta:
        """Return the lifetime of a step.

        Returns:
            timedelta: ``expiry_minutes`` as a duration.

        """
        return timedelta(minutes=self.expiry_minutes)

    @property
    def missed_expiry(self) -> timedelta:
        """Return the lifetime of a "missed" notice.

        Returns:
            timedelta: ``missed_expiry_minutes`` as a duration.

        """
        return timedelta(minutes=self.missed_expiry_minutes)

    @classmethod
    def from_entry(
        cls,
        data: Mapping[str, Any],
        options: Mapping[str, Any],
        defaults: DefaultTexts,
    ) -> NotifierConfig:
        """Build the configuration from a config entry.

        A missing option takes its default: numbers from the constants, texts and the texts of the default rules from
        ``defaults``. Unknown option keys are ignored.

        Args:
            data (Mapping[str, Any]): The data of the config entry.
            options (Mapping[str, Any]): The options of the config entry.
            defaults (DefaultTexts): The default texts of the language of Home Assistant.

        Returns:
            NotifierConfig: The configuration.

        Raises:
            ModelError: The entry data holds no calendar entity.

        """
        calendar = data.get(CONF_CALENDAR_ENTITY)
        if not isinstance(calendar, str) or not calendar:
            msg = f"The config entry has no {CONF_CALENDAR_ENTITY}"
            raise ModelError(msg)

        reminders = _parse_rules(
            options.get(CONF_REMINDERS), _default_rules(defaults), "offset", defaults.reminder_before
        )
        all_day = _parse_rules(
            options.get(CONF_ALL_DAY_REMINDERS), _default_all_day_rules(defaults), "days", defaults.all_day_before
        )

        return cls(
            calendar_entity_id=calendar,
            recipients=_as_names(options.get(CONF_RECIPIENTS)),
            fallback_recipients=_as_names(options.get(CONF_FALLBACK_RECIPIENTS)),
            reminders=tuple(
                ReminderRule(offset=rule["offset"], text=rule["text"])
                for rule in sorted(reminders, key=lambda rule: rule["offset"])
            ),
            timed_mode=_as_enum(options.get(CONF_TIMED_MODE), KindMode, DEFAULT_TIMED_MODE),
            timed_ignored_log=_as_flag(options.get(CONF_TIMED_IGNORED_LOG), DEFAULT_TIMED_IGNORED_LOG),
            all_day_mode=_as_enum(options.get(CONF_ALL_DAY_MODE), KindMode, DEFAULT_ALL_DAY_MODE),
            all_day_ignored_log=_as_flag(options.get(CONF_ALL_DAY_IGNORED_LOG), DEFAULT_ALL_DAY_IGNORED_LOG),
            all_day_time=_as_time(options.get(CONF_ALL_DAY_TIME)),
            all_day_reminders=tuple(
                AllDayRule(days=rule["days"], text=rule["text"])
                for rule in sorted(all_day, key=lambda rule: rule["days"], reverse=True)
            ),
            expiry_minutes=_as_minutes(options.get(CONF_EXPIRY_MINUTES), DEFAULT_EXPIRY_MINUTES),
            missed_expiry_minutes=_as_minutes(options.get(CONF_MISSED_EXPIRY_MINUTES), DEFAULT_MISSED_EXPIRY_MINUTES),
            missed_enabled=_as_flag(options.get(CONF_MISSED_ENABLED), DEFAULT_MISSED_ENABLED),
            group=_as_flag(options.get(CONF_GROUP), DEFAULT_GROUP),
            title_text=_as_text(options.get(CONF_TITLE_TEXT), DEFAULT_TITLE_TEXT),
            ongoing_text=_as_text(options.get(CONF_ONGOING_TEXT), defaults.ongoing),
            past_text=_as_text(options.get(CONF_PAST_TEXT), defaults.past),
            missed_text=_as_text(options.get(CONF_MISSED_TEXT), defaults.missed),
            titles=TitleRules.from_options(
                options.get(CONF_HIDDEN_WORDS), options.get(CONF_HIDDEN_PATTERN), options.get(CONF_REPLACEMENTS)
            ),
        )

    def rule_for(self, step_id: str) -> ReminderRule | AllDayRule | None:
        """Return the rule that produces a step.

        Args:
            step_id (str): A step identifier such as ``o-15`` or ``d1``.

        Returns:
            ReminderRule | AllDayRule | None: The rule, or None when no rule produces this step.

        """
        for reminder in self.reminders:
            if reminder.step_id == step_id:
                return reminder
        for all_day_rule in self.all_day_reminders:
            if all_day_rule.step_id == step_id:
                return all_day_rule
        return None


def default_options(defaults: DefaultTexts) -> dict[str, Any]:
    """Return every option at its default, in the form stored in a config entry.

    Args:
        defaults (DefaultTexts): The default texts of the language of Home Assistant.

    Returns:
        dict[str, Any]: The options; the rule lists hold dictionaries, the enums their string value.

    """
    return {
        CONF_RECIPIENTS: [],
        CONF_FALLBACK_RECIPIENTS: [],
        CONF_TIMED_MODE: DEFAULT_TIMED_MODE.value,
        CONF_TIMED_IGNORED_LOG: DEFAULT_TIMED_IGNORED_LOG,
        CONF_REMINDERS: _default_rules(defaults),
        CONF_ALL_DAY_MODE: DEFAULT_ALL_DAY_MODE.value,
        CONF_ALL_DAY_IGNORED_LOG: DEFAULT_ALL_DAY_IGNORED_LOG,
        CONF_ALL_DAY_TIME: DEFAULT_ALL_DAY_TIME,
        CONF_ALL_DAY_REMINDERS: _default_all_day_rules(defaults),
        CONF_EXPIRY_MINUTES: DEFAULT_EXPIRY_MINUTES,
        CONF_MISSED_EXPIRY_MINUTES: DEFAULT_MISSED_EXPIRY_MINUTES,
        CONF_MISSED_ENABLED: DEFAULT_MISSED_ENABLED,
        CONF_GROUP: DEFAULT_GROUP,
        CONF_TITLE_TEXT: DEFAULT_TITLE_TEXT,
        CONF_ONGOING_TEXT: defaults.ongoing,
        CONF_PAST_TEXT: defaults.past,
        CONF_MISSED_TEXT: defaults.missed,
        CONF_HIDDEN_WORDS: [],
        CONF_HIDDEN_PATTERN: "",
        CONF_REPLACEMENTS: [],
    }


def _canonical_rules(rules: Any, key: str, *, reverse: bool) -> list[tuple[int, str]] | None:
    """Return a stored rule list in canonical order, texts stripped.

    Args:
        rules (Any): The stored rules.
        key (str): ``offset`` or ``days``.
        reverse (bool): True to sort descending (all-day rules), False for ascending.

    Returns:
        list[tuple[int, str]] | None: ``(number, text)`` pairs, or None when the value is not a list of rules.

    """
    if not isinstance(rules, list | tuple):
        return None
    pairs: list[tuple[int, str]] = []
    for item in cast("list[Any]", rules):
        if not isinstance(item, Mapping):
            return None
        rule = cast("Mapping[str, Any]", item)
        number = rule.get(key)
        text = rule.get("text")
        if isinstance(number, bool) or not isinstance(number, int) or not isinstance(text, str):
            return None
        pairs.append((number, text.strip()))
    return sorted(pairs, reverse=reverse)


def strip_defaults(options: Mapping[str, Any], defaults: DefaultTexts) -> dict[str, Any]:
    """Drop the text options and rule lists that equal the defaults of the current language.

    A text or a list left at its default is not stored, so it keeps following the language of Home Assistant. A rule
    list is dropped only when the whole list equals the default list (compared in canonical order, texts stripped).
    Numbers, booleans and enums are kept as submitted.

    Args:
        options (Mapping[str, Any]): The options to store.
        defaults (DefaultTexts): The default texts of the language of Home Assistant.

    Returns:
        dict[str, Any]: A new dictionary without the options left at their default.

    """
    reference = default_options(defaults)
    result = dict(options)
    for key in (CONF_TITLE_TEXT, CONF_ONGOING_TEXT, CONF_PAST_TEXT, CONF_MISSED_TEXT):
        if key in result and result[key] == reference[key]:
            del result[key]
    for key, number_key, reverse in (
        (CONF_REMINDERS, "offset", False),
        (CONF_ALL_DAY_REMINDERS, "days", True),
    ):
        if key not in result:
            continue
        stored = _canonical_rules(result[key], number_key, reverse=reverse)
        if stored is not None and stored == _canonical_rules(reference[key], number_key, reverse=reverse):
            del result[key]
    return result


@dataclass(frozen=True, slots=True)
class CalendarEventData:  # pylint: disable=too-many-instance-attributes
    """An event of the calendar.

    Attributes:
        summary (str): Title of the event.
        start (datetime): Start, aware; for an all-day event, local midnight of the start date.
        end (datetime): End (exclusive), aware; for an all-day event, local midnight of the end date.
        all_day (bool): Whether the event lasts whole days.
        description (str): Description of the event.
        location (str): Location of the event.
        uid (str | None): Unique id of the event; ``calendar.get_events`` never fills it today.
        recurrence_id (str | None): Recurrence id; ``calendar.get_events`` never fills it today.

    """

    summary: str
    start: datetime
    end: datetime
    all_day: bool
    description: str = ""
    location: str = ""
    uid: str | None = None
    recurrence_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return the snapshot form stored in the Store.

        Returns:
            dict[str, Any]: JSON-compatible; instants in UTC, all-day dates as ``YYYY-MM-DD``; ``uid`` and
            ``recurrence_id`` are present only when set.

        """
        start_text, end_text = self.bounds_text()
        result: dict[str, Any] = {
            "summary": self.summary,
            "description": self.description,
            "location": self.location,
            "start": start_text,
            "end": end_text,
            "all_day": self.all_day,
        }
        if self.uid is not None:
            result["uid"] = self.uid
        if self.recurrence_id is not None:
            result["recurrence_id"] = self.recurrence_id
        return result

    def bounds_text(self) -> tuple[str, str]:
        """Return the text of the start and of the end, as stored and as hashed in the event key.

        Returns:
            tuple[str, str]: The dates (``YYYY-MM-DD``) for an all-day event, else the instants in UTC (ISO 8601).

        """
        if self.all_day:
            return self.start.date().isoformat(), self.end.date().isoformat()
        return self.start.astimezone(UTC).isoformat(), self.end.astimezone(UTC).isoformat()

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], tz: tzinfo) -> CalendarEventData:
        """Rebuild an event from its snapshot form.

        Args:
            data (Mapping[str, Any]): The dictionary produced by ``to_dict``.
            tz (tzinfo): The time zone of Home Assistant, used to rebuild all-day events at local midnight.

        Returns:
            CalendarEventData: The event.

        Raises:
            ModelError: The record is structurally invalid.

        """
        all_day = data.get("all_day")
        if not isinstance(all_day, bool):
            msg = "all_day is not a boolean"
            raise ModelError(msg)
        try:
            if all_day:
                start = local_midnight(date.fromisoformat(data["start"]), tz)
                end = local_midnight(date.fromisoformat(data["end"]), tz)
            else:
                start = _aware(datetime.fromisoformat(data["start"]), UTC).astimezone(tz)
                end = _aware(datetime.fromisoformat(data["end"]), UTC).astimezone(tz)
            uid = data.get("uid")
            recurrence_id = data.get("recurrence_id")
            return cls(
                summary=str(data["summary"]),
                start=start,
                end=end,
                all_day=all_day,
                description=str(data.get("description") or ""),
                location=str(data.get("location") or ""),
                uid=None if uid is None else str(uid),
                recurrence_id=None if recurrence_id is None else str(recurrence_id),
            )
        except (KeyError, TypeError, ValueError, AttributeError) as err:
            msg = f"Invalid event record: {err!r}"
            raise ModelError(msg) from err


def local_midnight(day: date, tz: tzinfo) -> datetime:
    """Return midnight of a day in a time zone.

    Args:
        day (date): The day.
        tz (tzinfo): The time zone.

    Returns:
        datetime: Aware midnight.

    """
    return datetime.combine(day, time(0), tzinfo=tz)


def _aware(value: datetime, tz: tzinfo) -> datetime:
    """Return a datetime with a time zone, attaching ``tz`` to a naive one.

    Args:
        value (datetime): A naive or aware datetime.
        tz (tzinfo): The time zone given to a naive datetime.

    Returns:
        datetime: An aware datetime.

    """
    return value if value.tzinfo is not None else value.replace(tzinfo=tz)


def event_from_response_item(item: Mapping[str, Any], tz: tzinfo) -> CalendarEventData | None:
    """Turn one event of the ``calendar.get_events`` response into an event.

    This is the one place that holds the hypotheses about the format of the response (date versus datetime strings,
    status value, absent ``uid``): change it here if a real calendar answers differently.

    Args:
        item (Mapping[str, Any]): One element of the ``events`` list.
        tz (tzinfo): The time zone of Home Assistant, used for all-day events and naive datetimes.

    Returns:
        CalendarEventData | None: The event, or None if cancelled, without usable start or end, or mixing date and datetime.

    """
    status = str(item.get("status") or "").upper()
    if status == "CANCELLED":
        return None
    start_raw = item.get("start")
    end_raw = item.get("end")
    if not isinstance(start_raw, str) or not isinstance(end_raw, str):
        return None

    start_is_date = len(start_raw) == _ISO_DATE_LEN and "T" not in start_raw
    end_is_date = len(end_raw) == _ISO_DATE_LEN and "T" not in end_raw
    if start_is_date != end_is_date:
        return None

    try:
        if start_is_date:
            start_date = date.fromisoformat(start_raw)
            end_date = date.fromisoformat(end_raw)
            if end_date <= start_date:
                end_date = start_date + timedelta(days=1)
            start = local_midnight(start_date, tz)
            end = local_midnight(end_date, tz)
        else:
            start = _aware(datetime.fromisoformat(start_raw), tz)
            end = _aware(datetime.fromisoformat(end_raw), tz)
    except ValueError:
        return None

    uid = item.get("uid")
    recurrence_id = item.get("recurrence_id")
    return CalendarEventData(
        summary=str(item.get("summary") or "")[:EVENT_FIELD_MAX_LEN],
        start=start,
        end=end,
        all_day=start_is_date,
        description=str(item.get("description") or "")[:EVENT_FIELD_MAX_LEN],
        location=str(item.get("location") or "")[:EVENT_FIELD_MAX_LEN],
        uid=str(uid) if uid else None,
        recurrence_id=str(recurrence_id) if recurrence_id else None,
    )


def parse_get_events_response(response: Mapping[str, Any], entity_id: str, tz: tzinfo) -> list[CalendarEventData]:
    """Parse the response of ``calendar.get_events``.

    The response is keyed by entity id: ``{"calendar.x": {"events": [...]}}``. A malformed event is skipped.

    Args:
        response (Mapping[str, Any]): The response data of the action.
        entity_id (str): The calendar entity that was read.
        tz (tzinfo): The time zone of Home Assistant.

    Returns:
        list[CalendarEventData]: The events, in the order of the response.

    Raises:
        ModelError: The response has no entry for ``entity_id`` or its ``events`` is not a list.

    """
    try:
        events = response[entity_id]["events"]
    except (KeyError, TypeError) as err:
        msg = f"The response has no events for {entity_id}"
        raise ModelError(msg) from err
    if not isinstance(events, list):
        msg = f"The events of {entity_id} are not a list"
        raise ModelError(msg)

    result: list[CalendarEventData] = []
    for item in cast("list[Any]", events):
        event = event_from_response_item(cast("Mapping[str, Any]", item), tz) if isinstance(item, Mapping) else None
        if event is None:
            _LOGGER.debug("Skipping an event of %s that cannot be used: %r", entity_id, cast("Any", item))
            continue
        result.append(event)
    return result


def event_key(calendar_entity_id: str, event: CalendarEventData) -> str:
    """Return the key that identifies an event.

    With a ``uid`` the key is built from the uid and recurrence id; otherwise it is a fingerprint of the start, the end
    and the title (so a change of title or time gives a new key). All-day events use their dates, so a change of the
    time zone of Home Assistant does not re-key them.

    Args:
        calendar_entity_id (str): The calendar entity the event comes from.
        event (CalendarEventData): The event.

    Returns:
        str: 16 hexadecimal characters.

    """
    start_text, end_text = event.bounds_text()
    if event.uid:
        material = f"{calendar_entity_id}|uid|{event.uid}|{event.recurrence_id or ''}|{start_text}|{end_text}"
    else:
        material = f"{calendar_entity_id}|fp|{start_text}|{end_text}|{event.summary}"
    return hashlib.sha256(material.encode()).hexdigest()[:16]


@dataclass(frozen=True, slots=True)
class Step:
    """A planned notification of an event.

    Attributes:
        event_key (str): Key of the event.
        step_id (str): Identifier of the step, e.g. ``o-15`` or ``d1``.
        is_start (bool): Whether this is the start step (``o0`` or ``d0``).
        notify_at (datetime): When the step is due.
        expire_at (datetime): When the step stops being sent.
        event (CalendarEventData): The event.

    """

    event_key: str
    step_id: str
    is_start: bool
    notify_at: datetime
    expire_at: datetime
    event: CalendarEventData


@dataclass(slots=True)
class PendingItem:  # pylint: disable=too-many-instance-attributes
    """A step waiting to be sent to one recipient.

    Attributes:
        event_key (str): Key of the event.
        step_id (str): Identifier of the step.
        recipient (str): The notify entity to send to.
        notify_at (datetime): When the step became due.
        expire_at (datetime): When the item stops being sent.
        event (CalendarEventData): Copy of the event, refreshed on each successful read.
        created_at (datetime): When the item was queued.
        attempts (int): Failed attempts so far.
        last_error (str | None): Message of the last failure.
        last_attempt_at (datetime | None): When the last attempt was made.

    """

    event_key: str
    step_id: str
    recipient: str
    notify_at: datetime
    expire_at: datetime
    event: CalendarEventData
    created_at: datetime
    attempts: int = 0
    last_error: str | None = None
    last_attempt_at: datetime | None = None

    @property
    def key(self) -> ItemKey:
        """Return the key of the item.

        Returns:
            ItemKey: ``(event_key, step_id, recipient)``.

        """
        return (self.event_key, self.step_id, self.recipient)


@dataclass(slots=True)
class MissedNotice:  # pylint: disable=too-many-instance-attributes
    """A "could not be notified" notice waiting to be sent to one recipient.

    Attributes:
        event_key (str): Key of the event.
        step_id (str): The start step that expired (``o0`` or ``d0``).
        recipient (str): The notify entity to send to.
        event (CalendarEventData): The event.
        created_at (datetime): When the notice was created.
        expire_at (datetime): When the notice stops being sent: ``created_at`` plus the missed expiry.
        is_fallback (bool): True when the recipient is a fallback recipient.
        missed_by (tuple[str, ...]): Recipients who missed the start step; rendered by ``{missed_by}``.
        attempts (int): Failed attempts so far.
        last_error (str | None): Message of the last failure.
        last_attempt_at (datetime | None): When the last attempt was made.

    """

    event_key: str
    step_id: str
    recipient: str
    event: CalendarEventData
    created_at: datetime
    expire_at: datetime
    is_fallback: bool
    missed_by: tuple[str, ...] = ()
    attempts: int = 0
    last_error: str | None = None
    last_attempt_at: datetime | None = None

    @property
    def key(self) -> ItemKey:
        """Return the key of the notice.

        Returns:
            ItemKey: ``(event_key, step_id, recipient)``.

        """
        return (self.event_key, self.step_id, self.recipient)


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    """What became of a step for one recipient; it prevents the step from being planned again.

    Attributes:
        event_key (str): Key of the event.
        step_id (str): Identifier of the step.
        recipient (str): The notify entity.
        outcome (Outcome): How the step ended.
        at (datetime): When it ended.
        purge_after (datetime): When the entry can be forgotten: the step's ``expire_at`` plus the retention.

    """

    event_key: str
    step_id: str
    recipient: str
    outcome: Outcome
    at: datetime
    purge_after: datetime

    @property
    def key(self) -> ItemKey:
        """Return the key of the entry.

        Returns:
            ItemKey: ``(event_key, step_id, recipient)``.

        """
        return (self.event_key, self.step_id, self.recipient)


@dataclass(frozen=True, slots=True)
class ErrorInfo:
    """The last failed send.

    Attributes:
        at (datetime): When it failed.
        recipient (str): The notify entity.
        step_id (str): Identifier of the step.
        event_key (str): Key of the event.
        event_name (str): Title of the event.
        message (str): The error message.

    """

    at: datetime
    recipient: str
    step_id: str
    event_key: str
    event_name: str
    message: str


@dataclass(frozen=True, slots=True)
class SuccessInfo:
    """The last successful send.

    Attributes:
        at (datetime): When it was sent.
        recipient (str): The notify entity.
        step_id (str): Identifier of the step.
        event_key (str): Key of the event.
        event_name (str): Title of the event.

    """

    at: datetime
    recipient: str
    step_id: str
    event_key: str
    event_name: str


def _dt_to_str(value: datetime | None) -> str | None:
    """Return a datetime as an ISO 8601 string in UTC.

    Args:
        value (datetime | None): An aware datetime, or None.

    Returns:
        str | None: The string, or None when ``value`` is None.

    """
    return None if value is None else value.astimezone(UTC).isoformat()


def _dt_from_str(value: Any) -> datetime:
    """Parse an ISO 8601 string; a naive result is taken as UTC.

    Args:
        value (Any): The stored string.

    Returns:
        datetime: An aware datetime.

    Raises:
        ModelError: The value is not an ISO 8601 string.

    """
    if not isinstance(value, str):
        msg = f"Not a datetime: {value!r}"
        raise ModelError(msg)
    try:
        return _aware(datetime.fromisoformat(value), UTC)
    except ValueError as err:
        msg = f"Not a datetime: {value!r}"
        raise ModelError(msg) from err


def _optional_dt_from_str(value: Any) -> datetime | None:
    """Parse an optional ISO 8601 string.

    Args:
        value (Any): The stored string, or None.

    Returns:
        datetime | None: The datetime, or None when ``value`` is None.

    """
    return None if value is None else _dt_from_str(value)


def _optional_str(value: Any) -> str | None:
    """Return a stored optional string.

    Args:
        value (Any): The stored value.

    Returns:
        str | None: The string, or None when ``value`` is None.

    """
    return None if value is None else str(value)


def _attempts(value: Any) -> int:
    """Return a stored number of attempts.

    Args:
        value (Any): The stored value.

    Returns:
        int: The number, 0 when absent or malformed.

    """
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _pending_to_dict(item: PendingItem) -> dict[str, Any]:
    """Return the stored form of a pending item.

    Args:
        item (PendingItem): The item.

    Returns:
        dict[str, Any]: JSON-compatible dictionary.

    """
    return {
        "event_key": item.event_key,
        "step_id": item.step_id,
        "recipient": item.recipient,
        "notify_at": _dt_to_str(item.notify_at),
        "expire_at": _dt_to_str(item.expire_at),
        "created_at": _dt_to_str(item.created_at),
        "attempts": item.attempts,
        "last_error": item.last_error,
        "last_attempt_at": _dt_to_str(item.last_attempt_at),
        "event": item.event.to_dict(),
    }


def _pending_from_dict(data: Mapping[str, Any], tz: tzinfo) -> PendingItem:
    """Rebuild a pending item.

    Args:
        data (Mapping[str, Any]): The stored dictionary.
        tz (tzinfo): The time zone of Home Assistant.

    Returns:
        PendingItem: The item.

    Raises:
        ModelError: The record is structurally invalid.

    """
    try:
        return PendingItem(
            event_key=str(data["event_key"]),
            step_id=str(data["step_id"]),
            recipient=str(data["recipient"]),
            notify_at=_dt_from_str(data["notify_at"]),
            expire_at=_dt_from_str(data["expire_at"]),
            event=CalendarEventData.from_dict(data["event"], tz),
            created_at=_dt_from_str(data["created_at"]),
            attempts=_attempts(data.get("attempts")),
            last_error=_optional_str(data.get("last_error")),
            last_attempt_at=_optional_dt_from_str(data.get("last_attempt_at")),
        )
    except (KeyError, TypeError) as err:
        msg = f"Invalid pending record: {err!r}"
        raise ModelError(msg) from err


def _missed_to_dict(notice: MissedNotice) -> dict[str, Any]:
    """Return the stored form of a "missed" notice.

    Args:
        notice (MissedNotice): The notice.

    Returns:
        dict[str, Any]: JSON-compatible dictionary.

    """
    return {
        "event_key": notice.event_key,
        "step_id": notice.step_id,
        "recipient": notice.recipient,
        "is_fallback": notice.is_fallback,
        "missed_by": list(notice.missed_by),
        "created_at": _dt_to_str(notice.created_at),
        "expire_at": _dt_to_str(notice.expire_at),
        "attempts": notice.attempts,
        "last_error": notice.last_error,
        "last_attempt_at": _dt_to_str(notice.last_attempt_at),
        "event": notice.event.to_dict(),
    }


def _missed_from_dict(data: Mapping[str, Any], tz: tzinfo) -> MissedNotice:
    """Rebuild a "missed" notice.

    Args:
        data (Mapping[str, Any]): The stored dictionary.
        tz (tzinfo): The time zone of Home Assistant.

    Returns:
        MissedNotice: The notice.

    Raises:
        ModelError: The record is structurally invalid.

    """
    try:
        recipient = str(data["recipient"])
        missed_by = data.get("missed_by")
        return MissedNotice(
            event_key=str(data["event_key"]),
            step_id=str(data["step_id"]),
            recipient=recipient,
            event=CalendarEventData.from_dict(data["event"], tz),
            created_at=_dt_from_str(data["created_at"]),
            expire_at=_dt_from_str(data["expire_at"]),
            is_fallback=bool(data.get("is_fallback", False)),
            missed_by=_as_names(missed_by) if missed_by else (recipient,),
            attempts=_attempts(data.get("attempts")),
            last_error=_optional_str(data.get("last_error")),
            last_attempt_at=_optional_dt_from_str(data.get("last_attempt_at")),
        )
    except (KeyError, TypeError) as err:
        msg = f"Invalid missed-notice record: {err!r}"
        raise ModelError(msg) from err


def _ledger_to_dict(entry: LedgerEntry) -> dict[str, Any]:
    """Return the stored form of a ledger entry.

    Args:
        entry (LedgerEntry): The entry.

    Returns:
        dict[str, Any]: JSON-compatible dictionary.

    """
    return {
        "event_key": entry.event_key,
        "step_id": entry.step_id,
        "recipient": entry.recipient,
        "outcome": entry.outcome.value,
        "at": _dt_to_str(entry.at),
        "purge_after": _dt_to_str(entry.purge_after),
    }


def _ledger_from_dict(data: Mapping[str, Any]) -> LedgerEntry:
    """Rebuild a ledger entry.

    Args:
        data (Mapping[str, Any]): The stored dictionary.

    Returns:
        LedgerEntry: The entry.

    Raises:
        ModelError: The record is structurally invalid.

    """
    try:
        return LedgerEntry(
            event_key=str(data["event_key"]),
            step_id=str(data["step_id"]),
            recipient=str(data["recipient"]),
            outcome=Outcome(data["outcome"]),
            at=_dt_from_str(data["at"]),
            purge_after=_dt_from_str(data["purge_after"]),
        )
    except (KeyError, TypeError, ValueError) as err:
        msg = f"Invalid ledger record: {err!r}"
        raise ModelError(msg) from err


def _send_info_to_dict(info: ErrorInfo | SuccessInfo) -> dict[str, Any]:
    """Return the stored fields shared by the last error and the last success.

    Args:
        info (ErrorInfo | SuccessInfo): The record.

    Returns:
        dict[str, Any]: JSON-compatible dictionary.

    """
    return {
        "at": _dt_to_str(info.at),
        "recipient": info.recipient,
        "step_id": info.step_id,
        "event_key": info.event_key,
        "event_name": info.event_name,
    }


def _error_info_to_dict(info: ErrorInfo) -> dict[str, Any]:
    """Return the stored form of the last error.

    Args:
        info (ErrorInfo): The error.

    Returns:
        dict[str, Any]: JSON-compatible dictionary.

    """
    return {**_send_info_to_dict(info), "message": info.message}


def _success_info_to_dict(info: SuccessInfo) -> dict[str, Any]:
    """Return the stored form of the last success.

    Args:
        info (SuccessInfo): The success.

    Returns:
        dict[str, Any]: JSON-compatible dictionary.

    """
    return _send_info_to_dict(info)


def _send_info_fields(data: Mapping[str, Any]) -> dict[str, Any]:
    """Read the stored fields shared by the last error and the last success.

    Args:
        data (Mapping[str, Any]): The stored dictionary.

    Returns:
        dict[str, Any]: Keyword arguments common to ``ErrorInfo`` and ``SuccessInfo``.

    """
    return {
        "at": _dt_from_str(data["at"]),
        "recipient": str(data["recipient"]),
        "step_id": str(data["step_id"]),
        "event_key": str(data["event_key"]),
        "event_name": str(data["event_name"]),
    }


def _error_info_from_dict(data: Mapping[str, Any]) -> ErrorInfo:
    """Rebuild the last error.

    Args:
        data (Mapping[str, Any]): The stored dictionary.

    Returns:
        ErrorInfo: The error.

    Raises:
        ModelError: The record is structurally invalid.

    """
    try:
        return ErrorInfo(**_send_info_fields(data), message=str(data["message"]))
    except (KeyError, TypeError) as err:
        msg = f"Invalid last_error record: {err!r}"
        raise ModelError(msg) from err


def _success_info_from_dict(data: Mapping[str, Any]) -> SuccessInfo:
    """Rebuild the last success.

    Args:
        data (Mapping[str, Any]): The stored dictionary.

    Returns:
        SuccessInfo: The success.

    Raises:
        ModelError: The record is structurally invalid.

    """
    try:
        return SuccessInfo(**_send_info_fields(data))
    except (KeyError, TypeError) as err:
        msg = f"Invalid last_success record: {err!r}"
        raise ModelError(msg) from err


def _records(data: Mapping[str, Any], name: str) -> Iterable[Any]:
    """Return the records of one list of the stored state.

    Args:
        data (Mapping[str, Any]): The stored state.
        name (str): ``pending``, ``missed`` or ``ledger``.

    Returns:
        Iterable[Any]: The records; empty when the list is absent or not a list.

    """
    records = data.get(name)
    if records is None:
        return ()
    if not isinstance(records, list):
        _LOGGER.warning("Ignoring the stored %s: not a list", name)
        return ()
    return cast("list[Any]", records)


def _tolerant[T](label: str, parser: Callable[..., T], *args: Any) -> T | None:
    """Parse one stored value, logging a warning instead of raising.

    Args:
        label (str): What is parsed, for the warning.
        parser (Callable[..., T]): The parsing function; it raises ``ModelError`` on an invalid record.
        *args (Any): The arguments of ``parser``.

    Returns:
        T | None: The parsed value, or None when the value is absent or unreadable.

    """
    if args[0] is None:
        return None
    try:
        return parser(*args)
    except (ModelError, AttributeError) as err:
        _LOGGER.warning("Dropping an unreadable %s: %s", label, err)
        return None


def _tolerant_all[T](label: str, records: Iterable[Any], parser: Callable[..., T], *args: Any) -> list[T]:
    """Parse a list of stored records, dropping the unreadable ones with a warning.

    Args:
        label (str): What is parsed, for the warnings.
        records (Iterable[Any]): The stored records.
        parser (Callable[..., T]): The parsing function, called as ``parser(record, *args)``.
        *args (Any): The arguments of ``parser`` after the record.

    Returns:
        list[T]: The records that could be parsed.

    """
    parsed: list[T] = []
    for record in records:
        item = _tolerant(label, parser, record, *args)
        if item is not None:
            parsed.append(item)
    return parsed


@dataclass(slots=True)
class NotifierState:
    """The persisted state of a notifier.

    Attributes:
        pending (dict[ItemKey, PendingItem]): Steps waiting to be sent.
        missed (dict[ItemKey, MissedNotice]): "Missed" notices waiting to be sent.
        ledger (dict[ItemKey, LedgerEntry]): What became of past steps.
        last_scan_at (datetime | None): Last pass whose calendar read succeeded.
        last_pass_at (datetime | None): Last pass.
        last_error (ErrorInfo | None): Last failed send.
        last_success (SuccessInfo | None): Last successful send.

    """

    pending: dict[ItemKey, PendingItem]
    missed: dict[ItemKey, MissedNotice]
    ledger: dict[ItemKey, LedgerEntry]
    last_scan_at: datetime | None
    last_pass_at: datetime | None
    last_error: ErrorInfo | None
    last_success: SuccessInfo | None

    def to_dict(self) -> dict[str, Any]:
        """Return the form stored in the Store (schema v1).

        Returns:
            dict[str, Any]: JSON-compatible dictionary.

        """
        return {
            "meta": {
                "last_scan_at": _dt_to_str(self.last_scan_at),
                "last_pass_at": _dt_to_str(self.last_pass_at),
            },
            "pending": [_pending_to_dict(self.pending[key]) for key in sorted(self.pending)],
            "missed": [_missed_to_dict(self.missed[key]) for key in sorted(self.missed)],
            "ledger": [_ledger_to_dict(self.ledger[key]) for key in sorted(self.ledger)],
            "last_error": None if self.last_error is None else _error_info_to_dict(self.last_error),
            "last_success": None if self.last_success is None else _success_info_to_dict(self.last_success),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], tz: tzinfo) -> NotifierState:
        """Rebuild the state from its stored form.

        Tolerant: a record that cannot be parsed is dropped with a warning, so one bad record never loses the rest.

        Args:
            data (Mapping[str, Any]): The dictionary produced by ``to_dict``.
            tz (tzinfo): The time zone of Home Assistant.

        Returns:
            NotifierState: The state.

        """
        state = cls.empty()
        meta = data.get("meta")
        if isinstance(meta, Mapping):
            meta_map = cast("Mapping[str, Any]", meta)
            state.last_scan_at = _tolerant("last_scan_at", _optional_dt_from_str, meta_map.get("last_scan_at"))
            state.last_pass_at = _tolerant("last_pass_at", _optional_dt_from_str, meta_map.get("last_pass_at"))

        for item in _tolerant_all("pending record", _records(data, "pending"), _pending_from_dict, tz):
            state.pending[item.key] = item
        for notice in _tolerant_all("missed-notice record", _records(data, "missed"), _missed_from_dict, tz):
            state.missed[notice.key] = notice
        for entry in _tolerant_all("ledger record", _records(data, "ledger"), _ledger_from_dict):
            state.ledger[entry.key] = entry

        state.last_error = _tolerant("last_error", _error_info_from_dict, data.get("last_error"))
        state.last_success = _tolerant("last_success", _success_info_from_dict, data.get("last_success"))
        return state

    @classmethod
    def empty(cls) -> NotifierState:
        """Return a state with nothing in it.

        Returns:
            NotifierState: The empty state.

        """
        return cls(
            pending={},
            missed={},
            ledger={},
            last_scan_at=None,
            last_pass_at=None,
            last_error=None,
            last_success=None,
        )
