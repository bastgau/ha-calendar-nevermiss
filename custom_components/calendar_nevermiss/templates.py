"""Text templates of the Calendar NeverMiss integration.

Marker validation, rendering, humanised durations and date formatting. The syntax is a simple ``{marker}`` substitution
(no Jinja): ``{{`` and ``}}`` are literal braces. Pure module: it imports nothing from Home Assistant; the language and
the time zone are arguments.

"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, tzinfo
import re
from typing import TYPE_CHECKING, Final

from .const import MESSAGE_MAX_LEN, MINUTES_PER_DAY, MINUTES_PER_HOUR, TITLE_MAX_LEN
from .models import local_midnight
from .planner import event_status
from .titles import TitleRules

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from .models import CalendarEventData

KNOWN_MARKERS: Final = frozenset(
    {
        "event_name",
        "event_date",
        "event_start",
        "event_end",
        "event_description",
        "event_location",
        "calendar_name",
        "days_until",
        "minutes_until",
        "minutes_ago",
        "status",
    }
)
# No hidden word, no pattern, no replacement: the default of build_context.
_NO_TITLE_RULES: Final = TitleRules()
# Only the missed text may use {missed_by}.
MISSED_MARKERS: Final = KNOWN_MARKERS | {"missed_by"}

ERROR_UNKNOWN_MARKER: Final = "unknown_marker"
ERROR_INVALID_TEMPLATE: Final = "invalid_template"

# One valid token: an escaped brace or a well-formed marker. Used by render.
_TOKEN: Final = re.compile(r"\{\{|\}\}|\{([a-z_]+)\}")
# Every token validation must classify: an escaped brace, any braced group, or a stray brace.
_SCAN: Final = re.compile(r"\{\{|\}\}|\{[^{}]*\}|[{}]")
_MARKER_NAME: Final = re.compile(r"[a-z_]+")


class TemplateError(ValueError):
    """A template is invalid.

    Attributes:
        code (str): ``unknown_marker`` or ``invalid_template``.
        marker (str | None): The offending marker for ``unknown_marker``, otherwise None.

    """

    def __init__(self, code: str, marker: str | None = None) -> None:
        """Initialise the error.

        Args:
            code (str): ``unknown_marker`` or ``invalid_template``.
            marker (str | None): The offending marker for ``unknown_marker``.

        """
        super().__init__(code if marker is None else f"{code}: {marker}")
        self.code = code
        self.marker = marker


def validate_template(text: str, allowed: frozenset[str] = KNOWN_MARKERS) -> None:
    """Check that a template is well formed and uses only allowed markers.

    Args:
        text (str): The template.
        allowed (frozenset[str]): The markers the template may use.

    Raises:
        TemplateError: ``invalid_template`` for a malformed brace, ``unknown_marker`` for a name outside ``allowed``.

    """
    for match in _SCAN.finditer(text):
        piece = match.group(0)
        if piece in ("{{", "}}"):
            continue
        if len(piece) < 3 or piece[0] != "{" or piece[-1] != "}":
            raise TemplateError(ERROR_INVALID_TEMPLATE)
        name = piece[1:-1]
        if not _MARKER_NAME.fullmatch(name):
            raise TemplateError(ERROR_INVALID_TEMPLATE)
        if name not in allowed:
            raise TemplateError(ERROR_UNKNOWN_MARKER, name)


def render(text: str, context: Mapping[str, str]) -> str:
    """Replace the markers of a template by their value; never raises.

    A known marker without a value renders as an empty text; anything else that looks like a marker is left verbatim.

    Args:
        text (str): The template.
        context (Mapping[str, str]): The value of each marker.

    Returns:
        str: The rendered text.

    """

    def _replace(match: re.Match[str]) -> str:
        """Return the replacement of one token.

        Args:
            match (re.Match[str]): The token.

        Returns:
            str: The replacement text.

        """
        piece = match.group(0)
        if piece == "{{":
            return "{"
        if piece == "}}":
            return "}"
        name = match.group(1)
        if name in MISSED_MARKERS:
            return context.get(name, "")
        return piece

    return _TOKEN.sub(_replace, text)


def _is_french(lang: str) -> bool:
    """Tell whether a language is French.

    Args:
        lang (str): The language of Home Assistant, e.g. ``fr`` or ``en-GB``.

    Returns:
        bool: True when it starts with ``fr``.

    """
    return lang.lower().startswith("fr")


def _day_unit(count: int, lang: str) -> str:
    """Return the word for days, in the right number.

    Args:
        count (int): The number of days.
        lang (str): The language of Home Assistant.

    Returns:
        str: ``jour``/``jours`` in French, ``day``/``days`` otherwise.

    """
    if _is_french(lang):
        return "jours" if count >= 2 else "jour"
    return "days" if count != 1 else "day"


def humanize_days(days: int, lang: str) -> str:
    """Write a number of days.

    Args:
        days (int): The number of days; a negative number is taken as 0.
        lang (str): The language of Home Assistant; French when it starts with ``fr``, English otherwise.

    Returns:
        str: For example ``0 jour``, ``1 jour``, ``2 jours`` or ``2 days``.

    """
    days = max(0, days)
    return f"{days} {_day_unit(days, lang)}"


def humanize_minutes(minutes: int, lang: str) -> str:
    """Write a duration given in minutes.

    Args:
        minutes (int): The duration; a negative number is taken as 0.
        lang (str): The language of Home Assistant; French when it starts with ``fr``, English otherwise.

    Returns:
        str: For example ``15 min``, ``1 h 30`` (French) / ``1 h 30 min`` (English), ``2 jours`` or ``1 day 3 h``.

    """
    minutes = max(0, minutes)
    if minutes < MINUTES_PER_HOUR:
        return f"{minutes} min"
    if minutes < MINUTES_PER_DAY:
        hours, rest = divmod(minutes, MINUTES_PER_HOUR)
        if rest == 0:
            return f"{hours} h"
        return f"{hours} h {rest}" if _is_french(lang) else f"{hours} h {rest} min"
    days, rest = divmod(minutes, MINUTES_PER_DAY)
    text = f"{days} {_day_unit(days, lang)}"
    hours = rest // MINUTES_PER_HOUR
    return f"{text} {hours} h" if hours else text


def format_when(value: datetime, all_day: bool, tz: tzinfo, lang: str) -> str:
    """Write a date, or a date and a time, in the language and the time zone of Home Assistant.

    Args:
        value (datetime): An aware datetime.
        all_day (bool): True to write the date only.
        tz (tzinfo): The time zone of Home Assistant.
        lang (str): The language of Home Assistant; French when it starts with ``fr``, English otherwise.

    Returns:
        str: ``DD/MM/YYYY HH:MM`` (French) or ``YYYY-MM-DD HH:MM`` (English); without the time when ``all_day``.

    """
    local = value.astimezone(tz)
    if _is_french(lang):
        return local.strftime("%d/%m/%Y" if all_day else "%d/%m/%Y %H:%M")
    return local.strftime("%Y-%m-%d" if all_day else "%Y-%m-%d %H:%M")


def truncate(text: str, limit: int) -> str:
    """Cut a text to a length, ending it with an ellipsis when it was cut.

    Args:
        text (str): The text.
        limit (int): The maximum length of the result.

    Returns:
        str: The text unchanged if it fits, otherwise its first ``limit - 1`` characters followed by ``…``.

    """
    if len(text) <= limit:
        return text
    if limit <= 0:
        return ""
    return text[: limit - 1] + "…"


def render_title(text: str, context: Mapping[str, str]) -> str:
    """Render a title template and cap it to the title length.

    Args:
        text (str): The title template.
        context (Mapping[str, str]): The value of each marker.

    Returns:
        str: The rendered title, at most ``TITLE_MAX_LEN`` characters.

    """
    return truncate(render(text, context), TITLE_MAX_LEN)


def render_message(text: str, context: Mapping[str, str]) -> str:
    """Render a message template and cap it to the message length.

    Args:
        text (str): The message template.
        context (Mapping[str, str]): The value of each marker.

    Returns:
        str: The rendered message, at most ``MESSAGE_MAX_LEN`` characters.

    """
    return truncate(render(text, context), MESSAGE_MAX_LEN)


def build_context(  # noqa: PLR0913, PLR0917  # pylint: disable=too-many-arguments
    event: CalendarEventData,
    now: datetime,
    tz: tzinfo,
    calendar_name: str,
    lang: str,
    missed_by: Sequence[str] = (),
    *,
    titles: TitleRules = _NO_TITLE_RULES,
) -> dict[str, str]:
    """Build the value of every marker for an event.

    Args:
        event (CalendarEventData): The event.
        now (datetime): The current time, aware.
        tz (tzinfo): The time zone of Home Assistant.
        calendar_name (str): The name of the calendar.
        lang (str): The language of Home Assistant.
        missed_by (Sequence[str]): The recipients who missed the start step (notices only); the marker exists only if not empty.
        titles (TitleRules): The word replacements applied to the title shown (``event_name``); none by default.

    Returns:
        dict[str, str]: The value of each marker, as text.

    """
    # Differences are taken in UTC: between datetimes sharing a time zone they would be wall-clock (autumn fold).
    now = now.astimezone(UTC)
    start = event.start.astimezone(UTC)
    start_day = start.astimezone(tz).date()
    today = now.astimezone(tz).date()
    one_minute = timedelta(minutes=1)

    if event.all_day:
        event_date = humanize_days(abs((start_day - today).days), lang)
        last_day: date = event.end.astimezone(tz).date() - timedelta(days=1)
        event_end = format_when(local_midnight(last_day, tz), all_day=True, tz=tz, lang=lang)
    else:
        event_date = humanize_minutes(round(abs(start - now) / one_minute), lang)
        event_end = format_when(event.end, all_day=False, tz=tz, lang=lang)

    context = {
        "event_name": titles.display(event.summary),
        "event_date": event_date,
        "event_start": format_when(event.start, event.all_day, tz, lang),
        "event_end": event_end,
        "event_description": event.description,
        "event_location": event.location,
        "calendar_name": calendar_name,
        "days_until": str((start_day - today).days),
        "minutes_until": str(max(0, round((start - now) / one_minute))),
        "minutes_ago": str(max(0, round((now - start) / one_minute))),
        "status": event_status(event, now).value,
    }
    if missed_by:
        context["missed_by"] = ", ".join(missed_by)
    return context
