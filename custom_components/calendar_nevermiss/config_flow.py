"""Config flow and options flow of the Calendar NeverMiss integration.

The config flow has one step: the calendar and the recipients; every other option takes its default at setup. The
options flow opens on a menu of six pages (general, timed events, all-day events, hidden events, word replacements,
texts), a page to test a reminder and a save option: each page, once valid, keeps its values in the flow and returns to the menu; only save writes the
entry. Parsing and validation are done by ``validation.py`` and the test messages are built by ``sample.py``; this
module only adds what needs Home Assistant (the real notify services, the selectors, the translations, the sends).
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

from .calendar_reader import calendar_name
from .const import (
    CALENDAR_DOMAIN,
    CONF_ALL_DAY_IGNORED_LOG,
    CONF_ALL_DAY_MODE,
    CONF_ALL_DAY_REMINDERS,
    CONF_ALL_DAY_TIME,
    CONF_CALENDAR_ENTITY,
    CONF_EXPIRY_MINUTES,
    CONF_FALLBACK_RECIPIENTS,
    CONF_GROUP,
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
    CONF_TIMED_IGNORED_LOG,
    CONF_TIMED_MODE,
    CONF_TITLE_TEXT,
    DEFAULT_ALL_DAY_TIME,
    DEFAULT_EXPIRY_MINUTES,
    DEFAULT_MISSED_EXPIRY_MINUTES,
    DOMAIN,
    FORM_SAME_DAY_REMINDER,
    FORM_SAME_DAY_TEXT,
    FORM_START_REMINDER,
    FORM_START_TEXT,
    FORM_TEST_REMINDER,
    ITEM_DAYS,
    ITEM_OFFSET,
    ITEM_REPLACE,
    ITEM_SEARCH,
    ITEM_TEXT,
    TEST_CHOICE_BACK,
    KindMode,
)
from .i18n import async_load_default_texts, async_load_sample_labels
from .models import DefaultTexts, NotifierConfig, SampleLabels, default_options, service_names, strip_defaults
from .sample import sample_choices, sample_messages
from .sender import async_send_each, available_notify_services
from .templates import KNOWN_MARKERS
from .titles import hidden_words, replacement_list
from .validation import (
    FieldError,
    OptionsInvalid,
    format_all_day_reminders,
    format_duration_minutes,
    format_reminders,
    hide_options,
    parse_all_day_page,
    parse_expiry_minutes,
    parse_timed_page,
    replacement_options,
    start_rule_text,
    validate_all_day,
    validate_combination,
    validate_general,
    validate_hide,
    validate_missed_enabled,
    validate_replacements,
    validate_texts,
    validate_timed,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from homeassistant.helpers.selector import Selector

_STEP_INIT: Final = "init"  # the menu: the options flow always starts at init
_STEP_GENERAL: Final = "general"
_STEP_REMINDERS: Final = "reminders"
_STEP_ALL_DAY: Final = "all_day"
_STEP_HIDE: Final = "hide"
_STEP_REPLACE: Final = "replace"
_STEP_TEXTS: Final = "texts"
_STEP_TEST: Final = "test"  # form: the reminder to test
_STEP_TEST_RESULT: Final = "test_result"  # menu: the result, then test another reminder or back to the menu
_STEP_SAVE: Final = "save"  # a menu option only, never a form of its own
# The menu option ids are step ids: choosing one calls async_step_<id>. The labels come from the translations.
_MENU_OPTIONS: Final = (
    _STEP_GENERAL,
    _STEP_REMINDERS,
    _STEP_ALL_DAY,
    _STEP_HIDE,
    _STEP_REPLACE,
    _STEP_TEXTS,
    _STEP_TEST,
    _STEP_SAVE,
)
_TEST_RESULT_OPTIONS: Final = (_STEP_TEST, _STEP_INIT)
# The fields of the two pages that save may reopen with an error of the cross-page rules.
_PAGE_FIELDS: Final = {
    _STEP_REMINDERS: frozenset({CONF_TIMED_MODE, FORM_START_REMINDER}),
    _STEP_ALL_DAY: frozenset({CONF_ALL_DAY_MODE, FORM_SAME_DAY_REMINDER}),
}
_TEXT_KEYS: Final = (CONF_TITLE_TEXT, CONF_ONGOING_TEXT, CONF_PAST_TEXT, CONF_MISSED_TEXT)
_RECIPIENT_KEYS: Final = (CONF_RECIPIENTS, CONF_FALLBACK_RECIPIENTS)
# The two expiries: stored as integer minutes, edited as a text duration, under the same keys.
_EXPIRY_DEFAULTS: Final = {
    CONF_EXPIRY_MINUTES: DEFAULT_EXPIRY_MINUTES,
    CONF_MISSED_EXPIRY_MINUTES: DEFAULT_MISSED_EXPIRY_MINUTES,
}


def _service_selector(options: list[str]) -> Selector[Any]:
    """Build the pick list of notify services: choose one, then add the next; no free typing.

    No dedicated notify selector exists, so a multiple dropdown of the offered names. Without ``custom_value`` the
    selector itself refuses a name that is not offered.

    Args:
        options (list[str]): The names to offer, sorted.

    Returns:
        Selector[Any]: A multiple-choice dropdown limited to the offered names.

    """
    return SelectSelector(  # pyright: ignore[reportUnknownVariableType]
        SelectSelectorConfig(options=options, multiple=True, mode=SelectSelectorMode.DROPDOWN)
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


def _with_recipient_lists(user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Return the submitted values with the recipient lists in stored shape.

    Args:
        user_input (Mapping[str, Any]): The submitted values.

    Returns:
        dict[str, Any]: A copy where ``recipients`` and ``fallback_recipients`` are lists of service names (see
        ``service_names``); an absent fallback list becomes empty.

    """
    return {**user_input, **{key: service_names(user_input.get(key)) for key in _RECIPIENT_KEYS}}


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


