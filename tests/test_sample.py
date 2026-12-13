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


def test_choices_have_no_back_choice_and_unique_values() -> None:
    """The flow adds "back"; the values are the step ids, each once."""
    values = [value for value, _label in sample_choices(_config(), LABELS)]

    assert TEST_CHOICE_BACK not in values
    assert len(values) == len(set(values))
    assert values == ["o-15", "o0", "o30", "d1", "d0", "missed"]


@pytest.mark.parametrize(
    ("offset", "expected"),
    [
        (-1560, "timed 1d2h before"),
        (-60, "timed 1h before"),
        (-15, "timed 15min before"),
        (30, "timed 30min after"),
        (245, "timed 4h05 after"),
        (10080, "timed 7d after"),
    ],
)
def test_choices_label_a_timed_rule_with_the_compact_duration_and_the_sign_in_the_word(
    offset: int, expected: str
) -> None:
    """The duration is the one of the reminder lists; before or after is carried by the word."""
    config = make_config(reminders=(ReminderRule(offset, "x"),), all_day_mode=KindMode.IGNORE, missed_enabled=False)

    assert sample_choices(config, LABELS) == [(f"o{offset}", expected)]


def test_choices_label_the_start_rule_without_a_duration() -> None:
    """Offset 0 has its own label, with no placeholder to fill."""
    config = make_config(reminders=(ReminderRule(0, "x"),), all_day_mode=KindMode.IGNORE, missed_enabled=False)

    assert sample_choices(config, LABELS) == [("o0", "timed at the start")]


@pytest.mark.parametrize(("days", "expected"), [(2, "all-day 2d before"), (7, "all-day 7d before")])
def test_choices_label_an_all_day_rule_in_days(days: int, expected: str) -> None:
    """All-day rules show their days before the day."""
    config = make_config(all_day_reminders=(AllDayRule(days, "x"),), timed_mode=KindMode.IGNORE, missed_enabled=False)

    assert sample_choices(config, LABELS) == [(f"d{days}", expected)]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"timed_mode": KindMode.IGNORE}, ["d1", "d0", "missed"]),
        ({"all_day_mode": KindMode.IGNORE}, ["o-15", "o0", "missed"]),
        ({"missed_enabled": False}, ["o-15", "o0", "d1", "d0"]),
        ({"timed_mode": KindMode.IGNORE, "missed_enabled": False}, ["d1", "d0"]),
        ({"timed_mode": KindMode.IGNORE, "all_day_mode": KindMode.IGNORE}, []),
    ],
    ids=["timed_ignored", "all_day_ignored", "no_missed", "only_all_day", "nothing_notified"],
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
    ],
)
def test_each_reminder_is_rendered_with_an_event_for_which_it_is_due_now(value: str, expected: str) -> None:
    """The text with every marker shows the status and the distances of that reminder, at the minute of ``now``."""
    messages = _messages(value)

    assert [m.message for m in messages] == [expected, expected]


def test_the_missed_notice_is_rendered_with_an_event_that_started_one_expiry_ago() -> None:
    """A notice exists once the start step has expired: the event started ``expiry`` minutes ago."""
    messages = _messages("missed")

    assert messages[0].message == (f"ongoing|0|30|0|30 min|2027-03-10 14:37|2027-03-10 16:07|{EVENT}|||{FAMILY}|Alice")


def test_the_seconds_of_now_are_ignored() -> None:
    """The start falls on a whole minute, as a real step is due on one."""
    event = sample_event("o0", _config(), NOW, TZ, EVENT)

    assert event.start == MINUTE
    assert event.start.second == event.start.microsecond == 0
    assert event.end == MINUTE + timedelta(hours=1)
    assert not event.all_day


