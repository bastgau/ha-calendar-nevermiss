"""Parsing and validation of the options of the Calendar NeverMiss integration.

The reminder lists are edited as lists of objects (object selectors), one item per rule: a duration typed as text and a
text. The duration is ``-15``, ``2h``, ``4h35``, ``1d12h``... for timed events and ``1``, ``1d`` for all-day events; the
start reminder (offset 0, or 0 days) is set by a box and its text outside the list. The
two expiries are edited as a text duration with a unit (``30min``, ``2h``, ``1d``). Pure module: it imports nothing from Home Assistant, so a form
error is a ``FieldError`` (field, code, placeholders) that the config flow translates.

"""

from __future__ import annotations

from collections.abc import Mapping
import dataclasses
from dataclasses import dataclass
import re
from typing import TYPE_CHECKING, Any, Final, cast

from .const import (
    CONF_ALL_DAY_MODE,
    CONF_ALL_DAY_REMINDERS,
    CONF_EXPIRY_MINUTES,
    CONF_FALLBACK_RECIPIENTS,
    CONF_HIDDEN_PATTERN,
    CONF_HIDDEN_WORDS,
    CONF_MISSED_ENABLED,
    CONF_MISSED_EXPIRY_MINUTES,
    CONF_MISSED_TEXT,
    CONF_ONGOING_TEXT,
    CONF_PAST_TEXT,
    CONF_RECIPIENTS,
    CONF_REMINDERS,
    CONF_REPLACEMENTS,
    CONF_TIMED_MODE,
    CONF_TITLE_TEXT,
    DAYS_MAX,
    DAYS_MIN,
    DEFAULT_ALL_DAY_MODE,
    DEFAULT_MISSED_ENABLED,
    DEFAULT_TIMED_MODE,
    EXPIRY_MINUTES_MAX,
    EXPIRY_MINUTES_MIN,
    FILTER_TEXT_MAX_LEN,
    FORM_SAME_DAY_REMINDER,
    FORM_SAME_DAY_TEXT,
    FORM_START_REMINDER,
    FORM_START_TEXT,
    ITEM_DAYS,
    ITEM_OFFSET,
    ITEM_REPLACE,
    ITEM_SEARCH,
    ITEM_TEXT,
    MINUTES_PER_DAY,
    MINUTES_PER_HOUR,
    OFFSET_MAX,
    OFFSET_MIN,
    TEXT_MAX_LEN,
    KindMode,
)
from .models import AllDayRule, ReminderRule, service_names
from .templates import KNOWN_MARKERS, MISSED_MARKERS, TemplateError, truncate, validate_template
from .titles import compile_pattern, hidden_words, replacement_list

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

__all__ = [
    "ERROR_DUPLICATE_DAYS",
    "ERROR_DUPLICATE_OFFSET",
    "ERROR_EMPTY_SEARCH",
    "ERROR_EMPTY_TEXT",
    "ERROR_FALLBACK_OVERLAP",
    "ERROR_INVALID_DAYS",
    "ERROR_INVALID_DURATION",
    "ERROR_INVALID_EXPIRY",
    "ERROR_INVALID_LINE",
    "ERROR_INVALID_OFFSET",
    "ERROR_INVALID_PATTERN",
    "ERROR_INVALID_TEMPLATE",
    "ERROR_MISSED_REQUIRES_DAY0",
    "ERROR_MISSED_REQUIRES_START",
    "ERROR_MISSED_REQUIRES_ZERO",
    "ERROR_NOTHING_TO_NOTIFY",
    "ERROR_NO_RECIPIENTS",
    "ERROR_NO_REMINDERS",
    "ERROR_PATTERN_MATCHES_EMPTY",
    "ERROR_SAME_DAY_IN_LIST",
    "ERROR_START_IN_LIST",
    "ERROR_TEXT_TOO_LONG",
    "ERROR_UNKNOWN_MARKER",
    "FieldError",
    "OptionsInvalid",
    "format_all_day_reminders",
    "format_days",
    "format_duration_minutes",
    "format_reminders",
    "hide_options",
    "parse_all_day_page",
    "parse_days",
    "parse_duration_minutes",
    "parse_expiry_minutes",
    "parse_timed_page",
    "replacement_options",
    "start_rule_text",
    "validate_all_day",
    "validate_combination",
    "validate_general",
    "validate_hide",
    "validate_missed_enabled",
    "validate_replacements",
    "validate_texts",
    "validate_timed",
]

