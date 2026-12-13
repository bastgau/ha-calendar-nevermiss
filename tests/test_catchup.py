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
    KindMode,
    Outcome,
)
from custom_components.calendar_nevermiss.models import (
    AllDayRule,
    CalendarEventData,
    LedgerEntry,
    NotifierConfig,
    NotifierState,
    ReminderRule,
    event_key,
)
from custom_components.calendar_nevermiss.planner import ReadWindow, build_steps
from custom_components.calendar_nevermiss.titles import TitleRules
import pytest

from .helpers import (
    CALENDAR,
    EVENT,
    KEY,
    START,
    TZ,
    after_start as at,
    ledger,
    make_config,
    make_event,
    notice,
    pending,
    state_with,
)

OTHER = make_event(datetime(2027, 3, 10, 14, 0, tzinfo=TZ), summary="Lunch")
OTHER_KEY = event_key(CALENDAR, OTHER)
WIDE = ReadWindow(start=START - timedelta(days=1), end=START + timedelta(days=1))
OK = SendResult(ok=True)
HIDING = TitleRules.from_options(["dentist"], "", [])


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


def test_reconcile_queues_one_item_per_recipient_for_the_steps_that_are_due() -> None:
    """A step is queued once its time has come, for every recipient; a second pass changes nothing."""
    state = NotifierState.empty()
    config = make_config(recipients=("alice", "bob"))

    assert not run(state, at(-16), config)
    transitions = run(state, at(-10), config)

    assert kinds(transitions) == [("added", "o-15", "alice"), ("added", "o-15", "bob")]
    item = state.pending[(KEY, "o-15", "alice")]
    assert (item.notify_at, item.expire_at, item.created_at, item.event) == (at(-15), at(15), at(-10), EVENT)
    assert (transitions[0].event_name, transitions[0].event_key) == ("Dentist", KEY)
    before = dict(state.pending)
    assert not run(state, at(-9), config)
    assert state.pending == before


@pytest.mark.parametrize(
    ("when", "queued"),
    [
        (at(0) - timedelta(seconds=1), False),
        (at(0), True),
        (at(15) - timedelta(seconds=1), True),
        (at(15), False),
    ],
    ids=["just_before_due", "due", "just_before_expiry", "expired"],
)
def test_reconcile_adds_a_step_from_its_time_up_to_its_expiry(when: datetime, queued: bool) -> None:
    """A step is queued from the second it is due up to one second before its expiry (here the step at -15, expiring at 15)."""
    state = NotifierState.empty()

    run(state, when, make_config(reminders=(ReminderRule(0, "start"),), expiry_minutes=15))

    assert ((KEY, "o0", "alice") in state.pending) is queued


@pytest.mark.parametrize("outcome", [Outcome.SENT, Outcome.EXPIRED, Outcome.SUPERSEDED, Outcome.DISMISSED])
def test_reconcile_skips_a_step_found_in_the_ledger(outcome: Outcome) -> None:
    """A step that ended for the recipient, other than cancelled, is never queued again."""
    state = state_with(ledger("o-15", outcome), ledger("o0", outcome))

    assert not run(state, at(5))
    assert not state.pending


def test_reconcile_requeues_a_cancelled_step_when_the_event_is_back() -> None:
    """A deleted event cancels its step; the event coming back while the step is still due queues it again."""
    state = NotifierState.empty()
    run(state, at(5))
    assert kinds(run(state, at(6), events=())) == [("cancelled", "o-15", "alice"), ("cancelled", "o0", "alice")]
    assert not state.pending

    transitions = run(state, at(7))

    assert kinds(transitions) == [("added", "o-15", "alice"), ("added", "o0", "alice")] or (
        "added",
        "o0",
        "alice",
    ) in kinds(transitions)
    assert (KEY, "o0", "alice") in state.pending
    assert (KEY, "o0", "alice") not in state.ledger


@pytest.mark.parametrize("minutes", [-1, 31])
def test_reconcile_leaves_a_cancelled_step_that_is_not_due(minutes: float) -> None:
    """A cancelled step stays in the ledger when it is not due yet, or when its expiry has passed."""
    state = state_with(ledger("o-15", Outcome.SENT), ledger("o0", Outcome.CANCELLED))

    run(state, at(minutes))

    assert (KEY, "o0", "alice") not in state.pending
    assert state.ledger[(KEY, "o0", "alice")].outcome == Outcome.CANCELLED


def test_reconcile_refreshes_the_copy_of_a_queued_event() -> None:
    """A queued item takes the event and the expiry of the latest read, without any transition for it."""
    item = pending("o0", 0)
    state = state_with(item)
    edited = make_event(EVENT.start, EVENT.end, "Dentist", description="Moved to room 3")

    transitions = run(state, at(5), make_config(expiry_minutes=120), events=(edited,))

    assert (state.pending[(KEY, "o0", "alice")] is item, item.event is edited, item.expire_at) == (True, True, at(120))
    assert [t.step_id for t in transitions] == ["o-15"]


