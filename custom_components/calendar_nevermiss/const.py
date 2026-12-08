"""Constants, enums, defaults and limits of the Calendar NeverMiss integration.

Pure module: it imports nothing from Home Assistant, so it can be used (and tested) without an instance.
"""

from datetime import timedelta
from enum import StrEnum
from typing import Final

DOMAIN: Final = "calendar_nevermiss"
# Platform names; __init__.py turns them into the Platform enum.
PLATFORMS: Final = ("sensor", "binary_sensor")

# Home Assistant domains the integration talks to (plain strings; this module stays free of Home Assistant).
NOTIFY_DOMAIN: Final = "notify"
CALENDAR_DOMAIN: Final = "calendar"

MINUTES_PER_HOUR: Final = 60
MINUTES_PER_DAY: Final = 24 * MINUTES_PER_HOUR

# Config entry data.
CONF_CALENDAR_ENTITY: Final = "calendar_entity"

# Config entry options.
CONF_RECIPIENTS: Final = "recipients"
CONF_FALLBACK_RECIPIENTS: Final = "fallback_recipients"
CONF_TIMED_MODE: Final = "timed_mode"
CONF_TIMED_IGNORED_LOG: Final = "timed_ignored_log"
CONF_REMINDERS: Final = "reminders"
CONF_ALL_DAY_MODE: Final = "all_day_mode"
CONF_ALL_DAY_IGNORED_LOG: Final = "all_day_ignored_log"
CONF_ALL_DAY_TIME: Final = "all_day_time"
CONF_ALL_DAY_REMINDERS: Final = "all_day_reminders"
# Stored as integer minutes; the form edits them as a text duration (``30min``, ``1d``) under the same keys.
CONF_EXPIRY_MINUTES: Final = "expiry_minutes"
CONF_MISSED_EXPIRY_MINUTES: Final = "missed_expiry_minutes"
CONF_MISSED_ENABLED: Final = "missed_enabled"
CONF_GROUP: Final = "group"
CONF_TITLE_TEXT: Final = "title_text"
CONF_ONGOING_TEXT: Final = "ongoing_text"
CONF_PAST_TEXT: Final = "past_text"
CONF_MISSED_TEXT: Final = "missed_text"
# Hide and replace pages; the form field names equal the stored keys.
CONF_HIDDEN_WORDS: Final = "hidden_words"
CONF_HIDDEN_PATTERN: Final = "hidden_pattern"
CONF_REPLACEMENTS: Final = "replacements"

# Keys of one reminder, in the stored rules and in the items of the reminder lists of the forms (object selectors).
ITEM_OFFSET: Final = "offset"
ITEM_DAYS: Final = "days"
ITEM_TEXT: Final = "text"
# Keys of one word replacement, stored and in the items of the replacement list of the form.
ITEM_SEARCH: Final = "search"
ITEM_REPLACE: Final = "replace"

# Form-only fields of the reminder pages (never stored keys): the start reminder is set by a box and its text, outside
# the list, and folded into the stored rules as the entry at offset 0 (timed) or at 0 days (all-day).
FORM_START_REMINDER: Final = "start_reminder"
FORM_START_TEXT: Final = "start_text"
FORM_SAME_DAY_REMINDER: Final = "same_day_reminder"
FORM_SAME_DAY_TEXT: Final = "same_day_text"


class KindMode(StrEnum):
    """What to do with one kind of events (timed or all-day).

    Attributes:
        IGNORE (str): Events of this kind are never notified.
        NOTIFY (str): Events of this kind are notified with their reminders.

    """

    IGNORE = "ignore"
    NOTIFY = "notify"


class EventStatus(StrEnum):
    """Where an event stands relative to the current time.

    Attributes:
        FUTURE (str): The event has not started.
        ONGOING (str): The event has started and has not ended.
        PAST (str): The event has ended.

    """

    FUTURE = "future"
    ONGOING = "ongoing"
    PAST = "past"


class Outcome(StrEnum):
    """How a step ended for one recipient (ledger entry).

    Attributes:
        SENT (str): The message was delivered.
        SUPERSEDED (str): A later step of the event was delivered instead.
        EXPIRED (str): The step expired without delivery.
        CANCELLED (str): The step was cancelled as its event vanished from a read; it is queued again if the event
        comes back while the step is still due.
        DISMISSED (str): The step was removed on purpose by ``clear_queue``; it is not queued again.

    """

    SENT = "sent"
    SUPERSEDED = "superseded"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    DISMISSED = "dismissed"


# Defaults. Expiries and reminder offsets are in minutes.
DEFAULT_EXPIRY_MINUTES: Final = 30
DEFAULT_MISSED_EXPIRY_MINUTES: Final = 1440
DEFAULT_ALL_DAY_TIME: Final = "08:00:00"
DEFAULT_TIMED_MODE: Final = KindMode.NOTIFY
DEFAULT_ALL_DAY_MODE: Final = KindMode.NOTIFY
DEFAULT_TIMED_IGNORED_LOG: Final = False
DEFAULT_ALL_DAY_IGNORED_LOG: Final = False
DEFAULT_GROUP: Final = False
DEFAULT_MISSED_ENABLED: Final = True
# The texts of the default rules come from DefaultTexts (language of Home Assistant).
DEFAULT_REMINDER_OFFSETS: Final = (-15, 0)
DEFAULT_ALL_DAY_DAYS: Final = (1, 0)
# Language neutral, so a constant.
DEFAULT_TITLE_TEXT: Final = "{calendar_name}"