# Durations, tried in order on the lowercase string without whitespace and without sign; full match only. The groups
# are ``d`` (days), ``h`` (hours) and ``m`` (minutes). A bare number counts as minutes alone (``15``) or right after
# ``h`` (``4h35``); elsewhere minutes need ``min``. The lookahead refuses the empty string. Numbers are capped at 18
# digits so that ``int`` never meets its digit limit. ``j`` (French "jour") is a synonym of ``d``.
_DURATION_PATTERNS: Final[list[re.Pattern[str]]] = [
    re.compile(r"(?P<m>[0-9]{1,18})"),
    re.compile(r"(?=[0-9])(?:(?P<d>[0-9]{1,18})[dj])?(?:(?P<h>[0-9]{1,18})h)?(?:(?P<m>[0-9]{1,18})min)?"),
    re.compile(r"(?:(?P<d>[0-9]{1,18})[dj])?(?P<h>[0-9]{1,18})h(?P<m>[0-9]{1,18})"),
]
# Days of an all-day reminder, tried in order, same conventions: ``2``, ``2d`` or ``2j``.
_DAYS_PATTERNS: Final[list[re.Pattern[str]]] = [
    re.compile(r"(?P<d>[0-9]{1,18})"),
    re.compile(r"(?P<d>[0-9]{1,18})[dj]"),
]
_LINE_PLACEHOLDER_MAX_LEN: Final = 60

ERROR_INVALID_LINE: Final = "invalid_line"
ERROR_INVALID_OFFSET: Final = "invalid_offset"
ERROR_INVALID_DAYS: Final = "invalid_days"
ERROR_DUPLICATE_OFFSET: Final = "duplicate_offset"
ERROR_DUPLICATE_DAYS: Final = "duplicate_days"
ERROR_NO_REMINDERS: Final = "no_reminders"
ERROR_EMPTY_TEXT: Final = "empty_text"
ERROR_TEXT_TOO_LONG: Final = "text_too_long"
ERROR_UNKNOWN_MARKER: Final = "unknown_marker"
ERROR_INVALID_TEMPLATE: Final = "invalid_template"
ERROR_MISSED_REQUIRES_START: Final = "missed_requires_start_reminder"
ERROR_MISSED_REQUIRES_DAY0: Final = "missed_requires_day0_reminder"
ERROR_MISSED_REQUIRES_ZERO: Final = "missed_requires_zero_reminders"
ERROR_INVALID_EXPIRY: Final = "invalid_expiry"
ERROR_INVALID_DURATION: Final = "invalid_duration"
ERROR_NOTHING_TO_NOTIFY: Final = "nothing_to_notify"
ERROR_NO_RECIPIENTS: Final = "no_recipients"
ERROR_FALLBACK_OVERLAP: Final = "fallback_overlap"
ERROR_START_IN_LIST: Final = "start_in_list"
ERROR_SAME_DAY_IN_LIST: Final = "same_day_in_list"
ERROR_INVALID_PATTERN: Final = "invalid_pattern"
ERROR_PATTERN_MATCHES_EMPTY: Final = "pattern_matches_empty"
ERROR_EMPTY_SEARCH: Final = "empty_search"


@dataclass(frozen=True, slots=True)
class FieldError:
    """An error of one form field.

    Attributes:
        field (str): The option key of the field.
        code (str): The error code, a key under ``options.error`` in the translations.
        placeholders (dict[str, str]): The values the translated message needs, e.g. ``{"value": "99999"}``.

    """

    field: str
    code: str
    placeholders: dict[str, str] = dataclasses.field(default_factory=dict[str, str])


class OptionsInvalid(ValueError):  # noqa: N818
    """The options are invalid.

    Attributes:
        errors (list[FieldError]): Every error found.

    """

    def __init__(self, errors: list[FieldError]) -> None:
        """Initialise the error.

        Args:
            errors (list[FieldError]): Every error found.

        """
        super().__init__(", ".join(f"{error.field}: {error.code}" for error in errors))
        self.errors = errors


def _text_errors(field_name: str, text: str, allowed: frozenset[str]) -> list[FieldError]:
    """Check one text: not empty, not too long, a valid template.

    Args:
        field_name (str): The option key the text belongs to.
        text (str): The text.
        allowed (frozenset[str]): The markers the text may use.

    Returns:
        list[FieldError]: At most one error.

    """
    if not text.strip():
        return [FieldError(field_name, ERROR_EMPTY_TEXT)]
    if len(text) > TEXT_MAX_LEN:
        return [FieldError(field_name, ERROR_TEXT_TOO_LONG, {"max": str(TEXT_MAX_LEN)})]
    try:
        validate_template(text, allowed)
    except TemplateError as err:
        if err.marker is not None:
            return [FieldError(field_name, ERROR_UNKNOWN_MARKER, {"marker": err.marker})]
        return [FieldError(field_name, ERROR_INVALID_TEMPLATE)]
    return []


def _split_sign(text: str) -> tuple[int, str]:
    """Normalise a duration text and read its sign.

    Args:
        text (str): The text typed by the user, e.g. ``- 1 D 2 h``.

    Returns:
        tuple[int, str]: The sign (``-1`` or ``1``) and the rest, lowercase and without any whitespace.

    """
    compact = "".join(text.split()).lower()
    if compact.startswith("-"):
        return -1, compact[1:]
    return 1, compact.removeprefix("+")


