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
    DEFAULT_TITLE_TEXT,
    EVENT_FIELD_MAX_LEN,
    MISSING_TEXT_FALLBACK,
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
DOMAIN_KEY = "component.calendar_nevermiss.common."


def _from_entry(options: dict[str, Any]) -> NotifierConfig:
    """Return the configuration of an entry holding these options."""
    return NotifierConfig.from_entry(ENTRY_DATA, options, DEFAULT_TEXTS)


# --- rules, step ids and translated texts ----------------------------------------------------------------------------


def test_step_ids_are_built_by_the_rules_and_read_back() -> None:
    """A rule gives the step ``o<offset>`` or ``d<days>``; ``parse_step_id`` and ``step_kind`` read what is readable."""
    assert [ReminderRule(offset, "x").step_id for offset in (-15, 0, 30)] == ["o-15", "o0", "o30"]
    assert [AllDayRule(days, "x").step_id for days in (0, 7)] == ["d0", "d7"]
    assert parse_step_id("o-15") == (STEP_TIMED, -15)
    assert parse_step_id("d1") == (STEP_ALL_DAY, 1)
    assert [parse_step_id(step) for step in ("o", "", "x5", "oabc")] == [None] * 4
    assert [step_kind(step) for step in ("o-15", "d1", "")] == ["o", "d", ""]


def test_default_texts_and_labels_come_from_the_translations_with_a_fallback() -> None:
    """Texts are read from ``component.<domain>.common.<key>``; a missing key or another domain gives the fallback."""
    keys = ("reminder_before", "reminder_start", "all_day_before", "all_day_start", "ongoing", "past", "missed")
    flat = {f"{DOMAIN_KEY}default_{key}": key for key in keys}
    flat[f"{DOMAIN_KEY}test_notification_title"] = "title"
    flat[f"{DOMAIN_KEY}test_notification_message"] = "message"
    del flat[f"{DOMAIN_KEY}default_past"]
    labels = {f"{DOMAIN_KEY}{key}": f"word {key}" for key in TEST_LABEL_KEYS}
    del labels[f"{DOMAIN_KEY}test_label_missed"]

    texts = DefaultTexts.from_translations(flat, "calendar_nevermiss")
    sample = SampleLabels.from_translations(labels, "calendar_nevermiss")

    assert (texts.reminder_before, texts.missed, texts.test_title) == ("reminder_before", "missed", "title")
    assert texts.past == MISSING_TEXT_FALLBACK
    assert DefaultTexts.from_translations(flat, "other").missed == MISSING_TEXT_FALLBACK
    assert (sample.event_name, sample.missed) == ("word test_event_name", "test_label_missed")
    assert SampleLabels.from_translations(labels, "other").event_name == "test_event_name"


# --- NotifierConfig.from_entry ---------------------------------------------------------------------------------------


def test_from_entry_defaults() -> None:
    """With no option, numbers come from the constants and texts from the default texts."""
    config = _from_entry({})

    assert config.calendar_entity_id == CALENDAR
    assert not config.recipients
    assert config.reminders == (
        ReminderRule(-15, DEFAULT_TEXTS.reminder_before),
        ReminderRule(0, DEFAULT_TEXTS.reminder_start),
    )
    assert config.all_day_reminders == (
        AllDayRule(1, DEFAULT_TEXTS.all_day_before),
        AllDayRule(0, DEFAULT_TEXTS.all_day_start),
    )
    assert (config.timed_mode, config.all_day_mode) == (KindMode.NOTIFY, KindMode.NOTIFY)
    assert config.all_day_time == time(8, 0)
    assert (config.expiry, config.missed_expiry) == (timedelta(minutes=30), timedelta(hours=24))
    assert config.missed_enabled is True
    assert config.group is False
    assert (config.title_text, config.past_text) == (DEFAULT_TITLE_TEXT, DEFAULT_TEXTS.past)
    assert config.titles == TitleRules() == make_config().titles