# --- reconcile: the latest step only, and unseen steps ---------------------------------------------------------------


def test_reconcile_latest_only_supersedes_a_step_before_a_delivered_one() -> None:
    """A due step earlier than a delivered one is recorded as superseded, not queued; delivery is tracked per recipient."""
    state = state_with(ledger("o0", Outcome.SENT), ledger("o0", Outcome.SENT, "bob"))

    transitions = run(state, at(5), make_config(recipients=("alice", "bob", "carol")))

    assert kinds(transitions) == [
        ("superseded", "o-15", "alice"),
        ("superseded", "o-15", "bob"),
        ("added", "o-15", "carol"),
        ("added", "o0", "carol"),
    ]
    entry = state.ledger[(KEY, "o-15", "alice")]
    assert (entry.outcome, entry.at, entry.purge_after) == (Outcome.SUPERSEDED, at(5), at(15) + LEDGER_RETENTION)


def test_reconcile_an_earlier_delivered_step_does_not_supersede() -> None:
    """Only a step delivered after the due step replaces it."""
    state = state_with(ledger("o-15", Outcome.SENT))

    run(state, at(5))

    assert (KEY, "o0", "alice") in state.pending


def test_reconcile_supersede_order_of_all_day_steps() -> None:
    """For all-day steps ``d1`` comes before ``d0``."""
    event = make_event(date(2027, 3, 12), all_day=True)
    key = event_key(CALENDAR, event)
    delivered_d0 = state_with(ledger("d0", Outcome.SENT, event_key_=key))
    delivered_d1 = state_with(ledger("d1", Outcome.SENT, event_key_=key))

    superseded = run(delivered_d0, datetime(2027, 3, 11, 7, 5, tzinfo=UTC), events=(event,), window=None)
    queued = run(delivered_d1, datetime(2027, 3, 12, 7, 5, tzinfo=UTC), events=(event,), window=None)

    assert kinds(superseded) == [("superseded", "d1", "alice")]
    assert kinds(queued) == [("added", "d0", "alice")]


@pytest.mark.parametrize(
    ("last_scan", "expected"),
    [(at(-60), ["o-15", "o0"]), (at(-14), ["o0"]), (at(0), []), (None, [])],
    ids=["whole_outage", "after_the_first_step", "scan_at_the_start", "never_scanned"],
)
def test_reconcile_steps_that_expired_unseen(last_scan: datetime | None, expected: list[str]) -> None:
    """A step that became due after the last scan and expired meanwhile is recorded as expired."""
    state = state_with(last_scan_at=last_scan)

    transitions = run(state, at(40), make_config(missed_enabled=False))

    assert [t.step_id for t in transitions if t.kind == TransitionKind.EXPIRED] == expected
    assert all(state.ledger[(KEY, step_id, "alice")].outcome == Outcome.EXPIRED for step_id in expected)
    assert not state.pending


def test_reconcile_unseen_start_step_creates_a_notice() -> None:
    """The start step that expired unseen gives a notice naming the recipient, with the lifetime of the notices."""
    state = state_with(last_scan_at=at(-60))

    transitions = run(state, at(40), make_config(missed_expiry_minutes=120))

    assert kinds(transitions) == [
        ("expired", "o-15", "alice"),
        ("expired", "o0", "alice"),
        ("notice_created", "o0", "alice"),
    ]
    created = state.missed[(KEY, "o0", "alice")]
    assert (created.created_at, created.expire_at) == (at(40), at(40) + timedelta(hours=2))
    assert (created.is_fallback, created.missed_by, created.event) == (False, ("alice",), EVENT)


def test_reconcile_unseen_all_day_start_step_creates_a_notice() -> None:
    """For an all-day event the notice comes from ``d0``, not from ``d1``."""
    event = make_event(date(2027, 3, 12), all_day=True)
    state = state_with(last_scan_at=datetime(2027, 3, 10, 12, 0, tzinfo=UTC))

    transitions = run(state, datetime(2027, 3, 12, 12, 0, tzinfo=UTC), events=(event,), window=None)

    assert [t.step_id for t in transitions if t.kind == TransitionKind.EXPIRED] == ["d1", "d0"]
    assert list(state.missed) == [(event_key(CALENDAR, event), "d0", "alice")]


# --- reconcile: expiry of queued items and the missed notices --------------------------------------------------------

THREE_STEPS = make_config(reminders=(ReminderRule(-15, "a"), ReminderRule(0, "b"), ReminderRule(30, "c")))


