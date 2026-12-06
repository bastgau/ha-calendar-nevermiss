"""The one-minute loop of the Calendar NeverMiss integration.

The coordinator reads the calendar, brings the queue in line with it, sends what is due and persists the result, once per
minute and on demand. It calls the pure modules (``planner``, ``catchup``, ``templates``) for every decision and the two
adapters (``calendar_reader``, ``sender``) for every call to Home Assistant; none of them calls it back.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.const import ATTR_FRIENDLY_NAME
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_utc_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .calendar_reader import CalendarReadError, async_read_events
from .catchup import (
    Delivery,
    Transition,
    TransitionKind,
    apply_result,
    clear_queue,
    forget,
    purge_ledger,
    reconcile,
    select_deliveries,
)
from .const import (
    ATTR_ITEMS_MAX,
    DOMAIN,
    EVENT_EXPIRED,
    EVENT_FAILED,
    EVENT_SENT,
    MESSAGE_MAX_LEN,
)
from .planner import build_steps, choose_text, event_status, ignored_events, read_window
from .sender import async_send
from .templates import build_context, render, render_message, render_title, truncate

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime, tzinfo

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from .models import (
        CalendarEventData,
        DefaultTexts,
        ErrorInfo,
        MissedNotice,
        NotifierConfig,
        NotifierState,
        PendingItem,
        Step,
        SuccessInfo,
    )
    from .planner import ReadWindow
    from .store import NeverMissStore

_LOGGER = logging.getLogger(__name__)

type NeverMissConfigEntry = ConfigEntry[NeverMissCoordinator]

_KIND_STEP = "step"
_KIND_MISSED = "missed"


@dataclass(frozen=True, slots=True)
class NotifierSnapshot:  # pylint: disable=too-many-instance-attributes
    """What the entities read; recomputed after every pass.

    Attributes:
        pending_count (int): Number of queued steps.
        missed_count (int): Number of queued "missed" notices.
        failing_count (int): Number of queued steps and notices that failed at least once and carry an error.
        items (tuple[dict[str, Any], ...]): The first ``ATTR_ITEMS_MAX`` queued steps, by ``notify_at``.
        last_error (ErrorInfo | None): The last failed send.
        last_success (SuccessInfo | None): The last delivered step.
        last_scan_at (datetime | None): The last pass whose calendar read succeeded.
        last_read_ok (bool): Whether the calendar read of the last pass succeeded.

    """

    pending_count: int
    missed_count: int
    failing_count: int
    items: tuple[dict[str, Any], ...]
    last_error: ErrorInfo | None
    last_success: SuccessInfo | None
    last_scan_at: datetime | None
    last_read_ok: bool


class _Streak:
    """Tell the first failure of a streak of failures, so it is logged once, and the end of the streak.

    Attributes:
        _running (bool): True while a streak of failures is running.

    """

    def __init__(self) -> None:
        """Initialise the streak, not running."""
        self._running = False

    def failed(self) -> bool:
        """Record a failure.

        Returns:
            bool: True when this failure is the first of the streak.

        """
        first = not self._running
        self._running = True
        return first

    def ok(self) -> bool:
        """Record a success.

        Returns:
            bool: True when a streak was running (it is now over).

        """
        was_running = self._running
        self._running = False
        return was_running


class NeverMissCoordinator(DataUpdateCoordinator[NotifierSnapshot]):  # pylint: disable=too-many-instance-attributes
    """Run the passes of one notifier and own its state.

    The Home Assistant refresh scheduling is not used (``update_interval=None``): it stops when no entity listens, and
    the loop must run regardless. The one-minute tick has its own timer.

    Attributes:
        _entry (NeverMissConfigEntry): The config entry of the notifier.
        _config (NotifierConfig): The configuration resolved from the entry.
        _defaults (DefaultTexts): The default texts of the language of Home Assistant.
        _store (NeverMissStore): The persistence of the state.
        _state (NotifierState): The queue, the notices, the ledger and the meta data.
        _lock (asyncio.Lock): Held during a pass; a tick that finds it taken is skipped.
        _last_read_ok (bool): Whether the calendar read of the last pass succeeded.
        _read_streak (_Streak): The streak of failed reads, so the warning is logged once per streak.
        _plan_streak (_Streak): The streak of passes whose planning raised, so it is logged once per streak.
        _log_ignored_streak (_Streak): The streak of ignored-events logging failures, logged once per streak.
        _pass_streak (_Streak): The streak of passes that failed unexpectedly, so it is logged once per streak.
        _ignored_logged (set[str]): The keys of the ignored events already logged; in memory only, cleared on unload.
        _stopping (bool): True once the timers are cancelled; nothing is started after that.
        _unsub_started (Callable[[], None] | None): Cancels the wait for the start of Home Assistant.
        _unsub_tick (Callable[[], None] | None): Cancels the minute timer.

    """

    def __init__(  # noqa: PLR0913, PLR0917
        self,
        hass: HomeAssistant,
        entry: NeverMissConfigEntry,
        config: NotifierConfig,
        defaults: DefaultTexts,
        store: NeverMissStore,
        state: NotifierState,
    ) -> None:
        """Initialise the coordinator.

        Args:
            hass (HomeAssistant): The Home Assistant instance.
            entry (NeverMissConfigEntry): The config entry of the notifier.
            config (NotifierConfig): The configuration resolved from the entry.
            defaults (DefaultTexts): The default texts of the language of Home Assistant (used by the test notification).
            store (NeverMissStore): The persistence of the state.
            state (NotifierState): The state, loaded from the store and already filtered with the configuration.

        """
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} {entry.title}", update_interval=None)
        self._entry = entry
        self._config = config
        self._defaults = defaults
        self._store = store
        self._state = state
        self._lock = asyncio.Lock()
        self._last_read_ok = True
        self._read_streak = _Streak()
        self._plan_streak = _Streak()
        self._log_ignored_streak = _Streak()
        self._pass_streak = _Streak()
        self._ignored_logged: set[str] = set()
        self._stopping = False
        self._unsub_started: Callable[[], None] | None = None
        self._unsub_tick: Callable[[], None] | None = None

    @property
    def config(self) -> NotifierConfig:
        """Return the configuration of the notifier.

        Returns:
            NotifierConfig: The configuration the coordinator was built with.

        """
        return self._config

    @property
    def state(self) -> NotifierState:
        """Return the state of the notifier; read it, do not change it.

        Returns:
            NotifierState: The live state (queue, notices, ledger, meta).

        """
        return self._state

    @callback
    def async_start(self) -> None:
        """Start the loop once Home Assistant has started.

        The timer and a first pass wait for Home Assistant to be running, so the calendar and the notify services have
        had a chance to load. On a reload while running, they start at once. Everything is cancelled when the entry is
        unloaded.

        """
        self._unsub_started = async_at_started(self.hass, self._async_started)
        self._entry.async_on_unload(self._async_cancel_timers)

    async def _async_started(self, _hass: HomeAssistant) -> None:
        """Register the minute timer and run the first pass.

        Args:
            _hass (HomeAssistant): The Home Assistant instance (passed by the helper, not needed).

        """
        self._unsub_started = None
        if self._stopping:
            return
        self._unsub_tick = async_track_utc_time_change(self.hass, self._async_tick, second=0)
        await self.async_refresh()

    async def _async_tick(self, _now: datetime) -> None:
        """Run one pass; called at second 0 of every minute.

        A tick is skipped while Home Assistant stops, and while a pass still runs: ``async_refresh`` would wait for the
        refresh lock and the ticks would pile up and run back to back.

        Args:
            _now (datetime): The time of the tick (the pass reads the clock itself).

        """
        if self.hass.is_stopping:
            return
        if self._lock.locked():
            _LOGGER.debug("Tick skipped: the previous pass is still running")
            return
        await self.async_refresh()

    @callback
    def _async_cancel_timers(self) -> None:
        """Cancel the start listener and the minute timer, once."""
        self._stopping = True
        self._ignored_logged.clear()
        if self._unsub_started is not None:
            self._unsub_started()
            self._unsub_started = None
        if self._unsub_tick is not None:
            self._unsub_tick()
            self._unsub_tick = None

    async def _async_update_data(self) -> NotifierSnapshot:
        """Run one pass.

        Returns:
            NotifierSnapshot: The snapshot after the pass.

        Raises:
            UpdateFailed: The pass failed unexpectedly; the entities become unavailable until the next good pass.

        """
        try:
            snapshot = await self.async_run_pass(dt_util.utcnow())
        except Exception as err:
            if self._pass_streak.failed():
                _LOGGER.exception("Unexpected error in the pass")
            msg = f"Unexpected error in the pass: {type(err).__name__}: {err}"
            raise UpdateFailed(msg) from err
        self._pass_streak.ok()
        return snapshot

    async def async_run_pass(self, now: datetime) -> NotifierSnapshot:
        """Run one pass, unless another one is still running.

        Args:
            now (datetime): The time of the pass (aware, UTC).

        Returns:
            NotifierSnapshot: The snapshot after the pass, or the current one when the pass was skipped.

        """
        if self._lock.locked():
            _LOGGER.debug("Pass skipped: the previous one is still running")
            return self.snapshot()
        async with self._lock:
            try:
                return await self._async_pass(now)
            except Exception:
                # Whatever the failed pass already did (a message sent) must not be repeated after a restart.
                self._store.schedule_save(self._state)
                raise

    async def _async_pass(self, now: datetime) -> NotifierSnapshot:
        """Run one pass; the lock is held.

        Args:
            now (datetime): The time of the pass.

        Returns:
            NotifierSnapshot: The snapshot after the pass. An unexpected error met while sending is raised only after
            the pass was closed and saved.

        """
        config = self._config
        state = self._state
        tz = dt_util.get_default_time_zone()

        plan = await self._async_plan(now, tz)
        read_ok = plan is not None
        steps, window = plan if plan is not None else (None, None)

        transitions = reconcile(state, steps, window, config, now)
        deliveries = select_deliveries(state, config, now)
        sent, errors = await self._async_deliver(deliveries, now, tz)
        transitions.extend(sent)

        purge_ledger(state, now)
        state.last_pass_at = now
        if read_ok:
            state.last_scan_at = now
        self._last_read_ok = read_ok

        if any(transition.kind is TransitionKind.SENT for transition in sent):
            # At-least-once: a crash after a send may repeat it, but never loses it.
            await self._store.async_save(state)
        else:
            self._store.schedule_save(state)
        self._fire_events(transitions)
        if errors:
            raise errors[0]
        return self.snapshot()

    async def _async_plan(self, now: datetime, tz: tzinfo) -> tuple[list[Step], ReadWindow] | None:
        """Read the calendar and plan the steps of its events.

        Any failure here (the read, or an unexpected error of the planner) is treated like a failed read: the pass goes
        on without new steps, so the queue is still sent and the failure never blocks it.

        Args:
            now (datetime): The time of the pass.
            tz (tzinfo): The time zone of Home Assistant.

        Returns:
            tuple[list[Step], ReadWindow] | None: The steps and the window they were read for, or None when the
            calendar could not be read or planned.

        """
        try:
            window = read_window(self._config, now, self._state.last_scan_at, tz)
            events = await async_read_events(self.hass, self._config.calendar_entity_id, window.start, window.end, tz)
            steps = build_steps(events, self._config, tz)
        except CalendarReadError as err:
            if self._read_streak.failed():
                _LOGGER.warning("Cannot read the calendar %s: %s", self._config.calendar_entity_id, err)
            else:
                _LOGGER.debug("The calendar %s is still unreadable: %s", self._config.calendar_entity_id, err)
            return None
        except Exception:  # pylint: disable=broad-exception-caught
            # Not a read error: a bug in the planning must not stop the queued items from being sent.
            if self._plan_streak.failed():
                _LOGGER.exception("Unexpected error while planning the steps of %s", self._config.calendar_entity_id)
            return None
        if self._read_streak.ok():
            _LOGGER.info("The calendar %s is readable again", self._config.calendar_entity_id)
        self._plan_streak.ok()
        self._log_ignored_safely(events, tz)
        return steps, window

    def _log_ignored_safely(self, events: list[CalendarEventData], tz: tzinfo) -> None:
        """Log the ignored events, never letting a failure of this logging reach the pass.

        The steps are already planned: a problem here is neither a failed read nor a failed plan. An unexpected error is
        logged once per streak of passes; ``CancelledError`` is not an ``Exception`` and keeps propagating.

        Args:
            events (list[CalendarEventData]): The events read from the calendar.
            tz (tzinfo): The time zone of Home Assistant.

        """
        try:
            self._log_ignored(events, tz)
        except Exception:  # pylint: disable=broad-exception-caught
            if self._log_ignored_streak.failed():
                _LOGGER.exception(
                    "Unexpected error while logging the ignored events of %s", self._config.calendar_entity_id
                )
        else:
            self._log_ignored_streak.ok()

    def _log_ignored(self, events: list[CalendarEventData], tz: tzinfo) -> None:
        """Log, at info level, the events of an ignored kind whose "log ignored events" option is on.

        Once per event key until the entry is unloaded. Only the title, the start and the kind are logged, never the
        recipients.

        Args:
            events (list[CalendarEventData]): The events read from the calendar.
            tz (tzinfo): The time zone of Home Assistant.

        """
        for event in ignored_events(events, self._config, self._ignored_logged):
            start = event.start.astimezone(tz)
            _LOGGER.info(
                'Ignored %s event "%s" starting %s',
                "all-day" if event.all_day else "timed",
                event.summary,
                start.date().isoformat() if event.all_day else start.isoformat(),
            )

    async def _async_deliver(
        self, deliveries: list[Delivery], now: datetime, tz: tzinfo
    ) -> tuple[list[Transition], list[BaseException]]:
        """Send the deliveries: recipients in parallel, the deliveries of one recipient one after the other.

        Args:
            deliveries (list[Delivery]): What to send, as chosen by ``select_deliveries``.
            now (datetime): The time of the pass.
            tz (tzinfo): The time zone of Home Assistant.

        Returns:
            tuple[list[Transition], list[BaseException]]: What happened, and the unexpected errors (never expected: the
            sender and the renderer do not raise).

        """
        by_recipient: dict[str, list[Delivery]] = {}
        for delivery in deliveries:
            by_recipient.setdefault(delivery.recipient, []).append(delivery)
        calendar_name = self._calendar_name()
        results = await asyncio.gather(
            *(self._async_send_all(group, now, tz, calendar_name) for group in by_recipient.values()),
            return_exceptions=True,
        )
        transitions: list[Transition] = []
        errors: list[BaseException] = []
        for result in results:
            if isinstance(result, BaseException):
                _LOGGER.error("Unexpected error while sending", exc_info=result)
                errors.append(result)
            else:
                transitions.extend(result[0])
                errors.extend(result[1])
        return transitions, errors

    async def _async_send_all(
        self, deliveries: list[Delivery], now: datetime, tz: tzinfo, calendar_name: str
    ) -> tuple[list[Transition], list[Exception]]:
        """Send the deliveries of one recipient, recording each result as soon as it is known.

        A delivery that raises does not stop the next ones, and the transitions of the others are kept. After a
        delivered message the state is written at once: the guarantee is at-least-once, a crash after a send must not
        lose its ledger entry.

        Args:
            deliveries (list[Delivery]): The deliveries of one recipient, in order.
            now (datetime): The time of the pass.
            tz (tzinfo): The time zone of Home Assistant.
            calendar_name (str): The name of the calendar, for the ``{calendar_name}`` marker.

        Returns:
            tuple[list[Transition], list[Exception]]: What happened to the items of these deliveries, and the
            unexpected errors met (logged here).

        """
        transitions: list[Transition] = []
        errors: list[Exception] = []
        for delivery in deliveries:
            try:
                message = self._render_delivery(delivery, now, tz, calendar_name)
                if message is None:
                    continue
                result = await async_send(self.hass, delivery.recipient, *message)
                transitions.extend(apply_result(self._state, delivery, result, self._config, now))
                if result.ok:
                    await self._store.async_save(self._state)
            except Exception as err:  # pylint: disable=broad-exception-caught
                _LOGGER.exception("Unexpected error while sending to %s", delivery.recipient)
                errors.append(err)
        return transitions, errors

    def _render_delivery(
        self, delivery: Delivery, now: datetime, tz: tzinfo, calendar_name: str
    ) -> tuple[str, str] | None:
        """Write the title and the message of a delivery.

        One line per step (the text chosen from the status of the event at ``now``) and one per notice, joined with new
        lines. The title carries the event markers only for a lone step; otherwise only ``{calendar_name}``.

        Args:
            delivery (Delivery): The delivery.
            now (datetime): The time of the pass.
            tz (tzinfo): The time zone of Home Assistant.
            calendar_name (str): The name of the calendar.

        Returns:
            tuple[str, str] | None: The title and the message, or None when none of its items is queued any more.

        """
        lone_step = not self._config.group and len(delivery.step_keys) == 1 and not delivery.notice_keys
        title_context = {"calendar_name": calendar_name}
        lines: list[str] = []
        for step_key in delivery.step_keys:
            item = self._state.pending.get(step_key)
            if item is None:
                continue
            context = build_context(item.event, now, tz, calendar_name, self.hass.config.language)
            status = event_status(item.event, now)
            lines.append(render(choose_text(item.step_id, status, self._config), context))
            if lone_step:
                title_context = context
        for notice_key in delivery.notice_keys:
            notice = self._state.missed.get(notice_key)
            if notice is None:
                continue
            context = build_context(notice.event, now, tz, calendar_name, self.hass.config.language, notice.missed_by)
            lines.append(render(self._config.missed_text, context))
        if not lines:
            return None
        title = render_title(self._config.title_text, title_context)
        return title, truncate("\n".join(lines), MESSAGE_MAX_LEN)

    def _calendar_name(self) -> str:
        """Return the name of the calendar for the ``{calendar_name}`` marker.

        Returns:
            str: The friendly name of the calendar entity, else its entity id.

        """
        entity_id = self._config.calendar_entity_id
        state = self.hass.states.get(entity_id)
        if state is not None:
            name = state.attributes.get(ATTR_FRIENDLY_NAME)
            if isinstance(name, str) and name:
                return name
        return entity_id

    def _fire_events(self, transitions: list[Transition]) -> None:
        """Fire the bus events of a pass; the other transitions are only logged.

        Args:
            transitions (list[Transition]): What happened during the pass.

        """
        created = {transition.key for transition in transitions if transition.kind is TransitionKind.NOTICE_CREATED}
        for transition in transitions:
            data: dict[str, Any] = {
                "entry_id": self._entry.entry_id,
                "calendar_entity_id": self._config.calendar_entity_id,
                "event_key": transition.event_key,
                "event_name": transition.event_name,
                "step_id": transition.step_id,
                "recipient": transition.recipient,
                "kind": _KIND_MISSED if transition.is_notice else _KIND_STEP,
            }
            key = transition.key
            match transition.kind:
                case TransitionKind.SENT:
                    data["attempts"] = transition.attempts
                    self.hass.bus.async_fire(EVENT_SENT, data)
                case TransitionKind.FAILED:
                    queued = self._state.missed.get(key) if transition.is_notice else self._state.pending.get(key)
                    data["attempts"] = transition.attempts
                    data["error"] = transition.error
                    data["expire_at"] = queued.expire_at.isoformat() if queued is not None else None
                    self.hass.bus.async_fire(EVENT_FAILED, data)
                case TransitionKind.EXPIRED:
                    data["notice_created"] = key in created
                    self.hass.bus.async_fire(EVENT_EXPIRED, data)
                case TransitionKind.NOTICE_EXPIRED:
                    _LOGGER.warning(
                        "The missed notice for %s (%s) to %s expired without delivery",
                        transition.event_name,
                        transition.step_id,
                        transition.recipient,
                    )
                    self.hass.bus.async_fire(EVENT_EXPIRED, data)
                case _:
                    _LOGGER.debug(
                        "%s: %s %s %s",
                        transition.kind.value,
                        transition.event_key,
                        transition.step_id,
                        transition.recipient,
                    )

    def snapshot(self) -> NotifierSnapshot:
        """Build what the entities read, from the current state.

        Returns:
            NotifierSnapshot: Counts, the first queued steps, the last error and success, and the last scan.

        """
        state = self._state
        queued: list[PendingItem | MissedNotice] = [*state.pending.values(), *state.missed.values()]
        failing = sum(1 for item in queued if item.attempts > 0 and item.last_error)
        first = sorted(state.pending.values(), key=lambda item: (item.notify_at, item.event_key, item.recipient))
        items = tuple(
            {
                "event_name": item.event.summary,
                "event_key": item.event_key,
                "step_id": item.step_id,
                "recipient": item.recipient,
                "attempts": item.attempts,
                "notify_at": item.notify_at.isoformat(),
                "expire_at": item.expire_at.isoformat(),
            }
            for item in first[:ATTR_ITEMS_MAX]
        )
        return NotifierSnapshot(
            pending_count=len(state.pending),
            missed_count=len(state.missed),
            failing_count=failing,
            items=items,
            last_error=state.last_error,
            last_success=state.last_success,
            last_scan_at=state.last_scan_at,
            last_read_ok=self._last_read_ok,
        )

    async def async_shutdown_save(self) -> None:
        """Stop the loop and write the state now.

        Cancels the timers, refuses new passes, waits for a pass in progress, then saves immediately (which also
        cancels a pending delayed write, so nothing is written after the entry is gone).

        """
        self._async_cancel_timers()
        await self.async_shutdown()
        async with self._lock:
            await self._store.async_save(self._state)

    async def async_resend(self, event_key: str, step_id: str, recipient: str | None) -> int:
        """Allow a step to be queued again, then run a pass.

        Only a step that is still due comes back: it needs its event from a calendar read.

        Args:
            event_key (str): Key of the event.
            step_id (str): Identifier of the step.
            recipient (str | None): The recipient, or None for every recipient.

        Returns:
            int: The number of ledger entries removed; 0 means there was nothing to resend and no pass was run.

        """
        async with self._lock:
            removed = forget(self._state, event_key, step_id, recipient)
            if removed:
                self._store.schedule_save(self._state)
        if removed:
            await self.async_refresh()
        return removed

    async def async_clear_queue(self) -> int:
        """Empty the queue: pending steps and "missed" notices; the state is saved at once.

        Returns:
            int: The number of steps and notices removed.

        """
        async with self._lock:
            count = clear_queue(self._state, self._config, dt_util.utcnow())
            await self._store.async_save(self._state)
        self.async_set_updated_data(self.snapshot())
        return count

    async def async_test_notification(self) -> dict[str, str]:
        """Send the test message to every recipient and fallback recipient, outside the queue.

        Returns:
            dict[str, str]: For each service name, ``ok`` or the error.

        """
        context = {"calendar_name": self._calendar_name()}
        title = render_title(self._defaults.test_title, context)
        message = render_message(self._defaults.test_message, context)
        recipients = list(dict.fromkeys((*self._config.recipients, *self._config.fallback_recipients)))
        results = await asyncio.gather(*(async_send(self.hass, name, title, message) for name in recipients))
        return {
            name: "ok" if result.ok else (result.error or "Unknown error")
            for name, result in zip(recipients, results, strict=True)
        }