def _results_text(results: Mapping[str, str]) -> str:
    """Write the result of a test, one Markdown list line per service.

    Args:
        results (Mapping[str, str]): ``ok`` or the error, per service, in the order of the sends.

    Returns:
        str: E.g. ``- `mobile_app_pixel`: ok``; the names in backticks so that Markdown keeps their underscores.

    """
    return "\n".join(f"- `{name}`: {result}" for name, result in results.items())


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

        The recipients are chosen from the notify services that exist; with none, the flow aborts before the form. The
        names are stored; every other option is absent, i.e. at its default, resolved at setup.

        Args:
            user_input (dict[str, Any] | None): The submitted values, or None to show the form.

        Returns:
            ConfigFlowResult: The form (with errors if any), an abort when no notify service exists or when the calendar
            already has a notifier, or the new entry.

        """
        services = available_notify_services(self.hass)
        if not services:
            return self.async_abort(reason="no_notify_services")
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if user_input is not None:
            values = _with_recipient_lists(user_input)
            found = validate_general(values)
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
    """Edit a notifier from a menu of pages; the entry is written, and reloaded, only by the save option.

    Attributes:
        _defaults (DefaultTexts | None): The default texts of the language of Home Assistant, loaded once.
        _current (dict[str, Any]): The options as stored: the defaults, overlaid with what the entry stores.
        _pending (dict[str, Any]): The values of the pages already accepted in this flow, in stored shape.
        _labels (SampleLabels | None): The words of the test page in the language of Home Assistant, loaded once.
        _test_choice (str | None): The reminder tested last in this flow.
        _test_report (dict[str, str] | None): The placeholders of the result menu of the last test.

    """

    def __init__(self) -> None:
        """Initialise the flow."""
        super().__init__()
        self._defaults: DefaultTexts | None = None
        self._current: dict[str, Any] = {}
        self._pending: dict[str, Any] = {}
        self._labels: SampleLabels | None = None
        self._test_choice: str | None = None
        self._test_report: dict[str, str] | None = None

    async def _async_defaults(self) -> DefaultTexts:
        """Load the default texts and the stored options, once.

        Returns:
            DefaultTexts: The default texts of the language of Home Assistant.

        """
        if self._defaults is None:
            self._defaults = await async_load_default_texts(self.hass)
            self._current = default_options(self._defaults) | dict(self.config_entry.options)
        return self._defaults

    def _effective(self) -> dict[str, Any]:
        """Return the effective options: what the pages accepted in this flow, else what the entry stores.

        Returns:
            dict[str, Any]: The stored options overlaid with the pending values, in stored shape.

        """
        return {**self._current, **self._pending}

    def _known_effective(self, defaults: DefaultTexts) -> dict[str, Any]:
        """Return the effective options limited to the keys the integration knows.

        Args:
            defaults (DefaultTexts): The default texts of the language of Home Assistant.

        Returns:
            dict[str, Any]: The effective options, without the stored keys the integration no longer knows.

        """
        known = default_options(defaults)
        return {key: value for key, value in self._effective().items() if key in known}

    def _effective_config(self, defaults: DefaultTexts) -> NotifierConfig:
        """Return the configuration as set in this flow, saved or not.

        Args:
            defaults (DefaultTexts): The default texts of the language of Home Assistant.

        Returns:
            NotifierConfig: The pages accepted in this flow, else what the entry stores, else the defaults.

        """
        return NotifierConfig.from_entry(self.config_entry.data, self._known_effective(defaults), defaults)

    async def _async_labels(self) -> SampleLabels:
        """Load the words of the test page, once.

        Returns:
            SampleLabels: The labels and the name of the fictitious event, in the language of Home Assistant.

        """
        if self._labels is None:
            self._labels = await async_load_sample_labels(self.hass)
        return self._labels

    def _missed_enabled(self) -> bool:
        """Tell whether "missed" notices are enabled, as accepted on the general page or else as stored.

        Returns:
            bool: True when the notices are enabled.

        """
        return bool(self._effective()[CONF_MISSED_ENABLED])

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the menu: the six pages, the test page and the save option.

        Args:
            user_input (dict[str, Any] | None): Unused: Home Assistant never passes input to a menu step.

        Returns:
            ConfigFlowResult: The menu.

        """
        await self._async_defaults()
        return self.async_show_menu(step_id=_STEP_INIT, menu_options=list(_MENU_OPTIONS))

    async def async_step_general(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit the recipients, the expiries, the "missed" notices and the grouping.

        Args:
            user_input (dict[str, Any] | None): The submitted values, or None to show the form.

        Returns:
            ConfigFlowResult: The form (with errors if any), or the menu once the values are valid.

        """
        await self._async_defaults()
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if user_input is not None:
            values = _with_recipient_lists(user_input)
            found = validate_general(values)
            if not found:
                options = self._general_options(values)
                found = validate_missed_enabled({**self._effective(), **options})
                if not found:
                    self._pending.update(options)
                    return await self.async_step_init()
            errors, placeholders = _form_errors(found)

        effective = self._effective()
        return self._general_form({**effective, **_expiry_texts(effective), **(user_input or {})}, errors, placeholders)

    def _general_form(
        self, suggested: Mapping[str, Any], errors: dict[str, str], placeholders: dict[str, str]
    ) -> ConfigFlowResult:
        """Show the general page.

        The dropdown of the recipients offers the notify services that exist, the names stored in the entry and the
        names accepted earlier in this flow.

        Args:
            suggested (Mapping[str, Any]): The values to pre-fill, in form shape.
            errors (dict[str, str]): The error code per field.
            placeholders (dict[str, str]): The placeholders of the errors shown.

        Returns:
            ConfigFlowResult: The form of the general page.

        """
        effective = self._effective()
        services = sorted(
            set(available_notify_services(self.hass)).union(
                *(self._current[key] for key in _RECIPIENT_KEYS), *(effective[key] for key in _RECIPIENT_KEYS)
            )
        )
        schema = probatio.Schema(
            {
                probatio.Required(CONF_RECIPIENTS): _service_selector(services),
                probatio.Optional(CONF_FALLBACK_RECIPIENTS): _service_selector(services),
                probatio.Required(CONF_EXPIRY_MINUTES): TextSelector(),
                probatio.Required(CONF_MISSED_ENABLED): BooleanSelector(),
                probatio.Required(CONF_MISSED_EXPIRY_MINUTES): TextSelector(),
                probatio.Required(CONF_GROUP): BooleanSelector(),
            }
        )
        return self.async_show_form(
            step_id=_STEP_GENERAL,
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
            description_placeholders=placeholders,
            last_step=False,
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

    def _reminders_suggested(self, defaults: DefaultTexts) -> dict[str, Any]:
        """Return the pre-fill of the timed events page, from the effective options.

        The start reminder box is ticked, with the stored text, when a rule at offset 0 is stored; otherwise it is
        unticked and its text is the default of the language.

        Args:
            defaults (DefaultTexts): The default texts of the language of Home Assistant.

        Returns:
            dict[str, Any]: The mode, the log flag, the start reminder box and its text, and the other reminders as the
            items of the form.

        """
        effective = self._effective()
        text = start_rule_text(effective[CONF_REMINDERS], ITEM_OFFSET)
        return {
            CONF_TIMED_MODE: effective[CONF_TIMED_MODE],
            CONF_TIMED_IGNORED_LOG: effective[CONF_TIMED_IGNORED_LOG],
            FORM_START_REMINDER: text is not None,
            FORM_START_TEXT: text if text is not None else defaults.reminder_start,
            CONF_REMINDERS: format_reminders(effective[CONF_REMINDERS]),
        }

    async def async_step_reminders(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit the timed events: notify or ignore, the log option and the reminders (a duration and a text each).

        Args:
            user_input (dict[str, Any] | None): The submitted values, or None to show the form.

        Returns:
            ConfigFlowResult: The form (with errors if any), or the menu once the values are valid.

        """
        defaults = await self._async_defaults()
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        suggested = self._reminders_suggested(defaults)
        if user_input is not None:
            all_day_mode = KindMode(self._effective()[CONF_ALL_DAY_MODE])
            found = validate_timed(user_input, self._missed_enabled(), all_day_mode)
            if not found:
                self._pending.update(self._timed_options(user_input))
                return await self.async_step_init()
            suggested.update(user_input)
            # An unticked box may be submitted as absent rather than False: the pre-fill must not tick it back.
            suggested[FORM_START_REMINDER] = bool(user_input.get(FORM_START_REMINDER, False))
            errors, placeholders = _form_errors(found)
        return self._reminders_form(suggested, errors, placeholders)

    def _reminders_form(
        self, suggested: Mapping[str, Any], errors: dict[str, str], placeholders: dict[str, str]
    ) -> ConfigFlowResult:
        """Show the timed events page.

        Args:
            suggested (Mapping[str, Any]): The values to pre-fill, in form shape.
            errors (dict[str, str]): The error code per field.
            placeholders (dict[str, str]): The placeholders of the errors shown; the markers are added.

        Returns:
            ConfigFlowResult: The form of the timed events page.

        """
        schema = probatio.Schema(
            {
                probatio.Required(CONF_TIMED_MODE): _mode_selector(CONF_TIMED_MODE),
                probatio.Optional(CONF_TIMED_IGNORED_LOG): BooleanSelector(),
                probatio.Optional(FORM_START_REMINDER): BooleanSelector(),
                probatio.Optional(FORM_START_TEXT): TextSelector(TextSelectorConfig(multiline=True)),
                probatio.Optional(CONF_REMINDERS): _reminders_selector(CONF_REMINDERS, ITEM_OFFSET),
            }
        )
        return self.async_show_form(
            step_id=_STEP_REMINDERS,
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
            description_placeholders={"markers": _markers_text(KNOWN_MARKERS), **placeholders},
            last_step=False,
        )

    def _timed_options(self, user_input: Mapping[str, Any]) -> dict[str, Any]:
        """Turn the validated timed events form into stored options.

        The start reminder box and its text are folded into the rules (the rule at offset 0), never stored under their
        own names. When timed events are ignored the page is not validated: its reminders are stored only if they parse
        as a whole, otherwise the effective rules are kept.

        Args:
            user_input (Mapping[str, Any]): The submitted values, already validated by ``validate_timed``.

        Returns:
            dict[str, Any]: The mode, the log flag and the rules as a list of dictionaries.

        """
        rules = self._effective()[CONF_REMINDERS]
        with contextlib.suppress(OptionsInvalid):  # only when timed events are ignored: the page was not validated
            rules = [{ITEM_OFFSET: rule.offset, ITEM_TEXT: rule.text} for rule in parse_timed_page(user_input)]
        return {
            CONF_TIMED_MODE: user_input[CONF_TIMED_MODE],
            CONF_TIMED_IGNORED_LOG: bool(user_input.get(CONF_TIMED_IGNORED_LOG, False)),
            CONF_REMINDERS: rules,
        }

    def _all_day_suggested(self, defaults: DefaultTexts) -> dict[str, Any]:
        """Return the pre-fill of the all-day events page, from the effective options.

        The same-day reminder box is ticked, with the stored text, when a rule at 0 days is stored; otherwise it is
        unticked and its text is the default of the language.

        Args:
            defaults (DefaultTexts): The default texts of the language of Home Assistant.

        Returns:
            dict[str, Any]: The mode, the log flag, the time, the same-day reminder box and its text, and the reminders
            of the days before as the items of the form.

        """
        effective = self._effective()
        text = start_rule_text(effective[CONF_ALL_DAY_REMINDERS], ITEM_DAYS)
        return {
            CONF_ALL_DAY_MODE: effective[CONF_ALL_DAY_MODE],
            CONF_ALL_DAY_IGNORED_LOG: effective[CONF_ALL_DAY_IGNORED_LOG],
            CONF_ALL_DAY_TIME: effective[CONF_ALL_DAY_TIME],
            FORM_SAME_DAY_REMINDER: text is not None,
            FORM_SAME_DAY_TEXT: text if text is not None else defaults.all_day_start,
            CONF_ALL_DAY_REMINDERS: format_all_day_reminders(effective[CONF_ALL_DAY_REMINDERS]),
        }

    async def async_step_all_day(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit the all-day events: notify or ignore, the log option, the time and the reminders (days and text each).

        Args:
            user_input (dict[str, Any] | None): The submitted values, or None to show the form.

        Returns:
            ConfigFlowResult: The form (with errors if any), or the menu once the values are valid.

        """
        defaults = await self._async_defaults()
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        suggested = self._all_day_suggested(defaults)
        if user_input is not None:
            timed_mode = KindMode(self._effective()[CONF_TIMED_MODE])
            found = validate_all_day(user_input, self._missed_enabled(), timed_mode)
            if not found:
                self._pending.update(self._all_day_options(user_input))
                return await self.async_step_init()
            suggested.update(user_input)
            # An unticked box may be submitted as absent rather than False: the pre-fill must not tick it back.
            suggested[FORM_SAME_DAY_REMINDER] = bool(user_input.get(FORM_SAME_DAY_REMINDER, False))
            errors, placeholders = _form_errors(found)
        return self._all_day_form(suggested, errors, placeholders)

    def _all_day_form(
        self, suggested: Mapping[str, Any], errors: dict[str, str], placeholders: dict[str, str]
    ) -> ConfigFlowResult:
        """Show the all-day events page.

        Args:
            suggested (Mapping[str, Any]): The values to pre-fill, in form shape.
            errors (dict[str, str]): The error code per field.
            placeholders (dict[str, str]): The placeholders of the errors shown; the markers are added.

        Returns:
            ConfigFlowResult: The form of the all-day events page.

        """
        schema = probatio.Schema(
            {
                probatio.Required(CONF_ALL_DAY_MODE): _mode_selector(CONF_ALL_DAY_MODE),
                probatio.Optional(CONF_ALL_DAY_IGNORED_LOG): BooleanSelector(),
                probatio.Required(CONF_ALL_DAY_TIME): TimeSelector(),
                probatio.Optional(FORM_SAME_DAY_REMINDER): BooleanSelector(),
                probatio.Optional(FORM_SAME_DAY_TEXT): TextSelector(TextSelectorConfig(multiline=True)),
                probatio.Optional(CONF_ALL_DAY_REMINDERS): _reminders_selector(CONF_ALL_DAY_REMINDERS, ITEM_DAYS),
            }
        )
        return self.async_show_form(
            step_id=_STEP_ALL_DAY,
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
            description_placeholders={"markers": _markers_text(KNOWN_MARKERS), **placeholders},
            last_step=False,
        )

    def _all_day_options(self, user_input: Mapping[str, Any]) -> dict[str, Any]:
        """Turn the validated all-day events form into stored options.

        The same-day reminder box and its text are folded into the rules (the rule at 0 days), never stored under their
        own names. When all-day events are ignored the page is not validated: its reminders are stored only if they
        parse as a whole, otherwise the effective rules are kept.

        Args:
            user_input (Mapping[str, Any]): The submitted values, already validated by ``validate_all_day``.

        Returns:
            dict[str, Any]: The mode, the log flag, the time as ``HH:MM:SS`` and the rules as a list of dictionaries.

        """
        rules = self._effective()[CONF_ALL_DAY_REMINDERS]
        with contextlib.suppress(OptionsInvalid):  # only when all-day events are ignored: the page was not validated
            rules = [{ITEM_DAYS: rule.days, ITEM_TEXT: rule.text} for rule in parse_all_day_page(user_input)]
        all_day_time = dt_util.parse_time(str(user_input[CONF_ALL_DAY_TIME]))
        return {
            CONF_ALL_DAY_MODE: user_input[CONF_ALL_DAY_MODE],
            CONF_ALL_DAY_IGNORED_LOG: bool(user_input.get(CONF_ALL_DAY_IGNORED_LOG, False)),
            CONF_ALL_DAY_TIME: all_day_time.strftime("%H:%M:%S") if all_day_time is not None else DEFAULT_ALL_DAY_TIME,
            CONF_ALL_DAY_REMINDERS: rules,
        }

    async def async_step_hide(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit the hidden events: the words to hide and the regular expression.

        Args:
            user_input (dict[str, Any] | None): The submitted values, or None to show the form.

        Returns:
            ConfigFlowResult: The form (with errors if any), or the menu once the values are valid.

        """
        await self._async_defaults()
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        effective = self._effective()
        pattern = effective[CONF_HIDDEN_PATTERN]
        suggested: dict[str, Any] = {
            CONF_HIDDEN_WORDS: hidden_words(effective[CONF_HIDDEN_WORDS]),
            CONF_HIDDEN_PATTERN: pattern if isinstance(pattern, str) else "",
        }
        if user_input is not None:
            found = validate_hide(user_input)
            if not found:
                self._pending.update(hide_options(user_input))
                return await self.async_step_init()
            suggested.update(user_input)
            errors, placeholders = _form_errors(found)
        return self._hide_form(suggested, errors, placeholders)

    def _hide_form(
        self, suggested: Mapping[str, Any], errors: dict[str, str], placeholders: dict[str, str]
    ) -> ConfigFlowResult:
        """Show the hidden events page.

        Args:
            suggested (Mapping[str, Any]): The values to pre-fill.
            errors (dict[str, str]): The error code per field.
            placeholders (dict[str, str]): The placeholders of the errors shown.

        Returns:
            ConfigFlowResult: The form of the hidden events page.

        """
        schema = probatio.Schema(
            {
                probatio.Optional(CONF_HIDDEN_WORDS): TextSelector(TextSelectorConfig(multiple=True)),
                probatio.Optional(CONF_HIDDEN_PATTERN): TextSelector(),
            }
        )
        return self.async_show_form(
            step_id=_STEP_HIDE,
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
            description_placeholders=placeholders,
            last_step=False,
        )

    async def async_step_replace(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit the word replacements of the titles shown in the messages.

        Args:
            user_input (dict[str, Any] | None): The submitted values, or None to show the form.

        Returns:
            ConfigFlowResult: The form (with errors if any), or the menu once the values are valid.

        """
        await self._async_defaults()
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        suggested: dict[str, Any] = {
            CONF_REPLACEMENTS: [
                {ITEM_SEARCH: replacement.search, ITEM_REPLACE: replacement.replace}
                for replacement in replacement_list(self._effective()[CONF_REPLACEMENTS])
            ]
        }
        if user_input is not None:
            found = validate_replacements(user_input)
            if not found:
                self._pending.update(replacement_options(user_input))
                return await self.async_step_init()
            suggested.update(user_input)
            errors, placeholders = _form_errors(found)
        return self._replace_form(suggested, errors, placeholders)

    def _replace_form(
        self, suggested: Mapping[str, Any], errors: dict[str, str], placeholders: dict[str, str]
    ) -> ConfigFlowResult:
        """Show the word replacements page.

        Args:
            suggested (Mapping[str, Any]): The values to pre-fill.
            errors (dict[str, str]): The error code per field.
            placeholders (dict[str, str]): The placeholders of the errors shown.

        Returns:
            ConfigFlowResult: The form of the word replacements page.

        """
        schema = probatio.Schema(
            {
                probatio.Optional(CONF_REPLACEMENTS): ObjectSelector(
                    ObjectSelectorConfig(
                        multiple=True,
                        fields={
                            ITEM_SEARCH: {"required": True, "selector": TextSelector()},
                            ITEM_REPLACE: {"required": False, "selector": TextSelector()},
                        },
                        label_field=ITEM_SEARCH,
                        description_field=ITEM_REPLACE,
                        translation_key=CONF_REPLACEMENTS,
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id=_STEP_REPLACE,
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
            description_placeholders=placeholders,
            last_step=False,
        )

    async def async_step_texts(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit the title and the three global texts.

        Args:
            user_input (dict[str, Any] | None): The submitted values, or None to show the form.

        Returns:
            ConfigFlowResult: The form (with errors if any), or the menu once the values are valid.

        """
        await self._async_defaults()
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        effective = self._effective()
        suggested: dict[str, Any] = {key: effective[key] for key in _TEXT_KEYS}
        if user_input is not None:
            found = validate_texts(user_input)
            if not found:
                self._pending.update({key: str(value).strip() for key, value in user_input.items()})
                return await self.async_step_init()
            suggested.update(user_input)
            errors, placeholders = _form_errors(found)
        return self._texts_form(suggested, errors, placeholders)

    def _texts_form(
        self, suggested: Mapping[str, Any], errors: dict[str, str], placeholders: dict[str, str]
    ) -> ConfigFlowResult:
        """Show the texts page.

        Args:
            suggested (Mapping[str, Any]): The values to pre-fill.
            errors (dict[str, str]): The error code per field.
            placeholders (dict[str, str]): The placeholders of the errors shown; the markers are added.

        Returns:
            ConfigFlowResult: The form of the texts page.

        """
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
            description_placeholders={
                "markers": _markers_text(KNOWN_MARKERS),
                "missed_by": "{missed_by}",
                **placeholders,
            },
            last_step=False,
        )

    async def async_step_save(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Save the options, or reopen the page that breaks a cross-page rule.

        What is left at the default text, or at the default rule list, is not stored (``strip_defaults``), so it keeps
        following the language of Home Assistant; stored keys the integration no longer knows are dropped. A menu
        cannot show errors, so an invalid combination (only possible when the entry was already invalid when the flow
        opened) reopens the page of the first error, with that error on its field.

        Args:
            user_input (dict[str, Any] | None): Unused: the step is reached from the menu, without input.

        Returns:
            ConfigFlowResult: The end of the flow with the options, or the page to fix.

        """
        defaults = await self._async_defaults()
        merged = self._known_effective(defaults)
        found = validate_combination(merged)
        if not found:
            return self.async_create_entry(data=strip_defaults(merged, defaults))
        page = next(page for page, fields in _PAGE_FIELDS.items() if found[0].field in fields)
        errors, placeholders = _form_errors([error for error in found if error.field in _PAGE_FIELDS[page]])
        if page == _STEP_REMINDERS:
            return self._reminders_form(self._reminders_suggested(defaults), errors, placeholders)
        return self._all_day_form(self._all_day_suggested(defaults), errors, placeholders)

    async def async_step_test(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose a reminder and send it at once, rendered with a fictitious event; or go back to the menu.

        The values of this flow are used, saved or not. Nothing is recorded: no queue, no ledger, no bus event, no
        change to the pending values; the coordinator is not needed.

        Args:
            user_input (dict[str, Any] | None): The submitted choice, or None to show the form.

        Returns:
            ConfigFlowResult: The form, the result menu after a send, or the main menu.

        """
        defaults = await self._async_defaults()
        labels = await self._async_labels()
        config = self._effective_config(defaults)
        choices = [*sample_choices(config, labels), (TEST_CHOICE_BACK, labels.back)]
        errors: dict[str, str] = {}
        if user_input is not None:
            value = str(user_input[FORM_TEST_REMINDER])
            if value == TEST_CHOICE_BACK:
                return await self.async_step_init()
            self._test_choice = value
            messages = sample_messages(
                value,
                config,
                dt_util.utcnow(),
                dt_util.get_default_time_zone(),
                calendar_name(self.hass, config.calendar_entity_id),
                self.hass.config.language,
                labels.event_name,
            )
            if messages:
                results = await async_send_each(self.hass, [(m.service, m.title, m.message) for m in messages])
                self._test_report = {"reminder": dict(choices)[value], "results": _results_text(results)}
                return await self.async_step_test_result()
            errors = {"base": "no_recipients"}
        offered = dict(choices)
        default = self._test_choice if self._test_choice in offered else choices[0][0]
        return self._test_form(choices, {FORM_TEST_REMINDER: default}, errors)

    def _test_form(
        self, choices: list[tuple[str, str]], suggested: Mapping[str, Any], errors: dict[str, str]
    ) -> ConfigFlowResult:
        """Show the test page.

        Args:
            choices (list[tuple[str, str]]): The ``(value, label)`` pairs of the dropdown, in order, "back" last.
            suggested (Mapping[str, Any]): The value to pre-fill.
            errors (dict[str, str]): The error code per field.

        Returns:
            ConfigFlowResult: The form of the test page.

        """
        schema = probatio.Schema(
            {
                probatio.Required(FORM_TEST_REMINDER): SelectSelector(
                    SelectSelectorConfig(
                        options=[{"value": value, "label": label} for value, label in choices],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id=_STEP_TEST,
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
            last_step=False,
        )

    async def async_step_test_result(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the result of the last test: test another reminder, or go back to the menu.

        Args:
            user_input (dict[str, Any] | None): Unused: Home Assistant never passes input to a menu step.

        Returns:
            ConfigFlowResult: The result menu, or the test page when no test was sent yet.

        """
        if self._test_report is None:
            return await self.async_step_test()
        return self.async_show_menu(
            step_id=_STEP_TEST_RESULT,
            menu_options=list(_TEST_RESULT_OPTIONS),
            description_placeholders=self._test_report,
        )
