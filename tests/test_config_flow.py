"""Tests of the config flow (one step) and of the options flow (a menu, pages, a test page and a result menu).

The rules of the parsers (durations, bounds, duplicates, markers) are tested in ``test_validation.py``: here each error
code is seen once, through the flow, on the field that shows it.
"""

# pylint: disable=redefined-outer-name,too-many-arguments,too-many-positional-arguments,too-many-locals

from collections.abc import Awaitable, Callable
from typing import Any, NamedTuple

from custom_components.calendar_nevermiss.const import DOMAIN, EVENT_EXPIRED, EVENT_FAILED, EVENT_SENT
from custom_components.calendar_nevermiss.models import MissedNotice, NotifierState, event_key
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
    BASE_OPTIONS,
    ENTRY_ID,
    EVENT,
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
from .helpers import CALENDAR, all_day_items, load_common, timed_items

GENERAL: dict[str, Any] = {
    "recipients": ["notify.alice"],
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
HIDE: dict[str, Any] = {"hidden_words": ["Poubelle", "anniversaire"], "hidden_pattern": "^golf"}
REPLACE: dict[str, Any] = {"replacements": [{"search": " - anniversaire", "replace": ""}]}
# The values of a valid submission of each page of the options flow, by menu option.
BASES: dict[str, dict[str, Any]] = {
    "general": GENERAL,
    "reminders": TIMED,
    "all_day": ALL_DAY,
    "hide": HIDE,
    "replace": REPLACE,
    "texts": TEXTS,
}
MENU_OPTIONS = ["general", "reminders", "all_day", "hide", "replace", "texts", "test", "save"]
# The fields of each form of the options flow.
PAGE_FIELDS: dict[str, set[str]] = {
    "general": {
        "recipients",
        "fallback_recipients",
        "expiry_minutes",
        "missed_enabled",
        "missed_expiry_minutes",
        "group",
    },
    "reminders": {"timed_mode", "timed_ignored_log", "start_reminder", "start_text", "reminders"},
    "all_day": {
        "all_day_mode",
        "all_day_ignored_log",
        "all_day_time",
        "same_day_reminder",
        "same_day_text",
        "all_day_reminders",
    },
    "hide": {"hidden_words", "hidden_pattern"},
    "replace": {"replacements"},
    "texts": {"title_text", "ongoing_text", "past_text", "missed_text"},
    "test": {"reminder"},
}
# A change on each page, and the options it ends up in once saved.
PAGE_CHANGES: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "general": ({**GENERAL, "group": True}, {"group": True}),
    "reminders": (
        {**TIMED, "reminders": timed_items(("-30", "soon")), "start_text": "now"},
        {"reminders": [{"offset": -30, "text": "soon"}, {"offset": 0, "text": "now"}]},
    ),
    "all_day": ({**ALL_DAY, "all_day_time": "09:15:00"}, {"all_day_time": "09:15:00"}),
    "hide": (
        {**HIDE, "hidden_words": ["Poubelle", "", "poubelle ", "anniversaire"]},
        {"hidden_words": ["Poubelle", "anniversaire"], "hidden_pattern": "^golf"},
    ),
    "replace": (REPLACE, {"replacements": [{"search": " - anniversaire", "replace": ""}]}),
    "texts": ({**TEXTS, "past_text": "over: {event_name}"}, {"past_text": "over: {event_name}"}),
}
ABSENT = object()  # a field left out of a submission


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
    items: Callable[..., list[dict[str, str]]]  # builds the items of the field
    kept: list[dict[str, Any]]  # stored rules, to see them kept
    valid: str  # a valid duration
    stored: list[dict[str, Any]]  # what ``valid`` is stored as
    missing: list[dict[str, Any]]  # stored rules without the 0 entry
    code: str  # the error of an unticked box when missed notices are on
    default: str  # key of the default text of the box


PAGES = [
    Page(
        "reminders",
        "timed",
        "reminders",
        "offset",
        "start_reminder",
        "start_text",
        "timed_mode",
        TIMED,
        timed_items,
        [{"offset": -30, "text": "soon"}, {"offset": 0, "text": "now"}],
        "-1h",
        [{"offset": -60, "text": "in an hour"}],
        [{"offset": -15, "text": "soon"}],
        "missed_requires_start_reminder",
        "default_reminder_start",
    ),
    Page(
        "all_day",
        "all_day",
        "all_day_reminders",
        "days",
        "same_day_reminder",
        "same_day_text",
        "all_day_mode",
        ALL_DAY,
        all_day_items,
        [{"days": 2, "text": "in two days"}, {"days": 0, "text": "today"}],
        "3",
        [{"days": 3, "text": "in three days"}],
        [{"days": 1, "text": "tomorrow"}],
        "missed_requires_day0_reminder",
        "default_all_day_start",
    ),
]
PAGE_IDS = ["timed", "all_day"]

Setup = Callable[..., Awaitable[MockConfigEntry]]


@pytest.fixture
def setup(hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify) -> Setup:
    """Return a function that sets up a notifier with the given options, early in the morning."""

    async def _setup(options: dict[str, Any] | None = None) -> MockConfigEntry:
        freezer.move_to(T_EARLY)
        entry = make_entry(options)
        await setup_entry(hass, entry)
        return entry

    return _setup


def _suggested(result: Any) -> dict[str, Any]:
    """Return the values a form shows, by field."""
    return {
        str(marker): marker.description["suggested_value"]
        for marker in result["data_schema"].schema
        if marker.description and "suggested_value" in marker.description
    }


def _field_names(result: Any) -> set[str]:
    """Return the names of the fields of a form."""
    return {str(marker) for marker in result["data_schema"].schema}


def _serialised(result: Any) -> dict[str, dict[str, Any]]:
    """Return the fields of a form as the frontend gets them, by name."""
    fields = probatio.to_field_list(result["data_schema"], custom_serializer=cv.custom_serializer)
    return {field["name"]: field for field in fields}


async def _menu(hass: HomeAssistant, entry_id: str = ENTRY_ID) -> Any:
    """Open the options flow of an entry: the menu."""
    result = await hass.config_entries.options.async_init(entry_id)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "init"
    return result


async def _pick(hass: HomeAssistant, menu: Any, page: str) -> Any:
    """Choose one option of a menu."""
    return await hass.config_entries.options.async_configure(menu["flow_id"], {"next_step_id": page})


async def _step(hass: HomeAssistant, result: Any, values: dict[str, Any]) -> Any:
    """Submit one step of the options flow."""
    return await hass.config_entries.options.async_configure(result["flow_id"], values)


async def _open(hass: HomeAssistant, page: str) -> Any:
    """Open the options flow and choose a page: its form."""
    form = await _pick(hass, await _menu(hass), page)
    assert form["type"] is FlowResultType.FORM
    assert form["step_id"] == page
    return form


async def _submit(hass: HomeAssistant, menu: Any, page: str, values: dict[str, Any]) -> Any:
    """Choose a page, submit it; check that the menu is back and return it."""
    back = await _step(hass, await _pick(hass, menu, page), values)
    assert back["type"] is FlowResultType.MENU
    assert back["step_id"] == "init"
    return back


async def _visit(hass: HomeAssistant, menu: Any, page: str) -> tuple[dict[str, Any], Any]:
    """Open a page only to read what it shows, then submit it as shown: its suggested values and the menu back."""
    form = await _pick(hass, menu, page)
    shown = _suggested(form)
    return shown, await _step(hass, form, shown)


async def _save(hass: HomeAssistant, menu: Any) -> Any:
    """Choose ``save`` in the menu and wait for the reload that may follow."""
    result = await _pick(hass, menu, "save")
    await hass.async_block_till_done(wait_background_tasks=True)
    return result


