"""Tests of the "Test a reminder" page's pure part: its choices, its fictitious event and its messages."""

from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import Any
from zoneinfo import ZoneInfo

from custom_components.calendar_nevermiss.const import (
    MESSAGE_MAX_LEN,
    TEST_CHOICE_BACK,
    TEST_CHOICE_MISSED,
    TITLE_MAX_LEN,
    KindMode,
)
from custom_components.calendar_nevermiss.models import AllDayRule, ReminderRule, SampleLabels
from custom_components.calendar_nevermiss.sample import (
    SampleMessage,
    sample_choices,
    sample_event,
    sample_messages,
)
from custom_components.calendar_nevermiss.titles import TitleRules
import pytest

from .helpers import TZ, make_config

LABELS = SampleLabels(
    event_name="Test event",
    timed_before="timed {duration} before",
    timed_start="timed at the start",
    timed_after="timed {duration} after",
    all_day_before="all-day {duration} before",
    all_day_same_day="all-day on the day",
    missed="missed notice",
    back="back",
)
# 14:07:42 UTC is 15:07 in Paris (UTC+1 on this date); the seconds must never show.
NOW = datetime(2027, 3, 10, 14, 7, 42, 123456, tzinfo=UTC)
MINUTE = datetime(2027, 3, 10, 14, 7, tzinfo=UTC)
ALL_MARKERS = (
    "{status}|{minutes_until}|{minutes_ago}|{days_until}|{event_date}|{event_start}|{event_end}|{event_name}"
    "|{event_description}|{event_location}|{calendar_name}"
)
MISSED_MARKERS = f"{ALL_MARKERS}|{{missed_by}}"
FAMILY = "Family"
EVENT = "Test event"


def _config(**changes: Any) -> Any:
    """Return a configuration whose every reminder text holds every marker."""
    base: dict[str, Any] = {
        "recipients": ("notify.alice", "notify.bob"),
        "fallback_recipients": ("notify.backup",),
        "reminders": (ReminderRule(-15, ALL_MARKERS), ReminderRule(0, ALL_MARKERS), ReminderRule(30, ALL_MARKERS)),
        "all_day_reminders": (AllDayRule(1, ALL_MARKERS), AllDayRule(0, ALL_MARKERS)),
        "missed_text": MISSED_MARKERS,
    }
    return make_config(**{**base, **changes})


NAMES = MappingProxyType({"notify.alice": "Alice", "notify.bob": "Bob"})


def _messages(
    value: str, config: Any = None, *, now: datetime = NOW, tz: Any = TZ, names: Any = NAMES
) -> list[SampleMessage]:
    """Render the messages of a value for the family calendar, in English."""
    return sample_messages(value, config or _config(), now, tz, FAMILY, "en", EVENT, names=names)


# --- sample_choices ---------------------------------------------------------------------------------------------------


def test_choices_of_the_default_configuration_in_the_order_of_the_lists() -> None:
    """Timed rules, then all-day rules, then the missed notice, with the compact durations in the labels."""
    assert sample_choices(make_config(), LABELS) == [
        ("o-15", "timed 15min before"),
        ("o0", "timed at the start"),
        ("d1", "all-day 1d before"),
        ("d0", "all-day on the day"),
        (TEST_CHOICE_MISSED, "missed notice"),
    ]
    values = [value for value, _label in sample_choices(_config(), LABELS)]
    assert values == ["o-15", "o0", "o30", "d1", "d0", "missed"]
    assert TEST_CHOICE_BACK not in values


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        (ReminderRule(-1560, "x"), ("o-1560", "timed 1d2h before")),
        (ReminderRule(30, "x"), ("o30", "timed 30min after")),
        (ReminderRule(245, "x"), ("o245", "timed 4h05 after")),
        (AllDayRule(7, "x"), ("d7", "all-day 7d before")),
    ],
)
def test_choices_label_a_rule_with_the_compact_duration(
    rule: ReminderRule | AllDayRule, expected: tuple[str, str]
) -> None:
    """The duration is the one of the reminder lists; before or after is carried by the word."""
    if isinstance(rule, ReminderRule):
        config = make_config(reminders=(rule,), all_day_mode=KindMode.IGNORE, missed_enabled=False)
    else:
        config = make_config(all_day_reminders=(rule,), timed_mode=KindMode.IGNORE, missed_enabled=False)

    assert sample_choices(config, LABELS) == [expected]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"timed_mode": KindMode.IGNORE}, ["d1", "d0", "missed"]),
        ({"all_day_mode": KindMode.IGNORE}, ["o-15", "o0", "missed"]),
        ({"missed_enabled": False}, ["o-15", "o0", "d1", "d0"]),
        ({"timed_mode": KindMode.IGNORE, "all_day_mode": KindMode.IGNORE}, []),
    ],
    ids=["timed_ignored", "all_day_ignored", "no_missed", "nothing_notified"],
)
def test_choices_only_offer_the_notified_kinds_and_the_missed_notice_when_it_can_exist(
    changes: dict[str, Any], expected: list[str]
) -> None:
    """A rule of an ignored kind is never offered; the missed notice needs the option and a notified kind."""
    assert [value for value, _label in sample_choices(make_config(**changes), LABELS)] == expected


