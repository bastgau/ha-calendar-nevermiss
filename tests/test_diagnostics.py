"""Tests of the diagnostics report: counters and configuration, with the personal data left out."""

# pylint: disable=too-many-arguments,too-many-positional-arguments

from datetime import UTC, datetime
import json
from typing import Any

from custom_components.calendar_nevermiss.diagnostics import async_get_config_entry_diagnostics
from custom_components.calendar_nevermiss.models import ErrorInfo
from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant.components.diagnostics import REDACTED
from homeassistant.core import HomeAssistant

from .ha_helpers import T_BEFORE, FakeCalendar, FakeNotify, setup_notifier
from .helpers import CALENDAR

OPTIONS: dict[str, Any] = {"recipients": ["notify.alice", "notify.bob"], "fallback_recipients": ["notify.backup"]}


async def test_report_holds_the_configuration_with_the_recipients_redacted(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The entry data and options are there; the recipients and the fallback recipients are not."""
    entry, _ = await setup_notifier(hass, freezer, T_BEFORE, OPTIONS)

    report = await async_get_config_entry_diagnostics(hass, entry)

    assert report["entry"]["data"] == {"calendar_entity": CALENDAR}
    options = report["entry"]["options"]
    assert options["recipients"] == REDACTED
    assert options["fallback_recipients"] == REDACTED
    assert options["reminders"] == entry.options["reminders"]
    assert options["title_text"] == "{calendar_name}"
    # The entry itself is left as it was.
    assert entry.options["recipients"] == ["notify.alice", "notify.bob"]
    dump = json.dumps(report)
    for name in ("notify.alice", "notify.bob", "notify.backup"):
        assert f'"{name}"' not in dump


async def test_report_holds_the_counters_and_the_dates_as_iso_strings(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The counts of the queue, the ledger and the read status are given, and the dates are strings."""
    entry, _ = await setup_notifier(hass, freezer, T_BEFORE, OPTIONS)

    report = await async_get_config_entry_diagnostics(hass, entry)

    assert report["state"] == {
        "pending_count": 0,
        "missed_count": 0,
        "ledger_count": 2,
        "last_scan_at": "2027-03-10T07:50:00+00:00",
        "last_pass_at": "2027-03-10T07:50:00+00:00",
        "last_read_ok": True,
        "last_error": None,
    }


async def test_report_counts_a_queued_step(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A step that keeps failing is counted as pending, and the read status follows the calendar."""
    notify.failing["notify.alice"] = "offline"
    calendar.error = "calendar is gone"
    entry, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
    calendar.error = None
    freezer.move_to("2027-03-10 07:51:00+00:00")
    await coordinator.async_refresh()
    calendar.error = "calendar is gone"
    await coordinator.async_refresh()

    report = await async_get_config_entry_diagnostics(hass, entry)

    assert report["state"]["pending_count"] == 1
    assert report["state"]["last_read_ok"] is False
    assert report["state"]["last_scan_at"] == "2027-03-10T07:51:00+00:00"


async def test_report_without_a_pass_has_no_dates(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A state that never scanned has no dates to give: they are null, not made up."""
    entry, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
    coordinator.state.last_scan_at = None
    coordinator.state.last_pass_at = None

    report = await async_get_config_entry_diagnostics(hass, entry)

    assert report["state"]["last_scan_at"] is None
    assert report["state"]["last_pass_at"] is None


async def test_report_has_no_event_title(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Whatever is queued, sent or failed, the title of the event ("Meeting") appears nowhere in the report."""
    notify.failing["notify.alice"] = "offline"
    entry, _ = await setup_notifier(hass, freezer, T_BEFORE)
    assert entry.runtime_data.state.last_error is not None
    assert entry.runtime_data.state.last_error.event_name == "Meeting"

    report = await async_get_config_entry_diagnostics(hass, entry)

    assert "Meeting" not in json.dumps(report)


async def test_last_error_hides_the_recipient_and_the_event(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The last error keeps when, which step and which event key; the recipient is masked in its message."""
    notify.failing["notify.alice"] = "notify.alice is unreachable"
    entry, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
    error = coordinator.state.last_error
    assert error is not None

    report = await async_get_config_entry_diagnostics(hass, entry)

    assert report["state"]["last_error"] == {
        "at": "2027-03-10T07:50:00+00:00",
        "step_id": "o-15",
        "event_key": error.event_key,
        "message": f"HomeAssistantError: {REDACTED} is unreachable",
    }
    assert "notify.alice" not in json.dumps(report)


@pytest.mark.parametrize(
    ("recipient", "message", "expected"),
    [
        ("notify.alice", "Notify entity notify.alice not found", f"Notify entity {REDACTED} not found"),
        ("notify.alice", "notify.alice and notify.alice again", f"{REDACTED} and {REDACTED} again"),
        ("notify.alice", "something else", "something else"),
        # No recipient to look for: the message is left as it is.
        ("", "Notify entity  not found", "Notify entity  not found"),
    ],
)
async def test_recipient_is_masked_wherever_the_message_names_it(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    recipient: str,
    message: str,
    expected: str,
) -> None:
    """Every occurrence of the recipient in the message is masked; an empty recipient masks nothing."""
    entry, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
    at = datetime(2027, 3, 10, 7, 50, tzinfo=UTC)
    coordinator.state.last_error = ErrorInfo(at, recipient, "o-15", "key", "Meeting", message)

    report = await async_get_config_entry_diagnostics(hass, entry)

    assert report["state"]["last_error"]["message"] == expected
    assert set(report["state"]["last_error"]) == {"at", "step_id", "event_key", "message"}


async def test_report_redacts_the_hide_and_replace_options(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The words, the pattern and the replacements are written from event titles: they are not in the report."""
    options = {
        **OPTIONS,
        "hidden_words": ["secretword"],
        "hidden_pattern": "^secretpattern",
        "replacements": [{"search": "secretsearch", "replace": "secretreplace"}],
    }
    entry, _ = await setup_notifier(hass, freezer, T_BEFORE, options)

    report = await async_get_config_entry_diagnostics(hass, entry)

    for key in ("hidden_words", "hidden_pattern", "replacements"):
        assert report["entry"]["options"][key] == REDACTED
    assert "secret" not in json.dumps(report)
    assert entry.options["hidden_words"] == ["secretword"]