@pytest.mark.parametrize(
    ("ledger_step", "config", "notice_made"),
    [
        (None, make_config(), True),
        ("o-15", make_config(), True),
        ("o30", THREE_STEPS, False),
        (None, make_config(missed_enabled=False), False),
    ],
    ids=["start_missed", "earlier_step_delivered", "later_step_delivered", "notices_disabled"],
)
def test_reconcile_a_start_step_expiring_makes_a_notice_unless(
    ledger_step: str | None, config: NotifierConfig, notice_made: bool
) -> None:
    """Only the start step expiring makes a notice, even after an earlier delivery; not after a later one or when disabled."""
    items = [pending("o0", 0)]
    if ledger_step:
        items.append(ledger(ledger_step, Outcome.SENT))
    state = state_with(*items)

    transitions = reconcile(state, None, None, config, at(30))

    assert ((KEY, "o0", "alice") in state.missed) is notice_made
    assert (("notice_created", "o0", "alice") in kinds(transitions)) is notice_made
    assert state.ledger[(KEY, "o0", "alice")].outcome == Outcome.EXPIRED


def test_reconcile_a_step_that_is_not_the_start_makes_no_notice() -> None:
    """Expiring reminders other than the start step never produce a notice."""
    state = state_with(pending("o-15", -15), pending("o30", 30))
    config = make_config(reminders=(ReminderRule(-15, "a"), ReminderRule(30, "b")), fallback_recipients=("carol",))

    reconcile(state, None, None, config, at(100))

    assert not state.missed
    assert not state.pending


def test_reconcile_notices_for_every_recipient_and_one_for_the_fallback() -> None:
    """Each recipient is told; a fallback recipient gets one notice naming all of them."""
    state = state_with(last_scan_at=at(-60))
    config = make_config(recipients=("alice", "bob"), fallback_recipients=("carol",))

    transitions = run(state, at(40), config)

    assert [t.recipient for t in transitions if t.kind == TransitionKind.NOTICE_CREATED] == ["alice", "carol", "bob"]
    fallback = state.missed[(KEY, "o0", "carol")]
    assert (fallback.is_fallback, fallback.missed_by) == (True, ("alice", "bob"))
    assert state.missed[(KEY, "o0", "bob")].missed_by == ("bob",)


def test_reconcile_fallback_notice_is_not_duplicated_but_renewed_once_delivered() -> None:
    """A queued fallback notice is completed, not repeated; once delivered, a later missed start makes a new one."""
    state = state_with(
        pending("o0", 0, "alice"), pending("o0", 5, "bob"), notice("carol", is_fallback=True, missed_by=("alice",))
    )
    config = make_config(recipients=("alice", "bob"), fallback_recipients=("carol",))

    reconcile(state, None, None, config, at(30))
    assert state.missed[(KEY, "o0", "carol")].missed_by == ("alice",)
    apply_result(state, Delivery("carol", (), ((KEY, "o0", "carol"),)), OK, at(31))
    transitions = reconcile(state, None, None, config, at(35))

    assert ("notice_created", "o0", "carol") in kinds(transitions)
    assert state.missed[(KEY, "o0", "carol")].missed_by == ("bob",)


@pytest.mark.parametrize(
    ("kind", "item", "expire_at"),
    [
        ("pending", pending("o-15", -15), at(15)),
        ("notice", notice("alice", created=30), notice("alice", created=30).expire_at),
    ],
)
def test_reconcile_expires_a_queued_item_at_its_expiry_exactly(kind: str, item: Any, expire_at: datetime) -> None:
    """A queued step or notice expires at its ``expire_at`` exactly, not a second before; a failed read does not matter."""
    queue = "pending" if kind == "pending" else "missed"
    before = state_with(item)
    exactly = state_with(item)

    assert not run(before, expire_at - timedelta(seconds=1), events=None)
    transitions = run(exactly, expire_at, events=None)

    assert (item.key in getattr(before, queue), not getattr(exactly, queue)) == (True, True)
    assert transitions[0].kind in {TransitionKind.EXPIRED, TransitionKind.NOTICE_EXPIRED}
    assert (transitions[0].is_notice, transitions[0].event_name) == (kind == "notice", "Dentist")
    if kind == "pending":
        entry = exactly.ledger[(KEY, "o-15", "alice")]
        assert (entry.outcome, entry.at, entry.purge_after) == (Outcome.EXPIRED, at(15), at(15) + LEDGER_RETENTION)


