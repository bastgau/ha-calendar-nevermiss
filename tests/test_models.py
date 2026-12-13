"""Tests of the data models: rules, configuration, events, event key and persisted state."""

from datetime import UTC, date, datetime, time, timedelta
import logging
from typing import Any

from custom_components.calendar_nevermiss.const import (
    CONF_ALL_DAY_IGNORED_LOG,
    CONF_ALL_DAY_MODE,
    CONF_ALL_DAY_REMINDERS,
    CONF_ALL_DAY_TIME,
    CONF_CALENDAR_ENTITY,
    CONF_EXPIRY_MINUTES,
    CONF_FALLBACK_RECIPIENTS,
    CONF_GROUP,
    CONF_MISSED_ENABLED,
    CONF_MISSED_EXPIRY_MINUTES,
    CONF_MISSED_TEXT,
    CONF_ONGOING_TEXT,
    CONF_PAST_TEXT,
    CONF_RECIPIENTS,
    CONF_REMINDERS,
    CONF_TIMED_IGNORED_LOG,
    CONF_TIMED_MODE,
    CONF_TITLE_TEXT,
    DAYS_MAX,
    DEFAULT_TITLE_TEXT,
    EVENT_FIELD_MAX_LEN,
    MISSING_TEXT_FALLBACK,
    OFFSET_MIN,
    TEST_LABEL_KEYS,
    KindMode,
    Outcome,
)
from custom_components.calendar_nevermiss.models import (
    STEP_ALL_DAY,
    STEP_TIMED,
    AllDayRule,
    CalendarEventData,
    DefaultTexts,
    ErrorInfo,
    LedgerEntry,
    MissedNotice,
    ModelError,
    NotifierConfig,
    NotifierState,
    PendingItem,
    ReminderRule,
    SampleLabels,
    SuccessInfo,
    default_options,
    event_from_response_item,
    event_key,
    parse_get_events_response,
    parse_step_id,
    recipient_ids,
    step_kind,
    strip_defaults,
)
from custom_components.calendar_nevermiss.titles import Replacement, TitleRules
import pytest

from .helpers import CALENDAR, DEFAULT_TEXTS, TZ, load_fixture, make_config, make_event

ENTRY_DATA = {CONF_CALENDAR_ENTITY: CALENDAR}
NOW = datetime(2027, 3, 10, 12, 0, tzinfo=UTC)


def _translations(**overrides: str) -> dict[str, str]:
    """Return flat translations holding every default text, some replaced or removed."""
    values = {
        "default_reminder_before": "before",
        "default_reminder_start": "start",
        "default_all_day_before": "day before",
        "default_all_day_start": "day start",
        "default_ongoing": "ongoing",
        "default_past": "past",
        "default_missed": "missed",
        "test_notification_title": "title",
        "test_notification_message": "message",
    }
    values.update(overrides)
    return {f"component.calendar_nevermiss.common.{key}": value for key, value in values.items()}


# --- rules and durations ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("offset", "step_id"),
    [(-15, "o-15"), (0, "o0"), (30, "o30"), (-10080, "o-10080")],
)
def test_reminder_rule_step_id(offset: int, step_id: str) -> None:
    """A timed rule produces the step ``o<offset>``."""
    assert ReminderRule(offset, "text").step_id == step_id


@pytest.mark.parametrize(("days", "step_id"), [(0, "d0"), (1, "d1"), (7, "d7")])
def test_all_day_rule_step_id(days: int, step_id: str) -> None:
    """An all-day rule produces the step ``d<days>``."""
    assert AllDayRule(days, "text").step_id == step_id


@pytest.mark.parametrize(("expiry", "missed_expiry"), [(30, 1440), (6, 10080), (90, 45)])
def test_expiries_are_durations_of_the_stored_minutes(expiry: int, missed_expiry: int) -> None:
    """``expiry`` and ``missed_expiry`` are the stored minutes as durations."""
    options = {CONF_EXPIRY_MINUTES: expiry, CONF_MISSED_EXPIRY_MINUTES: missed_expiry}

    config = NotifierConfig.from_entry(ENTRY_DATA, options, DEFAULT_TEXTS)

    assert config.expiry == timedelta(minutes=expiry)
    assert config.missed_expiry == timedelta(minutes=missed_expiry)


# --- default texts ---------------------------------------------------------------------------------------------------


def test_default_texts_from_translations() -> None:
    """Every default text is read from ``component.<domain>.common.<key>``."""
    texts = DefaultTexts.from_translations(_translations(), "calendar_nevermiss")

    assert texts == DefaultTexts(
        reminder_before="before",
        reminder_start="start",
        all_day_before="day before",
        all_day_start="day start",
        ongoing="ongoing",
        past="past",
        missed="missed",
        test_title="title",
        test_message="message",
    )


def test_default_texts_missing_key_uses_fallback() -> None:
    """A key absent from the translations is replaced by the fallback text, the others are kept."""
    flat = _translations()
    del flat["component.calendar_nevermiss.common.default_past"]

    texts = DefaultTexts.from_translations(flat, "calendar_nevermiss")

    assert texts.past == MISSING_TEXT_FALLBACK
    assert texts.missed == "missed"


def test_default_texts_other_domain_ignored() -> None:
    """Translations of another domain are not read."""
    texts = DefaultTexts.from_translations(_translations(), "other")

    assert texts.reminder_start == MISSING_TEXT_FALLBACK


def _label_translations() -> dict[str, str]:
    """Return flat translations holding every word of the test page."""
    return {f"component.calendar_nevermiss.common.{key}": f"word {key}" for key in TEST_LABEL_KEYS}


def test_sample_labels_from_translations() -> None:
    """Every word of the test page is read from ``component.<domain>.common.<key>``, into its own field."""
    labels = SampleLabels.from_translations(_label_translations(), "calendar_nevermiss")

    assert labels == SampleLabels(
        event_name="word test_event_name",
        timed_before="word test_label_timed_before",
        timed_start="word test_label_timed_start",
        timed_after="word test_label_timed_after",
        all_day_before="word test_label_all_day_before",
        all_day_same_day="word test_label_all_day_same_day",
        missed="word test_label_missed",
        back="word test_label_back",
    )


