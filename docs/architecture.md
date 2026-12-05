# Calendar NeverMiss — Architecture

Status: design, no code written yet. Source of requirements: `docs/plan.md` (owner, French) and the fixed decisions in
`CLAUDE.md`, which win where they differ from the plan. Domain: `calendar_nevermiss`. Pinned Home Assistant:
`homeassistant==2026.11.2` (`pyproject.toml`), minimum `2026.11.0` (`hacs.json`, `.copier-answers.yml`).

## 0. Verified versus deduced

Every claim about Home Assistant is tagged **[VERIFIED: source]** or **[DEDUCED]**. Sources were read on 2026-12-05.
`developers.home-assistant.io` cannot be reached from this session; its pages were read from their source repository
on GitHub instead (same text). Core sources were read at the pinned tag:

| Short name   | URL                                                                                                                                         |
| ------------ | ------------------------------------------------------------------------------------------------------------------------------------------- |
| `cal/svc`    | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/components/calendar/services.py                               |
| `cal/const`  | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/components/calendar/const.py                                  |
| `cal/helper` | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/components/calendar/helper.py                                 |
| `cal/entity` | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/components/calendar/entity.py                                 |
| `dev/cal`    | https://raw.githubusercontent.com/home-assistant/developers.home-assistant/master/docs/core/entity/calendar.md                              |
| `h/service`  | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/helpers/service.py                                            |
| `core`       | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/core.py                                                       |
| `h/storage`  | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/helpers/storage.py                                            |
| `h/event`    | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/helpers/event.py                                              |
| `h/coord`    | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/helpers/update_coordinator.py                                 |
| `h/selector` | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/helpers/selector.py                                           |
| `h/cv`       | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/helpers/config_validation.py                                  |
| `ce`         | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/config_entries.py                                             |
| `notify/c`   | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/components/notify/const.py                                    |
| `notify/l`   | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/components/notify/legacy.py                                   |
| `mobile/n`   | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/components/mobile_app/notify.py                               |
| `qs/action`  | https://raw.githubusercontent.com/home-assistant/developers.home-assistant/master/docs/core/integration-quality-scale/rules/action-setup.md |
| `ha/pyproj`  | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/pyproject.toml                                                              |

### 0.1 Facts that change the plan

1. **`calendar.get_events` does not return `uid` nor `recurrence_id`.** The handler serialises each event with
   `dataclasses.asdict(event, dict_factory=list_events_dict_factory)` [VERIFIED: `cal/svc`], and that factory keeps only
   the fields in `LIST_EVENT_FIELDS = {"start", "end", "summary", "description", "location", "status"}` whose value is
   not `None` [VERIFIED: `cal/helper`, `cal/const`]. Consequence: the plan's `uid` key branch can never be used through
   the action; the event key is always the fingerprint (section 4.3) and a **title change re-keys the event** (open
   question Q1).
2. **Voluptuous is gone: Home Assistant 2026.11 uses `probatio`.** `homeassistant/pyproject.toml` depends on
   `probatio==0.13.0` and has no `voluptuous` [VERIFIED: `ha/pyproj`]; `config_validation.py` does `import probatio`
   [VERIFIED: `h/cv`]; the notify schema is written `probatio.Schema({probatio.Required(ATTR_MESSAGE): cv.string, ...})`
   [VERIFIED: `notify/c`]; `cv.positive_int = probatio.All(probatio.Coerce(int), probatio.NonNegative())` [VERIFIED:
   `h/cv`]. All schemas in this integration import `probatio` (as `import probatio`), never `voluptuous`. Range
   checks are done in our own pure validation code (section 9), so we depend only on `Schema`, `Required`,
   `Optional`, `All`, `Coerce` and the `cv.*` helpers seen above.
3. **The legacy `notify.mobile_app_*` service often logs failures instead of raising.** With a cloud push URL, a
   non-2xx answer, HTTP 429, a timeout or a connection error are only logged by `MobileAppNotificationService`; only
   "no push route at all" raises `HomeAssistantError` [VERIFIED: `mobile/n`]. So a phone that cannot be reached is
   usually seen as a **successful** send by this integration. This bounds what retry can achieve and is why
   `fallback_recipients` exist. The generic legacy handler itself does not catch exceptions
   [VERIFIED: `notify/l`].
4. **`DataUpdateCoordinator` only schedules its own refresh while it has listeners** (refresh scheduled from
   `async_add_listener`, unscheduled when the last listener goes) [VERIFIED: `h/coord`]. If the user disabled all our
   entities, a coordinator-driven loop would stop. The one-minute loop therefore runs on its own timer (section 6),
   and the coordinator has `update_interval=None`.

## 1. Goal and scope

**In.** One config entry = one "notifier": one `calendar.*` entity, a list of `notify.*` services (recipients),
optional fallback recipients, reminder rules for timed and all-day events. Every minute: read the calendar, plan the
reminder steps, retry undelivered ones per recipient until they expire, catch up after an outage (`latest_only` or
`all`), and send a "missed" notice when the **start** step of an event expired undelivered. State persists across
restarts. Entities, four actions, three bus events, diagnostics, `en` and `fr` translations. HACS distribution.

**Out (and why).**

- Creating or editing calendar events (plan: out of scope).
- A Lovelace card (`has_card: false`).
- Entity-based `notify.send_message` targets and `person` entities as recipients: the owner fixed "recipients are
  `notify.*` services typed by name" (`CLAUDE.md`).
- Jinja templates: fixed decision, simple `{marker}` substitution only.
- A bundled client package: there is no external service; the "boundary" is Home Assistant's own action bus, isolated
  in `calendar_reader.py` and `sender.py`.
- Repairs issues, reconfigure flow, device triggers, quality-scale file: not needed for the requirements; can come
  later without changing the core design.

## 2. Module map and dependency direction

```
custom_components/calendar_nevermiss/
  __init__.py         HA   setup/unload/remove entry, registers actions in async_setup
  manifest.json
  const.py            pure constants, defaults, enums
  models.py           pure dataclasses, (de)serialisation, response parsing, event key
  templates.py        pure marker validation, rendering, humanised durations, date formatting
  validation.py       pure parsing and validation of options (reminder lines, texts, numbers)
  planner.py          pure read window, steps, status, text choice
  catchup.py          pure state machine: reconcile, expiry, catch-up, notices, deliveries, results
  store.py            HA   Store wrapper (schema v1)
  calendar_reader.py  HA   calls calendar.get_events, maps errors
  sender.py           HA   calls notify.<service>, timeout, maps errors
  coordinator.py      HA   the pass orchestration, timer, lock, snapshot for entities, action handlers
  config_flow.py      HA   config flow + options flow
  entity.py           HA   base entity (device info, has_entity_name)
  sensor.py           HA
  binary_sensor.py    HA
  services.py         HA   action schemas and handlers (registered from async_setup)
  services.yaml
  diagnostics.py      HA
  strings.json, translations/en.json, translations/fr.json
```

Rules:

- `const`, `models`, `templates`, `validation`, `planner`, `catchup` import nothing from `homeassistant` (and not
  `probatio`). They get the time zone (`zoneinfo.ZoneInfo`/`tzinfo`), the language (`str`) and `now` (aware
  `datetime`) as arguments. Deviation from the plan, which put `templates.py` on the HA side: it needs nothing from HA,
  so it is pure and tested without an instance.
- `coordinator` calls `calendar_reader`, `sender`, `store`, `planner`, `catchup`, `templates`; none of them call the
  coordinator. `catchup` may import `planner` (for `is_start_step`, `event_status`) and `models`; `planner` imports
  `models` and `const`; nothing imports `catchup` except `coordinator`.
- Platforms, `services.py` and `diagnostics.py` only talk to the coordinator (via `entry.runtime_data`).

## 3. `const.py`

