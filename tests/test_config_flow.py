"""Tests of the config flow (one step) and of the options flow (a menu, five pages and a result menu)."""

# pylint: disable=protected-access,too-many-arguments,too-many-positional-arguments

from collections.abc import Callable
from typing import Any, NamedTuple

from custom_components.calendar_nevermiss.config_flow import NeverMissOptionsFlow
from custom_components.calendar_nevermiss.const import (
    DEFAULT_ALL_DAY_TIME,
    DOMAIN,
    EVENT_EXPIRED,
    EVENT_FAILED,
    EVENT_SENT,
)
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
from homeassistant.setup import async_setup_component

from .ha_helpers import (
    BASE_OPTIONS,
    ENTRY_ID,
    EVENT,
    NOTIFY_NAMES,
    T_BEFORE,
    T_EARLY,
    FakeCalendar,
    FakeNotify,
    advance,
    make_entry,
    prefill_store,
    record_events,
    setup_entry,
    setup_notifier,
)
from .helpers import CALENDAR, DEFAULT_TEXTS, all_day_items, load_common, timed_items

GENERAL: dict[str, Any] = {
    "recipients": ["alice"],
    "expiry_minutes": "30min",
    "missed_enabled": True,
    "missed_expiry_minutes": "1d",
    "group": False,
}
TIMED: dict[str, Any] = {
    "timed_mode": "notify",
    "timed_ignored_log": False,
    "start_reminder": True,
    "start_text": "start {event_name}",
    "reminders": timed_items(("-15", "before {event_name}")),
}
ALL_DAY: dict[str, Any] = {
    "all_day_mode": "notify",
    "all_day_ignored_log": False,
    "all_day_time": "08:00:00",
    "same_day_reminder": True,
    "same_day_text": "today {event_name}",
    "all_day_reminders": all_day_items(("1", "tomorrow {event_name}")),
}
TEXTS: dict[str, Any] = {
    "title_text": "{calendar_name}",
    "ongoing_text": "ongoing {event_name}",
    "past_text": "past {event_name}",
    "missed_text": "missed {event_name} by {missed_by}",
}


def _suggested(result: Any) -> dict[str, Any]:
    """Return the values a form shows, by field."""
    return {
        str(marker): marker.description["suggested_value"]
        for marker in result["data_schema"].schema
        if marker.description and "suggested_value" in marker.description
    }


async def _menu(hass: HomeAssistant, entry_id: str = ENTRY_ID) -> Any:
    """Open the options flow of an entry: the menu."""
    result = await hass.config_entries.options.async_init(entry_id)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "init"
    return result


async def _pick(hass: HomeAssistant, menu: Any, page: str) -> Any:
    """Choose one option of the menu."""
    return await hass.config_entries.options.async_configure(menu["flow_id"], {"next_step_id": page})


async def _options(hass: HomeAssistant, entry_id: str = ENTRY_ID) -> Any:
    """Open the options flow of an entry and choose the general page: its form."""
    result = await _pick(hass, await _menu(hass, entry_id), "general")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "general"
    return result


async def _step(hass: HomeAssistant, result: Any, values: dict[str, Any]) -> Any:
    """Submit one step of the options flow."""
    return await hass.config_entries.options.async_configure(result["flow_id"], values)


async def _advance(hass: HomeAssistant, form: Any, values: dict[str, Any], page: str) -> Any:
    """Submit a valid page, check that the menu is back, choose the next page and return its form."""
    menu = await _step(hass, form, values)
    assert menu["type"] is FlowResultType.MENU
    assert menu["step_id"] == "init"
    result = await _pick(hass, menu, page)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == page
    return result


async def _to_timed(hass: HomeAssistant, general: dict[str, Any] | None = None) -> Any:
    """Open the options flow and submit the general page; return the timed events form."""
    return await _advance(hass, await _options(hass), {**GENERAL, **(general or {})}, "reminders")


async def _to_all_day(
    hass: HomeAssistant, timed: dict[str, Any] | None = None, general: dict[str, Any] | None = None
) -> Any:
    """Open the options flow, submit the general and timed pages; return the all-day events form."""
    return await _advance(hass, await _to_timed(hass, general), {**TIMED, **(timed or {})}, "all_day")


async def _to_texts(
    hass: HomeAssistant,
    all_day: dict[str, Any] | None = None,
    timed: dict[str, Any] | None = None,
    **general: Any,
) -> Any:
    """Open the options flow, submit the three first pages; return the texts form."""
    return await _advance(hass, await _to_all_day(hass, timed, general), {**ALL_DAY, **(all_day or {})}, "texts")


async def _visit(hass: HomeAssistant, menu: Any, page: str) -> tuple[dict[str, Any], Any]:
    """Open a page only to read what it shows, then submit it as shown: its suggested values and the menu back."""
    form = await _pick(hass, menu, page)
    shown = _suggested(form)
    back = await _step(hass, form, shown)
    assert back["type"] is FlowResultType.MENU
    return shown, back


async def _save(hass: HomeAssistant, menu: Any) -> Any:
    """Choose ``save`` in the menu and wait for the reload that may follow."""
    result = await _pick(hass, menu, "save")
    await hass.async_block_till_done(wait_background_tasks=True)
    return result


async def _finish(hass: HomeAssistant, entry_id: str = ENTRY_ID, **steps: dict[str, Any]) -> dict[str, Any]:
    """Submit the four pages with the given values over the defaults above, save, wait for the reload, return the options.

    ``steps`` may hold ``general``, ``timed``, ``all_day`` and ``texts``.
    """
    menu = await _menu(hass, entry_id)
    pages = (
        ("general", {**GENERAL, **steps.get("general", {})}),
        ("reminders", {**TIMED, **steps.get("timed", {})}),
        ("all_day", {**ALL_DAY, **steps.get("all_day", {})}),
        ("texts", {**TEXTS, **steps.get("texts", {})}),
    )
    for page, values in pages:
        form = await _pick(hass, menu, page)
        menu = await _step(hass, form, values)
        assert menu["type"] is FlowResultType.MENU
    result = await _save(hass, menu)
    assert result["type"] is FlowResultType.CREATE_ENTRY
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
    """The entry holds the calendar in its data and only the two lists of recipients, as chosen, in its options."""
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
            "recipients": ["alice", "bob"],
            "fallback_recipients": ["backup"],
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
        (
            {"recipients": ["alice", "bob"], "fallback_recipients": ["bob"]},
            "fallback_recipients",
            "fallback_overlap",
            {"service": "bob"},
        ),
    ],
    ids=["no_recipients", "fallback_overlap"],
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
    """Each error shows on its field with its placeholders, the form keeps what was chosen, and a fix goes through."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})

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


@pytest.mark.parametrize("registered", [(), ("send_message",)], ids=["none_registered", "only_send_message"])
async def test_user_step_aborts_when_no_notify_service_can_be_offered(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, registered: tuple[str, ...]
) -> None:
    """Without a notify service (``send_message`` needs an entity and is never offered) the flow aborts before the form."""
    await _only_notify(hass, *registered)

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_notify_services"
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_user_step_offers_only_the_real_notify_services_in_a_dropdown_without_free_typing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Both lists offer the sorted services minus ``send_message``, as a multiple dropdown that refuses a typed value."""
    await _only_notify(hass, "send_message", "zeta", *NOTIFY_NAMES)

    form = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})

    assert form["type"] is FlowResultType.FORM
    for field in ("recipients", "fallback_recipients"):
        config = _serialised(form)[field]["selector"]["select"]
        assert config["options"] == ["alice", "backup", "bob", "carol", "zeta"]
        assert config["multiple"] is True
        assert config["mode"] == "dropdown"
        assert not config["custom_value"]


@pytest.mark.parametrize("field", ["recipients", "fallback_recipients"])
@pytest.mark.parametrize("name", ["ghost", "send_message", "Alice", "notify.alice", " alice"])
async def test_user_step_refuses_a_name_that_is_not_offered_before_the_step_runs(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    field: str,
    name: str,
) -> None:
    """The selector itself raises ``InvalidData`` for a typed name; no entry is created and the form stays usable."""
    hass.services.async_register("notify", "send_message", lambda call: None)
    form = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    values = {"calendar_entity": CALENDAR, "recipients": ["alice"]}
    values[field] = [name] if field == "recipients" else ["backup", name]

    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(form["flow_id"], values)

    assert not hass.config_entries.async_entries(DOMAIN)
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"calendar_entity": CALENDAR, "recipients": ["alice"]}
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
    """The recipients are checked first: a duplicate calendar with no recipient shows the error, not the abort."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"calendar_entity": CALENDAR, "recipients": []}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"recipients": "no_recipients"}


# --- the options flow -----------------------------------------------------------------------------------------------


async def test_options_flow_has_four_pages_and_saves_the_entry(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """General, timed events, all-day events, texts: each returns to the menu; the entry is written by ``save`` only."""
    freezer.move_to(T_EARLY)
    entry = make_entry({"recipients": ["alice"]})
    await setup_entry(hass, entry)

    general = await _options(hass)
    assert general["last_step"] is False
    timed = await _advance(hass, general, {**GENERAL, "recipients": ["alice", "bob"], "group": True}, "reminders")
    assert timed["last_step"] is False
    assert entry.options["recipients"] == ["alice"]
    all_day = await _advance(hass, timed, TIMED, "all_day")
    assert all_day["last_step"] is False
    assert entry.options["recipients"] == ["alice"]
    texts = await _advance(hass, all_day, {**ALL_DAY, "all_day_time": "09:15:00"}, "texts")
    assert texts["last_step"] is False
    assert entry.options["recipients"] == ["alice"]
    assert "all_day_time" not in entry.options
    menu = await _step(hass, texts, {**TEXTS, "ongoing_text": "already going: {event_name}"})
    assert menu["type"] is FlowResultType.MENU
    assert entry.options["recipients"] == ["alice"]
    done = await _save(hass, menu)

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
    timed = await _advance(hass, init, GENERAL, "reminders")
    all_day = await _advance(hass, timed, TIMED, "all_day")
    texts = await _advance(hass, all_day, ALL_DAY, "texts")

    def fields(result: Any) -> set[str]:
        return {str(marker) for marker in result["data_schema"].schema}

    assert fields(init) == {
        "recipients",
        "fallback_recipients",
        "expiry_minutes",
        "missed_enabled",
        "missed_expiry_minutes",
        "group",
    }
    assert fields(timed) == {"timed_mode", "timed_ignored_log", "start_reminder", "start_text", "reminders"}
    assert fields(all_day) == {
        "all_day_mode",
        "all_day_ignored_log",
        "all_day_time",
        "same_day_reminder",
        "same_day_text",
        "all_day_reminders",
    }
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
    texts = load_common(language)

    init = await _options(hass)
    assert _suggested(init) == {
        "recipients": ["alice"],
        "fallback_recipients": [],
        "expiry_minutes": "30min",
        "missed_enabled": True,
        "missed_expiry_minutes": "1d",
        "group": False,
    }
    timed = await _advance(hass, init, GENERAL, "reminders")
    assert _suggested(timed) == {
        "timed_mode": "notify",
        "timed_ignored_log": False,
        "start_reminder": True,
        "start_text": texts["default_reminder_start"],
        "reminders": timed_items(("-15min", texts["default_reminder_before"])),
    }
    assert "{calendar_name}" in timed["description_placeholders"]["markers"]
    all_day = await _advance(hass, timed, TIMED, "all_day")
    assert _suggested(all_day) == {
        "all_day_mode": "notify",
        "all_day_ignored_log": False,
        "all_day_time": "08:00:00",
        "same_day_reminder": True,
        "same_day_text": texts["default_all_day_start"],
        "all_day_reminders": all_day_items(("1d", texts["default_all_day_before"])),
    }
    assert "{calendar_name}" in all_day["description_placeholders"]["markers"]
    form = await _advance(hass, all_day, ALL_DAY, "texts")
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
    assert result["step_id"] == "general"
    assert result["errors"] == {field: code}
    assert placeholders.items() <= result["description_placeholders"].items()
    assert _suggested(result)["recipients"] == general.get("recipients", ["alice"])

    result = await _step(hass, result, GENERAL)

    assert result["type"] is FlowResultType.MENU


async def test_options_general_step_shows_one_overlap_per_field_the_first_one(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Two fallback recipients that are also recipients: the field shows the first error and its placeholder."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    result = await _step(
        hass,
        await _options(hass),
        {**GENERAL, "recipients": ["alice", "bob"], "fallback_recipients": ["bob", "alice"]},
    )

    assert result["errors"] == {"fallback_recipients": "fallback_overlap"}
    assert result["description_placeholders"]["service"] == "bob"


@pytest.mark.parametrize(
    ("value", "code", "placeholders"),
    [
        ("5min", "invalid_expiry", {"min": "6min", "max": "7d"}),
        ("30", "invalid_duration", {}),
    ],
)
async def test_options_general_step_expiry_errors(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    value: str,
    code: str,
    placeholders: dict[str, str],
) -> None:
    """A wrong expiry text shows its error on its field, with the bounds, keeps what was typed; a fix moves on."""
    field = "expiry_minutes"
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    result = await _step(hass, await _options(hass), {**GENERAL, field: value})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "general"
    assert result["errors"] == {field: code}
    assert placeholders.items() <= result["description_placeholders"].items()
    assert _suggested(result)[field] == value

    result = await _step(hass, result, GENERAL)

    assert result["type"] is FlowResultType.MENU


async def test_options_general_step_expiry_bounds_are_accepted(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The lower bound, 6 minutes, is accepted."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    result = await _step(hass, await _options(hass), {**GENERAL, "expiry_minutes": "6min"})

    assert result["type"] is FlowResultType.MENU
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
    """A stored name whose service is gone is offered, pre-filled and accepted (the app may be off for a while)."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"recipients": ["alice", "ghost"], "fallback_recipients": ["phantom"]}))
    form = await _options(hass)

    assert {"ghost", "phantom"} <= _offered(form, "recipients")
    assert {"ghost", "phantom"} <= _offered(form, "fallback_recipients")
    assert _suggested(form)["recipients"] == ["alice", "ghost"]
    assert _suggested(form)["fallback_recipients"] == ["phantom"]

    result = await _step(hass, form, {**GENERAL, **_suggested(form), "expiry_minutes": "1h"})

    assert result["type"] is FlowResultType.MENU
    assert not result.get("errors")


