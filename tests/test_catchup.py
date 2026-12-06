"""Tests of the state machine: reconcile, expiry, notices, deliveries, results and housekeeping."""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

from custom_components.calendar_nevermiss.catchup import (
    Delivery,
    SendResult,
    Transition,
    TransitionKind,
    apply_config,
    apply_result,
    clear_queue,
    forget,
    purge_ledger,
    reconcile,
    select_deliveries,
)
from custom_components.calendar_nevermiss.const import (
    LEDGER_RETENTION,
    STATE_MAX_LEN,
    CatchUp,
    KindMode,
    Outcome,
)
from custom_components.calendar_nevermiss.models import (
    AllDayRule,
    CalendarEventData,
    LedgerEntry,
    MissedNotice,
    NotifierConfig,
    NotifierState,
    PendingItem,
    ReminderRule,
    event_key,
)
from custom_components.calendar_nevermiss.planner import ReadWindow, build_steps
import pytest

from .helpers import CALENDAR, TZ, make_config, make_event

START = datetime(2027, 3, 10, 8, 0, tzinfo=UTC)  # 09:00 in Paris
EVENT = make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ), summary="Dentist")
KEY = event_key(CALENDAR, EVENT)
OTHER = make_event(datetime(2027, 3, 10, 14, 0, tzinfo=TZ), summary="Lunch")
OTHER_KEY = event_key(CALENDAR, OTHER)
WIDE = ReadWindow(start=START - timedelta(days=1), end=START + timedelta(days=1))
OK = SendResult(ok=True)
MISSED_EXPIRY = timedelta(hours=24)


def at(minutes: float) -> datetime:
    """Return the instant ``minutes`` after the start of the event."""
    return START + timedelta(minutes=minutes)


def pending(
    step_id: str,
    notify_minutes: float,
    recipient: str = "alice",
    *,
    event: CalendarEventData = EVENT,
    expiry: float = 30,
    **fields: Any,
) -> PendingItem:
    """Return a queued item of an event, due at a number of minutes from the start."""
    return PendingItem(
        event_key=event_key(CALENDAR, event),
        step_id=step_id,
        recipient=recipient,
        notify_at=at(notify_minutes),
        expire_at=at(notify_minutes + expiry),
        event=event,
        created_at=at(notify_minutes),
        **fields,
    )


def notice(
    recipient: str = "alice",
    *,
    step_id: str = "o0",
    is_fallback: bool = False,
    created: float = 30,
    event: CalendarEventData = EVENT,
    missed_by: tuple[str, ...] = (),
) -> MissedNotice:
    """Return a queued "missed" notice."""
    return MissedNotice(
        event_key=event_key(CALENDAR, event),
        step_id=step_id,
        recipient=recipient,
        event=event,
        created_at=at(created),
        expire_at=at(created) + MISSED_EXPIRY,
        is_fallback=is_fallback,
        missed_by=missed_by or (recipient,),
    )


def ledger(step_id: str, outcome: Outcome, recipient: str = "alice", *, event_key_: str = KEY) -> LedgerEntry:
    """Return a ledger entry."""
    return LedgerEntry(event_key_, step_id, recipient, outcome, at(0), at(0) + timedelta(days=9))


def state_with(
    *items: PendingItem | MissedNotice | LedgerEntry,
    last_scan_at: datetime | None = None,
) -> NotifierState:
    """Return a state holding the given items."""
    state = NotifierState.empty()
    state.last_scan_at = last_scan_at
    for item in items:
        if isinstance(item, PendingItem):
            state.pending[item.key] = item
        elif isinstance(item, MissedNotice):
            state.missed[item.key] = item
        else:
            state.ledger[(item.event_key, item.step_id, item.recipient)] = item
    return state


def run(
    state: NotifierState,
    now: datetime,
    config: NotifierConfig | None = None,
    events: Sequence[CalendarEventData] | None = (EVENT,),
    window: ReadWindow | None = WIDE,
) -> list[Transition]:
    """Plan the steps of events and reconcile the state at ``now``; ``events=None`` is a failed read."""
    config = config or make_config()
    steps = None if events is None else build_steps(events, config, TZ)
    return reconcile(state, steps, window, config, now)


def kinds(transitions: list[Transition]) -> list[tuple[str, str, str]]:
    """Return ``(kind, step id, recipient)`` of each transition."""
    return [(transition.kind.value, transition.step_id, transition.recipient) for transition in transitions]


# --- reconcile: adding due steps -------------------------------------------------------------------------------------


def test_reconcile_queues_the_steps_that_are_due() -> None:
    """A step is queued once its time has come; the others wait."""
    state = NotifierState.empty()

    transitions = run(state, at(-10))

    assert kinds(transitions) == [("added", "o-15", "alice")]
    item = state.pending[(KEY, "o-15", "alice")]
    assert (item.notify_at, item.expire_at, item.created_at) == (at(-15), at(15), at(-10))
    assert item.event is EVENT
    assert transitions[0].event_name == "Dentist"
    assert transitions[0].event_key == KEY


def test_reconcile_nothing_is_due_yet() -> None:
    """Before the first step nothing is queued."""
    state = NotifierState.empty()

    assert not run(state, at(-16))
    assert not state.pending


def test_reconcile_queues_one_item_per_recipient() -> None:
    """Every recipient has its own item for each due step."""
    state = NotifierState.empty()

    run(state, at(5), make_config(recipients=("alice", "bob")))

    assert set(state.pending) == {
        (KEY, "o-15", "alice"),
        (KEY, "o-15", "bob"),
        (KEY, "o0", "alice"),
        (KEY, "o0", "bob"),
    }


def test_reconcile_expiry_boundaries_when_adding() -> None:
    """A step is queued up to one second before its expiry, not at its expiry."""
    just_before = NotifierState.empty()
    at_expiry = NotifierState.empty()

    run(just_before, at(15) - timedelta(seconds=1))
    run(at_expiry, at(15))

    assert (KEY, "o-15", "alice") in just_before.pending
    assert (KEY, "o-15", "alice") not in at_expiry.pending


def test_reconcile_start_boundary_when_adding() -> None:
    """A step is queued from the very second it is due."""
    due = NotifierState.empty()
    early = NotifierState.empty()

    run(due, at(0))
    run(early, at(0) - timedelta(seconds=1))

    assert (KEY, "o0", "alice") in due.pending
    assert (KEY, "o0", "alice") not in early.pending


def test_reconcile_is_idempotent() -> None:
    """A second pass with the same data changes nothing."""
    state = NotifierState.empty()
    run(state, at(5))
    before = dict(state.pending)

    assert not run(state, at(6))
    assert state.pending == before


@pytest.mark.parametrize("outcome", [Outcome.SENT, Outcome.EXPIRED, Outcome.SUPERSEDED, Outcome.DISMISSED])
def test_reconcile_skips_a_step_found_in_the_ledger(outcome: Outcome) -> None:
    """A step that ended for the recipient, other than cancelled, is never queued again."""
    state = state_with(ledger("o-15", outcome), ledger("o0", outcome))

    assert not run(state, at(5))
    assert not state.pending
    assert state.ledger[(KEY, "o0", "alice")].outcome == outcome


def test_reconcile_requeues_a_cancelled_step_when_the_event_is_back() -> None:
    """A step cancelled because its event vanished is queued again if the event returns while the step is due."""
    state = state_with(ledger("o-15", Outcome.SENT), ledger("o0", Outcome.CANCELLED))

    transitions = run(state, at(5))

    assert kinds(transitions) == [("added", "o0", "alice")]
    assert list(state.pending) == [(KEY, "o0", "alice")]
    assert (KEY, "o0", "alice") not in state.ledger
    assert (KEY, "o-15", "alice") in state.ledger