async def _finish(hass: HomeAssistant, entry_id: str = ENTRY_ID, **steps: dict[str, Any]) -> dict[str, Any]:
    """Submit the four main pages (values over the defaults above; ``ABSENT`` drops a field), save, return the options."""
    menu = await _menu(hass, entry_id)
    for page, base, key in (
        ("general", GENERAL, "general"),
        ("reminders", TIMED, "timed"),
        ("all_day", ALL_DAY, "all_day"),
        ("texts", TEXTS, "texts"),
    ):
        values = {k: v for k, v in {**base, **steps.get(key, {})}.items() if v is not ABSENT}
        menu = await _submit(hass, menu, page, values)
    result = await _save(hass, menu)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    return dict(hass.config_entries.async_get_entry(entry_id).options)  # type: ignore[union-attr]


# --- the config flow ------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("freezer", "calendar")
@pytest.mark.parametrize(
    ("attributes", "title", "fallback"),
    [
        ({"friendly_name": "Family"}, "Family", ["notify.backup"]),
        ({}, "test", []),
        (None, CALENDAR, ["notify.backup"]),
    ],
    ids=["friendly_name", "object_id_no_fallback", "no_state"],
)
async def test_user_step_creates_the_entry(
    hass: HomeAssistant, notify: FakeNotify, attributes: dict[str, str] | None, title: str, fallback: list[str]
) -> None:
    """The entry holds the calendar in its data and the two lists of recipients (the fallback is optional) in its options."""
    if attributes is None:
        hass.states.async_remove(CALENDAR)
    else:
        hass.states.async_set(CALENDAR, "off", attributes)
    values: dict[str, Any] = {"calendar_entity": CALENDAR, "recipients": ["notify.alice", "notify.bob"]}
    if fallback:
        values["fallback_recipients"] = fallback

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], values)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == title
    assert result["data"] == {"calendar_entity": CALENDAR}
    assert result["options"] == {"recipients": ["notify.alice", "notify.bob"], "fallback_recipients": fallback}
    (entry,) = hass.config_entries.async_entries(DOMAIN)
    assert entry.unique_id == CALENDAR
    assert entry.state is ConfigEntryState.LOADED