def test_from_entry_stored_options_win() -> None:
    """Every stored option replaces its default; rules are sorted; unknown and dropped keys are ignored."""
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
        CONF_TITLE_TEXT: "T",
        CONF_ONGOING_TEXT: "O",
        CONF_PAST_TEXT: "P",
        CONF_MISSED_TEXT: "M",
        "catch_up": "all",
        "expiry_hours": 9,
        "something_else": object(),
    }

    config = _from_entry(options)

    assert (config.recipients, config.fallback_recipients) == (("alice", "bob"), ("carol",))
    assert [rule.offset for rule in config.reminders] == [-60, 0, 30]
    assert [rule.days for rule in config.all_day_reminders] == [3, 0]
    assert (config.timed_mode, config.timed_ignored_log) == (KindMode.IGNORE, True)
    assert (config.all_day_mode, config.all_day_ignored_log) == (KindMode.IGNORE, True)
    assert config.all_day_time == time(7, 30)
    assert (config.expiry, config.missed_expiry_minutes) == (timedelta(hours=2), 2910)
    assert (config.missed_enabled, config.group) == (False, True)
    assert (config.title_text, config.ongoing_text, config.past_text, config.missed_text) == ("T", "O", "P", "M")
    assert not hasattr(config, "catch_up")


@pytest.mark.parametrize("data", [{}, {CONF_CALENDAR_ENTITY: ""}, {CONF_CALENDAR_ENTITY: 3}])
def test_from_entry_missing_calendar(data: dict[str, Any]) -> None:
    """An entry without a usable calendar entity cannot be turned into a configuration."""
    with pytest.raises(ModelError):
        NotifierConfig.from_entry(data, {}, DEFAULT_TEXTS)


def test_from_entry_rules_are_cleaned() -> None:
    """A malformed rule is skipped, a rule without text takes the default text, an empty list means no rule."""
    options = {
        CONF_REMINDERS: [
            "junk",
            {"offset": "5", "text": "x"},
            {"offset": True, "text": "x"},
            {"offset": 10},
            {"offset": 5, "text": "ok"},
        ],
        CONF_ALL_DAY_REMINDERS: [{"days": 2}, {"days": 1.5, "text": "float"}],
    }

    config = _from_entry(options)

    assert config.reminders == (ReminderRule(5, "ok"), ReminderRule(10, DEFAULT_TEXTS.reminder_before))
    assert config.all_day_reminders == (AllDayRule(2, DEFAULT_TEXTS.all_day_before),)
    empty = _from_entry({CONF_REMINDERS: [], CONF_ALL_DAY_REMINDERS: ()})
    assert not empty.reminders
    assert not empty.all_day_reminders
    assert not _from_entry({CONF_REMINDERS: "not a list"}).reminders


@pytest.mark.parametrize(
    ("option", "raw", "attribute", "expected"),
    [
        (CONF_EXPIRY_MINUTES, True, "expiry_minutes", 30),
        (CONF_EXPIRY_MINUTES, "2h", "expiry_minutes", 30),
        (CONF_MISSED_EXPIRY_MINUTES, None, "missed_expiry_minutes", 1440),
        (CONF_TIMED_MODE, "bogus", "timed_mode", KindMode.NOTIFY),
        (CONF_ALL_DAY_MODE, None, "all_day_mode", KindMode.NOTIFY),
        (CONF_TIMED_IGNORED_LOG, "yes", "timed_ignored_log", False),
        (CONF_MISSED_ENABLED, "yes", "missed_enabled", True),
        (CONF_GROUP, 1, "group", False),
        (CONF_TITLE_TEXT, 4, "title_text", DEFAULT_TITLE_TEXT),
        (CONF_ALL_DAY_TIME, "25:99", "all_day_time", time(8, 0)),
        (CONF_ALL_DAY_TIME, 800, "all_day_time", time(8, 0)),
        (CONF_ALL_DAY_TIME, time(9, 15, tzinfo=UTC, fold=1), "all_day_time", time(9, 15)),
        (CONF_ALL_DAY_TIME, "06:45", "all_day_time", time(6, 45)),
    ],
)
def test_from_entry_malformed_scalars(option: str, raw: Any, attribute: str, expected: Any) -> None:
    """A malformed scalar option falls back to its default; a time is read naive."""
    assert getattr(_from_entry({option: raw}), attribute) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (["a", "b"], ["a", "b"]),
        (["notify.a", "notify.A", "notify.a"], ["notify.a", "notify.A"]),
        (["", "a", None, 1, "b", b"c"], ["a", "b"]),
        (("a", "b", "a"), ["a", "b"]),
        ("a", []),
        (None, []),
        ({"a"}, []),
    ],
)
def test_recipient_ids(raw: Any, expected: list[str]) -> None:
    """Ids are kept as they are; empty and non-string items are dropped; duplicates keep the first; a non-list gives []."""
    assert recipient_ids(raw) == expected
    assert _from_entry({CONF_RECIPIENTS: raw}).recipients == tuple(expected)