def parse_duration_minutes(text: str) -> int | None:
    """Read the offset of a timed reminder as a number of minutes.

    Every whitespace is removed, the text is lowercased, an optional sign is read (``-`` before the start, ``+`` or
    nothing after), then ``_DURATION_PATTERNS`` are tried in order, full match only. Accepted: ``15`` (minutes),
    ``15min``, ``2h``, ``4h35`` or ``4h05`` (a bare number counts as minutes only right after ``h``), ``6d`` and the
    combinations ``[d][h][min]`` such as ``1d2h``, ``1d2h30`` or ``-1d12h``; ``j`` (jour) is a synonym of ``d``
    (``6j``, ``1j2h``). The bounds are not checked here.

    Args:
        text (str): The left part of a reminder line.

    Returns:
        int | None: The signed number of minutes, or None when the text is not a duration.

    """
    sign, rest = _split_sign(text)
    for pattern in _DURATION_PATTERNS:
        match = pattern.fullmatch(rest)
        if match is None:
            continue
        groups = match.groupdict()
        days, hours, minutes = (int(groups.get(key) or 0) for key in ("d", "h", "m"))
        return sign * (days * MINUTES_PER_DAY + hours * MINUTES_PER_HOUR + minutes)
    return None


def parse_expiry_minutes(text: object) -> int | None:
    """Read an expiry (a lifetime) as a number of minutes.

    Same syntax as the offset of a timed reminder (``15min``, ``2h``, ``1h30``, ``1d``, ``1j``) with two differences: a
    unit is required, so a bare number such as ``15`` is refused, and a sign is refused. The bounds are not checked here.

    Args:
        text (object): The value of the field; anything but a string is unreadable.

    Returns:
        int | None: The number of minutes, or None when the value is not a duration with a unit.

    """
    if not isinstance(text, str):
        return None
    compact = "".join(text.split())
    if not compact or compact.isdigit() or compact[0] in "+-":
        return None
    return parse_duration_minutes(compact)


def parse_days(text: str) -> int | None:
    """Read the day count of an all-day reminder.

    Same normalisation as ``parse_duration_minutes``; accepted: ``2``, ``2d`` or ``2j``. Hours and minutes are
    refused. The bounds are not checked here.

    Args:
        text (str): The left part of a reminder line.

    Returns:
        int | None: The signed number of days, or None when the text is not a day count.

    """
    sign, rest = _split_sign(text)
    for pattern in _DAYS_PATTERNS:
        match = pattern.fullmatch(rest)
        if match is not None:
            return sign * int(match.group("d"))
    return None


def format_duration_minutes(minutes: int) -> str:
    """Write a number of minutes in the compact canonical form of the reminder field.

    Sign ``-`` only, largest exact units, always ``d`` for days: ``-15min``, ``0``, ``2h``, ``4h35``, ``4h05``, ``6d``,
    ``1d1h``, ``1d30min``. Minutes are bare, on two digits, right after hours and carry ``min`` elsewhere, so that
    ``parse_duration_minutes`` reads it back.

    Args:
        minutes (int): The signed number of minutes.

    Returns:
        str: The text, e.g. ``1d1h30``.

    """
    if minutes == 0:
        return "0"
    days, rest = divmod(abs(minutes), MINUTES_PER_DAY)
    hours, mins = divmod(rest, MINUTES_PER_HOUR)
    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if mins:
        parts.append(f"{mins:02d}" if hours else f"{mins}min")
    return ("-" if minutes < 0 else "") + "".join(parts)


def format_days(days: int) -> str:
    """Write a day count in the compact canonical form of the all-day field.

    Args:
        days (int): The signed number of days.

    Returns:
        str: ``0`` for zero, otherwise e.g. ``2d`` or ``-1d``.

    """
    return f"{days}d" if days else "0"


@dataclass(frozen=True, slots=True)
class _RuleSyntax:  # pylint: disable=too-many-instance-attributes
    """How one reminder page is read: the items of its list, and the box of the start reminder with its text.

    Attributes:
        field_name (str): The option key of the list field.
        item_key (str): The key of the duration in a submitted item (``offset`` or ``days``).
        bounds (tuple[int, int]): The smallest and largest accepted number.
        codes (tuple[str, str]): The error codes for a number out of bounds and for a duplicated number.
        parse (Callable[[str], int | None]): Reads the duration of an item; None when it is unreadable.
        display (Callable[[int], str]): Writes a number as the user would read it (the ``value`` placeholder).
        box_field (str): The form field of the start reminder box.
        text_field (str): The form field of the text of the start reminder.
        in_list_code (str): The error code of a list item whose duration is 0.
        missed_code (str): The error code of an unticked box while "missed" notices are enabled.

    """

    field_name: str
    item_key: str
    bounds: tuple[int, int]
    codes: tuple[str, str]
    parse: Callable[[str], int | None]
    display: Callable[[int], str]
    box_field: str
    text_field: str
    in_list_code: str
    missed_code: str


