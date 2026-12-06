"""Config flow and options flow of the Calendar NeverMiss integration.

The config flow has one step: the calendar and the recipients; every other option takes its default at setup. The
options flow has three steps (general, reminders, texts); the entry is written only after the last one. Parsing and
validation are done by ``validation.py``; this module only adds what needs Home Assistant (the real notify services,
the selectors, the translations of the default texts).
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any, Final

import probatio

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,  # pyright: ignore[reportUnknownVariableType]
    EntitySelector,  # pyright: ignore[reportUnknownVariableType]
    EntitySelectorConfig,
    NumberSelector,  # pyright: ignore[reportUnknownVariableType]
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,  # pyright: ignore[reportUnknownVariableType]
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,  # pyright: ignore[reportUnknownVariableType]
    TextSelectorConfig,
    TimeSelector,  # pyright: ignore[reportUnknownVariableType]
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ALL_DAY_MODE,
    CONF_ALL_DAY_REMINDERS,
    CONF_ALL_DAY_TIME,
    CONF_CALENDAR_ENTITY,
    CONF_CATCH_UP,
    CONF_EXPIRY_HOURS,
    CONF_FALLBACK_RECIPIENTS,
    CONF_GROUP,
    CONF_MISSED_ENABLED,
    CONF_MISSED_EXPIRY_HOURS,
    CONF_MISSED_TEXT,
    CONF_ONGOING_TEXT,
    CONF_PAST_TEXT,
    CONF_RECIPIENTS,
    CONF_REMINDERS,
    CONF_TITLE_TEXT,
    DEFAULT_ALL_DAY_TIME,
    DOMAIN,
    EXPIRY_HOURS_MAX,
    EXPIRY_HOURS_MIN,
    AllDayMode,
    CatchUp,
)
from .i18n import async_load_default_texts
from .models import DefaultTexts, default_options, normalize_service_names, strip_defaults
from .sender import available_notify_services
from .templates import KNOWN_MARKERS
from .validation import (
    FieldError,
    OptionsInvalid,
    format_all_day_lines,
    format_reminder_lines,
    parse_all_day_lines,
    parse_reminder_lines,
    validate_general,
    validate_rules,
    validate_texts,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.selector import Selector

# The only error code that needs Home Assistant (the notify services that exist); the others come from validation.py.
ERROR_UNKNOWN_SERVICE: Final = "unknown_service"

_STEP_REMINDERS: Final = "reminders"
_STEP_TEXTS: Final = "texts"
_RECIPIENT_KEYS: Final = (CONF_RECIPIENTS, CONF_FALLBACK_RECIPIENTS)
_CALENDAR_DOMAIN: Final = "calendar"


def _service_selector(options: list[str]) -> Selector[Any]:
    """Build the selector of notify service names.

    No dedicated notify selector exists, so a dropdown of the services that exist, plus free typing.

    Args:
        options (list[str]): The names to propose.

    Returns:
        Selector[Any]: A multiple-choice dropdown that accepts custom values.

    """
    return SelectSelector(  # pyright: ignore[reportUnknownVariableType]
        SelectSelectorConfig(options=options, multiple=True, custom_value=True, mode=SelectSelectorMode.DROPDOWN)
    )


def _hours_selector() -> Selector[Any]:
    """Build the selector of a duration in hours.

    Returns:
        Selector[Any]: A box from ``EXPIRY_HOURS_MIN`` to ``EXPIRY_HOURS_MAX`` hours; any step, so ``0.5`` is allowed.

    """
    return NumberSelector(  # pyright: ignore[reportUnknownVariableType]
        NumberSelectorConfig(
            min=EXPIRY_HOURS_MIN,
            max=EXPIRY_HOURS_MAX,
            step="any",
            mode=NumberSelectorMode.BOX,
            unit_of_measurement="h",
        )
    )


def _normalised(user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Return the submitted values with the recipient lists normalised.

    Args:
        user_input (Mapping[str, Any]): The submitted values.

    Returns:
        dict[str, Any]: A copy where ``recipients`` and ``fallback_recipients`` are lists of normalised names; an
        absent fallback list becomes empty.

    """
    return {**user_input, **{key: normalize_service_names(user_input.get(key)) for key in _RECIPIENT_KEYS}}


