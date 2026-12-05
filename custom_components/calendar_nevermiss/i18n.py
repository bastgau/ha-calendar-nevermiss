"""Default notification texts in the language of Home Assistant.

The texts live in the translation files, under the top-level ``common`` key; they are read through Home Assistant's own
translation loader, which reads the files in an executor and falls back on English for a missing key or language.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from homeassistant.helpers import translation

from .const import DEFAULT_TEXT_KEYS, DOMAIN
from .models import DefaultTexts

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

TRANSLATION_CATEGORY = "common"


async def async_load_default_texts(hass: HomeAssistant) -> DefaultTexts:
    """Load the default texts of the language of Home Assistant.

    A language without a translation file gets English. A key absent even from English (a packaging bug) is replaced by
    a neutral text, with one warning per key.

    Args:
        hass (HomeAssistant): The Home Assistant instance.

    Returns:
        DefaultTexts: The default texts.

    """
    flat = await translation.async_get_translations(hass, hass.config.language, TRANSLATION_CATEGORY, [DOMAIN])
    for key in DEFAULT_TEXT_KEYS:
        if f"component.{DOMAIN}.{TRANSLATION_CATEGORY}.{key}" not in flat:
            _LOGGER.warning("The default text %s is missing from the translations", key)
    return DefaultTexts.from_translations(flat, DOMAIN)