@pytest.mark.parametrize("field", ["recipients", "fallback_recipients"])
@pytest.mark.parametrize("name", ["newbie", "Alice", "notify.alice", "send_message"])
async def test_options_general_step_refuses_a_name_that_is_not_offered(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    field: str,
    name: str,
) -> None:
    """A typed name (not in the offered list, stored names included) raises ``InvalidData``; the form stays open."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"recipients": ["alice", "ghost"], "fallback_recipients": ["phantom"]}))
    form = await _options(hass)

    with pytest.raises(InvalidData):
        await _step(
            hass, form, {**GENERAL, field: ["alice", "ghost", name] if field == "recipients" else ["phantom", name]}
        )

    assert (await _step(hass, form, GENERAL))["type"] is FlowResultType.MENU


async def test_options_general_form_offers_a_dropdown_without_free_typing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Both lists are multiple dropdowns, with ``custom_value`` off, of the sorted services and the stored names."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"recipients": ["alice", "ghost"], "fallback_recipients": ["phantom"]}))
    await _only_notify(hass, "send_message", *NOTIFY_NAMES)

    form = await _options(hass)

    for field in ("recipients", "fallback_recipients"):
        config = _serialised(form)[field]["selector"]["select"]
        assert config["options"] == ["alice", "backup", "bob", "carol", "ghost", "phantom"]
        assert config["multiple"] is True
        assert config["mode"] == "dropdown"
        assert not config["custom_value"]


@pytest.mark.parametrize(
    ("typed", "field", "code", "placeholders"),
    [
        ({"reminders": timed_items(("garbage", "text"))}, "reminders", "invalid_line", {"line": "garbage | text"}),
        ({"reminders": timed_items(("-99999", "x"))}, "reminders", "invalid_offset", {"value": "-69d10h39"}),
        ({"reminders": timed_items(("5", "a"), ("5min", "b"))}, "reminders", "duplicate_offset", {"value": "5min"}),
        ({"reminders": timed_items(("-15", "   "))}, "reminders", "empty_text", {}),
        ({"reminders": timed_items(("-15", "{nope}"))}, "reminders", "unknown_marker", {"marker": "nope"}),
        ({"reminders": timed_items(("0", "start"))}, "reminders", "start_in_list", {}),
        ({"start_text": "   "}, "start_text", "empty_text", {}),
        ({"start_text": "{nope}"}, "start_text", "unknown_marker", {"marker": "nope"}),
        ({"start_text": "{missed_by}"}, "start_text", "unknown_marker", {"marker": "missed_by"}),
        ({"start_text": "x" * 1001}, "start_text", "text_too_long", {"max": "1000"}),
        ({"start_text": "{"}, "start_text", "invalid_template", {}),
        ({"start_reminder": False}, "start_reminder", "missed_requires_start_reminder", {}),
    ],
    ids=[
        "garbage",
        "far_before",
        "duplicate",
        "blank_text",
        "unknown_marker",
        "zero_in_list",
        "blank_start_text",
        "unknown_start_marker",
        "missed_by_start_marker",
        "start_text_too_long",
        "start_template",
        "missed_start",
    ],
)
async def test_options_timed_step_errors(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    typed: dict[str, Any],
    field: str,
    code: str,
    placeholders: dict[str, str],
) -> None:
    """Each error of the timed events step shows on its field (the list, the start text or the box); a fix moves on."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    form = await _to_timed(hass)

    result = await _step(hass, form, {**TIMED, **typed})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reminders"
    assert result["errors"] == {field: code}
    assert placeholders.items() <= result["description_placeholders"].items()
    assert "markers" in result["description_placeholders"]
    for key, value in typed.items():
        assert _suggested(result)[key] == value

    result = await _step(hass, result, TIMED)

    assert result["type"] is FlowResultType.MENU


@pytest.mark.parametrize(
    ("typed", "field", "code", "placeholders"),
    [
        ({"all_day_reminders": all_day_items(("99", "x"))}, "all_day_reminders", "invalid_days", {"value": "99d"}),
        (
            {"all_day_reminders": all_day_items(("1", "a"), ("1d", "b"))},
            "all_day_reminders",
            "duplicate_days",
            {"value": "1d"},
        ),
        (
            {"all_day_reminders": all_day_items(("2h", "x"))},
            "all_day_reminders",
            "invalid_line",
            {"line": "2h | x"},
        ),
        ({"all_day_reminders": all_day_items(("1", " "))}, "all_day_reminders", "empty_text", {}),
        ({"all_day_reminders": all_day_items(("0", "today"))}, "all_day_reminders", "same_day_in_list", {}),
        ({"same_day_text": " "}, "same_day_text", "empty_text", {}),
        ({"same_day_text": "{nope}"}, "same_day_text", "unknown_marker", {"marker": "nope"}),
        ({"same_day_text": "x" * 1001}, "same_day_text", "text_too_long", {"max": "1000"}),
        ({"same_day_reminder": False}, "same_day_reminder", "missed_requires_day0_reminder", {}),
    ],
    ids=[
        "far",
        "duplicate",
        "hours",
        "blank_text",
        "zero_in_list",
        "blank_same_day_text",
        "unknown_same_day_marker",
        "same_day_text_too_long",
        "missed_day_zero",
    ],
)
async def test_options_all_day_step_errors(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    typed: dict[str, Any],
    field: str,
    code: str,
    placeholders: dict[str, str],
) -> None:
    """Each error of the all-day events step shows on its field (the list, the text or the box); a fix moves on."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    form = await _to_all_day(hass)

    result = await _step(hass, form, {**ALL_DAY, **typed})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "all_day"
    assert result["errors"] == {field: code}
    assert placeholders.items() <= result["description_placeholders"].items()
    assert "markers" in result["description_placeholders"]
    for key, value in typed.items():
        assert _suggested(result)[key] == value

    result = await _step(hass, result, ALL_DAY)

    assert result["type"] is FlowResultType.MENU


# --- the reminder lists are object selectors ---------------------------------------------------------------------------

LIST_STEPS = [("reminders", "reminders", "offset"), ("all_day", "all_day_reminders", "days")]
LIST_STEP_IDS = ["timed", "all_day"]


async def _to_list_step(hass: HomeAssistant, step: str) -> Any:
    """Open the options flow and go straight to the timed or the all-day form."""
    return await _pick(hass, await _menu(hass), step)


async def _only_notify(hass: HomeAssistant, *names: str) -> None:
    """Leave exactly ``notify.<name>`` for each name registered (the ones the notify integration adds are removed)."""
    assert await async_setup_component(hass, "notify", {})  # the flow would set it up (a dependency) after the removal
    for registered in list(hass.services.async_services_for_domain("notify")):
        hass.services.async_remove("notify", registered)
    FakeNotify().register(hass, names)


def _serialised(result: Any) -> dict[str, dict[str, Any]]:
    """Return the fields of a form as the frontend gets them, by name."""
    fields = probatio.to_field_list(result["data_schema"], custom_serializer=cv.custom_serializer)
    return {field["name"]: field for field in fields}


class Page(NamedTuple):
    """What differs between the timed page and the all-day page of the options flow."""

    step: str  # step id of the form
    key: str  # name of the page in ``_finish``
    field: str  # the reminders field
    item_key: str  # the duration key of an item (``offset`` or ``days``)
    box: str  # the start reminder box
    box_text: str  # the text of the start reminder
    mode: str  # the mode field
    base: dict[str, Any]  # a valid submission of the page
    typed: dict[str, Any]  # other values of the page, typed by the user
    items: Callable[..., list[dict[str, str]]]  # builds the items of the field
    kept: list[dict[str, Any]]  # stored rules, to see them kept
    valid: str  # a valid duration, to store when the page is ignored or to hide among bad items
    stored: list[dict[str, Any]]  # what ``valid`` is stored as


PAGES = [
    Page(
        step="reminders",
        key="timed",
        field="reminders",
        item_key="offset",
        box="start_reminder",
        box_text="start_text",
        mode="timed_mode",
        base=TIMED,
        typed={"timed_mode": "notify", "timed_ignored_log": True},
        items=timed_items,
        kept=[{"offset": -30, "text": "soon"}, {"offset": 0, "text": "now"}],
        valid="-1h",
        stored=[{"offset": -60, "text": "in an hour"}],
    ),
    Page(
        step="all_day",
        key="all_day",
        field="all_day_reminders",
        item_key="days",
        box="same_day_reminder",
        box_text="same_day_text",
        mode="all_day_mode",
        base=ALL_DAY,
        typed={"all_day_time": "10:30:00"},
        items=all_day_items,
        kept=[{"days": 2, "text": "in two days"}, {"days": 0, "text": "today"}],
        valid="3",
        stored=[{"days": 3, "text": "in three days"}],
    ),
]
PAGE_IDS = ["timed", "all_day"]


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


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
async def test_options_start_box_and_text_come_before_the_list_and_are_optional(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, page: Page
) -> None:
    """The box (a boolean) and its text (multiline) are optional fields placed just before the list."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    form = await _to_list_step(hass, page.step)
    serialised = _serialised(form)

    names = [str(marker) for marker in form["data_schema"].schema]
    assert names[-3:] == [page.box, page.box_text, page.field]
    assert serialised[page.box]["required"] is False
    assert serialised[page.box]["selector"] == {"boolean": {}}
    assert serialised[page.box_text]["required"] is False
    assert serialised[page.box_text]["selector"]["text"]["multiline"] is True


