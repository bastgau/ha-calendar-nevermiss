"""Tests of the config flow (one step) and of the options flow (three steps)."""

# pylint: disable=protected-access,too-many-arguments,too-many-positional-arguments

import json
from pathlib import Path
from typing import Any

from custom_components.calendar_nevermiss.config_flow import NeverMissOptionsFlow
from custom_components.calendar_nevermiss.const import DEFAULT_ALL_DAY_TIME, DOMAIN
from custom_components.calendar_nevermiss.models import MissedNotice, NotifierState, default_options, event_key
from custom_components.calendar_nevermiss.store import storage_key
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData

from .ha_helpers import (
    ENTRY_ID,
    EVENT,
    FakeCalendar,
    FakeNotify,
    advance,
    make_entry,
    prefill_store,
    setup_entry,
    setup_notifier,
)
from .helpers import CALENDAR, DEFAULT_TEXTS

COMPONENT = Path(__file__).parent.parent / "custom_components" / DOMAIN
T_EARLY = "2027-03-10 07:30:00+00:00"
T_BEFORE = "2027-03-10 07:50:00+00:00"

GENERAL: dict[str, Any] = {
    "recipients": ["alice"],
    "expiry_hours": 0.5,
    "missed_enabled": True,
    "missed_expiry_hours": 24,
    "group": False,
    "catch_up": "latest_only",
}
REMINDERS: dict[str, Any] = {
    "reminders": "-15 | before {event_name}\n0 | start {event_name}",
    "all_day_mode": "notify",
    "all_day_time": "08:00:00",
    "all_day_reminders": "1 | tomorrow {event_name}\n0 | today {event_name}",
}
TEXTS: dict[str, Any] = {
    "title_text": "{calendar_name}",
    "ongoing_text": "ongoing {event_name}",
    "past_text": "past {event_name}",
    "missed_text": "missed {event_name} by {missed_by}",
}


def _common(language: str) -> dict[str, str]:
    """Return the default texts of a language, from its translation file."""

    return json.loads((COMPONENT / "translations" / f"{language}.json").read_text(encoding="utf-8"))["common"]


def _suggested(result: Any) -> dict[str, Any]:
    """Return the values a form shows, by field."""
    return {
        str(marker): marker.description["suggested_value"]
        for marker in result["data_schema"].schema
        if marker.description and "suggested_value" in marker.description
    }


async def _options(hass: HomeAssistant, entry_id: str = ENTRY_ID) -> Any:
    """Open the options flow of an entry."""
    result = await hass.config_entries.options.async_init(entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    return result


async def _step(hass: HomeAssistant, result: Any, values: dict[str, Any]) -> Any:
    """Submit one step of the options flow."""
    return await hass.config_entries.options.async_configure(result["flow_id"], values)


async def _to_reminders(hass: HomeAssistant, general: dict[str, Any] | None = None) -> Any:
    """Open the options flow and submit the general step; return the reminders form."""
    result = await _step(hass, await _options(hass), {**GENERAL, **(general or {})})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reminders"
    return result


async def _to_texts(hass: HomeAssistant, reminders: dict[str, Any] | None = None, **general: Any) -> Any:
    """Open the options flow up to the texts form."""
    result = await _step(hass, await _to_reminders(hass, general), {**REMINDERS, **(reminders or {})})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "texts"
    return result


async def _finish(hass: HomeAssistant, entry_id: str = ENTRY_ID, **steps: dict[str, Any]) -> dict[str, Any]:
    """Run the three steps with the given values over the defaults above, wait for the reload, return the options."""
    result = await _step(hass, await _options(hass, entry_id), {**GENERAL, **steps.get("general", {})})
    result = await _step(hass, result, {**REMINDERS, **steps.get("reminders", {})})
    result = await _step(hass, result, {**TEXTS, **steps.get("texts", {})})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)
    return dict(hass.config_entries.async_get_entry(entry_id).options)  # type: ignore[union-attr]