```python
DOMAIN: Final = "calendar_nevermiss"
PLATFORMS: Final = ("sensor", "binary_sensor")   # as Platform enum in __init__.py

# config entry data
CONF_CALENDAR_ENTITY: Final = "calendar_entity"
# config entry options
CONF_RECIPIENTS = "recipients"; CONF_FALLBACK_RECIPIENTS = "fallback_recipients"
CONF_REMINDERS = "reminders"; CONF_ALL_DAY_MODE = "all_day_mode"; CONF_ALL_DAY_TIME = "all_day_time"
CONF_ALL_DAY_REMINDERS = "all_day_reminders"; CONF_EXPIRY_MINUTES = "expiry_minutes"
CONF_MISSED_EXPIRY_MINUTES = "missed_expiry_minutes"; CONF_MISSED_ENABLED = "missed_enabled"
CONF_GROUP = "group"; CONF_CATCH_UP = "catch_up"
CONF_TITLE_TEXT = "title_text"; CONF_ONGOING_TEXT = "ongoing_text"; CONF_PAST_TEXT = "past_text"
CONF_MISSED_TEXT = "missed_text"

class AllDayMode(StrEnum): IGNORE = "ignore"; NOTIFY = "notify"
class CatchUp(StrEnum): LATEST_ONLY = "latest_only"; ALL = "all"
class EventStatus(StrEnum): FUTURE = "future"; ONGOING = "ongoing"; PAST = "past"
class Outcome(StrEnum): SENT = "sent"; SUPERSEDED = "superseded"; EXPIRED = "expired"; CANCELLED = "cancelled"

DEFAULT_EXPIRY_MINUTES = 30
DEFAULT_MISSED_EXPIRY_MINUTES = 1440          # proposed, owner to confirm (Q6)
DEFAULT_ALL_DAY_TIME = "08:00:00"
DEFAULT_ALL_DAY_MODE = AllDayMode.NOTIFY
DEFAULT_CATCH_UP = CatchUp.LATEST_ONLY
DEFAULT_GROUP = False
DEFAULT_MISSED_ENABLED = True
DEFAULT_REMINDERS = ({"offset": -15, "text": "L'événement '{event_name}' se déroulera dans {event_date}."},
                     {"offset": 0,   "text": "L'événement '{event_name}' commence."})
DEFAULT_ALL_DAY_REMINDERS = ({"days": 1, "text": "L'événement '{event_name}' se déroulera dans {event_date}."},
                             {"days": 0, "text": "L'événement '{event_name}' commence."})
DEFAULT_TITLE_TEXT = "{calendar_name}"
DEFAULT_ONGOING_TEXT = "L'événement '{event_name}' a commencé il y a {event_date}."
DEFAULT_PAST_TEXT = "L'événement '{event_name}' est terminé."
DEFAULT_MISSED_TEXT = "L'événement '{event_name}' n'a pas pu vous être notifié."

# limits
OFFSET_MIN, OFFSET_MAX = -40320, 10080        # minutes: 28 days before, 7 days after
DAYS_MIN, DAYS_MAX = 0, 60
EXPIRY_MIN, EXPIRY_MAX = 1, 10080
OUTAGE_LOOKBACK_CAP = timedelta(days=7)       # read-window cap, not an expiry (CLAUDE.md)
LEDGER_RETENTION = OUTAGE_LOOKBACK_CAP + timedelta(days=1)
READ_TIMEOUT_S = 30; SEND_TIMEOUT_S = 20
SAVE_DELAY_S = 5
TEXT_MAX_LEN = 1000           # per stored text option
EVENT_FIELD_MAX_LEN = 500     # summary/description/location kept in snapshots
MESSAGE_MAX_LEN = 4000; TITLE_MAX_LEN = 250   # (Q11)
STATE_MAX_LEN = 255
ATTR_ITEMS_MAX = 20

EVENT_SENT = f"{DOMAIN}_sent"; EVENT_FAILED = f"{DOMAIN}_failed"; EVENT_EXPIRED = f"{DOMAIN}_expired"
SERVICE_RUN_NOW = "run_now"; SERVICE_RESEND = "resend"; SERVICE_CLEAR_QUEUE = "clear_queue"
SERVICE_TEST_NOTIFICATION = "test_notification"
EXCLUDED_NOTIFY_SERVICES = frozenset({"send_message"})   # entity-targeted, needs entity_id
```