@pytest.mark.parametrize(
    ("step", "field", "duration", "stored", "expected", "start"),
    [
        (
            "reminders",
            "reminders",
            "offset",
            [{"offset": 90, "text": "b"}, {"offset": -1440, "text": "a"}],
            [{"offset": "-1d", "text": "a"}, {"offset": "1h30", "text": "b"}],
            None,
        ),
        (
            "all_day",
            "all_day_reminders",
            "days",
            [{"days": 0, "text": "d"}, {"days": 3, "text": "c"}],
            [{"days": "3d", "text": "c"}],
            "d",
        ),
        (
            "reminders",
            "reminders",
            "offset",
            [{"offset": 245, "text": "a"}, {"offset": -2160, "text": "b"}, {"offset": 0, "text": "c"}],
            timed_items(("-1d12h", "b"), ("4h05", "a")),
            "c",
        ),
        (
            "all_day",
            "all_day_reminders",
            "days",
            [{"days": 0, "text": "d"}, {"days": 2, "text": "e"}],
            all_day_items(("2d", "e")),
            "d",
        ),
        ("reminders", "reminders", "offset", [{"offset": 0, "text": "only"}], [], "only"),
        ("all_day", "all_day_reminders", "days", [{"days": 0, "text": "only"}], [], "only"),
    ],
    ids=[
        "timed",
        "all_day",
        "timed_canonical_notation",
        "all_day_canonical_notation",
        "timed_only_0",
        "all_day_only_0",
    ],
)
async def test_options_reminders_form_is_prefilled_with_the_stored_items(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    step: str,
    field: str,
    duration: str,
    stored: list[dict[str, Any]],
    expected: list[dict[str, str]],
    start: str | None,
) -> None:
    """The list shows the stored numbers in the compact notation, in canonical order, without the 0 rule.

    The box is ticked with the stored text when a 0 rule is stored, unticked with the default text of the language
    when there is none.
    """
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({field: stored}))
    default = load_common("en")["default_reminder_start" if step == "reminders" else "default_all_day_start"]
    box, text = ("start_reminder", "start_text") if step == "reminders" else ("same_day_reminder", "same_day_text")

    form = await _to_list_step(hass, step)

    assert _suggested(form)[field] == expected
    assert all(set(item) == {duration, "text"} for item in _suggested(form)[field])
    assert _suggested(form)[box] is (start is not None)
    assert _suggested(form)[text] == (default if start is None else start)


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
    all_day = await _advance(hass, timed, {**TIMED, **_suggested(timed)}, "all_day")
    texts = await _advance(hass, all_day, {**ALL_DAY, **_suggested(all_day)}, "texts")
    done = await _save(hass, await _step(hass, texts, TEXTS))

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

    assert result["type"] is FlowResultType.MENU


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
@pytest.mark.parametrize("shape", ["empty", "blank", "absent"])
async def test_options_page_without_reminder_is_refused_when_notified(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    page: Page,
    shape: str,
) -> None:
    """An empty list, blank items or the field left out, with the box unticked, is ``no_reminders``.

    The form keeps what was typed (notices are off here: the box is not required).
    """
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"missed_enabled": False}))
    form = await _to_list_step(hass, page.step)
    reminders = {"empty": [], "blank": page.items(("", ""), (" ", " "))}
    submitted = {**page.base, **page.typed, page.box: False}
    if shape == "absent":
        del submitted[page.field]
    else:
        submitted[page.field] = reminders[shape]

    result = await _step(hass, form, submitted)

    assert result["step_id"] == page.step
    assert result["errors"] == {page.field: "no_reminders"}
    assert page.typed.items() <= _suggested(result).items()
    assert _suggested(result)[page.box] is False
    if shape != "absent":
        assert _suggested(result)[page.field] == reminders[shape]


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
async def test_options_a_ticked_box_alone_is_a_page(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, page: Page
) -> None:
    """An empty list with the box ticked is valid: the page has its one reminder."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    form = await _to_list_step(hass, page.step)

    result = await _step(hass, form, {**page.base, page.field: []})

    assert result["type"] is FlowResultType.MENU


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
async def test_options_page_without_reminder_and_without_box_shows_both_errors_when_notices_are_on(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, page: Page
) -> None:
    """Empty list, box unticked, notices on: ``no_reminders`` on the list and the missed error on the box."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    form = await _to_list_step(hass, page.step)

    result = await _step(hass, form, {**page.base, page.field: [], page.box: False})

    assert result["step_id"] == page.step
    assert result["errors"] == {
        page.field: "no_reminders",
        page.box: "missed_requires_start_reminder" if page.step == "reminders" else "missed_requires_day0_reminder",
    }


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
@pytest.mark.parametrize("submit", ["false", "absent"])
async def test_options_an_unticked_box_stays_unticked_after_an_error(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    page: Page,
    submit: str,
) -> None:
    """After an error the form shows the box as submitted, also when an unticked box is left out of the submission."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())  # the stored 0 rule would tick the box if the pre-fill won
    form = await _to_list_step(hass, page.step)
    assert _suggested(form)[page.box] is True
    submitted = {**page.base, page.box_text: "typed {event_name}"}
    if submit == "false":
        submitted[page.box] = False
    else:
        del submitted[page.box]

    result = await _step(hass, form, submitted)

    assert result["errors"] == {
        page.box: "missed_requires_start_reminder" if page.step == "reminders" else "missed_requires_day0_reminder"
    }
    assert _suggested(result)[page.box] is False
    assert _suggested(result)[page.box_text] == "typed {event_name}"


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
async def test_options_a_ticked_box_after_an_error_stays_ticked(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, page: Page
) -> None:
    """A ticked box with a wrong text is shown ticked, with the wrong text, and the error on the text."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    form = await _to_list_step(hass, page.step)

    result = await _step(hass, form, {**page.base, page.box_text: "{nope}"})

    assert result["errors"] == {page.box_text: "unknown_marker"}
    assert _suggested(result)[page.box] is True
    assert _suggested(result)[page.box_text] == "{nope}"


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
@pytest.mark.parametrize(
    "typed",
    [
        lambda page: {page.field: [], page.box: False},
        lambda page: {page.field: page.items(("garbage", "x"))},
        # The page is stored whole or not at all: the good item is not merged into the stored rules.
        lambda page: {page.field: page.items((page.valid, "ok"), ("garbage", "x"))},
        lambda page: {page.field: page.items(("1", ""))},
        lambda page: {page.field: page.items(("", ""), ("  ", "\n")), page.box: False},
        # A 0 in the list, a ticked box with an empty or a wrong text: the page is refused as a whole.
        lambda page: {page.field: page.items((page.valid, "ok"), ("0", "zero"))},
        lambda page: {page.field: page.items((page.valid, "ok")), page.box_text: " "},
        lambda page: {page.field: page.items((page.valid, "ok")), page.box_text: "{nope}"},
    ],
    ids=[
        "empty_list_unticked",
        "unparsable",
        "one_bad_item",
        "empty_text",
        "blank_items_unticked",
        "zero_in_list",
        "ticked_empty_text",
        "ticked_wrong_text",
    ],
)
async def test_options_ignored_events_keep_the_stored_rules_when_the_page_does_not_parse(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    page: Page,
    typed: Callable[[Page], dict[str, Any]],
) -> None:
    """A page that does not parse as a whole (list and box), with that kind ignored, leaves the stored rules untouched."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({page.field: page.kept}))

    options = await _finish(hass, **{page.key: {page.mode: "ignore", **typed(page)}})

    assert options[page.mode] == "ignore"
    assert options[page.field] == page.kept


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
async def test_options_ignored_events_keep_the_stored_rules_when_the_field_is_absent(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, page: Page
) -> None:
    """The reminders field is optional: left out of the submission (box unticked) with that kind ignored, rules stay."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({page.field: page.kept}))
    absent = {key: value for key, value in page.base.items() if key != page.field}
    steps = {"timed": TIMED, "all_day": ALL_DAY, page.key: {**absent, page.box: False, page.mode: "ignore"}}

    menu = await _menu(hass)
    for step, values in (
        ("general", GENERAL),
        ("reminders", steps["timed"]),
        ("all_day", steps["all_day"]),
        ("texts", TEXTS),
    ):
        menu = await _step(hass, await _pick(hass, menu, step), values)
    result = await _save(hass, menu)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][page.mode] == "ignore"
    assert result["data"][page.field] == page.kept


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
async def test_options_ignored_events_store_a_valid_page_without_the_zero_rule_when_the_box_is_unticked(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, page: Page
) -> None:
    """With that kind ignored a valid list and an unticked box are stored, without the 0 rule."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    text = page.stored[0]["text"]
    typed = {page.mode: "ignore", page.box: False, page.field: page.items((page.valid, text))}

    options = await _finish(hass, **{page.key: typed})

    assert options[page.field] == page.stored


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
async def test_options_ignored_events_store_a_valid_page_with_the_zero_rule_when_the_box_is_ticked(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, page: Page
) -> None:
    """With that kind ignored a valid list and a ticked box are stored together, the box as the 0 rule."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    text = page.stored[0]["text"]
    typed = {page.mode: "ignore", page.box_text: "  box text  ", page.field: page.items((page.valid, text))}

    options = await _finish(hass, **{page.key: typed})

    assert options[page.field] == [*page.stored, {page.item_key: 0, "text": "box text"}]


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

    assert result["type"] is FlowResultType.MENU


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
    """With notices on, an unticked start box is accepted when timed events are ignored, and refused if not."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    form = await _to_timed(hass)

    refused = await _step(hass, form, {**TIMED, "start_reminder": False})
    accepted = await _step(hass, form, {**TIMED, "timed_mode": "ignore", "start_reminder": False})

    assert refused["errors"] == {"start_reminder": "missed_requires_start_reminder"}
    assert accepted["type"] is FlowResultType.MENU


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

    assert result["type"] is FlowResultType.MENU
    assert (await _save(hass, result))["type"] is FlowResultType.CREATE_ENTRY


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


async def test_options_save_drops_the_keys_the_integration_no_longer_knows(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """An option the integration does not know is gone from the entry after a save, and the defaults apply."""
    freezer.move_to(T_EARLY)
    entry = make_entry({"something_unknown": 5})
    await setup_entry(hass, entry)
    assert entry.runtime_data.config.expiry_minutes == 30

    options = await _finish(hass)

    assert "something_unknown" not in options
    assert options["expiry_minutes"] == 30
    assert options["missed_expiry_minutes"] == 1440


async def test_options_save_drops_a_stored_catch_up_and_runs_latest_only(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The removed ``catch_up`` option is gone from the entry after a save; no page shows or submits it."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"catch_up": "all"}))
    menu = await _menu(hass)
    for page in ("general", "reminders", "all_day", "texts"):
        form = await _pick(hass, menu, page)
        assert "catch_up" not in _suggested(form)
        assert "catch_up" not in {str(marker) for marker in form["data_schema"].schema}
        menu = await _step(hass, form, _suggested(form))

    result = await _save(hass, menu)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "catch_up" not in hass.config_entries.async_get_entry(ENTRY_ID).options  # type: ignore[union-attr]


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

    menu = await _menu(hass)
    for page, values in (("general", GENERAL), ("reminders", timed), ("all_day", all_day), ("texts", TEXTS)):
        menu = await _step(hass, await _pick(hass, menu, page), values)
    result = await _save(hass, menu)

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
    all_day = await _advance(hass, timed, TIMED, "all_day")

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
    texts = load_common("en")
    defaults = {
        "timed": {
            "reminders": timed_items(("-15min", texts["default_reminder_before"])),
            "start_text": texts["default_reminder_start"],
        },
        "all_day": {
            "all_day_reminders": all_day_items(("1d", texts["default_all_day_before"])),
            "same_day_text": texts["default_all_day_start"],
        },
    }
    default_texts = {
        "title_text": "{calendar_name}",
        "ongoing_text": texts["default_ongoing"],
        "past_text": texts["default_past"],
        "missed_text": "my own missed text for {event_name}",
    }

    options = await _finish(
        hass,
        timed=defaults["timed"],
        all_day=defaults["all_day"],
        texts=default_texts,
    )

    for key in ("reminders", "all_day_reminders", "title_text", "ongoing_text", "past_text"):
        assert key not in options
    for key in ("start_reminder", "start_text", "same_day_reminder", "same_day_text"):
        assert key not in options
    assert options["missed_text"] == "my own missed text for {event_name}"
    assert options["expiry_minutes"] == 30
    assert options["all_day_mode"] == "notify"
    assert entry.runtime_data.config.reminders[0].text == texts["default_reminder_before"]


@pytest.mark.parametrize(
    ("timed", "all_day", "expected_timed", "expected_all_day"),
    [
        # Durations are stored as minutes and days (integers), whatever the notation typed.
        (
            timed_items(("-1d12h", "in a day and a half"), ("2 h 5", "later")),
            all_day_items(("2j", "in two days")),
            [
                {"offset": -2160, "text": "in a day and a half"},
                {"offset": 0, "text": "now"},
                {"offset": 125, "text": "later"},
            ],
            [{"days": 2, "text": "in two days"}, {"days": 0, "text": "today"}],
        ),
        # Seven days before and after for timed events, seven days before for all-day events, are accepted.
        (
            timed_items(("-7d", "far"), ("7d", "late")),
            all_day_items(("7d", "far")),
            [{"offset": -10080, "text": "far"}, {"offset": 0, "text": "now"}, {"offset": 10080, "text": "late"}],
            [{"days": 7, "text": "far"}, {"days": 0, "text": "today"}],
        ),
        # One edited rule makes the whole list a stored one, in canonical form; the other page keeps its defaults.
        (
            timed_items(("+30", "later"), ("-60", "much sooner")),
            ALL_DAY["all_day_reminders"],
            [{"offset": -60, "text": "much sooner"}, {"offset": 0, "text": "now"}, {"offset": 30, "text": "later"}],
            [{"days": 1, "text": "tomorrow {event_name}"}, {"days": 0, "text": "today"}],
        ),
    ],
    ids=["durations", "bounds", "edited"],
)
async def test_options_reminders_are_stored_whole_as_integers_in_canonical_form(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    timed: list[dict[str, str]],
    all_day: list[dict[str, str]],
    expected_timed: list[dict[str, Any]],
    expected_all_day: list[dict[str, Any]],
) -> None:
    """Whatever the notation typed, the lists are stored whole as minutes and days (integers), in canonical order.

    The start reminder boxes are stored as the entries at 0.
    """
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    options = await _finish(
        hass,
        timed={"reminders": timed, "start_text": "now"},
        all_day={"all_day_reminders": all_day, "same_day_text": "today"},
    )

    assert options["reminders"] == expected_timed
    assert options["all_day_reminders"] == expected_all_day
    for rule in (*options["reminders"], *options["all_day_reminders"]):
        assert set(rule) <= {"offset", "days", "text"}
        assert all(isinstance(value, str) for key, value in rule.items() if key == "text")
        assert all(
            isinstance(value, int) and not isinstance(value, bool) for key, value in rule.items() if key != "text"
        )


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
    assert _suggested(timed)["reminders"] == timed_items(("-14d", "far"))
    assert _suggested(timed)["start_text"] == "now"
    refused_timed = await _step(hass, timed, {**TIMED, **_suggested(timed)})
    assert (refused_timed["step_id"], refused_timed["errors"]) == ("reminders", {"reminders": "invalid_offset"})

    all_day = await _advance(hass, refused_timed, TIMED, "all_day")
    assert _suggested(all_day)["all_day_reminders"] == all_day_items(("28d", "far"))
    assert _suggested(all_day)["same_day_text"] == "today"
    refused_all_day = await _step(hass, all_day, {**ALL_DAY, **_suggested(all_day)})
    assert (refused_all_day["step_id"], refused_all_day["errors"]) == (
        "all_day",
        {"all_day_reminders": "invalid_days"},
    )
    assert entry.options["reminders"][0] == {"offset": -20160, "text": "far"}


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
        timed={"reminders": timed_items(("-15", "soon"))},
        all_day={"all_day_reminders": all_day_items(("1", "tomorrow"))},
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


# --- the options flow is a menu ---------------------------------------------------------------------------------------

MENU_OPTIONS = ["general", "reminders", "all_day", "hide", "replace", "texts", "test", "save"]
# A change on each page, and the stored options it ends up in.
PAGE_CHANGES: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "general": ({**GENERAL, "group": True}, {"group": True}),
    "reminders": (
        {**TIMED, "reminders": timed_items(("-30", "soon")), "start_text": "now"},
        {"reminders": [{"offset": -30, "text": "soon"}, {"offset": 0, "text": "now"}]},
    ),
    "all_day": ({**ALL_DAY, "all_day_time": "09:15:00"}, {"all_day_time": "09:15:00"}),
    "texts": ({**TEXTS, "past_text": "over: {event_name}"}, {"past_text": "over: {event_name}"}),
}


def _field_names(result: Any) -> set[str]:
    """Return the names of the fields of a form."""
    return {str(marker) for marker in result["data_schema"].schema}


async def test_options_flow_starts_on_a_menu_with_the_eight_options(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The options flow opens on the menu ``init``: no field, no error, eight options in the order of the flow."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    menu = await _menu(hass)

    assert menu["menu_options"] == MENU_OPTIONS
    assert menu["data_schema"].schema.keys() == {"next_step_id"}
    assert not menu.get("errors")


@pytest.mark.parametrize("page", ["general", "reminders", "all_day", "texts"])
async def test_options_every_page_of_the_menu_opens_its_form(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, page: str
) -> None:
    """Choosing a page option shows the form of that step id (an option without its step would raise UnknownStep)."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    form = await _pick(hass, await _menu(hass), page)

    assert form["type"] is FlowResultType.FORM
    assert form["step_id"] == page
    assert form["last_step"] is False
    assert _field_names(form)