# --- the config flow ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("attributes", "title"),
    [({"friendly_name": "Family"}, "Family"), ({}, "test"), (None, CALENDAR)],
    ids=["friendly_name", "object_id", "no_state"],
)
async def test_user_step_creates_the_entry(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    attributes: dict[str, str] | None,
    title: str,
) -> None:
    """The entry holds the calendar in its data and only the two normalised lists in its options."""
    freezer.move_to(T_EARLY)
    if attributes is None:
        hass.states.async_remove(CALENDAR)
    else:
        hass.states.async_set(CALENDAR, "off", attributes)

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "calendar_entity": CALENDAR,
            "recipients": [" Notify.Alice ", "BOB", "alice"],
            "fallback_recipients": ["notify.Backup"],
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == title
    assert result["data"] == {"calendar_entity": CALENDAR}
    assert result["options"] == {"recipients": ["alice", "bob"], "fallback_recipients": ["backup"]}
    (entry,) = hass.config_entries.async_entries(DOMAIN)
    assert entry.unique_id == CALENDAR
    assert entry.state is ConfigEntryState.LOADED


async def test_user_step_without_fallback_stores_an_empty_list(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The fallback field is optional: absent, it is stored as an empty list."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"calendar_entity": CALENDAR, "recipients": ["alice"]}
    )

    assert result["options"] == {"recipients": ["alice"], "fallback_recipients": []}