# --- reconcile: cancellation and failed reads ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("events", "config"),
    [
        ((), make_config()),
        ((make_event(EVENT.start + timedelta(hours=3), summary="Dentist"),), make_config()),
        ((EVENT,), make_config(reminders=(ReminderRule(-15, "a"),))),
        ((EVENT,), make_config(titles=HIDING)),
    ],
    ids=["deleted_event", "moved_event", "removed_rule", "hidden_event"],
)
def test_reconcile_cancels_a_step_that_is_no_longer_planned(
    events: tuple[CalendarEventData, ...], config: NotifierConfig
) -> None:
    """A queued step no longer planned (event gone, moved, rule removed or event hidden) is cancelled and recorded."""
    state = state_with(pending("o0", 0))

    transitions = run(state, at(5), config, events=events)

    assert [kind for kind in kinds(transitions) if kind[0] == "cancelled"] == [("cancelled", "o0", "alice")]
    assert (KEY, "o0", "alice") not in state.pending
    entry = state.ledger[(KEY, "o0", "alice")]
    assert (entry.outcome, entry.at, entry.purge_after) == (Outcome.CANCELLED, at(5), at(30) + LEDGER_RETENTION)


@pytest.mark.parametrize(
    ("events", "window"),
    [((), ReadWindow(start=at(1000), end=at(2000))), ((), None), (None, WIDE)],
    ids=["outside_the_window", "no_window", "failed_read"],
)
def test_reconcile_cancels_nothing_without_a_successful_read_of_the_event(
    events: tuple[CalendarEventData, ...] | None, window: ReadWindow | None
) -> None:
    """An event outside the window, a missing window or a failed read never cancels; a failed read queues nothing either."""
    state = state_with(pending("o0", 0))

    assert not run(state, at(5), events=events, window=window)
    assert (KEY, "o0", "alice") in state.pending
    assert not run(NotifierState.empty(), at(5), events=None)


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


@pytest.mark.parametrize("order", [(0, 1), (1, 0)], ids=["latest_first", "latest_last"])
def test_select_sends_only_the_latest_due_step_per_event_and_recipient(order: tuple[int, int]) -> None:
    """The earlier due steps of an event are held, whatever the order of the queue; it is decided per event and recipient."""
    steps = [pending("o0", 0), pending("o-15", -15)]
    state = state_with(
        *(steps[i] for i in order), pending("o0", 0, event=OTHER), pending("o-15", -15, "bob"), pending("o0", 0, "bob")
    )

    deliveries = select_deliveries(state, make_config(recipients=("alice", "bob")), at(5))

    assert sorted(delivery.step_keys for delivery in deliveries) == sorted(
        [((KEY, "o0", "alice"),), ((OTHER_KEY, "o0", "alice"),), ((KEY, "o0", "bob"),)]
    )
    assert len(state.pending) == 5


def test_select_a_step_is_due_from_its_time_up_to_its_expiry_and_a_notice_from_its_creation() -> None:
    """A step or notice is selected from its time up to one second before its expiry."""
    second = timedelta(seconds=1)
    step_state = state_with(pending("o0", 0))
    notice_item = notice("alice", created=30)
    notice_state = state_with(notice_item)
    config = make_config()

    assert [
        bool(select_deliveries(step_state, config, at(m) + d))
        for m, d in ((0, -second), (0, 0 * second), (30, -second), (30, 0 * second))
    ] == [False, True, True, False]
    assert [
        bool(select_deliveries(notice_state, config, when))
        for when in (at(30) - second, at(30), notice_item.expire_at - second, notice_item.expire_at)
    ] == [False, True, True, False]
    assert not select_deliveries(NotifierState.empty(), config, at(0))


def test_select_orders_deliveries() -> None:
    """Ties on the time go by step then event; recipients follow the configured order, then the fallbacks, then any other name."""
    ties = state_with(pending("o30", 0, event=OTHER), pending("o0", 0))
    assert _step_keys(select_deliveries(ties, make_config(), at(5))) == [
        ("alice", ("o0",), ()),
        ("alice", ("o30",), ()),
    ]

    state = state_with(
        pending("o0", 0, "zed"),
        pending("o0", 0, "bob"),
        pending("o0", 0, "alice"),
        pending("o0", 0, "yan"),
        notice("carol", is_fallback=True, created=0),
    )
    config = make_config(recipients=("bob", "alice"), fallback_recipients=("carol",))

    assert [d.recipient for d in select_deliveries(state, config, at(10))] == ["bob", "alice", "carol", "yan", "zed"]


def test_select_grouping() -> None:
    """Without grouping each step is a message and the notices of a recipient one more; with grouping, one per recipient."""
    state = state_with(
        pending("o-15", -15),
        pending("o0", 0, event=OTHER, expiry=1000),
        pending("o0", 0, "bob"),
        notice("alice", created=0),
        notice("alice", event=OTHER, created=1),
    )
    config = make_config(recipients=("alice", "bob"))

    plain = select_deliveries(state, config, at(10))
    grouped = select_deliveries(state, make_config(group=True, recipients=("alice", "bob")), at(10))

    assert [(d.recipient, len(d.step_keys), len(d.notice_keys)) for d in plain] == [
        ("alice", 1, 0),
        ("alice", 1, 0),
        ("alice", 0, 2),
        ("bob", 1, 0),
    ]
    assert [(d.recipient, len(d.step_keys), len(d.notice_keys)) for d in grouped] == [("alice", 2, 2), ("bob", 1, 0)]


