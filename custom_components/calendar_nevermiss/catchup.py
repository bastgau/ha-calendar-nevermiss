"""State machine of the Calendar NeverMiss integration: reconcile, expiry, catch-up, notices and results.

Every function takes the state, the configuration and the current time, changes the state in place and returns what
happened as transitions; nothing here reads the clock, calls Home Assistant or sends anything. Pure module: it imports
nothing from Home Assistant.

"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from .const import LEDGER_RETENTION, STATE_MAX_LEN, CatchUp, KindMode, Outcome
from .models import (
    STEP_ALL_DAY,
    STEP_TIMED,
    ErrorInfo,
    ItemKey,
    LedgerEntry,
    MissedNotice,
    PendingItem,
    SuccessInfo,
    parse_step_id,
    step_kind,
)
from .planner import is_start_step

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from .models import CalendarEventData, NotifierConfig, NotifierState, Step
    from .planner import ReadWindow


class TransitionKind(StrEnum):
    """What happened to an item during a pass.

    Attributes:
        ADDED (str): A due step was queued.
        CANCELLED (str): A queued step was cancelled (event deleted or moved, rule removed, queue cleared).
        SUPERSEDED (str): A step was replaced by a later step of the same event.
        EXPIRED (str): A step expired without delivery.
        NOTICE_CREATED (str): A "missed" notice was created.
        NOTICE_EXPIRED (str): A "missed" notice expired without delivery.
        NOTICE_DROPPED (str): A queued "missed" notice was dropped because a later step reached the recipient.
        SENT (str): A step or a notice was delivered.
        FAILED (str): A send failed; the item stays queued.

    """

    ADDED = "added"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"
    EXPIRED = "expired"
    NOTICE_CREATED = "notice_created"
    NOTICE_EXPIRED = "notice_expired"
    NOTICE_DROPPED = "notice_dropped"
    SENT = "sent"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class Transition:  # pylint: disable=too-many-instance-attributes
    """One thing that happened to an item.

    Attributes:
        kind (TransitionKind): What happened.
        event_key (str): Key of the event.
        step_id (str): Identifier of the step.
        recipient (str): The notify service concerned.
        event_name (str): Title of the event.
        is_notice (bool): True when the item is a "missed" notice rather than a step.
        attempts (int): For ``SENT`` and ``FAILED``, the number of attempts made including this one.
        error (str | None): For ``FAILED``, the error message.

    """

    kind: TransitionKind
    event_key: str
    step_id: str
    recipient: str
    event_name: str
    is_notice: bool = False
    attempts: int = 0
    error: str | None = None

    @property
    def key(self) -> ItemKey:
        """Return the key of the item concerned.

        Returns:
            ItemKey: ``(event_key, step_id, recipient)``.

        """
        return (self.event_key, self.step_id, self.recipient)


@dataclass(frozen=True, slots=True)
class Delivery:
    """One message to send to one recipient.

    Attributes:
        recipient (str): The notify service to send to.
        step_keys (tuple[ItemKey, ...]): The pending items it carries, ordered by ``notify_at``.
        notice_keys (tuple[ItemKey, ...]): The "missed" notices it carries.

    """

    recipient: str
    step_keys: tuple[ItemKey, ...]
    notice_keys: tuple[ItemKey, ...]


@dataclass(frozen=True, slots=True)
class SendResult:
    """The outcome of a send.

    Attributes:
        ok (bool): True when the message was delivered.
        error (str | None): The error message when it was not, truncated to ``STATE_MAX_LEN``.

    """

    ok: bool
    error: str | None = None


def _step_order(step_id: str) -> int:
    """Return the position of a step among the steps of one event.

    A larger number is a later step: ``o-15`` < ``o0`` < ``o30``, and ``d1`` < ``d0`` (more days before is earlier).

    Args:
        step_id (str): A step identifier.

    Returns:
        int: The offset for a timed step, minus the days for an all-day step, 0 for an unreadable identifier.

    """
    parsed = parse_step_id(step_id)
    if parsed is None:
        return 0
    kind, number = parsed
    return -number if kind == STEP_ALL_DAY else number


def _transition(kind: TransitionKind, key: ItemKey, event_name: str) -> Transition:
    """Build a transition of an item.

    Args:
        kind (TransitionKind): What happened.
        key (ItemKey): The key of the item.
        event_name (str): Title of the event.

    Returns:
        Transition: The transition.

    """
    return Transition(kind=kind, event_key=key[0], step_id=key[1], recipient=key[2], event_name=event_name)


def _item_transition(
    kind: TransitionKind, item: PendingItem | MissedNotice, *, attempts: int = 0, error: str | None = None
) -> Transition:
    """Build a transition of a queued step or "missed" notice.

    The key and the event title are read from the item; the transition is flagged as a notice when the item is one.

    Args:
        kind (TransitionKind): What happened.
        item (PendingItem | MissedNotice): The item concerned.
        attempts (int): The number of attempts made including this one, for ``SENT`` and ``FAILED``.
        error (str | None): The error message, for ``FAILED``.

    Returns:
        Transition: The transition.

    """
    return Transition(
        kind=kind,
        event_key=item.event_key,
        step_id=item.step_id,
        recipient=item.recipient,
        event_name=item.event.summary,
        is_notice=isinstance(item, MissedNotice),
        attempts=attempts,
        error=error,
    )


def _ledger_put(state: NotifierState, key: ItemKey, outcome: Outcome, now: datetime, expire_at: datetime) -> None:
    """Record how a step ended for a recipient.

    Args:
        state (NotifierState): The state.
        key (ItemKey): The key of the step.
        outcome (Outcome): How it ended.
        now (datetime): The current time.
        expire_at (datetime): The expiry of the step; the entry is kept for ``LEDGER_RETENTION`` after it.

    """
    state.ledger[key] = LedgerEntry(
        event_key=key[0],
        step_id=key[1],
        recipient=key[2],
        outcome=outcome,
        at=now,
        purge_after=expire_at + LEDGER_RETENTION,
    )


def _sent_index(state: NotifierState) -> dict[tuple[str, str], list[int]]:
    """Index the delivered steps by event and recipient.

    Args:
        state (NotifierState): The state.

    Returns:
        dict[tuple[str, str], list[int]]: For each ``(event_key, recipient)``, the order of every step with ``SENT``.

    """
    index: dict[tuple[str, str], list[int]] = {}
    for entry in state.ledger.values():
        if entry.outcome == Outcome.SENT:
            index.setdefault((entry.event_key, entry.recipient), []).append(_step_order(entry.step_id))
    return index


def _delivered_later(index: dict[tuple[str, str], list[int]], key: ItemKey) -> bool:
    """Tell whether a later step of the same event was delivered to the same recipient.

    Args:
        index (dict[tuple[str, str], list[int]]): The result of ``_sent_index``.
        key (ItemKey): The key of the step.

    Returns:
        bool: True when a step after ``key`` has the outcome ``SENT``.

    """
    order = _step_order(key[1])
    return any(other > order for other in index.get((key[0], key[2]), ()))


def _create_notices(
    state: NotifierState,
    config: NotifierConfig,
    now: datetime,
    key: ItemKey,
    event: CalendarEventData,
) -> list[Transition]:
    """Create the "missed" notices of a start step that expired undelivered.

    The recipient gets a notice naming itself. Each fallback recipient gets one notice per event: when it is still
    queued, the recipient is added to its ``missed_by`` instead of creating a second one.

    Args:
        state (NotifierState): The state.
        config (NotifierConfig): The configuration.
        now (datetime): The current time.
        key (ItemKey): The key of the expired step.
        event (CalendarEventData): The event.

    Returns:
        list[Transition]: One ``NOTICE_CREATED`` per new notice.

    """
    event_key, step_id, recipient = key
    expire_at = now + config.missed_expiry
    transitions: list[Transition] = []

    def create(target: str, *, is_fallback: bool) -> None:
        """Queue a notice for a recipient.

        Args:
            target (str): The notify service to send to.
            is_fallback (bool): True when ``target`` is a fallback recipient.

        """
        notice_key = (event_key, step_id, target)
        state.missed[notice_key] = MissedNotice(
            event_key=event_key,
            step_id=step_id,
            recipient=target,
            event=event,
            created_at=now,
            expire_at=expire_at,
            is_fallback=is_fallback,
            missed_by=(recipient,),
        )
        transitions.append(_transition(TransitionKind.NOTICE_CREATED, notice_key, event.summary))

    if key not in state.missed:
        create(recipient, is_fallback=False)
    for fallback in config.fallback_recipients:
        existing = state.missed.get((event_key, step_id, fallback))
        if existing is None:
            create(fallback, is_fallback=True)
        elif recipient not in existing.missed_by:
            existing.missed_by = (*existing.missed_by, recipient)
    return transitions


@dataclass(slots=True)
class _Reconciler:
    """The working data of one call of ``reconcile``.

    Attributes:
        state (NotifierState): The state, changed in place.
        config (NotifierConfig): The configuration.
        now (datetime): The current time.
        sent (dict[tuple[str, str], list[int]]): The delivered steps, by event and recipient.

    """

    state: NotifierState
    config: NotifierConfig
    now: datetime
    sent: dict[tuple[str, str], list[int]]

    def plan(self, steps: Sequence[Step]) -> list[Transition]:
        """Queue the steps that are due and record the ones that expired unseen.

        Args:
            steps (Sequence[Step]): The steps planned from the calendar read.

        Returns:
            list[Transition]: ``ADDED``, ``SUPERSEDED``, ``EXPIRED`` and ``NOTICE_CREATED`` transitions.

        """
        transitions: list[Transition] = []
        for step in steps:
            for recipient in self.config.recipients:
                transitions.extend(self._plan_one(step, (step.event_key, step.step_id, recipient)))
        return transitions

    def _plan_one(self, step: Step, key: ItemKey) -> list[Transition]:
        """Handle one step for one recipient.

        Args:
            step (Step): The planned step.
            key (ItemKey): The key of the step for the recipient.

        Returns:
            list[Transition]: What happened, possibly nothing.

        """
        state = self.state
        item = state.pending.get(key)
        if item is not None:
            # Picks up a change of title, description or expiry.
            item.event = step.event
            item.expire_at = step.expire_at
            return []
        due = step.notify_at <= self.now < step.expire_at
        entry = state.ledger.get(key)
        if entry is not None:
            # A step cancelled because its event vanished is queued again when the event is back and the step is
            # still due; nothing was released for it. Every other outcome is final.
            if entry.outcome != Outcome.CANCELLED or not due:
                return []
            del state.ledger[key]

        if due:
            if self.config.catch_up == CatchUp.LATEST_ONLY and _delivered_later(self.sent, key):
                _ledger_put(state, key, Outcome.SUPERSEDED, self.now, step.expire_at)
                return [_transition(TransitionKind.SUPERSEDED, key, step.event.summary)]
            state.pending[key] = PendingItem(
                event_key=key[0],
                step_id=key[1],
                recipient=key[2],
                notify_at=step.notify_at,
                expire_at=step.expire_at,
                event=step.event,
                created_at=self.now,
            )
            return [_transition(TransitionKind.ADDED, key, step.event.summary)]

        # Expired without ever being seen: it became due while no successful pass could see it.
        if self.now >= step.expire_at and state.last_scan_at is not None and step.notify_at > state.last_scan_at:
            return self._expire(key, step.expire_at, step.event, is_start=step.is_start)
        return []

    def _expire(
        self, key: ItemKey, expire_at: datetime, event: CalendarEventData, *, is_start: bool
    ) -> list[Transition]:
        """Record a step that expired without delivery, and create the "missed" notices it calls for.

        Notices are created only when the start step expires, notices are enabled and no later step of the event was
        delivered to the recipient. The caller removes the step from the queue if it was there.

        Args:
            key (ItemKey): The key of the step for the recipient.
            expire_at (datetime): When the step expired.
            event (CalendarEventData): The event.
            is_start (bool): True when the step is the start step (``o0`` or ``d0``).

        Returns:
            list[Transition]: The ``EXPIRED`` transition, then any ``NOTICE_CREATED``.

        """
        _ledger_put(self.state, key, Outcome.EXPIRED, self.now, expire_at)
        transitions = [_transition(TransitionKind.EXPIRED, key, event.summary)]
        if is_start and self.config.missed_enabled and not _delivered_later(self.sent, key):
            transitions.extend(_create_notices(self.state, self.config, self.now, key, event))
        return transitions

    def cancel(self, steps: Sequence[Step], window: ReadWindow) -> list[Transition]:
        """Cancel the queued steps of events that are gone from the calendar.

        Only the items whose event the read window covers are cancelled: an event outside the window is not seen, so it
        is not known to be gone.

        Args:
            steps (Sequence[Step]): The steps planned from the calendar read.
            window (ReadWindow): The window that was read.

        Returns:
            list[Transition]: One ``CANCELLED`` per cancelled item.

        """
        planned = {(step.event_key, step.step_id) for step in steps}
        transitions: list[Transition] = []
        for key, item in list(self.state.pending.items()):
            if (item.event_key, item.step_id) in planned or not window.covers(item.event):
                continue
            del self.state.pending[key]
            _ledger_put(self.state, key, Outcome.CANCELLED, self.now, item.expire_at)
            transitions.append(_transition(TransitionKind.CANCELLED, key, item.event.summary))
        return transitions

    def expire_pending(self) -> list[Transition]:
        """Expire the queued steps whose time is over.

        A start step that expires without a later step delivered creates "missed" notices when they are enabled.

        Returns:
            list[Transition]: ``EXPIRED`` and ``NOTICE_CREATED`` transitions.

        """
        transitions: list[Transition] = []
        for key, item in list(self.state.pending.items()):
            if self.now < item.expire_at:
                continue
            del self.state.pending[key]
            transitions.extend(self._expire(key, item.expire_at, item.event, is_start=is_start_step(item.step_id)))
        return transitions

    def expire_notices(self) -> list[Transition]:
        """Expire the "missed" notices whose time is over.

        Returns:
            list[Transition]: One ``NOTICE_EXPIRED`` per expired notice.

        """
        transitions: list[Transition] = []
        for key, notice in list(self.state.missed.items()):
            if self.now >= notice.expire_at:
                del self.state.missed[key]
                transitions.append(_item_transition(TransitionKind.NOTICE_EXPIRED, notice))
        return transitions


def apply_config(state: NotifierState, config: NotifierConfig) -> None:
    """Drop what the configuration no longer allows.

    Pending items are dropped when their recipient is no longer a recipient, or when their step no longer exists (a rule
    was removed, or its kind of events is now ignored). A notice is dropped when its recipient is no longer a recipient (or
    no longer a fallback recipient, for a fallback notice). When "missed" notices are disabled, every queued notice is
    dropped. When a kind of events is ignored, the queued notices of that kind (step id ``o...`` for timed events,
    ``d...`` for all-day events), own and fallback alike, are dropped too. Dropped items get no notice and no ledger
    entry.

    Args:
        state (NotifierState): The state, changed in place.
        config (NotifierConfig): The configuration.

    """
    recipients = set(config.recipients)
    fallbacks = set(config.fallback_recipients)
    step_ids: set[str] = set()
    if config.timed_mode == KindMode.NOTIFY:
        step_ids |= {rule.step_id for rule in config.reminders}
    if config.all_day_mode == KindMode.NOTIFY:
        step_ids |= {rule.step_id for rule in config.all_day_reminders}

    for key, item in list(state.pending.items()):
        if item.recipient not in recipients or item.step_id not in step_ids:
            del state.pending[key]
    for key, notice in list(state.missed.items()):
        kind = step_kind(key[1])
        ignored = (config.timed_mode == KindMode.IGNORE and kind == STEP_TIMED) or (
            config.all_day_mode == KindMode.IGNORE and kind == STEP_ALL_DAY
        )
        if (
            not config.missed_enabled
            or ignored
            or notice.recipient not in (fallbacks if notice.is_fallback else recipients)
        ):
            del state.missed[key]


def reconcile(
    state: NotifierState,
    steps: Sequence[Step] | None,
    window: ReadWindow | None,
    config: NotifierConfig,
    now: datetime,
) -> list[Transition]:
    """Bring the queue in line with the calendar and the clock; called every pass.

    With ``steps`` (the calendar read succeeded): queue the steps that are due, mark as superseded those that a later
    delivered step replaces (``latest_only``), record as expired the steps that became due unseen, and cancel the queued
    steps that are no longer planned (only for events inside ``window``). With ``steps=None`` (the read failed) nothing
    is added and nothing is cancelled. In every case the queued steps and the notices whose time is over expire.

    Args:
        state (NotifierState): The state, changed in place.
        steps (Sequence[Step] | None): The steps planned from the calendar, or None when the read failed.
        window (ReadWindow | None): The window that was read, or None when the read failed.
        config (NotifierConfig): The configuration.
        now (datetime): The current time.

    Returns:
        list[Transition]: What happened, in order.

    """
    reconciler = _Reconciler(state=state, config=config, now=now, sent=_sent_index(state))
    transitions: list[Transition] = []
    if steps is not None:
        transitions.extend(reconciler.plan(steps))
        if window is not None:
            transitions.extend(reconciler.cancel(steps, window))
    transitions.extend(reconciler.expire_pending())
    transitions.extend(reconciler.expire_notices())
    return transitions


def select_deliveries(state: NotifierState, config: NotifierConfig, now: datetime) -> list[Delivery]:
    """Choose what to send now.

    With ``latest_only``, only the latest due step of each event and recipient is attempted; the earlier due steps are
    held, not sent. With ``all``, every due step is attempted in order. The due "missed" notices are attempted, except
    a recipient's own notice when a later step of the same event is selected for that recipient in the same pass.
    Without grouping, each step is its own delivery and the notices of a recipient make one more; with grouping, a
    recipient gets one delivery with all its steps and notices.

    Args:
        state (NotifierState): The state.
        config (NotifierConfig): The configuration.
        now (datetime): The current time.

    Returns:
        list[Delivery]: The deliveries, ordered by recipient (as configured) then by ``notify_at``.

    """
    due = [item for item in state.pending.values() if item.notify_at <= now < item.expire_at]
    if config.catch_up == CatchUp.LATEST_ONLY:
        latest: dict[tuple[str, str], PendingItem] = {}
        for item in due:
            group = (item.event_key, item.recipient)
            current = latest.get(group)
            if current is None or _sort_key(item) > _sort_key(current):
                latest[group] = item
        due = list(latest.values())
    due.sort(key=_sort_key)
    notices = _due_notices(state, due, now)

    rank = {name: position for position, name in enumerate((*config.recipients, *config.fallback_recipients))}
    names = {item.recipient for item in due} | {notice.recipient for notice in notices}
    deliveries: list[Delivery] = []
    for recipient in sorted(names, key=lambda name: (rank.get(name, len(rank)), name)):
        step_keys = tuple(item.key for item in due if item.recipient == recipient)
        notice_keys = tuple(notice.key for notice in notices if notice.recipient == recipient)
        if config.group:
            deliveries.append(Delivery(recipient=recipient, step_keys=step_keys, notice_keys=notice_keys))
            continue
        deliveries.extend(Delivery(recipient=recipient, step_keys=(key,), notice_keys=()) for key in step_keys)
        if notice_keys:
            deliveries.append(Delivery(recipient=recipient, step_keys=(), notice_keys=notice_keys))
    return deliveries


def _due_notices(state: NotifierState, due: Sequence[PendingItem], now: datetime) -> list[MissedNotice]:
    """Choose the "missed" notices to attempt now.

    A recipient that gets a later step of the event in the same pass does not also get its own notice: the step drops it
    once delivered (see ``_after_step_sent``). A fallback notice is always attempted.

    Args:
        state (NotifierState): The state.
        due (Sequence[PendingItem]): The steps selected for this pass.
        now (datetime): The current time.

    Returns:
        list[MissedNotice]: The notices, oldest first.

    """
    latest_order: dict[tuple[str, str], int] = {}
    for item in due:
        group = (item.event_key, item.recipient)
        latest_order[group] = max(latest_order.get(group, _step_order(item.step_id)), _step_order(item.step_id))
    notices = [
        notice
        for notice in state.missed.values()
        if notice.created_at <= now < notice.expire_at
        and (
            notice.is_fallback
            or latest_order.get((notice.event_key, notice.recipient), _step_order(notice.step_id))
            <= _step_order(notice.step_id)
        )
    ]
    return sorted(notices, key=lambda notice: (notice.created_at, notice.event_key, notice.step_id))


def _sort_key(item: PendingItem) -> tuple[datetime, int, str]:
    """Return the sort key of a pending item: oldest first.

    Args:
        item (PendingItem): The item.

    Returns:
        tuple[datetime, int, str]: ``notify_at``, then the order of the step, then the event key.

    """
    return (item.notify_at, _step_order(item.step_id), item.event_key)


def _after_step_sent(
    state: NotifierState, sent: PendingItem, config: NotifierConfig, now: datetime
) -> list[Transition]:
    """Tidy the queue of an event and a recipient after one of its steps was delivered.

    With ``latest_only`` the earlier queued steps become superseded. The recipient has now heard about the event, so its
    own queued "missed" notices for an earlier step are dropped; fallback notices are kept.

    Args:
        state (NotifierState): The state, changed in place.
        sent (PendingItem): The step that was delivered.
        config (NotifierConfig): The configuration.
        now (datetime): The current time.

    Returns:
        list[Transition]: ``SUPERSEDED`` and ``NOTICE_DROPPED`` transitions.

    """
    transitions: list[Transition] = []
    if config.catch_up == CatchUp.LATEST_ONLY:
        for key, item in list(state.pending.items()):
            if (
                item.event_key == sent.event_key
                and item.recipient == sent.recipient
                and item.notify_at < sent.notify_at
            ):
                del state.pending[key]
                _ledger_put(state, key, Outcome.SUPERSEDED, now, item.expire_at)
                transitions.append(_transition(TransitionKind.SUPERSEDED, key, item.event.summary))
    for key, notice in list(state.missed.items()):
        if (
            notice.event_key == sent.event_key
            and notice.recipient == sent.recipient
            and not notice.is_fallback
            and _step_order(notice.step_id) < _step_order(sent.step_id)
        ):
            del state.missed[key]
            transitions.append(_transition(TransitionKind.NOTICE_DROPPED, key, notice.event.summary))
    return transitions


def _apply_success(state: NotifierState, delivery: Delivery, config: NotifierConfig, now: datetime) -> list[Transition]:
    """Record a delivery that succeeded.

    Args:
        state (NotifierState): The state, changed in place.
        delivery (Delivery): The delivery that was sent.
        config (NotifierConfig): The configuration.
        now (datetime): The current time.

    Returns:
        list[Transition]: ``SENT`` for each item, plus what ``_after_step_sent`` reports.

    """
    transitions: list[Transition] = []
    for key in delivery.step_keys:
        item = state.pending.pop(key, None)
        if item is None:
            continue
        _ledger_put(state, key, Outcome.SENT, now, item.expire_at)
        state.last_success = SuccessInfo(
            at=now,
            recipient=item.recipient,
            step_id=item.step_id,
            event_key=item.event_key,
            event_name=item.event.summary,
        )
        transitions.append(_item_transition(TransitionKind.SENT, item, attempts=item.attempts + 1))
        transitions.extend(_after_step_sent(state, item, config, now))
    for key in delivery.notice_keys:
        notice = state.missed.pop(key, None)
        if notice is None:
            continue
        transitions.append(_item_transition(TransitionKind.SENT, notice, attempts=notice.attempts + 1))
    return transitions


def _fail(state: NotifierState, item: PendingItem | MissedNotice, error: str, now: datetime) -> Transition:
    """Record a failed attempt on an item.

    Args:
        state (NotifierState): The state, changed in place.
        item (PendingItem | MissedNotice): The item; it stays queued.
        error (str): The error message.
        now (datetime): The current time.

    Returns:
        Transition: The ``FAILED`` transition.

    """
    item.attempts += 1
    item.last_error = error
    item.last_attempt_at = now
    state.last_error = ErrorInfo(
        at=now,
        recipient=item.recipient,
        step_id=item.step_id,
        event_key=item.event_key,
        event_name=item.event.summary,
        message=error,
    )
    return _item_transition(TransitionKind.FAILED, item, attempts=item.attempts, error=error)


def apply_result(
    state: NotifierState,
    delivery: Delivery,
    result: SendResult,
    config: NotifierConfig,
    now: datetime,
) -> list[Transition]:
    """Record the outcome of a send.

    On success, every step of the delivery is removed from the queue and entered in the ledger as ``SENT``; with
    ``latest_only`` the earlier queued steps of the same event and recipient become superseded; the recipient's own
    queued notices of that event are dropped (fallback notices are kept). A delivered notice is simply removed. On
    failure, every item gets ``attempts`` incremented and the error recorded, and stays queued for the next pass. An
    item of another recipient is never touched.

    Args:
        state (NotifierState): The state, changed in place.
        delivery (Delivery): The delivery that was sent.
        result (SendResult): Its outcome.
        config (NotifierConfig): The configuration.
        now (datetime): The current time.

    Returns:
        list[Transition]: What happened, in order.

    """
    if result.ok:
        return _apply_success(state, delivery, config, now)
    error = (result.error or "").strip()[:STATE_MAX_LEN] or "Unknown error"
    transitions: list[Transition] = []
    for key in delivery.step_keys:
        item = state.pending.get(key)
        if item is not None:
            transitions.append(_fail(state, item, error, now))
    for key in delivery.notice_keys:
        notice = state.missed.get(key)
        if notice is not None:
            transitions.append(_fail(state, notice, error, now))
    return transitions


def purge_ledger(state: NotifierState, now: datetime) -> None:
    """Forget the ledger entries that are past their retention.

    Args:
        state (NotifierState): The state, changed in place.
        now (datetime): The current time.

    """
    for key, entry in list(state.ledger.items()):
        if now >= entry.purge_after:
            del state.ledger[key]


def clear_queue(state: NotifierState, config: NotifierConfig, now: datetime) -> int:  # noqa: ARG001
    """Empty the queue: cancel every pending step and drop every "missed" notice.

    A cleared step is entered in the ledger as ``DISMISSED``, so it is not queued again.

    Args:
        state (NotifierState): The state, changed in place.
        config (NotifierConfig): The configuration (not used today; kept for symmetry with the other functions).
        now (datetime): The current time.

    Returns:
        int: The number of pending steps and notices removed.

    """
    count = len(state.pending) + len(state.missed)
    for key, item in state.pending.items():
        _ledger_put(state, key, Outcome.DISMISSED, now, item.expire_at)
    state.pending.clear()
    state.missed.clear()
    return count


def forget(state: NotifierState, event_key: str, step_id: str, recipient: str | None) -> int:
    """Remove the ledger entries of a step, so that the next pass can queue it again if it is still due.

    Args:
        state (NotifierState): The state, changed in place.
        event_key (str): Key of the event.
        step_id (str): Identifier of the step.
        recipient (str | None): The recipient, or None for every recipient.

    Returns:
        int: The number of ledger entries removed.

    """
    removed = 0
    for key in list(state.ledger):
        if key[0] == event_key and key[1] == step_id and (recipient is None or key[2] == recipient):
            del state.ledger[key]
            removed += 1
    return removed