_TIMED_SYNTAX: Final = _RuleSyntax(
    CONF_REMINDERS,
    ITEM_OFFSET,
    (OFFSET_MIN, OFFSET_MAX),
    (ERROR_INVALID_OFFSET, ERROR_DUPLICATE_OFFSET),
    parse_duration_minutes,
    format_duration_minutes,
    FORM_START_REMINDER,
    FORM_START_TEXT,
    ERROR_START_IN_LIST,
    ERROR_MISSED_REQUIRES_START,
)
_ALL_DAY_SYNTAX: Final = _RuleSyntax(
    CONF_ALL_DAY_REMINDERS,
    ITEM_DAYS,
    (DAYS_MIN, DAYS_MAX),
    (ERROR_INVALID_DAYS, ERROR_DUPLICATE_DAYS),
    parse_days,
    format_days,
    FORM_SAME_DAY_REMINDER,
    FORM_SAME_DAY_TEXT,
    ERROR_SAME_DAY_IN_LIST,
    ERROR_MISSED_REQUIRES_DAY0,
)


def _submitted_pairs(items: object, syntax: _RuleSyntax) -> list[tuple[str, str]]:
    """Read the items of an object selector as ``(duration, text)`` pairs of strings.

    Args:
        items (object): The submitted value of the field: a list of ``{"offset" | "days": ..., "text": ...}``. Anything
        else (absent, empty, not a list) is no item; an item that is not a mapping is skipped.
        syntax (_RuleSyntax): How the items of the field are read.

    Returns:
        list[tuple[str, str]]: The duration and the text of each item, a missing value being an empty string, in order.
        An item with neither a duration nor a text is left out, like a blank line.

    """
    if not isinstance(items, list):
        return []
    pairs: list[tuple[str, str]] = []
    for item in cast("list[object]", items):
        if not isinstance(item, Mapping):
            continue
        fields = cast("Mapping[str, Any]", item)
        left, text = str(fields.get(syntax.item_key) or ""), str(fields.get(ITEM_TEXT) or "")
        if left.strip() or text.strip():
            pairs.append((left, text))
    return pairs


def _parse_pair(
    left: str, text: str, syntax: _RuleSyntax, seen: set[int]
) -> tuple[tuple[int, str] | None, list[FieldError]]:
    """Parse one item of a reminder list: its duration and its text.

    A duration of 0, however written, is refused: the start reminder is set by the box of the page, not in the list.

    Args:
        left (str): The duration as typed, e.g. ``-15min``.
        text (str): The text of the reminder.
        syntax (_RuleSyntax): How the items of the field are read.
        seen (set[int]): The numbers of the previous valid items; the number of this item is added when it is not
        unreadable, zero, out of bounds nor duplicated.

    Returns:
        tuple[tuple[int, str] | None, list[FieldError]]: The ``(number, text)`` pair when the reminder is valid, else
        None, and the errors found.

    """
    field_name = syntax.field_name
    number = syntax.parse(left)
    if number is None:
        shown = f"{left.strip()} | {' '.join(text.split())}"
        return None, [FieldError(field_name, ERROR_INVALID_LINE, {"line": truncate(shown, _LINE_PLACEHOLDER_MAX_LEN)})]
    if number == 0:
        return None, [FieldError(field_name, syntax.in_list_code)]
    if not syntax.bounds[0] <= number <= syntax.bounds[1]:
        return None, [FieldError(field_name, syntax.codes[0], {"value": syntax.display(number)})]
    if number in seen:
        return None, [FieldError(field_name, syntax.codes[1], {"value": syntax.display(number)})]
    seen.add(number)
    rule_text = text.strip()
    text_errors = _text_errors(field_name, rule_text, KNOWN_MARKERS)
    if text_errors:
        return None, text_errors
    return (number, rule_text), []


def _parse_items(items: object, syntax: _RuleSyntax) -> tuple[list[tuple[int, str]], list[FieldError]]:
    """Parse the items of a reminder list, collecting every error.

    Args:
        items (object): The submitted value of the field (see ``_submitted_pairs``).
        syntax (_RuleSyntax): How the items of the field are read.

    Returns:
        tuple[list[tuple[int, str]], list[FieldError]]: The valid ``(number, text)`` pairs in submitted order, and the
        errors found.

    """
    pairs: list[tuple[int, str]] = []
    errors: list[FieldError] = []
    seen: set[int] = set()
    for left, text in _submitted_pairs(items, syntax):
        pair, item_errors = _parse_pair(left, text, syntax, seen)
        errors.extend(item_errors)
        if pair is not None:
            pairs.append(pair)
    return pairs, errors


def _start_text(user_input: Mapping[str, Any], syntax: _RuleSyntax) -> str | None:
    """Read the start reminder of a page: its box and its text.

    Args:
        user_input (Mapping[str, Any]): The submitted values of the page.
        syntax (_RuleSyntax): How the page is read.

    Returns:
        str | None: None when the box is not ticked (absent, False or None), else the text as submitted, an absent text
        being an empty string.

    """
    if not user_input.get(syntax.box_field):
        return None
    return str(user_input.get(syntax.text_field) or "")