def test_rule_for() -> None:
    """``rule_for`` finds the timed or the all-day rule of a step, or None."""
    config = _from_entry({})

    assert config.rule_for("o-15") == ReminderRule(-15, DEFAULT_TEXTS.reminder_before)
    assert config.rule_for("d0") == AllDayRule(0, DEFAULT_TEXTS.all_day_start)
    assert config.rule_for("o99") is None
    assert config.rule_for("") is None


# --- default_options and strip_defaults ------------------------------------------------------------------------------


def test_default_options_are_in_stored_form_and_equal_no_options() -> None:
    """The default options are dictionaries and strings; a configuration built from them equals one built from nothing."""
    options = default_options(DEFAULT_TEXTS)

    assert options[CONF_REMINDERS][0] == {"offset": -15, "text": DEFAULT_TEXTS.reminder_before}
    assert options[CONF_ALL_DAY_REMINDERS][1] == {"days": 0, "text": DEFAULT_TEXTS.all_day_start}
    assert (options[CONF_ALL_DAY_TIME], options[CONF_TIMED_MODE]) == ("08:00:00", "notify")
    assert (options[CONF_EXPIRY_MINUTES], options[CONF_MISSED_EXPIRY_MINUTES]) == (30, 1440)
    assert "catch_up" not in options
    assert not options["hidden_words"]
    assert options["hidden_pattern"] == ""
    assert not options["replacements"]
    assert _from_entry(options) == _from_entry({})


def test_strip_defaults() -> None:
    """Texts and rule lists equal to the defaults are dropped (in any order, padded); the rest is kept as submitted."""
    options = default_options(DEFAULT_TEXTS)
    options[CONF_RECIPIENTS] = ["alice"]
    options[CONF_MISSED_TEXT] = "Custom"
    options[CONF_REMINDERS] = [
        {"offset": 0, "text": f"  {DEFAULT_TEXTS.reminder_start}  "},
        {"offset": -15, "text": DEFAULT_TEXTS.reminder_before},
    ]

    stripped = strip_defaults(options, DEFAULT_TEXTS)

    for key in (CONF_TITLE_TEXT, CONF_ONGOING_TEXT, CONF_PAST_TEXT, CONF_REMINDERS, CONF_ALL_DAY_REMINDERS):
        assert key not in stripped
    assert stripped[CONF_MISSED_TEXT] == "Custom"
    assert stripped[CONF_RECIPIENTS] == ["alice"]
    assert stripped[CONF_EXPIRY_MINUTES] == 30
    assert not stripped["hidden_words"]
    assert not stripped["replacements"]
    assert CONF_REMINDERS in options  # the input is not changed


@pytest.mark.parametrize(
    "rules",
    [
        "junk",
        [{"offset": "0", "text": "x"}],
        [{"offset": 0, "text": 3}],
        [{"offset": -15, "text": "Custom"}, {"offset": 0, "text": DEFAULT_TEXTS.reminder_start}],
    ],
    ids=["junk", "string_offset", "text_not_a_string", "one_edited_rule"],
)
def test_strip_defaults_keeps_a_list_that_is_not_the_default(rules: Any) -> None:
    """A list that cannot be compared, or with one edited rule, is kept whole as submitted."""
    options = {CONF_REMINDERS: rules}

    assert strip_defaults(options, DEFAULT_TEXTS) == options


def test_from_entry_builds_the_title_rules_from_the_options() -> None:
    """Words are normalised, the pattern is compiled once, replacements keep their order."""
    options = {
        "hidden_words": ["Poubelle", " Évènement "],
        "hidden_pattern": "^golf",
        "replacements": [{"search": " - anniversaire", "replace": ""}, {"search": "a", "replace": "b"}],
    }

    titles = _from_entry(options).titles

    assert titles.words == ("poubelle", "evenement")
    assert titles.pattern is not None
    assert titles.pattern.search("GOLF")
    assert titles.replacements == (Replacement(" - anniversaire", ""), Replacement("a", "b"))