@pytest.mark.parametrize("minutes", [-1, 30, 31])
def test_reconcile_leaves_a_cancelled_step_that_is_not_due(minutes: float) -> None:
    """A cancelled step stays in the ledger when it is not due yet, or its expiry has passed."""
    state = state_with(ledger("o-15", Outcome.SENT), ledger("o0", Outcome.CANCELLED))

    transitions = run(state, at(minutes))

    assert ("added", "o0", "alice") not in kinds(transitions)
    assert (KEY, "o0", "alice") not in state.pending
    assert state.ledger[(KEY, "o0", "alice")].outcome == Outcome.CANCELLED


def test_reconcile_cancel_then_event_back_round_trip() -> None:
    """A deleted event cancels its step, and the event coming back while it is still due queues it again."""
    state = NotifierState.empty()
    run(state, at(5))
    assert run(state, at(6), events=())
    assert not state.pending

    transitions = run(state, at(7))

    assert ("added", "o0", "alice") in kinds(transitions)
    assert (KEY, "o0", "alice") in state.pending
    assert (KEY, "o0", "alice") not in state.ledger


def test_reconcile_requeued_cancelled_step_is_superseded_by_a_later_delivered_step() -> None:
    """With ``latest_only`` a cancelled step that returns is superseded when a later step was delivered."""
    state = state_with(ledger("o-15", Outcome.CANCELLED), ledger("o0", Outcome.SENT))

    transitions = run(state, at(5))

    assert kinds(transitions) == [("superseded", "o-15", "alice")]
    assert state.ledger[(KEY, "o-15", "alice")].outcome == Outcome.SUPERSEDED
    assert not state.pending


def test_reconcile_refreshes_the_copy_of_a_queued_event() -> None:
    """A queued item takes the event and the expiry of the latest read, without any transition for it."""
    item = pending("o0", 0)
    state = state_with(item)
    edited = make_event(EVENT.start, EVENT.end, "Dentist", description="Moved to room 3")
    assert event_key(CALENDAR, edited) == KEY

    transitions = run(state, at(5), make_config(expiry_minutes=120), events=(edited,))

    assert state.pending[(KEY, "o0", "alice")] is item
    assert item.event is edited
    assert item.expire_at == at(120)
    assert [t.step_id for t in transitions] == ["o-15"]


# --- reconcile: latest_only and unseen steps -------------------------------------------------------------------------


def test_reconcile_latest_only_supersedes_a_step_before_a_delivered_one() -> None:
    """With ``latest_only`` a due step earlier than a delivered one is recorded as superseded, not queued."""
    state = state_with(ledger("o0", Outcome.SENT))

    transitions = run(state, at(5))

    assert kinds(transitions) == [("superseded", "o-15", "alice")]
    assert not state.pending
    entry = state.ledger[(KEY, "o-15", "alice")]
    assert entry.outcome == Outcome.SUPERSEDED
    assert entry.at == at(5)
    assert entry.purge_after == at(15) + LEDGER_RETENTION


def test_reconcile_all_queues_a_step_before_a_delivered_one() -> None:
    """With ``all`` the earlier due step is still sent."""
    state = state_with(ledger("o0", Outcome.SENT))

    transitions = run(state, at(5), make_config(catch_up=CatchUp.ALL))

    assert kinds(transitions) == [("added", "o-15", "alice")]


def test_reconcile_a_later_delivered_step_of_another_recipient_does_not_supersede() -> None:
    """Delivery is tracked per recipient."""
    state = state_with(ledger("o0", Outcome.SENT, "bob"))

    run(state, at(5), make_config(recipients=("alice", "bob")))

    assert (KEY, "o-15", "alice") in state.pending
    assert (KEY, "o-15", "bob") not in state.pending


def test_reconcile_an_earlier_delivered_step_does_not_supersede() -> None:
    """Only a step delivered after the due step replaces it."""
    state = state_with(ledger("o-15", Outcome.SENT))

    run(state, at(5))

    assert (KEY, "o0", "alice") in state.pending


def test_reconcile_supersede_order_of_all_day_steps() -> None:
    """For all-day steps ``d1`` comes before ``d0``."""
    event = make_event(date(2027, 3, 12), all_day=True)
    key = event_key(CALENDAR, event)
    day_before = datetime(2027, 3, 11, 7, 5, tzinfo=UTC)
    day_of = datetime(2027, 3, 12, 7, 5, tzinfo=UTC)
    delivered_d0 = state_with(ledger("d0", Outcome.SENT, event_key_=key))
    delivered_d1 = state_with(ledger("d1", Outcome.SENT, event_key_=key))

    superseded = run(delivered_d0, day_before, events=(event,), window=None)
    queued = run(delivered_d1, day_of, events=(event,), window=None)

    assert kinds(superseded) == [("superseded", "d1", "alice")]
    assert kinds(queued) == [("added", "d0", "alice")]


def test_reconcile_unreadable_step_id_counts_as_order_zero() -> None:
    """A delivered step with an unreadable identifier does not break the comparison."""
    state = state_with(ledger("x", Outcome.SENT), ledger("", Outcome.SENT))

    run(state, at(5))

    assert (KEY, "o0", "alice") in state.pending
    assert (KEY, "o-15", "alice") not in state.pending
    assert state.ledger[(KEY, "o-15", "alice")].outcome == Outcome.SUPERSEDED


@pytest.mark.parametrize(
    ("last_scan", "expected"),
    [
        (at(-60), ["o-15", "o0"]),
        (at(-14), ["o0"]),
        (at(-15), ["o0"]),
        (at(0), []),
        (at(10), []),
        (None, []),
    ],
)
def test_reconcile_steps_that_expired_unseen(last_scan: datetime | None, expected: list[str]) -> None:
    """A step that became due after the last scan and expired meanwhile is recorded as expired."""
    state = NotifierState.empty()
    state.last_scan_at = last_scan

    transitions = run(state, at(40))

    expired = [transition.step_id for transition in transitions if transition.kind == TransitionKind.EXPIRED]
    assert expired == expected
    assert all(state.ledger[(KEY, step_id, "alice")].outcome == Outcome.EXPIRED for step_id in expected)
    assert not state.pending


def test_reconcile_unseen_start_step_creates_a_notice() -> None:
    """The start step that expired unseen gives a notice naming the recipient, with its own lifetime."""
    state = state_with(last_scan_at=at(-60))

    transitions = run(state, at(40))

    assert kinds(transitions) == [
        ("expired", "o-15", "alice"),
        ("expired", "o0", "alice"),
        ("notice_created", "o0", "alice"),
    ]
    created = state.missed[(KEY, "o0", "alice")]
    assert (created.created_at, created.expire_at) == (at(40), at(40) + MISSED_EXPIRY)
    assert created.is_fallback is False
    assert created.missed_by == ("alice",)
    assert created.event is EVENT
    assert state.ledger[(KEY, "o0", "alice")].purge_after == at(30) + LEDGER_RETENTION


def test_reconcile_missed_expiry_follows_the_configuration() -> None:
    """The notice lives ``missed_expiry_minutes`` from its creation."""
    state = state_with(last_scan_at=at(-60))

    run(state, at(40), make_config(missed_expiry_minutes=120))

    assert state.missed[(KEY, "o0", "alice")].expire_at == at(40) + timedelta(hours=2)


def test_reconcile_unseen_start_step_without_notices_enabled() -> None:
    """With notices disabled the start step only expires."""
    state = state_with(last_scan_at=at(-60))

    transitions = run(state, at(40), make_config(missed_enabled=False))

    assert TransitionKind.NOTICE_CREATED not in {t.kind for t in transitions}
    assert not state.missed


