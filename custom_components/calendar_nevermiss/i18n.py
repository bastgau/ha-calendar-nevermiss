"""Default notification texts and the words of the test page, in the language of Home Assistant.

The texts live in the translation files, under the top-level ``common`` key; they are read through Home Assistant's own
translation loader, which reads the files in an executor and falls back on English for a missing key or language.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from homeassistant.helpers import translation

from .const import DEFAULT_TEXT_KEYS, DOMAIN, TEST_LABEL_KEYS
from .models import DefaultTexts, SampleLabels

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

TRANSLATION_CATEGORY = "common"


async def _async_common(hass: HomeAssistant) -> dict[str, str]:
    """Load the ``common`` translations of the integration in the language of Home Assistant.

    Args:
        hass (HomeAssistant): The Home Assistant instance.

    Returns:
        dict[str, str]: The flat translations, keyed ``component.<domain>.common.<key>``.

    """
    return await translation.async_get_translations(hass, hass.config.language, TRANSLATION_CATEGORY, [DOMAIN])


def _warn_missing(flat: Mapping[str, str], keys: Iterable[str]) -> None:
    """Log one warning per key absent from the translations.

    Args:
        flat (Mapping[str, str]): The flat translations.
        keys (Iterable[str]): The keys expected under ``common``.

    """
    for key in keys:
        if f"component.{DOMAIN}.{TRANSLATION_CATEGORY}.{key}" not in flat:
            _LOGGER.warning("The translation %s is missing", key)


async def async_load_default_texts(hass: HomeAssistant) -> DefaultTexts:
    """Load the default texts of the language of Home Assistant.

    A language without a translation file gets English. A key absent even from English (a packaging bug) is replaced by
    a neutral text, with one warning per key.

    Args:
        hass (HomeAssistant): The Home Assistant instance.

    Returns:
        DefaultTexts: The default texts.

    """
    flat = await _async_common(hass)
    _warn_missing(flat, DEFAULT_TEXT_KEYS)
    return DefaultTexts.from_translations(flat, DOMAIN)


async def async_load_sample_labels(hass: HomeAssistant) -> SampleLabels:
    """Load the words of the "Test a reminder" page in the language of Home Assistant.

    A language without a translation file gets English. A key absent even from English (a packaging bug) is replaced by
    the key itself, with one warning per key.

    Args:
        hass (HomeAssistant): The Home Assistant instance.

    Returns:
        SampleLabels: The labels and the name of the fictitious event.

    """
    flat = await _async_common(hass)
    _warn_missing(flat, TEST_LABEL_KEYS)
    return SampleLabels.from_translations(flat, DOMAIN)