def test_sample_labels_missing_key_is_the_key_name() -> None:
    """A key absent from the translations is replaced by its own name, the others are kept."""
    flat = _label_translations()
    del flat["component.calendar_nevermiss.common.test_label_missed"]

    labels = SampleLabels.from_translations(flat, "calendar_nevermiss")

    assert labels.missed == "test_label_missed"
    assert labels.back == "word test_label_back"


def test_sample_labels_other_domain_ignored() -> None:
    """Translations of another domain are not read."""
    labels = SampleLabels.from_translations(_label_translations(), "other")

    assert labels.event_name == "test_event_name"


# --- NotifierConfig.from_entry ---------------------------------------------------------------------------------------


def test_from_entry_defaults() -> None:
    """With no option, numbers come from the constants and texts from the default texts."""
    config = NotifierConfig.from_entry(ENTRY_DATA, {}, DEFAULT_TEXTS)

    assert config.calendar_entity_id == CALENDAR
    assert not config.recipients
    assert not config.fallback_recipients
    assert config.reminders == (
        ReminderRule(-15, DEFAULT_TEXTS.reminder_before),
        ReminderRule(0, DEFAULT_TEXTS.reminder_start),
    )
    assert config.all_day_reminders == (
        AllDayRule(1, DEFAULT_TEXTS.all_day_before),
        AllDayRule(0, DEFAULT_TEXTS.all_day_start),
    )
    assert config.timed_mode == KindMode.NOTIFY
    assert config.timed_ignored_log is False
    assert config.all_day_mode == KindMode.NOTIFY
    assert config.all_day_ignored_log is False
    assert config.all_day_time == time(8, 0)
    assert config.expiry_minutes == 30
    assert config.missed_expiry_minutes == 1440
    assert config.expiry == timedelta(minutes=30)
    assert config.missed_expiry == timedelta(hours=24)
    assert config.missed_enabled is True
    assert config.group is False
    assert config.title_text == DEFAULT_TITLE_TEXT
    assert config.ongoing_text == DEFAULT_TEXTS.ongoing
    assert config.past_text == DEFAULT_TEXTS.past
    assert config.missed_text == DEFAULT_TEXTS.missed


def test_from_entry_stored_options_win() -> None:
    """Every stored option replaces its default; rules are sorted; unknown keys are ignored."""
    options = {
        CONF_RECIPIENTS: ["alice", "bob"],
        CONF_FALLBACK_RECIPIENTS: ["carol"],
        CONF_REMINDERS: [
            {"offset": 30, "text": "later"},
            {"offset": -60, "text": "hour"},
            {"offset": 0, "text": "now"},
        ],
        CONF_TIMED_MODE: "ignore",
        CONF_TIMED_IGNORED_LOG: True,
        CONF_ALL_DAY_MODE: "ignore",
        CONF_ALL_DAY_IGNORED_LOG: True,
        CONF_ALL_DAY_TIME: "07:30:00",
        CONF_ALL_DAY_REMINDERS: [{"days": 0, "text": "today"}, {"days": 3, "text": "in three"}],
        CONF_EXPIRY_MINUTES: 120,
        CONF_MISSED_EXPIRY_MINUTES: 2910,
        CONF_MISSED_ENABLED: False,
        CONF_GROUP: True,
        "catch_up": "all",
        CONF_TITLE_TEXT: "T",
        CONF_ONGOING_TEXT: "O",
        CONF_PAST_TEXT: "P",
        CONF_MISSED_TEXT: "M",
        "expiry_hours": 9,
        "something_else": object(),
    }

    config = NotifierConfig.from_entry(ENTRY_DATA, options, DEFAULT_TEXTS)

    assert config.recipients == ("alice", "bob")
    assert config.fallback_recipients == ("carol",)
    assert [rule.offset for rule in config.reminders] == [-60, 0, 30]
    assert [rule.days for rule in config.all_day_reminders] == [3, 0]
    assert config.timed_mode == KindMode.IGNORE
    assert config.timed_ignored_log is True
    assert config.all_day_mode == KindMode.IGNORE
    assert config.all_day_ignored_log is True
    assert config.all_day_time == time(7, 30)
    assert config.expiry_minutes == 120
    assert config.expiry == timedelta(hours=2)
    assert config.missed_expiry_minutes == 2910
    assert config.missed_enabled is False
    assert config.group is True
    assert (config.title_text, config.ongoing_text, config.past_text, config.missed_text) == ("T", "O", "P", "M")


def test_from_entry_empty_rule_lists_are_kept() -> None:
    """An option stored as an empty list means no rule, not the default rules."""
    config = NotifierConfig.from_entry(ENTRY_DATA, {CONF_REMINDERS: [], CONF_ALL_DAY_REMINDERS: ()}, DEFAULT_TEXTS)

    assert not config.reminders
    assert not config.all_day_reminders


@pytest.mark.parametrize(
    "data", [{}, {CONF_CALENDAR_ENTITY: ""}, {CONF_CALENDAR_ENTITY: None}, {CONF_CALENDAR_ENTITY: 3}]
)
def test_from_entry_missing_calendar(data: dict[str, Any]) -> None:
    """An entry without a usable calendar entity cannot be turned into a configuration."""
    with pytest.raises(ModelError):
        NotifierConfig.from_entry(data, {}, DEFAULT_TEXTS)


def test_from_entry_malformed_rules() -> None:
    """A malformed rule is skipped; a rule without text takes the default text of its kind."""
    options = {
        CONF_REMINDERS: [
            "junk",
            {"offset": "5", "text": "string offset"},
            {"offset": True, "text": "bool offset"},
            {"text": "no offset"},
            {"offset": 10},
            {"offset": 20, "text": 7},
            {"offset": 5, "text": "ok"},
        ],
        CONF_ALL_DAY_REMINDERS: [{"days": 2}, {"days": 1.5, "text": "float"}],
    }

    config = NotifierConfig.from_entry(ENTRY_DATA, options, DEFAULT_TEXTS)

    assert config.reminders == (
        ReminderRule(5, "ok"),
        ReminderRule(10, DEFAULT_TEXTS.reminder_before),
        ReminderRule(20, DEFAULT_TEXTS.reminder_before),
    )
    assert config.all_day_reminders == (AllDayRule(2, DEFAULT_TEXTS.all_day_before),)