def test_reconcile_unseen_start_step_after_a_later_step_was_delivered() -> None:
    """No notice is made when a later step already reached the recipient."""
    state = state_with(ledger("o30", Outcome.SENT), last_scan_at=at(-60))
    config = make_config(reminders=(ReminderRule(-15, "a"), ReminderRule(0, "b"), ReminderRule(30, "c")))

    run(state, at(120), config)

    assert (KEY, "o0", "alice") in state.ledger
    assert not state.missed


def test_reconcile_unseen_start_step_after_an_earlier_step_was_delivered() -> None:
    """An earlier delivered reminder does not prevent the notice."""
    state = state_with(ledger("o-15", Outcome.SENT), last_scan_at=at(-60))

    run(state, at(40))

    assert (KEY, "o0", "alice") in state.missed


def test_reconcile_unseen_all_day_start_step_creates_a_notice() -> None:
    """For an all-day event the notice comes from ``d0``, not from ``d1``."""
    event = make_event(date(2027, 3, 12), all_day=True)
    key = event_key(CALENDAR, event)
    now = datetime(2027, 3, 12, 12, 0, tzinfo=UTC)
    state = state_with(last_scan_at=datetime(2027, 3, 10, 12, 0, tzinfo=UTC))

    transitions = run(state, now, events=(event,), window=None)

    assert [t.step_id for t in transitions if t.kind == TransitionKind.EXPIRED] == ["d1", "d0"]
    assert list(state.missed) == [(key, "d0", "alice")]


def test_reconcile_notices_for_every_recipient_and_one_for_the_fallback() -> None:
    """Each recipient is told; a fallback recipient gets one notice naming all of them."""
    state = state_with(last_scan_at=at(-60))
    config = make_config(recipients=("alice", "bob"), fallback_recipients=("carol",))

    transitions = run(state, at(40), config)

    created = [(t.recipient) for t in transitions if t.kind == TransitionKind.NOTICE_CREATED]
    assert created == ["alice", "carol", "bob"]
    assert set(state.missed) == {(KEY, "o0", "alice"), (KEY, "o0", "bob"), (KEY, "o0", "carol")}
    fallback = state.missed[(KEY, "o0", "carol")]
    assert fallback.is_fallback is True
    assert fallback.missed_by == ("alice", "bob")
    assert state.missed[(KEY, "o0", "bob")].missed_by == ("bob",)
    assert state.missed[(KEY, "o0", "bob")].is_fallback is False


def test_reconcile_fallback_notice_is_not_duplicated_for_the_same_recipient() -> None:
    """A second pass with the notice still queued creates nothing and does not repeat a name."""
    state = state_with(pending("o0", 0, "alice"), notice("carol", is_fallback=True, missed_by=("alice",)))
    config = make_config(recipients=("alice",), fallback_recipients=("carol",))

    transitions = run(state, at(30), config, events=None)

    assert kinds(transitions) == [("expired", "o0", "alice"), ("notice_created", "o0", "alice")]
    assert state.missed[(KEY, "o0", "carol")].missed_by == ("alice",)


def test_reconcile_fallback_gets_a_new_notice_once_the_first_was_delivered() -> None:
    """When the fallback notice has been sent, a later missed start step makes a new one."""
    state = state_with(pending("o0", 0, "alice"), pending("o0", 5, "bob"))
    config = make_config(recipients=("alice", "bob"), fallback_recipients=("carol",))
    reconcile(state, None, None, config, at(30))
    first = state.missed[(KEY, "o0", "carol")]
    assert first.missed_by == ("alice",)
    delivery = Delivery("carol", (), ((KEY, "o0", "carol"),))
    apply_result(state, delivery, OK, config, at(31))

    transitions = reconcile(state, None, None, config, at(35))

    assert ("notice_created", "o0", "carol") in kinds(transitions)
    assert state.missed[(KEY, "o0", "carol")].missed_by == ("bob",)
    assert state.missed[(KEY, "o0", "carol")] is not first


def test_reconcile_keeps_a_notice_that_already_exists_for_the_recipient() -> None:
    """An existing notice of the recipient is not replaced."""
    existing = notice("alice", created=10)
    state = state_with(pending("o0", 0, "alice"), existing)

    transitions = reconcile(state, None, None, make_config(), at(30))

    assert ("notice_created", "o0", "alice") not in kinds(transitions)
    assert state.missed[(KEY, "o0", "alice")] is existing


# --- reconcile: expiry of queued items -------------------------------------------------------------------------------


def test_reconcile_queued_item_expiry_boundaries() -> None:
    """A queued item expires at its ``expire_at`` exactly, not a second before."""
    before = state_with(pending("o-15", -15))
    exactly = state_with(pending("o-15", -15))

    assert not reconcile(before, None, None, make_config(), at(15) - timedelta(seconds=1))
    transitions = reconcile(exactly, None, None, make_config(), at(15))

    assert (KEY, "o-15", "alice") in before.pending
    assert kinds(transitions) == [("expired", "o-15", "alice")]
    assert not exactly.pending
    entry = exactly.ledger[(KEY, "o-15", "alice")]
    assert (entry.outcome, entry.at, entry.purge_after) == (Outcome.EXPIRED, at(15), at(15) + LEDGER_RETENTION)


def test_reconcile_non_start_expiry_makes_no_notice() -> None:
    """Only the start step produces a notice."""
    state = state_with(pending("o-15", -15), pending("o30", 30))
    config = make_config(reminders=(ReminderRule(-15, "a"), ReminderRule(30, "b")), fallback_recipients=("carol",))

    reconcile(state, None, None, config, at(100))

    assert not state.missed
    assert not state.pending


def test_reconcile_start_expiry_makes_a_notice() -> None:
    """The start step expiring in the queue creates the notice."""
    state = state_with(pending("o0", 0))

    transitions = reconcile(state, None, None, make_config(), at(30))

    assert kinds(transitions) == [("expired", "o0", "alice"), ("notice_created", "o0", "alice")]
    assert state.missed[(KEY, "o0", "alice")].created_at == at(30)


def test_reconcile_start_expiry_even_if_an_earlier_reminder_was_delivered() -> None:
    """A delivered earlier reminder does not cancel the notice of the missed start."""
    state = state_with(pending("o0", 0), ledger("o-15", Outcome.SENT))

    reconcile(state, None, None, make_config(), at(30))

    assert (KEY, "o0", "alice") in state.missed


def test_reconcile_start_expiry_after_a_later_step_was_delivered() -> None:
    """No notice when a later step was delivered to the recipient."""
    state = state_with(pending("o0", 0), ledger("o30", Outcome.SENT))

    reconcile(state, None, None, make_config(), at(30))

    assert not state.missed


def test_reconcile_start_expiry_without_notices_enabled() -> None:
    """With notices disabled the start step only expires."""
    state = state_with(pending("o0", 0))

    reconcile(state, None, None, make_config(missed_enabled=False), at(30))

    assert not state.missed
    assert state.ledger[(KEY, "o0", "alice")].outcome == Outcome.EXPIRED


def test_reconcile_notice_expiry_boundaries() -> None:
    """A notice expires at its ``expire_at`` exactly."""
    item = notice("alice", created=30)
    just_before = state_with(item)
    exactly = state_with(item)
    expire_at = item.expire_at

    assert not reconcile(just_before, None, None, make_config(), expire_at - timedelta(seconds=1))
    transitions = reconcile(exactly, None, None, make_config(), expire_at)

    assert (KEY, "o0", "alice") in just_before.missed
    assert not exactly.missed
    assert kinds(transitions) == [("notice_expired", "o0", "alice")]
    assert transitions[0].is_notice is True
    assert transitions[0].event_name == "Dentist"


# --- reconcile: cancellation and failed reads ------------------------------------------------------------------------