def _general_errors(hass: HomeAssistant, values: Mapping[str, Any], stored: Collection[str] = ()) -> list[FieldError]:
    """Validate the recipients (and the expiry fields when present), including the existence of the services.

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        values (Mapping[str, Any]): The submitted values, recipients already normalised.
        stored (Collection[str]): Service names already stored in the options, whose existence is not checked: a service
        may be unregistered right now (the options flow). Empty for a new notifier.

    Returns:
        list[FieldError]: The errors found. The existence errors come last, so for one field the other errors win.

    """
    errors = validate_general(values)
    available = set(available_notify_services(hass))
    errors.extend(
        FieldError(key, ERROR_UNKNOWN_SERVICE, {"service": name})
        for key in _RECIPIENT_KEYS
        for name in values[key]
        if name not in available and name not in stored
    )
    return errors


def _form_errors(errors: list[FieldError]) -> tuple[dict[str, str], dict[str, str]]:
    """Turn the validation errors into what a form shows.

    A form can show one error per field: the first one wins.

    Args:
        errors (list[FieldError]): The errors found, in order of priority.

    Returns:
        tuple[dict[str, str], dict[str, str]]: The error code per field, and the placeholders of the errors shown,
        merged.

    """
    codes: dict[str, str] = {}
    placeholders: dict[str, str] = {}
    for error in errors:
        if error.field in codes:
            continue
        codes[error.field] = error.code
        placeholders.update(error.placeholders)
    return codes, placeholders


def _markers_text(markers: frozenset[str]) -> str:
    """Write the markers for a form description.

    Args:
        markers (frozenset[str]): The marker names.

    Returns:
        str: The markers in braces, sorted and separated by commas, e.g. ``{calendar_name}, {days_until}``.

    """
    return ", ".join(f"{{{marker}}}" for marker in sorted(markers))