@pytest.mark.usefixtures("freezer", "calendar", "notify")
@pytest.mark.parametrize(
    ("values", "field", "code", "placeholders"),
    [
        ({"recipients": []}, "recipients", "no_recipients", {}),
        (
            {"recipients": ["notify.alice", "notify.bob"], "fallback_recipients": ["notify.bob"]},
            "fallback_recipients",
            "fallback_overlap",
            {"service": "notify.bob"},
        ),
    ],
    ids=["no_recipients", "fallback_overlap"],
)
async def test_user_step_errors(
    hass: HomeAssistant, values: dict[str, Any], field: str, code: str, placeholders: dict[str, str]
) -> None:
    """Each error shows on its field with its placeholders, the form keeps what was chosen, and a fix goes through."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"calendar_entity": CALENDAR, **values})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {field: code}
    assert placeholders.items() <= result["description_placeholders"].items()
    assert _suggested(result)["recipients"] == values["recipients"]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"calendar_entity": CALENDAR, "recipients": ["notify.alice"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.usefixtures("freezer", "calendar")
@pytest.mark.parametrize(
    ("state", "result_type"),
    [(None, FlowResultType.ABORT), ("unavailable", FlowResultType.FORM)],
    ids=["no_notify_entity", "unavailable_notify_entity"],
)
async def test_user_step_needs_a_notify_entity(
    hass: HomeAssistant, state: str | None, result_type: FlowResultType
) -> None:
    """Without any notify entity the flow aborts before the form; an unavailable one is enough to show it."""
    if state:
        hass.states.async_set("notify.phone", state)

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})

    assert result["type"] is result_type
    if result_type is FlowResultType.ABORT:
        assert result["reason"] == "no_notify_entities"


@pytest.mark.usefixtures("freezer", "calendar", "notify")
@pytest.mark.parametrize(
    ("field", "name"),
    [("recipients", "alice"), ("fallback_recipients", "light.alice")],
    ids=["bare_name", "other_domain"],
)
async def test_user_step_refuses_a_value_that_is_not_a_notify_entity(
    hass: HomeAssistant, field: str, name: str
) -> None:
    """The selector raises ``InvalidData`` for a bare name or another domain (no free typing); no entry is created."""
    hass.states.async_set("light.alice", "on")
    form = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    values = {"calendar_entity": CALENDAR, "recipients": ["notify.alice"], field: [name]}

    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(form["flow_id"], values)

    assert not hass.config_entries.async_entries(DOMAIN)


async def test_user_step_aborts_for_a_calendar_that_has_a_notifier(hass: HomeAssistant, setup: Setup) -> None:
    """A second notifier for the same calendar is refused."""
    await setup()

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"calendar_entity": CALENDAR, "recipients": ["notify.bob"]}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


# --- the options flow: menu and pages -------------------------------------------------------------------------------


async def test_options_flow_starts_on_a_menu(hass: HomeAssistant, setup: Setup) -> None:
    """The options flow opens on a menu without field; it refuses an option it does not list."""
    await setup()

    menu = await _menu(hass)

    assert menu["menu_options"] == MENU_OPTIONS
    assert menu["data_schema"].schema.keys() == {"next_step_id"}
    with pytest.raises(InvalidData):
        await _pick(hass, menu, "user")


@pytest.mark.parametrize("page", PAGE_FIELDS)
async def test_options_every_page_of_the_menu_opens_its_form(hass: HomeAssistant, setup: Setup, page: str) -> None:
    """Each option of the menu opens the form of its step id, with the fields of that page."""
    await setup()

    form = await _open(hass, page)

    assert form["last_step"] is False
    assert _field_names(form) == PAGE_FIELDS[page]


async def test_options_pages_return_to_the_menu_and_only_save_writes(hass: HomeAssistant, setup: Setup) -> None:
    """Valid pages, in any order, give the menu back and write nothing; ``save`` writes them all and reloads."""
    entry = await setup()
    first = entry.runtime_data
    before = dict(entry.options)

    menu = await _menu(hass)
    for page in ("texts", "general", "hide", "all_day", "replace", "reminders"):
        menu = await _submit(hass, menu, page, PAGE_CHANGES[page][0])
        assert dict(entry.options) == before
    assert entry.runtime_data is first
    done = await _save(hass, menu)

    assert done["type"] is FlowResultType.CREATE_ENTRY
    for _values, stored in PAGE_CHANGES.values():
        assert stored.items() <= dict(entry.options).items()
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data is not first
    assert entry.runtime_data.config.group is True
    assert entry.runtime_data.config.titles.is_hidden("Sortir les poubelles")
    assert entry.runtime_data.config.titles.is_hidden("Golf du dimanche")
    assert entry.runtime_data.config.titles.display("Bastien - anniversaire") == "Bastien"


async def test_options_closing_the_dialog_before_save_changes_nothing(hass: HomeAssistant, setup: Setup) -> None:
    """Pages submitted, then the flow is abandoned: the entry keeps its options, is not reloaded, a new flow starts clean."""
    entry = await setup()
    first = entry.runtime_data
    before = dict(entry.options)
    menu = await _menu(hass)
    for page, (values, _stored) in PAGE_CHANGES.items():
        menu = await _submit(hass, menu, page, values)

    hass.config_entries.options.async_abort(menu["flow_id"])
    await hass.async_block_till_done(wait_background_tasks=True)

    assert dict(entry.options) == before
    assert entry.runtime_data is first
    assert not hass.config_entries.options.async_progress()
    assert _suggested(await _open(hass, "general"))["group"] is False


async def test_options_save_with_nothing_changed_creates_the_entry_without_reload(
    hass: HomeAssistant, setup: Setup
) -> None:
    """Once the options are in their stored form, ``save`` again ends the flow but writes and reloads nothing."""
    entry = await setup()
    await _finish(hass)
    stored = dict(entry.options)
    second = entry.runtime_data

    nothing = await _save(hass, await _menu(hass))
    reopened = await _submit(hass, await _menu(hass), "general", GENERAL)
    unchanged = await _save(hass, reopened)

    assert nothing["type"] is unchanged["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entry.options) == stored
    assert entry.runtime_data is second


@pytest.mark.parametrize("language", ["en", "fr"])
async def test_options_forms_show_the_defaults_of_the_language_and_store_nothing_untouched(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify, language: str
) -> None:
    """An entry without rules or texts shows the default ones in the language of Home Assistant; submitted, none is stored."""
    freezer.move_to(T_EARLY)
    hass.config.language = language
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"calendar_entity": CALENDAR},
        options={"recipients": ["notify.alice"]},
        unique_id=CALENDAR,
        entry_id=ENTRY_ID,
    )
    await setup_entry(hass, entry)
    texts = load_common(language)
    menu = await _menu(hass)

    shown = {}
    for page in ("general", "reminders", "all_day", "texts"):
        shown[page], menu = await _visit(hass, menu, page)
    done = await _save(hass, menu)

    assert shown["general"] == {
        "recipients": ["notify.alice"],
        "fallback_recipients": [],
        "expiry_minutes": "30min",
        "missed_enabled": True,
        "missed_expiry_minutes": "1d",
        "group": False,
    }
    assert shown["reminders"] == {
        "timed_mode": "notify",
        "timed_ignored_log": False,
        "start_reminder": True,
        "start_text": texts["default_reminder_start"],
        "reminders": timed_items(("-15min", texts["default_reminder_before"])),
    }
    assert shown["all_day"] == {
        "all_day_mode": "notify",
        "all_day_ignored_log": False,
        "all_day_time": "08:00:00",
        "same_day_reminder": True,
        "same_day_text": texts["default_all_day_start"],
        "all_day_reminders": all_day_items(("1d", texts["default_all_day_before"])),
    }
    assert shown["texts"] == {
        "title_text": "{calendar_name}",
        "ongoing_text": texts["default_ongoing"],
        "past_text": texts["default_past"],
        "missed_text": texts["default_missed"],
    }
    assert done["type"] is FlowResultType.CREATE_ENTRY
    for key in ("reminders", "all_day_reminders", "start_text", "same_day_text", "ongoing_text", "missed_text"):
        assert key not in entry.options


# --- the options flow: the errors of each page ----------------------------------------------------------------------

# page, what is typed over a valid submission, the errors expected (by field), the placeholders expected.
ERRORS = [
    ("general", {"recipients": []}, {"recipients": "no_recipients"}, {}),
    (
        "general",
        {"fallback_recipients": ["notify.alice"]},
        {"fallback_recipients": "fallback_overlap"},
        {"service": "notify.alice"},
    ),
    (
        "general",
        {"expiry_minutes": "5min"},
        {"expiry_minutes": "invalid_expiry"},
        {"min": "6min", "max": "7d"},
    ),
    ("general", {"missed_expiry_minutes": "30"}, {"missed_expiry_minutes": "invalid_duration"}, {}),
    (
        "reminders",
        {"reminders": timed_items(("garbage", "text"))},
        {"reminders": "invalid_line"},
        {"line": "garbage | text"},
    ),
    (
        "reminders",
        {"reminders": timed_items(("-99999", "x"))},
        {"reminders": "invalid_offset"},
        {"value": "-69d10h39"},
    ),
    (
        "reminders",
        {"reminders": timed_items(("5", "a"), ("5min", "b"))},
        {"reminders": "duplicate_offset"},
        {"value": "5min"},
    ),
    ("reminders", {"reminders": timed_items(("-15", "   "))}, {"reminders": "empty_text"}, {}),
    ("reminders", {"reminders": timed_items(("0", "start"))}, {"reminders": "start_in_list"}, {}),
    ("reminders", {"start_text": "{nope}"}, {"start_text": "unknown_marker"}, {"marker": "nope"}),
    ("reminders", {"start_text": "x" * 1001}, {"start_text": "text_too_long"}, {"max": "1000"}),
    ("reminders", {"start_text": "{"}, {"start_text": "invalid_template"}, {}),
    ("reminders", {"start_reminder": False}, {"start_reminder": "missed_requires_start_reminder"}, {}),
    (
        "reminders",
        {"reminders": [], "start_reminder": False},
        {"reminders": "no_reminders", "start_reminder": "missed_requires_start_reminder"},
        {},
    ),
    (
        "all_day",
        {"all_day_reminders": all_day_items(("99", "x"))},
        {"all_day_reminders": "invalid_days"},
        {"value": "99d"},
    ),
    (
        "all_day",
        {"all_day_reminders": all_day_items(("1", "a"), ("1d", "b"))},
        {"all_day_reminders": "duplicate_days"},
        {"value": "1d"},
    ),
    (
        "all_day",
        {"all_day_reminders": all_day_items(("2h", "x"))},
        {"all_day_reminders": "invalid_line"},
        {"line": "2h | x"},
    ),
    ("all_day", {"all_day_reminders": all_day_items(("0", "today"))}, {"all_day_reminders": "same_day_in_list"}, {}),
    ("all_day", {"same_day_reminder": False}, {"same_day_reminder": "missed_requires_day0_reminder"}, {}),
    ("texts", {"title_text": ""}, {"title_text": "empty_text"}, {}),
    # Only the missed text may name the services that missed the event.
    ("texts", {"ongoing_text": "{missed_by}"}, {"ongoing_text": "unknown_marker"}, {"marker": "missed_by"}),
    ("hide", {"hidden_pattern": "("}, {"hidden_pattern": "invalid_pattern"}, {}),
    ("hide", {"hidden_pattern": "x|"}, {"hidden_pattern": "pattern_matches_empty"}, {}),
    ("hide", {"hidden_words": ["a" * 201]}, {"hidden_words": "text_too_long"}, {"max": "200"}),
    ("replace", {"replacements": [{"search": "", "replace": "x"}]}, {"replacements": "empty_search"}, {}),
    (
        "replace",
        {"replacements": [{"search": "a", "replace": "b" * 201}]},
        {"replacements": "text_too_long"},
        {"max": "200"},
    ),
]
ERROR_IDS = [f"{page}-{'+'.join(errors.values())}-{i}" for i, (page, _typed, errors, _ph) in enumerate(ERRORS)]


@pytest.mark.parametrize(("page", "typed", "errors", "placeholders"), ERRORS, ids=ERROR_IDS)
async def test_options_page_errors_show_on_their_field(
    hass: HomeAssistant,
    setup: Setup,
    page: str,
    typed: dict[str, Any],
    errors: dict[str, str],
    placeholders: dict[str, str],
) -> None:
    """Each error code shows on its field with its placeholders, the form keeps what was typed, and a fix gives the menu."""
    await setup()
    form = await _pick(hass, await _menu(hass), page)

    result = await _step(hass, form, {**BASES[page], **typed})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == page
    assert result["errors"] == errors
    assert placeholders.items() <= result["description_placeholders"].items()
    for key, value in typed.items():
        assert _suggested(result)[key] == value
    assert (await _step(hass, result, BASES[page]))["type"] is FlowResultType.MENU


@pytest.mark.parametrize(
    ("page", "bad"),
    [
        ("reminders", {"reminders": "0 | text"}),
        ("reminders", {"reminders": [{"offset": "0"}]}),
        ("all_day", {"all_day_reminders": "1 | text"}),
        ("all_day", {"all_day_reminders": [{"days": "1"}]}),
        ("replace", {"replacements": [{"replace": "x"}]}),
    ],
    ids=["timed_text_form", "timed_no_text", "all_day_text_form", "all_day_no_text", "replace_no_search"],
)
async def test_options_selectors_refuse_a_malformed_list(
    hass: HomeAssistant, setup: Setup, page: str, bad: dict[str, Any]
) -> None:
    """The selector, not the parser, rejects the old text form and an item with a missing field; the form stays open."""
    await setup()
    form = await _pick(hass, await _menu(hass), page)

    with pytest.raises(InvalidData):
        await _step(hass, form, {**BASES[page], **bad})

    assert (await _step(hass, form, BASES[page]))["type"] is FlowResultType.MENU


@pytest.mark.parametrize("field", ["recipients", "fallback_recipients"])
async def test_options_general_refuses_what_is_not_a_notify_entity_and_keeps_the_stored_ones(
    hass: HomeAssistant, setup: Setup, field: str
) -> None:
    """A bare name or another domain raises ``InvalidData``; a stored entity without state is shown and accepted."""
    await setup({"recipients": ["notify.alice", "notify.ghost"], "fallback_recipients": ["notify.phantom"]})
    form = await _open(hass, "general")
    shown = _suggested(form)
    assert shown["recipients"] == ["notify.alice", "notify.ghost"]
    assert shown["fallback_recipients"] == ["notify.phantom"]

    with pytest.raises(InvalidData):
        await _step(hass, form, {**GENERAL, **shown, field: ["light.alice"]})

    assert (await _step(hass, form, {**GENERAL, **shown}))["type"] is FlowResultType.MENU


# --- the options flow: reminders pages -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("step", "field", "box", "text", "default", "stored", "expected", "start"),
    [
        (
            "reminders",
            "reminders",
            "start_reminder",
            "start_text",
            "default_reminder_start",
            [{"offset": 245, "text": "a"}, {"offset": -2160, "text": "b"}, {"offset": 0, "text": "c"}],
            timed_items(("-1d12h", "b"), ("4h05", "a")),
            "c",
        ),
        (
            "reminders",
            "reminders",
            "start_reminder",
            "start_text",
            "default_reminder_start",
            [{"offset": 90, "text": "b"}, {"offset": -1440, "text": "a"}],
            timed_items(("-1d", "a"), ("1h30", "b")),
            None,
        ),
        (
            "all_day",
            "all_day_reminders",
            "same_day_reminder",
            "same_day_text",
            "default_all_day_start",
            [{"days": 0, "text": "d"}, {"days": 2, "text": "e"}],
            all_day_items(("2d", "e")),
            "d",
        ),
        (
            "all_day",
            "all_day_reminders",
            "same_day_reminder",
            "same_day_text",
            "default_all_day_start",
            [{"days": 3, "text": "c"}],
            all_day_items(("3d", "c")),
            None,
        ),
    ],
    ids=["timed_with_0_rule", "timed_without_0_rule", "all_day_with_0_rule", "all_day_without_0_rule"],
)
async def test_options_reminders_form_is_prefilled_with_the_stored_rules(
    hass: HomeAssistant,
    setup: Setup,
    step: str,
    field: str,
    box: str,
    text: str,
    default: str,
    stored: list[dict[str, Any]],
    expected: list[dict[str, str]],
    start: str | None,
) -> None:
    """The list shows the stored numbers in compact notation and canonical order, without the 0 rule.

    The box is ticked with the stored text when a 0 rule is stored, unticked with the default text otherwise.
    """
    await setup({field: stored})

    shown = _suggested(await _open(hass, step))

    assert shown[field] == expected
    assert shown[box] is (start is not None)
    assert shown[text] == (load_common("en")[default] if start is None else start)


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
async def test_options_page_without_reminder_is_refused_unless_the_box_is_ticked(
    hass: HomeAssistant, setup: Setup, page: Page
) -> None:
    """An empty list, blank items or a field left out, with the box unticked, is ``no_reminders`` (the box stays unticked)."""
    await setup({"missed_enabled": False})
    form = await _pick(hass, await _menu(hass), page.step)
    blank = page.items(("", ""), (" ", " "))

    for value in ([], blank, ABSENT):
        values = {**page.base, page.box: False, page.field: value}
        result = await _step(hass, form, {k: v for k, v in values.items() if v is not ABSENT})
        assert result["errors"] == {page.field: "no_reminders"}
        assert _suggested(result)[page.box] is False

    ticked = await _step(hass, result, {**page.base, page.field: []})

    assert ticked["type"] is FlowResultType.MENU


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
async def test_options_a_box_left_out_of_the_submission_reads_as_unticked(
    hass: HomeAssistant, setup: Setup, page: Page
) -> None:
    """The frontend leaves out an unticked box: it is refused when notices are on and shown unticked, with its text."""
    await setup()
    form = await _pick(hass, await _menu(hass), page.step)
    assert _suggested(form)[page.box] is True
    submitted = {k: v for k, v in page.base.items() if k != page.box}

    result = await _step(hass, form, {**submitted, page.box_text: "typed {event_name}"})

    assert result["errors"] == {page.box: page.code}
    assert _suggested(result)[page.box] is False
    assert _suggested(result)[page.box_text] == "typed {event_name}"


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
async def test_options_a_reopened_start_box_shows_the_pending_state(
    hass: HomeAssistant, setup: Setup, page: Page
) -> None:
    """In the same flow the page shows the box and text it accepted; an unticked box shows the default text again."""
    await setup({"missed_enabled": False})
    menu = await _menu(hass)

    menu = await _submit(hass, menu, page.step, {**page.base, page.box_text: "new text"})
    shown, menu = await _visit(hass, menu, page.step)
    assert (shown[page.box], shown[page.box_text]) == (True, "new text")

    menu = await _submit(hass, menu, page.step, {**page.base, page.box: False, page.box_text: "lost"})
    shown, menu = await _visit(hass, menu, page.step)

    assert (shown[page.box], shown[page.box_text]) == (False, load_common("en")[page.default])


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        ("valid", "page"),
        ("garbage", "kept"),
        ("one_bad_item", "kept"),
        ("absent", "kept"),
    ],
)
async def test_options_ignored_kind_stores_a_valid_page_and_keeps_the_rules_otherwise(
    hass: HomeAssistant, setup: Setup, page: Page, typed: str, stored: str
) -> None:
    """With that kind ignored the list is not required: stored whole if it parses, else the stored rules stay."""
    await setup({page.field: page.kept})
    text = page.stored[0]["text"]
    fields = {
        "valid": page.items((page.valid, text)),
        "garbage": page.items(("garbage", "x")),
        "one_bad_item": page.items((page.valid, "ok"), ("garbage", "x")),
        "absent": ABSENT,
    }

    options = await _finish(hass, **{page.key: {page.mode: "ignore", page.box: False, page.field: fields[typed]}})

    assert options[page.mode] == "ignore"
    assert options[page.field] == (page.stored if stored == "page" else page.kept)


@pytest.mark.parametrize("kind", PAGES, ids=PAGE_IDS)
async def test_options_ignoring_a_kind_is_saved_with_its_log_flag(
    hass: HomeAssistant, setup: Setup, kind: Page
) -> None:
    """Ignoring one kind alone is allowed and reaches the running configuration; the other kind stays notified."""
    entry = await setup()
    log = kind.mode.replace("mode", "ignored_log")

    options = await _finish(hass, **{kind.key: {kind.mode: "ignore", log: True}})

    assert (options[kind.mode], options[log]) == ("ignore", True)
    assert getattr(entry.runtime_data.config, kind.mode) == "ignore"
    other = PAGES[1 - PAGES.index(kind)]
    assert options[other.mode] == "notify"


async def test_options_forms_show_the_stored_modes_flags_and_time_and_a_log_flag_left_out_is_stored_off(
    hass: HomeAssistant, setup: Setup
) -> None:
    """The kind pages start from the stored modes, flags and time; a flag left out of the form is stored off."""
    await setup(
        {
            "timed_mode": "ignore",
            "timed_ignored_log": True,
            "all_day_mode": "notify",
            "all_day_ignored_log": True,
            "all_day_time": "06:30:00",
        }
    )
    menu = await _menu(hass)
    timed, menu = await _visit(hass, menu, "reminders")
    all_day, menu = await _visit(hass, menu, "all_day")

    assert (timed["timed_mode"], timed["timed_ignored_log"]) == ("ignore", True)
    assert (all_day["all_day_mode"], all_day["all_day_ignored_log"], all_day["all_day_time"]) == (
        "notify",
        True,
        "06:30:00",
    )
    options = await _finish(
        hass, timed={"timed_mode": "notify", "timed_ignored_log": ABSENT}, all_day={"all_day_ignored_log": ABSENT}
    )

    assert options["timed_ignored_log"] is False
    assert options["all_day_ignored_log"] is False


async def test_options_an_unticked_start_box_is_accepted_for_an_ignored_kind_only(
    hass: HomeAssistant, setup: Setup
) -> None:
    """With notices on, an unticked start box is refused for notified timed events and accepted when they are ignored."""
    await setup()
    form = await _open(hass, "reminders")

    refused = await _step(hass, form, {**TIMED, "start_reminder": False})
    accepted = await _step(hass, form, {**TIMED, "timed_mode": "ignore", "start_reminder": False})

    assert refused["errors"] == {"start_reminder": "missed_requires_start_reminder"}
    assert accepted["type"] is FlowResultType.MENU


@pytest.mark.parametrize("stored", [True, False], ids=["stored", "in_flow"])
async def test_options_both_kinds_ignored_is_refused(hass: HomeAssistant, setup: Setup, stored: bool) -> None:
    """Ignoring timed events while all-day events are ignored (stored or earlier in the flow) is refused on the mode."""
    await setup({"all_day_mode": "ignore"} if stored else None)
    menu = await _menu(hass)
    if not stored:
        menu = await _submit(hass, menu, "all_day", {**ALL_DAY, "all_day_mode": "ignore"})

    refused = await _step(hass, await _pick(hass, menu, "reminders"), {**TIMED, "timed_mode": "ignore"})

    assert refused["step_id"] == "reminders"
    assert refused["errors"] == {"timed_mode": "nothing_to_notify"}
    assert _suggested(refused)["timed_mode"] == "ignore"
    assert (await _step(hass, refused, TIMED))["type"] is FlowResultType.MENU


# --- the options flow: what is stored --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "missed_typed", "minutes", "missed_minutes", "shown", "missed_shown"),
    [
        ("2h", "36h", 120, 2160, "2h", "1d12h"),
        (" 6 MIN ", "1j", 6, 1440, "6min", "1d"),
        ("1h30", "10080min", 90, 10080, "1h30", "7d"),
    ],
)
async def test_options_expiries_are_stored_as_integer_minutes_and_shown_compact(
    hass: HomeAssistant,
    setup: Setup,
    typed: str,
    missed_typed: str,
    minutes: int,
    missed_minutes: int,
    shown: str,
    missed_shown: str,
) -> None:
    """The text typed in the expiry boxes is stored as integer minutes, and the next form shows it in compact form."""
    entry = await setup()

    options = await _finish(hass, general={"expiry_minutes": typed, "missed_expiry_minutes": missed_typed})

    assert (options["expiry_minutes"], options["missed_expiry_minutes"]) == (minutes, missed_minutes)
    assert entry.runtime_data.config.expiry_minutes == minutes
    form = _suggested(await _open(hass, "general"))
    assert (form["expiry_minutes"], form["missed_expiry_minutes"]) == (shown, missed_shown)


@pytest.mark.parametrize(
    ("stored", "expected"),
    [(275, "4h35"), (True, "30min"), ("30min", "30min"), (None, "30min")],
    ids=["minutes", "bool", "text", "none"],
)
async def test_options_expiry_form_shows_the_default_for_an_unusable_stored_value(
    hass: HomeAssistant, setup: Setup, stored: Any, expected: str
) -> None:
    """Stored minutes come back as a compact text; anything else is shown as the default."""
    await setup({"expiry_minutes": stored})

    assert _suggested(await _open(hass, "general"))["expiry_minutes"] == expected


async def test_options_save_drops_the_keys_the_integration_no_longer_knows(hass: HomeAssistant, setup: Setup) -> None:
    """An option the integration does not know (such as the removed ``catch_up``) is gone after a save; no page shows it."""
    entry = await setup({"something_unknown": 5, "catch_up": "all"})
    menu = await _menu(hass)
    for page in ("general", "reminders", "all_day", "texts"):
        form = await _pick(hass, menu, page)
        assert "catch_up" not in _field_names(form)
        menu = await _step(hass, form, _suggested(form))

    result = await _save(hass, menu)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert {"something_unknown", "catch_up"}.isdisjoint(entry.options)
    assert entry.runtime_data.config.expiry_minutes == 30


async def test_options_defaults_are_not_stored_and_edits_are(hass: HomeAssistant, setup: Setup) -> None:
    """Texts and rule lists left at the default are dropped (they follow the language); an edit is stored."""
    entry = await setup()
    texts = load_common("en")

    options = await _finish(
        hass,
        timed={
            "reminders": timed_items(("-15min", texts["default_reminder_before"])),
            "start_text": texts["default_reminder_start"],
        },
        all_day={
            "all_day_reminders": all_day_items(("1d", texts["default_all_day_before"])),
            "same_day_text": texts["default_all_day_start"],
        },
        texts={
            "ongoing_text": texts["default_ongoing"],
            "past_text": texts["default_past"],
            "missed_text": "my own missed text for {event_name}",
        },
    )

    for key in ("reminders", "all_day_reminders", "ongoing_text", "past_text", "start_reminder", "start_text"):
        assert key not in options
    assert options["missed_text"] == "my own missed text for {event_name}"
    assert entry.runtime_data.config.reminders[0].text == texts["default_reminder_before"]


@pytest.mark.parametrize(
    ("timed", "all_day", "expected_timed", "expected_all_day"),
    [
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
        (
            timed_items(("+30", "later"), ("-60", "much sooner")),
            ALL_DAY["all_day_reminders"],
            [{"offset": -60, "text": "much sooner"}, {"offset": 0, "text": "now"}, {"offset": 30, "text": "later"}],
            [{"days": 1, "text": "tomorrow {event_name}"}, {"days": 0, "text": "today"}],
        ),
    ],
    ids=["notations", "edited_list"],
)
async def test_options_reminders_are_stored_whole_as_integers_in_canonical_form(
    hass: HomeAssistant,
    setup: Setup,
    timed: list[dict[str, str]],
    all_day: list[dict[str, str]],
    expected_timed: list[dict[str, Any]],
    expected_all_day: list[dict[str, Any]],
) -> None:
    """Whatever the notation typed, the lists are stored whole as minutes and days, in canonical order, boxes as 0 entries."""
    await setup()

    options = await _finish(
        hass,
        timed={"reminders": timed, "start_text": "now"},
        all_day={"all_day_reminders": all_day, "same_day_text": "today"},
    )

    assert options["reminders"] == expected_timed
    assert options["all_day_reminders"] == expected_all_day


async def test_options_start_boxes_are_folded_into_the_rules_and_never_stored_by_name(
    hass: HomeAssistant, setup: Setup
) -> None:
    """Unticked boxes drop their 0 rule (notices off); ticked ones store it with the stripped text; no form key stays."""
    await setup()

    unticked = await _finish(
        hass,
        general={"missed_enabled": False},
        timed={"start_reminder": False, "start_text": "ignored"},
        all_day={"same_day_reminder": False, "same_day_text": "ignored"},
    )
    ticked = await _finish(
        hass,
        general={"missed_enabled": False},
        timed={"start_text": "  go {event_name}  "},
        all_day={"same_day_text": "\n today {event_name} "},
    )

    assert unticked["reminders"] == [{"offset": -15, "text": "before {event_name}"}]
    assert unticked["all_day_reminders"] == [{"days": 1, "text": "tomorrow {event_name}"}]
    assert ticked["reminders"][-1] == {"offset": 0, "text": "go {event_name}"}
    assert ticked["all_day_reminders"][-1] == {"days": 0, "text": "today {event_name}"}
    for options in (unticked, ticked):
        assert {"start_reminder", "start_text", "same_day_reminder", "same_day_text"}.isdisjoint(options)


async def test_options_rules_stored_out_of_bounds_work_but_cannot_be_saved_again(
    hass: HomeAssistant, setup: Setup
) -> None:
    """An entry saved with former limits still starts and fills the forms; saving them unchanged is refused."""
    entry = await setup(
        {
            "reminders": [{"offset": -20160, "text": "far"}, {"offset": 0, "text": "now"}],
            "all_day_reminders": [{"days": 28, "text": "far"}, {"days": 0, "text": "today"}],
        }
    )
    assert entry.state is ConfigEntryState.LOADED
    menu = await _menu(hass)

    timed = await _pick(hass, menu, "reminders")
    assert _suggested(timed)["reminders"] == timed_items(("-14d", "far"))
    refused = await _step(hass, timed, {**TIMED, **_suggested(timed)})
    menu = await _step(hass, refused, TIMED)
    all_day = await _pick(hass, menu, "all_day")
    assert _suggested(all_day)["all_day_reminders"] == all_day_items(("28d", "far"))
    refused_all_day = await _step(hass, all_day, {**ALL_DAY, **_suggested(all_day)})

    assert refused["errors"] == {"reminders": "invalid_offset"}
    assert refused_all_day["errors"] == {"all_day_reminders": "invalid_days"}


@pytest.mark.parametrize(("typed", "stored"), [("08:30", "08:30:00"), ("21:05:09", "21:05:09")])
async def test_options_all_day_time_is_normalised(hass: HomeAssistant, setup: Setup, typed: str, stored: str) -> None:
    """The time of the all-day reminders is stored as ``HH:MM:SS``."""
    await setup()

    options = await _finish(hass, all_day={"all_day_time": typed})

    assert options["all_day_time"] == stored


async def test_options_clearing_the_fallback_recipients(hass: HomeAssistant, setup: Setup) -> None:
    """The fallback field shows what is stored; submitted empty it clears the list."""
    entry = await setup({"fallback_recipients": ["notify.backup"]})
    assert _suggested(await _open(hass, "general"))["fallback_recipients"] == ["notify.backup"]

    options = await _finish(hass, general={"fallback_recipients": []})

    assert options["fallback_recipients"] == []
    assert entry.runtime_data.config.fallback_recipients == ()


@pytest.mark.parametrize("enabled", [False, True], ids=["notices_off", "notices_on"])
async def test_options_missed_notices_off_drops_the_queued_ones_and_on_keeps_them(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    enabled: bool,
) -> None:
    """The notices queued and not sent are dropped at the reload when the notices are switched off, kept otherwise."""
    freezer.move_to(T_EARLY)
    notify.failing["notify.alice"] = "offline"
    state = NotifierState.empty()
    notice = MissedNotice(
        event_key(CALENDAR, EVENT),
        "o0",
        "notify.alice",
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

    options = await _finish(hass, general={"missed_enabled": enabled})

    assert options["missed_enabled"] is enabled
    assert list(entry.runtime_data.state.missed) == ([notice.key] if enabled else [])


async def test_options_reload_keeps_the_queue(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """Saving the options reloads the entry; the steps waiting to be retried are still there, with their attempts."""
    notify.failing["notify.alice"] = "offline"
    entry, first = await setup_notifier(hass, freezer, T_BEFORE)
    (key,) = first.state.pending

    await _finish(hass, general={"group": True})

    second = entry.runtime_data
    assert second is not first
    assert list(second.state.pending) == [key]
    assert second.state.pending[key].attempts == 2
    assert second.config.group is True
    assert storage_key(ENTRY_ID) in hass_storage
    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 07:51:00+00:00")
    assert [message.message for message in notify.to("notify.alice")] == ["before Meeting"]


# --- the options flow: values kept in the flow and rules across pages ------------------------------------------------


async def test_options_a_reopened_page_shows_what_it_accepted_earlier_in_the_flow(
    hass: HomeAssistant, setup: Setup
) -> None:
    """The pending values, not the stored ones, are shown: expiries, lists in compact form, texts, hidden words, replacements."""
    entry = await setup()
    menu = await _menu(hass)
    pages = {
        "general": {
            **GENERAL,
            "recipients": ["notify.alice", "notify.ghost"],
            "expiry_minutes": "2h",
            "missed_expiry_minutes": "1h30",
        },
        "reminders": {**TIMED, "reminders": timed_items(("-1d12h", "early"), ("4h5", "late")), "start_text": "now"},
        "all_day": {**ALL_DAY, "all_day_time": "06:45", "all_day_reminders": all_day_items(("2j", "in two days"))},
        "hide": HIDE,
        "replace": REPLACE,
        "texts": {**TEXTS, "title_text": "Title {calendar_name}"},
    }
    for page, values in pages.items():
        menu = await _submit(hass, menu, page, values)

    shown = {}
    for page in pages:
        shown[page], menu = await _visit(hass, menu, page)

    assert shown["general"]["recipients"] == ["notify.alice", "notify.ghost"]
    assert (shown["general"]["expiry_minutes"], shown["general"]["missed_expiry_minutes"]) == ("2h", "1h30")
    assert shown["reminders"]["reminders"] == timed_items(("-1d12h", "early"), ("4h05", "late"))
    assert shown["reminders"]["start_text"] == "now"
    assert shown["all_day"]["all_day_time"] == "06:45:00"
    assert shown["all_day"]["all_day_reminders"] == all_day_items(("2d", "in two days"))
    assert shown["texts"]["title_text"] == "Title {calendar_name}"
    assert shown["hide"] == HIDE
    assert shown["replace"] == REPLACE
    assert dict(entry.options)["reminders"] == BASE_OPTIONS["reminders"]


async def test_options_a_page_that_is_refused_does_not_change_what_the_next_visit_shows(
    hass: HomeAssistant, setup: Setup
) -> None:
    """A refused submission is not kept: reopening the page shows the last accepted values."""
    await setup({"hidden_words": ["kept"]})
    menu = await _submit(hass, await _menu(hass), "general", {**GENERAL, "expiry_minutes": "2h"})

    refused = await _step(hass, await _pick(hass, menu, "general"), {**GENERAL, "expiry_minutes": "99"})
    assert refused["errors"] == {"expiry_minutes": "invalid_duration"}
    menu = await _step(hass, refused, {**GENERAL, "expiry_minutes": "3h"})
    shown, menu = await _visit(hass, menu, "general")
    assert shown["expiry_minutes"] == "3h"

    refused = await _step(hass, await _pick(hass, menu, "hide"), {"hidden_pattern": "("})
    menu = await _step(hass, refused, {"hidden_words": ["kept"]})

    assert _suggested(await _pick(hass, menu, "hide"))["hidden_words"] == ["kept"]


@pytest.mark.parametrize("page", PAGES, ids=PAGE_IDS)
async def test_options_missed_on_needs_the_start_reminder_on_each_notified_kind(
    hass: HomeAssistant, setup: Setup, page: Page
) -> None:
    """Notices off and no 0 entry stored: turning them on is refused until that page has its box ticked."""
    entry = await setup({"missed_enabled": False, page.field: page.missing})
    menu = await _menu(hass)

    refused = await _step(hass, await _pick(hass, menu, "general"), GENERAL)

    assert refused["step_id"] == "general"
    assert refused["errors"] == {"missed_enabled": "missed_requires_zero_reminders"}
    assert _suggested(refused)["missed_enabled"] is True
    menu = await _step(hass, refused, {**GENERAL, "missed_enabled": False})
    menu = await _submit(hass, menu, page.step, {**page.base, page.box_text: "go"})
    menu = await _submit(hass, menu, "general", GENERAL)
    done = await _save(hass, menu)

    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["missed_enabled"] is True
    assert {page.item_key: 0, "text": "go"} in entry.options[page.field]


# What ``save`` shows again when the options were already invalid: the stored options, then the pages reopened one after
# the other with their error, and what fixes each.
SAVE_REOPENS = [
    (
        {"reminders": [{"offset": -15, "text": "soon"}]},
        [("reminders", {"start_reminder": "missed_requires_start_reminder"}, TIMED)],
    ),
    (
        {"all_day_reminders": [{"days": 1, "text": "tomorrow"}]},
        [("all_day", {"same_day_reminder": "missed_requires_day0_reminder"}, ALL_DAY)],
    ),
    (
        {"timed_mode": "ignore", "all_day_mode": "ignore"},
        [("all_day", {"all_day_mode": "nothing_to_notify"}, ALL_DAY)],
    ),
    (
        {"reminders": [{"offset": -15, "text": "soon"}], "all_day_reminders": [{"days": 1, "text": "tomorrow"}]},
        [
            ("reminders", {"start_reminder": "missed_requires_start_reminder"}, TIMED),
            ("all_day", {"same_day_reminder": "missed_requires_day0_reminder"}, ALL_DAY),
        ],
    ),
]


@pytest.mark.parametrize(
    ("stored", "reopened"),
    SAVE_REOPENS,
    ids=["timed_start", "all_day_start", "both_ignored", "both_starts_one_at_a_time"],
)
async def test_options_save_reopens_the_offending_page_instead_of_saving_invalid_options(
    hass: HomeAssistant,
    setup: Setup,
    stored: dict[str, Any],
    reopened: list[tuple[str, dict[str, str], dict[str, Any]]],
) -> None:
    """Already invalid options: ``save`` shows the offending page with its error until each is fixed, then saves."""
    entry = await setup(stored)
    menu = await _menu(hass)

    for step, errors, fix in reopened:
        page = await _pick(hass, menu, "save")
        assert page["type"] is FlowResultType.FORM
        assert page["step_id"] == step
        assert page["errors"] == errors
        assert "markers" in page["description_placeholders"]
        assert dict(entry.options).items() >= stored.items()
        menu = await _step(hass, page, fix)

    done = await _save(hass, menu)

    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert entry.state is ConfigEntryState.LOADED


# --- the "Test a reminder" page ---------------------------------------------------------------------------------------

BOTH = {"recipients": ["notify.alice", "notify.bob"], "fallback_recipients": ["notify.backup"]}


def _choices(result: Any) -> list[tuple[str, str]]:
    """Return the ``(value, label)`` pairs of the dropdown of the test form."""
    options = _serialised(result)["reminder"]["selector"]["select"]["options"]
    return [(option["value"], option["label"]) for option in options]


async def _run_test(hass: HomeAssistant, form: Any, value: str) -> Any:
    """Submit the test form with a choice."""
    return await _step(hass, form, {"reminder": value})


def _label(language: str, key: str, duration: str = "") -> str:
    """Return a word of the test page as written in a translation file."""
    return load_common(language)[key].replace("{duration}", duration)


@pytest.mark.parametrize("language", ["en", "fr"])
async def test_options_test_form_is_a_dropdown_of_the_reminders_in_the_language_then_back(
    hass: HomeAssistant, setup: Setup, language: str
) -> None:
    """The reminders are listed in order, then "missed" and "back", labelled in the language of Home Assistant."""
    await setup()
    hass.config.language = language

    form = await _open(hass, "test")

    assert _choices(form) == [
        ("o-15", _label(language, "test_label_timed_before", "15min")),
        ("o0", _label(language, "test_label_timed_start")),
        ("d1", _label(language, "test_label_all_day_before", "1d")),
        ("d0", _label(language, "test_label_all_day_same_day")),
        ("missed", _label(language, "test_label_missed")),
        ("back", _label(language, "test_label_back")),
    ]
    assert _serialised(form)["reminder"]["required"] is True


async def test_options_test_form_labels_after_and_long_durations(hass: HomeAssistant, setup: Setup) -> None:
    """A reminder after the start and a long one are labelled with the compact duration of the lists."""
    rules = [{"offset": -1560, "text": "a"}, {"offset": 0, "text": "b"}, {"offset": 245, "text": "c"}]
    await setup({"reminders": rules, "all_day_reminders": [{"days": 2, "text": "d"}]})

    form = await _open(hass, "test")

    assert _choices(form)[:4] == [
        ("o-1560", _label("en", "test_label_timed_before", "1d2h")),
        ("o0", _label("en", "test_label_timed_start")),
        ("o245", _label("en", "test_label_timed_after", "4h05")),
        ("d2", _label("en", "test_label_all_day_before", "2d")),
    ]


async def test_options_test_back_returns_to_the_menu_and_a_value_not_offered_is_refused(
    hass: HomeAssistant, setup: Setup, notify: FakeNotify
) -> None:
    """The back choice gives the main menu; a value that is not offered never reaches the step; nothing is sent."""
    await setup(BOTH)
    form = await _open(hass, "test")

    with pytest.raises(InvalidData):
        await _run_test(hass, form, "o-99")
    menu = await _run_test(hass, form, "back")

    assert menu["type"] is FlowResultType.MENU
    assert menu["step_id"] == "init"
    assert menu["menu_options"] == MENU_OPTIONS
    assert not notify.messages


async def test_options_test_back_is_the_only_choice_when_nothing_can_be_tested(
    hass: HomeAssistant, setup: Setup
) -> None:
    """With both kinds ignored in the entry, the dropdown has only "back", which is suggested."""
    await setup({"timed_mode": "ignore", "all_day_mode": "ignore", "missed_enabled": False})

    form = await _open(hass, "test")

    assert [value for value, _text in _choices(form)] == ["back"]
    assert _suggested(form) == {"reminder": "back"}


async def test_options_test_a_reminder_goes_to_the_recipients_only_and_shows_the_result(
    hass: HomeAssistant, setup: Setup, notify: FakeNotify
) -> None:
    """A reminder is rendered with the fictitious event and sent once to each recipient, never to a fallback."""
    await setup(BOTH)

    result = await _run_test(hass, await _open(hass, "test"), "o-15")

    assert [(m.entity_id, m.title, m.message) for m in notify.messages] == [
        ("notify.alice", "Family", "before Test event"),
        ("notify.bob", "Family", "before Test event"),
    ]
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "test_result"
    assert result["menu_options"] == ["test", "init"]
    assert result["description_placeholders"] == {
        "reminder": _label("en", "test_label_timed_before", "15min"),
        "results": "- `notify.alice`: ok\n- `notify.bob`: ok",
    }


async def test_options_test_the_fictitious_event_is_due_now(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, setup: Setup, notify: FakeNotify
) -> None:
    """The text is rendered with the markers of an event placed so that the reminder is due at this very minute."""
    text = "{status} {minutes_until} {minutes_ago} {event_start}"
    await setup({"reminders": [{"offset": -15, "text": text}, {"offset": 0, "text": text}]})
    freezer.move_to("2027-03-10 07:30:42+00:00")

    await _run_test(hass, await _open(hass, "test"), "o-15")

    assert [m.message for m in notify.messages] == ["future 15 0 2027-03-10 08:45"]


async def test_options_test_a_failing_and_a_missing_entity_show_their_error(
    hass: HomeAssistant, setup: Setup, notify: FakeNotify
) -> None:
    """One line per entity, in order: ``ok`` or the error; one failure does not stop the others."""
    notify.failing["notify.bob"] = "boom"
    await setup({"recipients": ["notify.alice", "notify.bob", "notify.gone", "notify.carol"]})

    result = await _run_test(hass, await _open(hass, "test"), "o0")

    assert result["description_placeholders"]["results"].splitlines() == [
        "- `notify.alice`: ok",
        "- `notify.bob`: HomeAssistantError: boom",
        "- `notify.gone`: Notify entity notify.gone not found",
        "- `notify.carol`: ok",
    ]
    assert [m.entity_id for m in notify.messages] == ["notify.alice", "notify.carol"]


async def test_options_test_the_missed_notice_reaches_recipients_and_fallbacks_with_missed_by(
    hass: HomeAssistant, setup: Setup, notify: FakeNotify
) -> None:
    """Each recipient gets its own notice, each fallback one naming every recipient."""
    await setup(BOTH)

    result = await _run_test(hass, await _open(hass, "test"), "missed")

    assert [(m.entity_id, m.title, m.message) for m in notify.messages] == [
        ("notify.alice", "Family", "missed Test event by Alice"),
        ("notify.bob", "Family", "missed Test event by Bob"),
        ("notify.backup", "Family", "missed Test event by Alice, Bob"),
    ]
    assert result["description_placeholders"]["reminder"] == _label("en", "test_label_missed")


async def test_options_test_without_recipients_is_an_error_but_the_missed_notice_reaches_the_fallbacks(
    hass: HomeAssistant, setup: Setup, notify: FakeNotify
) -> None:
    """Nobody at all: ``no_recipients`` on the form and nothing sent; a fallback alone gets the missed notice."""
    await setup({"recipients": [], "fallback_recipients": ["notify.backup"]})
    form = await _open(hass, "test")

    refused = await _run_test(hass, form, "o-15")

    assert refused["step_id"] == "test"
    assert refused["errors"] == {"base": "no_recipients"}
    assert not notify.messages
    result = await _run_test(hass, form, "missed")
    assert result["step_id"] == "test_result"
    assert [(m.entity_id, m.message) for m in notify.messages] == [("notify.backup", "missed Test event by ")]


async def test_options_test_result_menu_leads_to_another_test_or_back_to_the_menu(
    hass: HomeAssistant, setup: Setup, notify: FakeNotify
) -> None:
    """Test another shows the form with the reminder just tested; once it is not offered, the first one."""
    await setup()
    form = await _open(hass, "test")
    assert _suggested(form) == {"reminder": "o-15"}
    result = await _run_test(hass, form, "d1")

    again = await _pick(hass, result, "test")

    assert (again["step_id"], _suggested(again)) == ("test", {"reminder": "d1"})
    second = await _run_test(hass, again, "missed")
    assert second["description_placeholders"]["reminder"] == _label("en", "test_label_missed")
    menu = await _pick(hass, second, "init")
    assert menu["menu_options"] == MENU_OPTIONS
    assert len(notify.messages) == 2
    # The reminder tested last stops being offered (notices off on the general page): the first one is suggested.
    menu = await _submit(hass, menu, "general", {**GENERAL, "missed_enabled": False})
    form = await _pick(hass, menu, "test")
    assert "missed" not in [value for value, _text in _choices(form)]
    assert _suggested(form) == {"reminder": "o-15"}


async def test_options_test_uses_the_values_of_the_flow_even_when_not_saved(
    hass: HomeAssistant, setup: Setup, notify: FakeNotify
) -> None:
    """An edited text, edited recipients, pending replacements and an ignored kind are used; hidden words do not block."""
    entry = await setup({"reminders": [{"offset": -15, "text": "{event_name}"}, {"offset": 0, "text": "x"}]})
    before = dict(entry.options)
    menu = await _menu(hass)
    menu = await _submit(hass, menu, "reminders", {**TIMED, "reminders": timed_items(("-15", "NEW {event_name}"))})
    menu = await _submit(hass, menu, "general", {**GENERAL, "recipients": ["notify.carol"]})
    menu = await _submit(hass, menu, "replace", {"replacements": [{"search": "Test", "replace": "Try"}]})
    menu = await _submit(hass, menu, "hide", {"hidden_words": ["test"]})

    result = await _run_test(hass, await _pick(hass, menu, "test"), "o-15")

    assert [(m.entity_id, m.message) for m in notify.messages] == [("notify.carol", "NEW Try event")]
    assert result["description_placeholders"]["results"] == "- `notify.carol`: ok"
    assert dict(entry.options) == before
    menu = await _pick(hass, result, "init")
    menu = await _submit(hass, menu, "reminders", {**TIMED, "timed_mode": "ignore"})
    menu = await _submit(hass, menu, "general", {**GENERAL, "missed_enabled": False})
    assert [value for value, _text in _choices(await _pick(hass, menu, "test"))] == ["d1", "d0", "back"]


async def test_options_test_leaves_nothing_behind_and_a_later_save_changes_nothing(
    hass: HomeAssistant, hass_storage: dict[str, Any], calendar: FakeCalendar, setup: Setup, notify: FakeNotify
) -> None:
    """No queue, ledger, stored file or bus event is touched; saving afterwards writes and reloads nothing."""
    entry = await setup()
    await _finish(hass)  # the options in their stored form
    coordinator = entry.runtime_data
    sent, failed, expired = (record_events(hass, event) for event in (EVENT_SENT, EVENT_FAILED, EVENT_EXPIRED))
    state, stored, options = coordinator.state.to_dict(), repr(hass_storage), dict(entry.options)
    reads = calendar.calls

    menu = await _menu(hass)
    for value in ("o-15", "missed", "d0"):
        menu = await _pick(hass, await _run_test(hass, await _pick(hass, menu, "test"), value), "init")
    done = await _save(hass, menu)

    assert [m.message for m in notify.messages] == [
        "before Test event",
        "missed Test event by Alice",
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

    result = await _run_test(hass, await _open(hass, "test"), "o0")

    assert result["step_id"] == "test_result"
    assert [(m.entity_id, m.message) for m in notify.messages] == [("notify.alice", "start Test event")]


# --- the hide and replace pages ---------------------------------------------------------------------------------------


async def test_options_hide_and_replace_forms_are_prefilled_with_the_stored_values_as_typed(
    hass: HomeAssistant, setup: Setup
) -> None:
    """Words and pattern come back as written without blank words or duplicates; replacements in order, junk dropped."""
    await setup(
        {
            "hidden_words": ["Poubelle", " ", "poubelle", "Évènement"],
            "hidden_pattern": " ^Golf$ ",
            "replacements": [
                {"search": "b", "replace": "c"},
                "junk",
                {"search": " - a", "replace": ""},
                {"search": "a"},
            ],
        }
    )

    hide = _suggested(await _open(hass, "hide"))
    replace = _suggested(await _open(hass, "replace"))

    assert hide == {"hidden_words": ["Poubelle", "Évènement"], "hidden_pattern": " ^Golf$ "}
    assert replace["replacements"] == [
        {"search": "b", "replace": "c"},
        {"search": " - a", "replace": ""},
        {"search": "a", "replace": ""},
    ]


async def test_options_hide_and_replace_emptied_pages_clear_the_lists(hass: HomeAssistant, setup: Setup) -> None:
    """A replace row with nothing in it is dropped; fields the frontend leaves out read as empty and clear the lists."""
    entry = await setup(
        {"hidden_words": ["a"], "hidden_pattern": "b", "replacements": [{"search": "a", "replace": "b"}]}
    )
    rows = [{"search": "x", "replace": "y"}, {"search": "", "replace": ""}]

    await _save(hass, await _submit(hass, await _menu(hass), "replace", {"replacements": rows}))
    assert entry.options["replacements"] == [{"search": "x", "replace": "y"}]

    menu = await _submit(hass, await _menu(hass), "hide", {})
    await _save(hass, await _submit(hass, menu, "replace", {}))

    assert entry.options["hidden_words"] == []
    assert entry.options["hidden_pattern"] == ""
    assert entry.options["replacements"] == []