# --- the fictitious event and the messages of each reminder -----------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("o-15", f"future|15|0|0|15 min|2027-03-10 15:22|2027-03-10 16:22|{EVENT}|||{FAMILY}"),
        ("o0", f"ongoing|0|0|0|0 min|2027-03-10 15:07|2027-03-10 16:07|{EVENT}|||{FAMILY}"),
        ("o30", f"ongoing|0|30|0|30 min|2027-03-10 14:37|2027-03-10 16:07|{EVENT}|||{FAMILY}"),
        ("d1", f"future|533|0|1|1 day|2027-03-11|2027-03-11|{EVENT}|||{FAMILY}"),
        ("d0", f"ongoing|0|907|0|0 days|2027-03-10|2027-03-10|{EVENT}|||{FAMILY}"),
        ("missed", f"ongoing|0|30|0|30 min|2027-03-10 14:37|2027-03-10 16:07|{EVENT}|||{FAMILY}|Alice"),
    ],
)
def test_each_reminder_is_rendered_with_an_event_for_which_it_is_due_now(value: str, expected: str) -> None:
    """The text with every marker shows the status and the distances of that reminder, at the minute of ``now``."""
    messages = _messages(value)

    assert messages[0].message == expected


@pytest.mark.parametrize(
    ("value", "now", "start", "end", "all_day"),
    [
        ("o-15", NOW, MINUTE + timedelta(minutes=15), MINUTE + timedelta(minutes=75), False),
        ("o0", NOW, MINUTE, MINUTE + timedelta(hours=1), False),
        ("o30", NOW, MINUTE - timedelta(minutes=30), MINUTE + timedelta(hours=1), False),
        ("d0", NOW, datetime(2027, 3, 10, tzinfo=TZ), datetime(2027, 3, 11, tzinfo=TZ), True),
        # At 23:30 UTC it is already tomorrow in Paris.
        (
            "d0",
            datetime(2027, 3, 10, 23, 30, tzinfo=UTC),
            datetime(2027, 3, 11, tzinfo=TZ),
            datetime(2027, 3, 12, tzinfo=TZ),
            True,
        ),
        # On 2027-03-27 the next day is 23 hours long: ``{days_until}`` is still 1 and the date is the 28th.
        (
            "d1",
            datetime(2027, 3, 27, 10, 0, tzinfo=UTC),
            datetime(2027, 3, 28, tzinfo=TZ),
            datetime(2027, 3, 29, tzinfo=TZ),
            True,
        ),
    ],
    ids=["before", "start", "after", "all_day", "all_day_local_date", "all_day_before_spring_forward"],
)
def test_sample_event_placement(value: str, now: datetime, start: datetime, end: datetime, all_day: bool) -> None:
    """Timed events are placed around the whole minute of now (any time zone), all-day events cover one local day."""
    event = sample_event(value, _config(), now, TZ, EVENT)

    assert (event.start, event.end, event.all_day) == (start, end, all_day)
    assert (event.summary, event.description, event.location) == (EVENT, "", "")
    assert event == sample_event(value, _config(), now.astimezone(ZoneInfo("Europe/Paris")), TZ, EVENT)


def test_a_reminder_always_uses_its_own_text_never_the_ongoing_or_the_past_text() -> None:
    """Ongoing and past texts are those of a late reminder: a test sends the reminder as set."""
    config = make_config(
        recipients=("alice",),
        reminders=(ReminderRule(-15, "own -15"), ReminderRule(30, "own 30")),
        all_day_reminders=(AllDayRule(1, "own d1"),),
        ongoing_text="ONGOING",
        past_text="PAST",
    )

    texts = {value: _messages(value, config)[0].message for value, _label in sample_choices(config, LABELS)[:-1]}

    assert texts == {"o-15": "own -15", "o30": "own 30", "d1": "own d1"}


@pytest.mark.parametrize(
    ("value", "group", "expected"),
    [("d1", False, f"{FAMILY}: {EVENT} (1)"), ("d1", True, f"{FAMILY}:  ()"), ("missed", False, f"{FAMILY}:  ()")],
    ids=["lone_reminder", "grouped_reminder", "missed"],
)
def test_the_title_has_the_event_only_for_a_lone_reminder(value: str, group: bool, expected: str) -> None:
    """A lone reminder has the markers of its event in its title; a grouped message or a notice only has the calendar name."""
    config = _config(title_text="{calendar_name}: {event_name} ({days_until})", group=group)

    assert {m.title for m in _messages(value, config)} == {expected}


# --- the recipients ---------------------------------------------------------------------------------------------------