# --- calendar events -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("event", "start", "end"),
    [
        (
            make_event(
                datetime(2027, 3, 10, 9, 0, tzinfo=TZ),
                summary="Dentist",
                description="Card",
                location="Street",
                uid="abc",
                recurrence_id="r1",
            ),
            "2027-03-10T08:00:00+00:00",
            "2027-03-10T09:00:00+00:00",
        ),
        (make_event(date(2027, 3, 15), date(2027, 3, 18), "Conference", all_day=True), "2027-03-15", "2027-03-18"),
    ],
    ids=["timed_in_utc", "all_day_dates"],
)
def test_event_to_dict_and_back(event: CalendarEventData, start: str, end: str) -> None:
    """A timed event is stored in UTC, an all-day one as dates; both are rebuilt in the time zone of Home Assistant."""
    data = event.to_dict()

    assert (data["start"], data["end"]) == (start, end)
    assert ("uid" in data) is (event.uid is not None)
    assert CalendarEventData.from_dict(data, TZ) == event


def test_event_from_dict_is_lenient_with_texts_and_instants() -> None:
    """A stored datetime without offset is UTC; null or missing description and location are empty."""
    data = {
        "summary": "x",
        "start": "2027-03-10T08:00:00",
        "end": "2027-03-10T09:00:00",
        "all_day": False,
        "location": None,
    }

    event = CalendarEventData.from_dict(data, TZ)

    assert event.start == datetime(2027, 3, 10, 9, 0, tzinfo=TZ)
    assert (event.description, event.location, event.uid) == ("", "", None)


@pytest.mark.parametrize(
    "data",
    [
        {"summary": "x", "start": "2027-03-10", "end": "2027-03-11"},
        {"start": "2027-03-10", "end": "2027-03-11", "all_day": True},
        {"summary": "x", "start": "garbage", "end": "2027-03-11", "all_day": True},
        {"summary": "x", "start": 5, "end": "2027-03-11", "all_day": True},
        {"summary": "x", "start": None, "end": None, "all_day": False},
    ],
)
def test_event_from_dict_invalid(data: dict[str, Any]) -> None:
    """A structurally invalid record raises ``ModelError``."""
    with pytest.raises(ModelError):
        CalendarEventData.from_dict(data, TZ)


def test_response_item_timed() -> None:
    """A datetime with an offset is kept; one without is local time; texts are cut and may be missing."""
    item = {
        "summary": "Dentist",
        "start": "2027-03-10T09:00:00+01:00",
        "end": "2027-03-10T10:00:00+01:00",
        "description": "Card",
        "uid": "abc",
        "recurrence_id": "",
    }

    event = event_from_response_item(item, TZ)
    naive = event_from_response_item(
        {"summary": None, "start": "2027-07-10T09:00:00", "end": "2027-07-10T10:00:00"}, TZ
    )

    assert event == CalendarEventData(
        "Dentist",
        datetime(2027, 3, 10, 9, 0, tzinfo=TZ),
        datetime(2027, 3, 10, 10, 0, tzinfo=TZ),
        all_day=False,
        description="Card",
        location="",
        uid="abc",
        recurrence_id=None,
    )
    assert naive is not None
    assert naive.start.astimezone(UTC).hour == 7
    assert (naive.summary, naive.description, naive.location) == ("", "", "")


@pytest.mark.parametrize("end", ["2027-03-13", "2027-03-12", "2027-03-11"], ids=["after", "same_day", "before"])
def test_response_item_all_day(end: str) -> None:
    """A date is an all-day event from local midnight; an end that is not after the start makes it last one day."""
    event = event_from_response_item({"summary": "Holiday", "start": "2027-03-12", "end": end}, TZ)

    assert event == make_event(date(2027, 3, 12), date(2027, 3, 13), "Holiday", all_day=True)


@pytest.mark.parametrize(
    ("status", "kept"),
    [("CANCELLED", False), ("cancelled", False), ("CONFIRMED", True), ("TENTATIVE", True), (None, True)],
)
def test_response_item_cancelled_is_absent(status: str | None, kept: bool) -> None:
    """A cancelled event counts as absent, whatever the case; any other status keeps it."""
    item = {"summary": "x", "status": status, "start": "2027-03-12", "end": "2027-03-13"}

    assert (event_from_response_item(item, TZ) is not None) is kept