def _page_pairs(user_input: Mapping[str, Any], syntax: _RuleSyntax) -> tuple[list[tuple[int, str]], list[FieldError]]:
    """Parse a reminder page: the items of its list and its start reminder box, collecting every error.

    Args:
        user_input (Mapping[str, Any]): The submitted values of the page.
        syntax (_RuleSyntax): How the page is read.

    Returns:
        tuple[list[tuple[int, str]], list[FieldError]]: The valid ``(number, text)`` pairs, the start reminder being
        ``(0, text)`` when its box is ticked, and the errors found; ``no_reminders`` on the list field when there is no
        reminder and no other error.

    """
    pairs, errors = _parse_items(user_input.get(syntax.field_name), syntax)
    start_text = _start_text(user_input, syntax)
    if start_text is not None:
        text = start_text.strip()
        text_errors = _text_errors(syntax.text_field, text, KNOWN_MARKERS)
        errors.extend(text_errors)
        if not text_errors:
            pairs.append((0, text))
    if not pairs and not errors:
        errors.append(FieldError(syntax.field_name, ERROR_NO_REMINDERS))
    return pairs, errors


def _timed_rules(user_input: Mapping[str, Any]) -> tuple[list[ReminderRule], list[FieldError]]:
    """Parse the timed reminders page, collecting every error.

    Args:
        user_input (Mapping[str, Any]): The submitted values of the page.

    Returns:
        tuple[list[ReminderRule], list[FieldError]]: The valid rules, offsets ascending, and the errors found.

    """
    pairs, errors = _page_pairs(user_input, _TIMED_SYNTAX)
    return [ReminderRule(offset=number, text=rule_text) for number, rule_text in sorted(pairs)], errors


def _all_day_rules(user_input: Mapping[str, Any]) -> tuple[list[AllDayRule], list[FieldError]]:
    """Parse the all-day reminders page, collecting every error.

    Args:
        user_input (Mapping[str, Any]): The submitted values of the page.

    Returns:
        tuple[list[AllDayRule], list[FieldError]]: The valid rules, days descending, and the errors found.

    """
    pairs, errors = _page_pairs(user_input, _ALL_DAY_SYNTAX)
    return [AllDayRule(days=number, text=rule_text) for number, rule_text in sorted(pairs, reverse=True)], errors


def parse_timed_page(user_input: Mapping[str, Any]) -> list[ReminderRule]:
    """Parse the reminders of the timed events page: the start reminder box and the list.

    The list holds one ``{"offset": duration, "text": text}`` per item; the duration is read by
    ``parse_duration_minutes``, such as ``-15``, ``-15min``, ``+30``, ``2h``, ``4h35`` or ``1d12h``, and may not be 0.
    The bounds and the duplicates are checked on the value in minutes. A ticked ``start_reminder`` box adds the rule
    at offset 0 with the text of ``start_text``.

    Args:
        user_input (Mapping[str, Any]): The submitted values of the page.

    Returns:
        list[ReminderRule]: The rules, offsets ascending, the rule at offset 0 included when the box is ticked.

    Raises:
        OptionsInvalid: A duration or a text is invalid, an offset is 0, out of bounds or duplicated, or there is no
        reminder at all.

    """
    rules, errors = _timed_rules(user_input)
    if errors:
        raise OptionsInvalid(errors)
    return rules


def parse_all_day_page(user_input: Mapping[str, Any]) -> list[AllDayRule]:
    """Parse the reminders of the all-day events page: the same-day reminder box and the list.

    The list holds one ``{"days": duration, "text": text}`` per item; the days are a bare number or ``<n>d`` (see
    ``parse_days``) and may not be 0. A ticked ``same_day_reminder`` box adds the rule at 0 days with the text of
    ``same_day_text``.

    Args:
        user_input (Mapping[str, Any]): The submitted values of the page.

    Returns:
        list[AllDayRule]: The rules, days descending, the rule at 0 days included when the box is ticked.

    Raises:
        OptionsInvalid: A day count or a text is invalid, a day count is 0, out of bounds or duplicated, or there is no
        reminder at all.

    """
    rules, errors = _all_day_rules(user_input)
    if errors:
        raise OptionsInvalid(errors)
    return rules


def _format_items(rules: Iterable[Mapping[str, Any]], syntax: _RuleSyntax, *, reverse: bool) -> list[dict[str, str]]:
    """Write stored rules as the items the list of the form shows, without the start rule (set by the box).

    Args:
        rules (Iterable[Mapping[str, Any]]): The stored rules; a malformed one is skipped.
        syntax (_RuleSyntax): How the items of the field are read.
        reverse (bool): True to write the largest number first.

    Returns:
        list[dict[str, str]]: One ``{"offset" | "days": duration, "text": text}`` per rule whose number is not 0, in
        canonical order.

    """
    pairs: list[tuple[int, str]] = []
    for rule in rules:
        number = rule.get(syntax.item_key)
        text = rule.get(ITEM_TEXT)
        if isinstance(number, bool) or not isinstance(number, int) or not isinstance(text, str) or number == 0:
            continue
        pairs.append((number, text))
    return [
        {syntax.item_key: syntax.display(number), ITEM_TEXT: text} for number, text in sorted(pairs, reverse=reverse)
    ]