@pytest.mark.parametrize(
    ("value", "start", "end", "all_day"),
    [
        ("o-15", MINUTE + timedelta(minutes=15), MINUTE + timedelta(minutes=75), False),
        ("o0", MINUTE, MINUTE + timedelta(hours=1), False),
        ("o30", MINUTE - timedelta(minutes=30), MINUTE + timedelta(hours=1), False),
        ("missed", MINUTE - timedelta(minutes=30), MINUTE + timedelta(hours=1), False),
        ("d1", datetime(2027, 3, 11, tzinfo=TZ), datetime(2027, 3, 12, tzinfo=TZ), True),
        ("d0", datetime(2027, 3, 10, tzinfo=TZ), datetime(2027, 3, 11, tzinfo=TZ), True),
    ],
)
def test_sample_event_placement(value: str, start: datetime, end: datetime, all_day: bool) -> None:
    """Timed events are placed around the minute of now, all-day events cover one local day."""
    event = sample_event(value, _config(), NOW, TZ, EVENT)

    assert (event.start, event.end, event.all_day) == (start, end, all_day)
    assert event.summary == EVENT
    assert not event.description
    assert not event.location


def test_sample_event_accepts_now_in_any_time_zone() -> None:
    """The instant is what counts, not the zone it is given in."""
    paris_now = NOW.astimezone(ZoneInfo("Europe/Paris"))

    assert sample_event("o0", _config(), paris_now, TZ, EVENT) == sample_event("o0", _config(), NOW, TZ, EVENT)


def test_the_local_day_of_an_all_day_sample_follows_the_time_zone() -> None:
    """At 23:30 UTC it is already tomorrow in Paris: today's event is tomorrow's date there."""
    late = datetime(2027, 3, 10, 23, 30, tzinfo=UTC)

    event = sample_event("d0", _config(), late, TZ, EVENT)

    assert event.start == datetime(2027, 3, 11, tzinfo=TZ)


def test_a_day_ahead_across_the_spring_forward_night_is_one_day_away() -> None:
    """On 2027-03-27 the next day is 23 hours long: ``{days_until}`` is still 1 and the date is the 28th."""
    day = datetime(2027, 3, 27, 10, 0, tzinfo=UTC)

    event = sample_event("d1", _config(), day, TZ, EVENT)
    [message, _] = _messages("d1", now=day)

    assert event.start == datetime(2027, 3, 28, tzinfo=TZ)
    assert event.end == datetime(2027, 3, 29, tzinfo=TZ)
    assert event.end.astimezone(UTC) - event.start.astimezone(UTC) == timedelta(hours=23)
    assert message.message.split("|")[3] == "1"
    assert message.message.split("|")[5] == "2027-03-28"


# --- which text is used -----------------------------------------------------------------------------------------------


def test_a_reminder_always_uses_its_own_text_never_the_ongoing_or_the_past_text() -> None:
    """Ongoing and past texts are those of a late reminder: a test sends the reminder as set."""
    config = make_config(
        recipients=("alice",),
        reminders=(ReminderRule(-15, "own -15"), ReminderRule(0, "own 0"), ReminderRule(30, "own 30")),
        all_day_reminders=(AllDayRule(1, "own d1"), AllDayRule(0, "own d0")),
        ongoing_text="ONGOING",
        past_text="PAST",
    )

    texts = {value: _messages(value, config)[0].message for value, _label in sample_choices(config, LABELS)[:-1]}

    assert texts == {"o-15": "own -15", "o0": "own 0", "o30": "own 30", "d1": "own d1", "d0": "own d0"}


# --- the title --------------------------------------------------------------------------------------------------------


def test_the_title_of_a_lone_reminder_has_the_markers_of_its_event() -> None:
    """With one message per event the title is rendered with the event, as a real delivery does."""
    config = _config(title_text="{calendar_name}: {event_name} ({days_until})", group=False)

    assert {m.title for m in _messages("d1", config)} == {f"{FAMILY}: {EVENT} (1)"}