@pytest.mark.parametrize("raw", ["not a list", 5, {"offset": 0, "text": "x"}])
def test_from_entry_rules_not_a_list(raw: Any) -> None:
    """A rule option that is not a list gives no rule."""
    config = NotifierConfig.from_entry(ENTRY_DATA, {CONF_REMINDERS: raw}, DEFAULT_TEXTS)

    assert not config.reminders


@pytest.mark.parametrize(
    ("option", "raw", "attribute", "expected"),
    [
        (CONF_RECIPIENTS, "alice", "recipients", ()),
        (CONF_RECIPIENTS, ("alice", 3), "recipients", ("alice",)),
        (CONF_RECIPIENTS, ["Notify.Alice", "bob", "Notify.Alice", ""], "recipients", ("Notify.Alice", "bob")),
        (CONF_FALLBACK_RECIPIENTS, None, "fallback_recipients", ()),
        (CONF_EXPIRY_MINUTES, True, "expiry_minutes", 30),
        (CONF_EXPIRY_MINUTES, "2h", "expiry_minutes", 30),
        (CONF_EXPIRY_MINUTES, 1.5, "expiry_minutes", 30),
        (CONF_MISSED_EXPIRY_MINUTES, None, "missed_expiry_minutes", 1440),
        (CONF_ALL_DAY_MODE, "bogus", "all_day_mode", KindMode.NOTIFY),
        (CONF_ALL_DAY_MODE, None, "all_day_mode", KindMode.NOTIFY),
        (CONF_TIMED_MODE, "bogus", "timed_mode", KindMode.NOTIFY),
        (CONF_TIMED_MODE, 3, "timed_mode", KindMode.NOTIFY),
        (CONF_TIMED_MODE, "ignore", "timed_mode", KindMode.IGNORE),
        (CONF_TIMED_IGNORED_LOG, "yes", "timed_ignored_log", False),
        (CONF_TIMED_IGNORED_LOG, True, "timed_ignored_log", True),
        (CONF_ALL_DAY_IGNORED_LOG, 1, "all_day_ignored_log", False),
        (CONF_ALL_DAY_IGNORED_LOG, True, "all_day_ignored_log", True),
        (CONF_MISSED_ENABLED, "yes", "missed_enabled", True),
        (CONF_GROUP, 1, "group", False),
        (CONF_TITLE_TEXT, 4, "title_text", DEFAULT_TITLE_TEXT),
        (CONF_ALL_DAY_TIME, "25:99", "all_day_time", time(8, 0)),
        (CONF_ALL_DAY_TIME, 800, "all_day_time", time(8, 0)),
        (CONF_ALL_DAY_TIME, time(9, 15), "all_day_time", time(9, 15)),
        (CONF_ALL_DAY_TIME, "06:45", "all_day_time", time(6, 45)),
    ],
)
def test_from_entry_malformed_scalars(option: str, raw: Any, attribute: str, expected: Any) -> None:
    """A malformed scalar option falls back to its default."""
    config = NotifierConfig.from_entry(ENTRY_DATA, {option: raw}, DEFAULT_TEXTS)

    assert getattr(config, attribute) == expected


def test_from_entry_keeps_the_names_as_stored_and_dedupes_them() -> None:
    """The stored names are kept exactly (case and prefix included); duplicates and empty items are dropped."""
    options = {
        CONF_RECIPIENTS: ["Notify.Alice", "bob", "Notify.Alice", ""],
        CONF_FALLBACK_RECIPIENTS: ["carol", "carol", 5, "dave"],
    }

    config = NotifierConfig.from_entry(ENTRY_DATA, options, DEFAULT_TEXTS)

    assert config.recipients == ("Notify.Alice", "bob")
    assert config.fallback_recipients == ("carol", "dave")


def test_from_entry_ignores_a_stored_catch_up() -> None:
    """A stored ``catch_up`` (any value) is an unknown key: the configuration has no such field."""
    for stored in ("all", "latest_only", "bogus"):
        config = NotifierConfig.from_entry(ENTRY_DATA, {"catch_up": stored}, DEFAULT_TEXTS)

        assert config == NotifierConfig.from_entry(ENTRY_DATA, {}, DEFAULT_TEXTS)
        assert not hasattr(config, "catch_up")


def test_from_entry_time_drops_timezone_and_fold() -> None:
    """The all-day time is a naive local time."""
    config = NotifierConfig.from_entry(ENTRY_DATA, {CONF_ALL_DAY_TIME: time(9, 0, tzinfo=UTC, fold=1)}, DEFAULT_TEXTS)

    assert config.all_day_time == time(9, 0)
    assert config.all_day_time.tzinfo is None
    assert config.all_day_time.fold == 0


def test_rule_for() -> None:
    """``rule_for`` finds the timed or the all-day rule of a step, or None."""
    config = NotifierConfig.from_entry(ENTRY_DATA, {}, DEFAULT_TEXTS)

    assert config.rule_for("o-15") == ReminderRule(-15, DEFAULT_TEXTS.reminder_before)
    assert config.rule_for("o0") == ReminderRule(0, DEFAULT_TEXTS.reminder_start)
    assert config.rule_for("d1") == AllDayRule(1, DEFAULT_TEXTS.all_day_before)
    assert config.rule_for("d0") == AllDayRule(0, DEFAULT_TEXTS.all_day_start)
    assert config.rule_for("o99") is None
    assert config.rule_for("d9") is None
    assert config.rule_for("") is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (["a", "b"], ["a", "b"]),
        (["b", "a", "b"], ["b", "a"]),
        (["notify.a", "notify.A", "Notify.a"], ["notify.a", "notify.A", "Notify.a"]),
        (["", "a", None, 1, "b", b"c"], ["a", "b"]),
        ([" a "], [" a "]),
        (("a", "b", "a"), ["a", "b"]),
        ([], []),
        (["", ""], []),
        ("a", []),
        (None, []),
        (5, []),
        ({"a": 1}, []),
        ({"a"}, []),
    ],
)
def test_recipient_ids(raw: Any, expected: list[str]) -> None:
    """Entity ids are kept as they are; empty and non-string items are dropped; duplicates keep the first; non-list gives []."""
    assert recipient_ids(raw) == expected