def format_reminders(rules: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    """Write the stored timed reminders as the items of the list field, without the rule at offset 0.

    Args:
        rules (Iterable[Mapping[str, Any]]): The stored rules, e.g. ``{"offset": -15, "text": "..."}``.

    Returns:
        list[dict[str, str]]: One item per rule except the start rule, offsets ascending, e.g.
        ``{"offset": "-15min", "text": "..."}`` or ``{"offset": "2h", "text": "..."}``.

    """
    return _format_items(rules, _TIMED_SYNTAX, reverse=False)


def format_all_day_reminders(rules: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    """Write the stored all-day reminders as the items of the list field, without the rule at 0 days.

    Args:
        rules (Iterable[Mapping[str, Any]]): The stored rules, e.g. ``{"days": 1, "text": "..."}``.

    Returns:
        list[dict[str, str]]: One item per rule except the same-day rule, days descending, e.g.
        ``{"days": "1d", "text": "..."}``.

    """
    return _format_items(rules, _ALL_DAY_SYNTAX, reverse=True)


def start_rule_text(rules: object, item_key: str) -> str | None:
    """Find the text of the stored start rule (offset 0, or 0 days).

    Args:
        rules (object): The stored rules, a list of dictionaries; anything malformed counts as absent.
        item_key (str): The key of the duration in a rule (``offset`` or ``days``).

    Returns:
        str | None: The text of the first rule holding the integer 0 under ``item_key`` (a boolean is not 0 here) and a
        string text; None when there is none.

    """
    if not isinstance(rules, list):
        return None
    for rule in cast("list[object]", rules):
        if not isinstance(rule, Mapping):
            continue
        fields = cast("Mapping[str, Any]", rule)
        value = fields.get(item_key)
        text = fields.get(ITEM_TEXT)
        if isinstance(value, int) and not isinstance(value, bool) and value == 0 and isinstance(text, str):
            return text
    return None


def validate_general(user_input: Mapping[str, Any]) -> list[FieldError]:
    """Validate the recipients and the expiry fields.

    The expiry fields are checked only when present, so the first form of the config flow (recipients only) can use
    this function too.

    Args:
        user_input (Mapping[str, Any]): The submitted values.

    Returns:
        list[FieldError]: The errors found; empty when the values are valid.

    """
    errors: list[FieldError] = []
    recipients = service_names(user_input.get(CONF_RECIPIENTS))
    fallback = service_names(user_input.get(CONF_FALLBACK_RECIPIENTS))
    if not recipients:
        errors.append(FieldError(CONF_RECIPIENTS, ERROR_NO_RECIPIENTS))
    errors.extend(
        FieldError(CONF_FALLBACK_RECIPIENTS, ERROR_FALLBACK_OVERLAP, {"service": name})
        for name in fallback
        if name in recipients
    )
    for key in (CONF_EXPIRY_MINUTES, CONF_MISSED_EXPIRY_MINUTES):
        if key not in user_input:
            continue
        minutes = parse_expiry_minutes(user_input[key])
        if minutes is None:
            errors.append(FieldError(key, ERROR_INVALID_DURATION))
        elif not EXPIRY_MINUTES_MIN <= minutes <= EXPIRY_MINUTES_MAX:
            errors.append(
                FieldError(
                    key,
                    ERROR_INVALID_EXPIRY,
                    {
                        "min": format_duration_minutes(EXPIRY_MINUTES_MIN),
                        "max": format_duration_minutes(EXPIRY_MINUTES_MAX),
                    },
                )
            )
    return errors


def validate_timed(user_input: Mapping[str, Any], missed_enabled: bool, all_day_mode: KindMode) -> list[FieldError]:
    """Validate the timed events page: the mode and the reminders.

    Both kinds ignored is refused (``nothing_to_notify``, on the mode field). When timed events are ignored the
    reminders are not checked (they are stored only if they parse). When they are notified and "missed" notices are
    enabled, the start reminder box must be ticked: a notice only ever comes from the expiry of the start step.

    Args:
        user_input (Mapping[str, Any]): The submitted values: the list of items of the form, the start reminder box and
        its text.
        missed_enabled (bool): Whether "missed" notices are enabled (the effective value of the general page).
        all_day_mode (KindMode): The effective mode of all-day events (from the all-day page, else as stored).

    Returns:
        list[FieldError]: The errors found; empty when the values are valid.

    """
    if user_input.get(CONF_TIMED_MODE, DEFAULT_TIMED_MODE) != KindMode.NOTIFY:
        if all_day_mode != KindMode.NOTIFY:
            return [FieldError(CONF_TIMED_MODE, ERROR_NOTHING_TO_NOTIFY)]
        return []
    _, errors = _timed_rules(user_input)
    if missed_enabled and _start_text(user_input, _TIMED_SYNTAX) is None:
        errors.append(FieldError(FORM_START_REMINDER, ERROR_MISSED_REQUIRES_START))
    return errors


def validate_all_day(
    user_input: Mapping[str, Any],
    missed_enabled: bool,
    timed_mode: KindMode,
) -> list[FieldError]:
    """Validate the all-day events page: the mode and the reminders.

    Both kinds ignored is refused (``nothing_to_notify``, on the mode field). When all-day events are ignored the
    reminders are not checked (they are stored only if they parse). When they are notified and "missed" notices are
    enabled, the same-day reminder box must be ticked.

    Args:
        user_input (Mapping[str, Any]): The submitted values: the list of items of the form, the same-day reminder box
        and its text.
        missed_enabled (bool): Whether "missed" notices are enabled (the effective value of the general page).
        timed_mode (KindMode): The effective mode of timed events (from the timed page, else as stored).

    Returns:
        list[FieldError]: The errors found; empty when the values are valid.

    """
    if user_input.get(CONF_ALL_DAY_MODE, DEFAULT_ALL_DAY_MODE) != KindMode.NOTIFY:
        if timed_mode != KindMode.NOTIFY:
            return [FieldError(CONF_ALL_DAY_MODE, ERROR_NOTHING_TO_NOTIFY)]
        return []
    _, errors = _all_day_rules(user_input)
    if missed_enabled and _start_text(user_input, _ALL_DAY_SYNTAX) is None:
        errors.append(FieldError(FORM_SAME_DAY_REMINDER, ERROR_MISSED_REQUIRES_DAY0))
    return errors


def _has_start_entry(rules: object, item_key: str) -> bool:
    """Tell whether stored rules hold the start entry (offset 0, or 0 days).

    Args:
        rules (object): The stored rules, a list of dictionaries; anything malformed counts as absent.
        item_key (str): The key of the duration in a rule (``offset`` or ``days``).

    Returns:
        bool: True when ``start_rule_text`` finds the start rule, so the form and the cross checks agree.

    """
    return start_rule_text(rules, item_key) is not None


def _missing_start_entries(options: Mapping[str, Any]) -> tuple[bool, bool]:
    """Tell which notified kinds lack their start entry while "missed" notices are enabled.

    Args:
        options (Mapping[str, Any]): The effective options, in stored shape.

    Returns:
        tuple[bool, bool]: For timed and all-day events, True when the kind is notified, notices are enabled and its
        start entry is absent.

    """
    if not bool(options.get(CONF_MISSED_ENABLED, DEFAULT_MISSED_ENABLED)):
        return False, False
    timed = options.get(CONF_TIMED_MODE, DEFAULT_TIMED_MODE) == KindMode.NOTIFY and not _has_start_entry(
        options.get(CONF_REMINDERS), ITEM_OFFSET
    )
    all_day = options.get(CONF_ALL_DAY_MODE, DEFAULT_ALL_DAY_MODE) == KindMode.NOTIFY and not _has_start_entry(
        options.get(CONF_ALL_DAY_REMINDERS), ITEM_DAYS
    )
    return timed, all_day


def validate_missed_enabled(options: Mapping[str, Any]) -> list[FieldError]:
    """Validate the "missed" notices switch of the general page against the reminders of the other pages.

    Args:
        options (Mapping[str, Any]): The effective options in stored shape (rules with integer offsets and days), with
        the values submitted on the general page already applied.

    Returns:
        list[FieldError]: One ``missed_requires_zero_reminders`` error on ``missed_enabled`` when notices are enabled
        and a notified kind has no start entry; else empty.

    """
    if any(_missing_start_entries(options)):
        return [FieldError(CONF_MISSED_ENABLED, ERROR_MISSED_REQUIRES_ZERO)]
    return []


def validate_combination(options: Mapping[str, Any]) -> list[FieldError]:
    """Validate the rules that span several pages, on the options about to be saved.

    Args:
        options (Mapping[str, Any]): The merged options in stored shape.

    Returns:
        list[FieldError]: In this order: ``nothing_to_notify`` on ``all_day_mode`` when both kinds are ignored, the
        missing timed start entry on ``start_reminder``, the missing all-day start entry on ``same_day_reminder``
        (the boxes of the reminder pages); empty when the combination is valid.

    """
    errors: list[FieldError] = []
    if (
        options.get(CONF_TIMED_MODE, DEFAULT_TIMED_MODE) != KindMode.NOTIFY
        and options.get(CONF_ALL_DAY_MODE, DEFAULT_ALL_DAY_MODE) != KindMode.NOTIFY
    ):
        errors.append(FieldError(CONF_ALL_DAY_MODE, ERROR_NOTHING_TO_NOTIFY))
    timed, all_day = _missing_start_entries(options)
    if timed:
        errors.append(FieldError(FORM_START_REMINDER, ERROR_MISSED_REQUIRES_START))
    if all_day:
        errors.append(FieldError(FORM_SAME_DAY_REMINDER, ERROR_MISSED_REQUIRES_DAY0))
    return errors


def validate_texts(user_input: Mapping[str, Any]) -> list[FieldError]:
    """Validate the global texts: title, ongoing, past and missed.

    Only the missed text may use the ``{missed_by}`` marker. A text is checked only when present.

    Args:
        user_input (Mapping[str, Any]): The submitted values.

    Returns:
        list[FieldError]: The errors found; empty when the values are valid.

    """
    errors: list[FieldError] = []
    for key, allowed in (
        (CONF_TITLE_TEXT, KNOWN_MARKERS),
        (CONF_ONGOING_TEXT, KNOWN_MARKERS),
        (CONF_PAST_TEXT, KNOWN_MARKERS),
        (CONF_MISSED_TEXT, MISSED_MARKERS),
    ):
        if key in user_input:
            errors.extend(_text_errors(key, str(user_input[key] or ""), allowed))
    return errors


def _too_long(field_name: str) -> FieldError:
    """Return the "text too long" error of a field of the hide or replace page.

    Args:
        field_name (str): The option key of the field.

    Returns:
        FieldError: The error, with the cap of these pages as ``{max}``.

    """
    return FieldError(field_name, ERROR_TEXT_TOO_LONG, {"max": str(FILTER_TEXT_MAX_LEN)})


def _submitted_pattern(user_input: Mapping[str, Any]) -> str:
    """Return the submitted hidden pattern, as typed.

    Args:
        user_input (Mapping[str, Any]): The submitted values of the hide page.

    Returns:
        str: The pattern as typed; ``""`` when it is absent, not a string or blank (no pattern).

    """
    pattern = user_input.get(CONF_HIDDEN_PATTERN)
    return pattern if isinstance(pattern, str) and pattern.strip() else ""


def _pattern_errors(pattern: str) -> list[FieldError]:
    """Check the hidden pattern: not too long, compiles, does not match an empty text.

    Args:
        pattern (str): The pattern as typed; ``""`` for none.

    Returns:
        list[FieldError]: At most one error, on ``hidden_pattern``.

    """
    if not pattern:
        return []
    if len(pattern) > FILTER_TEXT_MAX_LEN:
        return [_too_long(CONF_HIDDEN_PATTERN)]
    try:
        compiled = compile_pattern(pattern)
    except re.error as err:
        return [FieldError(CONF_HIDDEN_PATTERN, ERROR_INVALID_PATTERN, {"error": str(err)})]
    if compiled.search("") is not None:
        return [FieldError(CONF_HIDDEN_PATTERN, ERROR_PATTERN_MATCHES_EMPTY)]
    return []


def validate_hide(user_input: Mapping[str, Any]) -> list[FieldError]:
    """Validate the hide page: the hidden words and the hidden pattern.

    Blank words are dropped and duplicates merged silently; an absent field reads as empty.

    Args:
        user_input (Mapping[str, Any]): The submitted values.

    Returns:
        list[FieldError]: The errors found, at most one per field; empty when the values are valid.

    """
    errors: list[FieldError] = []
    if any(len(word) > FILTER_TEXT_MAX_LEN for word in hidden_words(user_input.get(CONF_HIDDEN_WORDS))):
        errors.append(_too_long(CONF_HIDDEN_WORDS))
    errors.extend(_pattern_errors(_submitted_pattern(user_input)))
    return errors


def hide_options(user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Return the options of a valid hide page, in their stored form.

    Args:
        user_input (Mapping[str, Any]): The submitted values, already validated.

    Returns:
        dict[str, Any]: The words as typed (stripped, without blanks nor duplicates) and the pattern as typed (``""``
        for none).

    """
    return {
        CONF_HIDDEN_WORDS: hidden_words(user_input.get(CONF_HIDDEN_WORDS)),
        CONF_HIDDEN_PATTERN: _submitted_pattern(user_input),
    }


def _replacement_error(item: object) -> FieldError | None:
    """Check one submitted replacement.

    Args:
        item (object): One item of the replacement list.

    Returns:
        FieldError | None: The error of the item, or None when it is valid or an empty row (skipped).

    """
    if not isinstance(item, Mapping):
        return None
    row = cast("Mapping[str, Any]", item)
    search = row.get(ITEM_SEARCH)
    replace = row.get(ITEM_REPLACE)
    search_text = search if isinstance(search, str) else ""
    replace_text = replace if isinstance(replace, str) else ""
    if not search_text.strip():
        return FieldError(CONF_REPLACEMENTS, ERROR_EMPTY_SEARCH) if replace_text.strip() else None
    if len(search_text) > FILTER_TEXT_MAX_LEN or len(replace_text) > FILTER_TEXT_MAX_LEN:
        return _too_long(CONF_REPLACEMENTS)
    return None


def validate_replacements(user_input: Mapping[str, Any]) -> list[FieldError]:
    """Validate the replace page: the list of replacements.

    An empty row (text to replace and replacement both blank) is skipped; an empty list is valid; duplicates are
    allowed (applied in order).

    Args:
        user_input (Mapping[str, Any]): The submitted values.

    Returns:
        list[FieldError]: At most one error, on ``replacements`` (the first item in error); empty when valid.

    """
    items = user_input.get(CONF_REPLACEMENTS)
    if not isinstance(items, list | tuple):
        return []
    for item in cast("list[Any]", items):
        error = _replacement_error(item)
        if error is not None:
            return [error]
    return []


def replacement_options(user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Return the options of a valid replace page, in their stored form.

    Args:
        user_input (Mapping[str, Any]): The submitted values, already validated.

    Returns:
        dict[str, Any]: The replacements as typed, in their order, without the empty rows.

    """
    return {
        CONF_REPLACEMENTS: [
            {ITEM_SEARCH: replacement.search, ITEM_REPLACE: replacement.replace}
            for replacement in replacement_list(user_input.get(CONF_REPLACEMENTS))
        ]
    }