def test_the_title_of_a_grouped_reminder_has_only_the_calendar_name() -> None:
    """A grouped message holds several events, so its title has no event."""
    config = _config(title_text="{calendar_name}: {event_name}", group=True)

    assert {m.title for m in _messages("d1", config)} == {f"{FAMILY}: "}


@pytest.mark.parametrize("group", [False, True])
def test_the_title_of_the_missed_notice_has_only_the_calendar_name(group: bool) -> None:
    """A notice never carries the event in its title, grouped or not."""
    config = _config(title_text="{calendar_name}: {event_name}", group=group)

    assert {m.title for m in _messages("missed", config)} == {f"{FAMILY}: "}


# --- the recipients ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["o-15", "o0", "o30", "d1", "d0"])
def test_a_reminder_goes_to_each_recipient_and_never_to_a_fallback(value: str) -> None:
    """One message per recipient, in the order of the configuration."""
    assert [m.recipient for m in _messages(value)] == ["notify.alice", "notify.bob"]


def test_the_missed_notice_names_the_recipient_for_each_recipient_and_all_of_them_for_a_fallback() -> None:
    """Each recipient gets its own notice, each fallback one that names every recipient."""
    messages = _messages("missed", _config(fallback_recipients=("notify.backup", "notify.spare")))

    assert [(m.recipient, m.message.rsplit("|", 1)[1]) for m in messages] == [
        ("notify.alice", "Alice"),
        ("notify.bob", "Bob"),
        ("notify.backup", "Alice, Bob"),
        ("notify.spare", "Alice, Bob"),
    ]


def test_missed_by_falls_back_to_the_entity_id_for_an_entity_without_a_name() -> None:
    """An entity id absent from ``names`` shows as itself; the ones present show their display name."""
    messages = _messages("missed", names={"notify.alice": "Alice"})

    assert [m.message.rsplit("|", 1)[1] for m in messages] == ["Alice", "notify.bob", "Alice, notify.bob"]


def test_a_service_message_is_a_sample_message() -> None:
    """The result is made of ``SampleMessage`` values holding the recipient, the title and the message."""
    [first, _] = _messages("o0", _config(title_text="T"))

    assert isinstance(first, SampleMessage)
    assert (first.recipient, first.title) == ("notify.alice", "T")


def test_without_recipients_a_reminder_has_nobody_to_go_to() -> None:
    """No recipient, no message (the flow turns this into an error)."""
    assert _messages("o-15", _config(recipients=())) == []


def test_the_missed_notice_without_recipients_goes_to_the_fallbacks_and_without_any_nobody() -> None:
    """The fallbacks alone still get the notice, with nobody named; no list at all means no message."""
    only_fallback = _messages("missed", _config(recipients=()))

    assert [(m.recipient, m.message.rsplit("|", 1)[1]) for m in only_fallback] == [("notify.backup", "")]
    assert _messages("missed", _config(recipients=(), fallback_recipients=())) == []


# --- the missed notice event ------------------------------------------------------------------------------------------


def test_the_missed_notice_uses_the_all_day_event_when_timed_events_are_ignored() -> None:
    """Only all-day events notified: the notice is about today's all-day event."""
    config = _config(timed_mode=KindMode.IGNORE)

    first = _messages("missed", config)[0].message.split("|")

    assert first[0] == "ongoing"
    assert first[3] == "0"
    assert first[5] == "2027-03-10"
    assert sample_event("missed", config, NOW, TZ, EVENT).all_day


@pytest.mark.parametrize("expiry", [30, 90, 1440])
def test_the_missed_notice_event_started_one_expiry_ago(expiry: int) -> None:
    """``{minutes_ago}`` is the expiry of the reminders (a notice appears when the start step expires)."""
    first = _messages("missed", _config(expiry_minutes=expiry))[0].message.split("|")

    assert first[2] == str(expiry)


# --- caps -------------------------------------------------------------------------------------------------------------