@pytest.mark.parametrize("group", [False, True], ids=["ungrouped", "grouped"])
@pytest.mark.parametrize(
    ("items", "now", "notice_steps"),
    [
        ([pending("o30", 30), notice("alice", step_id="o0", created=10)], 35, []),
        ([pending("o-15", -15, expiry=60), pending("o15", 15), notice("alice", step_id="o0", created=10)], 20, []),
        ([pending("o0", 0, expiry=60), notice("alice", step_id="o30", created=10)], 20, ["o30"]),
        ([pending("o0", 0, expiry=60), notice("alice", step_id="o0", created=10)], 20, ["o0"]),
        ([pending("o30", 30, "carol"), notice("carol", step_id="o0", is_fallback=True, created=10)], 35, ["o0"]),
        ([pending("o30", 30), notice("alice", step_id="o0", created=10, event=OTHER)], 35, ["o0"]),
        ([pending("o30", 30), notice("bob", step_id="o0", created=10)], 35, ["o0"]),
    ],
    ids=[
        "later_step_hides_it",
        "one_of_several_is_later",
        "earlier_step_keeps_it",
        "same_step_keeps_it",
        "fallback_always_kept",
        "other_event_kept",
        "other_recipient_kept",
    ],
)
def test_select_skips_the_own_notice_only_when_a_later_step_of_the_event_is_selected(
    group: bool, items: list[Any], now: int, notice_steps: list[str]
) -> None:
    """A recipient that gets a later step of the event in the pass does not also get its own earlier notice."""
    config = make_config(group=group, recipients=("alice", "bob"), fallback_recipients=("carol",))

    deliveries = select_deliveries(state_with(*items), config, at(now))

    assert [key[1] for delivery in deliveries for key in delivery.notice_keys] == notice_steps


# --- apply_result: success -------------------------------------------------------------------------------------------


def test_apply_success_removes_the_step_and_records_it() -> None:
    """A delivered step leaves the queue, enters the ledger as sent and becomes the last success."""
    state = state_with(pending("o0", 0, attempts=2))

    transitions = apply_result(state, Delivery("alice", ((KEY, "o0", "alice"),), ()), OK, at(3))

    assert not state.pending
    assert kinds(transitions) == [("sent", "o0", "alice")]
    assert (transitions[0].attempts, transitions[0].is_notice) == (3, False)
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


def test_apply_success_supersedes_the_earlier_queued_steps_of_the_recipient_only() -> None:
    """The earlier queued steps of the event and recipient become superseded; later steps and other recipients stay queued."""
    state = state_with(
        pending("o-15", -15),
        pending("o0", 0),
        pending("o30", 30),
        pending("o-15", -15, "bob"),
        pending("o-15", 225, event=OTHER),
    )

    transitions = apply_result(state, Delivery("alice", ((KEY, "o0", "alice"),), ()), OK, at(3))

    assert kinds(transitions) == [("sent", "o0", "alice"), ("superseded", "o-15", "alice")]
    assert state.ledger[(KEY, "o-15", "alice")].outcome == Outcome.SUPERSEDED
    assert set(state.pending) == {(KEY, "o30", "alice"), (KEY, "o-15", "bob"), (OTHER_KEY, "o-15", "alice")}


def test_apply_success_drops_the_own_earlier_notices_but_not_the_fallback_ones() -> None:
    """A delivered step drops the recipient's earlier queued notice of the event; fallback and later-step notices stay."""
    state = state_with(
        pending("o30", 30),
        notice("alice"),
        notice("alice", step_id="o60"),
        notice("alice", event=OTHER),
        notice("carol", is_fallback=True, missed_by=("alice",)),
        notice("bob"),
    )

    transitions = apply_result(state, Delivery("alice", ((KEY, "o30", "alice"),), ()), OK, at(31))

    assert kinds(transitions) == [("sent", "o30", "alice"), ("notice_dropped", "o0", "alice")]
    assert set(state.missed) == {
        (KEY, "o60", "alice"),
        (OTHER_KEY, "o0", "alice"),
        (KEY, "o0", "carol"),
        (KEY, "o0", "bob"),
    }


def test_apply_success_of_a_grouped_delivery_records_every_step_and_notice() -> None:
    """A grouped delivery records the steps in the ledger and removes the notices."""
    state = state_with(pending("o-15", -15), pending("o0", 0), notice("alice", event=OTHER))
    delivery = Delivery("alice", ((KEY, "o-15", "alice"), (KEY, "o0", "alice")), ((OTHER_KEY, "o0", "alice"),))

    transitions = apply_result(state, delivery, OK, at(3))

    assert [(t.kind, t.step_id, t.is_notice) for t in transitions] == [
        (TransitionKind.SENT, "o-15", False),
        (TransitionKind.SENT, "o0", False),
        (TransitionKind.SENT, "o0", True),
    ]
    assert not state.pending
    assert set(state.ledger) == {(KEY, "o-15", "alice"), (KEY, "o0", "alice")}