def test_a_reminder_goes_to_each_recipient_and_never_to_a_fallback() -> None:
    """One message per recipient, in the order of the configuration; nobody without recipients."""
    [first, _] = _messages("o0", _config(title_text="T"))

    assert [m.recipient for m in _messages("o30")] == ["notify.alice", "notify.bob"]
    assert (first.recipient, first.title) == ("notify.alice", "T")
    assert _messages("o-15", _config(recipients=())) == []


def test_the_missed_notice_names_the_recipients() -> None:
    """Each recipient gets its own notice, each fallback one that names everyone; an unnamed entity shows as its id."""
    messages = _messages(
        "missed", _config(fallback_recipients=("notify.backup", "notify.spare")), names={"notify.alice": "Alice"}
    )

    assert [(m.recipient, m.message.rsplit("|", 1)[1]) for m in messages] == [
        ("notify.alice", "Alice"),
        ("notify.bob", "notify.bob"),
        ("notify.backup", "Alice, notify.bob"),
        ("notify.spare", "Alice, notify.bob"),
    ]
    only_fallback = _messages("missed", _config(recipients=()))
    assert [(m.recipient, m.message.rsplit("|", 1)[1]) for m in only_fallback] == [("notify.backup", "")]
    assert _messages("missed", _config(recipients=(), fallback_recipients=())) == []


def test_the_missed_notice_event() -> None:
    """The event started one expiry ago; with only all-day events notified it is today's all-day event."""
    config = _config(timed_mode=KindMode.IGNORE)
    first = _messages("missed", config)[0].message.split("|")

    assert (first[0], first[3], first[5]) == ("ongoing", "0", "2027-03-10")
    assert sample_event("missed", config, NOW, TZ, EVENT).all_day
    assert _messages("missed", _config(expiry_minutes=90))[0].message.split("|")[2] == "90"


# --- caps, refused values, language and title rules -------------------------------------------------------------------


def test_a_long_message_and_a_long_title_are_truncated_as_real_sends_are() -> None:
    """The caps of the real messages apply: 4000 characters for the message, 250 for the title."""
    config = _config(reminders=(ReminderRule(0, "x" * 5000),), title_text="y" * 300)

    [message, _] = _messages("o0", config)

    assert (len(message.message), len(message.title)) == (MESSAGE_MAX_LEN, TITLE_MAX_LEN) == (4000, 250)
    assert message.message.endswith("…")
    assert message.title.endswith("…")


@pytest.mark.parametrize(
    ("value", "changes"),
    [
        ("o-99", {}),
        ("o-15", {"timed_mode": KindMode.IGNORE}),
        (TEST_CHOICE_BACK, {}),
        ("", {}),
        (TEST_CHOICE_MISSED, {"missed_enabled": False}),
        (TEST_CHOICE_MISSED, {"timed_mode": KindMode.IGNORE, "all_day_mode": KindMode.IGNORE}),
    ],
    ids=["unknown", "ignored_kind", "back", "empty", "no_missed", "nothing_notified"],
)
def test_a_value_that_is_not_offered_is_refused(value: str, changes: dict[str, Any]) -> None:
    """The dropdown only offers choices of ``sample_choices``: another value is a bug and raises."""
    config = _config(**changes)

    with pytest.raises(ValueError, match="Not a reminder that can be tested"):
        sample_event(value, config, NOW, TZ, EVENT)
    with pytest.raises(ValueError, match="Not a reminder that can be tested"):
        sample_messages(value, config, NOW, TZ, FAMILY, "en", EVENT, names=NAMES)


def test_the_calendar_name_and_the_language_are_the_ones_given() -> None:
    """``{calendar_name}`` is the name passed in; ``{event_date}`` follows the language of Home Assistant."""
    config = _config(
        reminders=(ReminderRule(0, "{calendar_name}"),), all_day_reminders=(AllDayRule(1, "{event_date}"),)
    )

    assert {m.message for m in sample_messages("o0", config, NOW, TZ, "Work", "en", EVENT, names=NAMES)} == {"Work"}
    assert sample_messages("d1", config, NOW, TZ, FAMILY, "fr", "Événement de test", names=NAMES)[0].message == "1 jour"


def test_replacements_apply_to_the_test_event_but_hiding_does_not_block_the_test() -> None:
    """The test page uses the real render path: replacements show in message, title and notice; hiding does not block."""
    replacing = TitleRules.from_options([], "", [{"search": "Test event", "replace": "Replaced"}])
    config = _config(
        reminders=(ReminderRule(0, "{event_name}"),),
        title_text="T {event_name}",
        missed_text="{event_name}",
        titles=replacing,
    )

    assert {(m.message, m.title) for m in _messages("o0", config)} == {("Replaced", "T Replaced")}
    assert {m.message for m in _messages(TEST_CHOICE_MISSED, config)} == {"Replaced"}
    hiding = _config(
        reminders=(ReminderRule(0, "{event_name}"),), titles=TitleRules.from_options(["test"], "event", [])
    )
    assert [m.message for m in _messages("o0", hiding)] == [EVENT, EVENT]
