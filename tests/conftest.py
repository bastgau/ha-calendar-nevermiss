"""Shared fixtures for the Calendar NeverMiss tests."""

# Imported before any Home Assistant fixture starts, so that Home Assistant finds the
# integration under the repository's custom_components/. pytest-homeassistant enables
# custom integrations by default: no fixture is needed for that.
from collections.abc import Generator
from unittest.mock import patch

import custom_components  # noqa: F401  # pylint: disable=unused-import
import pytest

from homeassistant.core import HomeAssistant

from .ha_helpers import CALENDAR_NAME, NOTIFY_NAMES, FakeCalendar, FakeNotify
from .helpers import CALENDAR


@pytest.fixture
async def calendar(hass: HomeAssistant) -> Generator[FakeCalendar]:
    """Replace the calendar reader of the coordinator with a fake calendar holding one event.

    The time zone of the instance is Europe/Paris, and the calendar entity exists with a friendly name.
    """
    await hass.config.async_set_time_zone("Europe/Paris")
    hass.states.async_set(CALENDAR, "off", {"friendly_name": CALENDAR_NAME})
    fake = FakeCalendar()
    with patch("custom_components.calendar_nevermiss.coordinator.async_read_events", new=fake.read):
        yield fake


@pytest.fixture
async def notify(hass: HomeAssistant) -> FakeNotify:
    """Add the fake notify entities ``notify.alice``, ``notify.bob``, ``notify.carol`` and ``notify.backup``."""
    fake = FakeNotify()
    await fake.register(hass, NOTIFY_NAMES)
    return fake