@pytest.mark.parametrize(
    ("values", "field", "code", "placeholders"),
    [
        ({"recipients": []}, "recipients", "no_recipients", {}),
        ({"recipients": ["bad name"]}, "recipients", "invalid_service", {"service": "bad name"}),
        ({"recipients": ["alice"], "fallback_recipients": ["Ghost-1"]}, "fallback_recipients", "invalid_service", {}),
        ({"recipients": ["alice", "ghost"]}, "recipients", "unknown_service", {"service": "ghost"}),
        ({"recipients": ["alice"], "fallback_recipients": ["ghost"]}, "fallback_recipients", "unknown_service", {}),
        (
            {"recipients": ["alice", "bob"], "fallback_recipients": ["Notify.BOB"]},
            "fallback_recipients",
            "fallback_overlap",
            {"service": "bob"},
        ),
        # An action that needs an entity is not a recipient, even if the notify integration has it.
        ({"recipients": ["send_message"]}, "recipients", "unknown_service", {"service": "send_message"}),
    ],
    ids=[
        "no_recipients",
        "invalid_service",
        "invalid_fallback",
        "unknown_service",
        "unknown_fallback",
        "fallback_overlap",
        "send_message",
    ],
)
async def test_user_step_errors(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    values: dict[str, Any],
    field: str,
    code: str,
    placeholders: dict[str, str],
) -> None:
    """Each error shows on its field with its placeholders, the form keeps what was typed, and a fix goes through."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert "send_message" in hass.services.async_services_for_domain("notify")

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"calendar_entity": CALENDAR, **values})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {field: code}
    assert placeholders.items() <= result["description_placeholders"].items()
    assert _suggested(result)["recipients"] == values["recipients"]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"calendar_entity": CALENDAR, "recipients": ["alice"]}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_step_aborts_for_a_calendar_that_has_a_notifier(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A second notifier for the same calendar is refused."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"calendar_entity": CALENDAR, "recipients": ["bob"]}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_user_step_validates_before_it_aborts_for_a_duplicate(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The recipients are checked first: a duplicate calendar with a bad recipient shows the error, not the abort."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"calendar_entity": CALENDAR, "recipients": ["ghost"]}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"recipients": "unknown_service"}


# --- the options flow -----------------------------------------------------------------------------------------------


async def test_options_flow_has_three_steps_and_saves_the_entry(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """General, reminders, texts: the entry is written after the last step only."""
    freezer.move_to(T_EARLY)
    entry = make_entry({"recipients": ["alice"]})
    await setup_entry(hass, entry)

    init = await _options(hass)
    assert init["last_step"] is False
    reminders = await _step(hass, init, {**GENERAL, "recipients": ["alice", "bob"], "group": True})
    assert (reminders["step_id"], reminders["last_step"]) == ("reminders", False)
    assert entry.options["recipients"] == ["alice"]
    texts = await _step(hass, reminders, {**REMINDERS, "all_day_time": "09:15:00"})
    assert (texts["step_id"], texts["last_step"]) == ("texts", True)
    assert entry.options["recipients"] == ["alice"]
    done = await _step(hass, texts, {**TEXTS, "ongoing_text": "already going: {event_name}"})
    await hass.async_block_till_done(wait_background_tasks=True)

    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["recipients"] == ["alice", "bob"]
    assert entry.options["group"] is True
    assert entry.options["all_day_time"] == "09:15:00"
    assert entry.options["ongoing_text"] == "already going: {event_name}"
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.config.group is True
    assert entry.runtime_data.config.recipients == ("alice", "bob")


@pytest.mark.parametrize("language", ["en", "fr"])
async def test_options_forms_are_filled_with_the_defaults_of_the_language(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, language: str
) -> None:
    """An entry that stores no rule and no text shows the default ones, in the language of Home Assistant."""
    freezer.move_to(T_EARLY)
    hass.config.language = language
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"calendar_entity": CALENDAR},
        options={"recipients": ["alice"]},
        unique_id=CALENDAR,
        entry_id=ENTRY_ID,
    )
    await setup_entry(hass, entry)
    texts = _common(language)

    init = await _options(hass)
    assert _suggested(init) == {
        "recipients": ["alice"],
        "fallback_recipients": [],
        "expiry_hours": 0.5,
        "missed_enabled": True,
        "missed_expiry_hours": 24.0,
        "group": False,
        "catch_up": "latest_only",
    }
    reminders = await _step(hass, init, GENERAL)
    assert _suggested(reminders) == {
        "reminders": f"-15min | {texts['default_reminder_before']}\n0 | {texts['default_reminder_start']}",
        "all_day_mode": "notify",
        "all_day_time": "08:00:00",
        "all_day_reminders": f"1d | {texts['default_all_day_before']}\n0 | {texts['default_all_day_start']}",
    }
    assert "{calendar_name}" in reminders["description_placeholders"]["markers"]
    form = await _step(hass, reminders, REMINDERS)
    assert _suggested(form) == {
        "title_text": "{calendar_name}",
        "ongoing_text": texts["default_ongoing"],
        "past_text": texts["default_past"],
        "missed_text": texts["default_missed"],
    }
    assert form["description_placeholders"]["missed_by"] == "{missed_by}"


@pytest.mark.parametrize(
    ("general", "field", "code", "placeholders"),
    [
        ({"recipients": []}, "recipients", "no_recipients", {}),
        ({"recipients": ["bad name"]}, "recipients", "invalid_service", {"service": "bad name"}),
        ({"recipients": ["ghost"]}, "recipients", "unknown_service", {"service": "ghost"}),
        ({"fallback_recipients": ["alice"]}, "fallback_recipients", "fallback_overlap", {"service": "alice"}),
    ],
)
async def test_options_general_step_errors(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    general: dict[str, Any],
    field: str,
    code: str,
    placeholders: dict[str, str],
) -> None:
    """The general step shows its error on the right field and keeps the typed values."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    result = await _step(hass, await _options(hass), {**GENERAL, **general})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    assert result["errors"] == {field: code}
    assert placeholders.items() <= result["description_placeholders"].items()
    assert _suggested(result)["recipients"] == general.get("recipients", ["alice"])

    result = await _step(hass, result, GENERAL)

    assert result["step_id"] == "reminders"