def test_reconcile_cancels_the_steps_of_a_deleted_event() -> None:
    """A queued item whose event is gone from a successful read is cancelled and recorded."""
    state = state_with(pending("o0", 0))

    transitions = run(state, at(5), events=())

    assert kinds(transitions) == [("cancelled", "o0", "alice")]
    assert not state.pending
    entry = state.ledger[(KEY, "o0", "alice")]
    assert (entry.outcome, entry.at, entry.purge_after) == (Outcome.CANCELLED, at(5), at(30) + LEDGER_RETENTION)


def test_reconcile_cancels_the_steps_of_a_moved_event() -> None:
    """A moved event has a new key: its old queued steps are cancelled and the new ones planned."""
    state = state_with(pending("o0", 0))
    moved = make_event(EVENT.start + timedelta(hours=3), summary="Dentist")

    transitions = run(state, at(5), events=(moved,))

    assert kinds(transitions) == [("cancelled", "o0", "alice")]
    assert not state.pending


def test_reconcile_cancels_a_step_whose_rule_was_removed() -> None:
    """A queued step that is no longer planned for a still existing event is cancelled."""
    state = state_with(pending("o-15", -15), pending("o0", 0))

    transitions = run(state, at(5), make_config(reminders=(ReminderRule(0, "start"),)))

    assert kinds(transitions) == [("cancelled", "o-15", "alice")]
    assert list(state.pending) == [(KEY, "o0", "alice")]


def test_reconcile_does_not_cancel_an_event_outside_the_window() -> None:
    """An event the window does not cover is not known to be gone."""
    state = state_with(pending("o0", 0))
    far_window = ReadWindow(start=at(1000), end=at(2000))

    transitions = run(state, at(5), events=(), window=far_window)

    assert not transitions
    assert (KEY, "o0", "alice") in state.pending


def test_reconcile_without_a_window_cancels_nothing() -> None:
    """Steps without a window never cancel."""
    state = state_with(pending("o0", 0))

    assert not run(state, at(5), events=(), window=None)
    assert (KEY, "o0", "alice") in state.pending


def test_reconcile_failed_read_adds_and_cancels_nothing() -> None:
    """With ``steps=None`` nothing is queued or cancelled, but the items still expire."""
    state = state_with(pending("o-15", -15), pending("o0", 0), last_scan_at=at(-60))

    transitions = run(state, at(20), events=None)

    assert kinds(transitions) == [("expired", "o-15", "alice")]
    assert list(state.pending) == [(KEY, "o0", "alice")]


def test_reconcile_failed_read_does_not_queue_due_steps() -> None:
    """A failed read queues nothing, even for steps that are due."""
    state = NotifierState.empty()

    assert not run(state, at(5), events=None)
    assert not state.pending


def test_reconcile_failed_read_still_expires_notices() -> None:
    """A notice expires on time even when the calendar cannot be read."""
    short_lived = notice("alice", created=0)
    short_lived.expire_at = at(60)
    state = state_with(short_lived)

    transitions = run(state, at(61), events=None)

    assert kinds(transitions) == [("notice_expired", "o0", "alice")]


# --- select_deliveries -----------------------------------------------------------------------------------------------


def _step_keys(deliveries: list[Delivery]) -> list[tuple[str, tuple[Any, ...], tuple[Any, ...]]]:
    """Return ``(recipient, step steps, notice steps)`` of each delivery."""
    return [
        (
            delivery.recipient,
            tuple(key[1] for key in delivery.step_keys),
            tuple(key[1] for key in delivery.notice_keys),
        )
        for delivery in deliveries
    ]


def test_select_latest_only_sends_the_latest_due_step() -> None:
    """With ``latest_only`` the earlier due steps of an event are held."""
    state = state_with(pending("o-15", -15), pending("o0", 0))

    deliveries = select_deliveries(state, make_config(), at(5))

    assert deliveries == [Delivery("alice", ((KEY, "o0", "alice"),), ())]
    assert len(state.pending) == 2


def test_select_latest_only_does_not_depend_on_the_order_of_the_queue() -> None:
    """The latest step is chosen whether it is queued before or after the earlier ones."""
    later_first = state_with(pending("o0", 0), pending("o-15", -15))
    earlier_first = state_with(pending("o-15", -15), pending("o0", 0))

    for state in (later_first, earlier_first):
        assert select_deliveries(state, make_config(), at(5)) == [Delivery("alice", ((KEY, "o0", "alice"),), ())]


def test_select_latest_only_is_per_event_and_per_recipient() -> None:
    """The latest due step is chosen for each event and recipient."""
    state = state_with(
        pending("o-15", -15),
        pending("o0", 0),
        pending("o0", 0, event=OTHER),
        pending("o-15", -15, "bob"),
        pending("o0", 0, "bob"),
    )
    config = make_config(recipients=("alice", "bob"))

    deliveries = select_deliveries(state, config, at(5))

    assert sorted(delivery.step_keys for delivery in deliveries) == sorted(
        [((KEY, "o0", "alice"),), ((OTHER_KEY, "o0", "alice"),), ((KEY, "o0", "bob"),)]
    )
    assert [delivery.recipient for delivery in deliveries] == ["alice", "alice", "bob"]


def test_select_all_sends_every_due_step_in_order() -> None:
    """With ``all`` every due step is attempted, oldest first."""
    state = state_with(pending("o0", 0), pending("o-15", -15))

    deliveries = select_deliveries(state, make_config(catch_up=CatchUp.ALL), at(5))

    assert _step_keys(deliveries) == [("alice", ("o-15",), ()), ("alice", ("o0",), ())]


def test_select_ignores_steps_not_due_or_expired() -> None:
    """A step is selected from its ``notify_at`` up to one second before its ``expire_at``."""
    state = state_with(pending("o0", 0))
    config = make_config()

    assert not select_deliveries(state, config, at(0) - timedelta(seconds=1))
    assert select_deliveries(state, config, at(0))
    assert select_deliveries(state, config, at(30) - timedelta(seconds=1))
    assert not select_deliveries(state, config, at(30))


def test_select_orders_by_notify_time_then_step_then_event() -> None:
    """Ties on the time are broken by the order of the step, then by the event key."""
    first = pending("o30", 0)
    second = pending("o0", 0)
    state = state_with(first, second)

    deliveries = select_deliveries(state, make_config(catch_up=CatchUp.ALL), at(5))

    assert _step_keys(deliveries) == [("alice", ("o0",), ()), ("alice", ("o30",), ())]


def test_select_orders_recipients_as_configured_then_fallbacks_then_unknown() -> None:
    """Deliveries follow the order of the recipients, then the fallback recipients, then any other name by alphabet."""
    state = state_with(
        pending("o0", 0, "zed"),
        pending("o0", 0, "bob"),
        pending("o0", 0, "alice"),
        pending("o0", 0, "yan"),
        notice("carol", is_fallback=True, created=0),
    )
    config = make_config(recipients=("bob", "alice"), fallback_recipients=("carol",))

    deliveries = select_deliveries(state, config, at(10))

    assert [delivery.recipient for delivery in deliveries] == ["bob", "alice", "carol", "yan", "zed"]


def test_select_notices_are_due_between_creation_and_expiry() -> None:
    """A notice is selected from its creation up to one second before its expiry."""
    item = notice("alice", created=30)
    state = state_with(item)
    config = make_config()

    assert not select_deliveries(state, config, at(30) - timedelta(seconds=1))
    assert _step_keys(select_deliveries(state, config, at(30))) == [("alice", (), ("o0",))]
    assert select_deliveries(state, config, item.expire_at - timedelta(seconds=1))
    assert not select_deliveries(state, config, item.expire_at)