@pytest.mark.parametrize(
    "item",
    [
        {"summary": "x"},
        {"summary": "x", "start": "2027-03-12"},
        {"summary": "x", "start": 20270312, "end": "2027-03-13"},
        {"summary": "x", "start": "2027-03-12", "end": "2027-03-13T10:00:00"},
        {"summary": "x", "start": "2027-13-45", "end": "2027-13-46"},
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


@pytest.mark.parametrize(
    ("fixture", "titles"),
    [
        ("get_events_timed.json", ["Dentist", "Team call"]),
        ("get_events_all_day.json", ["Public holiday", "Conference", "Zero length"]),
    ],
)
def test_parse_fixtures(fixture: str, titles: list[str]) -> None:
    """The fixtures of real-looking responses give their events, in the time zone of Home Assistant."""
    events = parse_get_events_response(load_fixture(fixture), CALENDAR, TZ)

    assert [event.summary for event in events] == titles
    if "timed" in fixture:
        assert events[1].start == datetime(2027, 3, 11, 14, 0, tzinfo=TZ)
    else:
        assert all(event.all_day for event in events)
        assert [event.end - event.start for event in events] == [
            timedelta(days=1),
            timedelta(days=3),
            timedelta(days=1),
        ]


def test_parse_malformed_fixture_skips_bad_items(caplog: pytest.LogCaptureFixture) -> None:
    """Items that cannot be used are skipped (and logged), the good one is kept."""
    with caplog.at_level(logging.DEBUG):
        events = parse_get_events_response(load_fixture("get_events_malformed.json"), CALENDAR, TZ)

    assert [event.summary for event in events] == ["Untitled"]
    assert "Skipping an event" in caplog.text


@pytest.mark.parametrize(
    "response",
    [{}, {CALENDAR: None}, {CALENDAR: {}}, {CALENDAR: {"events": None}}, {CALENDAR: {"events": {"summary": "x"}}}],
)
def test_parse_response_errors(response: dict[str, Any]) -> None:
    """A response without the entity, or whose events are not a list, raises ``ModelError``; no event is an empty list."""
    with pytest.raises(ModelError):
        parse_get_events_response(response, CALENDAR, TZ)
    assert not parse_get_events_response({CALENDAR: {"events": []}}, CALENDAR, TZ)


# --- event_key -------------------------------------------------------------------------------------------------------


def test_event_key_is_stable_across_time_zones() -> None:
    """The same instant gives the same key in any time zone; an all-day event is keyed by its dates only."""
    paris = make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ), summary="x")
    utc = make_event(datetime(2027, 3, 10, 8, 0, tzinfo=UTC), summary="x")
    all_day = make_event(date(2027, 3, 12), summary="x", all_day=True)
    all_day_utc = CalendarEventData(
        "x", datetime(2027, 3, 12, tzinfo=UTC), datetime(2027, 3, 13, tzinfo=UTC), all_day=True
    )

    assert event_key(CALENDAR, paris) == event_key(CALENDAR, utc)
    assert len(event_key(CALENDAR, paris)) == 16
    assert event_key(CALENDAR, all_day) == event_key(CALENDAR, all_day_utc)


def test_event_key_depends_on_what_identifies_the_event() -> None:
    """A moved, resized, renamed event or another calendar gives another key; description and location do not count."""
    start = datetime(2027, 3, 10, 9, 0, tzinfo=TZ)
    base = make_event(start, start + timedelta(hours=1), "x")
    key = event_key(CALENDAR, base)

    assert event_key(CALENDAR, make_event(start + timedelta(minutes=5), start + timedelta(hours=1), "x")) != key
    assert event_key(CALENDAR, make_event(start, start + timedelta(hours=2), "x")) != key
    assert event_key(CALENDAR, make_event(start, start + timedelta(hours=1), "y")) != key
    assert event_key("calendar.other", base) != key
    assert event_key(CALENDAR, make_event(start, start + timedelta(hours=1), "x", description="a", location="b")) == key