def test_apply_success_of_a_notice_leaves_no_ledger_entry() -> None:
    """A delivered notice is removed; it does not enter the ledger nor become the last success."""
    state = state_with(notice("alice"))
    state.missed[(KEY, "o0", "alice")].attempts = 4

    transitions = apply_result(state, Delivery("alice", (), ((KEY, "o0", "alice"),)), OK, at(31))

    assert not state.missed
    assert not state.ledger
    assert state.last_success is None
    assert (kinds(transitions), transitions[0].is_notice, transitions[0].attempts) == (
        [("sent", "o0", "alice")],
        True,
        5,
    )


@pytest.mark.parametrize("result", [OK, SendResult(ok=False, error="x")], ids=["success", "failure"])
def test_apply_result_of_an_item_no_longer_queued_changes_nothing(result: SendResult) -> None:
    """An item that left the queue meanwhile (cancelled) is neither recorded as sent nor as failed."""
    state = NotifierState.empty()
    delivery = Delivery("alice", ((KEY, "o0", "alice"),), ((KEY, "o0", "alice"),))

    assert not apply_result(state, delivery, result, at(3))
    assert (state.ledger, state.last_success, state.last_error) == ({}, None, None)


# --- apply_result: failure -------------------------------------------------------------------------------------------


def test_apply_failure_keeps_the_step_and_counts_the_attempts() -> None:
    """A failed step stays queued with its attempts, last error and time, the state keeps the last error; retries add up."""
    state = state_with(pending("o0", 0), pending("o0", 0, "bob"))
    delivery = Delivery("alice", ((KEY, "o0", "alice"),), ())

    for minute in (1, 2):
        transitions = apply_result(state, delivery, SendResult(ok=False, error=f"e{minute}"), at(minute))

    item = state.pending[(KEY, "o0", "alice")]
    assert (item.attempts, item.last_error, item.last_attempt_at) == (2, "e2", at(2))
    assert state.pending[(KEY, "o0", "bob")].attempts == 0
    assert (kinds(transitions), transitions[0].attempts, transitions[0].error) == ([("failed", "o0", "alice")], 2, "e2")
    assert not state.ledger
    error = state.last_error
    assert error is not None
    assert (error.at, error.recipient, error.step_id, error.event_key, error.event_name, error.message) == (
        at(2),
        "alice",
        "o0",
        KEY,
        "Dentist",
        "e2",
    )
    assert apply_result(state, delivery, OK, at(3))[0].attempts == 3


@pytest.mark.parametrize(
    ("error", "expected"),
    [(None, "Unknown error"), ("   \n", "Unknown error"), ("  padded  ", "padded"), ("x" * 1000, "x" * STATE_MAX_LEN)],
)
def test_apply_failure_error_message(error: str | None, expected: str) -> None:
    """The error is stripped, cut to the limit and never empty."""
    state = state_with(pending("o0", 0))

    transitions = apply_result(
        state, Delivery("alice", ((KEY, "o0", "alice"),), ()), SendResult(ok=False, error=error), at(1)
    )

    assert transitions[0].error == expected
    assert state.pending[(KEY, "o0", "alice")].last_error == expected


def test_apply_failure_of_a_grouped_delivery_fails_every_item_including_notices() -> None:
    """Every step and notice of a failed grouped delivery stays queued and is counted as failed."""
    state = state_with(pending("o0", 0), pending("o0", 0, event=OTHER), notice("alice"))
    delivery = Delivery("alice", ((KEY, "o0", "alice"), (OTHER_KEY, "o0", "alice")), ((KEY, "o0", "alice"),))

    transitions = apply_result(state, delivery, SendResult(ok=False, error="boom"), at(2))

    assert [(t.kind, t.is_notice) for t in transitions] == [(TransitionKind.FAILED, False)] * 2 + [
        (TransitionKind.FAILED, True)
    ]
    queued = state.missed[(KEY, "o0", "alice")]
    assert (queued.attempts, queued.last_error, queued.last_attempt_at) == (1, "boom", at(2))


def test_one_failing_recipient_is_never_resent_to_the_others() -> None:
    """After bob's send succeeds and alice's fails, the next pass selects only alice."""
    state = NotifierState.empty()
    config = make_config(recipients=("alice", "bob"))
    run(state, at(1), config)
    results = {"alice": SendResult(ok=False, error="down"), "bob": OK}
    for delivery in select_deliveries(state, config, at(1)):
        apply_result(state, delivery, results[delivery.recipient], at(1))

    run(state, at(2), config)

    assert _step_keys(select_deliveries(state, config, at(2))) == [("alice", ("o0",), ())]
    assert state.ledger[(KEY, "o0", "bob")].outcome == Outcome.SENT