def test_select_without_grouping_gives_one_delivery_per_step_and_one_for_the_notices() -> None:
    """Each step is its own message; the notices of a recipient make one more, after the steps."""
    state = state_with(
        pending("o-15", -15),
        pending("o0", 0, event=OTHER, expiry=1000),
        notice("alice", created=0),
        notice("alice", event=OTHER, created=1),
    )
    config = make_config(catch_up=CatchUp.ALL)

    deliveries = select_deliveries(state, config, at(10))

    assert [(d.recipient, len(d.step_keys), len(d.notice_keys)) for d in deliveries] == [
        ("alice", 1, 0),
        ("alice", 1, 0),
        ("alice", 0, 2),
    ]
    assert deliveries[2].notice_keys == ((KEY, "o0", "alice"), (OTHER_KEY, "o0", "alice"))


def test_select_with_grouping_gives_one_delivery_per_recipient() -> None:
    """With grouping a recipient gets all its steps and notices in one delivery."""
    state = state_with(
        pending("o-15", -15),
        pending("o0", 0, event=OTHER, expiry=1000),
        pending("o0", 0, "bob"),
        notice("alice", created=0),
    )
    config = make_config(group=True, catch_up=CatchUp.ALL, recipients=("alice", "bob"))

    deliveries = select_deliveries(state, config, at(10))

    assert [(d.recipient, len(d.step_keys), len(d.notice_keys)) for d in deliveries] == [("alice", 2, 1), ("bob", 1, 0)]


def test_select_notice_only_recipient_with_grouping() -> None:
    """A fallback recipient with only a notice gets a delivery without steps."""
    state = state_with(notice("carol", is_fallback=True))
    config = make_config(group=True, fallback_recipients=("carol",))

    assert _step_keys(select_deliveries(state, config, at(31))) == [("carol", (), ("o0",))]


def _notice_case(state: NotifierState, *, group: bool, catch_up: CatchUp, now: datetime) -> list[Delivery]:
    """Return the deliveries of a state for a grouping and a catch-up mode."""
    config = make_config(group=group, catch_up=catch_up, fallback_recipients=("carol",))
    return select_deliveries(state, config, now)


@pytest.mark.parametrize("catch_up", [CatchUp.LATEST_ONLY, CatchUp.ALL])
@pytest.mark.parametrize("group", [False, True])
def test_select_skips_the_own_notice_when_a_later_step_is_selected(group: bool, catch_up: CatchUp) -> None:
    """A recipient that gets a later step of the event in the same pass does not also get its own earlier notice."""
    state = state_with(pending("o30", 30), notice("alice", step_id="o0", created=10))

    deliveries = _notice_case(state, group=group, catch_up=catch_up, now=at(35))

    assert _step_keys(deliveries) == [("alice", ("o30",), ())]
    assert (KEY, "o0", "alice") in state.missed


@pytest.mark.parametrize("catch_up", [CatchUp.LATEST_ONLY, CatchUp.ALL])
def test_select_skips_the_own_notice_when_one_of_several_steps_is_later(catch_up: CatchUp) -> None:
    """The notice is skipped when any selected step of the event is later than its step, even if others are earlier."""
    state = state_with(pending("o-15", -15, expiry=60), pending("o15", 15), notice("alice", step_id="o0", created=10))

    deliveries = _notice_case(state, group=False, catch_up=catch_up, now=at(20))

    assert all(not delivery.notice_keys for delivery in deliveries)
    assert (KEY, "o15", "alice") in deliveries[-1].step_keys


@pytest.mark.parametrize("catch_up", [CatchUp.LATEST_ONLY, CatchUp.ALL])
def test_select_keeps_the_notice_when_the_due_step_is_earlier(catch_up: CatchUp) -> None:
    """A due step earlier than the notice's step does not hide the notice (ungrouped: two deliveries)."""
    state = state_with(pending("o0", 0, expiry=60), notice("alice", step_id="o30", created=10))

    deliveries = _notice_case(state, group=False, catch_up=catch_up, now=at(20))

    assert _step_keys(deliveries) == [("alice", ("o0",), ()), ("alice", (), ("o30",))]


@pytest.mark.parametrize("catch_up", [CatchUp.LATEST_ONLY, CatchUp.ALL])
def test_select_keeps_the_notice_when_the_due_step_is_earlier_grouped(catch_up: CatchUp) -> None:
    """With grouping the earlier step and the notice travel in the same delivery."""
    state = state_with(pending("o0", 0, expiry=60), notice("alice", step_id="o30", created=10))

    deliveries = _notice_case(state, group=True, catch_up=catch_up, now=at(20))

    assert _step_keys(deliveries) == [("alice", ("o0",), ("o30",))]


def test_select_keeps_the_notice_of_the_same_step() -> None:
    """A step and a notice of the same step id are both attempted."""
    state = state_with(pending("o0", 0, expiry=60), notice("alice", step_id="o0", created=10))

    deliveries = _notice_case(state, group=True, catch_up=CatchUp.LATEST_ONLY, now=at(20))

    assert _step_keys(deliveries) == [("alice", ("o0",), ("o0",))]


@pytest.mark.parametrize("group", [False, True])
def test_select_keeps_a_fallback_notice_when_a_later_step_is_selected(group: bool) -> None:
    """A fallback notice is always attempted, even when the same name gets a later step of the event."""
    state = state_with(pending("o30", 30, "carol"), notice("carol", step_id="o0", is_fallback=True, created=10))

    deliveries = _notice_case(state, group=group, catch_up=CatchUp.LATEST_ONLY, now=at(35))

    assert [key for delivery in deliveries for key in delivery.notice_keys] == [(KEY, "o0", "carol")]


def test_select_skips_only_the_notice_of_the_recipient_that_gets_the_later_step() -> None:
    """Another recipient's notice, or another event's notice, is not affected by a later step."""
    state = state_with(
        pending("o30", 30),
        notice("alice", step_id="o0", created=10),
        notice("alice", step_id="o0", created=10, event=OTHER),
        notice("bob", step_id="o0", created=10),
    )
    config = make_config(recipients=("alice", "bob"))

    deliveries = select_deliveries(state, config, at(35))

    assert sorted(key for delivery in deliveries for key in delivery.notice_keys) == sorted(
        [(OTHER_KEY, "o0", "alice"), (KEY, "o0", "bob")]
    )


def test_select_nothing() -> None:
    """An empty state gives no delivery."""
    assert not select_deliveries(NotifierState.empty(), make_config(), at(0))


# --- apply_result: success -------------------------------------------------------------------------------------------


def test_apply_success_removes_the_step_and_records_it() -> None:
    """A delivered step leaves the queue, enters the ledger as sent and becomes the last success."""
    state = state_with(pending("o0", 0, attempts=2))
    delivery = Delivery("alice", ((KEY, "o0", "alice"),), ())

    transitions = apply_result(state, delivery, OK, make_config(), at(3))

    assert not state.pending
    assert kinds(transitions) == [("sent", "o0", "alice")]
    assert transitions[0].attempts == 3
    assert transitions[0].is_notice is False
    entry = state.ledger[(KEY, "o0", "alice")]
    assert (entry.outcome, entry.at, entry.purge_after) == (Outcome.SENT, at(3), at(30) + LEDGER_RETENTION)
    success = state.last_success
    assert success is not None
    assert (success.at, success.recipient, success.step_id, success.event_key, success.event_name) == (
        at(3),
        "alice",
        "o0",
        KEY,
        "Dentist",
    )


