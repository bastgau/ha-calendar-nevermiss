"""Config flow and options flow of the Calendar NeverMiss integration.

The config flow has one step: the calendar and the recipients; every other option takes its default at setup. The
options flow has four steps (general, timed events, all-day events, texts); the entry is written only after the last
one. Parsing and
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
    ObjectSelector,  # pyright: ignore[reportUnknownVariableType]
    ObjectSelectorConfig,
    SelectSelector,  # pyright: ignore[reportUnknownVariableType]
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,  # pyright: ignore[reportUnknownVariableType]
    TextSelectorConfig,
    TimeSelector,  # pyright: ignore[reportUnknownVariableType]
)
from homeassistant.util import dt as dt_util

from .const import (
    CALENDAR_DOMAIN,
    CONF_ALL_DAY_IGNORED_LOG,
    CONF_ALL_DAY_MODE,
    CONF_ALL_DAY_REMINDERS,
    CONF_ALL_DAY_TIME,
    CONF_CALENDAR_ENTITY,
    CONF_CATCH_UP,
    CONF_EXPIRY_MINUTES,
    CONF_FALLBACK_RECIPIENTS,
    CONF_GROUP,
    CONF_MISSED_ENABLED,
    CONF_MISSED_EXPIRY_MINUTES,
    CONF_MISSED_TEXT,
    CONF_ONGOING_TEXT,
    CONF_PAST_TEXT,
    CONF_RECIPIENTS,
    CONF_REMINDERS,
    CONF_TIMED_IGNORED_LOG,
    CONF_TIMED_MODE,
    CONF_TITLE_TEXT,
    DEFAULT_ALL_DAY_TIME,
    DEFAULT_EXPIRY_MINUTES,
    DEFAULT_MISSED_EXPIRY_MINUTES,
    DOMAIN,
    ITEM_DAYS,
    ITEM_OFFSET,
    ITEM_TEXT,
    CatchUp,
    KindMode,
)
from .i18n import async_load_default_texts
from .models import DefaultTexts, default_options, normalize_service_names, strip_defaults
from .sender import available_notify_services
from .templates import KNOWN_MARKERS
from .validation import (
    FieldError,
    OptionsInvalid,
    format_all_day_reminders,
    format_duration_minutes,
    format_reminders,
    parse_all_day_reminders,
    parse_expiry_minutes,
    parse_reminders,
    validate_all_day,
    validate_general,
    validate_texts,
    validate_timed,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence

    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.selector import Selector

    from .models import AllDayRule, ReminderRule

# The only error code that needs Home Assistant (the notify services that exist); the others come from validation.py.
ERROR_UNKNOWN_SERVICE: Final = "unknown_service"

_STEP_REMINDERS: Final = "reminders"
_STEP_ALL_DAY: Final = "all_day"
_STEP_TEXTS: Final = "texts"
_RECIPIENT_KEYS: Final = (CONF_RECIPIENTS, CONF_FALLBACK_RECIPIENTS)
# The two expiries: stored as integer minutes, edited as a text duration, under the same keys.
_EXPIRY_DEFAULTS: Final = {
    CONF_EXPIRY_MINUTES: DEFAULT_EXPIRY_MINUTES,
    CONF_MISSED_EXPIRY_MINUTES: DEFAULT_MISSED_EXPIRY_MINUTES,
}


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


def _mode_selector(key: str) -> Selector[Any]:
    """Build the selector of the mode of one kind of events.

    Args:
        key (str): The option key, which is also the translation key of the labels (``timed_mode``, ``all_day_mode``).

    Returns:
        Selector[Any]: A list of the two modes, notify and ignore.

    """
    return SelectSelector(  # pyright: ignore[reportUnknownVariableType]
        SelectSelectorConfig(
            options=[mode.value for mode in KindMode], mode=SelectSelectorMode.LIST, translation_key=key
        )
    )


def _reminders_selector(key: str, duration_field: str) -> Selector[Any]:
    """Build the selector of a list of reminders: one object per reminder, a duration and a text.

    The duration is typed as text and read at save by the same parsers as before; the labels of the two fields come from
    the translations (``selector.<key>.fields.<field>``). The list shows each duration as the label of the item and its
    text as the description.

    Args:
        key (str): The option key, which is also the translation key (``reminders``, ``all_day_reminders``).
        duration_field (str): The name of the duration field in an item (``offset`` or ``days``).

    Returns:
        Selector[Any]: A multiple object selector with the two required fields.

    """
    return ObjectSelector(  # pyright: ignore[reportUnknownVariableType]
        ObjectSelectorConfig(
            multiple=True,
            fields={
                duration_field: {"required": True, "selector": TextSelector()},
                ITEM_TEXT: {"required": True, "selector": TextSelector(TextSelectorConfig(multiline=True))},
            },
            label_field=duration_field,
            description_field=ITEM_TEXT,
            translation_key=key,
        )
    )


def _expiry_texts(options: Mapping[str, Any]) -> dict[str, str]:
    """Write the stored expiries as the texts the form shows.

    Args:
        options (Mapping[str, Any]): The effective options; an expiry that is not an integer shows its default.

    Returns:
        dict[str, str]: The compact text of each expiry, e.g. ``{"expiry_minutes": "30min", "missed_expiry_minutes": "1d"}``.

    """
    texts: dict[str, str] = {}
    for key, default in _EXPIRY_DEFAULTS.items():
        value = options.get(key)
        texts[key] = format_duration_minutes(
            default if isinstance(value, bool) or not isinstance(value, int) else value
        )
    return texts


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
                probatio.Required(CONF_CALENDAR_ENTITY): EntitySelector(EntitySelectorConfig(domain=CALENDAR_DOMAIN)),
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
    """Edit a notifier in four forms; the entry is written, and reloaded, after the last one.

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
        """Edit the recipients, the expiries, the grouping and the catch-up mode.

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
                self._pending.update(self._general_options(values))
                return await self.async_step_reminders()
            errors, placeholders = _form_errors(found)

        services = sorted(
            set(available_notify_services(self.hass)).union(*(self._current[key] for key in _RECIPIENT_KEYS))
        )
        schema = probatio.Schema(
            {
                probatio.Required(CONF_RECIPIENTS): _service_selector(services),
                probatio.Optional(CONF_FALLBACK_RECIPIENTS): _service_selector(services),
                probatio.Required(CONF_EXPIRY_MINUTES): TextSelector(),
                probatio.Required(CONF_MISSED_ENABLED): BooleanSelector(),
                probatio.Required(CONF_MISSED_EXPIRY_MINUTES): TextSelector(),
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
        return self._show(
            "init",
            schema,
            {**self._current, **_expiry_texts(self._current), **(user_input or {})},
            errors,
            placeholders,
        )

    def _show(
        self,
        step_id: str,
        schema: probatio.Schema,
        suggested: Mapping[str, Any],
        errors: dict[str, str],
        placeholders: dict[str, str],
    ) -> ConfigFlowResult:
        """Show the form of one step, with its suggested values and its errors.

        The texts step is the last one of the flow, the others lead to a next step.

        Args:
            step_id (str): The id of the step.
            schema (probatio.Schema): The fields of the form.
            suggested (Mapping[str, Any]): The values the fields show.
            errors (dict[str, str]): The error code per field.
            placeholders (dict[str, str]): The description placeholders.

        Returns:
            ConfigFlowResult: The form.

        """
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
            description_placeholders=placeholders,
            last_step=step_id == _STEP_TEXTS,
        )

    @staticmethod
    def _general_options(values: Mapping[str, Any]) -> dict[str, Any]:
        """Turn the validated general form into stored options.

        Args:
            values (Mapping[str, Any]): The submitted values, already validated by ``validate_general``.

        Returns:
            dict[str, Any]: The values, with the two expiries as integer minutes.

        """
        options = dict(values)
        for key in _EXPIRY_DEFAULTS:
            minutes = parse_expiry_minutes(values.get(key))
            if minutes is None:
                options.pop(key, None)
            else:
                options[key] = minutes
        return options

    def _missed_enabled(self) -> bool:
        """Tell whether "missed" notices are enabled, as submitted on the general form or else as stored.

        Returns:
            bool: True when the notices are enabled.

        """
        return bool(self._pending.get(CONF_MISSED_ENABLED, self._current[CONF_MISSED_ENABLED]))

    async def async_step_reminders(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit the timed events: notify or ignore, the log option and the reminders (a duration and a text each).

        Args:
            user_input (dict[str, Any] | None): The submitted values, or None to show the form.

        Returns:
            ConfigFlowResult: The form (with errors if any), then the next step.

        """
        await self._async_defaults()
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {"markers": _markers_text(KNOWN_MARKERS)}
        suggested: dict[str, Any] = {
            CONF_TIMED_MODE: self._current[CONF_TIMED_MODE],
            CONF_TIMED_IGNORED_LOG: self._current[CONF_TIMED_IGNORED_LOG],
            CONF_REMINDERS: format_reminders(self._current[CONF_REMINDERS]),
        }
        if user_input is not None:
            found = validate_timed(user_input, self._missed_enabled())
            if not found:
                self._pending.update(self._timed_options(user_input))
                return await self.async_step_all_day()
            suggested.update(user_input)
            errors, error_placeholders = _form_errors(found)
            placeholders.update(error_placeholders)

        schema = probatio.Schema(
            {
                probatio.Required(CONF_TIMED_MODE): _mode_selector(CONF_TIMED_MODE),
                probatio.Optional(CONF_TIMED_IGNORED_LOG): BooleanSelector(),
                probatio.Optional(CONF_REMINDERS): _reminders_selector(CONF_REMINDERS, ITEM_OFFSET),
            }
        )
        return self._show(_STEP_REMINDERS, schema, suggested, errors, placeholders)

    def _stored_rules(
        self,
        user_input: Mapping[str, Any],
        field: str,
        parser: Callable[[object], Sequence[ReminderRule | AllDayRule]],
        item_key: str,
    ) -> list[dict[str, Any]]:
        """Turn the submitted reminders of one kind into the list of dictionaries that is stored.

        The field is validated only when its kind is notified: when it is ignored, the rules are stored only if the field
        parses, otherwise the stored rules are kept.

        Args:
            user_input (Mapping[str, Any]): The submitted values.
            field (str): The option key of the reminders, which is also the key of the field.
            parser (Callable[[object], Sequence[ReminderRule | AllDayRule]]): The parser of the field.
            item_key (str): The key of the duration in a stored item, which is also the attribute of the parsed rule
            (``offset`` or ``days``).

        Returns:
            list[dict[str, Any]]: One ``{item_key, text}`` dictionary per rule, or the stored rules.

        """
        rules: list[dict[str, Any]] = self._current[field]
        with contextlib.suppress(OptionsInvalid):  # only when the kind is ignored: the field was not validated
            rules = [
                {item_key: getattr(rule, item_key), ITEM_TEXT: rule.text} for rule in parser(user_input.get(field))
            ]
        return rules

    def _timed_options(self, user_input: Mapping[str, Any]) -> dict[str, Any]:
        """Turn the validated timed events form into stored options.

        When timed events are ignored their field is not validated: it is stored only if it parses, otherwise the
        stored rules are kept.

        Args:
            user_input (Mapping[str, Any]): The submitted values, already validated by ``validate_timed``.

        Returns:
            dict[str, Any]: The mode, the log flag and the rules as a list of dictionaries.

        """
        return {
            CONF_TIMED_MODE: user_input[CONF_TIMED_MODE],
            CONF_TIMED_IGNORED_LOG: bool(user_input.get(CONF_TIMED_IGNORED_LOG, False)),
            CONF_REMINDERS: self._stored_rules(user_input, CONF_REMINDERS, parse_reminders, ITEM_OFFSET),
        }

    async def async_step_all_day(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit the all-day events: notify or ignore, the log option, the time and the reminders (days and text each).

        Args:
            user_input (dict[str, Any] | None): The submitted values, or None to show the form.

        Returns:
            ConfigFlowResult: The form (with errors if any), then the next step.

        """
        await self._async_defaults()
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {"markers": _markers_text(KNOWN_MARKERS)}
        suggested: dict[str, Any] = {
            CONF_ALL_DAY_MODE: self._current[CONF_ALL_DAY_MODE],
            CONF_ALL_DAY_IGNORED_LOG: self._current[CONF_ALL_DAY_IGNORED_LOG],
            CONF_ALL_DAY_TIME: self._current[CONF_ALL_DAY_TIME],
            CONF_ALL_DAY_REMINDERS: format_all_day_reminders(self._current[CONF_ALL_DAY_REMINDERS]),
        }
        if user_input is not None:
            timed_mode = KindMode(self._pending.get(CONF_TIMED_MODE, self._current[CONF_TIMED_MODE]))
            found = validate_all_day(user_input, self._missed_enabled(), timed_mode)
            if not found:
                self._pending.update(self._all_day_options(user_input))
                return await self.async_step_texts()
            suggested.update(user_input)
            errors, error_placeholders = _form_errors(found)
            placeholders.update(error_placeholders)

        schema = probatio.Schema(
            {
                probatio.Required(CONF_ALL_DAY_MODE): _mode_selector(CONF_ALL_DAY_MODE),
                probatio.Optional(CONF_ALL_DAY_IGNORED_LOG): BooleanSelector(),
                probatio.Required(CONF_ALL_DAY_TIME): TimeSelector(),
                probatio.Optional(CONF_ALL_DAY_REMINDERS): _reminders_selector(CONF_ALL_DAY_REMINDERS, ITEM_DAYS),
            }
        )
        return self._show(_STEP_ALL_DAY, schema, suggested, errors, placeholders)

    def _all_day_options(self, user_input: Mapping[str, Any]) -> dict[str, Any]:
        """Turn the validated all-day events form into stored options.

        When all-day events are ignored their field is not validated: it is stored only if it parses, otherwise the
        stored rules are kept.

        Args:
            user_input (Mapping[str, Any]): The submitted values, already validated by ``validate_all_day``.

        Returns:
            dict[str, Any]: The mode, the log flag, the time as ``HH:MM:SS`` and the rules as a list of dictionaries.

        """
        all_day_time = dt_util.parse_time(str(user_input[CONF_ALL_DAY_TIME]))
        return {
            CONF_ALL_DAY_MODE: user_input[CONF_ALL_DAY_MODE],
            CONF_ALL_DAY_IGNORED_LOG: bool(user_input.get(CONF_ALL_DAY_IGNORED_LOG, False)),
            CONF_ALL_DAY_TIME: all_day_time.strftime("%H:%M:%S") if all_day_time is not None else DEFAULT_ALL_DAY_TIME,
            CONF_ALL_DAY_REMINDERS: self._stored_rules(
                user_input, CONF_ALL_DAY_REMINDERS, parse_all_day_reminders, ITEM_DAYS
            ),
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
                known = default_options(defaults)
                merged = {
                    key: value for key, value in {**self._current, **self._pending, **texts}.items() if key in known
                }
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
        return self._show(_STEP_TEXTS, schema, suggested, errors, placeholders)