# --- default_options and strip_defaults ------------------------------------------------------------------------------


def test_default_options() -> None:
    """The default options are in stored form: dictionaries and string values."""
    options = default_options(DEFAULT_TEXTS)

    assert options[CONF_REMINDERS] == [
        {"offset": -15, "text": DEFAULT_TEXTS.reminder_before},
        {"offset": 0, "text": DEFAULT_TEXTS.reminder_start},
    ]
    assert options[CONF_ALL_DAY_REMINDERS] == [
        {"days": 1, "text": DEFAULT_TEXTS.all_day_before},
        {"days": 0, "text": DEFAULT_TEXTS.all_day_start},
    ]
    assert options[CONF_ALL_DAY_MODE] == "notify"
    assert "catch_up" not in options
    assert options[CONF_ALL_DAY_TIME] == "08:00:00"
    assert options[CONF_TIMED_MODE] == "notify"
    assert options[CONF_TIMED_IGNORED_LOG] is False
    assert options[CONF_ALL_DAY_IGNORED_LOG] is False
    assert options[CONF_EXPIRY_MINUTES] == 30
    assert options[CONF_MISSED_EXPIRY_MINUTES] == 1440
    assert options[CONF_MISSED_ENABLED] is True
    assert options[CONF_GROUP] is False
    assert not options[CONF_RECIPIENTS]
    assert not options[CONF_FALLBACK_RECIPIENTS]
    assert options[CONF_TITLE_TEXT] == DEFAULT_TITLE_TEXT
    assert options[CONF_MISSED_TEXT] == DEFAULT_TEXTS.missed


def test_default_options_round_trip_through_from_entry() -> None:
    """A configuration built from the default options equals one built from nothing."""
    from_defaults = NotifierConfig.from_entry(ENTRY_DATA, default_options(DEFAULT_TEXTS), DEFAULT_TEXTS)
    from_nothing = NotifierConfig.from_entry(ENTRY_DATA, {}, DEFAULT_TEXTS)

    assert from_defaults == from_nothing


def test_strip_defaults_drops_what_equals_the_defaults() -> None:
    """Texts and rule lists equal to the defaults are dropped; numbers and booleans are kept."""
    options = default_options(DEFAULT_TEXTS)
    options[CONF_RECIPIENTS] = ["alice"]

    stripped = strip_defaults(options, DEFAULT_TEXTS)

    for key in (
        CONF_TITLE_TEXT,
        CONF_ONGOING_TEXT,
        CONF_PAST_TEXT,
        CONF_MISSED_TEXT,
        CONF_REMINDERS,
        CONF_ALL_DAY_REMINDERS,
    ):
        assert key not in stripped
    assert stripped[CONF_RECIPIENTS] == ["alice"]
    assert stripped[CONF_EXPIRY_MINUTES] == 30
    assert stripped[CONF_MISSED_EXPIRY_MINUTES] == 1440
    assert stripped[CONF_TIMED_MODE] == "notify"
    assert stripped[CONF_GROUP] is False
    assert "catch_up" not in stripped
    assert CONF_REMINDERS in options  # the input is not changed


def test_strip_defaults_keeps_edited_texts() -> None:
    """An edited text is kept."""
    options = default_options(DEFAULT_TEXTS)
    options[CONF_MISSED_TEXT] = "Custom {event_name}"
    options[CONF_TITLE_TEXT] = "Custom"

    stripped = strip_defaults(options, DEFAULT_TEXTS)

    assert stripped[CONF_MISSED_TEXT] == "Custom {event_name}"
    assert stripped[CONF_TITLE_TEXT] == "Custom"
    assert CONF_ONGOING_TEXT not in stripped


def test_strip_defaults_compares_lists_in_canonical_order() -> None:
    """The default list written in another order, with padded texts, is still the default."""
    options = {
        CONF_REMINDERS: [
            {"offset": 0, "text": f"  {DEFAULT_TEXTS.reminder_start}  "},
            {"offset": -15, "text": DEFAULT_TEXTS.reminder_before},
        ],
        CONF_ALL_DAY_REMINDERS: [
            {"days": 0, "text": DEFAULT_TEXTS.all_day_start},
            {"days": 1, "text": DEFAULT_TEXTS.all_day_before},
        ],
    }

    assert not strip_defaults(options, DEFAULT_TEXTS)


def test_strip_defaults_keeps_a_list_with_one_edited_rule() -> None:
    """A list is dropped only as a whole: one edited rule keeps the whole list."""
    options = {
        CONF_REMINDERS: [
            {"offset": -15, "text": "Custom"},
            {"offset": 0, "text": DEFAULT_TEXTS.reminder_start},
        ],
        CONF_ALL_DAY_REMINDERS: [{"days": 1, "text": DEFAULT_TEXTS.all_day_before}],
    }

    assert strip_defaults(options, DEFAULT_TEXTS) == options


def test_rules_stored_out_of_bounds_still_load() -> None:
    """The bounds are checked when the options form is saved, not when a stored entry is read.

    An entry saved with the former limits (28 days before, 28 days of all-day lead) keeps working after the limits
    were lowered to 7 days: ``from_entry`` and ``strip_defaults`` neither refuse nor clamp such a rule.
    """
    options = {
        CONF_REMINDERS: [{"offset": -20160, "text": "far"}, {"offset": 0, "text": "now"}],
        CONF_ALL_DAY_REMINDERS: [{"days": 28, "text": "far"}, {"days": 0, "text": "today"}],
    }
    assert OFFSET_MIN > -20160
    assert DAYS_MAX < 28

    config = NotifierConfig.from_entry(ENTRY_DATA, options, DEFAULT_TEXTS)

    assert config.reminders == (ReminderRule(-20160, "far"), ReminderRule(0, "now"))
    assert config.all_day_reminders == (AllDayRule(28, "far"), AllDayRule(0, "today"))
    assert strip_defaults(options, DEFAULT_TEXTS) == options


@pytest.mark.parametrize(
    "rules",
    [
        "junk",
        ["junk"],
        [{"offset": "0", "text": "x"}],
        [{"offset": True, "text": "x"}],
        [{"offset": 0, "text": 3}],
    ],
)
def test_strip_defaults_keeps_malformed_lists(rules: Any) -> None:
    """A list that cannot be compared is left as submitted."""
    options = {CONF_REMINDERS: rules}

    assert strip_defaults(options, DEFAULT_TEXTS) == options