# --- apply_config ----------------------------------------------------------------------------------------------------


def test_apply_config_drops_what_the_configuration_no_longer_allows() -> None:
    """Items of a removed recipient or rule, and notices of a removed or re-roled recipient, are dropped; no ledger entry."""
    state = state_with(
        pending("o0", 0, "alice"),
        pending("o0", 0, "bob"),
        pending("o99", 0, "alice"),
        notice("alice"),
        notice("bob"),
        notice("carol", is_fallback=True),
        notice("dave", is_fallback=True),
        notice("alice", step_id="o0", is_fallback=True, event=OTHER),
    )
    config = make_config(recipients=("alice",), fallback_recipients=("carol",))

    apply_config(state, config)

    assert set(state.pending) == {(KEY, "o0", "alice")}
    assert set(state.missed) == {(KEY, "o0", "alice"), (KEY, "o0", "carol")}
    assert not state.ledger


def test_apply_config_missed_disabled_empties_the_notices_only() -> None:
    """Turning the notices off drops every queued notice, own and fallback, and leaves the pending steps alone."""
    state = state_with(pending("o0", 0), notice("alice"), notice("carol", is_fallback=True))

    apply_config(state, make_config(fallback_recipients=("carol",), missed_enabled=False))

    assert not state.missed
    assert list(state.pending) == [(KEY, "o0", "alice")]


ALL_DAY_EVENT = make_event(date(2027, 3, 10), all_day=True, summary="Holiday")


@pytest.mark.parametrize(
    ("changes", "kept"),
    [
        ({}, {"timed", "all_day"}),
        ({"timed_mode": KindMode.IGNORE}, {"all_day"}),
        ({"all_day_mode": KindMode.IGNORE}, {"timed"}),
        ({"timed_mode": KindMode.IGNORE, "all_day_mode": KindMode.IGNORE}, set()),
    ],
    ids=["both_notified", "timed_ignored", "all_day_ignored", "both_ignored"],
)
def test_apply_config_drops_the_steps_and_notices_of_an_ignored_kind(changes: dict[str, Any], kept: set[str]) -> None:
    """The queued steps and "missed" notices of an ignored kind are dropped (own and fallback ones), with no ledger entry."""
    items = {
        "timed": [pending("o0", 0), notice("alice"), notice("carol", is_fallback=True)],
        "all_day": [
            pending("d0", 0, event=ALL_DAY_EVENT),
            notice("alice", step_id="d0", event=ALL_DAY_EVENT),
            notice("carol", step_id="d0", event=ALL_DAY_EVENT, is_fallback=True),
        ],
    }
    state = state_with(*(item for group in items.values() for item in group))
    config = make_config(fallback_recipients=("carol",), all_day_reminders=(AllDayRule(0, "b"),), **changes)

    apply_config(state, config)

    assert set(state.pending) | set(state.missed) == {item.key for kind in kept for item in items[kind]}
    assert not state.ledger


def test_apply_config_drops_the_items_and_notices_of_a_hidden_event_only() -> None:
    """Items and notices (own and fallback) of a hidden event go, those of other events stay; a replacement does not hide."""
    items = (
        pending("o0", 0),
        pending("o0", 0, "bob", event=OTHER),
        notice("alice"),
        notice("carol", is_fallback=True),
        notice("alice", event=OTHER),
    )
    state = state_with(*items)
    config = make_config(recipients=("alice", "bob"), fallback_recipients=("carol",), titles=HIDING)

    apply_config(state, config)

    assert list(state.pending) == [(OTHER_KEY, "o0", "bob")]
    assert set(state.missed) == {(OTHER_KEY, "o0", "alice")}
    assert not state.ledger
    replaced = state_with(pending("o0", 0))
    apply_config(replaced, make_config(titles=TitleRules.from_options([], "", [{"search": "Dentist", "replace": "D"}])))
    assert list(replaced.pending) == [(KEY, "o0", "alice")]


# --- clear_queue, forget, purge_ledger -------------------------------------------------------------------------------


def test_clear_queue() -> None:
    """Pending steps are dismissed in the ledger and notices dropped; the steps do not come back while the event stays."""
    state = state_with(pending("o0", 0), pending("o-15", -15, "bob"), notice("alice"), ledger("o30", Outcome.SENT))

    removed = clear_queue(state, at(5))

    assert removed == 3
    assert not state.pending
    assert not state.missed
    entry = state.ledger[(KEY, "o0", "alice")]
    assert (entry.outcome, entry.at, entry.purge_after) == (Outcome.DISMISSED, at(5), at(30) + LEDGER_RETENTION)
    assert state.ledger[(KEY, "o30", "alice")].outcome == Outcome.SENT
    assert clear_queue(NotifierState.empty(), at(0)) == 0
    fresh = NotifierState.empty()
    run(fresh, at(5))
    clear_queue(fresh, at(5))
    assert not run(fresh, at(6))


