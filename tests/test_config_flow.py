"""Tests of the config flow (one step) and of the options flow (four steps)."""

# pylint: disable=protected-access,too-many-arguments,too-many-positional-arguments

import json
from pathlib import Path
from typing import Any

from custom_components.calendar_nevermiss.config_flow import NeverMissOptionsFlow
from custom_components.calendar_nevermiss.const import DEFAULT_ALL_DAY_TIME, DOMAIN
from custom_components.calendar_nevermiss.models import MissedNotice, NotifierState, default_options, event_key
from custom_components.calendar_nevermiss.store import storage_key
from freezegun.api import FrozenDateTimeFactory
import probatio
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.helpers import config_validation as cv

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


def _timed(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    """Return the items of the timed reminders field, as the object selector submits them."""
    return [{"offset": left, "text": text} for left, text in pairs]


def _all_day(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    """Return the items of the all-day reminders field, as the object selector submits them."""
    return [{"days": left, "text": text} for left, text in pairs]


GENERAL: dict[str, Any] = {
    "recipients": ["alice"],
    "expiry_minutes": "30min",
    "missed_enabled": True,
    "missed_expiry_minutes": "1d",
    "group": False,
    "catch_up": "latest_only",
}
TIMED: dict[str, Any] = {
    "timed_mode": "notify",
    "timed_ignored_log": False,
    "reminders": _timed(("-15", "before {event_name}"), ("0", "start {event_name}")),
}
ALL_DAY: dict[str, Any] = {
    "all_day_mode": "notify",
    "all_day_ignored_log": False,
    "all_day_time": "08:00:00",
    "all_day_reminders": _all_day(("1", "tomorrow {event_name}"), ("0", "today {event_name}")),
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


async def _to_timed(hass: HomeAssistant, general: dict[str, Any] | None = None) -> Any:
    """Open the options flow and submit the general step; return the timed events form."""
    result = await _step(hass, await _options(hass), {**GENERAL, **(general or {})})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reminders"
    return result


async def _to_all_day(
    hass: HomeAssistant, timed: dict[str, Any] | None = None, general: dict[str, Any] | None = None
) -> Any:
    """Open the options flow up to the all-day events form."""
    result = await _step(hass, await _to_timed(hass, general), {**TIMED, **(timed or {})})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "all_day"
    return result


async def _to_texts(
    hass: HomeAssistant,
    all_day: dict[str, Any] | None = None,
    timed: dict[str, Any] | None = None,
    **general: Any,
) -> Any:
    """Open the options flow up to the texts form."""
    result = await _step(hass, await _to_all_day(hass, timed, general), {**ALL_DAY, **(all_day or {})})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "texts"
    return result


async def _finish(hass: HomeAssistant, entry_id: str = ENTRY_ID, **steps: dict[str, Any]) -> dict[str, Any]:
    """Run the four steps with the given values over the defaults above, wait for the reload, return the options.

    ``steps`` may hold ``general``, ``timed``, ``all_day`` and ``texts``.
    """
    result = await _step(hass, await _options(hass, entry_id), {**GENERAL, **steps.get("general", {})})
    result = await _step(hass, result, {**TIMED, **steps.get("timed", {})})
    result = await _step(hass, result, {**ALL_DAY, **steps.get("all_day", {})})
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


async def test_options_flow_has_four_steps_and_saves_the_entry(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """General, timed events, all-day events, texts: the entry is written after the last step only."""
    freezer.move_to(T_EARLY)
    entry = make_entry({"recipients": ["alice"]})
    await setup_entry(hass, entry)

    init = await _options(hass)
    assert init["last_step"] is False
    timed = await _step(hass, init, {**GENERAL, "recipients": ["alice", "bob"], "group": True})
    assert (timed["step_id"], timed["last_step"]) == ("reminders", False)
    assert entry.options["recipients"] == ["alice"]
    all_day = await _step(hass, timed, TIMED)
    assert (all_day["step_id"], all_day["last_step"]) == ("all_day", False)
    assert entry.options["recipients"] == ["alice"]
    texts = await _step(hass, all_day, {**ALL_DAY, "all_day_time": "09:15:00"})
    assert (texts["step_id"], texts["last_step"]) == ("texts", True)
    assert entry.options["recipients"] == ["alice"]
    assert "all_day_time" not in entry.options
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


async def test_options_flow_pages_have_their_own_fields(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The time of the all-day reminders is on the all-day page; the modes and log flags are on their own pages."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    init = await _options(hass)
    timed = await _step(hass, init, GENERAL)
    all_day = await _step(hass, timed, TIMED)
    texts = await _step(hass, all_day, ALL_DAY)

    def fields(result: Any) -> set[str]:
        return {str(marker) for marker in result["data_schema"].schema}

    assert fields(init) == {
        "recipients",
        "fallback_recipients",
        "expiry_minutes",
        "missed_enabled",
        "missed_expiry_minutes",
        "group",
        "catch_up",
    }
    assert fields(timed) == {"timed_mode", "timed_ignored_log", "reminders"}
    assert fields(all_day) == {"all_day_mode", "all_day_ignored_log", "all_day_time", "all_day_reminders"}
    assert fields(texts) == {"title_text", "ongoing_text", "past_text", "missed_text"}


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
        "expiry_minutes": "30min",
        "missed_enabled": True,
        "missed_expiry_minutes": "1d",
        "group": False,
        "catch_up": "latest_only",
    }
    timed = await _step(hass, init, GENERAL)
    assert _suggested(timed) == {
        "timed_mode": "notify",
        "timed_ignored_log": False,
        "reminders": _timed(("-15min", texts["default_reminder_before"]), ("0", texts["default_reminder_start"])),
    }
    assert "{calendar_name}" in timed["description_placeholders"]["markers"]
    all_day = await _step(hass, timed, TIMED)
    assert _suggested(all_day) == {
        "all_day_mode": "notify",
        "all_day_ignored_log": False,
        "all_day_time": "08:00:00",
        "all_day_reminders": _all_day(("1d", texts["default_all_day_before"]), ("0", texts["default_all_day_start"])),
    }
    assert "{calendar_name}" in all_day["description_placeholders"]["markers"]
    form = await _step(hass, all_day, ALL_DAY)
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


@pytest.mark.parametrize("field", ["expiry_minutes", "missed_expiry_minutes"])
@pytest.mark.parametrize(
    ("value", "code", "placeholders"),
    [
        ("5min", "invalid_expiry", {"min": "6min", "max": "7d"}),
        ("0min", "invalid_expiry", {"min": "6min", "max": "7d"}),
        ("8d", "invalid_expiry", {"min": "6min", "max": "7d"}),
        ("169h", "invalid_expiry", {"min": "6min", "max": "7d"}),
        ("30", "invalid_duration", {}),
        ("15", "invalid_duration", {}),
        ("-30min", "invalid_duration", {}),
        ("+1h", "invalid_duration", {}),
        ("soon", "invalid_duration", {}),
        ("", "invalid_duration", {}),
    ],
)
async def test_options_general_step_expiry_errors(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    field: str,
    value: str,
    code: str,
    placeholders: dict[str, str],
) -> None:
    """A wrong expiry text shows its error on its field, with the bounds, keeps what was typed; a fix moves on."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    result = await _step(hass, await _options(hass), {**GENERAL, field: value})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    assert result["errors"] == {field: code}
    assert placeholders.items() <= result["description_placeholders"].items()
    assert _suggested(result)[field] == value

    result = await _step(hass, result, GENERAL)

    assert result["step_id"] == "reminders"


@pytest.mark.parametrize("field", ["expiry_minutes", "missed_expiry_minutes"])
@pytest.mark.parametrize("value", ["6min", "7d", "7 D", "168h", "1h30", "1j", "2 h"])
async def test_options_general_step_expiry_bounds_are_accepted(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    field: str,
    value: str,
) -> None:
    """The bounds, 6 minutes and 7 days, and the usual notations, are accepted."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    result = await _step(hass, await _options(hass), {**GENERAL, field: value})

    assert result["step_id"] == "reminders"
    assert not result.get("errors")


async def test_options_general_step_both_expiry_fields_have_their_error(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Both expiry fields wrong at once: each shows its own error, and the placeholders of the out-of-bounds one."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    result = await _step(hass, await _options(hass), {**GENERAL, "expiry_minutes": "2", "missed_expiry_minutes": "9d"})

    assert result["errors"] == {"expiry_minutes": "invalid_duration", "missed_expiry_minutes": "invalid_expiry"}
    assert result["description_placeholders"]["min"] == "6min"
    assert result["description_placeholders"]["max"] == "7d"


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
        {
            **GENERAL,
            "recipients": ["alice", "notify.Ghost"],
            "fallback_recipients": ["phantom"],
            "expiry_minutes": "1h",
        },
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


@pytest.mark.parametrize(
    ("reminders", "code", "placeholders"),
    [
        (_timed(("garbage", "text")), "invalid_line", {"line": "garbage | text"}),
        (_timed(("x", "text")), "invalid_line", {}),
        (_timed(("", "hello")), "invalid_line", {"line": " | hello"}),
        (_timed(("  abc ", "two\nlines")), "invalid_line", {"line": "abc | two lines"}),
        (_timed(("0 | x", "y")), "invalid_line", {"line": "0 | x | y"}),
        (_timed(("-99999", "x"), ("0", "y")), "invalid_offset", {"value": "-69d10h39"}),
        (_timed(("-10081", "x"), ("0", "y")), "invalid_offset", {"value": "-7d1min"}),
        (_timed(("-8d", "x"), ("0", "y")), "invalid_offset", {"value": "-8d"}),
        (_timed(("10081", "x"), ("0", "y")), "invalid_offset", {"value": "7d1min"}),
        (_timed(("0", "a"), ("0", "b")), "duplicate_offset", {"value": "0"}),
        (_timed(("15min", "a"), ("0h15", "b"), ("0", "c")), "duplicate_offset", {"value": "15min"}),
        (_timed(("0", "   ")), "empty_text", {}),
        (_timed(("-15", "x"), ("0", "")), "empty_text", {}),
        (_timed(("0", "x" * 1001)), "text_too_long", {"max": "1000"}),
        (_timed(("0", "{nope}")), "unknown_marker", {"marker": "nope"}),
        (_timed(("0", "{missed_by}")), "unknown_marker", {"marker": "missed_by"}),
        (_timed(("0", "{event_name")), "invalid_template", {}),
        (_timed(("-15", "soon")), "missed_requires_start_reminder", {}),
    ],
    ids=[
        "garbage",
        "invalid_duration",
        "text_only",
        "line_collapsed",
        "bar_in_the_duration",
        "far_before",
        "just_before_the_bound",
        "days_before",
        "just_after_the_bound",
        "duplicate",
        "duplicate_notations",
        "blank_text",
        "empty_text",
        "text_too_long",
        "unknown_marker",
        "missed_by",
        "invalid_template",
        "missed_start",
    ],
)
async def test_options_timed_step_errors(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    reminders: list[dict[str, str]],
    code: str,
    placeholders: dict[str, str],
) -> None:
    """Each error of the timed events step shows on its field with its placeholders; a fix moves on."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    form = await _to_timed(hass)

    result = await _step(hass, form, {**TIMED, "reminders": reminders})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reminders"
    assert result["errors"] == {"reminders": code}
    assert placeholders.items() <= result["description_placeholders"].items()
    assert "markers" in result["description_placeholders"]
    assert _suggested(result)["reminders"] == reminders

    result = await _step(hass, result, TIMED)

    assert result["step_id"] == "all_day"


@pytest.mark.parametrize(
    ("reminders", "code", "placeholders"),
    [
        (_all_day(("99", "x"), ("0", "y")), "invalid_days", {"value": "99d"}),
        (_all_day(("8", "x"), ("0", "y")), "invalid_days", {"value": "8d"}),
        (_all_day(("1", "a"), ("1", "b"), ("0", "c")), "duplicate_days", {"value": "1d"}),
        (_all_day(("1d", "a"), ("1j", "b"), ("0", "c")), "duplicate_days", {"value": "1d"}),
        (_all_day(("2h", "x"), ("0", "y")), "invalid_line", {"line": "2h | x"}),
        (_all_day(("", "hello")), "invalid_line", {"line": " | hello"}),
        (_all_day(("0", " ")), "empty_text", {}),
        (_all_day(("0", "{nope}")), "unknown_marker", {"marker": "nope"}),
        (_all_day(("1", "tomorrow")), "missed_requires_day0_reminder", {}),
    ],
    ids=[
        "far",
        "just_after_the_bound",
        "duplicate",
        "duplicate_notations",
        "hours",
        "text_only",
        "blank_text",
        "unknown_marker",
        "missed_day_zero",
    ],
)
async def test_options_all_day_step_errors(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    reminders: list[dict[str, str]],
    code: str,
    placeholders: dict[str, str],
) -> None:
    """Each error of the all-day events step shows on its field with its placeholders; a fix moves on."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    form = await _to_all_day(hass)

    result = await _step(hass, form, {**ALL_DAY, "all_day_reminders": reminders})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "all_day"
    assert result["errors"] == {"all_day_reminders": code}
    assert placeholders.items() <= result["description_placeholders"].items()
    assert "markers" in result["description_placeholders"]
    assert _suggested(result)["all_day_reminders"] == reminders

    result = await _step(hass, result, ALL_DAY)

    assert result["step_id"] == "texts"


# --- the reminder lists are object selectors ---------------------------------------------------------------------------

LIST_STEPS = [("reminders", "reminders", "offset"), ("all_day", "all_day_reminders", "days")]
LIST_STEP_IDS = ["timed", "all_day"]


async def _to_list_step(hass: HomeAssistant, step: str) -> Any:
    """Open the options flow up to the timed or the all-day form."""
    return await (_to_timed(hass) if step == "reminders" else _to_all_day(hass))


def _serialised(result: Any) -> dict[str, dict[str, Any]]:
    """Return the fields of a form as the frontend gets them, by name."""
    fields = probatio.to_field_list(result["data_schema"], custom_serializer=cv.custom_serializer)
    return {field["name"]: field for field in fields}


@pytest.mark.parametrize(("step", "field", "duration"), LIST_STEPS, ids=LIST_STEP_IDS)
async def test_options_reminders_field_is_a_list_of_objects_with_two_required_fields(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    step: str,
    field: str,
    duration: str,
) -> None:
    """The field is a multiple object selector: a duration and a text, both required, labelled from the translations."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    serialised = _serialised(await _to_list_step(hass, step))

    assert serialised[field]["required"] is False
    selector = serialised[field]["selector"]["object"]
    assert selector["multiple"] is True
    assert set(selector["fields"]) == {duration, "text"}
    assert all(item["required"] is True for item in selector["fields"].values())
    assert set(selector["fields"][duration]["selector"]) == {"text"}
    assert selector["fields"][duration]["selector"]["text"]["multiline"] is False
    assert selector["fields"]["text"]["selector"]["text"]["multiline"] is True
    assert selector["label_field"] == duration
    assert selector["description_field"] == "text"
    assert selector["translation_key"] == field


@pytest.mark.parametrize(("step", "field", "duration"), LIST_STEPS, ids=LIST_STEP_IDS)
async def test_options_reminders_form_is_prefilled_with_the_stored_items(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    step: str,
    field: str,
    duration: str,
) -> None:
    """The suggested value is a list of items holding the compact duration and the text, in canonical order."""
    freezer.move_to(T_EARLY)
    stored = {
        "reminders": [{"offset": 90, "text": "b"}, {"offset": -1440, "text": "a"}],
        "all_day_reminders": [{"days": 0, "text": "d"}, {"days": 3, "text": "c"}],
    }
    await setup_entry(hass, make_entry(stored))

    form = await _to_list_step(hass, step)

    expected = {
        "reminders": [{"offset": "-1d", "text": "a"}, {"offset": "1h30", "text": "b"}],
        "all_day_reminders": [{"days": "3d", "text": "c"}, {"days": "0", "text": "d"}],
    }
    assert _suggested(form)[field] == expected[field]
    assert all(set(item) == {duration, "text"} for item in _suggested(form)[field])


async def test_options_prefilled_items_submitted_unchanged_keep_the_stored_numbers(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """What the form shows is accepted back as it is and gives the same integers (minutes and days)."""
    freezer.move_to(T_EARLY)
    stored = {
        "reminders": [{"offset": 245, "text": "a"}, {"offset": -2160, "text": "b"}, {"offset": 0, "text": "c"}],
        "all_day_reminders": [{"days": 7, "text": "d"}, {"days": 0, "text": "e"}],
    }
    await setup_entry(hass, make_entry(stored))
    timed = await _to_timed(hass)
    all_day = await _step(hass, timed, {**TIMED, **_suggested(timed)})
    texts = await _step(hass, all_day, {**ALL_DAY, **_suggested(all_day)})
    done = await _step(hass, texts, TEXTS)

    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["data"]["reminders"] == [
        {"offset": -2160, "text": "b"},
        {"offset": 0, "text": "c"},
        {"offset": 245, "text": "a"},
    ]
    assert done["data"]["all_day_reminders"] == [{"days": 7, "text": "d"}, {"days": 0, "text": "e"}]


# What the selector refuses, written for the duration key of the page: the old multi-line text, a lone mapping, an item
# with a missing, extra or non-string field, an item of the other page.
BAD_VALUES: dict[str, Any] = {
    "string": lambda _key: "0 | text",
    "two_lines": lambda _key: "-15 | before\n0 | start",
    "single_mapping": lambda key: {key: "0", "text": "x"},
    "no_duration": lambda _key: [{"text": "x"}],
    "no_text": lambda key: [{key: "0"}],
    "extra_key": lambda key: [{key: "0", "text": "x", "other": "y"}],
    "number_duration": lambda key: [{key: 0, "text": "x"}],
    "number_text": lambda key: [{key: "0", "text": 1}],
    "string_item": lambda _key: ["0 | text"],
    "none": lambda _key: None,
    "item_of_the_other_page": lambda key: [{"days" if key == "offset" else "offset": "0", "text": "x"}],
}


@pytest.mark.parametrize(("step", "field", "duration"), LIST_STEPS, ids=LIST_STEP_IDS)
@pytest.mark.parametrize("bad", list(BAD_VALUES))
async def test_options_reminders_field_refuses_a_value_that_is_not_a_list_of_items(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    step: str,
    field: str,
    duration: str,
    bad: str,
) -> None:
    """The selector, not the parser, rejects the old text form and malformed items; the form is still open after."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    form = await _to_list_step(hass, step)
    base = TIMED if step == "reminders" else ALL_DAY

    with pytest.raises(InvalidData):
        await _step(hass, form, {**base, field: BAD_VALUES[bad](duration)})

    result = await _step(hass, form, base)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == ("all_day" if step == "reminders" else "texts")


@pytest.mark.parametrize(
    "reminders", [[], [{"offset": "", "text": ""}, {"offset": " ", "text": " "}]], ids=["empty", "blank"]
)
async def test_options_timed_step_without_reminder_is_refused_when_notified(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    reminders: list[dict[str, str]],
) -> None:
    """An empty list, or one holding only blank items, is ``no_reminders`` for notified timed events."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    result = await _step(hass, await _to_timed(hass), {**TIMED, "reminders": reminders})

    assert result["step_id"] == "reminders"
    assert result["errors"] == {"reminders": "no_reminders"}
    assert _suggested(result)["reminders"] == reminders


async def test_options_timed_step_with_the_field_absent_is_refused_when_notified(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The field is optional in the schema, but a notified kind needs one reminder at least."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    absent = {key: value for key, value in TIMED.items() if key != "reminders"}

    result = await _step(hass, await _to_timed(hass), absent)

    assert result["step_id"] == "reminders"
    assert result["errors"] == {"reminders": "no_reminders"}


@pytest.mark.parametrize("reminders", [[], [{"days": "", "text": ""}]], ids=["empty", "blank"])
async def test_options_all_day_step_without_reminder_is_refused_when_notified(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    reminders: list[dict[str, str]],
) -> None:
    """An empty list, or one holding only blank items, is ``no_reminders`` for notified all-day events."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    result = await _step(hass, await _to_all_day(hass), {**ALL_DAY, "all_day_reminders": reminders})

    assert result["step_id"] == "all_day"
    assert result["errors"] == {"all_day_reminders": "no_reminders"}


async def test_options_all_day_step_with_the_field_absent_is_refused_when_notified(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The all-day field is optional in the schema, but notified all-day events need one reminder at least."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    absent = {key: value for key, value in ALL_DAY.items() if key != "all_day_reminders"}

    result = await _step(hass, await _to_all_day(hass), absent)

    assert result["step_id"] == "all_day"
    assert result["errors"] == {"all_day_reminders": "no_reminders"}


@pytest.mark.parametrize(
    "reminders",
    [[], _all_day(("garbage", "x")), _all_day(("1", "ok"), ("garbage", "x")), _all_day(("0", ""))],
    ids=["empty_list", "unparsable", "one_bad_item", "empty_text"],
)
async def test_options_ignored_all_day_events_keep_the_stored_rules_when_the_field_has_no_valid_list(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    reminders: list[dict[str, str]],
) -> None:
    """An empty list or a list with a bad item, with all-day events ignored, leaves the stored rules untouched."""
    freezer.move_to(T_EARLY)
    kept = [{"days": 2, "text": "in two days"}, {"days": 0, "text": "today"}]
    await setup_entry(hass, make_entry({"all_day_reminders": kept}))

    options = await _finish(hass, all_day={"all_day_mode": "ignore", "all_day_reminders": reminders})

    assert options["all_day_mode"] == "ignore"
    assert options["all_day_reminders"] == kept


async def test_options_ignored_all_day_events_keep_the_stored_rules_when_the_field_is_absent(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The all-day field left out of the submission, with all-day events ignored, keeps the stored rules."""
    freezer.move_to(T_EARLY)
    kept = [{"days": 2, "text": "in two days"}, {"days": 0, "text": "today"}]
    await setup_entry(hass, make_entry({"all_day_reminders": kept}))
    absent = {key: value for key, value in ALL_DAY.items() if key != "all_day_reminders"}

    result = await _step(hass, await _options(hass), GENERAL)
    result = await _step(hass, result, TIMED)
    result = await _step(hass, result, {**absent, "all_day_mode": "ignore"})
    result = await _step(hass, result, TEXTS)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["all_day_reminders"] == kept


async def test_options_ignored_timed_events_keep_the_stored_rules_when_one_item_is_bad(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The list is stored whole or not at all: one bad item keeps the stored rules, the good items are not merged."""
    freezer.move_to(T_EARLY)
    kept = [{"offset": -30, "text": "soon"}, {"offset": 0, "text": "now"}]
    await setup_entry(hass, make_entry({"reminders": kept}))

    options = await _finish(hass, timed={"timed_mode": "ignore", "reminders": _timed(("-1h", "ok"), ("garbage", "x"))})

    assert options["reminders"] == kept


async def test_options_timed_step_keeps_the_typed_mode_and_flag_on_error(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """After an error the form shows the mode and the log flag that were submitted."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    form = await _to_timed(hass)

    result = await _step(hass, form, {"timed_mode": "notify", "timed_ignored_log": True, "reminders": []})

    assert result["errors"] == {"reminders": "no_reminders"}
    assert _suggested(result)["timed_mode"] == "notify"
    assert _suggested(result)["timed_ignored_log"] is True


async def test_options_all_day_step_keeps_the_typed_time_on_error(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """After an error the all-day form shows the time that was submitted."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    form = await _to_all_day(hass)

    result = await _step(hass, form, {**ALL_DAY, "all_day_time": "10:30:00", "all_day_reminders": []})

    assert result["errors"] == {"all_day_reminders": "no_reminders"}
    assert _suggested(result)["all_day_time"] == "10:30:00"


async def test_options_both_kinds_ignored_is_refused_on_the_all_day_page(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Ignoring timed events on page two and all-day events on page three is refused on the mode field of page three."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    await setup_entry(hass, entry)
    form = await _to_all_day(hass, timed={"timed_mode": "ignore"})

    result = await _step(hass, form, {**ALL_DAY, "all_day_mode": "ignore"})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "all_day"
    assert result["errors"] == {"all_day_mode": "nothing_to_notify"}
    assert _suggested(result)["all_day_mode"] == "ignore"

    result = await _step(hass, result, ALL_DAY)

    assert result["step_id"] == "texts"


async def test_options_timed_ignored_all_day_notified_is_saved(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Ignoring one kind alone is allowed; the other kind keeps its checks."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    await setup_entry(hass, entry)

    options = await _finish(hass, timed={"timed_mode": "ignore", "timed_ignored_log": True})

    assert options["timed_mode"] == "ignore"
    assert options["timed_ignored_log"] is True
    assert options["all_day_mode"] == "notify"
    assert entry.runtime_data.config.timed_mode == "ignore"


async def test_options_all_day_ignored_timed_notified_is_saved(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Ignoring all-day events alone is allowed."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    await setup_entry(hass, entry)

    options = await _finish(hass, all_day={"all_day_mode": "ignore", "all_day_ignored_log": True})

    assert options["all_day_mode"] == "ignore"
    assert options["all_day_ignored_log"] is True
    assert options["timed_mode"] == "notify"
    assert entry.runtime_data.config.all_day_mode == "ignore"


async def test_options_missed_start_rule_only_applies_to_a_notified_kind(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """With notices on, a timed field without offset 0 is accepted when timed events are ignored, and refused if not."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    form = await _to_timed(hass)

    refused = await _step(hass, form, {**TIMED, "reminders": _timed(("-15", "soon"))})
    accepted = await _step(hass, form, {**TIMED, "timed_mode": "ignore", "reminders": _timed(("-15", "soon"))})

    assert refused["errors"] == {"reminders": "missed_requires_start_reminder"}
    assert accepted["step_id"] == "all_day"


async def test_options_ignored_timed_events_skip_the_validation_of_their_field(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """With timed events ignored a broken field is accepted and the stored timed rules are kept."""
    freezer.move_to(T_EARLY)
    kept = [{"offset": -30, "text": "soon"}, {"offset": 0, "text": "now"}]
    await setup_entry(hass, make_entry({"reminders": kept}))

    options = await _finish(hass, timed={"timed_mode": "ignore", "reminders": _timed(("complete garbage", "x"))})

    assert options["timed_mode"] == "ignore"
    assert options["reminders"] == kept


@pytest.mark.parametrize(
    "reminders",
    [[], _timed(("garbage", "x")), _timed(("", ""), ("  ", "\n")), _timed(("0", ""))],
    ids=["empty_list", "unparsable", "blank_items", "empty_text"],
)
async def test_options_ignored_timed_events_keep_the_stored_rules_when_the_field_has_no_valid_rule(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    reminders: list[dict[str, str]],
) -> None:
    """An empty or unparsable list with timed events ignored leaves the stored rules as they are."""
    freezer.move_to(T_EARLY)
    kept = [{"offset": -30, "text": "soon"}, {"offset": 0, "text": "now"}]
    await setup_entry(hass, make_entry({"reminders": kept}))

    options = await _finish(hass, timed={"timed_mode": "ignore", "reminders": reminders})

    assert options["reminders"] == kept


async def test_options_ignored_timed_events_keep_the_stored_rules_when_the_field_is_absent(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The reminders field is optional: left out of the submission with timed events ignored, the stored rules stay."""
    freezer.move_to(T_EARLY)
    kept = [{"offset": -30, "text": "soon"}, {"offset": 0, "text": "now"}]
    await setup_entry(hass, make_entry({"reminders": kept}))
    timed = {key: value for key, value in TIMED.items() if key != "reminders"}

    result = await _step(hass, await _options(hass), GENERAL)
    result = await _step(hass, result, {**timed, "timed_mode": "ignore"})
    result = await _step(hass, result, ALL_DAY)
    result = await _step(hass, result, TEXTS)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["timed_mode"] == "ignore"
    assert result["data"]["reminders"] == kept


async def test_options_ignored_timed_events_store_a_valid_field(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """With timed events ignored a valid field is still stored, ready for when they are notified again."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    options = await _finish(hass, timed={"timed_mode": "ignore", "reminders": _timed(("-1h", "in an hour"))})

    assert options["reminders"] == [{"offset": -60, "text": "in an hour"}]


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


@pytest.mark.parametrize(
    ("typed", "missed_typed", "minutes", "missed_minutes", "shown", "missed_shown"),
    [
        ("30min", "1d", 30, 1440, "30min", "1d"),
        ("2h", "36h", 120, 2160, "2h", "1d12h"),
        ("1h30", "1j", 90, 1440, "1h30", "1d"),
        (" 6 MIN ", "7d", 6, 10080, "6min", "7d"),
        ("1d2h", "10080min", 1560, 10080, "1d2h", "7d"),
    ],
)
async def test_options_expiries_are_stored_as_integer_minutes_and_shown_compact(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    typed: str,
    missed_typed: str,
    minutes: int,
    missed_minutes: int,
    shown: str,
    missed_shown: str,
) -> None:
    """The text typed in the expiry boxes is stored as integer minutes, and the next form shows it in compact form."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    await setup_entry(hass, entry)

    options = await _finish(hass, general={"expiry_minutes": typed, "missed_expiry_minutes": missed_typed})

    assert options["expiry_minutes"] == minutes
    assert options["missed_expiry_minutes"] == missed_minutes
    assert isinstance(options["expiry_minutes"], int)
    assert isinstance(options["missed_expiry_minutes"], int)
    assert not isinstance(options["expiry_minutes"], bool)
    assert entry.runtime_data.config.expiry_minutes == minutes
    assert entry.runtime_data.config.missed_expiry_minutes == missed_minutes
    form = _suggested(await _options(hass))
    assert form["expiry_minutes"] == shown
    assert form["missed_expiry_minutes"] == missed_shown


async def test_options_expiry_form_shows_the_stored_minutes_in_compact_form(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The general form turns the stored minutes back into a text: ``30min``, ``1d``, ``4h35``."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"expiry_minutes": 275, "missed_expiry_minutes": 1440}))

    form = _suggested(await _options(hass))

    assert form["expiry_minutes"] == "4h35"
    assert form["missed_expiry_minutes"] == "1d"


@pytest.mark.parametrize("stored", [True, 1.5, "30min", None, [30]])
async def test_options_expiry_form_shows_the_default_for_an_unusable_stored_value(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, stored: Any
) -> None:
    """A stored expiry that is not an integer number of minutes shows the default text."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"expiry_minutes": stored, "missed_expiry_minutes": stored}))

    form = _suggested(await _options(hass))

    assert form["expiry_minutes"] == "30min"
    assert form["missed_expiry_minutes"] == "1d"


@pytest.mark.parametrize("legacy", ["expiry_hours", "missed_expiry_hours", "something_unknown"])
async def test_options_save_drops_the_keys_the_integration_no_longer_knows(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, legacy: str
) -> None:
    """Legacy options such as ``expiry_hours`` are gone from the entry after a save, and the defaults apply."""
    freezer.move_to(T_EARLY)
    entry = make_entry({legacy: 5})
    await setup_entry(hass, entry)
    assert entry.runtime_data.config.expiry_minutes == 30

    options = await _finish(hass)

    assert legacy not in options
    assert options["expiry_minutes"] == 30
    assert options["missed_expiry_minutes"] == 1440


async def test_options_save_stores_the_modes_the_log_flags_and_the_time(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The four new options are written to the entry, with the all-day time as ``HH:MM:SS``."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    options = await _finish(
        hass,
        timed={"timed_mode": "ignore", "timed_ignored_log": True},
        all_day={"all_day_mode": "notify", "all_day_ignored_log": True, "all_day_time": "07:45"},
    )

    assert options["timed_mode"] == "ignore"
    assert options["timed_ignored_log"] is True
    assert options["all_day_mode"] == "notify"
    assert options["all_day_ignored_log"] is True
    assert options["all_day_time"] == "07:45:00"


@pytest.mark.parametrize("key", ["timed_ignored_log", "all_day_ignored_log"])
async def test_options_log_flag_left_out_of_the_form_is_stored_off(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, key: str
) -> None:
    """The log flag is optional in the form: absent, it is stored as False."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"timed_ignored_log": True, "all_day_ignored_log": True}))
    timed = {k: v for k, v in TIMED.items() if k != "timed_ignored_log"}
    all_day = {k: v for k, v in ALL_DAY.items() if k != "all_day_ignored_log"}

    result = await _step(hass, await _options(hass), GENERAL)
    result = await _step(hass, result, timed)
    result = await _step(hass, result, all_day)
    result = await _step(hass, result, TEXTS)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][key] is False


async def test_options_forms_show_the_stored_modes_flags_and_time(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The timed and all-day forms start from what the entry stores."""
    freezer.move_to(T_EARLY)
    await setup_entry(
        hass,
        make_entry(
            {
                "timed_mode": "ignore",
                "timed_ignored_log": True,
                "all_day_mode": "notify",
                "all_day_ignored_log": True,
                "all_day_time": "06:30:00",
            }
        ),
    )

    timed = await _to_timed(hass)
    all_day = await _step(hass, timed, TIMED)

    assert _suggested(timed)["timed_mode"] == "ignore"
    assert _suggested(timed)["timed_ignored_log"] is True
    assert _suggested(all_day)["all_day_mode"] == "notify"
    assert _suggested(all_day)["all_day_ignored_log"] is True
    assert _suggested(all_day)["all_day_time"] == "06:30:00"


async def test_options_defaults_are_not_stored_and_edits_are(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Texts and rule lists left at the default are dropped (they follow the language); an edit is stored."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    await setup_entry(hass, entry)
    texts = _common("en")
    defaults = {
        "reminders": _timed(("-15min", texts["default_reminder_before"]), ("0", texts["default_reminder_start"])),
        "all_day_reminders": _all_day(("1d", texts["default_all_day_before"]), ("0", texts["default_all_day_start"])),
    }
    default_texts = {
        "title_text": "{calendar_name}",
        "ongoing_text": texts["default_ongoing"],
        "past_text": texts["default_past"],
        "missed_text": "my own missed text for {event_name}",
    }

    options = await _finish(
        hass,
        timed={"reminders": defaults["reminders"]},
        all_day={"all_day_reminders": defaults["all_day_reminders"]},
        texts=default_texts,
    )

    for key in ("reminders", "all_day_reminders", "title_text", "ongoing_text", "past_text"):
        assert key not in options
    assert options["missed_text"] == "my own missed text for {event_name}"
    assert options["expiry_minutes"] == 30
    assert options["all_day_mode"] == "notify"
    assert entry.runtime_data.config.reminders[0].text == texts["default_reminder_before"]


async def test_options_edited_reminder_list_is_stored_whole(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """One edited rule makes the whole list a stored one, in canonical form."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    options = await _finish(hass, timed={"reminders": _timed(("+30", "later"), ("0", "now"), ("-60", "much sooner"))})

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
        timed={"reminders": _timed(("-1d12h", "in a day and a half"), (" 0 ", "now"), ("2 h 5", "later"))},
        all_day={"all_day_reminders": _all_day(("2j", "in two days"), ("0d", "today"))},
    )

    assert options["reminders"] == [
        {"offset": -2160, "text": "in a day and a half"},
        {"offset": 0, "text": "now"},
        {"offset": 125, "text": "later"},
    ]
    assert options["all_day_reminders"] == [{"days": 2, "text": "in two days"}, {"days": 0, "text": "today"}]
    for rule in (*options["reminders"], *options["all_day_reminders"]):
        assert set(rule) <= {"offset", "days", "text"}
        assert all(isinstance(value, str) for key, value in rule.items() if key == "text")
        assert all(
            isinstance(value, int) and not isinstance(value, bool) for key, value in rule.items() if key != "text"
        )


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

    timed = await _to_timed(hass)
    all_day = await _step(hass, timed, TIMED)

    assert _suggested(timed)["reminders"] == _timed(("-1d12h", "b"), ("0", "c"), ("4h05", "a"))
    assert _suggested(all_day)["all_day_reminders"] == _all_day(("2d", "e"), ("0", "d"))


async def test_options_reminders_at_the_bounds_are_saved(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Seven days before and after for timed events, seven days before for all-day events, are accepted."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    options = await _finish(
        hass,
        timed={"reminders": _timed(("-7d", "far"), ("0", "now"), ("7d", "late"))},
        all_day={"all_day_reminders": _all_day(("7d", "far"), ("0", "today"))},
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

    timed = await _to_timed(hass)
    assert _suggested(timed)["reminders"] == _timed(("-14d", "far"), ("0", "now"))
    refused_timed = await _step(hass, timed, {**TIMED, **_suggested(timed)})
    assert (refused_timed["step_id"], refused_timed["errors"]) == ("reminders", {"reminders": "invalid_offset"})

    all_day = await _step(hass, refused_timed, TIMED)
    assert _suggested(all_day)["all_day_reminders"] == _all_day(("28d", "far"), ("0", "today"))
    refused_all_day = await _step(hass, all_day, {**ALL_DAY, **_suggested(all_day)})
    assert (refused_all_day["step_id"], refused_all_day["errors"]) == (
        "all_day",
        {"all_day_reminders": "invalid_days"},
    )
    assert entry.options["reminders"][0] == {"offset": -20160, "text": "far"}


async def test_options_ignored_all_day_events_skip_the_validation_of_their_field(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """With all-day events ignored a broken all-day field is accepted and the stored all-day rules are kept."""
    freezer.move_to(T_EARLY)
    kept = [{"days": 2, "text": "in two days"}, {"days": 0, "text": "today"}]
    await setup_entry(hass, make_entry({"all_day_reminders": kept}))

    options = await _finish(
        hass, all_day={"all_day_mode": "ignore", "all_day_reminders": _all_day(("complete garbage", "x"))}
    )

    assert options["all_day_mode"] == "ignore"
    assert options["all_day_reminders"] == kept


async def test_options_ignored_all_day_events_store_a_valid_field(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """With all-day events ignored a valid all-day field is still stored, ready for when they are notified again."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    options = await _finish(
        hass, all_day={"all_day_mode": "ignore", "all_day_reminders": _all_day(("3", "in three days"))}
    )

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

    options = await _finish(hass, all_day={"all_day_time": typed})

    assert options["all_day_time"] == stored


def test_options_general_options_without_a_readable_expiry_drop_the_key() -> None:
    """An expiry text that cannot be read (it cannot happen after the validation) is not stored: the default applies."""
    options = NeverMissOptionsFlow._general_options({"recipients": ["alice"], "expiry_minutes": "30", "group": True})

    assert options == {"recipients": ["alice"], "group": True}


def test_options_unreadable_all_day_time_falls_back_to_the_default() -> None:
    """A time the selector would have refused (it cannot happen through the form) becomes the default time."""
    flow = NeverMissOptionsFlow()
    flow._current = default_options(DEFAULT_TEXTS)

    options = flow._all_day_options({**ALL_DAY, "all_day_time": "not a time"})

    assert options["all_day_time"] == DEFAULT_ALL_DAY_TIME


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
        timed={"reminders": _timed(("-15", "soon"))},
        all_day={"all_day_reminders": _all_day(("1", "tomorrow"))},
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