# --- calendar events -------------------------------------------------------------------------------------------------


def test_event_to_dict_and_back_timed() -> None:
    """A timed event is stored in UTC and rebuilt in the time zone of Home Assistant."""
    event = make_event(
        datetime(2027, 3, 10, 9, 0, tzinfo=TZ),
        summary="Dentist",
        description="Card",
        location="Street",
        uid="abc",
        recurrence_id="r1",
    )

    data = event.to_dict()

    assert data["start"] == "2027-03-10T08:00:00+00:00"
    assert data["end"] == "2027-03-10T09:00:00+00:00"
    assert data["uid"] == "abc"
    assert data["recurrence_id"] == "r1"
    assert CalendarEventData.from_dict(data, TZ) == event


def test_event_to_dict_and_back_all_day() -> None:
    """An all-day event is stored as dates and rebuilt at local midnight."""
    event = make_event(date(2027, 3, 15), date(2027, 3, 18), "Conference", all_day=True)

    data = event.to_dict()

    assert data["start"] == "2027-03-15"
    assert data["end"] == "2027-03-18"
    assert "uid" not in data
    assert "recurrence_id" not in data
    rebuilt = CalendarEventData.from_dict(data, TZ)
    assert rebuilt == event
    assert rebuilt.start.hour == 0


def test_event_from_dict_naive_datetime_is_utc() -> None:
    """A stored datetime without offset is taken as UTC."""
    data = {"summary": "x", "start": "2027-03-10T08:00:00", "end": "2027-03-10T09:00:00", "all_day": False}

    event = CalendarEventData.from_dict(data, TZ)

    assert event.start == datetime(2027, 3, 10, 9, 0, tzinfo=TZ)
    assert event.description == ""
    assert event.uid is None


def test_event_from_dict_null_text_fields() -> None:
    """A null description or location becomes an empty text."""
    data = {"summary": "x", "start": "2027-03-10", "end": "2027-03-11", "all_day": True, "description": None}

    event = CalendarEventData.from_dict(data, TZ)

    assert event.description == ""
    assert event.location == ""


@pytest.mark.parametrize(
    "data",
    [
        {"summary": "x", "start": "2027-03-10", "end": "2027-03-11"},
        {"summary": "x", "start": "2027-03-10", "end": "2027-03-11", "all_day": "yes"},
        {"start": "2027-03-10", "end": "2027-03-11", "all_day": True},
        {"summary": "x", "start": "garbage", "end": "2027-03-11", "all_day": True},
        {"summary": "x", "start": "garbage", "end": "2027-03-11T00:00:00", "all_day": False},
        {"summary": "x", "start": 5, "end": "2027-03-11", "all_day": True},
        {"summary": "x", "start": None, "end": None, "all_day": False},
    ],
)
def test_event_from_dict_invalid(data: dict[str, Any]) -> None:
    """A structurally invalid record raises ``ModelError``."""
    with pytest.raises(ModelError):
        CalendarEventData.from_dict(data, TZ)


# --- event_from_response_item ----------------------------------------------------------------------------------------


def test_response_item_timed_with_offset() -> None:
    """A datetime with an offset is kept as it is."""
    item = {
        "summary": "Dentist",
        "start": "2027-03-10T09:00:00+01:00",
        "end": "2027-03-10T10:00:00+01:00",
        "description": "Card",
        "location": "Street",
    }

    event = event_from_response_item(item, TZ)

    assert event == CalendarEventData(
        summary="Dentist",
        start=datetime(2027, 3, 10, 9, 0, tzinfo=TZ),
        end=datetime(2027, 3, 10, 10, 0, tzinfo=TZ),
        all_day=False,
        description="Card",
        location="Street",
    )


def test_response_item_naive_datetime_takes_the_time_zone() -> None:
    """A datetime without offset is local time."""
    event = event_from_response_item({"summary": "x", "start": "2027-07-10T09:00:00", "end": "2027-07-10T10:00:00"}, TZ)

    assert event is not None
    assert event.start.utcoffset() == timedelta(hours=2)
    assert event.start.astimezone(UTC).hour == 7


def test_response_item_all_day() -> None:
    """A date is an all-day event from local midnight to local midnight."""
    event = event_from_response_item({"summary": "Holiday", "start": "2027-03-12", "end": "2027-03-13"}, TZ)

    assert event == make_event(date(2027, 3, 12), date(2027, 3, 13), "Holiday", all_day=True)


@pytest.mark.parametrize("end", ["2027-03-12", "2027-03-11"])
def test_response_item_all_day_end_not_after_start(end: str) -> None:
    """An all-day event whose end is not after its start lasts one day."""
    event = event_from_response_item({"summary": "x", "start": "2027-03-12", "end": end}, TZ)

    assert event is not None
    assert event.end == datetime(2027, 3, 13, 0, 0, tzinfo=TZ)


@pytest.mark.parametrize("status", ["CANCELLED", "cancelled", "Cancelled"])
def test_response_item_cancelled_is_absent(status: str) -> None:
    """A cancelled event counts as absent, whatever the case."""
    item = {"summary": "x", "status": status, "start": "2027-03-12", "end": "2027-03-13"}

    assert event_from_response_item(item, TZ) is None


@pytest.mark.parametrize("status", ["CONFIRMED", "TENTATIVE", None, ""])
def test_response_item_other_status_is_kept(status: str | None) -> None:
    """Any other status keeps the event."""
    item = {"summary": "x", "status": status, "start": "2027-03-12", "end": "2027-03-13"}

    assert event_from_response_item(item, TZ) is not None


@pytest.mark.parametrize(
    "item",
    [
        {"summary": "x"},
        {"summary": "x", "start": "2027-03-12"},
        {"summary": "x", "end": "2027-03-12"},
        {"summary": "x", "start": 20270312, "end": "2027-03-13"},
        {"summary": "x", "start": "2027-03-12", "end": "2027-03-13T10:00:00"},
        {"summary": "x", "start": "2027-03-12T10:00:00", "end": "2027-03-13"},
        {"summary": "x", "start": "2027-13-45", "end": "2027-13-46"},
        {"summary": "x", "start": "2027-03-10Tzz", "end": "2027-03-10T10:00:00"},
    ],
)
def test_response_item_unusable(item: dict[str, Any]) -> None:
    """An item without usable start and end, or mixing date and datetime, is not an event."""
    assert event_from_response_item(item, TZ) is None