async def test_options_general_step_accepts_stored_recipients_whose_service_is_gone(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A recipient or fallback already stored is kept even if its service is not registered now (the app may be off)."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"recipients": ["alice", "ghost"], "fallback_recipients": ["phantom"]}))

    # Typed with the prefix and another case, the stored name is still recognised.
    result = await _step(
        hass,
        await _options(hass),
        {**GENERAL, "recipients": ["alice", "notify.Ghost"], "fallback_recipients": ["phantom"], "expiry_hours": 1},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reminders"
    assert not result.get("errors")


@pytest.mark.parametrize(
    ("general", "field", "service"),
    [
        ({"recipients": ["alice", "ghost", "newbie"]}, "recipients", "newbie"),
        ({"recipients": ["alice", "ghost"], "fallback_recipients": ["phantom", "newbie"]}, "fallback_recipients", None),
    ],
    ids=["new_recipient", "new_fallback"],
)
async def test_options_general_step_checks_only_the_services_newly_added(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    general: dict[str, Any],
    field: str,
    service: str | None,
) -> None:
    """With stored services that are gone, a newly typed unknown service is still refused, alone."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"recipients": ["alice", "ghost"], "fallback_recipients": ["phantom"]}))

    result = await _step(hass, await _options(hass), {**GENERAL, **general})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    assert result["errors"] == {field: "unknown_service"}
    if service is not None:
        assert result["description_placeholders"]["service"] == service
    assert _suggested(result)["recipients"] == general["recipients"]


@pytest.mark.parametrize("field", ["expiry_hours", "missed_expiry_hours"])
@pytest.mark.parametrize("value", [0.05, 169])
async def test_options_hours_out_of_range_are_refused_by_the_form(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    field: str,
    value: float,
) -> None:
    """The number box itself refuses a duration out of 0.1 to 168 hours, before the validation sees it."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    init = await _options(hass)

    with pytest.raises(InvalidData):
        await _step(hass, init, {**GENERAL, field: value})


@pytest.mark.parametrize(
    ("values", "field", "code", "placeholders"),
    [
        ({"reminders": "garbage"}, "reminders", "invalid_line", {"line": "garbage"}),
        ({"reminders": "x | text"}, "reminders", "invalid_line", {}),
        ({"reminders": "-99999 | x\n0 | y"}, "reminders", "invalid_offset", {"value": "-69d10h39"}),
        ({"reminders": "-10081 | x\n0 | y"}, "reminders", "invalid_offset", {"value": "-7d1min"}),
        ({"reminders": "-8d | x\n0 | y"}, "reminders", "invalid_offset", {"value": "-8d"}),
        ({"reminders": "10081 | x\n0 | y"}, "reminders", "invalid_offset", {"value": "7d1min"}),
        ({"reminders": "0 | a\n0 | b"}, "reminders", "duplicate_offset", {"value": "0"}),
        ({"reminders": ""}, "reminders", "no_reminders", {}),
        ({"reminders": "0 |   "}, "reminders", "empty_text", {}),
        ({"reminders": "0 | " + "x" * 1001}, "reminders", "text_too_long", {"max": "1000"}),
        ({"reminders": "0 | {nope}"}, "reminders", "unknown_marker", {"marker": "nope"}),
        ({"reminders": "0 | {missed_by}"}, "reminders", "unknown_marker", {"marker": "missed_by"}),
        ({"reminders": "0 | {event_name"}, "reminders", "invalid_template", {}),
        ({"reminders": "-15 | soon"}, "reminders", "missed_requires_start_reminder", {}),
        ({"all_day_reminders": "99 | x\n0 | y"}, "all_day_reminders", "invalid_days", {"value": "99d"}),
        ({"all_day_reminders": "8 | x\n0 | y"}, "all_day_reminders", "invalid_days", {"value": "8d"}),
        ({"all_day_reminders": "1 | a\n1 | b\n0 | c"}, "all_day_reminders", "duplicate_days", {"value": "1d"}),
        ({"all_day_reminders": "1 | tomorrow"}, "all_day_reminders", "missed_requires_day0_reminder", {}),
        ({"all_day_reminders": ""}, "all_day_reminders", "no_reminders", {}),
    ],
)
async def test_options_reminders_step_errors(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    values: dict[str, Any],
    field: str,
    code: str,
    placeholders: dict[str, str],
) -> None:
    """Each error of the reminders step shows on its field with its placeholders; a fix moves on to the texts."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    form = await _to_reminders(hass)

    result = await _step(hass, form, {**REMINDERS, **values})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reminders"
    assert result["errors"] == {field: code}
    assert placeholders.items() <= result["description_placeholders"].items()
    assert "markers" in result["description_placeholders"]
    assert _suggested(result)[field] == values[field]

    result = await _step(hass, result, REMINDERS)

    assert result["step_id"] == "texts"


@pytest.mark.parametrize(
    ("values", "field", "code", "placeholders"),
    [
        ({"title_text": ""}, "title_text", "empty_text", {}),
        ({"ongoing_text": "x" * 1001}, "ongoing_text", "text_too_long", {"max": "1000"}),
        ({"past_text": "{nope}"}, "past_text", "unknown_marker", {"marker": "nope"}),
        # Only the missed text may name the services that missed the event.
        ({"ongoing_text": "{missed_by}"}, "ongoing_text", "unknown_marker", {"marker": "missed_by"}),
        ({"missed_text": "{"}, "missed_text", "invalid_template", {}),
    ],
)
async def test_options_texts_step_errors(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    values: dict[str, Any],
    field: str,
    code: str,
    placeholders: dict[str, str],
) -> None:
    """Each error of the texts step shows on its field; a fix saves the entry."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    form = await _to_texts(hass)

    result = await _step(hass, form, {**TEXTS, **values})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "texts"
    assert result["errors"] == {field: code}
    assert placeholders.items() <= result["description_placeholders"].items()
    assert _suggested(result)[field] == values[field]

    result = await _step(hass, result, TEXTS)

    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_options_hours_are_stored_as_floats(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Whole numbers typed in the hour boxes are stored as floats, like the defaults."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    options = await _finish(hass, general={"expiry_hours": 1, "missed_expiry_hours": 48})

    assert options["expiry_hours"] == 1.0
    assert options["missed_expiry_hours"] == 48.0
    assert isinstance(options["expiry_hours"], float)
    assert isinstance(options["missed_expiry_hours"], float)


async def test_options_defaults_are_not_stored_and_edits_are(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Texts and rule lists left at the default are dropped (they follow the language); an edit is stored."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    await setup_entry(hass, entry)
    texts = _common("en")
    defaults = {
        "reminders": f"-15min | {texts['default_reminder_before']}\n0 | {texts['default_reminder_start']}",
        "all_day_reminders": f"1d | {texts['default_all_day_before']}\n0 | {texts['default_all_day_start']}",
    }
    default_texts = {
        "title_text": "{calendar_name}",
        "ongoing_text": texts["default_ongoing"],
        "past_text": texts["default_past"],
        "missed_text": "my own missed text for {event_name}",
    }

    options = await _finish(hass, reminders=defaults, texts=default_texts)

    for key in ("reminders", "all_day_reminders", "title_text", "ongoing_text", "past_text"):
        assert key not in options
    assert options["missed_text"] == "my own missed text for {event_name}"
    assert options["expiry_hours"] == 0.5
    assert options["all_day_mode"] == "notify"
    assert entry.runtime_data.config.reminders[0].text == texts["default_reminder_before"]


async def test_options_edited_reminder_list_is_stored_whole(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """One edited rule makes the whole list a stored one, in canonical form."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    options = await _finish(hass, reminders={"reminders": "+30 | later\n0 | now\n-60 | much sooner"})

    assert options["reminders"] == [
        {"offset": -60, "text": "much sooner"},
        {"offset": 0, "text": "now"},
        {"offset": 30, "text": "later"},
    ]
    assert options["all_day_reminders"] == [
        {"days": 1, "text": "tomorrow {event_name}"},
        {"days": 0, "text": "today {event_name}"},
    ]


async def test_options_reminders_accept_durations_and_store_numbers(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Durations are stored as minutes and days (integers), whatever the notation typed."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    options = await _finish(
        hass,
        reminders={
            "reminders": "-1d12h | in a day and a half\n 0 | now\n2 h 5 | later",
            "all_day_reminders": "2j | in two days\n0d | today",
        },
    )

    assert options["reminders"] == [
        {"offset": -2160, "text": "in a day and a half"},
        {"offset": 0, "text": "now"},
        {"offset": 125, "text": "later"},
    ]
    assert options["all_day_reminders"] == [{"days": 2, "text": "in two days"}, {"days": 0, "text": "today"}]


async def test_options_reminders_form_shows_the_canonical_durations(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The reminders form writes the stored numbers back in the compact notation."""
    freezer.move_to(T_EARLY)
    await setup_entry(
        hass,
        make_entry(
            {
                "reminders": [{"offset": 245, "text": "a"}, {"offset": -2160, "text": "b"}, {"offset": 0, "text": "c"}],
                "all_day_reminders": [{"days": 0, "text": "d"}, {"days": 2, "text": "e"}],
            }
        ),
    )

    form = await _to_reminders(hass)

    assert _suggested(form)["reminders"] == "-1d12h | b\n0 | c\n4h05 | a"
    assert _suggested(form)["all_day_reminders"] == "2d | e\n0 | d"


async def test_options_reminders_at_the_bounds_are_saved(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Seven days before and after for timed events, seven days before for all-day events, are accepted."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    options = await _finish(
        hass,
        reminders={"reminders": "-7d | far\n0 | now\n7d | late", "all_day_reminders": "7d | far\n0 | today"},
    )

    assert options["reminders"] == [
        {"offset": -10080, "text": "far"},
        {"offset": 0, "text": "now"},
        {"offset": 10080, "text": "late"},
    ]
    assert options["all_day_reminders"] == [{"days": 7, "text": "far"}, {"days": 0, "text": "today"}]


async def test_options_rules_stored_out_of_bounds_work_but_cannot_be_saved_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """An entry saved with the former limits still starts and fills the form; saving it unchanged is refused."""
    freezer.move_to(T_EARLY)
    entry = make_entry(
        {
            "reminders": [{"offset": -20160, "text": "far"}, {"offset": 0, "text": "now"}],
            "all_day_reminders": [{"days": 28, "text": "far"}, {"days": 0, "text": "today"}],
        }
    )
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED

    form = await _to_reminders(hass)

    assert _suggested(form)["reminders"] == "-14d | far\n0 | now"
    assert _suggested(form)["all_day_reminders"] == "28d | far\n0 | today"

    result = await _step(hass, form, {**REMINDERS, **_suggested(form)})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reminders"
    assert result["errors"] == {"reminders": "invalid_offset", "all_day_reminders": "invalid_days"}
    assert entry.options["reminders"][0] == {"offset": -20160, "text": "far"}


async def test_options_ignored_all_day_events_skip_the_validation_of_their_field(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """With all-day events ignored a broken all-day field is accepted and the stored all-day rules are kept."""
    freezer.move_to(T_EARLY)
    kept = [{"days": 2, "text": "in two days"}, {"days": 0, "text": "today"}]
    await setup_entry(hass, make_entry({"all_day_reminders": kept}))

    options = await _finish(hass, reminders={"all_day_mode": "ignore", "all_day_reminders": "complete garbage"})

    assert options["all_day_mode"] == "ignore"
    assert options["all_day_reminders"] == kept


async def test_options_ignored_all_day_events_store_a_valid_field(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """With all-day events ignored a valid all-day field is still stored, ready for when they are notified again."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    options = await _finish(hass, reminders={"all_day_mode": "ignore", "all_day_reminders": "3 | in three days"})

    assert options["all_day_reminders"] == [{"days": 3, "text": "in three days"}]


@pytest.mark.parametrize(
    ("typed", "stored"), [("08:30", "08:30:00"), ("21:05:09", "21:05:09"), ("00:00:00", "00:00:00")]
)
async def test_options_all_day_time_is_normalised(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    typed: str,
    stored: str,
) -> None:
    """The time of the all-day reminders is stored as ``HH:MM:SS``."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    options = await _finish(hass, reminders={"all_day_time": typed})

    assert options["all_day_time"] == stored


def test_options_unreadable_all_day_time_falls_back_to_the_default() -> None:
    """A time the selector would have refused (it cannot happen through the form) becomes the default time."""
    flow = NeverMissOptionsFlow()
    flow._current = default_options(DEFAULT_TEXTS)

    rules = flow._rules_from({**REMINDERS, "all_day_time": "not a time"})

    assert rules["all_day_time"] == DEFAULT_ALL_DAY_TIME


async def test_options_clearing_the_fallback_recipients(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The fallback field shows what is stored; submitted empty or absent it clears the list."""
    freezer.move_to(T_EARLY)
    entry = make_entry({"fallback_recipients": ["backup"]})
    await setup_entry(hass, entry)
    assert _suggested(await _options(hass))["fallback_recipients"] == ["backup"]

    options = await _finish(hass, general={"fallback_recipients": []})
    assert options["fallback_recipients"] == []
    assert entry.runtime_data.config.fallback_recipients == ()

    options = await _finish(hass)
    assert options["fallback_recipients"] == []


async def test_options_missed_notices_off_needs_no_start_reminder_and_drops_the_queued_ones(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """Without missed notices no reminder at 0 is required; the notices queued and not sent are dropped at the reload."""
    freezer.move_to(T_EARLY)
    notify.failing["alice"] = "offline"
    state = NotifierState.empty()
    notice = MissedNotice(
        event_key(CALENDAR, EVENT),
        "o0",
        "alice",
        EVENT,
        created_at=EVENT.start.replace(hour=7),
        expire_at=EVENT.start.replace(day=11),
        is_fallback=False,
    )
    state.missed[notice.key] = notice
    prefill_store(hass_storage, state)
    entry = make_entry()
    coordinator = await setup_entry(hass, entry)
    assert list(coordinator.state.missed) == [notice.key]

    options = await _finish(
        hass,
        general={"missed_enabled": False},
        reminders={"reminders": "-15 | soon", "all_day_reminders": "1 | tomorrow"},
    )

    assert options["missed_enabled"] is False
    assert entry.runtime_data.state.missed == {}


async def test_options_missed_notices_on_keep_the_queued_ones(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """With missed notices on (the default) the queued notices survive the reload."""
    freezer.move_to(T_EARLY)
    notify.failing["alice"] = "offline"
    state = NotifierState.empty()
    notice = MissedNotice(
        event_key(CALENDAR, EVENT),
        "o0",
        "alice",
        EVENT,
        created_at=EVENT.start.replace(hour=7),
        expire_at=EVENT.start.replace(day=11),
        is_fallback=False,
    )
    state.missed[notice.key] = notice
    prefill_store(hass_storage, state)
    entry = make_entry()
    await setup_entry(hass, entry)

    options = await _finish(hass, general={"missed_enabled": True, "group": True})

    assert options["missed_enabled"] is True
    assert list(entry.runtime_data.state.missed) == [notice.key]


async def test_options_reload_keeps_the_queue(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """Saving the options reloads the entry; the steps waiting to be retried are still there, with their attempts."""
    notify.failing["alice"] = "offline"
    entry, first = await setup_notifier(hass, freezer, T_BEFORE)
    (key,) = first.state.pending
    assert first.state.pending[key].attempts == 1

    await _finish(hass, general={"group": True})

    second = entry.runtime_data
    assert second is not first
    assert list(second.state.pending) == [key]
    assert second.state.pending[key].attempts == 2
    assert second.config.group is True
    assert storage_key(ENTRY_ID) in hass_storage

    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 07:51:00+00:00")

    assert [message.message for message in notify.to("alice")] == ["before Meeting"]