`notify` service names `notify`, `send_message`, `persistent_notification` exist in `notify/const.py`
[VERIFIED: `notify/c`]. `send_message` is excluded because it targets notify entities, not a named service [DEDUCED from
the constant name and the owner's "services typed by name" rule]. `persistent_notification` is kept: it is a handy
recipient for testing.

## 4. Data models (`models.py`, pure)

All datetimes in memory are timezone-aware. In the Store they are ISO 8601 strings in UTC (`dt.isoformat()` of
`astimezone(UTC)`); dates are `YYYY-MM-DD`.

```python
type ItemKey = tuple[str, str, str]        # (event_key, step_id, recipient)

@dataclass(frozen=True, slots=True)
class ReminderRule:          # timed events
    offset: int              # minutes; <0 before start, 0 start, >0 after
    text: str
    @property
    def step_id(self) -> str: ...        # f"o{offset}", e.g. "o-15", "o0", "o30"

@dataclass(frozen=True, slots=True)
class AllDayRule:
    days: int                # days before the start date, >= 0
    text: str
    @property
    def step_id(self) -> str: ...        # f"d{days}", e.g. "d1", "d0"

@dataclass(frozen=True, slots=True)
class NotifierConfig:
    calendar_entity_id: str
    recipients: tuple[str, ...]          # bare notify service names, e.g. "mobile_app_pixel"
    fallback_recipients: tuple[str, ...]
    reminders: tuple[ReminderRule, ...]
    all_day_mode: AllDayMode
    all_day_time: time
    all_day_reminders: tuple[AllDayRule, ...]
    expiry_minutes: int
    missed_expiry_minutes: int
    missed_enabled: bool
    group: bool
    catch_up: CatchUp
    title_text: str
    ongoing_text: str
    past_text: str
    missed_text: str
    @classmethod
    def from_entry(cls, data: Mapping[str, Any], options: Mapping[str, Any]) -> NotifierConfig: ...
        # missing option -> default from const (so an entry created by an older version still loads)
    def rule_for(self, step_id: str) -> ReminderRule | AllDayRule | None: ...

@dataclass(frozen=True, slots=True)
class CalendarEventData:
    summary: str
    start: datetime          # aware; all-day: local midnight (HA tz) of the start date
    end: datetime            # aware, exclusive; all-day: local midnight of the end date
    all_day: bool
    description: str = ""
    location: str = ""
    uid: str | None = None            # never filled by calendar.get_events today (fact 0.1.1)
    recurrence_id: str | None = None  # idem
    def to_dict(self) -> dict[str, Any]: ...    # snapshot form, see section 5
    @classmethod
    def from_dict(cls, data: Mapping[str, Any], tz: tzinfo) -> CalendarEventData: ...

def event_from_response_item(item: Mapping[str, Any], tz: tzinfo) -> CalendarEventData | None: ...
def parse_get_events_response(response: Mapping[str, Any], entity_id: str, tz: tzinfo) -> list[CalendarEventData]: ...
def event_key(calendar_entity_id: str, event: CalendarEventData) -> str: ...

@dataclass(frozen=True, slots=True)
class Step:
    event_key: str
    step_id: str
    is_start: bool           # step_id in ("o0", "d0")
    notify_at: datetime
    expire_at: datetime
    event: CalendarEventData

@dataclass(slots=True)
class PendingItem:
    event_key: str; step_id: str; recipient: str
    notify_at: datetime; expire_at: datetime
    event: CalendarEventData             # copy, refreshed on each successful read
    created_at: datetime
    attempts: int = 0
    last_error: str | None = None
    last_attempt_at: datetime | None = None
    @property
    def key(self) -> ItemKey: ...

@dataclass(slots=True)
class MissedNotice:
    event_key: str; step_id: str; recipient: str
    event: CalendarEventData
    created_at: datetime; expire_at: datetime      # expire_at = created_at + missed_expiry_minutes
    is_fallback: bool                               # True when recipient is a fallback recipient
    missed_by: tuple[str, ...] = ()                 # original recipients (for diagnostics/bus events only)
    attempts: int = 0; last_error: str | None = None; last_attempt_at: datetime | None = None
    @property
    def key(self) -> ItemKey: ...

@dataclass(frozen=True, slots=True)
class LedgerEntry:
    event_key: str; step_id: str; recipient: str
    outcome: Outcome
    at: datetime
    purge_after: datetime          # step expire_at + LEDGER_RETENTION

@dataclass(frozen=True, slots=True)
class ErrorInfo:  at: datetime; recipient: str; step_id: str; event_key: str; event_name: str; message: str
@dataclass(frozen=True, slots=True)
class SuccessInfo: at: datetime; recipient: str; step_id: str; event_key: str; event_name: str

@dataclass(slots=True)
class NotifierState:
    pending: dict[ItemKey, PendingItem]
    missed: dict[ItemKey, MissedNotice]
    ledger: dict[ItemKey, LedgerEntry]
    last_scan_at: datetime | None          # last pass whose calendar read succeeded
    last_pass_at: datetime | None
    last_error: ErrorInfo | None
    last_success: SuccessInfo | None
    def to_dict(self) -> dict[str, Any]: ...
    @classmethod
    def from_dict(cls, data: Mapping[str, Any], tz: tzinfo) -> NotifierState: ...   # tolerant, see 5.3
    @classmethod
    def empty(cls) -> NotifierState: ...

class ModelError(Exception): ...           # raised by from_dict on a structurally invalid record
```

### 4.1 Response shape of `calendar.get_events`

- Called as an action with `return_response=True`, `blocking=True`. It is registered as an **entity service** with
  `supports_response=SupportsResponse.ONLY` [VERIFIED: `cal/svc`]; entity service responses are a dict keyed by
  `entity_id` (`return {entity.entity_id: single_result}` / `response_data[entity.entity_id] = result`)
  [VERIFIED: `h/service`]. The handler returns `{"events": [...]}` [VERIFIED: `cal/svc`]. So the response is
  `{"calendar.x": {"events": [ ... ]}}`.
- Parameters: `start_date_time` (optional, default `dt_util.now()`), and exactly one of `end_date_time` or `duration`
  (`AtLeastOne`/`AtMostOne`), with `has_positive_interval` [VERIFIED: `cal/svc`]. We always send both
  `start_date_time` and `end_date_time`. Both are converted with `dt_util.as_local` before calling the entity
  [VERIFIED: `cal/svc`].
- Event dict: keys among `start`, `end`, `summary`, `description`, `location`, `status`; `None` values dropped
  [VERIFIED: `cal/helper`, `cal/const`]. `event_dict_factory` turns `date`/`datetime` into ISO strings
  [VERIFIED: `cal/helper`]. A timed event's `start` is therefore `"2026-12-12T14:00:00+01:00"` and an all-day event's
  `"2026-12-12"` [DEDUCED from `isoformat()`; to confirm on a real output, plan "Niveau 3"].
- Range semantics: "The `start_date` is the lower bound and applied to the event's `end` (exclusive). The `end_date` is
  the upper bound and applied to the event's `start` (exclusive)" — i.e. overlapping events are returned
  [VERIFIED: `dev/cal`; this is a contract for calendar entities, a given provider may not honour it — DEDUCED].
- `end` is exclusive, also for all-day events ("The end (exclusive) of the event") [VERIFIED: `dev/cal`];
  `CalendarEvent` with equal start/end dates is fixed to one day [VERIFIED: `cal/entity`]. All-day events "should be
  ordered to start at midnight in the Home Assistant timezone" [VERIFIED: `dev/cal`].
- Recurring events are flattened into individual events [VERIFIED: `dev/cal`].
- Failure modes: no matching (or unavailable) entity with a response requested → `HomeAssistantError("Service call
requested response data but did not match any entities")`; unavailable entities are silently filtered out first
  [VERIFIED: `h/service`]. Schema error → `probatio.Invalid` re-raised; unknown service → `ServiceNotFound`
  [VERIFIED: `core`]. Provider errors propagate because `blocking=True` awaits the handler without catching
  [VERIFIED: `core`]. No timeout inside `async_call` [VERIFIED: `core`] → we add our own.

### 4.2 Parsing (`event_from_response_item`) — the one place for the hypotheses

```
summary      = str(item.get("summary") or "")[:EVENT_FIELD_MAX_LEN]
description  = str(item.get("description") or "")[:EVENT_FIELD_MAX_LEN]
location     = str(item.get("location") or "")[:EVENT_FIELD_MAX_LEN]
status       = str(item.get("status") or "").upper()
if status == "CANCELLED": return None                 # treat as absent [DEDUCED value name, Q13]
start_raw, end_raw = item["start"], item["end"]        # missing -> return None (logged at debug by caller)
if both look like dates (len 10, no "T"):  all_day = True
    start = datetime.combine(date.fromisoformat(start_raw), time(0), tzinfo=tz)
    end   = datetime.combine(date.fromisoformat(end_raw), time(0), tzinfo=tz)
    if end <= start: end = start + 1 local day
else: all_day = False
    start = datetime.fromisoformat(start_raw); end = datetime.fromisoformat(end_raw)
    naive -> replace(tzinfo=tz)                         # [DEDUCED] should not happen
    mixed date/datetime or ValueError -> return None
uid/recurrence_id = item.get("uid"), item.get("recurrence_id")   # absent today; kept for forward compatibility
```

`parse_get_events_response` returns `[]` when `response[entity_id]["events"]` is an empty list, and raises
`ModelError` when `response` has no `entity_id` key or `events` is not a list (the caller maps it to a read failure).
Malformed single items are skipped, never fatal.

### 4.3 Event key (`event_key`)

```
if event.uid:   material = f"{cal}|uid|{uid}|{recurrence_id or ''}|{start_utc}|{end_utc}"
else:           material = f"{cal}|fp|{start_utc}|{end_utc}|{summary}"
key = sha256(material.encode()).hexdigest()[:16]
```

`start_utc`/`end_utc`: `astimezone(UTC).isoformat()` for timed events, `date.isoformat()` for all-day events (so a
change of the HA time zone does not re-key all-day events). Because `uid` never arrives (fact 0.1.1), in practice a
title change re-keys the event: pending steps of the old key are cancelled and still-due steps of the new key are
added, i.e. a re-notification **only** if the title changes while a step is due (Q1). A time change re-keys too, as
the plan wants. sha256 rather than md5 avoids ruff `S324`.

## 5. Store (`store.py`)

`homeassistant.helpers.storage.Store` [VERIFIED: `h/storage`]:
`Store(hass, version, key, private=False, *, atomic_writes=False, encoder=None, max_readable_version=None,
minor_version=1, read_only=False, serialize_in_event_loop=True)`; `async_load() -> data | None` (None when absent or
corrupt — a corrupt file is renamed and an issue created); `async_save(data)` writes now (during shutdown it defers to
the final write); `async_delay_save(data_func, delay)` coalesces; a pending delayed save is flushed on
`EVENT_HOMEASSISTANT_FINAL_WRITE`; `async_remove()` cancels pending writes and deletes the file; migrations by
overriding `_async_migrate_func(old_major_version, old_minor_version, old_data)`; file at `.storage/<key>`.

```python
STORAGE_VERSION = 1
STORAGE_MINOR_VERSION = 1
def storage_key(entry_id: str) -> str: ...          # f"{DOMAIN}.{entry_id}"

class NeverMissStore:
    def __init__(self, hass: HomeAssistant, entry_id: str) -> None: ...
    async def async_load(self, tz: tzinfo) -> NotifierState: ...   # None -> NotifierState.empty()
    async def async_save(self, state: NotifierState) -> None: ...  # immediate
    def schedule_save(self, state: NotifierState) -> None: ...     # async_delay_save(lambda: state.to_dict(), SAVE_DELAY_S)
    async def async_remove(self) -> None: ...

async def async_remove_store(hass: HomeAssistant, entry_id: str) -> None: ...   # used by async_remove_entry
```

`Store` subclass `_VersionedStore(Store[dict[str, Any]])` overrides `_async_migrate_func` and raises
`NotImplementedError` for unknown versions (none exist in v1). `private=True` (recipients and event titles are
personal) [DEDUCED: `private` sets restrictive file permissions].

### 5.1 Schema v1 (the `data` part of the Store envelope)

```json
{
  "meta": {
    "last_scan_at": "2026-12-05T21:40:00+00:00",
    "last_pass_at": "2026-12-05T21:40:00+00:00"
  },
  "pending": [
    {
      "event_key": "3f9c0a1b2c3d4e5f",
      "step_id": "o-15",
      "recipient": "mobile_app_pixel",
      "notify_at": "2026-12-05T21:45:00+00:00",
      "expire_at": "2026-12-05T22:15:00+00:00",
      "created_at": "2026-12-05T21:45:00+00:00",
      "attempts": 2,
      "last_error": "Timeout after 20 s",
      "last_attempt_at": "2026-12-05T21:46:00+00:00",
      "event": {
        "summary": "Dentist",
        "description": "",
        "location": "",
        "start": "2026-12-05T22:00:00+00:00",
        "end": "2026-12-05T23:00:00+00:00",
        "all_day": false
      }
    }
  ],
  "missed": [
    {
      "event_key": "...",
      "step_id": "o0",
      "recipient": "mobile_app_pixel",
      "is_fallback": false,
      "missed_by": ["mobile_app_pixel"],
      "created_at": "...",
      "expire_at": "...",
      "attempts": 0,
      "last_error": null,
      "last_attempt_at": null,
      "event": { "...": "..." }
    }
  ],
  "ledger": [
    {
      "event_key": "...",
      "step_id": "o-15",
      "recipient": "mobile_app_pixel",
      "outcome": "sent",
      "at": "...",
      "purge_after": "..."
    }
  ],
  "last_error": {
    "at": "...",
    "recipient": "...",
    "step_id": "...",
    "event_key": "...",
    "event_name": "...",
    "message": "..."
  },
  "last_success": {
    "at": "...",
    "recipient": "...",
    "step_id": "...",
    "event_key": "...",
    "event_name": "..."
  }
}
```

All-day snapshot: `"start": "2026-12-12", "end": "2026-12-13", "all_day": true` (dates, rebuilt to local midnight with
the current tz at load). `meta.last_scan_at` is the `meta.last_scan_at` of `CLAUDE.md`; in memory it is
`NotifierState.last_scan_at`. The schema version lives in the Store envelope, not in `meta` (the plan's
`meta.schema version` is covered by Store's `version`/`minor_version`).

### 5.2 When we write

- `await store.async_save(state)` right after any pass in which at least one send succeeded (at-least-once: a crash
  between the send and the save can duplicate, never lose — plan "Écriture").
- Otherwise `store.schedule_save(state)` at the end of every pass that changed something (and also to persist
  `last_scan_at`).
- `await store.async_save(state)` in `async_unload_entry` (options change → reload keeps the queue).
- `async_remove_store` in `async_remove_entry`.

### 5.3 Loading

`NotifierState.from_dict` is tolerant: records that fail to parse are dropped with a warning (one bad record never
loses the rest). After load, the coordinator filters with the current config (`catchup.apply_config(state, config)`):
drop pending items and non-fallback notices whose recipient is no longer in `recipients`, fallback notices whose
recipient is no longer in `fallback_recipients`, and pending items whose `step_id` no longer exists in the config (or
all-day items when `all_day_mode == ignore`). Dropped items get no notice and no ledger entry.

## 6. The one-minute loop (`coordinator.py`)

```python
type NeverMissConfigEntry = ConfigEntry[NeverMissCoordinator]

@dataclass(frozen=True, slots=True)
class NotifierSnapshot:              # what entities read; recomputed after every pass
    pending_count: int
    missed_count: int
    failing_count: int               # pending + missed items with attempts > 0 and last_error set
    items: tuple[dict[str, Any], ...]  # first ATTR_ITEMS_MAX pending items, by notify_at
    last_error: ErrorInfo | None
    last_success: SuccessInfo | None
    last_scan_at: datetime | None
    last_read_ok: bool

class NeverMissCoordinator(DataUpdateCoordinator[NotifierSnapshot]):
    def __init__(self, hass: HomeAssistant, entry: NeverMissConfigEntry, config: NotifierConfig,
                 store: NeverMissStore, state: NotifierState) -> None: ...
        # super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} {entry.title}", update_interval=None)
    @callback
    def async_start(self) -> None: ...        # registers the timer through async_at_started; unsubs via entry.async_on_unload
    async def _async_update_data(self) -> NotifierSnapshot: ...   # = await self.async_run_pass(dt_util.utcnow())
    async def async_run_pass(self, now: datetime) -> NotifierSnapshot: ...
    async def async_shutdown_save(self) -> None: ...
    # action handlers (called by services.py)
    async def async_resend(self, event_key: str, step_id: str, recipient: str | None) -> int: ...
    async def async_clear_queue(self) -> int: ...
    async def async_test_notification(self) -> dict[str, str]: ...
    def snapshot(self) -> NotifierSnapshot: ...
```

`DataUpdateCoordinator.__init__(hass, logger, *, config_entry, name, update_interval=None, update_method=None,
setup_method=None, request_refresh_debouncer=None, always_update=True)` [VERIFIED: `h/coord`]. On `UpdateFailed` the
last data is kept and `last_update_success` turns False; `CoordinatorEntity.available` returns
`coordinator.last_update_success` [VERIFIED: `h/coord`]. `async_set_updated_data(data)` cancels pending refreshes,
stores the data, marks success and calls `async_update_listeners()` [VERIFIED: `h/coord`].

**Timer.** The tick is `async_track_utc_time_change(hass, self._async_tick, second=0)`: one tick per minute at
second 0, so a step planned for 14:00 goes out at 14:00:00, not up to 59 s late. Signature
`async_track_utc_time_change(hass, action, hour=None, minute=None, second=None, local=False)` [VERIFIED: `h/event`];
"`None` hour/minute means every hour/minute" [DEDUCED from its fallback rule "all None or `*` → 1-second interval";
covered by a test with `freezer`]. Alternative if that test fails: `async_track_time_interval(hass, action,
timedelta(minutes=1), name=..., cancel_on_shutdown=True)` [VERIFIED signature: `h/event`] — unaligned but equivalent.
The tick callback does `self.hass.async_create_task(self.async_refresh())` (or awaits it; actions may be coroutine
functions, they are wrapped in a `HassJob` [VERIFIED: `h/event`]).

**Start.** `async_start` uses `homeassistant.helpers.start.async_at_started(hass, cb)` [DEDUCED helper name, exists in
recent cores]: the timer and a first immediate pass start once Home Assistant is running, so notify services and the
calendar entity have had a chance to load (plan "Démarrage de HA"). On a reload while running, the callback runs at
once. All unsubscribe callables go to `entry.async_on_unload` [VERIFIED: `ce`, `async_on_unload` exists].

**Lock.** `self._lock = asyncio.Lock()`. `async_run_pass`: if `self._lock.locked()`, log debug "pass skipped" and return
`self.snapshot()` (no queueing; plan step 1).

### 6.1 One pass, in order (inside the lock)

`tz = dt_util.get_default_time_zone()` [DEDUCED name], `lang = hass.config.language` [DEDUCED], `now` = tick time (UTC).

1. **Window.** `window = planner.read_window(config, now, state.last_scan_at, tz)`.
2. **Read.** `events = await calendar_reader.async_read_events(hass, entity_id, window.start, window.end, tz)`;
   on `CalendarReadError` → `events = None`, log warning once per failure streak (then debug), `last_read_ok=False`.
3. **Plan.** If `events is not None`: `steps = planner.build_steps(events, config, tz)` (keys via `event_key`).
4. **Reconcile.** `transitions = catchup.reconcile(state, steps, window, config, now)` — with `steps=None` only expiry
   runs, nothing is added nor cancelled (plan: "si la lecture échoue, rien n'est supprimé").
5. **Select.** `deliveries = catchup.select_deliveries(state, config, now)`.
6. **Render & send.** For each delivery build `(title, message)` with `templates` (section 8), call
   `sender.async_send(...)`. Deliveries for **different recipients run concurrently** (`asyncio.gather`), deliveries for
   the same recipient sequentially (keeps order, avoids hammering one channel).
7. **Apply.** `transitions += catchup.apply_result(state, delivery, result, config, now)` for each.
8. **Close.** `catchup.purge_ledger(state, now)`; `state.last_pass_at = now`; if read OK `state.last_scan_at = now`;
   save (5.2); fire bus events for transitions (section 12); `return self._build_snapshot()` (the coordinator stores it
   and notifies entities).

Worst-case pass duration: `READ_TIMEOUT_S + (sends per recipient) × SEND_TIMEOUT_S`; a long pass makes the next tick
skip (lock), which the plan accepts.

## 7. Planner (`planner.py`, pure)

```python
@dataclass(frozen=True, slots=True)
class ReadWindow:
    start: datetime
    end: datetime
    def covers(self, event: CalendarEventData) -> bool: ...   # event.end > start and event.start < end

def read_window(config: NotifierConfig, now: datetime, last_scan_at: datetime | None, tz: tzinfo) -> ReadWindow: ...
def build_steps(events: Iterable[CalendarEventData], config: NotifierConfig, tz: tzinfo) -> list[Step]: ...
def all_day_notify_at(start_date: date, days_before: int, at: time, tz: tzinfo) -> datetime: ...
def is_start_step(step_id: str) -> bool: ...           # step_id in {"o0", "d0"}
def event_status(event: CalendarEventData, now: datetime) -> EventStatus: ...
def choose_text(step_id: str, status: EventStatus, config: NotifierConfig) -> str: ...
```

**Steps.** Timed event, rule `offset`: `notify_at = start + offset min`, `step_id = f"o{offset}"`. All-day event (only
when `all_day_mode == notify`; all-day events never use `reminders`), rule `days`:
`notify_at = all_day_notify_at(start.date() in tz, days, all_day_time, tz)`, `step_id = f"d{days}"`. A multi-day
all-day event uses its first day only; `d0` once. Timed events ignore `all_day_reminders`. `expire_at = notify_at +
expiry_minutes` for every step. Offsets and days are unique (validated), so one event never has two steps at the same
instant.

**Local dates and DST.** `all_day_notify_at` = `datetime.combine(start_date - timedelta(days=days_before), at,
tzinfo=tz)` with `fold=0`, then `.astimezone(UTC)`. With `zoneinfo`, `fold=0` on an ambiguous time gives the first
occurrence, and on a non-existent time uses the offset before the transition, which lands after the gap (02:30 on a
spring-forward night becomes 03:30 local) [DEDUCED from PEP 495 semantics; tests required on Europe/Paris 2027-03-28
and 2027-10-31]. Days are counted in calendar dates, never as 24 h blocks.

**Read window.**

```
max_before = max(0, -min(offsets))                       # minutes, 0 if no negative offset
max_after  = max(0,  max(offsets))                       # minutes
end   = now + max_before min + 1 min
if all-day notify: end = max(end, local midnight of (today_local + max(days) + 1 day))
start = now - (expiry_minutes + max_after) min
if all-day notify: start = min(start, local midnight of today_local - 1 day)   # covers d0 of today and expiry past midnight
if last_scan_at is not None and last_scan_at < start:
    start = max(last_scan_at - expiry_minutes min, now - OUTAGE_LOOKBACK_CAP)
```

The `+ 1 min` and `expiry` margins make the window cover every event that can have a step in
`notify_at <= now < expire_at`, plus (after an outage) every step whose `notify_at > last_scan_at` [DEDUCED from the
overlap semantics verified in 4.1]. The 7-day cap is a read-window cap, not an expiry (`CLAUDE.md`).

**Status** (at send time, never at planning): `FUTURE` if `now < start`, `ONGOING` if `start <= now < end`, `PAST` if
`now >= end`; all-day start/end are local midnights and end is exclusive [VERIFIED exclusivity: `dev/cal`].

**`choose_text`** (for step items; notices always use `missed_text`):

| status    | rule                                            | text            |
| --------- | ----------------------------------------------- | --------------- |
| `FUTURE`  | any                                             | the rule's text |
| `ONGOING` | offset >= 0 (`o0`, `o30`) or `d0`               | the rule's text |
| `ONGOING` | offset < 0 or days >= 1 (reminder arrived late) | `ongoing_text`  |
| `PAST`    | any                                             | `past_text`     |

## 8. Texts (`templates.py`, pure)

```python
KNOWN_MARKERS: Final = frozenset({"event_name", "event_date", "event_start", "event_end", "event_description",
    "event_location", "calendar_name", "days_until", "minutes_until", "minutes_ago", "status"})

class TemplateError(ValueError):
    def __init__(self, code: str, marker: str | None = None) -> None: ...   # code: "unknown_marker" | "invalid_template"

def validate_template(text: str) -> None: ...
def render(text: str, context: Mapping[str, str]) -> str: ...          # never raises
def build_context(event: CalendarEventData, now: datetime, tz: tzinfo, calendar_name: str, lang: str) -> dict[str, str]: ...
def humanize_minutes(minutes: int, lang: str) -> str: ...
def humanize_days(days: int, lang: str) -> str: ...
def format_when(value: datetime, all_day: bool, tz: tzinfo, lang: str) -> str: ...
def truncate(text: str, limit: int) -> str: ...                        # adds "…" when cut
```

**Syntax.** Tokens: `{{` → literal `{`, `}}` → literal `}`, `{name}` with `name` matching `[a-z_]+`. Validation fails
with `invalid_template` on any other `{` or `}` (unbalanced, `{event_name!r}`, `{x:>3}`, `{a.b}`), and with
`unknown_marker` (placeholder `marker`) for a well-formed name outside `KNOWN_MARKERS`. Empty text after `strip()` is
refused by `validation.py` (`empty_text`). Rendering uses the same tokenizer (one regex
`\{\{|\}\}|\{([a-z_]+)\}`), replaces known markers from `context`, leaves anything else verbatim, and never raises:
a missing value renders as `""`.

**Context values** (all strings):

| marker              | value                                                                                                              |
| ------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `event_name`        | `summary`                                                                                                          |
| `event_date`        | timed: `humanize_minutes(round(abs(start - now) / 60 s))`; all-day: `humanize_days(abs(start_date - today_local))` |
| `event_start`       | `format_when(start)`; all-day → date only                                                                          |
| `event_end`         | `format_when(end)`; all-day → **last day** (`end - 1 day`) because end is exclusive                                |
| `event_description` | `description` or `""`                                                                                              |
| `event_location`    | `location` or `""`                                                                                                 |
| `calendar_name`     | `friendly_name` of the calendar state, else the entity id (resolved by the coordinator)                            |
| `days_until`        | `(start_date_local - today_local).days`, may be negative                                                           |
| `minutes_until`     | `max(0, round((start - now) / 60 s))`                                                                              |
| `minutes_ago`       | `max(0, round((now - start) / 60 s))`                                                                              |
| `status`            | `future` / `ongoing` / `past`                                                                                      |

**Humanised durations** (owner's examples "15 min", "1 h 30", "2 jours"; `lang` = `hass.config.language`, `fr` when it
starts with `fr`, `en` otherwise) — [DEDUCED interpretation, Q10]:

| minutes `m`      | fr                                | en                             |
| ---------------- | --------------------------------- | ------------------------------ |
| `m < 60`         | `15 min`                          | `15 min`                       |
| `60 <= m < 1440` | `1 h` / `1 h 30`                  | `1 h` / `1 h 30 min`           |
| `m >= 1440`      | `1 jour`, `2 jours`, `1 jour 3 h` | `1 day`, `2 days`, `1 day 3 h` |
| days (all-day)   | `0 jour`, `1 jour`, `2 jours`     | `0 days`, `1 day`, `2 days`    |

`format_when`: fr `%d/%m/%Y %H:%M` (date only `%d/%m/%Y`), en `%Y-%m-%d %H:%M` (date only `%Y-%m-%d`), in `tz`. No
locale-dependent `strftime` codes (Q10).

**Messages.**

- One step, `group = False`: `title = render(title_text, ctx)`, `message = render(choose_text(...), ctx)`.
- `group = True`: one message per recipient per pass for its step items: lines rendered as above, sorted by
  `notify_at`, joined with `"\n"`; `title = render(title_text, {"calendar_name": ...})` (event markers empty).
- Missed notices: always one message per recipient per pass listing all its due notices (plan "Avis" point 5), one
  `render(missed_text, ctx)` line per notice, title as in the grouped case. With `group = True`, notices are appended
  to the same message as the steps (one message per recipient per pass).
- `message = truncate(message, MESSAGE_MAX_LEN)`, `title = truncate(title, TITLE_MAX_LEN)`.

## 9. Options parsing and validation (`validation.py`, pure)

The form edits reminders as **multi-line text**, one rule per line, `offset | text` (and `days | text`); the options
store the canonical list of dicts (`[{"offset": -15, "text": "..."}]`, `[{"days": 1, "text": "..."}]`), so the UI can
switch to an `ObjectSelector` later without a migration (Q8). `ObjectSelectorConfig` supports `fields`, `multiple`,
`label_field`, `description_field`, `translation_key` [VERIFIED: `h/selector`] but how the frontend renders it inside a
config flow was not checked [DEDUCED risk], hence the text form.

```python
@dataclass(frozen=True, slots=True)
class FieldError:
    field: str
    code: str
    placeholders: dict[str, str] = field(default_factory=dict)

class OptionsInvalid(ValueError):
    def __init__(self, errors: list[FieldError]) -> None: ...

def parse_reminder_lines(text: str) -> list[ReminderRule]: ...        # raises OptionsInvalid
def parse_all_day_lines(text: str) -> list[AllDayRule]: ...
def format_reminder_lines(rules: Iterable[Mapping[str, Any]]) -> str: ...
def format_all_day_lines(rules: Iterable[Mapping[str, Any]]) -> str: ...
def normalize_service_name(value: str) -> str: ...                   # strip, lower, drop leading "notify."
def validate_general(user_input: Mapping[str, Any]) -> list[FieldError]: ...
def validate_rules(user_input: Mapping[str, Any], missed_enabled: bool) -> list[FieldError]: ...
def validate_texts(user_input: Mapping[str, Any]) -> list[FieldError]: ...
```

Line grammar: blank lines ignored; split on the **first** `|`; left side an integer (`+15`, `-15`, `0`), right side the
text, stripped. Errors (field, code, placeholders):

| check                                                                       | field                      | code                                             |
| --------------------------------------------------------------------------- | -------------------------- | ------------------------------------------------ | ----------------------- |
| line without `                                                              | ` or non-integer left side | `reminders` / `all_day_reminders`                | `invalid_line` `{line}` |
| offset outside `OFFSET_MIN..OFFSET_MAX`                                     | `reminders`                | `invalid_offset` `{value}`                       |
| days outside `DAYS_MIN..DAYS_MAX`                                           | `all_day_reminders`        | `invalid_days` `{value}`                         |
| duplicate offset / days                                                     | same                       | `duplicate_offset` / `duplicate_days` `{value}`  |
| no rule                                                                     | `reminders`                | `no_reminders`                                   |
| no all-day rule while `all_day_mode == notify`                              | `all_day_reminders`        | `no_reminders`                                   |
| text empty or longer than `TEXT_MAX_LEN`                                    | the field                  | `empty_text` / `text_too_long`                   |
| template error                                                              | the field                  | `unknown_marker` `{marker}` / `invalid_template` |
| **`missed_enabled` and no rule with offset `0`**                            | `reminders`                | `missed_requires_start_reminder`                 |
| **`missed_enabled`, `all_day_mode == notify` and no rule with `0` days**    | `all_day_reminders`        | `missed_requires_day0_reminder`                  |
| `expiry_minutes` / `missed_expiry_minutes` outside `EXPIRY_MIN..EXPIRY_MAX` | the field                  | `invalid_expiry`                                 |
| `recipients` empty                                                          | `recipients`               | `no_recipients`                                  |
| a name in both `recipients` and `fallback_recipients`                       | `fallback_recipients`      | `fallback_overlap` `{service}`                   |

The existence check of each `notify` service (`hass.services.has_service("notify", name)` [VERIFIED signature: `core`])
is HA-side, in `config_flow.py`, error `unknown_service` `{service}` on the field. Since a form error can carry only
one code per field, the first error per field wins; placeholders are merged into `description_placeholders`.

**The missed-notice rule (owner).** A notice can only ever come from `o0`/`d0` expiring. So with `missed_enabled =
True` the form refuses a configuration without `0` in `reminders`, and without `0` days in `all_day_reminders` when
all-day events are notified. With `missed_enabled = False` no notice is ever created and the `0` entries are optional.
`missed_enabled` is a new option not in the plan (Q2).

## 10. Catch-up, expiry and notices (`catchup.py`, pure)

```python
class TransitionKind(StrEnum):
    ADDED = "added"; CANCELLED = "cancelled"; SUPERSEDED = "superseded"; EXPIRED = "expired"
    NOTICE_CREATED = "notice_created"; NOTICE_EXPIRED = "notice_expired"; NOTICE_DROPPED = "notice_dropped"
    SENT = "sent"; FAILED = "failed"

@dataclass(frozen=True, slots=True)
class Transition:
    kind: TransitionKind
    event_key: str; step_id: str; recipient: str
    event_name: str
    is_notice: bool = False
    attempts: int = 0
    error: str | None = None

@dataclass(frozen=True, slots=True)
class Delivery:
    recipient: str
    step_keys: tuple[ItemKey, ...]      # pending items, ordered by notify_at
    notice_keys: tuple[ItemKey, ...]    # missed notices

@dataclass(frozen=True, slots=True)
class SendResult:
    ok: bool
    error: str | None = None            # truncated to STATE_MAX_LEN

def apply_config(state: NotifierState, config: NotifierConfig) -> None: ...
def reconcile(state: NotifierState, steps: Sequence[Step] | None, window: ReadWindow | None,
              config: NotifierConfig, now: datetime) -> list[Transition]: ...
def select_deliveries(state: NotifierState, config: NotifierConfig, now: datetime) -> list[Delivery]: ...
def apply_result(state: NotifierState, delivery: Delivery, result: SendResult,
                 config: NotifierConfig, now: datetime) -> list[Transition]: ...
def purge_ledger(state: NotifierState, now: datetime) -> None: ...
def clear_queue(state: NotifierState, config: NotifierConfig, now: datetime) -> int: ...
def forget(state: NotifierState, event_key: str, step_id: str, recipient: str | None) -> int: ...
```

Definitions, per recipient `R` and event `E`:

- _due_: `notify_at <= now < expire_at`.
- _delivered later_: the ledger has `SENT` for `(E, s', R)` with `notify_at(s') > notify_at(s)`.
- _held_ (only `latest_only`): a pending item that is due but not the latest due pending item of `(E, R)`.

### 10.1 `reconcile` (called every pass)

With `steps` (read succeeded), for every step `s` of every event, for every `R` in `recipients`:

1. Key `k = (E, s, R)`. If `k` is in `pending`: refresh its `event` copy and `expire_at` from `s` (picks up title,
   description and expiry changes); continue.
2. If `k` is in the ledger: continue (already sent, superseded, expired or cancelled).
3. If `s` is due:
   - `latest_only` and _delivered later_ → ledger `SUPERSEDED`, transition `SUPERSEDED`, not added.
   - else add a `PendingItem(created_at=now)`, transition `ADDED`.
4. If `now >= expire_at(s)` (expired, never seen) and `state.last_scan_at is not None` and
   `notify_at(s) > state.last_scan_at` (it became due while no successful pass could see it: an HA outage or a
   calendar outage):
   - ledger `EXPIRED`, transition `EXPIRED`;
   - if `is_start_step(s)` and `missed_enabled` and not _delivered later_ → create notices (10.4).
   - Steps already expired at the first ever pass (`last_scan_at is None`) or created late in the calendar
     (`notify_at <= last_scan_at`) are ignored, as the plan says for late events.

Then, still only when `steps` is given: every pending item whose `(E, s)` is not among the computed steps **and**
whose event `window.covers(item.event)` → removed, ledger `CANCELLED`, transition `CANCELLED` (deleted or moved event,
or rule removed from the config). Notices are never cancelled by calendar changes (their event may legitimately be
outside the window).

Always (also when `steps is None`):

5. **Step expiry.** Every pending item with `now >= expire_at` → removed, ledger `EXPIRED`, transition `EXPIRED`; if
   `is_start_step` and `missed_enabled` and not _delivered later_ → notices (10.4). Held items expire the same way: a
   held `o0` whose later step was never delivered **does** produce a notice (see 10.2).
6. **Notice expiry.** Every notice with `now >= expire_at` → removed, warning logged, transition `NOTICE_EXPIRED`.

### 10.2 Catch-up (`select_deliveries`)

- `latest_only` (default): for each `(E, R)`, among due pending items only the one with the greatest `notify_at` is
  attempted; the earlier due ones are _held_ (not sent, kept). A held item becomes `SUPERSEDED` only when a later step
  of `(E, R)` is actually delivered (10.3). This is a refinement of the plan's "superseded when a later step is due":
  marking `o0` superseded as soon as `o30` is due, then failing `o30` until it expires, would lose the event without any
  notice, which breaks the owner's start-step rule. Stated here, confirm (Q4).
- `all`: every due pending item is attempted, in `notify_at` order.
- Due missed notices of `R` (`created_at <= now < expire_at`) are attempted at every pass.
- Grouping into `Delivery` objects: `group = False` → one `Delivery` per step item plus one `Delivery` holding all
  notices of `R`; `group = True` → one `Delivery` per `R` with all its step items and notices.

### 10.3 `apply_result`

Success, for every item of the delivery:

- step item → removed from `pending`, ledger `SENT` (`purge_after = expire_at + LEDGER_RETENTION`), transition `SENT`,
  `state.last_success` updated. In `latest_only`, every pending item of `(E, R)` with an earlier `notify_at` → removed,
  ledger `SUPERSEDED`, transition `SUPERSEDED`. Any **non-fallback** notice of `(E, R)` still queued is dropped,
  transition `NOTICE_DROPPED` (the recipient has now heard about the event; Q5).
- notice → removed, transition `SENT` (`is_notice=True`). Notices are not written to the ledger (they are keyed by the
  step ledger entry `EXPIRED`, which already prevents re-creation).

Failure: every item gets `attempts += 1`, `last_error`, `last_attempt_at = now`; `state.last_error` updated; transition
`FAILED`. It stays queued; the next pass retries (every minute, until its expiry). One recipient's failure never
touches another recipient's items (items are per recipient).

### 10.4 Notice creation

Triggered only by an `o0`/`d0` item (or never-seen step) of `(E, R)` reaching its expiry undelivered (owner rule in
`CLAUDE.md`). Other expired steps only produce an `EXPIRED` transition and a bus event. When triggered:

- `MissedNotice(recipient=R, is_fallback=False, created_at=now, expire_at=now + missed_expiry_minutes,
missed_by=(R,))` unless one exists for that key.
- For each `F` in `fallback_recipients`: a notice keyed `(E, s, F)` with `is_fallback=True`; if it already exists
  (another recipient missed the same event), append `R` to `missed_by` instead of creating a second one. So a fallback
  recipient gets **one** notice per event, immediately (next send in the same pass), whatever the number of recipients
  who missed it (Q7).
- Transition `NOTICE_CREATED` for each new notice.

Known limit (plan): an event can stay unknown to a recipient up to `expiry_minutes + missed_expiry_minutes` after its
start step; after that only the fallback recipients may know.

### 10.5 Ledger purge

`purge_ledger` removes entries with `now >= purge_after`. The retention (`expire_at + 8 days`) exceeds the longest
possible look-back (7-day outage cap), so a purged step can never be re-planned as new.

## 11. HA adapters

### 11.1 `calendar_reader.py`

```python
class CalendarReadError(Exception): ...

async def async_read_events(hass: HomeAssistant, entity_id: str, start: datetime, end: datetime,
                            tz: tzinfo) -> list[CalendarEventData]: ...
```

```python
async with asyncio.timeout(READ_TIMEOUT_S):
    response = await hass.services.async_call(
        "calendar", "get_events",
        {"start_date_time": start, "end_date_time": end},
        target={"entity_id": entity_id}, blocking=True, return_response=True)
return parse_get_events_response(response, entity_id, tz)
```

`async_call(domain, service, service_data=None, blocking=False, context=None, target=None, return_response=False) ->
ServiceResponse` [VERIFIED: `core`]. Passing `datetime` objects (not strings) to `start_date_time` is accepted by the
schema's datetime validator [DEDUCED; tests through the real action with a fake calendar entity confirm it, else pass
`isoformat()`]. Every exception (`TimeoutError`, `ServiceNotFound`, `HomeAssistantError`, `probatio.Invalid`,
`ModelError`, any other `Exception`) is wrapped in `CalendarReadError(str(err))` — the loop must never die because of a
provider.

### 11.2 `sender.py`

```python
async def async_send(hass: HomeAssistant, service: str, title: str, message: str) -> SendResult: ...
def available_notify_services(hass: HomeAssistant) -> list[str]: ...   # sorted, minus EXCLUDED_NOTIFY_SERVICES
```

```python
async with asyncio.timeout(SEND_TIMEOUT_S):
    await hass.services.async_call("notify", service, {"message": message, "title": title}, blocking=True)
```

Notify schema: `message` required string, `title` optional string, `target` and `data` optional [VERIFIED:
`notify/c`]; the message is used as a plain string, not a template [VERIFIED: `notify/l`]. `blocking=True` makes the
handler's exception reach us [VERIFIED: `core`]. Mapping: `ServiceNotFound` → `SendResult(False, "Service
notify.<name> not found")`; `TimeoutError` → `"Timeout after 20 s"`; `HomeAssistantError`/any `Exception` →
`f"{type(err).__name__}: {err}"`; all truncated to 255. Never raises. `available_notify_services` uses
`hass.services.async_services_for_domain("notify")` [VERIFIED signature: `core`].

## 12. Bus events

Fired with `hass.bus.async_fire(event_type, data)` [DEDUCED standard API] from the transitions of a pass. Common data
(English keys): `entry_id`, `calendar_entity_id`, `event_key`, `event_name`, `step_id`, `recipient`, `kind`
(`"step"` or `"missed"`).

| event type                   | from transition                                       | extra data                         |
| ---------------------------- | ----------------------------------------------------- | ---------------------------------- |
| `calendar_nevermiss_sent`    | `SENT`                                                | `attempts`                         |
| `calendar_nevermiss_failed`  | `FAILED`                                              | `attempts`, `error`, `expire_at`   |
| `calendar_nevermiss_expired` | `EXPIRED` (kind step), `NOTICE_EXPIRED` (kind missed) | `notice_created` (bool, step only) |

`ADDED`, `CANCELLED`, `SUPERSEDED`, `NOTICE_CREATED`, `NOTICE_DROPPED` are logged at debug only. A grouped message
fires one event per item.

## 13. Config flow and options flow (`config_flow.py`)

Facts: `ConfigFlow.async_create_entry(..., title, data, ..., options=...)` keyword `options` exists;
`async_set_unique_id(unique_id, *, raise_on_progress=True)`, `_abort_if_unique_id_configured()`;
`async_get_options_flow(config_entry)` static; `OptionsFlowWithReload` exists and reloads the entry when the flow ends
(must not be combined with update listeners); `OptionsFlow.config_entry` is a read-only property — do not assign it
[VERIFIED: `ce`]. Selectors: `EntitySelector(EntitySelectorConfig(domain="calendar"))`, `SelectSelector` with
`options`, `multiple`, `custom_value`, `mode`, `translation_key`, `sort`; `TimeSelector`; `NumberSelector` (`min`,
`max`, `step`, `mode`, `unit_of_measurement`); `BooleanSelector`; `TextSelector` (`multiline`, `multiple`, ...)
[VERIFIED: `h/selector`]. No dedicated notify-service selector exists [VERIFIED: `h/selector`] → `SelectSelector`
with `custom_value=True`.

```python
class NeverMissConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1
    MINOR_VERSION = 1
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult: ...
    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> NeverMissOptionsFlow: ...

class NeverMissOptionsFlow(OptionsFlowWithReload):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult: ...      # general
    async def async_step_reminders(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult: ...
    async def async_step_texts(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult: ...
```

**Config flow, step `user`** (one step, the rest takes defaults so a notifier works after one form):

| field                 | selector                                                                                   | required |
| --------------------- | ------------------------------------------------------------------------------------------ | -------- |
| `calendar_entity`     | `EntitySelector(domain="calendar")`                                                        | yes      |
| `recipients`          | `SelectSelector(options=available_notify_services, multiple, custom_value, mode=dropdown)` | yes      |
| `fallback_recipients` | same                                                                                       | no       |

On submit: normalise names (`normalize_service_name`), `validate_general`, existence check per service
(`unknown_service`). Then `await self.async_set_unique_id(calendar_entity)`; `self._abort_if_unique_id_configured()`
(abort reason `already_configured`) — one notifier per calendar (Q9). Title: the calendar's `friendly_name` or the
entity id. `data = {"calendar_entity": ...}`; `options = {recipients, fallback_recipients} + every default from const`.

**Options flow** — three forms in sequence, the entry is written only after the last one (values carried in
`self._pending`), forms pre-filled with `add_suggested_values_to_schema(schema, current)` [DEDUCED: documented helper on
the flow handler, seen in the options-flow docs search result]:

1. `init`: `recipients`, `fallback_recipients`, `expiry_minutes` (`NumberSelector` box, min 1, max 10080, unit
   `min`), `missed_enabled` (`BooleanSelector`), `missed_expiry_minutes` (same as expiry), `group` (`BooleanSelector`),
   `catch_up` (`SelectSelector` options `latest_only`/`all`, `translation_key="catch_up"`). Errors: as in the config
   step plus `invalid_expiry`.
2. `reminders`: `reminders` (`TextSelector(multiline=True)`, pre-filled by `format_reminder_lines`), `all_day_mode`
   (`SelectSelector` `ignore`/`notify`, `translation_key="all_day_mode"`), `all_day_time` (`TimeSelector`, stored as
   `"HH:MM:SS"` [DEDUCED format]), `all_day_reminders` (multiline). `validate_rules(user_input, missed_enabled from
step 1)`. When the start-entry rule fails, the error is shown here (and the description reminds the user that
   "missed notices" are on in the previous step).
3. `texts`: `title_text`, `ongoing_text`, `past_text`, `missed_text` (`TextSelector`, multiline for the last three).
   `validate_texts`. Then `self.async_create_entry(data=merged_options)`; `OptionsFlowWithReload` reloads the entry
   and the queue survives through the Store (5.2).

The calendar entity is not editable (it is the unique id); to change it, delete and re-add (no reconfigure step, out
of scope).

## 14. Setup, unload, removal, restart (`__init__.py`)

```python
async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool: ...            # services.async_register_services(hass)
async def async_setup_entry(hass: HomeAssistant, entry: NeverMissConfigEntry) -> bool: ...
async def async_unload_entry(hass: HomeAssistant, entry: NeverMissConfigEntry) -> bool: ...
async def async_remove_entry(hass: HomeAssistant, entry: NeverMissConfigEntry) -> None: ...
```

`CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)` [DEDUCED helper name; hassfest wants it when
`async_setup` exists].

`async_setup_entry`: `config = NotifierConfig.from_entry(entry.data, entry.options)`; `store = NeverMissStore(...)`;
`state = await store.async_load(tz)`; `catchup.apply_config(state, config)`; build the coordinator,
`coordinator.async_set_updated_data(snapshot)` (entities have data before the first pass); `entry.runtime_data =
coordinator`; `await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)` [VERIFIED signature: `ce`];
`coordinator.async_start()`. No `ConfigEntryNotReady`: nothing at setup depends on the calendar or notify services —
a missing calendar is a read failure handled by the loop, so the queue keeps retrying.

`async_unload_entry`: `ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)` [VERIFIED: `ce`];
timers are cancelled by `async_on_unload`; then `await coordinator.async_shutdown_save()` (waits for the lock, saves).

`async_remove_entry`: `await async_remove_store(hass, entry.entry_id)`.

**Restart behaviour.** Persisted: pending items with their event copies, notices, ledger, `last_scan_at`, last
error/success. Not persisted: timers, lock, snapshot — recreated at setup and recomputed from the state and the
current time. After a restart the first pass (on `async_at_started`) reads with the look-back extended to
`last_scan_at` (capped at 7 days): still-due steps are sent (latest only by default), start steps that expired during
the outage become notices, other expired steps are dropped without messages. Retries resume from the stored
`attempts`. There is no "fresh data, skip the call" logic: the data source is a local action and freshness matters
every minute; the template's freshness rule does not fit a notifier (deliberate deviation). Entities show stored
counters at once after setup; they never show something older than the last pass (one minute).

## 15. Entities

Base class `NeverMissEntity(CoordinatorEntity[NeverMissCoordinator])` in `entity.py`: `_attr_has_entity_name = True`,
`unique_id = f"{entry.entry_id}_{key}"`, `DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=entry.title,
entry_type=DeviceEntryType.SERVICE)` [DEDUCED standard API]. Names come from `translation_key`.

| platform        | key / translation_key | state                                                       | attributes (English keys)                                                                                                     |
| --------------- | --------------------- | ----------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `sensor`        | `pending`             | `pending_count` (int, `state_class=measurement`, unit none) | `missed_count`, `items` (≤ 20 dicts: `event_name`, `event_key`, `step_id`, `recipient`, `attempts`, `notify_at`, `expire_at`) |
| `sensor`        | `last_error`          | `last_error.message` truncated to 255, `None` → unknown     | `at`, `recipient`, `step_id`, `event_key`, `event_name`                                                                       |
| `sensor`        | `last_success`        | `last_success.at` (`device_class=timestamp`)                | `recipient`, `step_id`, `event_key`, `event_name`                                                                             |
| `binary_sensor` | `send_problem`        | `failing_count > 0` (`device_class=problem`)                | `failing_count`                                                                                                               |

`items` is excluded from the recorder with `_unrecorded_attributes = frozenset({"items"})` [DEDUCED attribute name]
and capped at 20 to bound state size. Event titles are values from the source and keep the source's language. The
`last_error` sensor gets `entity_category=diagnostic`.

## 16. Actions (`services.py`, `services.yaml`)

Registered in `async_setup` with `hass.services.async_register` [VERIFIED rule: `qs/action`]. Each takes
`config_entry_id` (`ConfigEntrySelector(integration=DOMAIN)` in `services.yaml`). Lookup per the rule: entry not
found → `ServiceValidationError(translation_domain=DOMAIN, translation_key="entry_not_found")`; not loaded →
`entry_not_loaded` [VERIFIED pattern: `qs/action`].

| action                                 | fields                                                            | effect                                                                                                                                                                         | response                                                       |
| -------------------------------------- | ----------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------- | ------------ |
| `calendar_nevermiss.run_now`           | `config_entry_id` (optional: all loaded entries)                  | `await coordinator.async_refresh()` (skipped if a pass is running)                                                                                                             | none                                                           |
| `calendar_nevermiss.resend`            | `config_entry_id`, `event_key`, `step_id`, `recipient` (optional) | `catchup.forget`: removes the ledger entries; if the step is still due the next pass (run right away) re-queues it. `0` removed → `ServiceValidationError` `nothing_to_resend` | none                                                           |
| `calendar_nevermiss.clear_queue`       | `config_entry_id`                                                 | `catchup.clear_queue`: every pending item and notice removed, pending steps written to the ledger as `CANCELLED` so the next scan does not re-add them, no notice; saved       | none                                                           |
| `calendar_nevermiss.test_notification` | `config_entry_id`                                                 | sends a fixed test text (fr/en by `hass.config.language`) to every recipient and fallback recipient, outside the queue                                                         | `SupportsResponse.OPTIONAL`: `{"results": {"<recipient>": "ok" | "<error>"}}` |

Schemas: `probatio.Schema({probatio.Required("config_entry_id"): cv.string, ...})` (fact 0.1.2). The "resend"
semantics are narrower than the plan's "remet une étape au stock": a step can only be re-sent while it is due (it needs
its event from a calendar read) — Q14.