def test_event_key_with_uid() -> None:
    """With a uid, the title does not matter but the uid, the recurrence id and the times do."""
    start = datetime(2027, 3, 10, 9, 0, tzinfo=TZ)
    key = event_key(CALENDAR, make_event(start, summary="a", uid="u1"))

    assert key == event_key(CALENDAR, make_event(start, summary="b", uid="u1"))
    assert key != event_key(CALENDAR, make_event(start, summary="a", uid="u2"))
    assert key != event_key(CALENDAR, make_event(start, summary="a", uid="u1", recurrence_id="r"))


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
    pending_all_day = PendingItem("k2", "d1", "bob", NOW, NOW + timedelta(minutes=30), all_day, NOW)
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
    dismissed = LedgerEntry("k9", "o0", "alice", Outcome.DISMISSED, NOW, NOW + timedelta(days=8))
    return NotifierState(
        pending={pending.key: pending, pending_all_day.key: pending_all_day},
        missed={notice.key: notice},
        ledger={("k1", "o0", "alice"): ledger, ("k9", "o0", "alice"): dismissed},
        last_scan_at=NOW,
        last_pass_at=NOW + timedelta(minutes=1),
        last_error=ErrorInfo(NOW, "alice", "o-15", "k1", "Dentist", "boom"),
        last_success=SuccessInfo(NOW, "bob", "d1", "k2", "Holiday"),
    )


def test_state_round_trip_and_json_form() -> None:
    """The state survives ``to_dict`` / ``from_dict``; instants are ISO strings in UTC, lists are sorted by key."""
    state = _full_state()

    data = state.to_dict()

    assert NotifierState.from_dict(data, TZ) == state
    assert data["meta"] == {"last_scan_at": NOW.isoformat(), "last_pass_at": "2027-03-10T12:01:00+00:00"}
    assert [record["event_key"] for record in data["pending"]] == ["k1", "k2"]
    assert {record["outcome"] for record in data["ledger"]} == {"expired", "dismissed"}
    empty = NotifierState.empty().to_dict()
    assert empty["meta"] == {"last_scan_at": None, "last_pass_at": None}
    assert NotifierState.from_dict(empty, TZ) == NotifierState.empty()


@pytest.mark.parametrize("data", [{}, {"meta": "junk"}, {"pending": None, "missed": None, "ledger": None}])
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
        {"event_key": "x"},
        {**good_pending, "notify_at": "not a date"},
        {**good_pending, "event": {"all_day": "maybe"}},
    ]
    good_notice = data["missed"][0]
    data["missed"] = [good_notice, {"recipient": "x"}, {**good_notice, "created_at": "bad"}]
    good_ledger = data["ledger"][0]
    data["ledger"] = [good_ledger, {**good_ledger, "outcome": "bogus"}, {"event_key": "k"}]
    data["last_error"] = {"at": "bad"}
    data["last_success"] = {"recipient": "x"}
    data["meta"] = {"last_scan_at": "garbage", "last_pass_at": "2027-03-10T12:00:00"}

    with caplog.at_level(logging.WARNING):
        state = NotifierState.from_dict(data, TZ)

    assert list(state.pending) == [("k1", "o-15", "alice")]
    assert list(state.missed) == [("k1", "o0", "carol")]
    assert list(state.ledger) == [("k1", "o0", "alice")]
    assert (state.last_error, state.last_success, state.last_scan_at) == (None, None, None)
    assert state.last_pass_at == NOW
    assert "Dropping an unreadable" in caplog.text


def test_state_from_dict_defaults_of_optional_fields() -> None:
    """A malformed ``attempts`` becomes 0; a notice without ``missed_by`` or ``is_fallback`` names its own recipient."""
    data = _full_state().to_dict()
    pending = {key: value for key, value in data["pending"][0].items() if key not in ("last_error", "last_attempt_at")}
    data["pending"] = [{**pending, "attempts": "3"}]
    record = {key: value for key, value in data["missed"][0].items() if key not in ("missed_by", "is_fallback")}
    data["missed"] = [record, {**record, "recipient": "dave", "missed_by": []}]

    state = NotifierState.from_dict(data, TZ)

    item = state.pending[("k1", "o-15", "alice")]
    assert (item.attempts, item.last_error, item.last_attempt_at) == (0, None, None)
    assert state.missed[("k1", "o0", "carol")].missed_by == ("carol",)
    assert state.missed[("k1", "o0", "carol")].is_fallback is False
    assert state.missed[("k1", "o0", "dave")].missed_by == ("dave",)