def test_response_item_fields_are_truncated() -> None:
    """Summary, description and location are cut to the field limit."""
    long_text = "x" * (EVENT_FIELD_MAX_LEN + 100)
    item = {
        "summary": long_text,
        "description": long_text,
        "location": long_text,
        "start": "2027-03-12",
        "end": "2027-03-13",
    }

    event = event_from_response_item(item, TZ)

    assert event is not None
    assert len(event.summary) == len(event.description) == len(event.location) == EVENT_FIELD_MAX_LEN


def test_response_item_missing_texts_are_empty() -> None:
    """A missing or null summary, description or location is an empty text."""
    event = event_from_response_item({"summary": None, "start": "2027-03-12", "end": "2027-03-13"}, TZ)

    assert event is not None
    assert (event.summary, event.description, event.location) == ("", "", "")


def test_response_item_uid() -> None:
    """``uid`` and ``recurrence_id`` are kept when present and non-empty, otherwise None."""
    item = {"summary": "x", "start": "2027-03-12", "end": "2027-03-13", "uid": "abc", "recurrence_id": "r"}
    with_uid = event_from_response_item(item, TZ)
    empty = event_from_response_item({**item, "uid": "", "recurrence_id": None}, TZ)

    assert with_uid is not None
    assert (with_uid.uid, with_uid.recurrence_id) == ("abc", "r")
    assert empty is not None
    assert (empty.uid, empty.recurrence_id) == (None, None)


# --- parse_get_events_response ---------------------------------------------------------------------------------------


def test_parse_timed_fixture() -> None:
    """The timed fixture gives two timed events, the second in local time."""
    events = parse_get_events_response(load_fixture("get_events_timed.json"), CALENDAR, TZ)

    assert [event.summary for event in events] == ["Dentist", "Team call"]
    assert events[0].description == "Bring the insurance card"
    assert events[0].location == "12 Main Street"
    assert events[1].start == datetime(2027, 3, 11, 14, 0, tzinfo=TZ)
    assert not any(event.all_day for event in events)


def test_parse_all_day_fixture() -> None:
    """The all-day fixture gives single-day, multi-day and zero-length all-day events."""
    events = parse_get_events_response(load_fixture("get_events_all_day.json"), CALENDAR, TZ)

    assert [event.summary for event in events] == ["Public holiday", "Conference", "Zero length"]
    assert all(event.all_day for event in events)
    assert events[1].end - events[1].start == timedelta(days=3)
    assert events[2].end - events[2].start == timedelta(days=1)


def test_parse_malformed_fixture_skips_bad_items(caplog: pytest.LogCaptureFixture) -> None:
    """Items that cannot be used are skipped (and logged), the good one is kept."""
    with caplog.at_level(logging.DEBUG):
        events = parse_get_events_response(load_fixture("get_events_malformed.json"), CALENDAR, TZ)

    assert [event.summary for event in events] == ["Untitled"]
    assert events[0].description == ""
    assert "Skipping an event" in caplog.text


@pytest.mark.parametrize(
    "response",
    [
        {},
        {"calendar.other": {"events": []}},
        {CALENDAR: None},
        {CALENDAR: {}},
        {CALENDAR: {"events": None}},
        {CALENDAR: {"events": "nope"}},
        {CALENDAR: {"events": {"summary": "x"}}},
        {CALENDAR: ["events"]},
    ],
)
def test_parse_response_errors(response: dict[str, Any]) -> None:
    """A response without the entity, or whose events are not a list, raises ``ModelError``."""
    with pytest.raises(ModelError):
        parse_get_events_response(response, CALENDAR, TZ)


def test_parse_empty_events() -> None:
    """A calendar without events gives an empty list."""
    assert not parse_get_events_response({CALENDAR: {"events": []}}, CALENDAR, TZ)


# --- event_key -------------------------------------------------------------------------------------------------------


def test_event_key_is_stable_across_time_zone_representations() -> None:
    """The same instant gives the same key whatever the time zone it is written in."""
    paris = make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ), summary="x")
    utc = make_event(datetime(2027, 3, 10, 8, 0, tzinfo=UTC), summary="x")

    key = event_key(CALENDAR, paris)

    assert key == event_key(CALENDAR, utc)
    assert len(key) == 16
    int(key, 16)


def test_event_key_all_day_ignores_the_time_zone() -> None:
    """An all-day event is keyed by its dates only."""
    base = make_event(date(2027, 3, 12), summary="x", all_day=True)
    other_tz = CalendarEventData(
        summary="x",
        start=datetime(2027, 3, 12, tzinfo=UTC),
        end=datetime(2027, 3, 13, tzinfo=UTC),
        all_day=True,
    )

    assert event_key(CALENDAR, base) == event_key(CALENDAR, other_tz)


@pytest.mark.parametrize(
    "changed",
    [
        make_event(datetime(2027, 3, 10, 9, 5, tzinfo=TZ), datetime(2027, 3, 10, 10, 0, tzinfo=TZ), "x"),
        make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ), datetime(2027, 3, 10, 10, 30, tzinfo=TZ), "x"),
        make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ), datetime(2027, 3, 10, 10, 0, tzinfo=TZ), "y"),
    ],
)
def test_event_key_changes_with_start_end_and_title(changed: CalendarEventData) -> None:
    """A moved, resized or renamed event gets another key."""
    original = make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ), datetime(2027, 3, 10, 10, 0, tzinfo=TZ), "x")

    assert event_key(CALENDAR, original) != event_key(CALENDAR, changed)


def test_event_key_depends_on_the_calendar() -> None:
    """The same event on another calendar has another key."""
    event = make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ))

    assert event_key("calendar.a", event) != event_key("calendar.b", event)


def test_event_key_ignores_description_and_location() -> None:
    """Description and location are not part of the key."""
    start = datetime(2027, 3, 10, 9, 0, tzinfo=TZ)

    assert event_key(CALENDAR, make_event(start, description="a", location="b")) == event_key(
        CALENDAR, make_event(start)
    )