def test_a_long_message_and_a_long_title_are_truncated_as_real_sends_are() -> None:
    """The caps of the real messages apply: 4000 characters for the message, 250 for the title."""
    config = _config(reminders=(ReminderRule(0, "x" * 5000),), title_text="y" * 300)

    [message, _] = _messages("o0", config)

    assert len(message.message) == MESSAGE_MAX_LEN == 4000
    assert message.message.endswith("…")
    assert len(message.title) == TITLE_MAX_LEN == 250
    assert message.title.endswith("…")


# --- values that are not offered --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "changes"),
    [
        ("o-99", {}),
        ("o-15", {"timed_mode": KindMode.IGNORE}),
        ("d1", {"all_day_mode": KindMode.IGNORE}),
        ("d5", {}),
        (TEST_CHOICE_BACK, {}),
        ("xyz", {}),
        ("", {}),
        (TEST_CHOICE_MISSED, {"missed_enabled": False}),
        (TEST_CHOICE_MISSED, {"timed_mode": KindMode.IGNORE, "all_day_mode": KindMode.IGNORE}),
    ],
    ids=["unknown", "ignored_timed", "ignored_all_day", "unknown_day", "back", "garbage", "empty", "no_missed", "none"],
)
def test_a_value_that_is_not_offered_is_refused(value: str, changes: dict[str, Any]) -> None:
    """The dropdown only offers choices of ``sample_choices``: another value is a bug and raises."""
    config = _config(**changes)

    with pytest.raises(ValueError, match="Not a reminder that can be tested"):
        sample_event(value, config, NOW, TZ, EVENT)
    with pytest.raises(ValueError, match="Not a reminder that can be tested"):
        sample_messages(value, config, NOW, TZ, FAMILY, "en", EVENT, names=NAMES)


def test_the_calendar_name_is_the_one_given() -> None:
    """The ``{calendar_name}`` marker is the name passed in, not the entity id."""
    config = _config(reminders=(ReminderRule(0, "{calendar_name}"),))

    assert [m.message for m in sample_messages("o0", config, NOW, TZ, "Work", "en", EVENT, names=NAMES)] == [
        "Work",
        "Work",
    ]


def test_the_language_is_the_one_given() -> None:
    """The humanised distance of ``{event_date}`` follows the language of Home Assistant."""
    config = _config(all_day_reminders=(AllDayRule(1, "{event_date}"),), reminders=(), timed_mode=KindMode.IGNORE)

    [message, _] = sample_messages("d1", config, NOW, TZ, FAMILY, "fr", "Événement de test", names=NAMES)

    assert message.message == "1 jour"


# --- hidden words and replacements (revision 17) ----------------------------------------------------------------------


def test_a_replacement_matching_the_test_event_name_applies_to_the_message_and_the_title() -> None:
    """The test page goes through the real render path: a replacement of "Test event" shows in the message and title."""
    titles = TitleRules.from_options([], "", [{"search": "Test event", "replace": "Replaced"}])
    config = _config(reminders=(ReminderRule(0, "{event_name}"),), title_text="T {event_name}", titles=titles)

    messages = _messages("o0", config)

    assert {m.message for m in messages} == {"Replaced"}
    assert {m.title for m in messages} == {"T Replaced"}


def test_the_missed_notice_uses_the_replacement_too() -> None:
    """The missed notice text is rendered with the replaced name."""
    titles = TitleRules.from_options([], "", [{"search": "event", "replace": "thing"}])
    config = _config(missed_text="{event_name}", titles=titles)

    assert {m.message for m in _messages(TEST_CHOICE_MISSED, config)} == {"Test thing"}


def test_a_hidden_word_matching_the_test_event_name_does_not_block_the_test() -> None:
    """Hiding is not applied on the test page: the chosen reminder is still sent."""
    titles = TitleRules.from_options(["test"], "event", [])
    config = _config(reminders=(ReminderRule(0, "{event_name}"),), titles=titles)

    assert [m.message for m in _messages("o0", config)] == [EVENT, EVENT]