def test_apply_success_latest_only_supersedes_earlier_queued_steps() -> None:
    """With ``latest_only`` the earlier queued steps of the event and recipient become superseded."""
    state = state_with(
        pending("o-15", -15),
        pending("o0", 0),
        pending("o-15", -15, "bob"),
        pending("o-15", 225, event=OTHER),
    )
    delivery = Delivery("alice", ((KEY, "o0", "alice"),), ())

    transitions = apply_result(state, delivery, OK, make_config(recipients=("alice", "bob")), at(3))

    assert kinds(transitions) == [("sent", "o0", "alice"), ("superseded", "o-15", "alice")]
    assert state.ledger[(KEY, "o-15", "alice")].outcome == Outcome.SUPERSEDED
    assert set(state.pending) == {(KEY, "o-15", "bob"), (OTHER_KEY, "o-15", "alice")}


def test_apply_success_all_keeps_earlier_queued_steps() -> None:
    """With ``all`` the earlier queued steps stay queued."""
    state = state_with(pending("o-15", -15), pending("o0", 0))
    delivery = Delivery("alice", ((KEY, "o0", "alice"),), ())

    transitions = apply_result(state, delivery, OK, make_config(catch_up=CatchUp.ALL), at(3))

    assert kinds(transitions) == [("sent", "o0", "alice")]
    assert list(state.pending) == [(KEY, "o-15", "alice")]


def test_apply_success_does_not_supersede_later_steps() -> None:
    """A step later than the delivered one stays queued."""
    state = state_with(pending("o-15", -15), pending("o0", 0))
    delivery = Delivery("alice", ((KEY, "o-15", "alice"),), ())

    apply_result(state, delivery, OK, make_config(), at(3))

    assert list(state.pending) == [(KEY, "o0", "alice")]


def test_apply_success_drops_the_own_notices_but_not_the_fallback_ones() -> None:
    """A delivered step makes the recipient's own queued notice of the event useless; fallback notices are kept."""
    state = state_with(
        pending("o30", 30),
        notice("alice"),
        notice("alice", event=OTHER),
        notice("carol", is_fallback=True, missed_by=("alice",)),
        notice("bob"),
    )
    delivery = Delivery("alice", ((KEY, "o30", "alice"),), ())
    config = make_config(recipients=("alice", "bob"), fallback_recipients=("carol",))

    transitions = apply_result(state, delivery, OK, config, at(31))

    assert kinds(transitions) == [("sent", "o30", "alice"), ("notice_dropped", "o0", "alice")]
    assert set(state.missed) == {(OTHER_KEY, "o0", "alice"), (KEY, "o0", "carol"), (KEY, "o0", "bob")}


def test_apply_success_leaves_a_notice_of_a_later_step_alone() -> None:
    """A delivered step does not drop the recipient's notice of a step that comes after it."""
    state = state_with(pending("o-15", -15), notice("alice", step_id="o0"))
    delivery = Delivery("alice", ((KEY, "o-15", "alice"),), ())

    transitions = apply_result(state, delivery, OK, make_config(), at(3))

    assert kinds(transitions) == [("sent", "o-15", "alice")]
    assert list(state.missed) == [(KEY, "o0", "alice")]


def test_apply_success_drops_a_notice_of_an_earlier_step() -> None:
    """A delivered step drops the recipient's notice of an earlier step."""
    state = state_with(pending("o15", 15), notice("alice", step_id="o0"))
    delivery = Delivery("alice", ((KEY, "o15", "alice"),), ())

    transitions = apply_result(state, delivery, OK, make_config(), at(16))

    assert kinds(transitions) == [("sent", "o15", "alice"), ("notice_dropped", "o0", "alice")]
    assert not state.missed


def test_apply_success_grouped_early_step_and_later_notice() -> None:
    """A grouped delivery of an early step and the notice of the start step sends both and drops nothing."""
    state = state_with(pending("o-15", -15), notice("alice", step_id="o0", created=0))
    delivery = Delivery("alice", ((KEY, "o-15", "alice"),), ((KEY, "o0", "alice"),))

    transitions = apply_result(state, delivery, OK, make_config(group=True), at(3))

    assert [(t.kind, t.step_id, t.is_notice) for t in transitions] == [
        (TransitionKind.SENT, "o-15", False),
        (TransitionKind.SENT, "o0", True),
    ]
    assert not state.missed
    assert not state.pending


def test_apply_success_skips_a_step_no_longer_queued() -> None:
    """A step that left the queue meanwhile (cancelled) is not recorded as sent."""
    state = NotifierState.empty()
    delivery = Delivery("alice", ((KEY, "o0", "alice"),), ((KEY, "o0", "alice"),))

    assert not apply_result(state, delivery, OK, make_config(), at(3))
    assert not state.ledger
    assert state.last_success is None


def test_apply_success_of_a_notice() -> None:
    """A delivered notice is removed; it does not enter the ledger."""
    state = state_with(notice("alice"))
    state.missed[(KEY, "o0", "alice")].attempts = 4
    delivery = Delivery("alice", (), ((KEY, "o0", "alice"),))

    transitions = apply_result(state, delivery, OK, make_config(), at(31))

    assert not state.missed
    assert not state.ledger
    assert state.last_success is None
    assert kinds(transitions) == [("sent", "o0", "alice")]
    assert transitions[0].is_notice is True
    assert transitions[0].attempts == 5


def test_apply_success_grouped_delivery() -> None:
    """A grouped delivery records every step and notice it carried."""
    state = state_with(pending("o-15", -15), pending("o0", 0), notice("alice", event=OTHER))
    delivery = Delivery(
        "alice",
        ((KEY, "o-15", "alice"), (KEY, "o0", "alice")),
        ((OTHER_KEY, "o0", "alice"),),
    )

    transitions = apply_result(state, delivery, OK, make_config(catch_up=CatchUp.ALL), at(3))

    assert [(t.kind, t.step_id, t.is_notice) for t in transitions] == [
        (TransitionKind.SENT, "o-15", False),
        (TransitionKind.SENT, "o0", False),
        (TransitionKind.SENT, "o0", True),
    ]
    assert not state.pending
    assert not state.missed
    assert set(state.ledger) == {(KEY, "o-15", "alice"), (KEY, "o0", "alice")}


# --- apply_result: failure -------------------------------------------------------------------------------------------


def test_apply_failure_keeps_the_step_and_counts_the_attempt() -> None:
    """A failed step stays queued with its attempts, last error and time; the state keeps the last error."""
    state = state_with(pending("o0", 0), pending("o0", 0, "bob"))
    delivery = Delivery("alice", ((KEY, "o0", "alice"),), ())

    transitions = apply_result(state, delivery, SendResult(ok=False, error="boom"), make_config(), at(2))

    item = state.pending[(KEY, "o0", "alice")]
    assert (item.attempts, item.last_error, item.last_attempt_at) == (1, "boom", at(2))
    other = state.pending[(KEY, "o0", "bob")]
    assert (other.attempts, other.last_error, other.last_attempt_at) == (0, None, None)
    assert kinds(transitions) == [("failed", "o0", "alice")]
    assert (transitions[0].attempts, transitions[0].error, transitions[0].is_notice) == (1, "boom", False)
    assert not state.ledger
    error = state.last_error
    assert error is not None
    assert (error.at, error.recipient, error.step_id, error.event_key, error.event_name, error.message) == (
        at(2),
        "alice",
        "o0",
        KEY,
        "Dentist",
        "boom",
    )


def test_apply_failure_counts_every_attempt() -> None:
    """Attempts add up over the retries."""
    state = state_with(pending("o0", 0))
    delivery = Delivery("alice", ((KEY, "o0", "alice"),), ())

    for minute in (1, 2, 3):
        transitions = apply_result(state, delivery, SendResult(ok=False, error=f"e{minute}"), make_config(), at(minute))

    assert transitions[0].attempts == 3
    item = state.pending[(KEY, "o0", "alice")]
    assert (item.attempts, item.last_error, item.last_attempt_at) == (3, "e3", at(3))