async def test_options_menu_option_save_ends_the_flow(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Choosing ``save`` without any page opened creates the entry (the flow ends)."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    result = await _save(hass, await _menu(hass))

    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_options_menu_refuses_an_option_it_does_not_list(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The menu schema only accepts its own options."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    with pytest.raises(InvalidData):
        await _pick(hass, await _menu(hass), "user")


@pytest.mark.parametrize("page", list(PAGE_CHANGES))
async def test_options_a_valid_page_returns_to_the_menu_and_only_save_writes(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, page: str
) -> None:
    """A valid page gives the menu back (not the next page, not the end of the flow); ``save`` writes and reloads."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    first = await setup_entry(hass, entry)
    before = dict(entry.options)
    values, stored = PAGE_CHANGES[page]

    menu = await _step(hass, await _pick(hass, await _menu(hass), page), values)

    assert menu["type"] is FlowResultType.MENU
    assert menu["step_id"] == "init"
    assert menu["menu_options"] == MENU_OPTIONS
    assert dict(entry.options) == before
    assert entry.runtime_data is first

    done = await _save(hass, menu)

    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert stored.items() <= dict(entry.options).items()
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data is not first


async def test_options_pages_keep_their_values_in_the_flow_until_save(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Several pages submitted in any order are all written by one ``save``, and nothing before it."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    await setup_entry(hass, entry)
    before = dict(entry.options)

    menu = await _menu(hass)
    for page in ("texts", "general", "all_day", "reminders"):
        menu = await _step(hass, await _pick(hass, menu, page), PAGE_CHANGES[page][0])
        assert dict(entry.options) == before
    await _save(hass, menu)

    for _values, stored in PAGE_CHANGES.values():
        assert stored.items() <= dict(entry.options).items()


async def test_options_closing_the_dialog_before_save_changes_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Pages submitted, then the flow is abandoned: the entry keeps its options and is not reloaded."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    first = await setup_entry(hass, entry)
    before = dict(entry.options)

    menu = await _menu(hass)
    for page, (values, _stored) in PAGE_CHANGES.items():
        menu = await _step(hass, await _pick(hass, menu, page), values)
    hass.config_entries.options.async_abort(menu["flow_id"])
    await hass.async_block_till_done(wait_background_tasks=True)

    assert dict(entry.options) == before
    assert entry.runtime_data is first
    assert not hass.config_entries.options.async_progress()
    # A new flow starts from the stored options, not from what was abandoned.
    assert _suggested(await _options(hass))["group"] is False


async def test_options_save_with_nothing_changed_creates_the_entry_without_reload(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Once the options are in their stored form, ``save`` again ends the flow but writes and reloads nothing."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    await setup_entry(hass, entry)
    await _finish(hass)
    stored = dict(entry.options)
    second = entry.runtime_data

    nothing = await _save(hass, await _menu(hass))
    reopened = await _step(hass, await _pick(hass, await _menu(hass), "general"), GENERAL)
    unchanged = await _save(hass, reopened)

    assert nothing["type"] is FlowResultType.CREATE_ENTRY
    assert unchanged["type"] is FlowResultType.CREATE_ENTRY
    assert nothing["data"] == stored
    assert dict(entry.options) == stored
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data is second


# --- pending values are shown again, on the page that took them --------------------------------------------------------


async def test_options_a_reopened_page_shows_what_it_accepted_earlier_in_the_flow(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The pending values, not the stored ones, are the suggested values: expiries, lists in compact form, texts."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    await setup_entry(hass, entry)
    menu = await _menu(hass)
    pages = {
        "general": {**GENERAL, "expiry_minutes": "2h", "missed_expiry_minutes": "1h30", "group": True},
        "reminders": {
            **TIMED,
            "timed_ignored_log": True,
            "start_text": "now",
            "reminders": timed_items(("-1d12h", "early"), ("4h5", "late")),
        },
        "all_day": {
            **ALL_DAY,
            "all_day_time": "06:45",
            "same_day_text": "today",
            "all_day_reminders": all_day_items(("2j", "in two days")),
        },
        "texts": {**TEXTS, "title_text": "Title {calendar_name}", "missed_text": "Missed {event_name} by {missed_by}"},
    }
    for page, values in pages.items():
        menu = await _step(hass, await _pick(hass, menu, page), values)

    general, menu = await _visit(hass, menu, "general")
    reminders, menu = await _visit(hass, menu, "reminders")
    all_day, menu = await _visit(hass, menu, "all_day")
    texts, menu = await _visit(hass, menu, "texts")

    assert general["expiry_minutes"] == "2h"
    assert general["missed_expiry_minutes"] == "1h30"
    assert general["group"] is True
    assert reminders["timed_ignored_log"] is True
    assert reminders["start_reminder"] is True
    assert reminders["start_text"] == "now"
    assert reminders["reminders"] == timed_items(("-1d12h", "early"), ("4h05", "late"))
    assert all_day["all_day_time"] == "06:45:00"
    assert all_day["same_day_reminder"] is True
    assert all_day["same_day_text"] == "today"
    assert all_day["all_day_reminders"] == all_day_items(("2d", "in two days"))
    assert texts["title_text"] == "Title {calendar_name}"
    assert texts["missed_text"] == "Missed {event_name} by {missed_by}"
    assert dict(entry.options)["reminders"] == BASE_OPTIONS["reminders"]


async def test_options_a_page_that_is_refused_does_not_change_what_the_next_visit_shows(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A refused submission is not kept: reopening the page from the menu shows the last accepted values."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    menu = await _menu(hass)
    menu = await _step(hass, await _pick(hass, menu, "general"), {**GENERAL, "expiry_minutes": "2h"})
    refused = await _step(hass, await _pick(hass, menu, "general"), {**GENERAL, "expiry_minutes": "99"})
    assert refused["errors"] == {"expiry_minutes": "invalid_duration"}
    assert _suggested(refused)["expiry_minutes"] == "99"
    menu = await _step(hass, refused, {**GENERAL, "expiry_minutes": "3h"})

    assert _suggested(await _pick(hass, menu, "general"))["expiry_minutes"] == "3h"


# --- the rules that span several pages --------------------------------------------------------------------------------

MISSING_START = [{"offset": -15, "text": "soon"}]
MISSING_DAY0 = [{"days": 1, "text": "tomorrow"}]


async def test_options_missed_on_needs_the_start_entry_added_first(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Notices off and no 0 entry stored: turning them on is refused, until the reminders page has its 0 entry."""
    freezer.move_to(T_EARLY)
    entry = make_entry({"missed_enabled": False, "reminders": MISSING_START})
    await setup_entry(hass, entry)
    menu = await _menu(hass)

    refused = await _step(hass, await _pick(hass, menu, "general"), GENERAL)

    assert refused["type"] is FlowResultType.FORM
    assert refused["step_id"] == "general"
    assert refused["errors"] == {"missed_enabled": "missed_requires_zero_reminders"}
    assert _suggested(refused)["missed_enabled"] is True
    assert _suggested(refused)["recipients"] == ["alice"]

    # A page cannot be left without submitting it: the general page goes on with the notices still off.
    menu = await _step(hass, refused, {**GENERAL, "missed_enabled": False})
    assert menu["type"] is FlowResultType.MENU
    menu = await _step(hass, await _pick(hass, menu, "reminders"), TIMED)
    assert menu["type"] is FlowResultType.MENU
    accepted = await _step(hass, await _pick(hass, menu, "general"), GENERAL)
    assert accepted["type"] is FlowResultType.MENU
    done = await _save(hass, accepted)

    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entry.options)["missed_enabled"] is True
    assert {"offset": 0, "text": "start {event_name}"} in dict(entry.options)["reminders"]


async def test_options_missed_on_is_refused_for_the_all_day_kind_too(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A missing 0 days entry on the all-day page blocks the switch the same way; one error even if both are missing."""
    freezer.move_to(T_EARLY)
    await setup_entry(
        hass, make_entry({"missed_enabled": False, "reminders": MISSING_START, "all_day_reminders": MISSING_DAY0})
    )

    refused = await _step(hass, await _pick(hass, await _menu(hass), "general"), GENERAL)

    assert refused["errors"] == {"missed_enabled": "missed_requires_zero_reminders"}


async def test_options_missed_on_needs_no_start_entry_for_an_ignored_kind(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """With timed events ignored (pending) a timed list without 0 does not block the notices switch."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"missed_enabled": False, "reminders": MISSING_START}))
    menu = await _menu(hass)
    menu = await _step(hass, await _pick(hass, menu, "reminders"), {**TIMED, "timed_mode": "ignore"})

    result = await _step(hass, await _pick(hass, menu, "general"), GENERAL)

    assert result["type"] is FlowResultType.MENU


async def test_options_missed_off_then_reminders_without_start_entry_are_accepted_and_saved(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The other order: notices off first, then the lists lose their 0 entries; both pages accept, ``save`` stores."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    await setup_entry(hass, entry)
    menu = await _menu(hass)

    menu = await _step(hass, await _pick(hass, menu, "general"), {**GENERAL, "missed_enabled": False})
    assert menu["type"] is FlowResultType.MENU
    menu = await _step(
        hass,
        await _pick(hass, menu, "reminders"),
        {**TIMED, "start_reminder": False, "reminders": timed_items(("-15", "soon"))},
    )
    assert menu["type"] is FlowResultType.MENU
    menu = await _step(
        hass,
        await _pick(hass, menu, "all_day"),
        {**ALL_DAY, "same_day_reminder": False, "all_day_reminders": all_day_items(("1", "tomorrow"))},
    )
    assert menu["type"] is FlowResultType.MENU
    done = await _save(hass, menu)

    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entry.options)["missed_enabled"] is False
    assert dict(entry.options)["reminders"] == MISSING_START
    assert dict(entry.options)["all_day_reminders"] == MISSING_DAY0


@pytest.mark.parametrize(
    ("page", "values", "field", "code"),
    [
        (
            "reminders",
            {**TIMED, "start_reminder": False},
            "start_reminder",
            "missed_requires_start_reminder",
        ),
        (
            "all_day",
            {**ALL_DAY, "same_day_reminder": False},
            "same_day_reminder",
            "missed_requires_day0_reminder",
        ),
    ],
    ids=["timed", "all_day"],
)
async def test_options_page_without_start_entry_is_refused_once_notices_are_on_in_the_flow(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    page: str,
    values: dict[str, Any],
    field: str,
    code: str,
) -> None:
    """The notices switch accepted earlier in the flow (pending) is what the reminders pages are checked against."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"missed_enabled": False}))
    menu = await _step(hass, await _pick(hass, await _menu(hass), "general"), GENERAL)

    refused = await _step(hass, await _pick(hass, menu, page), values)

    assert refused["step_id"] == page
    assert refused["errors"] == {field: code}


async def test_options_general_page_errors_win_over_the_cross_rule(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Notices on and a start entry missing, plus an error on the page itself: only the page's error is shown."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"missed_enabled": False, "reminders": MISSING_START}))

    result = await _step(hass, await _pick(hass, await _menu(hass), "general"), {**GENERAL, "recipients": []})

    assert result["step_id"] == "general"
    assert result["errors"] == {"recipients": "no_recipients"}


async def test_options_timed_ignored_is_refused_when_all_day_is_ignored_in_the_flow(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """All-day events ignored first (pending), then timed events ignored: refused on the timed mode field."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    menu = await _menu(hass)
    menu = await _step(hass, await _pick(hass, menu, "all_day"), {**ALL_DAY, "all_day_mode": "ignore"})

    refused = await _step(hass, await _pick(hass, menu, "reminders"), {**TIMED, "timed_mode": "ignore"})

    assert refused["type"] is FlowResultType.FORM
    assert refused["step_id"] == "reminders"
    assert refused["errors"] == {"timed_mode": "nothing_to_notify"}
    assert _suggested(refused)["timed_mode"] == "ignore"
    assert "markers" in refused["description_placeholders"]

    fixed = await _step(hass, refused, TIMED)

    assert fixed["type"] is FlowResultType.MENU


async def test_options_timed_ignored_is_refused_when_all_day_is_stored_ignored(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The mode of the other kind can also come from the stored options."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"all_day_mode": "ignore"}))

    refused = await _step(hass, await _pick(hass, await _menu(hass), "reminders"), {**TIMED, "timed_mode": "ignore"})

    assert refused["errors"] == {"timed_mode": "nothing_to_notify"}


async def test_options_timed_ignored_then_all_day_ignored_is_refused_and_the_other_order_is_not(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Both kinds can be ignored in turn only if the first goes back to notify before the second is ignored."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    menu = await _menu(hass)
    menu = await _step(hass, await _pick(hass, menu, "reminders"), {**TIMED, "timed_mode": "ignore"})

    refused = await _step(hass, await _pick(hass, menu, "all_day"), {**ALL_DAY, "all_day_mode": "ignore"})
    assert refused["errors"] == {"all_day_mode": "nothing_to_notify"}

    menu = await _step(hass, refused, ALL_DAY)
    menu = await _step(hass, await _pick(hass, menu, "reminders"), TIMED)
    menu = await _step(hass, await _pick(hass, menu, "all_day"), {**ALL_DAY, "all_day_mode": "ignore"})

    assert menu["type"] is FlowResultType.MENU


# --- save on options that were already invalid -------------------------------------------------------------------------


async def test_options_save_reopens_the_timed_page_when_its_start_entry_is_missing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Stored notices on and no 0 entry: ``save`` shows the timed page with the error and the markers, then it saves."""
    freezer.move_to(T_EARLY)
    entry = make_entry({"missed_enabled": True, "reminders": MISSING_START})
    await setup_entry(hass, entry)
    menu = await _menu(hass)

    page = await _pick(hass, menu, "save")

    assert page["type"] is FlowResultType.FORM
    assert page["step_id"] == "reminders"
    assert page["errors"] == {"start_reminder": "missed_requires_start_reminder"}
    assert "{calendar_name}" in page["description_placeholders"]["markers"]
    assert _suggested(page)["reminders"] == timed_items(("-15min", "soon"))
    assert _suggested(page)["start_reminder"] is False
    assert _suggested(page)["start_text"] == load_common("en")["default_reminder_start"]
    assert dict(entry.options)["reminders"] == MISSING_START

    fixed = await _step(hass, page, {**TIMED, "start_text": "now", "reminders": timed_items(("-15", "soon"))})
    assert fixed["type"] is FlowResultType.MENU
    assert dict(entry.options)["reminders"] == MISSING_START
    done = await _save(hass, fixed)

    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entry.options)["reminders"] == [{"offset": -15, "text": "soon"}, {"offset": 0, "text": "now"}]


async def test_options_save_reopens_the_all_day_page_when_both_kinds_are_ignored(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Both modes stored as ignore: ``save`` shows the all-day page with ``nothing_to_notify`` on its mode field."""
    freezer.move_to(T_EARLY)
    entry = make_entry({"timed_mode": "ignore", "all_day_mode": "ignore"})
    await setup_entry(hass, entry)

    page = await _pick(hass, await _menu(hass), "save")

    assert page["step_id"] == "all_day"
    assert page["errors"] == {"all_day_mode": "nothing_to_notify"}
    assert "markers" in page["description_placeholders"]
    assert _suggested(page)["all_day_mode"] == "ignore"

    menu = await _step(hass, page, {**ALL_DAY, "all_day_mode": "notify"})
    assert menu["type"] is FlowResultType.MENU
    done = await _save(hass, menu)

    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entry.options)["timed_mode"] == "ignore"
    assert dict(entry.options)["all_day_mode"] == "notify"


async def test_options_save_reopens_the_all_day_page_when_its_start_entry_is_missing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Only the 0 days entry missing: the all-day page, the error on its box."""
    freezer.move_to(T_EARLY)
    entry = make_entry({"missed_enabled": True, "all_day_reminders": MISSING_DAY0})
    await setup_entry(hass, entry)

    page = await _pick(hass, await _menu(hass), "save")

    assert page["step_id"] == "all_day"
    assert page["errors"] == {"same_day_reminder": "missed_requires_day0_reminder"}
    assert _suggested(page)["all_day_reminders"] == all_day_items(("1d", "tomorrow"))
    assert _suggested(page)["same_day_reminder"] is False
    assert _suggested(page)["same_day_text"] == load_common("en")["default_all_day_start"]

    menu = await _step(
        hass, page, {**ALL_DAY, "same_day_text": "today", "all_day_reminders": all_day_items(("1", "tomorrow"))}
    )
    done = await _save(hass, menu)

    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert {"days": 0, "text": "today"} in dict(entry.options)["all_day_reminders"]


async def test_options_save_reopens_one_page_at_a_time_when_both_start_entries_are_missing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The timed page first (first error of the combination), with its own error only; then the all-day page."""
    freezer.move_to(T_EARLY)
    entry = make_entry({"missed_enabled": True, "reminders": MISSING_START, "all_day_reminders": MISSING_DAY0})
    await setup_entry(hass, entry)

    timed = await _pick(hass, await _menu(hass), "save")
    assert timed["step_id"] == "reminders"
    assert timed["errors"] == {"start_reminder": "missed_requires_start_reminder"}
    menu = await _step(hass, timed, TIMED)

    all_day = await _pick(hass, menu, "save")
    assert all_day["step_id"] == "all_day"
    assert all_day["errors"] == {"same_day_reminder": "missed_requires_day0_reminder"}
    menu = await _step(hass, all_day, ALL_DAY)

    assert (await _save(hass, menu))["type"] is FlowResultType.CREATE_ENTRY


async def test_options_save_of_invalid_options_can_be_fixed_from_the_general_page(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Instead of adding the 0 entry, the user turns the notices off on the general page: ``save`` then works."""
    freezer.move_to(T_EARLY)
    entry = make_entry({"missed_enabled": True, "reminders": MISSING_START, "all_day_reminders": MISSING_DAY0})
    await setup_entry(hass, entry)
    menu = await _menu(hass)

    menu = await _step(hass, await _pick(hass, menu, "general"), {**GENERAL, "missed_enabled": False})
    assert menu["type"] is FlowResultType.MENU
    done = await _save(hass, menu)

    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entry.options)["missed_enabled"] is False
    assert dict(entry.options)["reminders"] == MISSING_START
    assert entry.state is ConfigEntryState.LOADED


async def test_options_stored_invalid_options_are_refused_on_the_general_page_too(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """On already invalid options, the general page with notices on says what is missing rather than saving."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"missed_enabled": True, "reminders": MISSING_START}))

    refused = await _step(hass, await _pick(hass, await _menu(hass), "general"), GENERAL)

    assert refused["errors"] == {"missed_enabled": "missed_requires_zero_reminders"}


# --- recipients: the existence check across visits ---------------------------------------------------------------------


def _offered(result: Any, field: str) -> set[str]:
    """Return the names a dropdown field proposes."""
    options = _serialised(result)[field]["selector"]["select"]["options"]
    return {option["value"] if isinstance(option, dict) else option for option in options}


async def test_options_pending_recipients_are_proposed_again_even_if_their_service_is_gone(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A name accepted earlier in the flow is listed and pre-filled on the next visit, and accepted again."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"recipients": ["alice", "ghost"]}))
    menu = await _menu(hass)
    both = {**GENERAL, "recipients": ["alice", "ghost", "bob"]}
    menu = await _step(hass, await _pick(hass, menu, "general"), both)
    assert menu["type"] is FlowResultType.MENU
    hass.services.async_remove("notify", "bob")

    second = await _pick(hass, menu, "general")

    assert {"alice", "bob", "ghost"} <= _offered(second, "recipients")
    assert _suggested(second)["recipients"] == ["alice", "ghost", "bob"]
    accepted = await _step(hass, second, both)
    assert accepted["type"] is FlowResultType.MENU


async def test_options_stored_recipients_are_listed_even_if_their_service_is_gone(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The dropdown offers the registered services and the stored names, fallback ones included."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"recipients": ["alice", "ghost"], "fallback_recipients": ["phantom"]}))

    form = await _options(hass)

    assert set(NOTIFY_NAMES) | {"ghost", "phantom"} <= _offered(form, "recipients")
    assert _offered(form, "fallback_recipients") == _offered(form, "recipients")


# --- an ignored kind with an unreadable field keeps what the flow accepted earlier -------------------------------------


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
async def test_options_ignored_kind_with_an_unreadable_field_keeps_the_rules_accepted_earlier_in_the_flow(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, page: Page
) -> None:
    """The rules to keep are the effective ones: the pending list of the same flow, not the stored one."""
    freezer.move_to(T_EARLY)
    entry = make_entry({page.field: page.kept})
    await setup_entry(hass, entry)
    menu = await _menu(hass)
    accepted = {page.box_text: "now", page.field: page.items((page.valid, "pending"))}
    menu = await _step(hass, await _pick(hass, menu, page.step), {**page.base, **accepted})
    assert menu["type"] is FlowResultType.MENU
    shown, menu = await _visit(hass, menu, page.step)
    pending = shown[page.field]

    menu = await _step(
        hass,
        await _pick(hass, menu, page.step),
        {**page.base, page.mode: "ignore", page.field: page.items(("garbage", "x"))},
    )
    assert menu["type"] is FlowResultType.MENU
    shown, menu = await _visit(hass, menu, page.step)
    assert shown[page.field] == pending
    await _save(hass, menu)

    options = dict(entry.options)
    assert options[page.mode] == "ignore"
    assert [rule["text"] for rule in options[page.field]] == ["pending", "now"]


# --- the start reminder boxes (revision 14) ---------------------------------------------------------------------------


@pytest.mark.parametrize("language", ["en", "fr"])
async def test_options_untouched_default_pages_store_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, language: str
) -> None:
    """Defaults shown (box ticked with the language text, list without 0) and submitted as shown are not stored."""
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
    menu = await _menu(hass)

    timed, menu = await _visit(hass, menu, "reminders")
    all_day, menu = await _visit(hass, menu, "all_day")
    done = await _save(hass, menu)

    texts = load_common(language)
    assert timed["start_reminder"] is True
    assert timed["start_text"] == texts["default_reminder_start"]
    assert [item["offset"] for item in timed["reminders"]] == ["-15min"]
    assert all_day["same_day_reminder"] is True
    assert all_day["same_day_text"] == texts["default_all_day_start"]
    assert [item["days"] for item in all_day["all_day_reminders"]] == ["1d"]
    assert done["type"] is FlowResultType.CREATE_ENTRY
    for key in ("reminders", "all_day_reminders", "start_reminder", "start_text", "same_day_reminder", "same_day_text"):
        assert key not in entry.options


async def test_options_start_boxes_are_folded_into_the_rules_and_never_stored_by_name(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Unticked boxes drop their 0 rule (notices off); ticked ones store it with the stripped text; no form key stays."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    await setup_entry(hass, entry)

    unticked = await _finish(
        hass,
        general={"missed_enabled": False},
        timed={"start_reminder": False, "start_text": "ignored"},
        all_day={"same_day_reminder": False, "same_day_text": "ignored"},
    )
    assert unticked["reminders"] == [{"offset": -15, "text": "before {event_name}"}]
    assert unticked["all_day_reminders"] == [{"days": 1, "text": "tomorrow {event_name}"}]

    ticked = await _finish(
        hass,
        general={"missed_enabled": False},
        timed={"start_text": "  go {event_name}  "},
        all_day={"same_day_text": "\n today {event_name} "},
    )
    assert ticked["reminders"] == [
        {"offset": -15, "text": "before {event_name}"},
        {"offset": 0, "text": "go {event_name}"},
    ]
    assert ticked["all_day_reminders"] == [
        {"days": 1, "text": "tomorrow {event_name}"},
        {"days": 0, "text": "today {event_name}"},
    ]
    for options in (unticked, ticked):
        for key in ("start_reminder", "start_text", "same_day_reminder", "same_day_text"):
            assert key not in options


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
async def test_options_a_reopened_start_box_shows_the_pending_state(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, page: Page
) -> None:
    """In the same flow the page shows the box and the text it accepted; an unticked box shows the default text again."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"missed_enabled": False}))
    menu = await _menu(hass)
    default = load_common("en")["default_reminder_start" if page.step == "reminders" else "default_all_day_start"]

    menu = await _step(hass, await _pick(hass, menu, page.step), {**page.base, page.box_text: "new text"})
    shown, menu = await _visit(hass, menu, page.step)
    assert (shown[page.box], shown[page.box_text]) == (True, "new text")

    menu = await _step(hass, await _pick(hass, menu, page.step), {**page.base, page.box: False, page.box_text: "lost"})
    shown, menu = await _visit(hass, menu, page.step)

    assert (shown[page.box], shown[page.box_text]) == (False, default)


async def test_options_missed_on_after_unticking_the_start_box_is_refused_on_the_general_page(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Notices off, the box unticked (accepted), then notices on: ``missed_requires_zero_reminders`` on the general page."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"missed_enabled": False}))
    menu = await _menu(hass)
    menu = await _step(hass, await _pick(hass, menu, "reminders"), {**TIMED, "start_reminder": False})
    assert menu["type"] is FlowResultType.MENU

    refused = await _step(hass, await _pick(hass, menu, "general"), GENERAL)

    assert refused["step_id"] == "general"
    assert refused["errors"] == {"missed_enabled": "missed_requires_zero_reminders"}
    menu = await _step(hass, refused, {**GENERAL, "missed_enabled": False})
    assert menu["type"] is FlowResultType.MENU


# --- the "Test a reminder" page ---------------------------------------------------------------------------------------

DEFAULT_CHOICES = ["o-15", "o0", "d1", "d0", "missed", "back"]
BOTH = {"recipients": ["alice", "bob"], "fallback_recipients": ["backup"]}


def _choices(result: Any) -> list[tuple[str, str]]:
    """Return the ``(value, label)`` pairs of the dropdown of the test form."""
    options = _serialised(result)["reminder"]["selector"]["select"]["options"]
    return [(option["value"], option["label"]) for option in options]


async def _open_test(hass: HomeAssistant, entry_id: str = ENTRY_ID) -> Any:
    """Open the options flow and choose the test page: its form."""
    form = await _pick(hass, await _menu(hass, entry_id), "test")
    assert form["type"] is FlowResultType.FORM
    assert form["step_id"] == "test"
    return form


async def _run_test(hass: HomeAssistant, form: Any, value: str) -> Any:
    """Submit the test form with a choice."""
    return await _step(hass, form, {"reminder": value})


def _label(language: str, key: str, duration: str = "") -> str:
    """Return a word of the test page as written in a translation file."""
    return load_common(language)[key].replace("{duration}", duration)


async def test_options_test_form_is_a_single_dropdown_of_the_reminders_then_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The form has one required dropdown (single, no free typing) with the reminders in order, then "back"."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    form = await _open_test(hass)

    assert form["last_step"] is False
    assert not form.get("errors")
    assert _field_names(form) == {"reminder"}
    field = _serialised(form)["reminder"]
    assert field["required"] is True
    config = field["selector"]["select"]
    assert config["mode"] == "dropdown"
    assert not config["multiple"]
    assert not config["custom_value"]
    assert _choices(form) == [
        ("o-15", _label("en", "test_label_timed_before", "15min")),
        ("o0", _label("en", "test_label_timed_start")),
        ("d1", _label("en", "test_label_all_day_before", "1d")),
        ("d0", _label("en", "test_label_all_day_same_day")),
        ("missed", _label("en", "test_label_missed")),
        ("back", _label("en", "test_label_back")),
    ]
    assert [value for value, _label_text in _choices(form)] == DEFAULT_CHOICES


async def test_options_test_form_is_in_the_language_of_home_assistant(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """With Home Assistant in French the labels are those of ``fr.json``."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    hass.config.language = "fr"

    form = await _open_test(hass)

    assert _choices(form) == [
        ("o-15", _label("fr", "test_label_timed_before", "15min")),
        ("o0", _label("fr", "test_label_timed_start")),
        ("d1", _label("fr", "test_label_all_day_before", "1d")),
        ("d0", _label("fr", "test_label_all_day_same_day")),
        ("missed", _label("fr", "test_label_missed")),
        ("back", _label("fr", "test_label_back")),
    ]


async def test_options_test_form_labels_after_and_long_durations(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A reminder after the start and a long one are labelled with the compact duration of the lists."""
    freezer.move_to(T_EARLY)
    rules = [{"offset": -1560, "text": "a"}, {"offset": 0, "text": "b"}, {"offset": 245, "text": "c"}]
    await setup_entry(hass, make_entry({"reminders": rules, "all_day_reminders": [{"days": 2, "text": "d"}]}))

    form = await _open_test(hass)

    assert _choices(form)[:4] == [
        ("o-1560", _label("en", "test_label_timed_before", "1d2h")),
        ("o0", _label("en", "test_label_timed_start")),
        ("o245", _label("en", "test_label_timed_after", "4h05")),
        ("d2", _label("en", "test_label_all_day_before", "2d")),
    ]


async def test_options_test_back_returns_to_the_menu_and_sends_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The last choice goes back to the main menu; no service is called."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry(BOTH))

    menu = await _run_test(hass, await _open_test(hass), "back")

    assert menu["type"] is FlowResultType.MENU
    assert menu["step_id"] == "init"
    assert menu["menu_options"] == MENU_OPTIONS
    assert not notify.messages


async def test_options_test_refuses_a_value_that_is_not_offered(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The dropdown has no free typing: another value never reaches the step."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    with pytest.raises(InvalidData):
        await _run_test(hass, await _open_test(hass), "o-99")

    assert not notify.messages


async def test_options_test_a_reminder_goes_to_the_recipients_only_and_shows_the_result(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A reminder is rendered with the fictitious event and sent once to each recipient, never to a fallback."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry(BOTH))

    result = await _run_test(hass, await _open_test(hass), "o-15")

    assert [(m.service, m.title, m.message) for m in notify.messages] == [
        ("alice", "Family", "before Test event"),
        ("bob", "Family", "before Test event"),
    ]
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "test_result"
    assert result["menu_options"] == ["test", "init"]
    assert result["description_placeholders"] == {
        "reminder": _label("en", "test_label_timed_before", "15min"),
        "results": "- `alice`: ok\n- `bob`: ok",
    }


async def test_options_test_the_fictitious_event_is_due_now(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The text is rendered with the markers of an event placed so that the reminder is due at this very minute."""
    freezer.move_to("2027-03-10 07:30:42+00:00")
    text = "{status} {minutes_until} {minutes_ago} {event_start}"
    await setup_entry(hass, make_entry({"reminders": [{"offset": -15, "text": text}, {"offset": 0, "text": text}]}))

    await _run_test(hass, await _open_test(hass), "o-15")

    assert [m.message for m in notify.messages] == ["future 15 0 2027-03-10 08:45"]


async def test_options_test_a_failing_and_an_unregistered_service_show_their_error(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """One line per service, in order: ``ok`` or the error; one failure does not stop the others."""
    freezer.move_to(T_EARLY)
    notify.failing["bob"] = "boom"
    await setup_entry(hass, make_entry({"recipients": ["alice", "bob", "gone", "carol"]}))

    result = await _run_test(hass, await _open_test(hass), "o0")

    assert result["description_placeholders"]["results"].splitlines() == [
        "- `alice`: ok",
        "- `bob`: HomeAssistantError: boom",
        "- `gone`: Service notify.gone not found",
        "- `carol`: ok",
    ]
    assert [m.service for m in notify.messages] == ["alice", "carol"]


async def test_options_test_the_missed_notice_reaches_recipients_and_fallbacks_with_missed_by(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Each recipient gets its own notice, each fallback one naming every recipient."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry(BOTH))

    result = await _run_test(hass, await _open_test(hass), "missed")

    assert [(m.service, m.title, m.message) for m in notify.messages] == [
        ("alice", "Family", "missed Test event by alice"),
        ("bob", "Family", "missed Test event by bob"),
        ("backup", "Family", "missed Test event by alice, bob"),
    ]
    assert result["description_placeholders"]["reminder"] == _label("en", "test_label_missed")
    assert result["description_placeholders"]["results"] == "- `alice`: ok\n- `bob`: ok\n- `backup`: ok"


async def test_options_test_result_menu_leads_to_another_test_or_back_to_the_menu(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The "Test another" option shows the form again, pre-filled with the reminder just tested; "back" the main menu."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    result = await _run_test(hass, await _open_test(hass), "d1")

    again = await _pick(hass, result, "test")

    assert again["type"] is FlowResultType.FORM
    assert again["step_id"] == "test"
    assert _suggested(again) == {"reminder": "d1"}
    second = await _run_test(hass, again, "o0")
    assert second["step_id"] == "test_result"
    assert second["description_placeholders"]["reminder"] == _label("en", "test_label_timed_start")
    menu = await _pick(hass, second, "init")
    assert menu["type"] is FlowResultType.MENU
    assert menu["step_id"] == "init"
    assert menu["menu_options"] == MENU_OPTIONS
    assert len(notify.messages) == 2


async def test_options_test_form_suggests_the_first_reminder_then_the_last_tested_one_while_offered(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """First visit: the first choice; after a test: that reminder; once it is no longer offered: the first one again."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    form = await _open_test(hass)
    assert _suggested(form) == {"reminder": "o-15"}

    result = await _run_test(hass, form, "missed")
    menu = await _pick(hass, result, "init")
    assert _suggested(await _pick(hass, menu, "test")) == {"reminder": "missed"}

    # The reminder tested last stops being offered (missed notices off on the general page).
    menu = await _step(hass, await _pick(hass, await _menu(hass), "general"), {**GENERAL, "missed_enabled": False})
    form = await _pick(hass, menu, "test")
    assert "missed" not in [value for value, _text in _choices(form)]
    assert _suggested(form) == {"reminder": "o-15"}


async def test_options_test_back_is_the_only_choice_when_nothing_can_be_tested(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """With both kinds ignored in the entry, the dropdown has only "back", which is suggested."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"timed_mode": "ignore", "all_day_mode": "ignore", "missed_enabled": False}))

    form = await _open_test(hass)

    assert [value for value, _text in _choices(form)] == ["back"]
    assert _suggested(form) == {"reminder": "back"}


async def test_options_test_uses_the_values_of_the_flow_even_when_not_saved(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """An edited text, edited recipients and an ignored kind are used by the test; the entry is untouched."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    await setup_entry(hass, entry)
    before = dict(entry.options)
    menu = await _menu(hass)
    menu = await _step(
        hass, await _pick(hass, menu, "reminders"), {**TIMED, "reminders": timed_items(("-15", "NEW {event_name}"))}
    )
    menu = await _step(hass, await _pick(hass, menu, "general"), {**GENERAL, "recipients": ["carol"]})

    result = await _run_test(hass, await _pick(hass, menu, "test"), "o-15")

    assert [(m.service, m.message) for m in notify.messages] == [("carol", "NEW Test event")]
    assert result["description_placeholders"]["results"] == "- `carol`: ok"
    assert dict(entry.options) == before

    menu = await _pick(hass, result, "init")
    menu = await _step(hass, await _pick(hass, menu, "reminders"), {**TIMED, "timed_mode": "ignore"})
    menu = await _step(hass, await _pick(hass, menu, "general"), {**GENERAL, "missed_enabled": False})
    form = await _pick(hass, menu, "test")
    assert [value for value, _text in _choices(form)] == ["d1", "d0", "back"]


async def test_options_test_leaves_nothing_behind_and_a_later_save_changes_nothing(  # pylint: disable=too-many-locals
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    hass_storage: dict[str, Any],
) -> None:
    """No queue, ledger, stored file or bus event is touched; saving afterwards writes and reloads nothing."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    await setup_entry(hass, entry)
    await _finish(hass)  # the options in their stored form, as the existing "nothing changed" test does
    coordinator = entry.runtime_data
    sent, failed, expired = (record_events(hass, event) for event in (EVENT_SENT, EVENT_FAILED, EVENT_EXPIRED))
    state, stored, options = coordinator.state.to_dict(), repr(hass_storage), dict(entry.options)
    reads = calendar.calls

    menu = await _menu(hass)
    for value in ("o-15", "missed", "d0"):
        result = await _run_test(hass, await _pick(hass, menu, "test"), value)
        menu = await _pick(hass, result, "init")
    done = await _save(hass, menu)

    assert [m.message for m in notify.messages] == [
        "before Test event",
        "missed Test event by alice",
        "today Test event",
    ]
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entry.options) == options
    assert entry.runtime_data is coordinator
    assert coordinator.state.to_dict() == state
    assert repr(hass_storage) == stored
    assert calendar.calls == reads
    await hass.async_block_till_done()
    assert not sent
    assert not failed
    assert not expired


async def test_options_test_works_when_the_entry_is_not_loaded(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The page needs no coordinator: an entry never set up can test a reminder."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    entry.add_to_hass(hass)
    assert entry.state is ConfigEntryState.NOT_LOADED

    result = await _run_test(hass, await _open_test(hass), "o0")

    assert result["step_id"] == "test_result"
    assert [(m.service, m.message) for m in notify.messages] == [("alice", "start Test event")]


async def test_options_test_with_nobody_to_send_to_is_an_error_on_the_form(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """An entry edited by hand without recipients: ``no_recipients`` on the form, and nothing is sent."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"recipients": []}))

    refused = await _run_test(hass, await _open_test(hass), "o-15")

    assert refused["type"] is FlowResultType.FORM
    assert refused["step_id"] == "test"
    assert refused["errors"] == {"base": "no_recipients"}
    assert _suggested(refused) == {"reminder": "o-15"}
    assert not notify.messages


async def test_options_test_missed_without_recipients_still_reaches_the_fallbacks(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The error is only for "nobody at all": a fallback alone gets the missed notice."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"recipients": [], "fallback_recipients": ["backup"]}))

    result = await _run_test(hass, await _open_test(hass), "missed")

    assert [(m.service, m.message) for m in notify.messages] == [("backup", "missed Test event by ")]
    assert result["step_id"] == "test_result"


async def test_options_test_result_without_a_report_shows_the_test_form(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The result menu is never offered before a test; reached directly it falls back on the form."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    await _menu(hass)
    flow = next(iter(hass.config_entries.options._progress.values()))  # pylint: disable=protected-access
    assert isinstance(flow, NeverMissOptionsFlow)

    result = await flow.async_step_test_result()

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "test"


# --- the hide and replace pages (revision 17) ---------------------------------------------------------------------------

HIDE: dict[str, Any] = {"hidden_words": ["Poubelle", "anniversaire"], "hidden_pattern": "^golf"}
REPLACE: dict[str, Any] = {"replacements": [{"search": " - anniversaire", "replace": ""}]}


async def _open_page(hass: HomeAssistant, page: str) -> Any:
    """Open the options flow and choose a page: its form."""
    form = await _pick(hass, await _menu(hass), page)
    assert form["type"] is FlowResultType.FORM
    assert form["step_id"] == page
    assert form["last_step"] is False
    return form


async def test_options_hide_form_has_a_list_of_words_and_a_pattern(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The words are a multiple text selector and the pattern a single one, both optional, words first."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    form = await _open_page(hass, "hide")

    serialised = _serialised(form)
    assert list(serialised) == ["hidden_words", "hidden_pattern"]
    assert serialised["hidden_words"]["required"] is False
    assert serialised["hidden_pattern"]["required"] is False
    assert serialised["hidden_words"]["selector"]["text"]["multiple"] is True
    assert not serialised["hidden_pattern"]["selector"]["text"].get("multiple")
    assert _suggested(form) == {"hidden_words": [], "hidden_pattern": ""}


async def test_options_hide_form_is_prefilled_with_the_stored_values_as_typed(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The words and the pattern come back as written, without the blank words or the duplicates."""
    freezer.move_to(T_EARLY)
    await setup_entry(
        hass, make_entry({"hidden_words": ["Poubelle", " ", "poubelle", "Évènement"], "hidden_pattern": " ^Golf$ "})
    )

    form = await _open_page(hass, "hide")

    assert _suggested(form) == {"hidden_words": ["Poubelle", "Évènement"], "hidden_pattern": " ^Golf$ "}


async def test_options_hide_form_shows_no_pattern_for_an_unreadable_stored_one(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A stored pattern that is not a string is shown empty."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"hidden_pattern": 5}))

    assert _suggested(await _open_page(hass, "hide"))["hidden_pattern"] == ""


async def test_options_hide_valid_submit_goes_back_to_the_menu_and_save_stores_the_values(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Blank and duplicate words are dropped; nothing is written before ``save``; the reload hides the event."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    first = await setup_entry(hass, entry)
    before = dict(entry.options)
    values = {"hidden_words": ["Poubelle", "", "poubelle ", "anniversaire"], "hidden_pattern": "^golf"}

    menu = await _step(hass, await _open_page(hass, "hide"), values)

    assert menu["type"] is FlowResultType.MENU
    assert menu["step_id"] == "init"
    assert dict(entry.options) == before
    done = await _save(hass, menu)

    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["hidden_words"] == ["Poubelle", "anniversaire"]
    assert entry.options["hidden_pattern"] == "^golf"
    assert entry.runtime_data is not first
    assert entry.runtime_data.config.titles.is_hidden("Sortir les poubelles")
    assert entry.runtime_data.config.titles.is_hidden("Golf du dimanche")


async def test_options_hide_an_emptied_page_stores_nothing_to_hide(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Fields the frontend leaves out read as empty: the stored words and pattern are cleared."""
    freezer.move_to(T_EARLY)
    entry = make_entry({"hidden_words": ["a"], "hidden_pattern": "b"})
    await setup_entry(hass, entry)

    await _save(hass, await _step(hass, await _open_page(hass, "hide"), {}))

    assert entry.options["hidden_words"] == []
    assert entry.options["hidden_pattern"] == ""


@pytest.mark.parametrize(
    ("typed", "field", "code", "placeholders"),
    [
        ({"hidden_words": ["a" * 201]}, "hidden_words", "text_too_long", {"max": "200"}),
        ({"hidden_pattern": "a" * 201}, "hidden_pattern", "text_too_long", {"max": "200"}),
        ({"hidden_pattern": "("}, "hidden_pattern", "invalid_pattern", {}),
        ({"hidden_pattern": "x|"}, "hidden_pattern", "pattern_matches_empty", {}),
    ],
    ids=["word_too_long", "pattern_too_long", "invalid_pattern", "matches_empty"],
)
async def test_options_hide_errors_show_on_their_field_and_keep_the_submitted_values(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    typed: dict[str, Any],
    field: str,
    code: str,
    placeholders: dict[str, str],
) -> None:
    """Each error is on its field, the form shows what was typed, and a fix goes back to the menu."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    result = await _step(hass, await _open_page(hass, "hide"), {**HIDE, **typed})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "hide"
    assert result["errors"] == {field: code}
    assert placeholders.items() <= result["description_placeholders"].items()
    for key, value in typed.items():
        assert _suggested(result)[key] == value
    if code == "invalid_pattern":
        assert result["description_placeholders"]["error"].strip()

    assert (await _step(hass, result, HIDE))["type"] is FlowResultType.MENU


async def test_options_replace_form_is_a_list_of_objects_with_a_required_search(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A multiple object selector: the text to replace is required, its replacement is not."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    form = await _open_page(hass, "replace")

    serialised = _serialised(form)
    assert list(serialised) == ["replacements"]
    assert serialised["replacements"]["required"] is False
    selector = serialised["replacements"]["selector"]["object"]
    assert selector["multiple"] is True
    assert set(selector["fields"]) == {"search", "replace"}
    assert selector["fields"]["search"]["required"] is True
    assert selector["fields"]["replace"]["required"] is False
    assert selector["label_field"] == "search"
    assert selector["description_field"] == "replace"
    assert selector["translation_key"] == "replacements"
    assert _suggested(form) == {"replacements": []}


async def test_options_replace_form_is_prefilled_in_the_stored_order(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The stored replacements come back as typed, in order; an unreadable item is not shown."""
    freezer.move_to(T_EARLY)
    stored = [{"search": "b", "replace": "c"}, "junk", {"search": " - a", "replace": ""}, {"search": "a"}]
    await setup_entry(hass, make_entry({"replacements": stored}))

    form = await _open_page(hass, "replace")

    assert _suggested(form)["replacements"] == [
        {"search": "b", "replace": "c"},
        {"search": " - a", "replace": ""},
        {"search": "a", "replace": ""},
    ]


async def test_options_replace_valid_submit_goes_back_to_the_menu_and_save_stores_it_as_typed(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The search keeps its leading space; the empty replacement is stored; the reload uses it."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    first = await setup_entry(hass, entry)
    before = dict(entry.options)

    menu = await _step(hass, await _open_page(hass, "replace"), REPLACE)

    assert menu["type"] is FlowResultType.MENU
    assert dict(entry.options) == before
    done = await _save(hass, menu)

    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["replacements"] == [{"search": " - anniversaire", "replace": ""}]
    assert entry.runtime_data is not first
    assert entry.runtime_data.config.titles.display("Bastien - anniversaire") == "Bastien"


async def test_options_replace_an_item_without_a_search_is_refused_by_the_selector(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The ``search`` key is required in an item: the selector raises before the step."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())
    form = await _open_page(hass, "replace")

    with pytest.raises(InvalidData):
        await _step(hass, form, {"replacements": [{"replace": "x"}]})


@pytest.mark.parametrize(
    ("typed", "code", "placeholders"),
    [
        ([{"search": "", "replace": "x"}], "empty_search", {}),
        ([{"search": "a" * 201, "replace": ""}], "text_too_long", {"max": "200"}),
        ([{"search": "a", "replace": "b" * 201}], "text_too_long", {"max": "200"}),
    ],
    ids=["empty_search", "search_too_long", "replace_too_long"],
)
async def test_options_replace_errors_show_on_the_list_and_keep_the_submitted_values(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    typed: list[dict[str, str]],
    code: str,
    placeholders: dict[str, str],
) -> None:
    """The error is on ``replacements``, the form shows the typed rows, and a fix goes back to the menu."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry())

    result = await _step(hass, await _open_page(hass, "replace"), {"replacements": typed})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "replace"
    assert result["errors"] == {"replacements": code}
    assert placeholders.items() <= result["description_placeholders"].items()
    assert _suggested(result)["replacements"] == typed

    assert (await _step(hass, result, REPLACE))["type"] is FlowResultType.MENU


async def test_options_replace_an_empty_row_is_skipped_and_an_emptied_page_clears_the_list(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A row with nothing in it is dropped; with no field at all the stored list is cleared."""
    freezer.move_to(T_EARLY)
    entry = make_entry({"replacements": [{"search": "a", "replace": "b"}]})
    await setup_entry(hass, entry)
    rows = [{"search": "x", "replace": "y"}, {"search": "", "replace": ""}]

    menu = await _step(hass, await _open_page(hass, "replace"), {"replacements": rows})
    await _save(hass, menu)
    assert entry.options["replacements"] == [{"search": "x", "replace": "y"}]

    await _save(hass, await _step(hass, await _open_page(hass, "replace"), {}))
    assert entry.options["replacements"] == []


async def test_options_hide_and_replace_values_survive_navigation_and_closing_discards_them(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Reopening a page shows the pending values; closing the dialog before ``save`` changes nothing."""
    freezer.move_to(T_EARLY)
    entry = make_entry()
    await setup_entry(hass, entry)
    before = dict(entry.options)
    menu = await _menu(hass)

    menu = await _step(hass, await _pick(hass, menu, "hide"), HIDE)
    menu = await _step(hass, await _pick(hass, menu, "replace"), REPLACE)
    hide, menu = await _visit(hass, menu, "hide")
    replace, menu = await _visit(hass, menu, "replace")

    assert hide == HIDE
    assert replace == REPLACE
    hass.config_entries.options.async_abort(menu["flow_id"])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert dict(entry.options) == before


async def test_options_a_page_that_is_refused_does_not_change_what_the_hide_page_shows_next(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A refused submission is not kept."""
    freezer.move_to(T_EARLY)
    await setup_entry(hass, make_entry({"hidden_words": ["kept"]}))
    menu = await _menu(hass)

    refused = await _step(hass, await _pick(hass, menu, "hide"), {"hidden_pattern": "("})
    menu = await _step(hass, refused, {"hidden_words": ["kept"]})

    assert _suggested(await _pick(hass, menu, "hide"))["hidden_words"] == ["kept"]


async def test_options_test_page_uses_the_pending_replacements_and_ignores_the_hiding(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A replacement set in the flow and not yet saved applies to the test message; a hidden word does not block it."""
    freezer.move_to(T_EARLY)
    entry = make_entry({"reminders": [{"offset": -15, "text": "{event_name}"}, {"offset": 0, "text": "x"}]})
    await setup_entry(hass, entry)
    menu = await _menu(hass)
    menu = await _step(
        hass, await _pick(hass, menu, "replace"), {"replacements": [{"search": "Test", "replace": "Try"}]}
    )
    menu = await _step(hass, await _pick(hass, menu, "hide"), {"hidden_words": ["test"]})

    await _run_test(hass, await _pick(hass, menu, "test"), "o-15")

    assert [m.message for m in notify.messages] == ["Try event"]
    assert "replacements" not in entry.options
