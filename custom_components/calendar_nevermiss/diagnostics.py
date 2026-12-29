"""Diagnostics of the Calendar NeverMiss integration.

The report holds the configuration and the counters of the queue. The calendar entity, the recipients and the hide and
replace options (written from event titles) are redacted, and neither the titles of the events nor the recipient of the last error appear: they are
personal data.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.diagnostics import REDACTED, async_redact_data  # pyright: ignore[reportUnknownVariableType]

from .const import (
    CONF_CALENDAR_ENTITY,
    CONF_FALLBACK_RECIPIENTS,
    CONF_HIDDEN_PATTERN,
    CONF_HIDDEN_WORDS,
    CONF_RECIPIENTS,
    CONF_REPLACEMENTS,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import NeverMissConfigEntry

TO_REDACT = {
    CONF_CALENDAR_ENTITY,
    CONF_RECIPIENTS,
    CONF_FALLBACK_RECIPIENTS,
    CONF_HIDDEN_WORDS,
    CONF_HIDDEN_PATTERN,
    CONF_REPLACEMENTS,
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,  # noqa: ARG001  # pylint: disable=unused-argument
    entry: NeverMissConfigEntry,
) -> dict[str, Any]:
    """Return the diagnostics of a notifier.

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        entry (NeverMissConfigEntry): The config entry of the notifier.

    Returns:
        dict[str, Any]: The entry data and options (personal data redacted) and the state of the queue.

    """
    coordinator = entry.runtime_data
    state = coordinator.state
    snapshot = coordinator.snapshot()
    error = state.last_error
    return {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "state": {
            "pending_count": snapshot.pending_count,
            "missed_count": snapshot.missed_count,
            "ledger_count": len(state.ledger),
            "last_scan_at": state.last_scan_at.isoformat() if state.last_scan_at is not None else None,
            "last_pass_at": state.last_pass_at.isoformat() if state.last_pass_at is not None else None,
            "last_read_ok": snapshot.last_read_ok,
            "last_error": (
                {
                    "at": error.at.isoformat(),
                    "step_id": error.step_id,
                    "event_key": error.event_key,
                    # The message of a failed send usually names the entity ("Notify entity notify.alice not found").
                    "message": error.message.replace(error.recipient, REDACTED) if error.recipient else error.message,
                }
                if error is not None
                else None
            ),
        },
    }
