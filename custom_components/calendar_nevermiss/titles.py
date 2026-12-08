"""Hidden events and word replacements in event titles.

An event is hidden when its normalised title contains one of the hidden words, or when the hidden regular expression
is found in its original title. Replacements change only the title shown in the messages (``{event_name}``).

Pure module: it imports nothing from Home Assistant.

"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import logging
import re
from typing import cast
import unicodedata

from .const import EVENT_FIELD_MAX_LEN, ITEM_REPLACE, ITEM_SEARCH

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Replacement:
    """One word replacement of the titles shown in the messages.

    Attributes:
        search (str): The literal text to replace, as typed (leading and trailing spaces kept); never blank.
        replace (str): The text put in its place, as typed; may be empty.

    """

    search: str
    replace: str


def normalize_title(text: str) -> str:
    """Return a text without case, accents nor repeated spaces, for the word match.

    Args:
        text (str): A title or a hidden word.

    Returns:
        str: The text decomposed (NFKD), without its combining marks, case-folded, its spaces collapsed and stripped.

    """
    decomposed = unicodedata.normalize("NFKD", text)
    bare = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(bare.casefold().split())


def hidden_words(raw: object) -> list[str]:
    """Return the hidden words of a stored or submitted value, cleaned.

    Args:
        raw (object): The stored or submitted list of words.

    Returns:
        list[str]: The words stripped, in their order, without the blank ones nor the duplicates (compared on their
        normalised form, the first kept as typed); empty when ``raw`` is not a list or a tuple.

    """
    if not isinstance(raw, list | tuple):
        return []
    words: list[str] = []
    seen: set[str] = set()
    for item in cast("list[object]", raw):
        if not isinstance(item, str):
            continue
        word = item.strip()
        normalised = normalize_title(word)
        if not normalised or normalised in seen:
            continue
        seen.add(normalised)
        words.append(word)
    return words


def replacement_list(raw: object) -> list[Replacement]:
    """Return the replacements of a stored or submitted value.

    Args:
        raw (object): The stored or submitted list of ``{search, replace}`` mappings.

    Returns:
        list[Replacement]: The replacements in their order; an item that is not a mapping, or whose text to replace is
        not a non-blank string, is dropped. A replacement that is not a string reads as empty. Empty when ``raw`` is
        not a list or a tuple.

    """
    if not isinstance(raw, list | tuple):
        return []
    replacements: list[Replacement] = []
    for item in cast("list[object]", raw):
        if not isinstance(item, Mapping):
            continue
        row = cast("Mapping[str, object]", item)
        search = row.get(ITEM_SEARCH)
        if not isinstance(search, str) or not search.strip():
            continue
        replace = row.get(ITEM_REPLACE)
        replacements.append(Replacement(search=search, replace=replace if isinstance(replace, str) else ""))
    return replacements


def compile_pattern(text: str) -> re.Pattern[str]:
    """Compile the hidden regular expression, case-insensitive.

    Args:
        text (str): The regular expression, as typed.

    Returns:
        re.Pattern[str]: The compiled expression.

    Raises:
        re.error: The expression cannot be compiled (also for an overflow or a too deep recursion while compiling).

    """
    try:
        return re.compile(text, re.IGNORECASE)
    except (OverflowError, RecursionError) as err:
        raise re.error(str(err)) from err


def _literal(text: str) -> Callable[[re.Match[str]], str]:
    """Return a replacement function that inserts a text as is (no backslash escape, no group reference).

    Args:
        text (str): The replacement text.

    Returns:
        Callable[[re.Match[str]], str]: A function for ``re.sub`` that returns ``text`` for any match.

    """

    def replace(_match: re.Match[str]) -> str:
        """Return the replacement text.

        Args:
            _match (re.Match[str]): The match being replaced (unused).

        Returns:
            str: The replacement text.

        """
        return text

    return replace


@dataclass(frozen=True, slots=True)
class TitleRules:
    """The hidden words, the hidden pattern and the word replacements of a notifier.

    Attributes:
        words (tuple[str, ...]): The hidden words, normalised, non-empty and unique.
        pattern (re.Pattern[str] | None): The hidden regular expression, compiled case-insensitive; None for none.
        replacements (tuple[Replacement, ...]): The replacements, in the order of the list.

    """

    words: tuple[str, ...] = ()
    pattern: re.Pattern[str] | None = None
    replacements: tuple[Replacement, ...] = ()

    @classmethod
    def from_options(cls, words: object, pattern: object, replacements: object) -> TitleRules:
        """Build the rules from the stored options; never raises.

        Args:
            words (object): The stored hidden words.
            pattern (object): The stored hidden pattern (a blank or non-string value means none).
            replacements (object): The stored replacements.

        Returns:
            TitleRules: The rules. A pattern that does not compile is dropped with a warning.

        """
        compiled: re.Pattern[str] | None = None
        if isinstance(pattern, str) and pattern.strip():
            try:
                compiled = compile_pattern(pattern)
            except re.error as err:
                _LOGGER.warning("The hidden pattern of the options cannot be used: %s", err)
        return cls(
            words=tuple(normalize_title(word) for word in hidden_words(words)),
            pattern=compiled,
            replacements=tuple(replacement_list(replacements)),
        )

    def is_hidden(self, title: str) -> bool:
        """Tell whether an event is hidden by its title.

        Args:
            title (str): The original title of the event.

        Returns:
            bool: True when the normalised title contains a hidden word, or the pattern is found in the title.

        """
        if self.words:
            normalised = normalize_title(title)
            if any(word in normalised for word in self.words):
                return True
        return self.pattern is not None and self.pattern.search(title) is not None

    def display(self, title: str) -> str:
        """Return the title shown in the messages, replacements applied.

        Args:
            title (str): The original title of the event.

        Returns:
            str: The title after each replacement in order (case-insensitive literal text), its spaces collapsed and
            stripped; the original title when there is no replacement or when nothing is left.

        """
        if not self.replacements:
            return title
        result = title
        for replacement in self.replacements:
            result = re.sub(re.escape(replacement.search), _literal(replacement.replace), result, flags=re.IGNORECASE)[
                :EVENT_FIELD_MAX_LEN
            ]
        return " ".join(result.split()) or title