def test_event_key_with_uid() -> None:
    """With a uid, the title does not matter but the uid, the recurrence id and the times do."""
    start = datetime(2027, 3, 10, 9, 0, tzinfo=TZ)
    base = make_event(start, summary="a", uid="u1")

    assert event_key(CALENDAR, base) == event_key(CALENDAR, make_event(start, summary="b", uid="u1"))
    assert event_key(CALENDAR, base) != event_key(CALENDAR, make_event(start, summary="a", uid="u2"))
    assert event_key(CALENDAR, base) != event_key(CALENDAR, make_event(start, summary="a", uid="u1", recurrence_id="r"))
    assert event_key(CALENDAR, base) != event_key(CALENDAR, make_event(start, summary="a"))
    assert event_key(CALENDAR, base) != event_key(
        CALENDAR, make_event(start + timedelta(hours=1), summary="a", uid="u1")
    )


# --- persisted state -------------------------------------------------------------------------------------------------


def _full_state() -> NotifierState:
    """Return a state holding one of everything."""
    event = make_event(
        datetime(2027, 3, 10, 9, 0, tzinfo=TZ), summary="Dentist", description="d", location="l", uid="u"
    )
    all_day = make_event(date(2027, 3, 12), summary="Holiday", all_day=True)
    pending = PendingItem(
        event_key="k1",
        step_id="o-15",
        recipient="alice",
        notify_at=NOW,
        expire_at=NOW + timedelta(minutes=30),
        event=event,
        created_at=NOW,
        attempts=2,
        last_error="boom",
        last_attempt_at=NOW + timedelta(minutes=1),
    )
    pending_all_day = PendingItem(
        event_key="k2",
        step_id="d1",
        recipient="bob",
        notify_at=NOW,
        expire_at=NOW + timedelta(minutes=30),
        event=all_day,
        created_at=NOW,
    )
    notice = MissedNotice(
        event_key="k1",
        step_id="o0",
        recipient="carol",
        event=event,
        created_at=NOW,
        expire_at=NOW + timedelta(hours=24),
        is_fallback=True,
        missed_by=("alice", "bob"),
        attempts=1,
        last_error="x",
        last_attempt_at=NOW,
    )
    ledger = LedgerEntry("k1", "o0", "alice", Outcome.EXPIRED, NOW, NOW + timedelta(days=8))
    return NotifierState(
        pending={pending.key: pending, pending_all_day.key: pending_all_day},
        missed={notice.key: notice},
        ledger={("k1", "o0", "alice"): ledger},
        last_scan_at=NOW,
        last_pass_at=NOW + timedelta(minutes=1),
        last_error=ErrorInfo(NOW, "alice", "o-15", "k1", "Dentist", "boom"),
        last_success=SuccessInfo(NOW, "bob", "d1", "k2", "Holiday"),
    )


def test_state_round_trip() -> None:
    """The state survives ``to_dict`` / ``from_dict`` unchanged."""
    state = _full_state()

    data = state.to_dict()
    rebuilt = NotifierState.from_dict(data, TZ)

    assert rebuilt == state
    assert rebuilt.to_dict() == data


def test_state_round_trip_dismissed_ledger_entry() -> None:
    """A ``dismissed`` ledger entry is stored as text and read back as such."""
    state = _full_state()
    key = ("k9", "o0", "alice")
    state.ledger[key] = LedgerEntry("k9", "o0", "alice", Outcome.DISMISSED, NOW, NOW + timedelta(days=8))

    data = state.to_dict()
    rebuilt = NotifierState.from_dict(data, TZ)

    assert any(record["outcome"] == "dismissed" for record in data["ledger"])
    assert rebuilt.ledger[key].outcome is Outcome.DISMISSED
    assert rebuilt == state


def test_state_to_dict_is_json_ready_and_in_utc() -> None:
    """Instants are ISO strings in UTC and the lists are sorted by key."""
    data = _full_state().to_dict()

    assert data["meta"] == {"last_scan_at": NOW.isoformat(), "last_pass_at": "2027-03-10T12:01:00+00:00"}
    assert [record["event_key"] for record in data["pending"]] == ["k1", "k2"]
    assert data["last_error"]["message"] == "boom"
    assert data["last_success"]["recipient"] == "bob"


def test_empty_state_round_trip() -> None:
    """An empty state is stored with null meta and rebuilt empty."""
    state = NotifierState.empty()

    data = state.to_dict()

    assert data["meta"] == {"last_scan_at": None, "last_pass_at": None}
    assert data["last_error"] is None
    assert data["last_success"] is None
    assert NotifierState.from_dict(data, TZ) == state


@pytest.mark.parametrize(
    "data", [{}, {"meta": None}, {"meta": "junk"}, {"pending": None, "missed": None, "ledger": None}]
)
def test_state_from_dict_tolerates_absent_parts(data: dict[str, Any]) -> None:
    """Absent or unusable sections give an empty state."""
    assert NotifierState.from_dict(data, TZ) == NotifierState.empty()


def test_state_from_dict_ignores_non_list_sections(caplog: pytest.LogCaptureFixture) -> None:
    """A section that is not a list is ignored with a warning."""
    with caplog.at_level(logging.WARNING):
        state = NotifierState.from_dict({"pending": {"a": 1}, "missed": "x", "ledger": 3}, TZ)

    assert state == NotifierState.empty()
    assert "not a list" in caplog.text