## 17. Diagnostics (`diagnostics.py`)

`async_get_config_entry_diagnostics(hass, entry)` → `{"entry": {"data": ..., "options": async_redact_data(options,
{"recipients", "fallback_recipients"})}, "state": {"pending_count", "missed_count", "ledger_count", "last_scan_at",
"last_pass_at", "last_read_ok", "last_error": {without recipient and event_name}}}` [DEDUCED: `async_redact_data` from
`homeassistant.components.diagnostics`]. No event titles (personal data).

## 18. Translations

`strings.json` (English source) mirrored in `translations/en.json` and `translations/fr.json`:

- `config.step.user` (title, description, `data`, `data_description` for the three fields), `config.error` (`no_recipients`,
  `unknown_service`, `fallback_overlap`), `config.abort.already_configured`.
- `options.step.init|reminders|texts` with `data` and `data_description` (the reminder fields explain the
  `offset | text` line format and the list of markers), `options.error` (every code of section 9).
- `selector.catch_up.options.{latest_only,all}`, `selector.all_day_mode.options.{ignore,notify}`.
- `entity.sensor.{pending,last_error,last_success}.name`, `entity.binary_sensor.send_problem.name`.
- `services.{run_now,resend,clear_queue,test_notification}` with `name`, `description`, `fields`.
- `exceptions.{entry_not_found,entry_not_loaded,nothing_to_resend}.message`.