class NeverMissConfigFlow(ConfigFlow, domain=DOMAIN):
    """Create a notifier: one calendar and its recipients."""

    VERSION = 1
    MINOR_VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the calendar and the recipients.

        The names are normalised and stored; every other option is absent, i.e. at its default, resolved at setup.

        Args:
            user_input (dict[str, Any] | None): The submitted values, or None to show the form.

        Returns:
            ConfigFlowResult: The form (with errors if any), an abort when the calendar already has a notifier, or the
            new entry.

        """
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if user_input is not None:
            values = _normalised(user_input)
            found = _general_errors(self.hass, values)
            if not found:
                calendar: str = values[CONF_CALENDAR_ENTITY]
                await self.async_set_unique_id(calendar)
                self._abort_if_unique_id_configured()
                state = self.hass.states.get(calendar)
                return self.async_create_entry(
                    title=state.name if state is not None else calendar,
                    data={CONF_CALENDAR_ENTITY: calendar},
                    options={key: values[key] for key in _RECIPIENT_KEYS},
                )
            errors, placeholders = _form_errors(found)

        services = available_notify_services(self.hass)
        schema = probatio.Schema(
            {
                probatio.Required(CONF_CALENDAR_ENTITY): EntitySelector(EntitySelectorConfig(domain=_CALENDAR_DOMAIN)),
                probatio.Required(CONF_RECIPIENTS): _service_selector(services),
                probatio.Optional(CONF_FALLBACK_RECIPIENTS): _service_selector(services),
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
            description_placeholders=placeholders,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> NeverMissOptionsFlow:  # noqa: ARG004
        """Return the options flow of an entry.

        Args:
            config_entry (ConfigEntry): The config entry, unused: the flow reads it from its own handler.

        Returns:
            NeverMissOptionsFlow: The options flow.

        """
        return NeverMissOptionsFlow()


class NeverMissOptionsFlow(OptionsFlowWithReload):
    """Edit a notifier in three forms; the entry is written, and reloaded, after the last one.

    Attributes:
        _defaults (DefaultTexts | None): The default texts of the language of Home Assistant, loaded once.
        _current (dict[str, Any]): The effective options: the defaults, overlaid with what the entry stores.
        _pending (dict[str, Any]): The values of the steps already validated.

    """

    def __init__(self) -> None:
        """Initialise the flow."""
        super().__init__()
        self._defaults: DefaultTexts | None = None
        self._current: dict[str, Any] = {}
        self._pending: dict[str, Any] = {}

    async def _async_defaults(self) -> DefaultTexts:
        """Load the default texts and the effective options, once.

        Returns:
            DefaultTexts: The default texts of the language of Home Assistant.

        """
        if self._defaults is None:
            self._defaults = await async_load_default_texts(self.hass)
            self._current = default_options(self._defaults) | dict(self.config_entry.options)
        return self._defaults

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit the recipients, the expiry, the grouping and the catch-up mode.

        Args:
            user_input (dict[str, Any] | None): The submitted values, or None to show the form.

        Returns:
            ConfigFlowResult: The form (with errors if any), then the next step.

        """
        await self._async_defaults()
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if user_input is not None:
            values = _normalised(user_input)
            stored = {name for key in _RECIPIENT_KEYS for name in self._current[key]}
            found = _general_errors(self.hass, values, stored)
            if not found:
                self._pending.update(values)
                return await self.async_step_reminders()
            errors, placeholders = _form_errors(found)

        services = sorted(
            set(available_notify_services(self.hass)).union(*(self._current[key] for key in _RECIPIENT_KEYS))
        )
        schema = probatio.Schema(
            {
                probatio.Required(CONF_RECIPIENTS): _service_selector(services),
                probatio.Optional(CONF_FALLBACK_RECIPIENTS): _service_selector(services),
                probatio.Required(CONF_EXPIRY_HOURS): _hours_selector(),
                probatio.Required(CONF_MISSED_ENABLED): BooleanSelector(),
                probatio.Required(CONF_MISSED_EXPIRY_HOURS): _hours_selector(),
                probatio.Required(CONF_GROUP): BooleanSelector(),
                probatio.Required(CONF_CATCH_UP): SelectSelector(
                    SelectSelectorConfig(
                        options=[mode.value for mode in CatchUp],
                        mode=SelectSelectorMode.LIST,
                        translation_key=CONF_CATCH_UP,
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, {**self._current, **(user_input or {})}),
            errors=errors,
            description_placeholders=placeholders,
            last_step=False,
        )

    async def async_step_reminders(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit the reminders, one ``offset | text`` line per rule, and the all-day settings.

        Args:
            user_input (dict[str, Any] | None): The submitted values, or None to show the form.

        Returns:
            ConfigFlowResult: The form (with errors if any), then the next step.

        """
        await self._async_defaults()
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {"markers": _markers_text(KNOWN_MARKERS)}
        suggested: dict[str, Any] = {
            CONF_REMINDERS: format_reminder_lines(self._current[CONF_REMINDERS]),
            CONF_ALL_DAY_MODE: self._current[CONF_ALL_DAY_MODE],
            CONF_ALL_DAY_TIME: self._current[CONF_ALL_DAY_TIME],
            CONF_ALL_DAY_REMINDERS: format_all_day_lines(self._current[CONF_ALL_DAY_REMINDERS]),
        }
        if user_input is not None:
            missed_enabled = bool(self._pending.get(CONF_MISSED_ENABLED, self._current[CONF_MISSED_ENABLED]))
            found = validate_rules(user_input, missed_enabled)
            if not found:
                self._pending.update(self._rules_from(user_input))
                return await self.async_step_texts()
            suggested.update(user_input)
            errors, error_placeholders = _form_errors(found)
            placeholders.update(error_placeholders)

        schema = probatio.Schema(
            {
                probatio.Required(CONF_REMINDERS): TextSelector(TextSelectorConfig(multiline=True)),
                probatio.Required(CONF_ALL_DAY_MODE): SelectSelector(
                    SelectSelectorConfig(
                        options=[mode.value for mode in AllDayMode],
                        mode=SelectSelectorMode.LIST,
                        translation_key=CONF_ALL_DAY_MODE,
                    )
                ),
                probatio.Required(CONF_ALL_DAY_TIME): TimeSelector(),
                probatio.Optional(CONF_ALL_DAY_REMINDERS): TextSelector(TextSelectorConfig(multiline=True)),
            }
        )
        return self.async_show_form(
            step_id=_STEP_REMINDERS,
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
            description_placeholders=placeholders,
            last_step=False,
        )

    def _rules_from(self, user_input: Mapping[str, Any]) -> dict[str, Any]:
        """Turn the validated form of the reminders step into stored options.

        When all-day events are ignored their field is not validated: it is stored only if it parses, otherwise the
        stored rules are kept.

        Args:
            user_input (Mapping[str, Any]): The submitted values, already validated by ``validate_rules``.

        Returns:
            dict[str, Any]: The options of the step: rules as lists of dictionaries, mode, time as ``HH:MM:SS``.

        """
        all_day_rules = self._current[CONF_ALL_DAY_REMINDERS]
        with contextlib.suppress(OptionsInvalid):  # only when all-day events are ignored: the field was not validated
            all_day_rules = [
                {"days": rule.days, "text": rule.text}
                for rule in parse_all_day_lines(str(user_input.get(CONF_ALL_DAY_REMINDERS) or ""))
            ]
        all_day_time = dt_util.parse_time(str(user_input[CONF_ALL_DAY_TIME]))
        return {
            CONF_REMINDERS: [
                {"offset": rule.offset, "text": rule.text}
                for rule in parse_reminder_lines(str(user_input[CONF_REMINDERS]))
            ],
            CONF_ALL_DAY_MODE: user_input[CONF_ALL_DAY_MODE],
            CONF_ALL_DAY_TIME: all_day_time.strftime("%H:%M:%S") if all_day_time is not None else DEFAULT_ALL_DAY_TIME,
            CONF_ALL_DAY_REMINDERS: all_day_rules,
        }

    async def async_step_texts(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit the title and the three global texts, then save the options.

        What is left at the default text, or at the default rule list, is not stored (``strip_defaults``), so it keeps
        following the language of Home Assistant.

        Args:
            user_input (dict[str, Any] | None): The submitted values, or None to show the form.

        Returns:
            ConfigFlowResult: The form (with errors if any), or the end of the flow.

        """
        defaults = await self._async_defaults()
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {
            "markers": _markers_text(KNOWN_MARKERS),
            "missed_by": "{missed_by}",
        }
        suggested: dict[str, Any] = {
            key: self._current[key] for key in (CONF_TITLE_TEXT, CONF_ONGOING_TEXT, CONF_PAST_TEXT, CONF_MISSED_TEXT)
        }
        if user_input is not None:
            found = validate_texts(user_input)
            if not found:
                texts = {key: str(value).strip() for key, value in user_input.items()}
                merged = {**self._current, **self._pending, **texts}
                return self.async_create_entry(data=strip_defaults(merged, defaults))
            suggested.update(user_input)
            errors, error_placeholders = _form_errors(found)
            placeholders.update(error_placeholders)

        schema = probatio.Schema(
            {
                probatio.Required(CONF_TITLE_TEXT): TextSelector(),
                probatio.Required(CONF_ONGOING_TEXT): TextSelector(TextSelectorConfig(multiline=True)),
                probatio.Required(CONF_PAST_TEXT): TextSelector(TextSelectorConfig(multiline=True)),
                probatio.Required(CONF_MISSED_TEXT): TextSelector(TextSelectorConfig(multiline=True)),
            }
        )
        return self.async_show_form(
            step_id=_STEP_TEXTS,
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
            description_placeholders=placeholders,
            last_step=True,
        )