def test_apply_failure_then_success_counts_the_attempts() -> None:
    """The delivered transition counts the failed attempts and the successful one."""
    state = state_with(pending("o0", 0))
    delivery = Delivery("alice", ((KEY, "o0", "alice"),), ())
    apply_result(state, delivery, SendResult(ok=False, error="x"), make_config(), at(1))

    transitions = apply_result(state, delivery, OK, make_config(), at(2))

    assert transitions[0].attempts == 2


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (None, "Unknown error"),
        ("", "Unknown error"),
        ("   \n", "Unknown error"),
        ("  padded  ", "padded"),
        ("x" * 1000, "x" * STATE_MAX_LEN),
    ],
)
def test_apply_failure_error_message(error: str | None, expected: str) -> None:
    """The error is stripped, cut to the limit and never empty."""
    state = state_with(pending("o0", 0))
    delivery = Delivery("alice", ((KEY, "o0", "alice"),), ())

    transitions = apply_result(state, delivery, SendResult(ok=False, error=error), make_config(), at(1))

    assert transitions[0].error == expected
    assert state.pending[(KEY, "o0", "alice")].last_error == expected
    assert state.last_error is not None
    assert state.last_error.message == expected


def test_apply_failure_of_a_notice() -> None:
    """A failed notice stays queued and is reported as a notice."""
    state = state_with(notice("alice"))
    delivery = Delivery("alice", (), ((KEY, "o0", "alice"),))

    transitions = apply_result(state, delivery, SendResult(ok=False, error="boom"), make_config(), at(31))

    queued = state.missed[(KEY, "o0", "alice")]
    assert (queued.attempts, queued.last_error, queued.last_attempt_at) == (1, "boom", at(31))
    assert (transitions[0].kind, transitions[0].is_notice, transitions[0].attempts) == (TransitionKind.FAILED, True, 1)
    assert state.last_error is not None


def test_apply_failure_of_a_grouped_delivery_fails_every_item() -> None:
    """Every step and notice of a failed grouped delivery is counted as failed."""
    state = state_with(pending("o0", 0), pending("o0", 0, event=OTHER), notice("alice"))
    delivery = Delivery("alice", ((KEY, "o0", "alice"), (OTHER_KEY, "o0", "alice")), ((KEY, "o0", "alice"),))

    transitions = apply_result(state, delivery, SendResult(ok=False, error="boom"), make_config(), at(2))

    assert [t.kind for t in transitions] == [TransitionKind.FAILED] * 3
    assert [t.is_notice for t in transitions] == [False, False, True]


def test_apply_failure_of_an_item_no_longer_queued() -> None:
    """A failure for an item that left the queue changes nothing."""
    state = NotifierState.empty()
    delivery = Delivery("alice", ((KEY, "o0", "alice"),), ((KEY, "o0", "alice"),))

    assert not apply_result(state, delivery, SendResult(ok=False, error="x"), make_config(), at(2))
    assert state.last_error is None


def test_one_failing_recipient_is_never_resent_to_the_others() -> None:
    """After bob's send succeeds and alice's fails, the next pass selects only alice."""
    state = NotifierState.empty()
    config = make_config(recipients=("alice", "bob"))
    run(state, at(1), config)
    deliveries = select_deliveries(state, config, at(1))
    results = {"alice": SendResult(ok=False, error="down"), "bob": OK}
    for delivery in deliveries:
        apply_result(state, delivery, results[delivery.recipient], config, at(1))

    run(state, at(2), config)
    next_deliveries = select_deliveries(state, config, at(2))

    assert _step_keys(next_deliveries) == [("alice", ("o0",), ())]
    assert state.ledger[(KEY, "o0", "bob")].outcome == Outcome.SENT
    assert (KEY, "o0", "bob") not in state.pending


# --- apply_config ----------------------------------------------------------------------------------------------------


def test_apply_config_drops_what_the_configuration_no_longer_allows() -> None:
    """Pending items of a removed recipient or a removed rule, and notices of a removed recipient, are dropped."""
    state = state_with(
        pending("o0", 0, "alice"),
        pending("o0", 0, "bob"),
        pending("o-15", -15, "alice"),
        pending("o99", 0, "alice"),
        notice("alice"),
        notice("bob"),
        notice("carol", is_fallback=True),
        notice("dave", is_fallback=True),
    )
    config = make_config(recipients=("alice",), fallback_recipients=("carol",))

    apply_config(state, config)

    assert set(state.pending) == {(KEY, "o0", "alice"), (KEY, "o-15", "alice")}
    assert set(state.missed) == {(KEY, "o0", "alice"), (KEY, "o0", "carol")}
    assert not state.ledger


def test_apply_config_recipient_turned_fallback() -> None:
    """A fallback notice is kept for a fallback recipient only, a normal notice for a recipient only."""
    state = state_with(notice("bob"), notice("bob", step_id="o0", is_fallback=True, event=OTHER))

    apply_config(state, make_config(recipients=("alice",), fallback_recipients=("bob",)))

    assert list(state.missed) == [(OTHER_KEY, "o0", "bob")]


def test_apply_config_missed_disabled_empties_the_notices() -> None:
    """Turning the notices off drops every queued notice, own and fallback, and leaves the pending steps alone."""
    state = state_with(
        pending("o0", 0),
        pending("o-15", -15, "bob"),
        notice("alice"),
        notice("bob", event=OTHER),
        notice("carol", is_fallback=True),
    )
    config = make_config(recipients=("alice", "bob"), fallback_recipients=("carol",), missed_enabled=False)
    before = dict(state.pending)

    apply_config(state, config)

    assert not state.missed
    assert state.pending == before
    assert not state.ledger


def test_apply_config_missed_enabled_keeps_the_notices() -> None:
    """With the notices on, the notices of the current recipients stay."""
    state = state_with(pending("o0", 0), notice("alice"), notice("carol", is_fallback=True))
    config = make_config(fallback_recipients=("carol",), missed_enabled=True)

    apply_config(state, config)

    assert set(state.missed) == {(KEY, "o0", "alice"), (KEY, "o0", "carol")}
    assert list(state.pending) == [(KEY, "o0", "alice")]


@pytest.mark.parametrize(
    ("mode", "kept"),
    [(KindMode.NOTIFY, {"o0", "d1", "d0"}), (KindMode.IGNORE, {"o0"})],
)
def test_apply_config_all_day_mode(mode: KindMode, kept: set[str]) -> None:
    """All-day steps are kept only when all-day events are notified."""
    state = state_with(pending("o0", 0), pending("d1", 0), pending("d0", 0), pending("d2", 0))

    apply_config(state, make_config(all_day_mode=mode, all_day_reminders=(AllDayRule(1, "a"), AllDayRule(0, "b"))))

    assert {key[1] for key in state.pending} == kept


@pytest.mark.parametrize(
    ("mode", "kept"),
    [(KindMode.NOTIFY, {"o-15", "o0", "d0"}), (KindMode.IGNORE, {"d0"})],
)
def test_apply_config_timed_mode(mode: KindMode, kept: set[str]) -> None:
    """Timed steps are kept only when timed events are notified."""
    state = state_with(pending("o-15", -15), pending("o0", 0), pending("o99", 0), pending("d0", 0))
    config = make_config(timed_mode=mode, all_day_reminders=(AllDayRule(0, "b"),))

    apply_config(state, config)

    assert {key[1] for key in state.pending} == kept


def test_apply_config_both_kinds_ignored_drops_every_pending_step() -> None:
    """With both kinds ignored no step is allowed any more."""
    state = state_with(pending("o0", 0), pending("d0", 0, event=OTHER), pending("o-15", -15))

    apply_config(state, make_config(timed_mode=KindMode.IGNORE, all_day_mode=KindMode.IGNORE))

    assert not state.pending
    assert not state.ledger