def test_forget_removes_the_ledger_entries_of_a_step_so_that_it_can_be_queued_again() -> None:
    """``forget`` removes one recipient's entry or all of them, and the step still due is queued by the next pass."""
    state = state_with(
        ledger("o0", Outcome.SENT, "alice"),
        ledger("o0", Outcome.EXPIRED, "bob"),
        ledger("o-15", Outcome.SENT, "alice"),
        ledger("o0", Outcome.SENT, "alice", event_key_="other"),
    )

    assert forget(state, KEY, "o0", "alice") == 1
    assert forget(state, KEY, "o0", None) == 1
    assert forget(state, KEY, "o0", None) == 0
    assert set(state.ledger) == {(KEY, "o-15", "alice"), ("other", "o0", "alice")}
    assert ("added", "o0", "alice") in kinds(run(state, at(6)))


def test_purge_ledger_forgets_the_entries_past_their_retention() -> None:
    """An entry is forgotten at its ``purge_after`` exactly, not a second before; the others stay."""
    old = LedgerEntry(KEY, "o0", "alice", Outcome.SENT, at(0), at(0) + timedelta(days=1))
    recent = LedgerEntry(KEY, "o-15", "alice", Outcome.SENT, at(0), at(0) + timedelta(days=9))
    state = state_with(old, recent)

    purge_ledger(state, old.purge_after - timedelta(seconds=1))
    assert len(state.ledger) == 2
    purge_ledger(state, old.purge_after)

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
            apply_result(state, delivery, failing, at(minute))
    assert state.pending[(KEY, "o0", "alice")].attempts >= 29

    transitions = run(state, at(30), config)

    assert ("notice_created", "o0", "alice") in kinds(transitions)
    assert ("notice_created", "o0", "carol") in kinds(transitions)
    deliveries = select_deliveries(state, config, at(30))
    assert {delivery.recipient for delivery in deliveries} == {"alice", "carol"}
    for delivery in deliveries:
        apply_result(state, delivery, OK, at(30))
    assert not state.missed


def test_scenario_outage_sends_one_message_per_event() -> None:
    """After an outage the due steps of a still running event give one message, not one per step."""
    state = state_with(last_scan_at=at(-60))

    run(state, at(5))
    deliveries = select_deliveries(state, make_config(), at(5))

    assert _step_keys(deliveries) == [("alice", ("o0",), ())]
    apply_result(state, deliveries[0], OK, at(5))
    assert state.ledger[(KEY, "o-15", "alice")].outcome == Outcome.SUPERSEDED
    assert state.ledger[(KEY, "o0", "alice")].outcome == Outcome.SENT
    assert not run(state, at(6))


# --- hidden events ---------------------------------------------------------------------------------------------------


def test_reconcile_a_hidden_event_queues_nothing_and_unhiding_requeues_a_step_still_due() -> None:
    """Hidden from the start nothing is queued, expired or noticed; shown again while a step is due, it is queued from zero."""
    state = state_with(last_scan_at=at(-60))
    assert not run(state, at(40), make_config(titles=HIDING))
    assert not state.pending
    assert not state.missed
    assert not state.ledger

    state = NotifierState.empty()
    run(state, at(5))
    state.pending[(KEY, "o0", "alice")].attempts = 3
    run(state, at(6), make_config(titles=HIDING))
    assert not state.pending
    transitions = run(state, at(7))

    assert ("added", "o0", "alice") in kinds(transitions)
    assert (state.pending[(KEY, "o0", "alice")].attempts, (KEY, "o0", "alice") in state.ledger) == (0, False)


def test_reconcile_unhiding_neither_requeues_a_sent_step_nor_makes_a_notice_for_one_expired_while_hidden() -> None:
    """A step sent before hiding stays sent; the passes kept scanning while hidden, so an expired start step is not "unseen"."""
    sent = state_with(ledger("o-15", Outcome.SENT), ledger("o0", Outcome.SENT))
    run(sent, at(5), make_config(titles=HIDING))
    assert not run(sent, at(6))
    assert not sent.pending

    state = state_with(last_scan_at=at(-60))
    for minute in (5, 20):
        run(state, at(minute), make_config(titles=HIDING))
        state.last_scan_at = at(minute)
    transitions = run(state, at(40))

    assert not [t for t in transitions if t.kind != TransitionKind.EXPIRED]
    assert not state.missed