def test_state_from_dict_drops_bad_records(caplog: pytest.LogCaptureFixture) -> None:
    """Unreadable records are dropped with a warning; the good ones, and the rest of the state, are kept."""
    data = _full_state().to_dict()
    good_pending = data["pending"][0]
    data["pending"] = [
        good_pending,
        None,
        "junk",
        {"event_key": "x"},
        {**good_pending, "notify_at": "not a date"},
        {**good_pending, "expire_at": 12},
        {**good_pending, "event": "junk"},
        {**good_pending, "event": {"all_day": "maybe"}},
    ]
    good_notice = data["missed"][0]
    data["missed"] = [good_notice, {"recipient": "x"}, {**good_notice, "created_at": "bad"}]
    good_ledger = data["ledger"][0]
    data["ledger"] = [good_ledger, {**good_ledger, "outcome": "bogus"}, {**good_ledger, "at": None}, {"event_key": "k"}]
    data["last_error"] = {"at": "bad"}
    data["last_success"] = {"recipient": "x"}
    data["meta"] = {"last_scan_at": "garbage", "last_pass_at": NOW.isoformat()}

    with caplog.at_level(logging.WARNING):
        state = NotifierState.from_dict(data, TZ)

    assert list(state.pending) == [("k1", "o-15", "alice")]
    assert list(state.missed) == [("k1", "o0", "carol")]
    assert list(state.ledger) == [("k1", "o0", "alice")]
    assert state.last_error is None
    assert state.last_success is None
    assert state.last_scan_at is None
    assert state.last_pass_at == NOW
    assert "Dropping an unreadable" in caplog.text


def test_pending_from_dict_malformed_numbers_and_defaults() -> None:
    """A malformed ``attempts`` becomes 0; absent optional fields become None."""
    data = _full_state().to_dict()
    record = dict(data["pending"][0])
    for attempts in ("3", -1, True, None):
        data["pending"] = [{**record, "attempts": attempts}]
        assert NotifierState.from_dict(data, TZ).pending[("k1", "o-15", "alice")].attempts == 0
    for field in ("attempts", "last_error", "last_attempt_at"):
        record.pop(field)
    data["pending"] = [record]

    item = NotifierState.from_dict(data, TZ).pending[("k1", "o-15", "alice")]

    assert (item.attempts, item.last_error, item.last_attempt_at) == (0, None, None)


def test_missed_from_dict_defaults() -> None:
    """A notice stored without ``missed_by`` or ``is_fallback`` names its own recipient."""
    data = _full_state().to_dict()
    record = {key: value for key, value in data["missed"][0].items() if key not in ("missed_by", "is_fallback")}
    data["missed"] = [
        record,
        {**record, "recipient": "dave", "missed_by": []},
        {**record, "recipient": "erin", "missed_by": "x"},
    ]

    missed = NotifierState.from_dict(data, TZ).missed

    assert missed[("k1", "o0", "carol")].missed_by == ("carol",)
    assert missed[("k1", "o0", "carol")].is_fallback is False
    assert missed[("k1", "o0", "dave")].missed_by == ("dave",)
    assert missed[("k1", "o0", "erin")].missed_by == ()


def test_state_from_dict_naive_instants_are_utc() -> None:
    """A stored instant without offset is read as UTC."""
    state = NotifierState.from_dict({"meta": {"last_scan_at": "2027-03-10T12:00:00"}}, TZ)

    assert state.last_scan_at == NOW


@pytest.mark.parametrize("section", ["last_error", "last_success"])
def test_last_error_and_success_missing_field_are_dropped(section: str) -> None:
    """A last error or success without a required field is dropped."""
    data = _full_state().to_dict()
    del data[section]["recipient"]

    state = NotifierState.from_dict(data, TZ)

    assert getattr(state, section) is None


@pytest.mark.parametrize(
    ("step_id", "expected"),
    [
        ("o-15", ("o", -15)),
        ("o0", ("o", 0)),
        ("d1", ("d", 1)),
        ("o", None),
        ("", None),
        ("x5", None),
        ("oabc", None),
        ("d", None),
    ],
)
def test_parse_step_id_reads_the_grammar_of_the_rules(step_id: str, expected: tuple[str, int] | None) -> None:
    """A step identifier is a kind prefix and an integer; anything else cannot be read."""
    assert parse_step_id(step_id) == expected


@pytest.mark.parametrize(
    ("step_id", "expected"),
    [("o-15", "o"), ("o0", "o"), ("d1", "d"), ("o", "o"), ("", ""), ("x5", "x"), ("oabc", "o"), ("d", "d")],
)
def test_step_kind_is_the_prefix_only(step_id: str, expected: str) -> None:
    """The kind is the first character, whatever follows; an empty identifier has an empty kind."""
    assert step_kind(step_id) == expected


def test_step_ids_of_the_rules_are_read_back() -> None:
    """The identifiers built by the rules are the ones ``parse_step_id`` reads, with the kind constants."""
    assert parse_step_id(ReminderRule(-15, "x").step_id) == (STEP_TIMED, -15)
    assert parse_step_id(AllDayRule(2, "x").step_id) == (STEP_ALL_DAY, 2)


# --- hide events and replace words (revision 17) ---------------------------------------------------------------------


def test_default_options_hold_the_three_empty_title_options() -> None:
    """The hide and replace options exist in the defaults, empty, so that ``save`` keeps them."""
    options = default_options(DEFAULT_TEXTS)

    assert not options["hidden_words"]
    assert options["hidden_pattern"] == ""
    assert not options["replacements"]


def test_strip_defaults_keeps_the_title_options() -> None:
    """The three title options have no language: they are stored as submitted, even when empty."""
    stripped = strip_defaults(default_options(DEFAULT_TEXTS), DEFAULT_TEXTS)

    assert not stripped["hidden_words"]
    assert stripped["hidden_pattern"] == ""
    assert not stripped["replacements"]


def test_from_entry_builds_the_title_rules_from_the_options() -> None:
    """Words are normalised, the pattern is compiled once, replacements keep their order."""
    options = {
        "hidden_words": ["Poubelle", " Évènement "],
        "hidden_pattern": "^golf",
        "replacements": [{"search": " - anniversaire", "replace": ""}, {"search": "a", "replace": "b"}],
    }

    config = NotifierConfig.from_entry(ENTRY_DATA, options, DEFAULT_TEXTS)

    assert config.titles.words == ("poubelle", "evenement")
    assert config.titles.pattern is not None
    assert config.titles.pattern.search("GOLF")
    assert config.titles.replacements == (Replacement(" - anniversaire", ""), Replacement("a", "b"))


def test_from_entry_without_title_options_has_the_empty_rules() -> None:
    """Absent options give the empty rules; so does a configuration built without ``titles``."""
    assert NotifierConfig.from_entry(ENTRY_DATA, {}, DEFAULT_TEXTS).titles == TitleRules()
    assert make_config().titles == TitleRules()
    assert not make_config().titles.is_hidden("anything")