def test_apply_config_ignored_kind_leaves_no_ledger_entry_and_keeps_the_other_kind() -> None:
    """Dropping the steps of an ignored kind records nothing, and the steps of the other kind stay queued."""
    all_day = make_event(date(2027, 3, 10), all_day=True, summary="Holiday")
    state = state_with(pending("o0", 0), pending("d0", 0, event=all_day), pending("d0", 0, "bob", event=all_day))
    config = make_config(recipients=("alice", "bob"), timed_mode=KindMode.IGNORE)

    apply_config(state, config)

    assert set(state.pending) == {
        (event_key(CALENDAR, all_day), "d0", "alice"),
        (event_key(CALENDAR, all_day), "d0", "bob"),
    }
    assert not state.ledger


ALL_DAY_EVENT = make_event(date(2027, 3, 10), all_day=True, summary="Holiday")


@pytest.mark.parametrize(
    ("changes", "kept"),
    [
        ({}, {"timed", "all_day"}),
        ({"timed_mode": KindMode.IGNORE}, {"all_day"}),
        ({"all_day_mode": KindMode.IGNORE}, {"timed"}),
        ({"timed_mode": KindMode.IGNORE, "all_day_mode": KindMode.IGNORE}, set()),
    ],
)
def test_apply_config_drops_the_queued_notices_of_an_ignored_kind(changes: dict[str, Any], kept: set[str]) -> None:
    """The queued "missed" notices of an ignored kind are dropped with its steps, own and fallback ones alike."""
    notices = {
        "timed": [notice("alice"), notice("carol", is_fallback=True)],
        "all_day": [
            notice("alice", step_id="d0", event=ALL_DAY_EVENT),
            notice("carol", step_id="d0", event=ALL_DAY_EVENT, is_fallback=True),
        ],
    }
    state = state_with(*(item for kind in notices.values() for item in kind))
    config = make_config(fallback_recipients=("carol",), **changes)

    apply_config(state, config)

    expected = {item.key for kind in kept for item in notices[kind]}
    assert set(state.missed) == expected
    assert not state.ledger


# --- clear_queue, forget, purge_ledger -------------------------------------------------------------------------------


def test_clear_queue() -> None:
    """Pending steps are dismissed in the ledger, notices are dropped, and the number removed is returned."""
    state = state_with(pending("o0", 0), pending("o-15", -15, "bob"), notice("alice"), ledger("o30", Outcome.SENT))

    removed = clear_queue(state, make_config(), at(5))

    assert removed == 3
    assert not state.pending
    assert not state.missed
    assert state.ledger[(KEY, "o0", "alice")].outcome == Outcome.DISMISSED
    assert state.ledger[(KEY, "o-15", "bob")].outcome == Outcome.DISMISSED
    assert state.ledger[(KEY, "o0", "alice")].at == at(5)
    assert state.ledger[(KEY, "o0", "alice")].purge_after == at(30) + LEDGER_RETENTION
    assert state.ledger[(KEY, "o30", "alice")].outcome == Outcome.SENT


def test_clear_queue_prevents_the_steps_from_coming_back() -> None:
    """After a clear, the next pass does not queue the dismissed steps again, even with the event still there."""
    state = NotifierState.empty()
    run(state, at(5))

    clear_queue(state, make_config(), at(5))
    transitions = run(state, at(6))

    assert not transitions
    assert not state.pending


def test_clear_queue_empty() -> None:
    """Clearing an empty queue removes nothing."""
    assert clear_queue(NotifierState.empty(), make_config(), at(0)) == 0


def test_forget() -> None:
    """The ledger entries of a step are removed so that it can be queued again."""
    state = state_with(
        ledger("o0", Outcome.SENT, "alice"),
        ledger("o0", Outcome.EXPIRED, "bob"),
        ledger("o-15", Outcome.SENT, "alice"),
        ledger("o0", Outcome.SENT, "alice", event_key_="other"),
    )

    assert forget(state, KEY, "o0", "alice") == 1
    assert set(state.ledger) == {(KEY, "o0", "bob"), (KEY, "o-15", "alice"), ("other", "o0", "alice")}
    assert forget(state, KEY, "o0", None) == 1
    assert set(state.ledger) == {(KEY, "o-15", "alice"), ("other", "o0", "alice")}
    assert forget(state, KEY, "o0", None) == 0
    assert forget(state, KEY, "o0", "alice") == 0


def test_forget_lets_the_step_be_queued_again() -> None:
    """After ``forget`` a step that is still due is queued by the next pass."""
    state = state_with(ledger("o0", Outcome.SENT))
    config = make_config(catch_up=CatchUp.ALL)

    assert ("added", "o0", "alice") not in kinds(run(state, at(5), config))
    forget(state, KEY, "o0", None)
    transitions = run(state, at(6), config)

    assert ("added", "o0", "alice") in kinds(transitions)


def test_purge_ledger_boundaries() -> None:
    """An entry is forgotten at its ``purge_after`` exactly, not a second before."""
    entry = ledger("o0", Outcome.SENT)
    state = state_with(entry, ledger("o-15", Outcome.SENT))
    purge_after = entry.purge_after

    purge_ledger(state, purge_after - timedelta(seconds=1))
    assert len(state.ledger) == 2

    purge_ledger(state, purge_after)
    assert not state.ledger


def test_purge_ledger_keeps_the_entries_still_inside_retention() -> None:
    """Only the entries past their retention are forgotten."""
    old = LedgerEntry(KEY, "o0", "alice", Outcome.SENT, at(0), at(0) + timedelta(days=1))
    recent = LedgerEntry(KEY, "o-15", "alice", Outcome.SENT, at(0), at(0) + timedelta(days=9))
    state = state_with(old, recent)

    purge_ledger(state, at(0) + timedelta(days=2))

    assert list(state.ledger) == [(KEY, "o-15", "alice")]


# --- scenarios -------------------------------------------------------------------------------------------------------


def test_scenario_retry_until_expiry_then_notice() -> None:
    """The start step fails every minute until it expires, then a notice is queued and delivered."""
    state = NotifierState.empty()
    config = make_config(fallback_recipients=("carol",))
    failing = SendResult(ok=False, error="down")

    for minute in range(30):
        run(state, at(minute), config)
        for delivery in select_deliveries(state, config, at(minute)):
            apply_result(state, delivery, failing, config, at(minute))
    item = state.pending[(KEY, "o0", "alice")]
    assert item.attempts >= 29

    transitions = run(state, at(30), config)

    assert ("notice_created", "o0", "alice") in kinds(transitions)
    assert ("notice_created", "o0", "carol") in kinds(transitions)
    assert (KEY, "o0", "alice") not in state.pending
    deliveries = select_deliveries(state, config, at(30))
    assert {delivery.recipient for delivery in deliveries} == {"alice", "carol"}
    for delivery in deliveries:
        apply_result(state, delivery, OK, config, at(30))
    assert not state.missed


def test_scenario_outage_with_latest_only_sends_one_message_per_event() -> None:
    """After an outage the due steps of a still running event give one message, not one per step."""
    state = state_with(last_scan_at=at(-60))

    run(state, at(5))
    deliveries = select_deliveries(state, make_config(), at(5))

    assert _step_keys(deliveries) == [("alice", ("o0",), ())]
    apply_result(state, deliveries[0], OK, make_config(), at(5))
    assert not state.pending
    assert state.ledger[(KEY, "o-15", "alice")].outcome == Outcome.SUPERSEDED
    assert state.ledger[(KEY, "o0", "alice")].outcome == Outcome.SENT
    assert not run(state, at(6))