Default reminder texts are French constants (owner: "French default texts"), whatever the UI language (Q10).

## 19. Errors — who raises what, what the user sees

| situation                                           | where              | handling                                                    | user sees                                               |
| --------------------------------------------------- | ------------------ | ----------------------------------------------------------- | ------------------------------------------------------- |
| calendar missing/unavailable/provider error/timeout | `calendar_reader`  | `CalendarReadError` → pass without add/cancel               | warning log once per streak; queue keeps going          |
| malformed event in response                         | `models`           | item skipped                                                | debug log                                               |
| notify service missing / raises / times out         | `sender`           | `SendResult(False, msg)` → retry next minute                | `last_error` sensor, `send_problem` on, `_failed` event |
| step expires undelivered                            | `catchup`          | removed; start step → notices                               | `_expired` event; notice later                          |
| notice expires                                      | `catchup`          | removed                                                     | warning log, `_expired` event (kind missed)             |
| corrupt / unreadable store                          | `Store` / `models` | empty state (Store renames the file) or bad records dropped | warning log (+ Store's own issue)                       |
| unexpected exception in a pass                      | `coordinator`      | propagates out of `_async_update_data` as `UpdateFailed`    | entities unavailable until the next good pass           |
| bad options                                         | `config_flow`      | form error                                                  | translated field error                                  |
| action on unknown/unloaded entry                    | `services`         | `ServiceValidationError` with translation key               | translated error                                        |

No `ConfigEntryNotReady` and no `ConfigEntryAuthFailed` (no authentication, nothing required at setup).

## 20. `manifest.json`

`"config_flow": true`, `"dependencies": ["calendar", "notify"]`, `"iot_class": "calculated"`,
`"integration_type": "service"`, `"requirements": []`, version bumped at release. `calculated` replaces the template's
`cloud_polling`: the integration polls nothing itself [DEDUCED from the iot_class definitions].

## 21. Test plan (single `integration` scope, 95 % branch coverage)

All tests live in `tests/` and count toward the one `integration` gate (`scripts/test`, `--cov-branch`,
`coverage_fail_under = 95`). Pure modules are tested **without** the `hass` fixture (plain functions, fixed `now`,
`ZoneInfo("Europe/Paris")`), so they are fast and cover most branches. Fixtures in `tests/fixtures/`:
`get_events_timed.json`, `get_events_all_day.json`, `get_events_multi_day.json`, `get_events_recurring.json`,
`get_events_malformed.json`, shaped as section 4.1 (`{"calendar.test": {"events": [...]}}`, no `uid`).

| file                                      | covers                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| ----------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `test_models.py`                          | rule step ids; `NotifierConfig.from_entry` defaults; parsing timed/all-day/mixed/naive/missing/cancelled items; malformed response → `ModelError`; `event_key` stable across tz representations, changes with time and title, uid branch; state `to_dict`/`from_dict` round trip, bad records dropped                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `test_templates.py`                       | validate: ok, unknown marker, `{{ }}`, unbalanced, format spec, attribute access; render: missing value → `""`, unknown left verbatim; humanize fr/en boundaries (0, 59, 60, 90, 1439, 1440, 1500, 2880 min; 0/1/2 days); `format_when` timed/all-day, all-day end shown inclusive; truncate                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `test_validation.py`                      | line grammar, `+15`, blanks, first `                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | ` split, every error code of section 9, missed-enabled rule for timed and all-day, all-day ignored, service name normalisation, round trip format/parse |
| `test_planner.py`                         | steps for negative/zero/positive offsets, several rules, all-day d2/d1/d0 at 08:00, multi-day first day only, ignore mode, timed events ignore all-day rules; DST spring gap and autumn fold (Europe/Paris 2027-03-28, 2027-10-31), day rule crossing DST; read window with and without negative offsets, all-day, after outage, 7-day cap; status at start-1 s / start / end-1 s / end, all-day exclusive end; `choose_text` table                                                                                                                                                                                                                                                                                                            |
| `test_catchup.py`                         | add due step; skip ledger; refresh copy; expiry at `expire_at - 1 s` / `expire_at`; latest_only with three due steps (only latest attempted, held ones superseded on success, held `o0` expiring with no later delivery → notice); `all` order; start step expiry → notice, non-start → none, `o-15` delivered then `o0` expired → notice; `missed_enabled=False` → none; fallback dedup with `missed_by`; notice dropped when a later step is delivered; outage: unseen expired `o0` with `notify_at > last_scan_at` → notice, `<=` or first run → nothing; cancellation only with a read and window coverage; read failure → no add/cancel; per-recipient failure isolation; grouping; `apply_config`; `clear_queue`; `forget`; ledger purge |
| `test_calendar_reader.py`                 | (hass) a fake `calendar.get_events` handler registered on `hass.services` with `SupportsResponse.ONLY`: happy path through the real `async_call`; missing service, handler raising `HomeAssistantError`, timeout (patched constant), malformed response → `CalendarReadError`                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `test_sender.py`                          | (hass) fake `notify.alice` / `notify.bob`; success with `message`/`title`; `ServiceNotFound`; handler raising; timeout; `available_notify_services` excludes `send_message`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `test_init.py`                            | setup/unload/remove with `MockConfigEntry`; store removed on removal; queue saved at unload and reloaded; options change reloads without losing pending items                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `test_coordinator.py`                     | (hass, `freezer`, reader/sender patched at module boundary) pass at second 0; lock skip; one of three recipients failing → only it retried, others never duplicated; retry over minutes then success; retry until expiry then notice; calendar failing for several passes → nothing removed; event deleted/moved → cancelled; restart in the middle of a retry with `hass_storage` pre-filled → resumes with stored attempts; multi-hour outage (`last_scan_at` hours ago) → one grouped notice, no stale reminders; first pass waits for `async_at_started`; bus events payloads; unexpected exception → entities unavailable then recover                                                                                                    |
| `test_config_flow.py`                     | user step: success (data/options/unique id/title), `no_recipients`, `unknown_service`, `fallback_overlap`, duplicate calendar → abort; options flow: three steps, each error code reachable, missed rule errors, values saved and entry reloaded                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `test_sensor.py`, `test_binary_sensor.py` | states and attributes from a pre-filled store; items capped at 20; state truncated to 255; problem on/off                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `test_services.py`                        | each action: entry not found / not loaded; `run_now` all entries; `resend` nothing → error, due step re-sent; `clear_queue` writes `CANCELLED` and nothing returns next pass; `test_notification` response per recipient                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `test_diagnostics.py`                     | recipients redacted, counts present                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |

Real-world checks that stay manual (plan "Niveau 3"): paste real `calendar.get_events` output for timed, all-day,
recurring and multi-day events on the owner's calendar, confirm the date formats and the absence of `uid`, then turn
them into fixtures.

## 22. Ordered implementation list (one commit each)

Production items are for `ha-developer`; after each, `ha-test-writer` adds the matching test file as its own commit
(`test: ...`). Pure modules first, so most logic is tested before any HA code exists.

1. `const.py` — constants, enums, defaults, limits (and `manifest.json`: `config_flow`, `dependencies`, `iot_class`).
2. `models.py` — dataclasses, (de)serialisation, `event_from_response_item`, `parse_get_events_response`, `event_key`.
3. `templates.py` — tokenizer, validation, rendering, humanised durations, date formatting.
4. `validation.py` — line parsing/formatting, option validation, error codes.
5. `planner.py` — read window, steps, all-day/DST, status, text choice.
6. `catchup.py` — reconcile, expiry, notices, catch-up selection, results, purge, clear/forget.
7. `store.py` — `NeverMissStore`, schema v1, removal helper.
8. `calendar_reader.py` — `calendar.get_events` call and error mapping.
9. `sender.py` — notify call, timeout, error mapping, service listing.
10. `coordinator.py` — snapshot, pass orchestration, timer, lock, bus events, action helpers.
11. `__init__.py` — setup/unload/remove entry, runtime data, `CONFIG_SCHEMA` (platform list empty until 13–14).
12. `config_flow.py` + `strings.json`/translations for config and options — user step and three-step options flow.
13. `entity.py` + `sensor.py` + entity translations — three sensors.
14. `binary_sensor.py` + translation — problem sensor.
15. `services.py` + `services.yaml` + service/exception translations — four actions registered in `async_setup`.
16. `diagnostics.py`.
17. `translations/fr.json` complete review and `README.md` configuration section.

## 23. Open questions for the owner

- **Q1 — No `uid` from `calendar.get_events` (verified).** The event key is a fingerprint including the title, so
  editing an event's title while one of its steps is due re-sends that step. Accept, or drop the title from the key
  (risk: two events with the same start and end merge), or read the calendar entity directly (`async_get_events`,
  internal API, gives `uid`) instead of the action — which `CLAUDE.md` currently excludes?
- **Q2 — `missed_enabled` option.** Added so that the "entry at offset 0 / 0 days is required" rule applies only when
  notices are wanted. OK, or should notices be always on (and `0` always required)?
- **Q3 — Start step missed after an earlier reminder was delivered.** `o-15` delivered, `o0` expires undelivered →
  this design sends a notice (literal reading of the owner rule). Confirm.
- **Q4 — Held versus superseded.** In `latest_only`, earlier due steps are held and become "superseded" only when a
  later step is delivered, so a failing `o30` cannot hide an undelivered `o0`. Confirm.
- **Q5 — Drop a queued notice when a later step of the same event reaches the recipient.** Proposed yes (not for
  fallback notices).
- **Q6 — `missed_expiry_minutes` default 1440** (from `CLAUDE.md`, "to confirm").
- **Q7 — Fallback recipients** get one notice per event, with the same `missed` text (no marker for who missed it).
  Want a `{missed_by}` marker?
- **Q8 — Reminder editing UI.** Multi-line `offset | text` text field (safe) versus `ObjectSelector` list (nicer,
  rendering in config flows not verified). Storage format allows switching later.
- **Q9 — One notifier per calendar** (unique id = calendar entity id). Or allow several notifiers per calendar (e.g.
  different recipients), with a generated unique id? A renamed calendar entity requires re-creating the notifier.
- **Q10 — Language of defaults and formats.** French default texts always, or chosen by the HA language? Duration
  wording ("1 h 30", "1 jour 3 h", "0 jour") and date formats (`%d/%m/%Y %H:%M`) to confirm.
- **Q11 — Length caps.** Message 4000 characters, title 250, event fields 500. Fine for your notify services?
- **Q12 — Reading the calendar every minute.** Some providers may call a remote API on each `get_events` (not checked).
  Accept 1440 reads per day per notifier, or read every N minutes while retries stay per minute?
- **Q13 — Events with status `CANCELLED`** are treated as absent (their pending steps are cancelled). OK?
- **Q14 — `resend` semantics.** Only re-sends a step that is still due (it forgets the delivery). The plan's "put a
  step back in the queue" for an expired step would need the event copy in the ledger. Enough for testing?
- **Q15 — `clear_queue`** also clears missed notices; `test_notification` also targets fallback recipients. OK?
- **Q16 — A service both recipient and fallback** is refused by the form. OK?
- **Q17 — Notify failures that HA does not report** (mobile app via cloud push logs errors instead of raising,
  verified): nothing the integration can retry. Should we later support the entity-based `notify.send_message`, or is
  the fallback recipient the answer?
