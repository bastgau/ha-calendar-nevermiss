"""Parsing and validation of the options of the Calendar NeverMiss integration.

The reminder lists are edited as multi-line text, one rule per line: ``offset | text`` for timed events and
``days | text`` for all-day events. Pure module: it imports nothing from Home Assistant, so a form error is a
``FieldError`` (field, code, placeholders) that the config flow translates.

"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
import re
from typing import TYPE_CHECKING, Any, Final

from .const import (
    CONF_ALL_DAY_MODE,
    CONF_ALL_DAY_REMINDERS,
    CONF_EXPIRY_HOURS,
    CONF_FALLBACK_RECIPIENTS,
    CONF_MISSED_EXPIRY_HOURS,
    CONF_MISSED_TEXT,
    CONF_ONGOING_TEXT,
    CONF_PAST_TEXT,
    CONF_RECIPIENTS,
    CONF_REMINDERS,
    CONF_TITLE_TEXT,
    DAYS_MAX,
    DAYS_MIN,
    DEFAULT_ALL_DAY_MODE,
    EXPIRY_HOURS_MAX,
    EXPIRY_HOURS_MIN,
    OFFSET_MAX,
    OFFSET_MIN,
    TEXT_MAX_LEN,
    AllDayMode,
)
from .models import AllDayRule, ReminderRule, normalize_service_name, normalize_service_names
from .templates import KNOWN_MARKERS, MISSED_MARKERS, TemplateError, truncate, validate_template

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

__all__ = [
    "ERROR_DUPLICATE_DAYS",
    "ERROR_DUPLICATE_OFFSET",
    "ERROR_EMPTY_TEXT",
    "ERROR_FALLBACK_OVERLAP",
    "ERROR_INVALID_DAYS",
    "ERROR_INVALID_EXPIRY",
    "ERROR_INVALID_LINE",
    "ERROR_INVALID_OFFSET",
    "ERROR_INVALID_SERVICE",
    "ERROR_INVALID_TEMPLATE",
    "ERROR_MISSED_REQUIRES_DAY0",
    "ERROR_MISSED_REQUIRES_START",
    "ERROR_NO_RECIPIENTS",
    "ERROR_NO_REMINDERS",
    "ERROR_TEXT_TOO_LONG",
    "ERROR_UNKNOWN_MARKER",
    "FieldError",
    "OptionsInvalid",
    "format_all_day_lines",
    "format_reminder_lines",
    "normalize_service_name",
    "normalize_service_names",
    "parse_all_day_lines",
    "parse_reminder_lines",
    "validate_general",
    "validate_rules",
    "validate_texts",
]

_INTEGER: Final = re.compile(r"[+-]?[0-9]+")
_LINE_PLACEHOLDER_MAX_LEN: Final = 60
_SERVICE_SLUG: Final = re.compile(r"[a-z0-9_]+")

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
ERROR_INVALID_EXPIRY: Final = "invalid_expiry"
ERROR_NO_RECIPIENTS: Final = "no_recipients"
ERROR_FALLBACK_OVERLAP: Final = "fallback_overlap"
ERROR_INVALID_SERVICE: Final = "invalid_service"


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


def _parse_lines(
    text: str,
    field_name: str,
    bounds: tuple[int, int],
    codes: tuple[str, str],
) -> tuple[list[tuple[int, str]], list[FieldError]]:
    """Parse the lines ``number | text`` of a reminder field.

    Args:
        text (str): The content of the field.
        field_name (str): The option key of the field.
        bounds (tuple[int, int]): The smallest and largest accepted number.
        codes (tuple[str, str]): The error codes for a number out of bounds and for a duplicated number.

    Returns:
        tuple[list[tuple[int, str]], list[FieldError]]: The valid ``(number, text)`` pairs in line order, and the
        errors found.

    """
    pairs: list[tuple[int, str]] = []
    errors: list[FieldError] = []
    seen: set[int] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        left, separator, right = line.partition("|")
        left = left.strip()
        if not separator or not _INTEGER.fullmatch(left):
            errors.append(
                FieldError(field_name, ERROR_INVALID_LINE, {"line": truncate(line, _LINE_PLACEHOLDER_MAX_LEN)})
            )
            continue
        number = int(left)
        if not bounds[0] <= number <= bounds[1]:
            errors.append(FieldError(field_name, codes[0], {"value": str(number)}))
            continue
        if number in seen:
            errors.append(FieldError(field_name, codes[1], {"value": str(number)}))
            continue
        seen.add(number)
        rule_text = right.strip()
        text_errors = _text_errors(field_name, rule_text, KNOWN_MARKERS)
        if text_errors:
            errors.extend(text_errors)
            continue
        pairs.append((number, rule_text))
    if not pairs and not errors:
        errors.append(FieldError(field_name, ERROR_NO_REMINDERS))
    return pairs, errors


def _timed_rules(text: str) -> tuple[list[ReminderRule], list[FieldError]]:
    """Parse the timed reminders, collecting every error.

    Args:
        text (str): The content of the ``reminders`` field.

    Returns:
        tuple[list[ReminderRule], list[FieldError]]: The valid rules, offsets ascending, and the errors found.

    """
    pairs, errors = _parse_lines(
        text,
        CONF_REMINDERS,
        (OFFSET_MIN, OFFSET_MAX),
        (ERROR_INVALID_OFFSET, ERROR_DUPLICATE_OFFSET),
    )
    return [ReminderRule(offset=number, text=rule_text) for number, rule_text in sorted(pairs)], errors


def _all_day_rules(text: str) -> tuple[list[AllDayRule], list[FieldError]]:
    """Parse the all-day reminders, collecting every error.

    Args:
        text (str): The content of the ``all_day_reminders`` field.

    Returns:
        tuple[list[AllDayRule], list[FieldError]]: The valid rules, days descending, and the errors found.

    """
    pairs, errors = _parse_lines(
        text,
        CONF_ALL_DAY_REMINDERS,
        (DAYS_MIN, DAYS_MAX),
        (ERROR_INVALID_DAYS, ERROR_DUPLICATE_DAYS),
    )
    return [AllDayRule(days=number, text=rule_text) for number, rule_text in sorted(pairs, reverse=True)], errors


def parse_reminder_lines(text: str) -> list[ReminderRule]:
    """Parse the timed reminders, one ``offset | text`` per line.

    Blank lines are ignored; the line is split on its first ``|``; the offset is an integer such as ``-15``, ``0`` or
    ``+30``.

    Args:
        text (str): The content of the ``reminders`` field.

    Returns:
        list[ReminderRule]: The rules, offsets ascending.

    Raises:
        OptionsInvalid: A line or a text is invalid, an offset is out of bounds or duplicated, or there is no rule.

    """
    rules, errors = _timed_rules(text)
    if errors:
        raise OptionsInvalid(errors)
    return rules


def parse_all_day_lines(text: str) -> list[AllDayRule]:
    """Parse the all-day reminders, one ``days | text`` per line.

    Args:
        text (str): The content of the ``all_day_reminders`` field.

    Returns:
        list[AllDayRule]: The rules, days descending.

    Raises:
        OptionsInvalid: A line or a text is invalid, a day count is out of bounds or duplicated, or there is no rule.

    """
    rules, errors = _all_day_rules(text)
    if errors:
        raise OptionsInvalid(errors)
    return rules


def _format_lines(rules: Iterable[Mapping[str, Any]], key: str, *, reverse: bool) -> str:
    """Write stored rules as lines ``number | text``.

    Args:
        rules (Iterable[Mapping[str, Any]]): The stored rules; a malformed one is skipped.
        key (str): ``offset`` or ``days``.
        reverse (bool): True to write the largest number first.

    Returns:
        str: The lines joined by a newline, in canonical order.

    """
    pairs: list[tuple[int, str]] = []
    for rule in rules:
        number = rule.get(key)
        text = rule.get("text")
        if isinstance(number, bool) or not isinstance(number, int) or not isinstance(text, str):
            continue
        pairs.append((number, text))
    return "\n".join(f"{number} | {text}" for number, text in sorted(pairs, reverse=reverse))


def format_reminder_lines(rules: Iterable[Mapping[str, Any]]) -> str:
    """Write the stored timed reminders as the lines of the form field.

    Args:
        rules (Iterable[Mapping[str, Any]]): The stored rules, e.g. ``{"offset": -15, "text": "..."}``.

    Returns:
        str: One ``offset | text`` line per rule, offsets ascending.

    """
    return _format_lines(rules, "offset", reverse=False)


def format_all_day_lines(rules: Iterable[Mapping[str, Any]]) -> str:
    """Write the stored all-day reminders as the lines of the form field.

    Args:
        rules (Iterable[Mapping[str, Any]]): The stored rules, e.g. ``{"days": 1, "text": "..."}``.

    Returns:
        str: One ``days | text`` line per rule, days descending.

    """
    return _format_lines(rules, "days", reverse=True)


def _hours_text(value: float) -> str:
    """Write a number of hours for an error message.

    Args:
        value (float): The number of hours.

    Returns:
        str: The number without a trailing zero, e.g. ``0.1`` or ``168``.

    """
    return f"{value:g}"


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
    recipients = normalize_service_names(user_input.get(CONF_RECIPIENTS))
    fallback = normalize_service_names(user_input.get(CONF_FALLBACK_RECIPIENTS))
    if not recipients:
        errors.append(FieldError(CONF_RECIPIENTS, ERROR_NO_RECIPIENTS))
    for key, names in ((CONF_RECIPIENTS, recipients), (CONF_FALLBACK_RECIPIENTS, fallback)):
        errors.extend(
            FieldError(key, ERROR_INVALID_SERVICE, {"service": name})
            for name in names
            if not _SERVICE_SLUG.fullmatch(name)
        )
    errors.extend(
        FieldError(CONF_FALLBACK_RECIPIENTS, ERROR_FALLBACK_OVERLAP, {"service": name})
        for name in fallback
        if name in recipients
    )
    for key in (CONF_EXPIRY_HOURS, CONF_MISSED_EXPIRY_HOURS):
        if key not in user_input:
            continue
        value = user_input[key]
        if (
            isinstance(value, bool)
            or not isinstance(value, int | float)
            or not EXPIRY_HOURS_MIN <= value <= EXPIRY_HOURS_MAX
        ):
            errors.append(
                FieldError(
                    key,
                    ERROR_INVALID_EXPIRY,
                    {"min": _hours_text(EXPIRY_HOURS_MIN), "max": _hours_text(EXPIRY_HOURS_MAX)},
                )
            )
    return errors


def validate_rules(user_input: Mapping[str, Any], missed_enabled: bool) -> list[FieldError]:
    """Validate the reminder fields.

    When "missed" notices are enabled, a timed rule at offset 0 is required, and an all-day rule at 0 days when all-day
    events are notified: a notice only ever comes from the expiry of the start step. When all-day events are ignored,
    the all-day field is not checked.

    Args:
        user_input (Mapping[str, Any]): The submitted values; the reminder fields hold the text of the form.
        missed_enabled (bool): Whether "missed" notices are enabled (from the general form).

    Returns:
        list[FieldError]: The errors found; empty when the values are valid.

    """
    rules, errors = _timed_rules(str(user_input.get(CONF_REMINDERS) or ""))
    if rules and missed_enabled and all(rule.offset != 0 for rule in rules):
        errors.append(FieldError(CONF_REMINDERS, ERROR_MISSED_REQUIRES_START))

    if user_input.get(CONF_ALL_DAY_MODE, DEFAULT_ALL_DAY_MODE) == AllDayMode.NOTIFY:
        all_day_rules, all_day_errors = _all_day_rules(str(user_input.get(CONF_ALL_DAY_REMINDERS) or ""))
        errors.extend(all_day_errors)
        if all_day_rules and missed_enabled and all(rule.days != 0 for rule in all_day_rules):
            errors.append(FieldError(CONF_ALL_DAY_REMINDERS, ERROR_MISSED_REQUIRES_DAY0))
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