# Translation keys of the default texts, under "common" in strings.json.
TK_REMINDER_BEFORE: Final = "default_reminder_before"
TK_REMINDER_START: Final = "default_reminder_start"
TK_ALL_DAY_BEFORE: Final = "default_all_day_before"
TK_ALL_DAY_START: Final = "default_all_day_start"
TK_ONGOING: Final = "default_ongoing"
TK_PAST: Final = "default_past"
TK_MISSED: Final = "default_missed"
TK_TEST_TITLE: Final = "test_notification_title"
TK_TEST_MESSAGE: Final = "test_notification_message"
DEFAULT_TEXT_KEYS: Final = (
    TK_REMINDER_BEFORE,
    TK_REMINDER_START,
    TK_ALL_DAY_BEFORE,
    TK_ALL_DAY_START,
    TK_ONGOING,
    TK_PAST,
    TK_MISSED,
    TK_TEST_TITLE,
    TK_TEST_MESSAGE,
)
# Used only if a key is absent even in English (a packaging bug).
MISSING_TEXT_FALLBACK: Final = "{event_name}"

# Words of the "Test a reminder" page of the options, under "common" in strings.json. Not default texts, so not in
# DEFAULT_TEXT_KEYS: three of them hold the {duration} placeholder, which the marker check would refuse.
TK_TEST_EVENT_NAME: Final = "test_event_name"
TK_TEST_LABEL_TIMED_BEFORE: Final = "test_label_timed_before"
TK_TEST_LABEL_TIMED_START: Final = "test_label_timed_start"
TK_TEST_LABEL_TIMED_AFTER: Final = "test_label_timed_after"
TK_TEST_LABEL_ALL_DAY_BEFORE: Final = "test_label_all_day_before"
TK_TEST_LABEL_ALL_DAY_SAME_DAY: Final = "test_label_all_day_same_day"
TK_TEST_LABEL_MISSED: Final = "test_label_missed"
TK_TEST_LABEL_BACK: Final = "test_label_back"
TEST_LABEL_KEYS: Final = (
    TK_TEST_EVENT_NAME,
    TK_TEST_LABEL_TIMED_BEFORE,
    TK_TEST_LABEL_TIMED_START,
    TK_TEST_LABEL_TIMED_AFTER,
    TK_TEST_LABEL_ALL_DAY_BEFORE,
    TK_TEST_LABEL_ALL_DAY_SAME_DAY,
    TK_TEST_LABEL_MISSED,
    TK_TEST_LABEL_BACK,
)
# Replaced (str.replace) by a compact duration in the *_before and *_after labels.
DURATION_PLACEHOLDER: Final = "{duration}"
# Form-only field of the test page, never stored.
FORM_TEST_REMINDER: Final = "reminder"
# Values of the test dropdown besides the step ids (o-15, o0, d1, d0, ...).
TEST_CHOICE_MISSED: Final = "missed"
TEST_CHOICE_BACK: Final = "back"

# Limits.
# Minutes: 7 days before the start, 7 days after it.
OFFSET_MIN: Final = -10080
OFFSET_MAX: Final = 10080
# Days before the start, for all-day events.
DAYS_MIN: Final = 0
DAYS_MAX: Final = 7
# 6 minutes to 7 days, inclusive; the same bounds apply to the missed notice lifetime.
EXPIRY_MINUTES_MIN: Final = 6
EXPIRY_MINUTES_MAX: Final = 10080
# A read-window cap, not an expiry.
OUTAGE_LOOKBACK_CAP: Final = timedelta(days=7)
LEDGER_RETENTION: Final = OUTAGE_LOOKBACK_CAP + timedelta(days=1)
READ_TIMEOUT_S: Final = 30
SEND_TIMEOUT_S: Final = 20
SAVE_DELAY_S: Final = 5
# Per stored text option.
TEXT_MAX_LEN: Final = 1000
# One hidden word, the hidden pattern, one text to replace, one replacement (one cap: one {max} per page).
FILTER_TEXT_MAX_LEN: Final = 200
# Summary, description and location kept in snapshots.
EVENT_FIELD_MAX_LEN: Final = 500
MESSAGE_MAX_LEN: Final = 4000
TITLE_MAX_LEN: Final = 250
STATE_MAX_LEN: Final = 255
ATTR_ITEMS_MAX: Final = 20

# Bus events and actions.
EVENT_SENT: Final = f"{DOMAIN}_sent"
EVENT_FAILED: Final = f"{DOMAIN}_failed"
EVENT_EXPIRED: Final = f"{DOMAIN}_expired"
SERVICE_RUN_NOW: Final = "run_now"
SERVICE_RESEND: Final = "resend"
SERVICE_CLEAR_QUEUE: Final = "clear_queue"
SERVICE_TEST_NOTIFICATION: Final = "test_notification"
# Entity-targeted, needs an entity_id: never offered as a recipient.
EXCLUDED_NOTIFY_SERVICES: Final = frozenset({"send_message"})

# Repairs: the issue opened when the stored data was written by a newer version. Pure, so that __init__.py and
# repairs.py share them without importing each other.
# Translation key of the issue, and prefix of its id.
ISSUE_UNSUPPORTED_STORAGE: Final = "unsupported_storage_version"
# Key, in the data of the issue, of the id of the config entry concerned.
ISSUE_DATA_ENTRY_ID: Final = "entry_id"


def unsupported_storage_issue_id(entry_id: str) -> str:
    """Return the id of the "stored data from a newer version" issue of a config entry.

    Args:
        entry_id (str): The id of the config entry.

    Returns:
        str: The issue id, ``unsupported_storage_version_<entry_id>``.

    """
    return f"{ISSUE_UNSUPPORTED_STORAGE}_{entry_id}"
