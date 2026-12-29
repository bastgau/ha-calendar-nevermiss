# Calendar NeverMiss — Architecture

Status: **implemented**; this document describes the code as built (revision 5). Revision 5 (2026-12-06): aligned
with the implementation, decisions unchanged — unreadable store gives `ConfigEntryNotReady` (14, 19), recipient
name normalisation and slug check as coded (9, 13), existence check against `available_notify_services` (9, 13),
entry title from the calendar state name (13), read-window guard (7), coordinator fixes made after the reviews
(ticks skipped while a pass runs, save after each delivered message, planner errors treated as a failed read,
per-delivery error handling: 5.2, 6, 6.1, 19), options flow checking only newly added recipients (13), helpers that
were designed but not built (`as_utc`, `is_later_step`: 2, 4, 7); points not settled in 23.3.

Revision 18 (2026-12-13): owner decision on the recipients, row N1 of section 23.12. Context: the owner noticed that
the recipient list of the integration (legacy `notify.<service>` actions, bare names such as `mobile_app_pixel`,
`notify`, `persistent_notification`) is not the list of targets of the `notify.send_message` action in his
automations (notify **entities**, shown by their friendly name). Owner, verbatim: "Je veux uniquement le système le
plus récent." **Specification, not yet built.** Revision 17 is present in the code (`titles.py`, `config_flow.py`
`_STEP_HIDE`) [VERIFIED by reading, not run]. Recipients and fallback recipients become notify **entity ids**
(`notify.mobile_app_pixel_8`), chosen with an `EntitySelector` (domain `notify`, multiple); every send goes through
`notify.send_message` with `target: {entity_id: ...}`, after checking that the entity exists and is not
`unavailable` (an entity service silently skips a missing or unavailable target). Legacy notify services are neither
offered nor used: `available_notify_services`, `EXCLUDED_NOTIFY_SERVICES` and the union of offered names go.
`{missed_by}` shows the entity's friendly name (computed on the Home Assistant side at render time). No migration
(O6): an entry that still holds bare service names fails its sends with a clear error until its recipients are
picked again. Revises Q17 and P1 / 13.4. Spec: 13.7; notes in 8, 11.2, 13.4, 16, 17, 18, 21, 22; open points 23.12.
Examples elsewhere in this document that show bare names (`mobile_app_pixel`, `alice`) read as entity ids
(`notify.mobile_app_pixel`, `notify.alice`) from revision 18 on.

Revision 17 (2026-12-08): owner request to hide events and to replace words in their titles (`CLAUDE.md`, "Owner
decisions on hiding events and replacing words"; rows W1 and W2 of section 23.11). Owner, verbatim: "Mettons en place
deux fonctionnalités : 1. La possibilité de masquer des évènements. Par exemple : "poubelle" va ignorer tous les
évènements dont le nom est "sortir les poubelles". On donne la possibilité de masquer des mots (avec un add pour
plusieurs mots) ou un pattern (séparé). 2. On donne la possibilité de remplacer des mots. Par exemple : " -
anniversaire" est remplacé par "". Mon événement "Bastien - anniversaire" deviens "Bastien"." **Specification, not
yet built.** Revision 16 is built (`sample.py`, `config_flow.py` steps `test` / `test_result`,
`sender.async_send_each`, `calendar_reader.calendar_name`) [VERIFIED by reading the source, not run]. Two new options
pages in the menu, after `all_day` and before `texts`: `hide` ("Hide events" / "Masquer des événements": a list of
words, one input each with an add button, and one optional Python regular expression) and `replace` ("Replace words"
/ "Remplacer des mots": an `ObjectSelector` list of `{search, replace}` pairs). A hidden event is treated as absent
from the calendar read (no step, no notice, its queued items and notices dropped at the reload); replacements change
only the title shown in messages (`{event_name}`), never the event key, the stored copies, the entities, the bus
events or the logs. New pure module `titles.py`; new stored options `hidden_words`, `hidden_pattern`,
`replacements`. Spec: 13.6; also 1, 2, 3, 4, 6.1, 7, 8, 10, 13.2, 17, 18, 21, 22, 23.11.

Revision 16 (2026-12-07): owner request to test a reminder from the options (`CLAUDE.md`, "Owner decision on testing
reminders"; row T1 of section 23.10). Owner, verbatim: "Est-ce qu'il est possible de mettre un bouton pour tester une
notification et envoyer un test." / "Il faut un bouton par rappel et pour un envoie le jour j ou a l'heure" / (told
that a Home Assistant form cannot hold a button per item) "Créons une spécifique". **Specification, not yet built.**
Revision 15 is built (`config_flow.py`, `coordinator.py`, `models.py`, `strings.json` read: no `custom_value`, no
`catch_up`, `service_names`, `clear_queue(state, now)`) [VERIFIED by reading the source, not run]. The options menu
gets a page `test` ("Test a reminder" / "Tester un rappel") between `texts` and `save`: a dropdown of every reminder
of the notified kinds as currently set in the flow (saved or not), plus the missed notice when it is on, plus "Back
to the menu". Submitting renders the chosen reminder with a fictitious event placed so that its markers match that
reminder, sends it at once through the sender (recipients; the missed notice also to the fallback recipients),
stores nothing and fires no bus event, then shows a result **menu** (`test_result`) listing the result per service,
with the options "Test another reminder" and "Back to the menu". Works without the coordinator (entry not loaded).
Shared code: `sender.async_send_each` and `calendar_reader.calendar_name`, also used by the unchanged
`test_notification` action; a new pure module `sample.py`. Spec: 13.5; also 1, 2, 3, 4, 6, 11, 16, 18, 21, 22, 23.10.

Revision 15 (2026-12-06): owner decisions on recipients and catch-up (`CLAUDE.md`, "Owner decisions on recipients
and catch-up"; rows P1 and K1 of section 23.9). Owner, verbatim: "1 et 2 ... Je veux une liste de selection
uniquement, on choisit un notify puis add pour le suivant, etc, etc pas de champ libre. On reformule les descriptions
en fonction de cela. / oui on conserve que le lastest. / On nettoie le code en conséquence, on ne conserve pas de code
mort." **Specification, not yet built.** (P1) Recipients and fallback recipients are chosen from a selection list
only: `custom_value` is removed from the selector, which then refuses by itself any name that is not offered
[VERIFIED: installed `helpers/selector.py`, `SelectSelector.__call__`]; the checks that only served typed names
(`invalid_service`, `unknown_service`, the slug, the name normalisation) are removed, the stored names stay listed and
selectable, `no_recipients` and `fallback_overlap` stay. (K1) The `catch_up` option and the `all` mode are removed:
"latest reminder only" becomes the only behaviour, with no option. Spec: 13.4 (recipients), 10.2 and 10.6 (catch-up);
every affected section carries a "Revision 15" note: 1, 3, 4, 9, 10, 13, 13.2, 14, 18, 21, 22, 23.

Revision 14 (2026-12-06): owner request on the reminder pages, "Le 0 dans le rappel n'est pas très clair, pourrait-on
le remplacer par autre chose." Owner choice (decision card): "Case dédiée hors de la liste — Chaque page a une case
'Rappel au début' (ou 'le jour même') avec son texte. La liste ne garde que les autres rappels et 0 n'y est plus
accepté." (row Z1 of section 23.8). **Specification, not yet built.** Only the options **form** changes: each
reminder page gets a checkbox and a text for its start reminder (timed: `start_reminder` + `start_text`; all-day:
`same_day_reminder` + `same_day_text`), placed before the list; the list keeps only the other reminders and refuses
a duration of 0 (`start_in_list` / `same_day_in_list`). The stored rules are unchanged (the `0` entry is still a
rule of the stored list), so step ids `o0` / `d0`, planner, catch-up, `strip_defaults` and the missed-notice rule
are unchanged; the missed-notice requirement becomes "the box is ticked", with its errors on the box. Revision 13
(the menu) is built: `config_flow.py` and `validation.py` were read and match 13.2 and 9.3 [VERIFIED by reading the
source, not run]. Spec: 9.4 (pure functions), 13.3 (form), 18 (wording), 21 (tests), 22 (items 29-31), 23.8
(decision and open questions).

Revision 13 (2026-12-06): owner request on the options flow (`CLAUDE.md`, "Owner decisions on the options flow
menu", row M1 of section 23). **Specification, built since (see revision 14).** The options flow stops being four forms in a fixed
order and follows the pattern of the owner's reference integration (`bastgau/ha-custom-universal-media-player`,
`config_flow.py`, `async_step_config_menu`, read in a local clone): a main screen `init` that is a **menu**
(`async_show_menu`) with the options `general`, `reminders`, `all_day`, `texts`, `save`; each secondary page validates
its own fields, keeps its values in the flow (not in the entry) and returns to the menu; only `save` writes the
entry (same merge and `strip_defaults` as before). The config flow (`user`) and `OptionsFlowWithReload` are
unchanged; no reconfigure flow. The general page moves from step `init` to a new step `general`. The cross-page
rules (`missed_enabled` needs a `0` entry on each notified kind; both kinds ignored is refused) are checked on every
page against the values of the other pages and once more at `save`, which opens the offending page with its error
instead of saving. Facts [VERIFIED: installed `homeassistant/data_entry_flow.py` and `config_entries.py`, read, not
run] and the full spec: section 13.2; pure functions: 9.3; translations: 18; tests: 21; build items: 22; open
questions: 23.7.

Revision 12 (2026-12-06): the reminders list UI of revision 11 is **built**; sections 9, 9.1, 13, 18, 21, 22 and
23.6 now describe the code as read in `validation.py`, `config_flow.py`, `const.py` and `strings.json` /
`translations/*.json` [VERIFIED by reading the source, not run], with the real names: public `parse_reminders`,
`parse_all_day_reminders`, `format_reminders`, `format_all_day_reminders`; private `_RuleSyntax` (was
`_LineSyntax`) with the instances `_TIMED_SYNTAX` / `_ALL_DAY_SYNTAX`, `_submitted_pairs`, `_parse_pair`,
`_parse_items`; constants `ITEM_OFFSET` / `ITEM_DAYS` / `ITEM_TEXT` in `const.py`; `_reminders_selector(key,
duration_field)` in `config_flow.py`. Differences from the revision 11 spec: both sub-fields of the selector are
**required** text selectors (the text one multiline), an item that is not a mapping is skipped (not
`invalid_line`), `{line}` is always `duration | text` and appears only for an unreadable duration, an empty list
on an ignored page keeps the effective rules. The frontend rendering is still to be checked by the owner (23.6).

Revision 11 (2026-12-06): owner decisions on the reminders UI, third round after PR #1 (`CLAUDE.md`, rows U1 and U2
of section 23). **Specification, not yet read in the code**: the developer is changing `config_flow.py` and
`validation.py` while this is written, so nothing in this revision describes built code. The two multi-line text
fields `reminders` and `all_day_reminders` become an `ObjectSelector` list (`multiple`, `fields`, `label_field`,
`description_field`, `translation_key`), one object per reminder with a free-text duration and a text; the form
submits a list of dicts with the duration as text (`[{"offset": "-15min", "text": "..."}]`,
`[{"days": "1d", "text": "..."}]`), parsed item by item with the duration syntax of 9.1; stored options are
unchanged (integers). Validation, bounds, duplicates, error codes and the missed-start rule are unchanged; errors
stay on the list field, `invalid_line` keeps its `{line}` placeholder. The selector class and its server-side
validation are [VERIFIED: installed `homeassistant/helpers/selector.py`, lines 1802-1892, read, not run]; **how the
frontend renders the list in the owner's Home Assistant is not verified**, with a fallback plan (13.1). Sections 9,
9.1, 13, 13.1, 18, 21, 22 and 23 follow it.

Revision 10 (2026-12-06): the options-flow second round is **built**; sections 3, 4, 5.3, 6.1, 7, 9, 9.2, 10, 13,
18, 21, 22 and 23 now describe the code as read in `const.py`, `models.py`, `validation.py`, `planner.py`,
`catchup.py`, `coordinator.py`, `config_flow.py` and `strings.json` / `translations/*.json` [VERIFIED by reading the
source, not run], with the real names: enum `KindMode` (no `EventMode` / `EventKind`), form fields equal to the
stored keys (`expiry_minutes`, `missed_expiry_minutes`; no `FIELD_*` constants), bounds `EXPIRY_MINUTES_MIN` /
`EXPIRY_MINUTES_MAX`, no `OPTION_KEYS` constant (the saved keys are those of `default_options`), selector
translation keys `timed_mode` / `all_day_mode`, `planner.ignored_events(events, config, seen)` and
`coordinator._log_ignored`. Owner decisions recorded (rows O7 to O9 of section 23): switching a kind to `ignore`
also drops its queued missed notices; ignored events are logged when they enter the normal read window (not
widened); no migration. Open questions O-a, O-c, O-d, O-e closed; 23.5 keeps what is still open.

Revision 9 (2026-12-06): owner decisions on the options flow, second round after PR #1 (`CLAUDE.md`, rows O1 to O6
of section 23), first written as a specification before the code (revision 10 aligned it with the code). Expiry durations are typed as text (`30min`, `2h`,
`1d`, a bare number refused, `invalid_duration`), stored as integer minutes `expiry_minutes` /
`missed_expiry_minutes` (defaults 30 and 1440, bounds 6 min to 7 d). The options flow has four steps: general,
timed reminders, all-day reminders, texts. Each reminder page has an ignore option (`timed_mode`, `all_day_mode`)
and a "log ignored events" option; both kinds ignored is refused (`nothing_to_notify`). Owner rule: no migration of
any kind before a first release. Sections 3, 4, 5.1, 5.3, 6.1, 7, 9, 10, 13, 18, 21, 22 and 23 follow it.

Revision 8 (2026-12-06): owner decision on the bounds of reminders (`CLAUDE.md`, row B1 of section 23): timed offsets
`-7d` to `7d` (`OFFSET_MIN` −10080, was −40320), all-day reminders `0` to `7` days (`DAYS_MAX` 7, was 60). Sections 3,
7 (lookahead bound), 9.1 (bounds and examples), 18 and 21 (`test_validation.py`) follow it; the 7-day outage
look-back cap is unchanged.

Revision 7 (2026-12-06): section 9.1 aligned with the duration syntax as built in `validation.py` (read, not run:
`parse_duration_minutes`, `parse_days`, `format_duration_minutes`, `format_days`, `_DURATION_PATTERNS`,
`_DAYS_PATTERNS`, `_LineSyntax`) and with the owner's follow-up answers: two-digit minutes after `h` (`4h05`) and `j`
accepted as a synonym of `d` (display always `d`). Both answers are **specification** for the code (the developer
is changing `validation.py` while this is written). Sections 9, 13, 18, 21 (`test_validation.py`) and 23 (rows S1,
S1b, S1d; 23.4 reduced) follow it.

Revision 6 (2026-12-06): duration syntax of reminder lines (owner decision after PR #1, `CLAUDE.md`), first written
as a specification before the code.

Earlier revisions. Revision 2 (2026-12-05): owner answers to the review recorded in section 23 (separate lifetime of the missed notice, default texts in the HA language, `{missed_by}` marker). Revision 3 (2026-12-05): review of the
pure modules — outage read window (7), UTC normalisation (2, 4), `DISMISSED` versus `CANCELLED` (3, 10.1, 16), notices
skipped behind a later step (10.2), `missed_enabled` off drops notices (5.3), notices for ended events (10.4), recipient
name normalisation and `invalid_service` (9, 13, 18); owner decisions F3, F7, F8 (23). Revision 4 (2026-12-06): stored
data written by a newer version — `ConfigEntryError` plus a fixable Repairs issue whose fix flow purges the file
(fact 0.1.7, sections 2, 3, 5.3, 14.1, 18, 19, 21, 22 item 13, 23). Source of requirements: `docs/plan.md`
(owner, French) and the fixed decisions in `CLAUDE.md`, which win where they differ from the plan. Domain:
`calendar_nevermiss`. Pinned Home Assistant: `homeassistant==2026.11.2` (`pyproject.toml`), minimum `2026.11.0`
(`hacs.json`, `.copier-answers.yml`).

## 0. Verified versus deduced

Every claim about Home Assistant is tagged **[VERIFIED: source]** or **[DEDUCED]**. Sources were read on 2026-12-05.
`developers.home-assistant.io` cannot be reached from this session; its pages were read from their source repository
on GitHub instead (same text). Core sources were read at the pinned tag:

| Short name   | URL                                                                                                                                         |
| ------------ | ------------------------------------------------------------------------------------------------------------------------------------------- |
| `cal/svc`    | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/components/calendar/services.py                               |
| `cal/const`  | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/components/calendar/const.py                                  |
| `cal/helper` | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/components/calendar/helper.py                                 |
| `cal/entity` | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/components/calendar/entity.py                                 |
| `dev/cal`    | https://raw.githubusercontent.com/home-assistant/developers.home-assistant/master/docs/core/entity/calendar.md                              |
| `h/service`  | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/helpers/service.py                                            |
| `core`       | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/core.py                                                       |
| `h/storage`  | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/helpers/storage.py                                            |
| `h/event`    | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/helpers/event.py                                              |
| `h/coord`    | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/helpers/update_coordinator.py                                 |
| `h/selector` | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/helpers/selector.py                                           |
| `h/cv`       | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/helpers/config_validation.py                                  |
| `ce`         | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/config_entries.py                                             |
| `notify/c`   | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/components/notify/const.py                                    |
| `notify/l`   | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/components/notify/legacy.py                                   |
| `mobile/n`   | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/components/mobile_app/notify.py                               |
| `qs/action`  | https://raw.githubusercontent.com/home-assistant/developers.home-assistant/master/docs/core/integration-quality-scale/rules/action-setup.md |
| `ha/pyproj`  | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/pyproject.toml                                                              |
| `h/transl`   | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/helpers/translation.py                                        |
| `hf/transl`  | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/script/hassfest/translations.py                                             |
| `core_cfg`   | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/homeassistant/core_config.py                                                |
| `py/dt`      | https://raw.githubusercontent.com/python/cpython/3.13/Doc/library/datetime.rst (source of docs.python.org `datetime`)                       |
| `hf/deps`    | https://raw.githubusercontent.com/home-assistant/core/2026.11.2/script/hassfest/dependencies.py                                             |

Revision 4 sources were read in the **installed** packages (`.venv/lib/python3.14/site-packages/`, `homeassistant`
and `pytest-homeassistant` 2026.11.2, the pinned versions), on 2026-12-06:

| Short name  | File (under `site-packages/`)                                                        |
| ----------- | ------------------------------------------------------------------------------------ |
| `v/ir`      | `homeassistant/helpers/issue_registry.py`                                            |
| `v/rep`     | `homeassistant/components/repairs/__init__.py`                                       |
| `v/rep-ih`  | `homeassistant/components/repairs/issue_handler.py`                                  |
| `v/rep-m`   | `homeassistant/components/repairs/models.py`                                         |
| `v/ip`      | `homeassistant/helpers/integration_platform.py` (`LazyIntegrationPlatforms`)         |
| `v/ce`      | `homeassistant/config_entries.py`                                                    |
| `v/storage` | `homeassistant/helpers/storage.py`                                                   |
| `v/front`   | `homeassistant/components/frontend/manifest.json`                                    |
| `v/pt-rep`  | `pytest_homeassistant/components/repairs/__init__.py`                                |
| `v/pt-com`  | `pytest_homeassistant/common.py` (`mock_storage`), `pytest_homeassistant/plugins.py` |

### 0.1 Facts that change the plan

1. **`calendar.get_events` does not return `uid` nor `recurrence_id`.** The handler serialises each event with
   `dataclasses.asdict(event, dict_factory=list_events_dict_factory)` [VERIFIED: `cal/svc`], and that factory keeps only
   the fields in `LIST_EVENT_FIELDS = {"start", "end", "summary", "description", "location", "status"}` whose value is
   not `None` [VERIFIED: `cal/helper`, `cal/const`]. Consequence: the plan's `uid` key branch can never be used through
   the action; the event key is always the fingerprint (section 4.3) and a **title change re-keys the event** (accepted
   by the owner, decision Q1; only the official action is used).
2. **Voluptuous is gone: Home Assistant 2026.11 uses `probatio`.** `homeassistant/pyproject.toml` depends on
   `probatio==0.13.0` and has no `voluptuous` [VERIFIED: `ha/pyproj`]; `config_validation.py` does `import probatio`
   [VERIFIED: `h/cv`]; the notify schema is written `probatio.Schema({probatio.Required(ATTR_MESSAGE): cv.string, ...})`
   [VERIFIED: `notify/c`]; `cv.positive_int = probatio.All(probatio.Coerce(int), probatio.NonNegative())` [VERIFIED:
   `h/cv`]. All schemas in this integration import `probatio` (as `import probatio`), never `voluptuous`. Range
   checks are done in our own pure validation code (section 9), so we depend only on `Schema`, `Required`,
   `Optional`, `All`, `Coerce` and the `cv.*` helpers seen above.
3. **The legacy `notify.mobile_app_*` service often logs failures instead of raising.** With a cloud push URL, a
   non-2xx answer, HTTP 429, a timeout or a connection error are only logged by `MobileAppNotificationService`; only
   "no push route at all" raises `HomeAssistantError` [VERIFIED: `mobile/n`]. So a phone that cannot be reached is
   usually seen as a **successful** send by this integration. This bounds what retry can achieve and is why
   `fallback_recipients` exist. The generic legacy handler itself does not catch exceptions
   [VERIFIED: `notify/l`].
4. **`DataUpdateCoordinator` only schedules its own refresh while it has listeners** (refresh scheduled from
   `async_add_listener`, unscheduled when the last listener goes) [VERIFIED: `h/coord`]. If the user disabled all our
   entities, a coordinator-driven loop would stop. The one-minute loop therefore runs on its own timer (section 6),
   and the coordinator has `update_interval=None`.
5. **Translation files can carry the default notification texts, under the `common` key, with hassfest limits.**
   `async_get_translations(hass, language, category, integrations=None, config_flow=None) -> dict[str, str]` returns
   flat keys `component.<domain>.<category>.<key>`; the category is a free-form string; English is always loaded first
   and the requested language is overlaid on it, so a missing key or an unsupported language falls back to English
   [VERIFIED: `h/transl`]. hassfest's `strings.json` schema has an optional top-level `common: {slug: value}` and
   applies the same schema to custom integrations (it also validates `translations/en.json`) [VERIFIED: `hf/transl`].
   Every translation value is checked by `validate_translation_value`: no HTML, **no placeholder in single quotes**
   (regex `'{\w+}'`), placeholder names must be identifiers, no `[%...%]` reference, no leading/trailing whitespace,
   no URL [VERIFIED: `hf/transl`]. Consequence: the old default `L'événement '{event_name}' commence.` would fail
   hassfest; the defaults use `« {event_name} »` (fr) and `"{event_name}"` (en) instead (section 18.1).
   `hass.config.language` is a `str`, default `"en"` [VERIFIED: `core_cfg`].
6. **`NumberSelector` returns a `float`, accepts `step="any"`, checks only `min`/`max` (inclusive) and does not round
   to the step** [VERIFIED: `h/selector`]. Since revision 9 no option uses it: the expiry fields are text
   (section 13), so their bounds and rounding are entirely ours (section 9).
7. **A config entry in error can still offer a fix through Repairs** (revision 4, section 14.1).
   - `Store.async_load` raises `UnsupportedStorageVersionError(key, found_version, max_readable_version)` when the
     file's major `version` is above `max_readable_version` (default: the store's own `version`) [VERIFIED: `v/storage`].
     Our setup turns it into `ConfigEntryError`; the entry ends in `SETUP_ERROR`, has no entities and is not retried
     [VERIFIED: `v/ce`, `ConfigEntry.async_setup`]. The component itself stays loaded, because `async_setup` returned
     True before any entry was set up [DEDUCED from the setup order].
   - `ir.async_create_issue(hass, domain, issue_id, *, breaks_in_ha_version=None, config_entry_id=None, data=None,
is_fixable, is_persistent=False, issue_domain=None, learn_more_url=None, severity, translation_key,
translation_placeholders=None) -> None` is a `@callback`; `data` is `dict[str, str | int | float | None] | None`;
     creating an existing issue replaces it, and an event fires only if something changed; `config_entry_id` must be
     a known entry, or it raises `HomeAssistantError` [VERIFIED: `v/ir`]. `ir.async_delete_issue(hass, domain,
issue_id)` is a `@callback`; deleting an issue that does not exist is not an error [VERIFIED: `v/ir`].
   - **Issues linked by `config_entry_id` are deleted when the entry is removed**:
     `ConfigEntries.async_remove` runs `_async_remove` (which calls the integration's `async_remove_entry`) and then
     `_async_clean_up`, which calls `ir.async_get(hass).async_clear_config_entry(entry_id)`. Such issues are also
     hidden while the entry is disabled [VERIFIED: `v/ce`, `v/ir`].
   - A non-persistent issue (`is_persistent=False`) is saved with only its id, domain, entry id, creation time and
     dismissed version. It does not keep `data`, `is_fixable`, `severity`, the translation key or the placeholders
     across a restart [VERIFIED: `IssueEntry.to_json`, `v/ir`]. We do not need them to: setup runs again at every
     start and creates the issue again.
   - Repairs platform: a module `<domain>/repairs.py` with `async def async_create_fix_flow(hass, issue_id, data) ->
RepairsFlow` (`RepairsProtocol`) [VERIFIED: `v/rep-m`]. It is loaded lazily by `LazyIntegrationPlatforms`, and
     only for an integration listed in `hass.config.top_level_components` [VERIFIED: `v/ip`]. `RepairsFlowManager.async_create_flow` refuses an issue that is
     missing or not fixable (`UnknownStep`), calls `async_create_fix_flow(hass, issue_id, issue.data)`, then sets
     `flow.data = issue.data`. With no repairs platform it uses `ConfirmRepairFlow` [VERIFIED: `v/rep-ih`].
     `async_finish_flow` **deletes the issue when the flow ends with anything but an abort** [VERIFIED: `v/rep-ih`].
   - `ConfirmRepairFlow(RepairsFlow)`: `async_step_init` → `async_step_confirm`; without input it shows the form
     `step_id="confirm"` with an empty schema and `description_placeholders` = the issue's
     `translation_placeholders`; with input it returns `self.async_create_entry(data={})` [VERIFIED: `v/rep-ih`].
     `RepairsFlow.issue_id` reads `context["issue_id"]`; `async_abort(reason=..., description_placeholders=...)` is
     available [VERIFIED: `v/rep-m`]. `ConfirmRepairFlow`, `RepairsFlow` and `repairs_flow_manager(hass)` are exported by
     `homeassistant.components.repairs` [VERIFIED: `v/rep`].
   - Reload of an entry in `SETUP_ERROR`: `async_schedule_reload(entry_id)` runs `async_reload` in a task (the
     documented choice when an integration reloads itself). Unloading an entry that is recoverable but not loaded
     only sets `NOT_LOADED` and does not call our `async_unload_entry`; then setup runs again
     [VERIFIED: `v/ce`, `ConfigEntry.async_unload`, `ConfigEntries.async_reload`].
   - `Store.async_remove()` cancels pending writes, invalidates the storage cache and deletes the file. A missing
     file is not an error (`FileNotFoundError` suppressed). It does not read the file, so it works on a file of any
     version [VERIFIED: `v/storage`].
   - hassfest translation schema for `issues.<key>`: `title` is required; `description` and `fix_flow` are
     `Exclusive(..., "fixable")`, and at least one of them is required. `fix_flow` follows the data-entry schema:
     `step` is required, `abort` and `error` are optional [VERIFIED: `hf/transl`]. hassfest's dependency check lets a
     file named `repairs.py` import `homeassistant.components.repairs` without `repairs` in the manifest
     `dependencies` (rule: the file name equals the referenced domain) [VERIFIED: `hf/deps`]. `frontend` depends on
     `repairs` [VERIFIED: `v/front`], so the Repairs panel exists whenever the UI does.

## 1. Goal and scope

**In.** One config entry = one "notifier": one `calendar.*` entity, a list of `notify.*` services (recipients),
optional fallback recipients, reminder rules for timed and all-day events. Every minute: read the calendar, plan the
reminder steps, retry undelivered ones per recipient until they expire, catch up after an outage (only the latest due
reminder of an event is sent; no option since revision 15, K1), and send a "missed" notice when the **start** step of an event expired undelivered. State persists across
restarts. Entities, four actions, three bus events, diagnostics, `en` and `fr` translations. HACS distribution.
Since revision 16, the options flow can send one chosen reminder at once, rendered with a fictitious event, to check
its text and its recipients (13.5). Since revision 17, events can be hidden by words or by a regular expression on
their title, and words of the title can be replaced in the messages (13.6).

**Out (and why).**

- Creating or editing calendar events (plan: out of scope).
- A Lovelace card (`has_card: false`).
- Entity-based `notify.send_message` targets and `person` entities as recipients: the owner fixed "recipients are
  `notify.*` services" (`CLAUDE.md`); since revision 15 (P1) they are chosen from a selection list of the existing
  services, never typed.
- A catch-up option (revision 15, K1): the owner kept only "latest reminder only"; the former `all` mode ("every due
  reminder") is removed with its option, as rarely useful.
- Jinja templates: fixed decision, simple `{marker}` substitution only.
- A bundled client package: there is no external service; the "boundary" is Home Assistant's own action bus, isolated
  in `calendar_reader.py` and `sender.py`.
- Repairs issues other than the one for stored data written by a newer version (14.1, owner decision from the
  coordinator review). Also out: reconfigure flow, device triggers and the quality-scale file. The requirements do
  not need them, and they can come later without changing the core design.

## 2. Module map and dependency direction

```
custom_components/calendar_nevermiss/
  __init__.py         HA   setup/unload/remove entry, registers actions in async_setup
  manifest.json
  const.py            pure constants, defaults, enums
  models.py           pure dataclasses, (de)serialisation, response parsing, event key
  templates.py        pure marker validation, rendering, humanised durations, date formatting
  validation.py       pure parsing and validation of options (reminder lines, texts, numbers)
  planner.py          pure read window, steps, status, text choice
  sample.py           pure (revision 16) choices and fictitious event of the "Test a reminder" page, its messages
  titles.py           pure (revision 17) hidden events (words, pattern) and word replacements in event titles
  catchup.py          pure state machine: reconcile, expiry, catch-up, notices, deliveries, results
  store.py            HA   Store wrapper (schema v1)
  i18n.py             HA   loads the default texts of hass.config.language from the translation files
  calendar_reader.py  HA   calls calendar.get_events, maps errors
  sender.py           HA   calls notify.<service>, timeout, maps errors
  coordinator.py      HA   the pass orchestration, timer, lock, snapshot for entities, action handlers
  config_flow.py      HA   config flow + options flow
  entity.py           HA   base entity (device info, has_entity_name)
  sensor.py           HA
  binary_sensor.py    HA
  services.py         HA   action schemas and handlers (registered from async_setup)
  services.yaml
  diagnostics.py      HA
  repairs.py          HA   fix flow of the "stored data from a newer version" issue: purge the file, reload (14.1)
  strings.json, translations/en.json, translations/fr.json
```

Rules:

- `const`, `models`, `templates`, `validation`, `planner`, `catchup`, `sample`, `titles` import nothing from `homeassistant` (and not
  `probatio`). They get the time zone (`zoneinfo.ZoneInfo`/`tzinfo`), the language (`str`) and `now` (aware
  `datetime`) as arguments. Deviation from the plan, which put `templates.py` on the HA side: it needs nothing from HA,
  so it is pure and tested without an instance.
- **UTC at the entry of every pure function.** Every public function of `planner` and `templates` that takes a
  `datetime` (`now`, `last_scan_at`, `start`, `end`, ...) first does `value = value.astimezone(UTC)`. As built, this is
  written inline in each function; the designed helper `models.as_utc` (raising `ValueError` on a naive value) was not
  built, so a naive value is **not** rejected (`astimezone` would read it as the system's local time). No naive value
  reaches these functions: the parsers attach the HA time zone to a naive event time and read stored naive instants
  as UTC (`models`), and the coordinator passes `dt_util.utcnow()`. `catchup` does no conversion of its own: it only
  compares instants and adds durations to `now` (UTC from the coordinator) or to `expire_at` (UTC from the planner).
  Reason: Python
  adds a `timedelta` to an aware datetime in wall-clock time, keeping its `tzinfo` ("no time zone adjustments are
  done even if the input is an aware object"), and subtracts two datetimes sharing a `tzinfo` ignoring it; only
  mixed-`tzinfo` subtraction and comparison convert to UTC [VERIFIED: `py/dt`]. So `local_midnight - expiry` across a
  DST change would be off by one hour unless done in UTC. Local time (`tz`) is used only to find a local date or a
  local wall-clock instant (all-day midnights, `all_day_time`, `format_when`, `days_until`), and the result is
  converted to UTC **before** any `timedelta` arithmetic. Event copies keep their parsed `tzinfo` (they are values
  from the source), but every computation on them converts to UTC first.
- `coordinator` calls `calendar_reader`, `sender`, `store`, `planner`, `catchup`, `templates`; none of them call the
  coordinator. `i18n` is called by `__init__.py` (setup) and `config_flow.py` (form pre-fill), never by pure code;
  pure code receives the resulting `DefaultTexts` as an argument. As built, `catchup` imports `planner` (only
  `is_start_step`), `models` and `const`; `planner` imports `models` and `const`; `templates` imports `const` only
  (it has its own private status helper rather than importing `planner.event_status`); `validation` imports
  `models`, `templates` and `const`. `catchup` is imported by `coordinator`, and also by `sender` (for the
  `SendResult` dataclass it returns) and `__init__.py` (for `apply_config`).
- Revision 16: `sample` imports `models`, `const`, `planner` (`choose_text`, `event_status`), `templates` and
  `validation` (`format_duration_minutes`, `format_days`); only `config_flow` imports it. `config_flow` also calls
  `sender.async_send_each` and `calendar_reader.calendar_name` directly, never the coordinator: the test page works
  when the entry is not loaded (13.5).
- Revision 17 (13.6): `titles` imports `const` only (stdlib `re`, `unicodedata`); `models` imports `titles`
  (`NotifierConfig.titles`), `validation` imports `titles` (word cleaning, pattern compilation). `planner`,
  `catchup`, `templates` and `sample` use it only through `config.titles` (a `TitleRules` object), so they need no
  new import except `templates` (the type of the `titles` argument of `build_context`, under `TYPE_CHECKING`).
- Platforms, `services.py` and `diagnostics.py` only talk to the coordinator (via `entry.runtime_data`).
- `repairs.py` imports `const` and `store` only, never the coordinator. An entry in error has no runtime data.
  `__init__.py` does not import `repairs.py`: it uses `homeassistant.helpers.issue_registry` and the ids in `const`.

## 3. `const.py`

```python
DOMAIN: Final = "calendar_nevermiss"
PLATFORMS: Final = ("sensor", "binary_sensor")   # as Platform enum in __init__.py

# config entry data
CONF_CALENDAR_ENTITY: Final = "calendar_entity"
# config entry options
CONF_RECIPIENTS = "recipients"; CONF_FALLBACK_RECIPIENTS = "fallback_recipients"
CONF_TIMED_MODE = "timed_mode"; CONF_TIMED_IGNORED_LOG = "timed_ignored_log"; CONF_REMINDERS = "reminders"
CONF_ALL_DAY_MODE = "all_day_mode"; CONF_ALL_DAY_IGNORED_LOG = "all_day_ignored_log"
CONF_ALL_DAY_TIME = "all_day_time"; CONF_ALL_DAY_REMINDERS = "all_day_reminders"
CONF_EXPIRY_MINUTES = "expiry_minutes"; CONF_MISSED_EXPIRY_MINUTES = "missed_expiry_minutes"
    # stored as int minutes; the options form edits them as a text duration under the same keys (no FIELD_* names)
CONF_MISSED_ENABLED = "missed_enabled"; CONF_GROUP = "group"
    # revision 15 (K1): CONF_CATCH_UP removed, with the CatchUp enum and DEFAULT_CATCH_UP
CONF_TITLE_TEXT = "title_text"; CONF_ONGOING_TEXT = "ongoing_text"; CONF_PAST_TEXT = "past_text"
CONF_MISSED_TEXT = "missed_text"
# revision 17 (13.6): hide and replace pages; form field names equal the stored keys
CONF_HIDDEN_WORDS = "hidden_words"; CONF_HIDDEN_PATTERN = "hidden_pattern"; CONF_REPLACEMENTS = "replacements"
ITEM_SEARCH = "search"; ITEM_REPLACE = "replace"      # keys of one replacement, stored and in the form
FILTER_TEXT_MAX_LEN = 200     # one hidden word, the pattern, one search, one replace (one cap: one {max} per page)
# no OPTION_KEYS constant: the stored option keys are the keys of models.default_options (section 4)

class KindMode(StrEnum): IGNORE = "ignore"; NOTIFY = "notify"   # one enum for timed_mode and all_day_mode
class EventStatus(StrEnum): FUTURE = "future"; ONGOING = "ongoing"; PAST = "past"
class Outcome(StrEnum):
    SENT = "sent"; SUPERSEDED = "superseded"; EXPIRED = "expired"
    CANCELLED = "cancelled"   # event vanished from a successful read, or rule removed: does NOT block re-queueing (10.1)
    DISMISSED = "dismissed"   # cleared on purpose by clear_queue: blocks re-queueing (16, decision F3)

DEFAULT_EXPIRY_MINUTES = 30                   # shown as "30min" (CLAUDE.md, O1/O2)
DEFAULT_MISSED_EXPIRY_MINUTES = 1440          # shown as "1d" (CLAUDE.md, decision Q6, O2)
DEFAULT_ALL_DAY_TIME = "08:00:00"
DEFAULT_TIMED_MODE = KindMode.NOTIFY
DEFAULT_ALL_DAY_MODE = KindMode.NOTIFY
DEFAULT_TIMED_IGNORED_LOG = False
DEFAULT_ALL_DAY_IGNORED_LOG = False
DEFAULT_GROUP = False
DEFAULT_MISSED_ENABLED = True
DEFAULT_REMINDER_OFFSETS = (-15, 0)           # texts come from DefaultTexts (section 4.4)
DEFAULT_ALL_DAY_DAYS = (1, 0)
DEFAULT_TITLE_TEXT = "{calendar_name}"        # language-neutral, so a constant

# translation keys of the default texts, under "common" in strings.json (section 18.1)
TK_REMINDER_BEFORE = "default_reminder_before"; TK_REMINDER_START = "default_reminder_start"
TK_ALL_DAY_BEFORE = "default_all_day_before"; TK_ALL_DAY_START = "default_all_day_start"
TK_ONGOING = "default_ongoing"; TK_PAST = "default_past"; TK_MISSED = "default_missed"
TK_TEST_TITLE = "test_notification_title"; TK_TEST_MESSAGE = "test_notification_message"
DEFAULT_TEXT_KEYS: Final = (TK_REMINDER_BEFORE, TK_REMINDER_START, TK_ALL_DAY_BEFORE, TK_ALL_DAY_START,
                            TK_ONGOING, TK_PAST, TK_MISSED, TK_TEST_TITLE, TK_TEST_MESSAGE)
MISSING_TEXT_FALLBACK = "{event_name}"        # used only if a key is absent even in English (packaging bug)

# revision 16 (13.5): words of the "Test a reminder" page, under "common" in strings.json; NOT default texts, so NOT
# in DEFAULT_TEXT_KEYS (three of them hold the {duration} placeholder, which validate_template would refuse)
TK_TEST_EVENT_NAME = "test_event_name"
TK_TEST_LABEL_TIMED_BEFORE = "test_label_timed_before"; TK_TEST_LABEL_TIMED_START = "test_label_timed_start"
TK_TEST_LABEL_TIMED_AFTER = "test_label_timed_after"; TK_TEST_LABEL_ALL_DAY_BEFORE = "test_label_all_day_before"
TK_TEST_LABEL_ALL_DAY_SAME_DAY = "test_label_all_day_same_day"; TK_TEST_LABEL_MISSED = "test_label_missed"
TK_TEST_LABEL_BACK = "test_label_back"
TEST_LABEL_KEYS: Final = (TK_TEST_EVENT_NAME, TK_TEST_LABEL_TIMED_BEFORE, TK_TEST_LABEL_TIMED_START,
                          TK_TEST_LABEL_TIMED_AFTER, TK_TEST_LABEL_ALL_DAY_BEFORE, TK_TEST_LABEL_ALL_DAY_SAME_DAY,
                          TK_TEST_LABEL_MISSED, TK_TEST_LABEL_BACK)
DURATION_PLACEHOLDER: Final = "{duration}"   # replaced by str.replace in the *_before and *_after labels
FORM_TEST_REMINDER: Final = "reminder"       # form-only field of the test page, never stored
TEST_CHOICE_MISSED: Final = "missed"         # dropdown values besides the step ids (o-15, o0, d1, d0, ...)
TEST_CHOICE_BACK: Final = "back"

# limits
OFFSET_MIN, OFFSET_MAX = -10080, 10080        # minutes: 7 days before, 7 days after (offsets stay in minutes; 23, B1)
DAYS_MIN, DAYS_MAX = 0, 7                      # days before the first day: 0 .. 7 (23, B1)
EXPIRY_MINUTES_MIN, EXPIRY_MINUTES_MAX = 6, 10080   # minutes, inclusive: 6min .. 7d; same bounds for both expiries
OUTAGE_LOOKBACK_CAP = timedelta(days=7)       # read-window cap, not an expiry (CLAUDE.md)
LEDGER_RETENTION = OUTAGE_LOOKBACK_CAP + timedelta(days=1)
READ_TIMEOUT_S = 30; SEND_TIMEOUT_S = 20
SAVE_DELAY_S = 5
TEXT_MAX_LEN = 1000           # per stored text option
EVENT_FIELD_MAX_LEN = 500     # summary/description/location kept in snapshots
MESSAGE_MAX_LEN = 4000; TITLE_MAX_LEN = 250   # decision Q11
STATE_MAX_LEN = 255
ATTR_ITEMS_MAX = 20

EVENT_SENT = f"{DOMAIN}_sent"; EVENT_FAILED = f"{DOMAIN}_failed"; EVENT_EXPIRED = f"{DOMAIN}_expired"
SERVICE_RUN_NOW = "run_now"; SERVICE_RESEND = "resend"; SERVICE_CLEAR_QUEUE = "clear_queue"
SERVICE_TEST_NOTIFICATION = "test_notification"
EXCLUDED_NOTIFY_SERVICES = frozenset({"send_message"})   # entity-targeted, needs entity_id; never offered in the list

# Repairs (section 14.1); pure, so __init__.py and repairs.py share them without importing each other
ISSUE_UNSUPPORTED_STORAGE: Final = "unsupported_storage_version"   # issue translation key and issue id prefix
ISSUE_DATA_ENTRY_ID: Final = "entry_id"                            # key in the issue's data
def unsupported_storage_issue_id(entry_id: str) -> str: ...        # f"{ISSUE_UNSUPPORTED_STORAGE}_{entry_id}"
```

`notify` service names `notify`, `send_message`, `persistent_notification` exist in `notify/const.py`
[VERIFIED: `notify/c`]. `send_message` is excluded because it targets notify entities, not a named service [DEDUCED from
the constant name and the owner's "services typed by name" rule]. `persistent_notification` is kept: it is a handy
recipient for testing.

**Expiry durations (revisions 9 and 10).** The user types the two expiry durations as text in the options flow
(`30min`, `2h`, `1h30`, `1d`, `1j`; section 9.2); the flow parses them and stores integer minutes under
`expiry_minutes` and `missed_expiry_minutes`. The form fields carry the **same names** as the stored keys (the
text is shown under `expiry_minutes`, the integer is stored under `expiry_minutes`), so there are no separate
form-field constants and the translation keys are `options.step.init.data.expiry_minutes` /
`missed_expiry_minutes`. Integers keep every `expire_at` on a whole minute, in line with the one-minute tick.
Everything downstream uses `NotifierConfig.expiry` / `NotifierConfig.missed_expiry` (`timedelta(minutes=...)`). The
bounds are owner-fixed (O1): 6 minutes (below that a one-minute retry loop has almost no room) to 7 days (equal to
the look-back cap).

## 4. Data models (`models.py`, pure)

All datetimes in memory are timezone-aware. In the Store they are ISO 8601 strings in UTC (`dt.isoformat()` of
`astimezone(UTC)`); dates are `YYYY-MM-DD`. Instants computed by pure code (`notify_at`, `expire_at`, `created_at`,
ledger `at` / `purge_after`, `last_scan_at`) are always UTC (section 2, "UTC at the entry"); only the event copies
keep the offset they were parsed with.

The designed helper `as_utc(value) -> datetime` was not built (section 2): each pure function converts inline.

```python
type ItemKey = tuple[str, str, str]        # (event_key, step_id, recipient)

@dataclass(frozen=True, slots=True)
class ReminderRule:          # timed events
    offset: int              # minutes; <0 before start, 0 start, >0 after
    text: str
    @property
    def step_id(self) -> str: ...        # f"o{offset}", e.g. "o-15", "o0", "o30"

@dataclass(frozen=True, slots=True)
class AllDayRule:
    days: int                # days before the start date, >= 0
    text: str
    @property
    def step_id(self) -> str: ...        # f"d{days}", e.g. "d1", "d0"

@dataclass(frozen=True, slots=True)
class NotifierConfig:
    calendar_entity_id: str
    recipients: tuple[str, ...]          # bare notify service names, e.g. "mobile_app_pixel"
    fallback_recipients: tuple[str, ...]
    reminders: tuple[ReminderRule, ...]      # kept even when timed_mode == ignore; the planner does not use them then
    timed_mode: KindMode
    timed_ignored_log: bool
    all_day_mode: KindMode
    all_day_ignored_log: bool
    all_day_time: time
    all_day_reminders: tuple[AllDayRule, ...]
    expiry_minutes: int                      # EXPIRY_MINUTES_MIN..EXPIRY_MINUTES_MAX (checked by the form only)
    missed_expiry_minutes: int               # idem
    missed_enabled: bool
    group: bool                          # revision 15 (K1): the field catch_up is removed
    title_text: str
    ongoing_text: str
    past_text: str
    missed_text: str
    titles: TitleRules = TitleRules()        # revision 17 (13.6): hidden words / pattern, replacements; last field,
                                             # with a default so that every direct construction (tests) still works
    @property
    def expiry(self) -> timedelta: ...           # timedelta(minutes=expiry_minutes)
    @property
    def missed_expiry(self) -> timedelta: ...    # timedelta(minutes=missed_expiry_minutes)
    @classmethod
    def from_entry(cls, data: Mapping[str, Any], options: Mapping[str, Any],
                   defaults: DefaultTexts) -> NotifierConfig: ...
        # missing option -> default (numbers, modes and booleans from const, texts and rule texts from `defaults`,
        # section 4.4); unknown keys are ignored; a value of the wrong type takes the default (_as_minutes: not an
        # int, or a bool -> default, so an old float `expiry_hours`-style value is never read; _as_mode: not a
        # KindMode value -> default; _as_flag: not a bool -> default); recipients go through
        # service_names (revision 15, below) when read; a missing calendar_entity raises ModelError. A stored
        # `catch_up` key (revision 14 and before) is an unknown key: ignored, dropped at the next options save (O6).
    def rule_for(self, step_id: str) -> ReminderRule | AllDayRule | None: ...
        # the rule producing the step, whatever the mode of its kind; None when no rule produces it (used by
        # planner.choose_text). The modes are read directly (config.timed_mode == KindMode.NOTIFY): there are no
        # notifies_* helper properties.

def service_names(raw: Any) -> list[str]: ...
    # revision 15 (P1), replaces normalize_service_name / normalize_service_names (both removed, no alias):
    # [] when raw is not a list or tuple; else the items that are a non-empty `str`, kept as they are (no strip, no
    # lower case, no `notify.` prefix removal), duplicates dropped keeping the first occurrence. Used by
    # _as_names (stored recipients, stored `missed_by`), validate_general and config_flow (section 13.4).

@dataclass(frozen=True, slots=True)
class DefaultTexts:          # the default texts of one language, see 4.4
    reminder_before: str     # default text of a negative offset / days >= 1 rule
    reminder_start: str      # default text of offset 0
    all_day_before: str
    all_day_start: str       # default text of days 0
    ongoing: str
    past: str
    missed: str
    test_title: str
    test_message: str
    @classmethod
    def from_translations(cls, flat: Mapping[str, str], domain: str) -> DefaultTexts: ...
        # reads f"component.{domain}.common.{key}" for each key of DEFAULT_TEXT_KEYS;
        # a missing key -> MISSING_TEXT_FALLBACK (the caller logs a warning)

@dataclass(frozen=True, slots=True)
class SampleLabels:            # revision 16 (13.5): the words of the "Test a reminder" page, in one language
    event_name: str          # summary of the fictitious event: "Test event" / "Événement de test"
    timed_before: str        # "Timed events: {duration} before"
    timed_start: str         # "Timed events: reminder at the start"
    timed_after: str         # "Timed events: {duration} after the start"
    all_day_before: str      # "All-day events: {duration} before"
    all_day_same_day: str    # "All-day events: reminder on the day"
    missed: str              # "Missed notice"
    back: str                # "Back to the menu, send nothing"
    @classmethod
    def from_translations(cls, flat: Mapping[str, str], domain: str) -> SampleLabels: ...
        # reads f"component.{domain}.common.{key}" for each key of TEST_LABEL_KEYS; a missing key -> the key itself
        # (e.g. "test_label_missed": readable enough, and never a marker); the caller logs a warning

def default_options(defaults: DefaultTexts) -> dict[str, Any]: ...
    # every option at its default in canonical stored form, e.g. "recipients": [], "fallback_recipients": [],
    # "reminders": [{"offset": -15, "text": defaults.reminder_before}, {"offset": 0, "text":
    # defaults.reminder_start}], "expiry_minutes": 30, "missed_expiry_minutes": 1440, "timed_mode": "notify",
    # "timed_ignored_log": False, "all_day_mode": "notify", "all_day_ignored_log": False, ...; its keys are the
    # set of stored option keys (the options flow saves only these, section 13)
def strip_defaults(options: Mapping[str, Any], defaults: DefaultTexts) -> dict[str, Any]: ...
    # drops every TEXT option and rule list equal to default_options(defaults)[key] (see 4.4)

@dataclass(frozen=True, slots=True)
class CalendarEventData:
    summary: str
    start: datetime          # aware; all-day: local midnight (HA tz) of the start date
    end: datetime            # aware, exclusive; all-day: local midnight of the end date
    all_day: bool
    description: str = ""
    location: str = ""
    uid: str | None = None            # never filled by calendar.get_events today (fact 0.1.1)
    recurrence_id: str | None = None  # idem
    def to_dict(self) -> dict[str, Any]: ...    # snapshot form, see section 5
    @classmethod
    def from_dict(cls, data: Mapping[str, Any], tz: tzinfo) -> CalendarEventData: ...

def event_from_response_item(item: Mapping[str, Any], tz: tzinfo) -> CalendarEventData | None: ...
def parse_get_events_response(response: Mapping[str, Any], entity_id: str, tz: tzinfo) -> list[CalendarEventData]: ...
def event_key(calendar_entity_id: str, event: CalendarEventData) -> str: ...

@dataclass(frozen=True, slots=True)
class Step:
    event_key: str
    step_id: str
    is_start: bool           # step_id in ("o0", "d0")
    notify_at: datetime
    expire_at: datetime
    event: CalendarEventData

@dataclass(slots=True)
class PendingItem:
    event_key: str; step_id: str; recipient: str
    notify_at: datetime; expire_at: datetime
    event: CalendarEventData             # copy, refreshed on each successful read
    created_at: datetime
    attempts: int = 0
    last_error: str | None = None
    last_attempt_at: datetime | None = None
    @property
    def key(self) -> ItemKey: ...

@dataclass(slots=True)
class MissedNotice:
    event_key: str; step_id: str; recipient: str
    event: CalendarEventData
    created_at: datetime; expire_at: datetime      # expire_at = created_at + config.missed_expiry
    is_fallback: bool                               # True when recipient is a fallback recipient
    missed_by: tuple[str, ...] = ()                 # recipients who missed the start step; rendered by {missed_by}
    attempts: int = 0; last_error: str | None = None; last_attempt_at: datetime | None = None
    @property
    def key(self) -> ItemKey: ...

@dataclass(frozen=True, slots=True)
class LedgerEntry:
    event_key: str; step_id: str; recipient: str
    outcome: Outcome
    at: datetime
    purge_after: datetime          # step expire_at + LEDGER_RETENTION

@dataclass(frozen=True, slots=True)
class ErrorInfo:  at: datetime; recipient: str; step_id: str; event_key: str; event_name: str; message: str
@dataclass(frozen=True, slots=True)
class SuccessInfo: at: datetime; recipient: str; step_id: str; event_key: str; event_name: str

@dataclass(slots=True)
class NotifierState:
    pending: dict[ItemKey, PendingItem]
    missed: dict[ItemKey, MissedNotice]
    ledger: dict[ItemKey, LedgerEntry]
    last_scan_at: datetime | None          # last pass whose calendar read succeeded
    last_pass_at: datetime | None
    last_error: ErrorInfo | None
    last_success: SuccessInfo | None
    def to_dict(self) -> dict[str, Any]: ...
    @classmethod
    def from_dict(cls, data: Mapping[str, Any], tz: tzinfo) -> NotifierState: ...   # tolerant, see 5.3
    @classmethod
    def empty(cls) -> NotifierState: ...

class ModelError(Exception): ...           # raised by from_dict on a structurally invalid record
```

**Stored options (revisions 9 and 10).** The options flow writes only keys of `default_options(defaults)` (the
table below); an absent key means "default". `from_entry` reads only these keys, so any other key is ignored, and
the next options save drops it. There is no migration of entries, options or store content before a first release
(owner rule O6): a renamed or removed key (such as the former `expiry_hours`, or `catch_up` since revision 15) is
simply dropped and its default applies. Since revision 13 the general page is step `general`, not `init` (13.2).

| key                                                      | type                            | default                     | set on options step |
| -------------------------------------------------------- | ------------------------------- | --------------------------- | ------------------- |
| `recipients`                                             | `list[str]`                     | (config flow, required)     | `init`              |
| `fallback_recipients`                                    | `list[str]`                     | `[]`                        | `init`              |
| `expiry_minutes`                                         | `int`, 6..10080                 | 30 (`30min`)                | `init`              |
| `missed_enabled`                                         | `bool`                          | `True`                      | `init`              |
| `missed_expiry_minutes`                                  | `int`, 6..10080                 | 1440 (`1d`)                 | `init`              |
| `group`                                                  | `bool`                          | `False`                     | `init`              |
| `timed_mode`                                             | `"notify"` / `"ignore"`         | `notify`                    | `reminders`         |
| `timed_ignored_log`                                      | `bool`                          | `False`                     | `reminders`         |
| `reminders`                                              | `list[{"offset": int, "text"}]` | `-15`, `0` (language texts) | `reminders`         |
| `all_day_mode`                                           | `"notify"` / `"ignore"`         | `notify`                    | `all_day`           |
| `all_day_ignored_log`                                    | `bool`                          | `False`                     | `all_day`           |
| `all_day_time`                                           | `"HH:MM:SS"`                    | `08:00:00`                  | `all_day`           |
| `all_day_reminders`                                      | `list[{"days": int, "text"}]`   | `1`, `0` (language texts)   | `all_day`           |
| `title_text`, `ongoing_text`, `past_text`, `missed_text` | `str`                           | language defaults (4.4)     | `texts`             |
| `hidden_words` (revision 17)                             | `list[str]`                     | `[]`                        | `hide`              |
| `hidden_pattern` (revision 17)                           | `str` (`""` = none)             | `""`                        | `hide`              |
| `replacements` (revision 17)                             | `list[{"search", "replace"}]`   | `[]`                        | `replace`           |

The three revision 17 keys are language-free: `strip_defaults` does not touch them (stored as submitted, like the
numbers and booleans), and `default_options` holds them with their empty defaults so that `save` keeps them (13.6).

### 4.1 Response shape of `calendar.get_events`

- Called as an action with `return_response=True`, `blocking=True`. It is registered as an **entity service** with
  `supports_response=SupportsResponse.ONLY` [VERIFIED: `cal/svc`]; entity service responses are a dict keyed by
  `entity_id` (`return {entity.entity_id: single_result}` / `response_data[entity.entity_id] = result`)
  [VERIFIED: `h/service`]. The handler returns `{"events": [...]}` [VERIFIED: `cal/svc`]. So the response is
  `{"calendar.x": {"events": [ ... ]}}`.
- Parameters: `start_date_time` (optional, default `dt_util.now()`), and exactly one of `end_date_time` or `duration`
  (`AtLeastOne`/`AtMostOne`), with `has_positive_interval` [VERIFIED: `cal/svc`]. We always send both
  `start_date_time` and `end_date_time`. Both are converted with `dt_util.as_local` before calling the entity
  [VERIFIED: `cal/svc`].
- Event dict: keys among `start`, `end`, `summary`, `description`, `location`, `status`; `None` values dropped
  [VERIFIED: `cal/helper`, `cal/const`]. `event_dict_factory` turns `date`/`datetime` into ISO strings
  [VERIFIED: `cal/helper`]. A timed event's `start` is therefore `"2026-12-12T14:00:00+01:00"` and an all-day event's
  `"2026-12-12"` [DEDUCED from `isoformat()`; to confirm on a real output, plan "Niveau 3"].
- Range semantics: "The `start_date` is the lower bound and applied to the event's `end` (exclusive). The `end_date` is
  the upper bound and applied to the event's `start` (exclusive)" — i.e. overlapping events are returned
  [VERIFIED: `dev/cal`; this is a contract for calendar entities, a given provider may not honour it — DEDUCED].
- `end` is exclusive, also for all-day events ("The end (exclusive) of the event") [VERIFIED: `dev/cal`];
  `CalendarEvent` with equal start/end dates is fixed to one day [VERIFIED: `cal/entity`]. All-day events "should be
  ordered to start at midnight in the Home Assistant timezone" [VERIFIED: `dev/cal`].
- Recurring events are flattened into individual events [VERIFIED: `dev/cal`].
- Failure modes: no matching (or unavailable) entity with a response requested → `HomeAssistantError("Service call
requested response data but did not match any entities")`; unavailable entities are silently filtered out first
  [VERIFIED: `h/service`]. Schema error → `probatio.Invalid` re-raised; unknown service → `ServiceNotFound`
  [VERIFIED: `core`]. Provider errors propagate because `blocking=True` awaits the handler without catching
  [VERIFIED: `core`]. No timeout inside `async_call` [VERIFIED: `core`] → we add our own.

### 4.2 Parsing (`event_from_response_item`) — the one place for the hypotheses

```
summary      = str(item.get("summary") or "")[:EVENT_FIELD_MAX_LEN]
description  = str(item.get("description") or "")[:EVENT_FIELD_MAX_LEN]
location     = str(item.get("location") or "")[:EVENT_FIELD_MAX_LEN]
status       = str(item.get("status") or "").upper()
if status == "CANCELLED": return None                 # treat as absent (decision Q13) [DEDUCED value name]
start_raw, end_raw = item["start"], item["end"]        # missing -> return None (logged at debug by caller)
if both look like dates (len 10, no "T"):  all_day = True
    start = datetime.combine(date.fromisoformat(start_raw), time(0), tzinfo=tz)
    end   = datetime.combine(date.fromisoformat(end_raw), time(0), tzinfo=tz)
    if end <= start: end = start + 1 local day
else: all_day = False
    start = datetime.fromisoformat(start_raw); end = datetime.fromisoformat(end_raw)
    naive -> replace(tzinfo=tz)                         # [DEDUCED] should not happen
    mixed date/datetime or ValueError -> return None
uid/recurrence_id = item.get("uid"), item.get("recurrence_id")   # absent today; read in case the action adds them
```

`parse_get_events_response` returns `[]` when `response[entity_id]["events"]` is an empty list, and raises
`ModelError` when `response` has no `entity_id` key or `events` is not a list (the caller maps it to a read failure).
Malformed single items are skipped, never fatal.

### 4.3 Event key (`event_key`)

```
if event.uid:   material = f"{cal}|uid|{uid}|{recurrence_id or ''}|{start_utc}|{end_utc}"
else:           material = f"{cal}|fp|{start_utc}|{end_utc}|{summary}"
key = sha256(material.encode()).hexdigest()[:16]
```

`start_utc`/`end_utc`: `astimezone(UTC).isoformat()` for timed events, `date.isoformat()` for all-day events (so a
change of the HA time zone does not re-key all-day events). Because `uid` never arrives (fact 0.1.1), in practice a
title change re-keys the event: pending steps of the old key are cancelled and still-due steps of the new key are
added, i.e. a re-notification **only** if the title changes while a step is due (accepted, decision Q1). A time change re-keys too, as
the plan wants. sha256 rather than md5 avoids ruff `S324`.

Revision 17 (13.6): the key is always built from the **original** `summary` as read. Word replacements change only
the rendered `{event_name}`; hiding never changes a key. Changing the replacements therefore never re-keys an event
and never re-sends anything.

### 4.4 Default texts follow the Home Assistant language

Chosen mechanism: **the defaults live in the translation files and are resolved at every setup; the config entry
stores only texts the user changed.** Alternatives rejected: (a) writing the defaults into the entry at creation —
they would stay in the creation language forever; (b) Python dicts per language in `const.py` — works, but keeps
user-facing strings outside the translation files and needs code for a third language.

1. **Source.** `strings.json`, `translations/en.json`, `translations/fr.json` carry the texts under the top-level
   `common` key (keys `DEFAULT_TEXT_KEYS`, values in section 18.1). `common` is allowed by hassfest for custom
   integrations and values must avoid `'{marker}'` [VERIFIED: `hf/transl`, fact 0.1.5].
2. **Loading (`i18n.py`, HA side).**

   ```python
   async def async_load_default_texts(hass: HomeAssistant) -> DefaultTexts: ...
       # flat = await translation.async_get_translations(hass, hass.config.language, "common", [DOMAIN])
       # texts = DefaultTexts.from_translations(flat, DOMAIN); warning per missing key
   async def async_load_sample_labels(hass: HomeAssistant) -> SampleLabels: ...      # revision 16 (13.5)
       # same call, SampleLabels.from_translations(flat, DOMAIN), warning per missing key of TEST_LABEL_KEYS
   # private, shared by both (revision 16): _async_common(hass) -> dict[str, str] (the call above) and
   # _warn_missing(flat, keys) (the warning loop that async_load_default_texts has today, moved)
   ```

   The signature and the English-first overlay are [VERIFIED: `h/transl`]; that the `common` category of a **custom**
   integration's file is returned by this call is [DEDUCED from the free-form category and the generic flatten; a
   `hass` test in `test_i18n.py` proves it with the real files]. HA caches translations after the first load; the
   file read happens inside HA's loader, not in our code [DEDUCED]. Language `fr` → French, `en`, `en-GB`, `de`,
   anything else → English (fallback overlay, VERIFIED). A future third language is one JSON file, no code.

3. **Resolution.** `async_setup_entry` calls `async_load_default_texts` once, then
   `NotifierConfig.from_entry(entry.data, entry.options, defaults)`: an absent text option takes the language default;
   an absent `reminders` takes `DEFAULT_REMINDER_OFFSETS` with `reminder_before` for `-15` and `reminder_start` for
   `0`; an absent `all_day_reminders` takes `DEFAULT_ALL_DAY_DAYS` with `all_day_before` / `all_day_start`.
4. **Storage rule.** The config flow stores only `recipients` and `fallback_recipients` in `options`; every other
   option is absent, i.e. "default". When the options flow saves, `strip_defaults(merged, defaults)` removes
   `title_text`, `ongoing_text`, `past_text`, `missed_text` when equal to the current-language default, and
   `reminders` / `all_day_reminders` when the **whole** canonical list (rules sorted by offset ascending / days
   descending, texts stripped) equals the current-language default list. Numbers, booleans and enums are stored as
   submitted (they have no language). Effect: a user who never edits a text sees it follow the HA language; a user
   who edits a text (or a rule list) keeps exactly what they typed, in whatever language.
5. **When a language change is seen.** At the next setup of the entry (HA restart, entry reload, options save). HA
   does not reload config entries when the language changes [DEDUCED]; listening to `EVENT_CORE_CONFIG_UPDATE` to
   reload is left out (rare event, a restart fixes it).
6. **Other language uses.** `templates` keeps `lang: str` (`hass.config.language`) for humanised durations and date
   formats (section 8); the `test_notification` action uses `DefaultTexts.test_title` / `test_message`. No pure module
   reads translations. Revision 16: the "Test a reminder" page reads its labels and the name of the fictitious event
   through `i18n.async_load_sample_labels(hass) -> SampleLabels`, from the same `common` category (13.5).

Accepted limit: a rule list edited by the user (e.g. a `-60` rule added) keeps the texts of all its rules, including
the untouched default ones, in the language they were in when saved.

## 5. Store (`store.py`)

`homeassistant.helpers.storage.Store` [VERIFIED: `h/storage`]:
`Store(hass, version, key, private=False, *, atomic_writes=False, encoder=None, max_readable_version=None,
minor_version=1, read_only=False, serialize_in_event_loop=True)`; `async_load() -> data | None` (None when absent or
corrupt — a corrupt file is renamed and an issue created); `async_save(data)` writes now (during shutdown it defers to
the final write); `async_delay_save(data_func, delay)` coalesces; a pending delayed save is flushed on
`EVENT_HOMEASSISTANT_FINAL_WRITE`; `async_remove()` cancels pending writes and deletes the file; migrations by
overriding `_async_migrate_func(old_major_version, old_minor_version, old_data)`; file at `.storage/<key>`.

```python
STORAGE_VERSION = 1
STORAGE_MINOR_VERSION = 1
def storage_key(entry_id: str) -> str: ...          # f"{DOMAIN}.{entry_id}"

class NeverMissStore:
    def __init__(self, hass: HomeAssistant, entry_id: str) -> None: ...
    async def async_load(self, tz: tzinfo) -> NotifierState: ...   # None or not a mapping -> NotifierState.empty();
                                                                   # Store errors propagate (5.3)
    async def async_save(self, state: NotifierState) -> None: ...  # immediate
    def schedule_save(self, state: NotifierState) -> None: ...     # async_delay_save(lambda: state.to_dict(), SAVE_DELAY_S)
    async def async_remove(self) -> None: ...

async def async_remove_store(hass: HomeAssistant, entry_id: str) -> None: ...   # used by async_remove_entry
```

`Store` subclass `_VersionedStore(Store[dict[str, Any]])` overrides `_async_migrate_func` and raises
`NotImplementedError` for unknown versions (none exist in v1). `private=True` (recipients and event titles are
personal) [DEDUCED: `private` sets restrictive file permissions].

### 5.1 Schema v1 (the `data` part of the Store envelope)

```json
{
  "meta": {
    "last_scan_at": "2026-12-05T21:40:00+00:00",
    "last_pass_at": "2026-12-05T21:40:00+00:00"
  },
  "pending": [
    {
      "event_key": "3f9c0a1b2c3d4e5f",
      "step_id": "o-15",
      "recipient": "mobile_app_pixel",
      "notify_at": "2026-12-05T21:45:00+00:00",
      "expire_at": "2026-12-05T22:15:00+00:00",
      "created_at": "2026-12-05T21:45:00+00:00",
      "attempts": 2,
      "last_error": "Timeout after 20 s",
      "last_attempt_at": "2026-12-05T21:46:00+00:00",
      "event": {
        "summary": "Dentist",
        "description": "",
        "location": "",
        "start": "2026-12-05T22:00:00+00:00",
        "end": "2026-12-05T23:00:00+00:00",
        "all_day": false
      }
    }
  ],
  "missed": [
    {
      "event_key": "...",
      "step_id": "o0",
      "recipient": "mobile_app_pixel",
      "is_fallback": false,
      "missed_by": ["mobile_app_pixel"],
      "created_at": "...",
      "expire_at": "...",
      "attempts": 0,
      "last_error": null,
      "last_attempt_at": null,
      "event": { "...": "..." }
    }
  ],
  "ledger": [
    {
      "event_key": "...",
      "step_id": "o-15",
      "recipient": "mobile_app_pixel",
      "outcome": "sent",
      "at": "...",
      "purge_after": "..."
    }
  ],
  "last_error": {
    "at": "...",
    "recipient": "...",
    "step_id": "...",
    "event_key": "...",
    "event_name": "...",
    "message": "..."
  },
  "last_success": {
    "at": "...",
    "recipient": "...",
    "step_id": "...",
    "event_key": "...",
    "event_name": "..."
  }
}
```

All-day snapshot: `"start": "2026-12-12", "end": "2026-12-13", "all_day": true` (dates, rebuilt to local midnight with
the current tz at load). `meta.last_scan_at` is the `meta.last_scan_at` of `CLAUDE.md`; in memory it is
`NotifierState.last_scan_at`. The schema version lives in the Store envelope, not in `meta` (the plan's
`meta.schema version` is covered by Store's `version`/`minor_version`).

The Store holds absolute instants (`notify_at`, `expire_at`), never the expiry settings. A changed `expiry_minutes`
reaches stored pending items at the next successful read (`reconcile` refreshes `expire_at`, 10.1); a stored notice
keeps the `expire_at` computed at its creation. Config entry `VERSION = 1`, `MINOR_VERSION = 1`; no migration code
(owner rule O6, section 4).

### 5.2 When we write

As built (revision 5):

- `await store.async_save(state)` **right after each delivered message**, inside the per-recipient send loop, once
  `apply_result` has recorded it (at-least-once: a crash between the send and the save can duplicate, never lose —
  plan "Écriture"). This replaced the single save at the end of the pass, which left a window of a whole pass
  (other recipients still sending) in which a crash lost the ledger entry.
- At the end of the pass: `await store.async_save(state)` again when at least one send succeeded (it also persists
  `last_scan_at`, `last_pass_at` and the expiries of the pass); otherwise `store.schedule_save(state)` (delayed
  `SAVE_DELAY_S`, coalesced). The delayed save is scheduled at the end of **every** pass, changed or not (decision
  C2).
- When a pass raises, `async_run_pass` calls `store.schedule_save(state)` before re-raising, so whatever the failed
  pass already did is persisted.
- `async_clear_queue` saves at once; `async_resend` schedules a delayed save when it removed ledger entries.
- `await store.async_save(state)` in `async_unload_entry` (options change → reload keeps the queue).
- `async_remove_store` in `async_remove_entry`.

### 5.3 Loading

`NotifierState.from_dict` is tolerant: records that fail to parse are dropped with a warning (one bad record never
loses the rest). After load, the coordinator filters with the current config (`catchup.apply_config(state, config)`):
drop pending items and non-fallback notices whose recipient is no longer in `recipients`, fallback notices whose
recipient is no longer in `fallback_recipients`, and pending items whose `step_id` is not among the step ids of the
**notified** kinds (the rules of `reminders` when `timed_mode == notify`, of `all_day_reminders` when `all_day_mode
== notify`), so every timed item (`o...`) goes when timed events are ignored and every all-day item (`d...`) when
all-day events are ignored. **Queued missed notices of an ignored kind are dropped too**, own and fallback alike
(step id `o...` when `timed_mode == ignore`, `d...` when `all_day_mode == ignore`; owner decision O7, revision 10),
as for `missed_enabled` off. When `missed_enabled` is `False`, **every** queued, unsent notice is
dropped, own and fallback alike (decision F7): turning an option in the options flow reloads the entry
(`OptionsFlowWithReload`, section 13), so `apply_config` at the next setup is the one place that enforces it; it is
idempotent, so it also runs harmlessly at every restart. Dropped items and notices get no notice, no ledger entry and
no bus event. Turning the option (or the kind) back on does not resurrect them (their start steps are already
`EXPIRED` in the ledger) [DEDUCED from 10.1 rule 2].

**A file that cannot be read.** `Store.async_load` handles a file whose JSON is invalid itself: it renames it
(`.corrupt.<time>`), opens a Home Assistant issue and returns `None`, so we start empty [VERIFIED:
`_async_load_data`, `v/storage`]. Any other read failure is re-raised by Store as `HomeAssistantError`
(`load_json` wraps `OSError` that way [VERIFIED: `homeassistant/util/json.py`, installed]). `async_setup_entry`
catches `HomeAssistantError` and `OSError` (after `UnsupportedStorageVersionError`, which is a subclass and handled
first) and raises `ConfigEntryNotReady` (translation key `storage_unreadable`, placeholder `{storage_key}`): Home
Assistant retries the setup. Starting empty instead would re-send what the unreadable file records as sent.

**A file written by a newer version** (major `version` > `STORAGE_VERSION`): `Store.async_load` raises
`UnsupportedStorageVersionError` (fact 0.1.7), and `NeverMissStore.async_load` lets it propagate. Setup must **not**
fall back to an empty state. The next save would overwrite a file that the newer version can still read. Setup
raises `ConfigEntryError` and opens a fixable Repairs issue whose fix deletes the file (section 14.1). A newer
**minor** version is not an error: Store keeps the data when `_async_migrate_func` raises `NotImplementedError` for
a minor-only difference (comment in `store.py`, [VERIFIED earlier: `h/storage`]).

## 6. The one-minute loop (`coordinator.py`)

```python
type NeverMissConfigEntry = ConfigEntry[NeverMissCoordinator]

@dataclass(frozen=True, slots=True)
class NotifierSnapshot:              # what entities read; recomputed after every pass
    pending_count: int
    missed_count: int
    failing_count: int               # pending + missed items with attempts > 0 and last_error set
    items: tuple[dict[str, Any], ...]  # first ATTR_ITEMS_MAX pending items, by notify_at
    last_error: ErrorInfo | None
    last_success: SuccessInfo | None
    last_scan_at: datetime | None
    last_read_ok: bool

class NeverMissCoordinator(DataUpdateCoordinator[NotifierSnapshot]):
    def __init__(self, hass: HomeAssistant, entry: NeverMissConfigEntry, config: NotifierConfig,
                 defaults: DefaultTexts, store: NeverMissStore, state: NotifierState) -> None: ...
        # super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} {entry.title}", update_interval=None)
    @property
    def config(self) -> NotifierConfig: ...   # read-only, used by services/diagnostics
    @property
    def state(self) -> NotifierState: ...     # live state; readers must not change it (diagnostics)
    @callback
    def async_start(self) -> None: ...        # registers the timer through async_at_started; unsubs via entry.async_on_unload
    async def _async_tick(self, _now: datetime) -> None: ...      # skipped while stopping or while a pass runs
    async def _async_update_data(self) -> NotifierSnapshot: ...   # = await self.async_run_pass(dt_util.utcnow())
    async def async_run_pass(self, now: datetime) -> NotifierSnapshot: ...
    async def async_shutdown_save(self) -> None: ...  # cancels timers, async_shutdown(), waits for the lock, saves
    # action handlers (called by services.py)
    async def async_resend(self, event_key: str, step_id: str, recipient: str | None) -> int: ...
    async def async_clear_queue(self) -> int: ...
    async def async_test_notification(self) -> dict[str, str]: ...
    def snapshot(self) -> NotifierSnapshot: ...
```

**Revision 16 (13.5), refactor without change of behaviour.** The private `_calendar_name()` is removed; the
coordinator calls `calendar_reader.calendar_name(self.hass, self._config.calendar_entity_id)` (same rule: friendly
name, else the entity id) in `_async_deliver` and `async_test_notification`. `async_test_notification` keeps its
signature and result; its send loop (`asyncio.gather` over `async_send`, then the `ok` / error mapping) is replaced by
one call to `sender.async_send_each(self.hass, [(name, title, message) for name in targets])`, `targets` being
`dict.fromkeys((*recipients, *fallback_recipients))` as today. It still fires no bus event and touches no state.

`DataUpdateCoordinator.__init__(hass, logger, *, config_entry, name, update_interval=None, update_method=None,
setup_method=None, request_refresh_debouncer=None, always_update=True)` [VERIFIED: `h/coord`]. On `UpdateFailed` the
last data is kept and `last_update_success` turns False; `CoordinatorEntity.available` returns
`coordinator.last_update_success` [VERIFIED: `h/coord`]. `async_set_updated_data(data)` cancels pending refreshes,
stores the data, marks success and calls `async_update_listeners()` [VERIFIED: `h/coord`].

**Timer.** The tick is `async_track_utc_time_change(hass, self._async_tick, second=0)`: one tick per minute at
second 0, so a step planned for 14:00 goes out at 14:00:00, not up to 59 s late. Signature
`async_track_utc_time_change(hass, action, hour=None, minute=None, second=None, local=False)` [VERIFIED: `h/event`];
"`None` hour/minute means every hour/minute" [DEDUCED from its fallback rule "all None or `*` → 1-second interval";
covered by a test with `freezer`]. Alternative if that test fails: `async_track_time_interval(hass, action,
timedelta(minutes=1), name=..., cancel_on_shutdown=True)` [VERIFIED signature: `h/event`] — unaligned but equivalent.
As built, the tick callback `_async_tick` is a coroutine function that **awaits** `self.async_refresh()` (actions may
be coroutine functions, they are wrapped in a `HassJob` [VERIFIED: `h/event`]). Before that it returns at once when
`hass.is_stopping` (core state `stopping` or `final_write` [VERIFIED: `core.py`, installed]) or when `self._lock` is
held (debug log "Tick skipped"). Reason (fix after review): `async_refresh` waits for the coordinator's own refresh
lock, so without the check ticks arriving during a long pass would queue up and run back to back once it ends.

**Start.** `async_start` uses `homeassistant.helpers.start.async_at_started(hass, cb)` [VERIFIED: imported by the built
`coordinator.py` against the pinned core]: the timer and a first immediate pass start once Home Assistant is running, so notify services and the
calendar entity have had a chance to load (plan "Démarrage de HA"). On a reload while running, the callback runs at
once. All unsubscribe callables go to `entry.async_on_unload` [VERIFIED: `ce`, `async_on_unload` exists].

**Lock.** `self._lock = asyncio.Lock()`. `async_run_pass`: if `self._lock.locked()`, log debug "pass skipped" and return
`self.snapshot()` (no queueing; plan step 1). The tick checks the same lock first (above). `async_resend`,
`async_clear_queue` and `async_shutdown_save` take the lock, so they never interleave with a pass.

**Stop.** `async_start` registers `_async_cancel_timers` with `entry.async_on_unload`; it sets `_stopping`, cancels
the `async_at_started` listener and the minute timer. A start callback arriving after that does nothing.

### 6.1 One pass, in order (inside the lock)

`now` = `dt_util.utcnow()` at the start of the refresh (the tick time itself is not used).

As built, `tz = dt_util.get_default_time_zone()` and `lang = self.hass.config.language`.

1. **Window, read and plan** (`_async_plan`, one `try`): `planner.read_window(...)`, then
   `calendar_reader.async_read_events(hass, entity_id, window.start, window.end, tz)`, then
   `planner.build_steps(events, config, tz)` (keys via `event_key`).
   - `CalendarReadError` → `(steps, window) = (None, None)`; warning at the first failure of a streak, debug for the
     next ones, info "readable again" when a read succeeds after a streak.
   - **Any other exception** (a bug in `read_window` or `build_steps`) is treated the same way as a failed read:
     `steps = None`, logged with its traceback once per streak (`_plan_failing`), then silent until a pass plans
     successfully. Reason (fix after review): a planning bug must not stop the queue that is already there from
     being sent and expired.
   - **Ignored events (revision 10, as built).** After a successful plan, still in `_async_plan` but after its
     `try`, the coordinator calls `self._log_ignored(events, tz)`. It iterates
     `planner.ignored_events(events, self._config, self._ignored_logged)`, which returns the events of a kind that is
     ignored **and** whose log option is on (`timed_ignored_log` / `all_day_ignored_log`) and whose `event_key` is
     not yet in the set, and adds each returned key to the set (in place). For each one it logs at **info**:
     `'Ignored %s event "%s" starting %s'` with the kind (`timed` / `all-day`), the title (`summary`) and the start
     in the HA time zone (ISO date for an all-day event, ISO date-time otherwise). Never the recipients. The set
     `self._ignored_logged: set[str]` is in memory only: not persisted, not purged, cleared by
     `_async_cancel_timers` at unload, so a reload after an options save or a restart logs an ignored event once
     more (see 23.5, O-b). Its size is bounded by the events seen in the read windows of one setup [DEDUCED,
     acceptable]. The events are those of the **normal** read window, which is not widened for an ignored kind
     (owner decision O8, section 7). Nothing is logged after a failed read.
   - **Hidden events (revision 17, 13.6).** No new coordinator code: `build_steps` and `ignored_events` both skip an
     event for which `config.titles.is_hidden(event.summary)` is true, so a hidden event gets no step (and its
     queued steps are cancelled by `reconcile` like those of a vanished event) and is never logged as ignored. Hidden
     events are not logged at all (23.11, H-b).
2. **Reconcile.** `transitions = catchup.reconcile(state, steps, window, config, now)` — with `steps=None` only expiry
   runs, nothing is added nor cancelled (plan: "si la lecture échoue, rien n'est supprimé").
3. **Select.** `deliveries = catchup.select_deliveries(state, config, now)`.
4. **Render, send, apply** (`_async_deliver`). Deliveries are grouped by recipient. **Different recipients run
   concurrently** (`asyncio.gather(..., return_exceptions=True)`), the deliveries of one recipient sequentially
   (keeps order, avoids hammering one channel). For each delivery, in its own `try`: build `(title, message)` with
   `templates` (section 8; `None` when none of its items is still queued → skipped), `sender.async_send(...)`,
   `catchup.apply_result(...)`, and on success `await store.async_save(state)` at once (5.2). An unexpected exception
   in one delivery is logged (`exception`) and collected; the **next deliveries of that recipient still run** and
   the transitions already obtained are kept (fix after review).
5. **Close.** `catchup.purge_ledger(state, now)`; `state.last_pass_at = now`; if the plan succeeded
   `state.last_scan_at = now`; `last_read_ok` updated; save (5.2); fire bus events for the transitions (section 12).
   Only then, if a delivery raised, the first collected exception is re-raised (`_async_update_data` turns it into
   `UpdateFailed`, section 19). Otherwise `return self.snapshot()`.

Unexpected errors of a whole pass are logged with their traceback once per streak (`_pass_failing`) and always
raised as `UpdateFailed`.

Worst-case pass duration: `READ_TIMEOUT_S + (sends per recipient) × SEND_TIMEOUT_S`, plus one immediate store write
per delivered message; a long pass makes the next ticks skip (lock check in `_async_tick`), which the plan accepts.

## 7. Planner (`planner.py`, pure)

```python
@dataclass(frozen=True, slots=True)
class ReadWindow:
    start: datetime
    end: datetime
    def covers(self, event: CalendarEventData) -> bool: ...   # event.end > start and event.start < end

def read_window(config: NotifierConfig, now: datetime, last_scan_at: datetime | None, tz: tzinfo) -> ReadWindow: ...
def build_steps(events: Iterable[CalendarEventData], config: NotifierConfig, tz: tzinfo) -> list[Step]: ...
def ignored_events(events: Iterable[CalendarEventData], config: NotifierConfig,
                   seen: set[str]) -> list[CalendarEventData]: ...
    # events of an ignored kind whose *_ignored_log is True and whose event_key is not in `seen`, in input order;
    # adds each picked key to `seen` (changed in place); [] when nothing qualifies. The kind is event.all_day.
def all_day_notify_at(start_date: date, days_before: int, at: time, tz: tzinfo) -> datetime: ...
def is_start_step(step_id: str) -> bool: ...           # step_id in {"o0", "d0"}
def event_status(event: CalendarEventData, now: datetime) -> EventStatus: ...
def choose_text(step_id: str, status: EventStatus, config: NotifierConfig) -> str: ...
```

**Hidden events (revision 17, 13.6).** `build_steps` and `ignored_events` start their loop with `if
config.titles.is_hidden(event.summary): continue`, before the kind is looked at: hiding applies to timed and all-day
events alike, and a hidden event of an ignored kind is not logged either. `read_window` is unchanged (hidden events
are read, then dropped; the window does not depend on titles).

**Step order (as built).** The designed `planner.is_later_step(step_id, than)` was not built. "Later step" is decided
by a private `catchup._step_order(step_id) -> int`: the offset for `o<n>`, minus the days for `d<n>` (so `d1` <
`d0`), `0` for an unreadable id; `s'` is later than `s` when its order is greater. It does not refuse mixed kinds
(`o` versus `d`) as the design said, but both kinds never meet: comparisons are always within one event, and an
event is either timed or all-day.

**Steps.** Timed event (only when `timed_mode == notify`, revision 9), rule `offset`: `notify_at = start + offset
min`, `step_id = f"o{offset}"`. All-day event (only when `all_day_mode == notify`; all-day events never use
`reminders`), rule `days`: `notify_at = all_day_notify_at(start.date() in tz, days, all_day_time, tz)`, `step_id =
f"d{days}"`. A multi-day all-day event uses its first day only; `d0` once. Timed events ignore `all_day_reminders`.
An event of an ignored kind gives no step at all (its stored rules are not used). `expire_at = notify_at +
config.expiry` for every step (`expiry_minutes`, section 3). Offsets and days are unique (validated), so one event never has two steps at the same
instant.

**Local dates and DST.** `all_day_notify_at` = `datetime.combine(start_date - timedelta(days=days_before), at,
tzinfo=tz)` with `fold=0`, then `.astimezone(UTC)`. With `zoneinfo`, `fold=0` on an ambiguous time gives the first
occurrence, and on a non-existent time uses the offset before the transition, which lands after the gap (02:30 on a
spring-forward night becomes 03:30 local) [DEDUCED from PEP 495 semantics; tests required on Europe/Paris 2027-03-28
and 2027-10-31]. Days are counted in calendar dates, never as 24 h blocks.

**Read window.**

```
now, last_scan_at = now.astimezone(UTC), last_scan_at.astimezone(UTC)   # section 2
offsets    = [r.offset for r in config.reminders] if timed notify else []   # revision 9: ignored kind -> no offsets
max_before = max(0, -min(offsets))                       # minutes, 0 if no negative offset (or no rule)
max_after  = max(0,  max(offsets))                       # minutes
end   = now + max_before min + 1 min
start = now - config.expiry - max_after min
if all-day notify and all-day rules exist:               # an ignored all-day kind adds nothing
    end   = max(end, utc(local midnight of (today_local + max(days) + 1 day)))
    start = min(start, utc(local midnight of (today_local - 1 day)) - config.expiry)   # d0 of yesterday may still be due
if last_scan_at is not None and last_scan_at < start:    # as built: the guard is kept
    start = min(start, max(last_scan_at - config.expiry - max_after min, now - OUTAGE_LOOKBACK_CAP))
```

`today_local = now.astimezone(tz).date()`; `utc(local midnight of d)` = `datetime.combine(d, time(0), tzinfo=tz)
.astimezone(UTC)`. The local date is shifted with `timedelta(days=...)` on a `date` (calendar days, no DST issue),
the midnight is built in `tz`, converted to UTC, and only then is `config.expiry` subtracted: subtracting a
`timedelta` from the local aware midnight would be wall-clock arithmetic and be one hour off across a DST change
[VERIFIED semantics: `py/dt`].

**Ignored kind (revision 10, as built; owner decision O8).** The window is sized only by the kinds that are
notified: with `timed_mode == ignore` the timed offsets count as absent (`max_before = max_after = 0`), and with
`all_day_mode == ignore` the all-day widening is skipped. The read is **not** widened for an ignored kind. The
events read are the set from which `ignored_events` picks the events to log, so an ignored event is logged when it
first overlaps the normal window [DEDUCED from the formula]: with both modes at their defaults that is around its
start, but the window of the notified kind also counts. Examples: timed ignored, all-day notified with `1d` → the
window reaches the local midnight after tomorrow, so a timed event of tomorrow is logged today; all-day ignored,
timed notified with `-15min` → an all-day event is logged from about 16 minutes before its local midnight. Both
kinds ignored cannot be saved (`nothing_to_notify`, section 9), so the window always serves at least one notified
kind.

**Outage extension (revision 3).** The previous formula replaced `start` by `max(last_scan_at - expiry, now - cap)`,
which could **narrow** the window: with a long `expiry + max_after` (e.g. an expiry of `3d` or an offset `+1440`) the
base start `now - expiry - max_after` lies before `last_scan_at - expiry`, and replacing it dropped events whose
positive-offset steps are still due. The new formula only ever widens: `min(start, ...)`. Its inner term is the
earliest event start whose steps can have `notify_at > last_scan_at` and still matter (`last_scan_at - expiry -
max_after`), bounded below by `now - OUTAGE_LOOKBACK_CAP`. Revision 3 said the condition `last_scan_at < start` was
no longer needed; **the code keeps it** (revision 5, exact form above): the extension is applied only when the last
successful scan is older than the base `start`. Effect [DEDUCED from the formula, not tested]: when `start <=
last_scan_at < now - expiry` (a short outage, longer than `expiry` only when `max_after > 0`), the window is not
widened by the up to `max_after` minutes the unguarded formula would add. Start steps are unaffected: an unseen
expired `o0` has its event start in `(last_scan_at, now - expiry]`, inside the window. Only a positive-offset step of
an event that ended before the base `start` can be missed, and it then gets no `EXPIRED` ledger entry nor
`_expired` bus event (non-start steps never create notices). See section 23.3. The cap bounds
only the outage extension; the base window may itself reach further back than 7 days (it depends on the user's
expiry ≤ 7 days and offsets ≤ 7 days, both bounded) [DEDUCED].

**Lookahead bound (revision 8, owner decision B1).** The window end depends on the largest negative offset and the
largest all-day rule. With `OFFSET_MIN` = −10080, `max_before` ≤ 10080 min, so the timed end is at most
`now + 7 days + 1 min` (it was up to `now + 28 days + 1 min` with −40320). With `DAYS_MAX` = 7, the all-day end is
at most the local midnight of `today_local + 8 days` (it was `today_local + 61 days`). Every read therefore asks the
provider for at most about 8 days ahead [DEDUCED from the formula].

The `+ 1 min` and `expiry` margins make the window cover every event that can have a step in
`notify_at <= now < expire_at`, plus (after an outage) every step whose `notify_at > last_scan_at` within the cap
[DEDUCED from the overlap semantics verified in 4.1]. The 7-day cap is a read-window cap, not an expiry (`CLAUDE.md`).

**Status** (at send time, never at planning): `FUTURE` if `now < start`, `ONGOING` if `start <= now < end`, `PAST` if
`now >= end`; all-day start/end are local midnights and end is exclusive [VERIFIED exclusivity: `dev/cal`].

**`choose_text`** (for step items; notices always use `missed_text`):

| status    | rule                                            | text            |
| --------- | ----------------------------------------------- | --------------- |
| `FUTURE`  | any                                             | the rule's text |
| `ONGOING` | offset >= 0 (`o0`, `o30`) or `d0`               | the rule's text |
| `ONGOING` | offset < 0 or days >= 1 (reminder arrived late) | `ongoing_text`  |
| `PAST`    | any                                             | `past_text`     |

## 8. Texts (`templates.py`, pure)

```python
KNOWN_MARKERS: Final = frozenset({"event_name", "event_date", "event_start", "event_end", "event_description",
    "event_location", "calendar_name", "days_until", "minutes_until", "minutes_ago", "status"})
MISSED_MARKERS: Final = KNOWN_MARKERS | {"missed_by"}       # only `missed_text` may use {missed_by} (decision Q7)

class TemplateError(ValueError):
    def __init__(self, code: str, marker: str | None = None) -> None: ...   # code: "unknown_marker" | "invalid_template"

def validate_template(text: str, allowed: frozenset[str] = KNOWN_MARKERS) -> None: ...
def render(text: str, context: Mapping[str, str]) -> str: ...          # never raises
def build_context(event: CalendarEventData, now: datetime, tz: tzinfo, calendar_name: str, lang: str,
                  missed_by: Sequence[str] = (), *, titles: TitleRules = TitleRules()) -> dict[str, str]: ...
    # revision 17 (13.6): new keyword-only `titles`; "event_name" = titles.display(event.summary). Callers:
    # coordinator._render_delivery (both calls) and sample.sample_messages (both calls) pass titles=config.titles.
def humanize_minutes(minutes: int, lang: str) -> str: ...
def humanize_days(days: int, lang: str) -> str: ...
def format_when(value: datetime, all_day: bool, tz: tzinfo, lang: str) -> str: ...
def truncate(text: str, limit: int) -> str: ...                        # adds "…" when cut
```

**Syntax.** Tokens: `{{` → literal `{`, `}}` → literal `}`, `{name}` with `name` matching `[a-z_]+`. Validation fails
with `invalid_template` on any other `{` or `}` (unbalanced, `{event_name!r}`, `{x:>3}`, `{a.b}`), and with
`unknown_marker` (placeholder `marker`) for a well-formed name outside `allowed` (`MISSED_MARKERS` for `missed_text`,
`KNOWN_MARKERS` for every other text, so `{missed_by}` in a reminder text is refused at save time). Empty text after `strip()` is
refused by `validation.py` (`empty_text`). Rendering uses the same tokenizer (one regex
`\{\{|\}\}|\{([a-z_]+)\}`), replaces known markers from `context`, leaves anything else verbatim, and never raises:
a missing value renders as `""`.

**Context values** (all strings):

| marker              | value                                                                                                                                                  |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `event_name`        | `titles.display(summary)` (revision 17: replacements applied; `summary` itself when there are none)                                                    |
| `event_date`        | timed: `humanize_minutes(round(abs(start - now) / 60 s))`; all-day: `humanize_days(abs(start_date - today_local))`                                     |
| `event_start`       | `format_when(start)`; all-day → date only                                                                                                              |
| `event_end`         | `format_when(end)`; all-day → **last day** (`end - 1 day`) because end is exclusive                                                                    |
| `event_description` | `description` or `""`                                                                                                                                  |
| `event_location`    | `location` or `""`                                                                                                                                     |
| `calendar_name`     | `friendly_name` of the calendar state, else the entity id (resolved by the coordinator)                                                                |
| `days_until`        | `(start_date_local - today_local).days`, may be negative                                                                                               |
| `minutes_until`     | `max(0, round((start - now) / 60 s))`                                                                                                                  |
| `minutes_ago`       | `max(0, round((now - start) / 60 s))`                                                                                                                  |
| `status`            | `future` / `ongoing` / `past`                                                                                                                          |
| `missed_by`         | notices only: `", ".join(missed_by)` — revision 18 (13.7): the **friendly names** of the notify entities, resolved by the caller, e.g. `Pixel 8, iPad` |

Revision 18 (13.7): `build_context` is unchanged (it joins the strings it is given). The callers pass display names,
not the stored entity ids: `coordinator._render_delivery` maps `notice.missed_by` through `sender.recipient_name`,
and `sample.sample_messages` through its new `names` argument. The stored `missed_by` keeps the entity ids.

`{missed_by}` for a recipient's own notice is its own service name (`missed_by == (R,)`); for a fallback notice it is
every recipient who missed the start step, in the order they were added (10.4). Service names are shown as typed
(`notify.*` services have no friendly name [DEDUCED]). Outside notices the key is absent from the context and would
render as `""`, but validation already refuses it there.

**Humanised durations** (owner's examples "15 min", "1 h 30", "2 jours"; `lang` = `hass.config.language`, `fr` when it
starts with `fr`, `en` otherwise) — [DEDUCED interpretation, open question N2]:

| minutes `m`      | fr                                | en                             |
| ---------------- | --------------------------------- | ------------------------------ |
| `m < 60`         | `15 min`                          | `15 min`                       |
| `60 <= m < 1440` | `1 h` / `1 h 30`                  | `1 h` / `1 h 30 min`           |
| `m >= 1440`      | `1 jour`, `2 jours`, `1 jour 3 h` | `1 day`, `2 days`, `1 day 3 h` |
| days (all-day)   | `0 jour`, `1 jour`, `2 jours`     | `0 days`, `1 day`, `2 days`    |

`format_when`: fr `%d/%m/%Y %H:%M` (date only `%d/%m/%Y`), en `%Y-%m-%d %H:%M` (date only `%Y-%m-%d`), in `tz`. No
locale-dependent `strftime` codes (N2).

**Messages.**

- One step, `group = False`: `title = render(title_text, ctx)`, `message = render(choose_text(...), ctx)`.
- `group = True`: one message per recipient per pass for its step items: lines rendered as above, sorted by
  `notify_at`, joined with `"\n"`; `title = render(title_text, {"calendar_name": ...})` (event markers empty).
- Missed notices: always one message per recipient per pass listing all its due notices (plan "Avis" point 5), one
  `render(missed_text, ctx)` line per notice, each with its own `missed_by` in `ctx`; title as in the grouped case. With `group = True`, notices are appended
  to the same message as the steps (one message per recipient per pass).
- `message = truncate(message, MESSAGE_MAX_LEN)`, `title = truncate(title, TITLE_MAX_LEN)`.

## 9. Options parsing and validation (`validation.py`, pure)

**Revision 11 (owner decision U1), built (revision 12).** The form edits reminders as a **list of objects** (`ObjectSelector`,
section 13): one item per reminder, with a duration typed as free text (syntax of 9.1) and a text. The form submits
a list of dicts whose duration is still **text**; the options store the canonical list of dicts with **integer**
values, minutes or days, unchanged since revision 6:

| where                     | timed (`reminders`)                          | all-day (`all_day_reminders`)          |
| ------------------------- | -------------------------------------------- | -------------------------------------- |
| submitted by the form     | `[{"offset": "-15min", "text": "..."}, ...]` | `[{"days": "1d", "text": "..."}, ...]` |
| pre-filled in the form    | same shape, compact display (9.1)            | same shape, `format_days`              |
| stored in `entry.options` | `[{"offset": -15, "text": "..."}, ...]`      | `[{"days": 1, "text": "..."}, ...]`    |

The item keys of the form equal the stored keys: `ITEM_OFFSET = "offset"`, `ITEM_DAYS = "days"`,
`ITEM_TEXT = "text"` (`const.py`, shared by the stored rules, the form items, `validation.py` and `config_flow.py`);
only the type of the duration differs. The multi-line text form of revisions 6 to 10 (`<duration> | text`, one rule
per line) is **removed**, with its functions `parse_reminder_lines`, `parse_all_day_lines`, `format_reminder_lines`,
`format_all_day_lines`, `_parse_line`, `_parse_lines` and the class `_LineSyntax` (renamed `_RuleSyntax`); no
compatibility code (owner rule O6). Nothing changes in the stored shape, `strip_defaults`, planner or catch-up.

```python
@dataclass(frozen=True, slots=True)
class FieldError:
    field: str
    code: str
    placeholders: dict[str, str] = field(default_factory=dict)

class OptionsInvalid(ValueError):
    def __init__(self, errors: list[FieldError]) -> None: ...

# item-based (revision 11, built); the line-based functions are removed
def parse_reminders(items: object) -> list[ReminderRule]: ...        # raises OptionsInvalid; offsets ascending
def parse_all_day_reminders(items: object) -> list[AllDayRule]: ...  # raises OptionsInvalid; days descending
def format_reminders(rules: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]: ...
    # stored rules -> form items: [{"offset": format_duration_minutes(o), "text": t}], offsets ascending;
    # a malformed stored rule (number not an int, or a bool; text not a str) is skipped
def format_all_day_reminders(rules: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]: ...
    # [{"days": format_days(d), "text": t}], days descending
# duration syntax (9.1), public, in __all__; bounds are not checked here
def parse_duration_minutes(text: str) -> int | None: ...  # signed minutes, None = no pattern matched (-> invalid_line)
def parse_days(text: str) -> int | None: ...              # signed days, None = no pattern matched (-> invalid_line)
def format_duration_minutes(minutes: int) -> str: ...     # compact display: -15 -> "-15min", 245 -> "4h05"
def format_days(days: int) -> str: ...                    # 2 -> "2d", 0 -> "0"
# expiry durations (9.2), public, in __all__; bounds are not checked here
def parse_expiry_minutes(text: object) -> int | None: ... # minutes; None = not a str, empty, bare number or signed
                                                          # (-> invalid_duration); display with format_duration_minutes
# private: _split_sign(text) -> (sign, rest); _DURATION_PATTERNS, _DAYS_PATTERNS (compiled, tried in order);
# _RuleSyntax(field_name, item_key, bounds, codes, parse, display), frozen dataclass, with the two instances
# _TIMED_SYNTAX (reminders, ITEM_OFFSET) and _ALL_DAY_SYNTAX (all_day_reminders, ITEM_DAYS);
# _submitted_pairs(items, syntax) -> list[tuple[str, str]]          # form value -> (duration, text) strings
# _parse_pair(left, text, syntax, seen) -> (tuple[int, str] | None, list[FieldError])   # one item
# _parse_items(items, syntax) -> (list[tuple[int, str]], list[FieldError])              # whole field
# _timed_rules / _all_day_rules (sorted rules + errors, used by parse_* and validate_*); _format_items(rules,
# syntax, *, reverse) behind format_reminders / format_all_day_reminders
# revision 15 (P1): _SERVICE_SLUG, ERROR_INVALID_SERVICE and the re-export of normalize_service_name(s) are removed
def validate_general(user_input: Mapping[str, Any]) -> list[FieldError]: ...
    # recipients (config and options flow), read with models.service_names: no_recipients, fallback_overlap; in the
    # options flow also the text fields `expiry_minutes` and `missed_expiry_minutes` when present:
    # invalid_duration (no placeholder), else invalid_expiry {min} {max}
def validate_timed(user_input: Mapping[str, Any], missed_enabled: bool) -> list[FieldError]: ...
    # step `reminders`; returns [] at once when timed_mode (default notify) is not KindMode.NOTIFY
def validate_all_day(user_input: Mapping[str, Any], missed_enabled: bool,
                     timed_mode: KindMode) -> list[FieldError]: ...
    # step `all_day`; when all_day_mode is not notify: [nothing_to_notify on all_day_mode] if timed_mode is not
    # notify either, else []; when notified, the line checks of all_day_reminders
def validate_texts(user_input: Mapping[str, Any]) -> list[FieldError]: ...   # missed_text with MISSED_MARKERS
```

Error codes are public constants of `validation.py` (`ERROR_INVALID_LINE`, ..., `ERROR_INVALID_DURATION`,
`ERROR_INVALID_EXPIRY`, `ERROR_NOTHING_TO_NOTIFY`, ...; revision 15 removes `ERROR_INVALID_SERVICE` here and
`ERROR_UNKNOWN_SERVICE` in `config_flow.py`, 13.4). `validate_timed` and `validate_all_day` replace the former single `validate_rules` (one per options
page); both go through `_timed_rules` / `_all_day_rules` and `_parse_items` (the same code as `parse_reminders` /
`parse_all_day_reminders`, which raise instead of returning the errors).

Item grammar (as built, revision 12; replaces the line grammar). `_submitted_pairs(items, syntax)` reads the form
value of `reminders` / `all_day_reminders`: anything that is not a `list` (absent, `None`, a tuple, a string) gives
no item, so it ends in `no_reminders` (the selector already refuses a non-list, see 13). For each item, in the order
submitted:

1. An item that is not a `Mapping` is **skipped** silently (the selector refuses it before; no `invalid_line`).
2. `left = str(item.get(syntax.item_key) or "")`, `text = str(item.get(ITEM_TEXT) or "")`, `item_key` being
   `offset` (timed) or `days` (all-day). A key the item does not have reads as empty (only reachable by a direct
   call: the selector requires both keys, 13).
3. Both blank after `strip()` → the item is **skipped** (a list row left empty).
4. `_parse_pair(left, text, syntax, seen)`: `syntax.parse(left)` returns `None` (empty duration, or matching no
   pattern of 9.1) → `invalid_line` with `{line}`.
5. Then bounds (`invalid_offset` / `invalid_days`), duplicates against `seen` (`duplicate_offset` /
   `duplicate_days`), both with `{value}` = `syntax.display(number)`; a number that passes both is added to `seen`
   **before** the text checks (so an item refused only for its text still counts for later duplicates). Then the
   text, stripped: `empty_text`, `text_too_long` `{max}`, `unknown_marker` `{marker}` / `invalid_template` (shared
   `_text_errors`, `KNOWN_MARKERS`).

`{line}` exists **only** for `invalid_line`, i.e. an unreadable duration: `f"{left.strip()} | {' '.join(text.split())}"`
(text whitespace collapsed to single spaces), truncated to 60 characters (`truncate`, `_LINE_PLACEHOLDER_MAX_LEN`),
always with the `|` separator even when the text is empty (`-15 mn | Starts soon`, `abc | `, and for an empty
duration ` | Starts soon`). A valid
duration with an empty text gives `empty_text` (no placeholder), never `invalid_line`; an empty duration with a
text gives `invalid_line`. The code keeps its name `invalid_line` and its placeholder `{line}`; only its message
changed (18). Extra keys in an item are ignored by the parser (the selector refuses them before, 13).
`no_reminders` is added by `_parse_items` only when there is no valid pair **and** no other error. Parsed rules are returned in canonical order (offsets
ascending, days descending), whatever the order of the list in the form; that is also the order `strip_defaults`
compares (4.4) and the order in which the form is pre-filled the next time (so the list is shown sorted after a
save, see 13). Errors (field, code, placeholders):

| check                                                                         | field                             | code                                             |
| ----------------------------------------------------------------------------- | --------------------------------- | ------------------------------------------------ |
| empty duration, or a duration that matches no pattern (non-mapping: skipped)  | `reminders` / `all_day_reminders` | `invalid_line` `{line}`                          |
| offset (value in minutes) outside `OFFSET_MIN..OFFSET_MAX`                    | `reminders`                       | `invalid_offset` `{value}`                       |
| days outside `DAYS_MIN..DAYS_MAX`                                             | `all_day_reminders`               | `invalid_days` `{value}`                         |
| duplicate offset (value in minutes) / days                                    | same                              | `duplicate_offset` / `duplicate_days` `{value}`  |
| no rule while `timed_mode == notify`                                          | `reminders`                       | `no_reminders`                                   |
| no all-day rule while `all_day_mode == notify`                                | `all_day_reminders`               | `no_reminders`                                   |
| text empty or longer than `TEXT_MAX_LEN`                                      | the field                         | `empty_text` / `text_too_long`                   |
| template error (`{missed_by}` outside `missed_text` is `unknown_marker`)      | the field                         | `unknown_marker` `{marker}` / `invalid_template` |
| **`missed_enabled`, `timed_mode == notify` and no rule with offset `0`**      | `reminders`                       | `missed_requires_start_reminder`                 |
| **`missed_enabled`, `all_day_mode == notify` and no rule with `0` days**      | `all_day_reminders`               | `missed_requires_day0_reminder`                  |
| **`timed_mode == ignore` and `all_day_mode == ignore`** (`all_day` step only) | `all_day_mode`                    | `nothing_to_notify`                              |
| expiry text unreadable, empty, a bare number, or signed (9.2)                 | the expiry field                  | `invalid_duration` (no placeholder)              |
| expiry value outside `EXPIRY_MINUTES_MIN..EXPIRY_MINUTES_MAX`                 | the expiry field                  | `invalid_expiry` `{min}` `{max}`                 |
| `recipients` empty (after `service_names`, revision 15)                       | `recipients`                      | `no_recipients`                                  |
| a name in both `recipients` and `fallback_recipients`                         | `fallback_recipients`             | `fallback_overlap` `{service}`                   |

Revision 15 (P1): the row `invalid_service` (a name that is not a slug) is removed with its code; see 13.4.

"The expiry field" is `expiry_minutes` or `missed_expiry_minutes` (form field names equal the stored keys). The
expiry fields are free text (no selector bound), so these two checks are the only ones. Placeholders of
`invalid_expiry`: `{min}` = `6min`, `{max}` = `7d` (`format_duration_minutes(EXPIRY_MINUTES_MIN)` /
`(EXPIRY_MINUTES_MAX)`). `invalid_duration` carries **no** placeholder (as built; the design had a `{value}`): its
message explains the format instead. A signed value such as `-1h` or `+1h` gives `invalid_duration`, never
`invalid_expiry`. The two codes are exclusive for one field: a text that cannot be read has no value to bound.

**Revision 15 (P1) supersedes the two paragraphs below** ("Recipient names" and "The existence check"): the names
come only from a selection list, so they are not normalised nor checked as slugs nor checked for existence at
submit; `validate_general` keeps `no_recipients` and `fallback_overlap` (exact names compared); the whole recipient
spec is in 13.4. The paragraphs describe the code of revisions 5 to 14, to be removed by the build.

**Recipient names (as built up to revision 14).** `models.normalize_service_name(value)` does `value.strip().lower()` then
`removeprefix("notify.")` (once). The name is **not** stripped again after the prefix is removed (the design said it
would be). `models.normalize_service_names(raw)` returns `[]` when `raw` is not a list or tuple, applies
`normalize_service_name` to `str(item)` of each item, drops blank results and duplicates (first occurrence kept,
order preserved). It never raises and never validates. It is used by both flows before validation (only its output
is stored), by `validate_general` itself, and by `NotifierConfig.from_entry` when reading the stored lists.
`validate_general` reports `invalid_service` for **every** normalised name that does not `fullmatch` the private
`_SERVICE_SLUG` (`[a-z0-9_]+`), each with its name in `{service}` (the form shows the first per field);
`fallback_overlap` is checked on normalised names, so `notify.Alice` and `alice` collide.

Consequence of the missing second strip for `"notify. foo"` [DEDUCED from the code, not run]: called directly,
`validate_general` normalises it to `" foo"` and reports `invalid_service`. In the flows the names are normalised
once by the flow (giving `" foo"`) and once more inside `validate_general` (giving `"foo"`, a valid slug), so no
`invalid_service` is raised; the existence check then looks up `" foo"`, which is never a service, and the form
shows `unknown_service` with `{service}` = `" foo"`. Either way the name is refused and nothing is stored. See
section 23.3. The slug pattern is our
choice: HA service names of `notify` are object ids built by `slugify` (lowercase, digits, `_`) [DEDUCED, not checked
against every notify platform]; a name with a space, a dot, a dash or an accent is refused before the existence check
rather than producing an `unknown_service` that would be harder to understand. Order of checks per field:
`no_recipients`, `invalid_service`, `fallback_overlap`, then (HA side) `unknown_service`.

The existence check (up to revision 14) is HA-side, in `config_flow.py` (`_general_errors`). As built it does **not** use
`hass.services.has_service`: a name exists when it is in `sender.available_notify_services(hass)`, the sorted
`notify` services minus `EXCLUDED_NOTIFY_SERVICES`. So `send_message` typed by hand is refused as `unknown_service`
even though the service exists (it needs an entity target, section 3). Error `unknown_service` `{service}` on the
field, one per unknown name, appended **after** the pure errors so that for one field `no_recipients`,
`invalid_service` and `fallback_overlap` win. In the options flow, names already stored in either list (the union of
`recipients` and `fallback_recipients` of the effective options) are not checked (owner decision, section 13). Since
a form error can carry only one code per field, the first error per field wins; placeholders are merged into
`description_placeholders`.

**The missed-notice rule (owner).** A notice can only ever come from `o0`/`d0` expiring. So with `missed_enabled =
True` the form refuses a configuration without `0` in `reminders` when timed events are notified, and without `0`
days in `all_day_reminders` when all-day events are notified. The requirement applies only to the kinds that are
notified (owner decision O5). With `missed_enabled = False` no notice is ever created and the `0` entries are
optional. `missed_enabled` is a new option not in the plan, kept by the owner with default `True` (decision Q2).

`missed_requires_start_reminder` / `missed_requires_day0_reminder` are added only when the field produced at least
one valid rule (otherwise the field already carries `no_reminders` or a line error).

**Revision 14 (spec, 9.4) changes this table and the two paragraphs above, on the form side only:** the `0` entry is
no longer typed in the list but set by a checkbox and its text (`start_reminder` / `start_text`,
`same_day_reminder` / `same_day_text`). A duration of 0 in the list gives `start_in_list` / `same_day_in_list`; the
two `missed_requires_*` errors move from the list field to the checkbox and are raised whenever the box is not
ticked (no longer "only when the field produced a valid rule"); `no_reminders` counts the ticked box; the text
checks of the box go on its text field. The rows above for the list stay valid for its non-zero items. The stored
shape and the rule itself ("a notified kind needs its start entry when missed notices are on") are unchanged.

**An ignored kind (as built, owner decision O4).** When `timed_mode == ignore`, `reminders` is not validated
at all (no error of any code on that field); the options flow (`_timed_options`) stores it only if
`parse_reminders` accepts it (revision 11; was `parse_reminder_lines`), else it keeps the effective timed
rules (stored, or language defaults). An empty or absent list raises `no_reminders` in `parse_reminders`, so it
also keeps the effective rules (as built; the revision 11 spec said `[]` would be stored).
`all_day_reminders` behaves the same way when `all_day_mode == ignore` (`_all_day_options`). The two
`*_ignored_log` booleans are always stored as submitted (`False` when absent), whatever the mode; they are only
read when their kind is ignored.

**Both kinds ignored (owner decision O5; placement as built, O-c closed).** Refused with `nothing_to_notify` on the
field `all_day_mode`, on the `all_day` step only, against the `timed_mode` submitted on the `reminders` step just
before (`validate_all_day(..., timed_mode)`). The timed page cannot know yet what the all-day page will say, and a
form cannot send the user back a step, so the error is raised where it can still be fixed. The translated message
("Timed events and all-day events are both ignored, so nothing would be notified. Notify at least one of them.")
does not mention restarting the flow; the user switches all-day events to `notify`, or cancels and starts again to
notify timed events.

**Revision 13 (options flow menu, spec).** The pages of the options flow can now be edited in any order (13.2), so
the two cross-page rules above can no longer rely on "the timed page comes before the all-day page". They are
checked on **every** page against the values of the other pages, and once more at save, by the pure functions of
9.3. `nothing_to_notify` can now also appear on the `reminders` step (field `timed_mode`), and a new code
`missed_requires_zero_reminders` appears on the general step (field `missed_enabled`). The paragraph "Both kinds
ignored" above describes the code before revision 13.

### 9.1 Duration syntax of reminder lines (revisions 6 and 7)

Owner decisions after PR #1 and their follow-up (`CLAUDE.md`, "Owner decisions on the duration syntax of reminder
lines"). Status: the reading, bounds, duplicates and display below are **as built** in `validation.py` [VERIFIED by
reading the source, not run], except the two points marked **spec (revision 7)**, which the developer is adding
while this is written: two-digit minutes after `h`, and `j` as a synonym of `d`. The whole syntax lives in
`_split_sign`, the two pattern lists and the four public functions `parse_duration_minutes`, `parse_days`,
`format_duration_minutes`, `format_days`, so it is cheap to change; stored options, `step_id` (`o{minutes}`,
`d{days}`), planner and catch-up are unchanged.

**Revision 11, built (revision 12).** Everything in this section still applies; only the container changed: the
"left part of a line" is now the **duration field of one list item** (`offset` or `days`), and the text is the
item's `text` field (no `|` split). `_parse_pair` replaces `_parse_line` (item grammar in section 9);
`format_reminders` / `format_all_day_reminders` replace `format_reminder_lines` / `format_all_day_lines` and use
the same compact display. Where this section says "line", read "item".

**How an item uses them** (`_RuleSyntax`, frozen dataclass, private): `field_name`, `item_key` (`ITEM_OFFSET` or
`ITEM_DAYS`), `bounds` (min, max), `codes` (out-of-bounds code, duplicate code), `parse`
(`Callable[[str], int | None]`) and `display` (`Callable[[int], str]`). Two module-level instances:
`_TIMED_SYNTAX = _RuleSyntax(CONF_REMINDERS, ITEM_OFFSET, (OFFSET_MIN, OFFSET_MAX), (invalid_offset,
duplicate_offset), parse_duration_minutes, format_duration_minutes)` and `_ALL_DAY_SYNTAX =
_RuleSyntax(CONF_ALL_DAY_REMINDERS, ITEM_DAYS, (DAYS_MIN, DAYS_MAX), (invalid_days, duplicate_days), parse_days,
format_days)`. `_parse_pair` calls `parse` on the duration; `None` → `invalid_line` `{line}` (9); then bounds
(`{value}` = `display(number)`), then duplicates against the numbers already seen (same `{value}`), then the text
checks. An item refused for bounds or duplicate is not added to the seen set.

**Reading the left part of a `reminders` line** (`parse_duration_minutes`):

1. `_split_sign`: remove **every** whitespace character (`"".join(text.split())`, so `4 h 35` and `- 15 min` work;
   side effect, accepted: `1 5` reads as `15`), lowercase.
2. Still in `_split_sign`, read an optional sign: a leading `-` = before the start; a leading `+` (removed once) or
   no sign = after the start (`+` is accepted as an explicit "after", e.g. `+30`). One sign at most:
   `--15`, `+-15`, `-+15` leave a sign in the rest, which matches no pattern → `invalid_line`. The sign applies to
   the whole duration: `-1d12h` = −(1440 + 720) = −2160. `-0` = `0`.
3. Try `_DURATION_PATTERNS` **in this order** on the rest, `fullmatch` only. The first that matches gives the value
   from its named groups `d`, `h`, `m` (absent group = 0); if none matches (or the rest is empty), `None` →
   `invalid_line`.

| order | pattern in `_DURATION_PATTERNS` (after sign, lowercase, no spaces)                    | meaning                                                                    | examples                                                     |
| ----- | ------------------------------------------------------------------------------------- | -------------------------------------------------------------------------- | ------------------------------------------------------------ |
| 1     | `(?P<m>[0-9]{1,18})`                                                                  | bare number = minutes                                                      | `15`, `0`, `90`                                              |
| 2     | `(?=[0-9])(?:(?P<d>[0-9]{1,18})d)?(?:(?P<h>[0-9]{1,18})h)?(?:(?P<m>[0-9]{1,18})min)?` | days, hours, minutes; each unit at most once, in the order `d`, `h`, `min` | `15min`, `2h`, `6d`, `1d2h`, `1d30min`, `4h35min`, `0h15min` |
| 3     | `(?:(?P<d>[0-9]{1,18})d)?(?P<h>[0-9]{1,18})h(?P<m>[0-9]{1,18})`                       | hours followed by **bare** minutes                                         | `4h35`, `4h5`, `0h15`, `1d2h30`                              |

The lookahead `(?=[0-9])` of pattern 2 refuses the empty string (every group is optional). Every number is capped at
18 digits so that `int` never meets Python's digit limit; a 19-digit number therefore gives `invalid_line`, not
`invalid_offset` (accepted: far beyond the bounds anyway).

Value in minutes = `d × 1440 + h × 60 + m`, then the sign. A bare trailing number counts as minutes **only right
after `h`** (pattern 3); everywhere else minutes need `min` (`1d30` → `invalid_line`, write `1d30min` or `1d0h30`).
Units accepted: `d` (and `j`, below), `h`, `min` only (`15m`, `15mn`, `1.5h`, `1,5h` → `invalid_line`). Units out of
order (`30min2h`) or repeated (`1h1h`) → `invalid_line`. Leading zeros are accepted (`0h15`, `007`). A unit part is
not range-checked on its own (`25h` = 1500, `4h75` = 315): only the total is.

**`j` as a synonym of `d` — spec (revision 7).** `j` (jour) is accepted wherever `d` is, in both fields: `6j`,
`-6 J`, `1j2h`, `1j2h30`, `1j30min`, `2j` (all-day). It gives the same value as `d`, so `6d` and `6j` are
duplicates. The display always writes `d`. Implementation left to the developer, two equivalent ways: a class
`[dj]` in place of `d` in pattern 2, pattern 3 and the second `_DAYS_PATTERNS` entry, or `rest.replace("j", "d")`
at the end of `_split_sign` (safe: no other unit contains `j`, and a stray `j` elsewhere still matches nothing).
Either way the `{line}` placeholder of `invalid_line` shows the duration as typed. As built: the class `[dj]`.

**Bounds and duplicates on the value in minutes.** The total must lie in `OFFSET_MIN..OFFSET_MAX` (−10080..10080,
i.e. `-7d` to `7d`, owner decision B1), else `invalid_offset`. Duplicates are detected on the value in minutes, so two spellings of
the same moment collide: `15min` and `0h15`, `90` and `1h30`, `1d` and `24h`, `6d` and `6j` → `duplicate_offset`.
Placeholder `{value}` of `invalid_offset` / `duplicate_offset`: the compact display of the value
(`format_duration_minutes`), so the user sees one spelling for colliding lines (23.4, S1e).

**All-day field** (`parse_days`): same `_split_sign` (whitespace removed, lowercase, optional sign), then
`_DAYS_PATTERNS` in order, fullmatch: `(?P<d>[0-9]{1,18})` (bare number = days), then
`(?P<d>[0-9]{1,18})d` (`j` too, revision 7). Hours and minutes are refused: `1d2h`, `12h`, `30min` →
`invalid_line`. The value must lie in `DAYS_MIN..DAYS_MAX` (0..7, owner decision B1), else `invalid_days` (so `-1` and `-1d` give
`invalid_days`, not `invalid_line`). Duplicates on the value in days (`1`, `1d`, `1j` → `duplicate_days`).

**Compact display** (`format_duration_minutes`, used by `format_reminders` (revision 11) to pre-fill the form from the stored
integers, and as `display` for `{value}`): `0` → `0`; otherwise sign `-` only when negative (never `+`), then the
largest exact units of the absolute value `a`: `d, rest = divmod(a, 1440)`, `h, m = divmod(rest, 60)`; write `{d}d`
if `d`, `{h}h` if `h`, and the minutes if `m`: **bare** right after an hours part, with `min` otherwise (`-15min`,
`1d30min`). **Spec (revision 7, owner):** bare minutes after `h` are written on **two digits** (`4h05`, `1h05`,
`1d2h05`; `4h35` unchanged), i.e. `f"{m:02d}"` when `h` is non-zero; the code may still write `4h5` until the
developer's fix lands. Days are always written `d`, never `j`. `format_days`: `0` → `0`, else `{n}d` (`2d`; `-1d`
only for an out-of-bounds `{value}`). Every displayed value parses back to the same integer (round trip; `4h05`
reads through pattern 3 as 245), so saving an untouched form changes nothing (and `strip_defaults` still drops the
default lists, 4.4).

Examples (`reminders`; value in minutes as stored and as used in `step_id`):

| typed                                                     | value (min) | displayed | note                              |
| --------------------------------------------------------- | ----------- | --------- | --------------------------------- |
| `-15`, `-15 min`, `- 15min`                               | −15         | `-15min`  | bare number = minutes             |
| `15min`, `+15`, `0h15`                                    | 15          | `15min`   |                                   |
| `0`, `-0`, `0min`                                         | 0           | `0`       | the start step `o0`               |
| `90`, `1h30`, `1 h 30 min`                                | 90          | `1h30`    |                                   |
| `2h`, `2 h`, `120`                                        | 120         | `2h`      |                                   |
| `4h35`, `4 h 35`, `4h35min`                               | 275         | `4h35`    |                                   |
| `4h5`, `4h05`, `4h5min`                                   | 245         | `4h05`    | two digits after `h` (rev. 7)     |
| `4h75`, `5h15`                                            | 315         | `5h15`    | unit parts not range-checked      |
| `-6d`, `-6 d`, `-6j`, `-6 J`                              | −8640       | `-6d`     | `j` = `d` (rev. 7)                |
| `1d`, `1j`, `24h`, `1440`                                 | 1440        | `1d`      | display always `d`                |
| `25h`, `1d1h`, `1j1h`                                     | 1500        | `1d1h`    | largest exact units               |
| `1d30min`, `1d0h30`                                       | 1470        | `1d30min` | `min` needed when no `h` precedes |
| `1d2h30`, `1 d 2 h 30`, `1j2h30`                          | 1590        | `1d2h30`  |                                   |
| `1d2h5`, `1d2h05`                                         | 1565        | `1d2h05`  | two digits after `h` (rev. 7)     |
| `-1d12h`                                                  | −2160       | `-1d12h`  | sign covers the whole duration    |
| `-7d`, `-7j`, `-168h`, `-10080`                           | −10080      | `-7d`     | lower bound                       |
| `7d`, `168h`, `10080`                                     | 10080       | `7d`      | upper bound                       |
| `-7d1min`, `-10081`                                       | −10081      | `-7d1min` | `invalid_offset`, as `{value}`    |
| `7d1min`, `10081`                                         | 10081       | `7d1min`  | `invalid_offset`, as `{value}`    |
| `-8d`, `8d`, `-28d`                                       | —           | —         | `invalid_offset`                  |
| `1d30`, `15m`, `15mn`, `1.5h`, `30min2h`, `--15`, (empty) | —           | —         | `invalid_line`                    |

All-day examples: `1` / `1d` / `1 d` / `1j` / `1 J` → 1 → `1d`; `0` / `0d` / `0j` → 0 → `0`; `2d` → `2d`; `7` / `7d` → 7 → `7d` (upper bound); `8`, `8d`, `61` →
`invalid_days` (`{value}` `8d`, `61d`); `1d2h`, `1j2h`, `12h` → `invalid_line`.

### 9.2 Expiry durations (as built, owner decisions O1 and O2)

`expiry_minutes` and `missed_expiry_minutes` are text fields of the `init` step (same names as the stored keys).
`parse_expiry_minutes(text: object) -> int | None`, as built:

1. Anything but a `str` → `None`.
2. Every whitespace removed (`"".join(text.split())`). Empty → `None`.
3. All digits (a bare number) → `None`: a unit is required here, unlike the reminder lines, so `30` is refused
   rather than read as 30 minutes or 30 hours.
4. A leading `-` or `+` → `None`: a lifetime is never negative nor "after" anything, so a signed value gives
   `invalid_duration`, never `invalid_expiry`.
5. Otherwise `parse_duration_minutes` (9.1: lowercase, patterns in order, `j` read as `d`) gives the value in
   minutes (`15min`, `2h`, `1h30`, `1d`, `1j`, `1d12h`, `4h05`); no match → `None`.

`None` → `invalid_duration` (no placeholder). A value outside `EXPIRY_MINUTES_MIN..EXPIRY_MINUTES_MAX` →
`invalid_expiry` (so `0min`, `5min` and `7d1min` read fine and are refused for bounds; `1d` and `7d` are accepted;
`6min` is the minimum). The flow (`_general_options`) stores the integer; the form shows it back with
`format_duration_minutes` through `config_flow._expiry_texts` (`30` → `30min`, `1440` → `1d`, `90` → `1h30`,
`10080` → `7d`; a stored value that is not an `int` shows the default). Every stored value is ≥ 6, so its display
always carries a unit and parses back to the same integer (round trip).

| typed                             | result              |
| --------------------------------- | ------------------- |
| `30min`, `30 min`, `30MIN`        | 30 → shown `30min`  |
| `2h`, `2 h`, `120min`             | 120 → shown `2h`    |
| `1h30`, `1 h 30`, `90min`         | 90 → shown `1h30`   |
| `1d`, `1j`, `24h`, `1 D`          | 1440 → shown `1d`   |
| `6min`                            | 6 (lower bound)     |
| `7d`, `168h`                      | 10080 (upper bound) |
| `5min`, `0min`, `7d1min`, `8d`    | `invalid_expiry`    |
| `30`, `0.5`, `1.5h`, `-1h`, `+1h` | `invalid_duration`  |
| `1d30`, `15m`, empty              | `invalid_duration`  |

### 9.3 Cross-page rules (revision 13, spec)

Two rules span several pages of the options flow:

- **R-missed.** With `missed_enabled` on, each **notified** kind needs its start entry: a timed rule at offset `0`
  when `timed_mode == notify`, an all-day rule at `0` days when `all_day_mode == notify` (owner rules Q2, O5).
- **R-nothing.** `timed_mode` and `all_day_mode` must not both be `ignore` (O5).

`missed_enabled` is on the general page, `timed_mode` and the timed rules on `reminders`, `all_day_mode` and the
all-day rules on `all_day`. With a menu, the user can edit them in any order, so each page checks the rules against
the **effective** values of the others: `{**current, **pending}` in the flow (13.2), i.e. what the other pages
already accepted in this flow, else what the entry stores, else the defaults.

Changes to `validation.py` (pure, no Home Assistant import, unchanged rule: errors are `FieldError`s):

```python
ERROR_MISSED_REQUIRES_ZERO: Final = "missed_requires_zero_reminders"   # new, in __all__

def validate_timed(user_input: Mapping[str, Any], missed_enabled: bool,
                   all_day_mode: KindMode) -> list[FieldError]: ...
    # new third parameter, symmetric with validate_all_day: when timed_mode is not notify, returns
    # [FieldError(CONF_TIMED_MODE, ERROR_NOTHING_TO_NOTIFY)] if all_day_mode is not notify either, else [].
    # When notified: unchanged (item checks, no_reminders, missed_requires_start_reminder).
def validate_all_day(user_input: Mapping[str, Any], missed_enabled: bool,
                     timed_mode: KindMode) -> list[FieldError]: ...   # unchanged
def validate_missed_enabled(options: Mapping[str, Any]) -> list[FieldError]: ...
    # general page. `options` = effective options in STORED shape (rules with int offsets / days), with the
    # general page's submitted values already applied. Returns [FieldError(CONF_MISSED_ENABLED,
    # ERROR_MISSED_REQUIRES_ZERO)] (one error at most, no placeholder) when missed_enabled is on and a notified kind
    # has no start entry (R-missed); else [].
def validate_combination(options: Mapping[str, Any]) -> list[FieldError]: ...
    # save. Same stored-shape input. Returns, in this order:
    #   FieldError(CONF_ALL_DAY_MODE, ERROR_NOTHING_TO_NOTIFY)          if both modes are not notify   (R-nothing)
    #   FieldError(CONF_REMINDERS, ERROR_MISSED_REQUIRES_START)          if R-missed fails for timed
    #   FieldError(CONF_ALL_DAY_REMINDERS, ERROR_MISSED_REQUIRES_DAY0)   if R-missed fails for all-day
    # [] when the combination is valid.
# private helper shared by the two: _has_start_entry(rules: object, item_key: str) -> bool
#   True when `rules` is a list holding a Mapping whose `item_key` value is the int 0. A bool is NOT 0 here
#   (`False == 0` is True in Python, so test `type(value) is int` or exclude bool explicitly); anything malformed
#   counts as absent.
```

Reading the stored shape: modes through `options.get(CONF_TIMED_MODE, DEFAULT_TIMED_MODE)` compared with
`KindMode.NOTIFY` (a stored `str` equals the `StrEnum` member); `missed_enabled` through `bool(options.get(
CONF_MISSED_ENABLED, DEFAULT_MISSED_ENABLED))`; rules through `options.get(CONF_REMINDERS)` /
`options.get(CONF_ALL_DAY_REMINDERS)` with `ITEM_OFFSET` / `ITEM_DAYS`. The flow always passes complete effective
options (defaults included), so the defaults in `get` only matter for direct calls in tests.

**Where each rule is checked** (the flow side is in 13.2):

| page submitted | R-missed                                                                                                                 | R-nothing                                                                                           |
| -------------- | ------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------- |
| `general`      | `validate_missed_enabled(effective + submitted)` → `missed_requires_zero_reminders` on `missed_enabled`                  | not touched by this page                                                                            |
| `reminders`    | `validate_timed(..., missed_enabled = effective)` → `missed_requires_start_reminder` on `reminders` (unchanged)          | `validate_timed(..., all_day_mode = effective)` → `nothing_to_notify` on `timed_mode` (new)         |
| `all_day`      | `validate_all_day(..., missed_enabled = effective)` → `missed_requires_day0_reminder` on `all_day_reminders` (unchanged) | `validate_all_day(..., timed_mode = effective)` → `nothing_to_notify` on `all_day_mode` (unchanged) |
| `texts`        | —                                                                                                                        | —                                                                                                   |
| `save`         | `validate_combination(merged)`, see 13.2                                                                                 | same                                                                                                |

**Invariant** [DEDUCED from the table]: if the effective options are valid when the flow opens, every accepted page
keeps them valid, because each page checks both rules against everything it can change. So the check at save only
fires when the entry was already invalid when the flow opened (options edited by hand in `.storage`, or written by
a development build). It is kept because it costs one pure call and it is what guarantees that an invalid
combination is **never** saved, whatever the entry held before.

Consequence for the user, accepted by design and listed in 23.7 (M-c): the order of edits matters in one case. To
turn missed notices on when a notified kind has no `0` entry, the user first adds the `0` entry on its reminders page
(accepted, since missed notices are still off), then turns missed notices on. To go from "timed ignored, all-day
notified" to the reverse, the user first sets timed events to notify, then all-day events to ignore. Each error
message says what to do first (18).

**Revision 14 (spec, 9.4):** in the table above, the R-missed errors of the `reminders` and `all_day` pages move to
the checkbox fields (`missed_requires_start_reminder` on `start_reminder`, `missed_requires_day0_reminder` on
`same_day_reminder`), and `validate_combination` returns them on those same fields instead of `reminders` /
`all_day_reminders`. "Adds the `0` entry" above reads "ticks the start reminder box". `validate_missed_enabled` and
R-nothing are unchanged.

### 9.4 Start reminder outside the list (revision 14, spec)

Owner decision Z1 (23.8). The stored rules keep the start entry (`{"offset": 0, ...}` in `reminders`,
`{"days": 0, ...}` in `all_day_reminders`); only what the form shows and submits changes. Everything stays in the
pure `validation.py` (no Home Assistant import).

**Form-only field names** (`const.py`, new; they are form fields, **never** stored keys, so they are not in
`default_options` and `save` never sees them):

```python
FORM_START_REMINDER: Final = "start_reminder"        # timed page, BooleanSelector
FORM_START_TEXT: Final = "start_text"                # timed page, TextSelector multiline
FORM_SAME_DAY_REMINDER: Final = "same_day_reminder"  # all-day page, BooleanSelector
FORM_SAME_DAY_TEXT: Final = "same_day_text"          # all-day page, TextSelector multiline
```

Why these names: "start" is the word the planner and the docs already use for `o0` (`Step.is_start`, "start step");
for an all-day event "start" would read as "at midnight", while the reminder is sent on the first day at
`all_day_time`, so "same day" (French "le jour même", the owner's words). The existing codes
`missed_requires_day0_reminder` keep their name (codes are internal; only their messages change).

**New error codes** (public constants, in `__all__`):

```python
ERROR_START_IN_LIST: Final = "start_in_list"        # a timed list item whose duration is 0
ERROR_SAME_DAY_IN_LIST: Final = "same_day_in_list"  # an all-day list item whose days are 0
```

No placeholder for either (the message names the checkbox; the list field already shows which items are there).

**`_RuleSyntax` gains four attributes** (private, frozen dataclass; one place per kind):

| attribute      | `_TIMED_SYNTAX`               | `_ALL_DAY_SYNTAX`            |
| -------------- | ----------------------------- | ---------------------------- |
| `box_field`    | `FORM_START_REMINDER`         | `FORM_SAME_DAY_REMINDER`     |
| `text_field`   | `FORM_START_TEXT`             | `FORM_SAME_DAY_TEXT`         |
| `in_list_code` | `ERROR_START_IN_LIST`         | `ERROR_SAME_DAY_IN_LIST`     |
| `missed_code`  | `ERROR_MISSED_REQUIRES_START` | `ERROR_MISSED_REQUIRES_DAY0` |

**Reading a page** (replaces the item-only reading of 9; the item grammar of 9 is unchanged except step 4b):

1. `_parse_pair(left, text, syntax, seen)`: after `syntax.parse(left)` (unreadable → `invalid_line`), **new step
   4b**: `number == 0` → `FieldError(syntax.field_name, syntax.in_list_code)`, the item is refused, its text is not
   checked and 0 is not added to `seen`. Every spelling of 0 is caught because the check is on the value: `0`, `-0`,
   `+0`, `0min`, `0h`, `0h0`, `0d`, `0j` (timed); `0`, `0d`, `0j`, `-0` (all-day). It runs **before** the bounds
   check, so an all-day `0` never gives `invalid_days`. Then bounds, duplicates and text checks as before.
2. `_parse_items(items, syntax)` no longer adds `no_reminders` (moved to step 4).
3. `_start_text(user_input, syntax) -> str | None` (private): `None` when `user_input.get(syntax.box_field)` is not
   truthy (absent, `False`, `None`: box not ticked); otherwise `str(user_input.get(syntax.text_field) or "")` (an
   absent text reads as `""`).
4. `_page_pairs(user_input, syntax) -> tuple[list[tuple[int, str]], list[FieldError]]` (private): `pairs, errors =
_parse_items(user_input.get(syntax.field_name), syntax)`; if the box is ticked, `text = start_text.strip()`,
   `errors += _text_errors(syntax.text_field, text, KNOWN_MARKERS)` (`empty_text`, `text_too_long {max}`,
   `unknown_marker {marker}`, `invalid_template`, on the **text field**), and when that is empty `pairs.append((0,
text))`. Finally, when `pairs` is empty **and** `errors` is empty → `FieldError(syntax.field_name,
ERROR_NO_REMINDERS)` (on the list field, as before). The `(0, text)` pair cannot collide with a list item (0 is
   refused in the list), so no duplicate check is needed for it.
5. `_timed_rules(user_input)` / `_all_day_rules(user_input)` take the **page input** (a mapping) instead of the list
   value, call `_page_pairs` and sort as before (offsets ascending, so `0` sits between the negative and the
   positive offsets; days descending, so `0` is last).

**Public functions** (pure; the item-only `parse_reminders` / `parse_all_day_reminders` are **replaced**, no alias,
owner rule O6; their only caller is `config_flow.py` [VERIFIED by reading `config_flow.py` imports; the developer
checks with a search that nothing else imports them]):

```python
def parse_timed_page(user_input: Mapping[str, Any]) -> list[ReminderRule]: ...
    # reads `reminders` (list items), `start_reminder` and `start_text`; offsets ascending, the 0 rule included
    # when the box is ticked; raises OptionsInvalid with every error of steps 1-4
def parse_all_day_page(user_input: Mapping[str, Any]) -> list[AllDayRule]: ...
    # reads `all_day_reminders`, `same_day_reminder`, `same_day_text`; days descending
def format_reminders(rules: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]: ...
    # CHANGED: the list items WITHOUT the offset-0 rule (defaults -> [{"offset": "-15min", "text": ...}])
def format_all_day_reminders(rules: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]: ...
    # CHANGED: WITHOUT the 0-days rule (defaults -> [{"days": "1d", "text": ...}])
def start_rule_text(rules: object, item_key: str) -> str | None: ...
    # NEW: the text of the stored start rule (a Mapping whose `item_key` value is the int 0, not a bool, and whose
    # `text` is a str); None when there is none. Replaces the body of _has_start_entry, which becomes
    # `start_rule_text(rules, item_key) is not None`, so the form and the cross checks agree on what "present" is.
def validate_timed(user_input: Mapping[str, Any], missed_enabled: bool, all_day_mode: KindMode) -> list[FieldError]: ...
def validate_all_day(user_input: Mapping[str, Any], missed_enabled: bool, timed_mode: KindMode) -> list[FieldError]: ...
    # signatures unchanged; when the kind is notified: errors of _page_pairs, then, when missed_enabled and the box
    # is NOT ticked, FieldError(syntax.box_field, syntax.missed_code). Ignored kind: unchanged (nothing validated,
    # nothing_to_notify on the mode field when both are ignored).
def validate_combination(options: Mapping[str, Any]) -> list[FieldError]: ...
    # same order; the two R-missed errors are now on FORM_START_REMINDER / FORM_SAME_DAY_REMINDER
def validate_missed_enabled(options: Mapping[str, Any]) -> list[FieldError]: ...   # unchanged
```

`format_days(0)` / `format_duration_minutes(0)` still return `"0"` (used for `{value}` and by the round trip); they
are simply no longer reached for the list pre-fill. `parse_duration_minutes("0")` still returns 0: the refusal is a
page rule, not a syntax rule, so the syntax functions and their tests are untouched.

**Errors of a reminder page, revision 14** (check → field: code; first error per field wins, as before):

- List item with a duration of 0, any spelling → `reminders`: `start_in_list` (no placeholder).
- List item with 0 days, any spelling → `all_day_reminders`: `same_day_in_list` (no placeholder).
- Box ticked, text empty after `strip()` → `start_text` / `same_day_text`: `empty_text`.
- Box ticked, text longer than `TEXT_MAX_LEN` → same field: `text_too_long` `{max}`.
- Box ticked, template error (`{missed_by}` included) → same field: `unknown_marker` `{marker}` / `invalid_template`.
- No valid list item, box not ticked, no other error on the page → `reminders` / `all_day_reminders`:
  `no_reminders`.
- Kind notified, `missed_enabled` on, box not ticked → `start_reminder`: `missed_requires_start_reminder`; all-day
  → `same_day_reminder`: `missed_requires_day0_reminder`.
- Every other list item error is unchanged (9): `invalid_line` `{line}`, `invalid_offset` / `invalid_days`
  `{value}`, `duplicate_offset` / `duplicate_days` `{value}`, the text codes, all on the list field.

Notes:

- The box text is checked **only when the box is ticked**. Unticked, the text field is ignored (not validated, not
  stored); a blank or invalid text there is no error.
- `no_reminders` and `missed_requires_*` can now appear together (unticked box, empty list, missed notices on): two
  fields, two messages, both true. Before revision 14 the missed error waited for a valid rule; it no longer needs
  to, since its field is the box.
- `invalid_days` can no longer be reached with 0; in the list the accepted days are 1 to 7 (`DAYS_MIN` stays 0: it
  bounds the stored rules, which include the box entry). Its message says "1 to 7" (18).
- An ignored kind: the page is not validated (unchanged). The flow stores the page only if `parse_timed_page` /
  `parse_all_day_page` accepts it **as a whole** (list and box), else it keeps the effective rules (13.3). So on an
  ignored page a `0` in the list, a ticked box with an empty text, or an unticked box with an empty list all keep the
  previous rules silently, as an unreadable item already did.

## 10. Catch-up, expiry and notices (`catchup.py`, pure)

```python
class TransitionKind(StrEnum):
    ADDED = "added"; CANCELLED = "cancelled"; SUPERSEDED = "superseded"; EXPIRED = "expired"
    NOTICE_CREATED = "notice_created"; NOTICE_EXPIRED = "notice_expired"; NOTICE_DROPPED = "notice_dropped"
    SENT = "sent"; FAILED = "failed"

@dataclass(frozen=True, slots=True)
class Transition:
    kind: TransitionKind
    event_key: str; step_id: str; recipient: str
    event_name: str
    is_notice: bool = False
    attempts: int = 0
    error: str | None = None

@dataclass(frozen=True, slots=True)
class Delivery:
    recipient: str
    step_keys: tuple[ItemKey, ...]      # pending items, ordered by notify_at
    notice_keys: tuple[ItemKey, ...]    # missed notices

@dataclass(frozen=True, slots=True)
class SendResult:
    ok: bool
    error: str | None = None            # truncated to STATE_MAX_LEN

def apply_config(state: NotifierState, config: NotifierConfig) -> None: ...
    # revision 17 (13.6): also drops every pending item and every notice (own and fallback) whose stored event copy
    # is hidden: config.titles.is_hidden(item.event.summary). No ledger entry, no transition, as for the other drops.
def reconcile(state: NotifierState, steps: Sequence[Step] | None, window: ReadWindow | None,
              config: NotifierConfig, now: datetime) -> list[Transition]: ...
def select_deliveries(state: NotifierState, config: NotifierConfig, now: datetime) -> list[Delivery]: ...
def apply_result(state: NotifierState, delivery: Delivery, result: SendResult,
                 now: datetime) -> list[Transition]: ...
    # revision 15 (K1): the `config` parameter is removed (it served only the catch-up mode); same for the private
    # _apply_success(state, delivery, now) and _after_step_sent(state, sent, now)
def purge_ledger(state: NotifierState, now: datetime) -> None: ...
def clear_queue(state: NotifierState, config: NotifierConfig, now: datetime) -> int: ...
def forget(state: NotifierState, event_key: str, step_id: str, recipient: str | None) -> int: ...
```

Definitions, per recipient `R` and event `E`:

- _due_: `notify_at <= now < expire_at`.
- _delivered later_: the ledger has `SENT` for `(E, s', R)` with `notify_at(s') > notify_at(s)`.
- _held_: a pending item that is due but not the latest due pending item of `(E, R)` (always, since revision 15;
  before, only in the `latest_only` mode).

### 10.1 `reconcile` (called every pass)

With `steps` (read succeeded), for every step `s` of every event, for every `R` in `recipients`:

1. Key `k = (E, s, R)`. If `k` is in `pending`: refresh its `event` copy and `expire_at` from `s` (picks up title,
   description and expiry changes); continue.
2. If `k` is in the ledger:
   - outcome `CANCELLED` (the event had vanished from a successful read, or its rule was removed) and `s` is **due**
     → the ledger entry is removed and processing falls through to 3 (the event is back, the step is re-queued;
     decision F3). A `CANCELLED` step that is no longer due stays in the ledger and is ignored: it gets no `EXPIRED`
     entry and no notice (it was not "unseen during an outage", it was absent) [DEDUCED, consistent with the plan's
     "late events" rule].
   - any other outcome (`SENT`, `SUPERSEDED`, `EXPIRED`, `DISMISSED`) → continue. `DISMISSED` is what `clear_queue`
     writes (16), so a step cleared on purpose is never re-queued by a later read (decision F3).
3. If `s` is due:
   - _delivered later_ → ledger `SUPERSEDED`, transition `SUPERSEDED`, not added (unconditional since revision 15).
   - else add a `PendingItem(created_at=now)`, transition `ADDED`.
4. If `now >= expire_at(s)` (expired, never seen) and `state.last_scan_at is not None` and
   `notify_at(s) > state.last_scan_at` (it became due while no successful pass could see it: an HA outage or a
   calendar outage):
   - ledger `EXPIRED`, transition `EXPIRED`;
   - if `is_start_step(s)` and `missed_enabled` and not _delivered later_ → create notices (10.4).
   - Steps already expired at the first ever pass (`last_scan_at is None`) or created late in the calendar
     (`notify_at <= last_scan_at`) are ignored, as the plan says for late events.

Then, still only when `steps` is given: every pending item whose `(E, s)` is not among the computed steps **and**
whose event `window.covers(item.event)` → removed, ledger `CANCELLED`, transition `CANCELLED` (deleted or moved event,
or rule removed from the config). The `CANCELLED` entry only records the fact; it does not block re-queueing (rule 2).
A flapping provider (event missing from one read, back at the next) therefore costs at most one minute of delay, and
the re-added item starts again at `attempts = 0` [DEDUCED]. Notices are never cancelled by calendar changes (their
event may legitimately be outside the window).

Always (also when `steps is None`):

5. **Step expiry.** Every pending item with `now >= expire_at` → removed, ledger `EXPIRED`, transition `EXPIRED`; if
   `is_start_step` and `missed_enabled` and not _delivered later_ → notices (10.4). Held items expire the same way: a
   held `o0` whose later step was never delivered **does** produce a notice (see 10.2).
6. **Notice expiry.** Every notice with `now >= expire_at` → removed, warning logged, transition `NOTICE_EXPIRED`.

### 10.2 Catch-up (`select_deliveries`)

- The only behaviour since revision 15 (K1; it was the default mode `latest_only`): for each `(E, R)`, among due
  pending items only the one with the greatest `notify_at` is attempted; the earlier due ones are _held_ (not sent, kept). A held item becomes `SUPERSEDED` only when a later step
  of `(E, R)` is actually delivered (10.3). This is a refinement of the plan's "superseded when a later step is due":
  marking `o0` superseded as soon as `o30` is due, then failing `o30` until it expires, would lose the event without any
  notice, which breaks the owner's start-step rule. Confirmed by the owner (decision Q4).
- (removed in revision 15: the mode `all`, which attempted every due pending item in `notify_at` order.)
- Due missed notices of `R` (`created_at <= now < expire_at`) are attempted at every pass, **except** a non-fallback
  notice `(E, s, R)` when this pass also selects a pending step `(E, s', R)` later than `s` (`_step_order`, 7): the notice
  is skipped (not attempted, not counted as a failure, stays queued). Reason: decision Q5 must hold also when the
  later step and the notice are due in the same pass — otherwise both would be sent in the same minute and the drop
  rule of 10.3 would come too late. If that step is delivered, 10.3 drops the notice; if it fails, the same skip
  applies at the next pass while the step is still selected; once the step expires undelivered, the notice is
  attempted normally. Limit: if `expiry_minutes > missed_expiry_minutes` the notice may expire while skipped
  (warning + `_expired` event, as any expired notice) [DEDUCED, acceptable]. Fallback notices are never skipped.
- Grouping into `Delivery` objects: `group = False` → one `Delivery` per step item plus one `Delivery` holding all
  notices of `R`; `group = True` → one `Delivery` per `R` with all its step items and notices.

### 10.3 `apply_result`

Success, for every item of the delivery:

- step item → removed from `pending`, ledger `SENT` (`purge_after = expire_at + LEDGER_RETENTION`), transition `SENT`,
  `state.last_success` updated. Every pending item of `(E, R)` with an earlier `notify_at` → removed, ledger
  `SUPERSEDED`, transition `SUPERSEDED` (unconditional since revision 15). A **non-fallback** notice `(E, s_n, R)` still queued is dropped,
  transition `NOTICE_DROPPED`, **only** when the delivered step is later than the notice's step
  (by `_step_order`, section 7; the recipient has now heard about the event; decision Q5). An earlier or
  unrelated step (e.g. an `o-15` re-sent by `resend`) never drops a notice. Fallback notices are kept. In practice only
  positive-offset timed steps can drop a notice: `d0` is the last all-day step, so all-day notices are never dropped.
- notice → removed, transition `SENT` (`is_notice=True`). Notices are not written to the ledger (they are keyed by the
  step ledger entry `EXPIRED`, which already prevents re-creation).

Failure: every item gets `attempts += 1`, `last_error`, `last_attempt_at = now`; `state.last_error` updated; transition
`FAILED`. It stays queued; the next pass retries (every minute, until its expiry). One recipient's failure never
touches another recipient's items (items are per recipient).

### 10.4 Notice creation

Triggered only by an `o0`/`d0` item (or never-seen step) of `(E, R)` reaching its expiry undelivered (owner rule in
`CLAUDE.md`). Other expired steps only produce an `EXPIRED` transition and a bus event. When triggered:

- `MissedNotice(recipient=R, is_fallback=False, created_at=now, expire_at=now + config.missed_expiry,
missed_by=(R,))` unless one exists for that key.
- For each `F` in `fallback_recipients`: a notice keyed `(E, s, F)` with `is_fallback=True`, same `expire_at` rule;
  if it already exists and is still queued (another recipient missed the same event in an earlier or the same pass),
  append `R` to `missed_by` instead of creating a second one. So a fallback recipient gets **one** notice per event
  and per pass in which it is still queued, immediately (next send in the same pass), and `{missed_by}` names every
  recipient who missed the start (decision Q7). A recipient that misses after the fallback notice was already
  delivered produces a new fallback notice with `missed_by=(R,)`.
- Transition `NOTICE_CREATED` for each new notice.

**Ended events (decision F8).** A notice is created even when the event has already ended at creation time (typical
after a long HA or calendar outage: an `o0` unseen during the outage, event over by the first pass). The plan's rule
is kept: the recipient still learns that it was not told. The text can say so through `{status}`, computed at send
time (`past` here, section 8); the default `missed` texts do not use it, the owner may add it. Nothing in `reconcile`
filters notices by `event_status`.

Known limit (plan): an event can stay unknown to a recipient up to the step expiry plus the notice lifetime after its
start step (default `30min` + `1d`); after that only the fallback recipients may know.

### 10.5 Ledger purge

`purge_ledger` removes entries with `now >= purge_after`. The retention (`expire_at + 8 days`) exceeds the longest
possible look-back (7-day outage cap), so a purged step can never be re-planned as new.

### 10.6 Catch-up without an option (revision 15, specification)

Owner decision K1 (23.9): "oui on conserve que le lastest" (answer to "if two reminders of one event were missed
during an outage, does `all` send two messages?": yes, and only "latest" is kept). The behaviour of the former
default `latest_only` becomes the only one; nothing about it changes (10.1 rule 3, 10.2, 10.3, decisions Q4 / Q5).

Code changes (`catchup.py`, pure; `coordinator.py`), the developer removes every branch on the mode, leaving the
latest-only code unconditional:

- `_Reconciler._plan_one`: `if self.config.catch_up == CatchUp.LATEST_ONLY and _delivered_later(self.sent, key):`
  becomes `if _delivered_later(self.sent, key):`.
- `select_deliveries`: the `if config.catch_up == CatchUp.LATEST_ONLY:` block (keep, per `(event_key, recipient)`,
  the item with the greatest `_sort_key`) runs always; `config` stays a parameter (it still serves `recipients`,
  `fallback_recipients` and `group`). Docstring: drop the sentence about `all`.
- `_after_step_sent(state, sent, now)`: the superseding loop runs always; the parameter `config` is removed (it was
  used only for the mode). `_apply_success(state, delivery, now)` and the public `apply_result(state, delivery,
result, now)` lose `config` too, since they only passed it on. The one caller, `coordinator._async_send_all`,
  calls `apply_result(self._state, delivery, result, now)`.
- Docstrings of `reconcile`, `apply_result` and `_after_step_sent`: drop "(`latest_only`)" / "With `latest_only`".
- Imports: `CatchUp` leaves `catchup.py`, `models.py`, `config_flow.py`; `CONF_CATCH_UP` and `DEFAULT_CATCH_UP`
  leave `models.py` and `config_flow.py`. `models._as_enum` stays (it reads `KindMode`).

Stored data: an entry saved before revision 15 may hold `catch_up` (`"latest_only"` or `"all"`) in its options.
`NotifierConfig.from_entry` ignores it (unknown key) and the next options save drops it (only the keys of
`default_options` are saved); no migration (O6). An entry that held `"all"` therefore switches to latest-only at
its next setup [DEDUCED from `from_entry`, no code needed]. Diagnostics show the raw options, so such a stale key may
appear there until the next save; nothing else exposes the mode (no entity attribute, no bus event field) [VERIFIED
by reading `diagnostics.py`, `coordinator.py` (`snapshot`, `_fire_events`)].

Left out: `clear_queue(state, config, now)` keeps its unused `config` parameter (`noqa: ARG001`, "kept for symmetry"),
which predates and is unrelated to this decision; removing it is a separate clean-up (23.9, K-b).

## 11. HA adapters

### 11.1 `calendar_reader.py`

```python
class CalendarReadError(Exception): ...

async def async_read_events(hass: HomeAssistant, entity_id: str, start: datetime, end: datetime,
                            tz: tzinfo) -> list[CalendarEventData]: ...
```

```python
async with asyncio.timeout(READ_TIMEOUT_S):
    response = await hass.services.async_call(
        "calendar", "get_events",
        {"start_date_time": start, "end_date_time": end},
        target={"entity_id": entity_id}, blocking=True, return_response=True)
return parse_get_events_response(response, entity_id, tz)
```

`async_call(domain, service, service_data=None, blocking=False, context=None, target=None, return_response=False) ->
ServiceResponse` [VERIFIED: `core`]. Passing `datetime` objects (not strings) to `start_date_time` is accepted by the
schema's datetime validator [DEDUCED; tests through the real action with a fake calendar entity confirm it, else pass
`isoformat()`]. Every exception (`TimeoutError`, `ServiceNotFound`, `HomeAssistantError`, `probatio.Invalid`,
`ModelError`, any other `Exception`) is wrapped in `CalendarReadError` — the loop must never die because of a
provider. As built, the messages are `"Timeout after 30 s reading <entity>"`, `"Action <domain>.<service> not
found"`, `"No response from calendar.get_events for <entity>"` (a `None` response), else `str(err)` or the type name
when the message is empty (the traceback goes to debug).

**Revision 16 (13.5):** the body of `coordinator._calendar_name` moves here, public, so the options flow and the
coordinator share it:

```python
@callback
def calendar_name(hass: HomeAssistant, entity_id: str) -> str: ...
    # the ATTR_FRIENDLY_NAME of hass.states.get(entity_id) when it is a non-empty str, else entity_id; never raises
```

### 11.2 `sender.py`

**Revision 18 (13.7) replaces this section's send path:** `async_send(hass, entity_id, title, message)` checks the
entity, then calls `notify.send_message` with `target={"entity_id": entity_id}`; `available_notify_services` and
the `ServiceNotFound` branch are removed; `recipient_name` is added. What follows describes revisions up to 17.

```python
async def async_send(hass: HomeAssistant, service: str, title: str, message: str) -> SendResult: ...
def available_notify_services(hass: HomeAssistant) -> list[str]: ...   # sorted, minus EXCLUDED_NOTIFY_SERVICES
```

```python
async with asyncio.timeout(SEND_TIMEOUT_S):
    await hass.services.async_call("notify", service, {"message": message, "title": title}, blocking=True)
```

Notify schema: `message` required string, `title` optional string, `target` and `data` optional [VERIFIED:
`notify/c`]; the message is used as a plain string, not a template [VERIFIED: `notify/l`]. `blocking=True` makes the
handler's exception reach us [VERIFIED: `core`]. Mapping: `ServiceNotFound` → `SendResult(False, "Service
notify.<name> not found")`; `TimeoutError` → `"Timeout after 20 s"`; `HomeAssistantError`/any `Exception` →
`f"{type(err).__name__}: {err}"`; all truncated to 255. Never raises. `available_notify_services` uses
`hass.services.async_services_for_domain("notify")` [VERIFIED signature: `core`].

**Revision 16 (13.5):** one shared helper for the sends outside the queue (the `test_notification` action and the
"Test a reminder" page):

```python
async def async_send_each(hass: HomeAssistant, messages: Sequence[tuple[str, str, str]]) -> dict[str, str]: ...
    # messages: (service, title, message). A service already met earlier in the sequence is skipped (first kept).
    # Sends all concurrently (asyncio.gather of async_send), returns {service: "ok" | result.error or
    # "Unknown error"} in the order of the first occurrences; {} for an empty sequence. Never raises (async_send
    # never does). Up to SEND_TIMEOUT_S (20 s) in total, since the sends run in parallel.
```

The mapping `"ok"` / error is the one `coordinator.async_test_notification` does today (moved, not duplicated).

## 12. Bus events

Fired with `hass.bus.async_fire(event_type, data)` [DEDUCED standard API] from the transitions of a pass. Common data
(English keys): `entry_id`, `calendar_entity_id`, `event_key`, `event_name`, `step_id`, `recipient`, `kind`
(`"step"` or `"missed"`).

| event type                   | from transition                                       | extra data                         |
| ---------------------------- | ----------------------------------------------------- | ---------------------------------- |
| `calendar_nevermiss_sent`    | `SENT`                                                | `attempts`                         |
| `calendar_nevermiss_failed`  | `FAILED`                                              | `attempts`, `error`, `expire_at`   |
| `calendar_nevermiss_expired` | `EXPIRED` (kind step), `NOTICE_EXPIRED` (kind missed) | `notice_created` (bool, step only) |

`ADDED`, `CANCELLED`, `SUPERSEDED`, `NOTICE_CREATED`, `NOTICE_DROPPED` are logged at debug only. A grouped message
fires one event per item.

## 13. Config flow and options flow (`config_flow.py`)

Facts: `ConfigFlow.async_create_entry(..., title, data, ..., options=...)` keyword `options` exists;
`async_set_unique_id(unique_id, *, raise_on_progress=True)`, `_abort_if_unique_id_configured()`;
`async_get_options_flow(config_entry)` static; `OptionsFlowWithReload` exists and reloads the entry when the flow ends
(must not be combined with update listeners); `OptionsFlow.config_entry` is a read-only property — do not assign it
[VERIFIED: `ce`]. Selectors: `EntitySelector(EntitySelectorConfig(domain="calendar"))`, `SelectSelector` with
`options`, `multiple`, `custom_value`, `mode`, `translation_key`, `sort`; `TimeSelector`; `BooleanSelector`; `TextSelector` (`multiline`, `multiple`, ...)
[VERIFIED: `h/selector`]. No dedicated notify-service selector exists [VERIFIED: `h/selector`] → `SelectSelector`
(with `custom_value=True` up to revision 14; without it since revision 15, 13.4).

`ObjectSelector` facts (revision 11) [VERIFIED: installed `homeassistant/helpers/selector.py` lines 1802-1892,
read, not run]: `ObjectSelectorConfig` keys `fields` (`dict[str, ObjectSelectorField]`), `multiple` (default
`False`), `label_field`, `description_field`, `translation_key`; `ObjectSelectorField` keys `selector` (required, a
`Selector` instance or a dict), `default`, `label` (a plain string, not translated), `required`. Its `__call__` (the
server-side check of the submitted value, when `fields` is set): with `multiple` the value must be a list (else
`Invalid("Value should be a list")`); for each item, a field with `required: True` that is absent →
`Invalid("Field ... is required")`; a present field is checked by its own selector (a `TextSelector` wants a
`str`); a key that is not a declared field → `Invalid("Field ... is not allowed")`. The value is returned
**unchanged** (no coercion, no default filled in). A schema `Invalid` during `async_configure` becomes
`InvalidData` with untranslated `schema_errors` [VERIFIED: installed `homeassistant/data_entry_flow.py` lines
395-422], i.e. not one of our translated form errors. hassfest accepts `selector.<translation_key>.fields.<field>`
in `strings.json`, either a plain string (old format) or `{"name": ..., "description": ...}` (new format)
[VERIFIED: `script/hassfest/translations.py` at tag 2026.11.2 on GitHub, read through a fetch summary]. The
selector documentation describes `label_field` ("by default, the first field") and `description_field` as only used
with `fields`, and `multiple` as giving a list [VERIFIED: `home-assistant.io` `source/_docs/blueprint/selectors.markdown`,
branch `current`, read through a fetch summary]. **Not verified:** how the frontend renders an `ObjectSelector`
with `multiple` inside an options flow (list, add / edit / delete controls, sub-form, labels from
`translation_key`, display of a field error under the list) in the owner's Home Assistant (13.1).

```python
class NeverMissConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1
    MINOR_VERSION = 1
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult: ...
    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> NeverMissOptionsFlow: ...

class NeverMissOptionsFlow(OptionsFlowWithReload):   # revision 13 (13.2): init is the menu
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult: ...      # menu
    async def async_step_general(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult: ...   # general
    async def async_step_reminders(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult: ...  # timed
    async def async_step_all_day(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult: ...    # all-day
    async def async_step_texts(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult: ...
    async def async_step_test(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult: ...      # rev. 16
    async def async_step_test_result(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult: ...  # menu
    async def async_step_save(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult: ...      # writes
```

**Config flow, step `user`** (one step, the rest takes defaults so a notifier works after one form):

| field                 | selector                                                                            | required |
| --------------------- | ----------------------------------------------------------------------------------- | -------- |
| `calendar_entity`     | `EntitySelector(domain="calendar")`                                                 | yes      |
| `recipients`          | `SelectSelector(options=available_notify_services, multiple, mode=dropdown)` (13.4) | yes      |
| `fallback_recipients` | same                                                                                | no       |

On submit (revision 15, 13.4): the selector has already refused any name that is not offered; the lists are read
with `service_names` and checked by `validate_general` (`no_recipients`, `fallback_overlap`); they are stored as
submitted. No service offered at all → abort `no_notify_services` (13.4). Then `await self.async_set_unique_id(calendar_entity)`; `self._abort_if_unique_id_configured()`
(abort reason `already_configured`) — one notifier per calendar (decision Q9). Title (as built): `State.name` of the
calendar's current state, i.e. its `friendly_name`, else its object id with `_` replaced by spaces [VERIFIED:
`State.name`, `core.py`, installed]; the entity id only when the calendar has no state at all. The title is fixed at
creation (a later rename of the calendar does not change it); it names the device and the Repairs issue. Note that
`{calendar_name}` in texts is resolved separately at send time (friendly name, else the entity id; section 8). `data = {"calendar_entity": ...}`; `options = {recipients, fallback_recipients}` only — every other
option is absent and resolved at setup (numbers from const, texts from the HA language, section 4.4).

**Options flow (as built, revision 10; navigation superseded by revision 13, section 13.2).** What follows still
describes the fields, pre-fill, validation and storage of each page; only the order (now a menu), the step id of
the general page (`init` → `general`), the source of the pre-fill (effective values, 13.2) and the moment the entry
is written (`save`, not `texts`) change. Four forms in sequence: `init` (general), `reminders` (timed events),
`all_day` (all-day events), `texts` (last; `last_step=True`, the others `last_step=False`). The entry is written
only after the last one (values carried in `self._pending`); forms pre-filled with
`add_suggested_values_to_schema(schema, suggested)` [DEDUCED: documented helper on the flow handler, seen in the
options-flow docs search result]. `_async_defaults()` runs at the start of every step and, once per flow, loads
`defaults = await i18n.async_load_default_texts(self.hass)` and sets `self._current = default_options(defaults) |
dict(entry.options)`, so the user sees the effective values (language defaults where nothing is stored). On save,
`merged = {**self._current, **self._pending, **texts}` is filtered to the keys of `default_options(defaults)`, then
`strip_defaults`: a stored key outside that set (an old `expiry_hours`) is not carried over (owner rule O6, no
migration code).

1. `init` (title "General" / "Général"): `recipients`, `fallback_recipients`, `expiry_minutes` (`TextSelector`,
   single line, pre-filled by `_expiry_texts`, e.g. `30min`), `missed_enabled` (`BooleanSelector`),
   `missed_expiry_minutes` (same, e.g. `1d`), `group` (`BooleanSelector`); `catch_up` is removed in revision 15
   (10.6). Revision 15 (13.4) also replaces everything below about recipient normalisation, `invalid_service`,
   `unknown_service` and the existence check of newly added names. The form fields carry the stored key names: the text typed
   under `expiry_minutes` is parsed with `parse_expiry_minutes` (9.2) by `_general_options` and replaced by the
   integer under the same key. Recipients go through `normalize_service_names` as in the config step. Errors
   (`_general_errors`): as in the config step (`no_recipients`, `invalid_service`, `fallback_overlap`,
   `unknown_service`) plus `invalid_duration` and `invalid_expiry` on `expiry_minutes` / `missed_expiry_minutes`.
   **Only newly added recipients
   are checked for existence** (owner decision from the HA-side review): a name already present in the effective
   `recipients` **or** `fallback_recipients` (the union of both lists, so moving a name from one list to the other is
   not re-checked) is accepted even if its service is not registered right now. The dropdown offers the union of
   `available_notify_services` and the stored names, so a stored name that is currently unregistered is still
   shown. Turning `missed_enabled` off drops
   the queued notices at the reload (5.3, decision F7); the `data_description` of `missed_enabled` says so. The
   `data_description` of `expiry_minutes` and `missed_expiry_minutes` gives the format: a duration with a unit
   (`15min`, `2h`, `1d`; `j` in French), a bare number refused, from `6min` to `7d` (`7j` in French).
2. `reminders` (title "Reminders - Timed events" / "Rappels - Événements horaires"), fields in this order:
   `timed_mode` (`SelectSelector` `ignore`/`notify`, mode list, `translation_key="timed_mode"`, required),
   `timed_ignored_log` (`BooleanSelector`, optional, `False` when absent), `reminders` (the reminder list
   below, optional, pre-filled by `format_reminders`).
   `validate_timed(user_input, self._missed_enabled())` (the value submitted on step 1, else the stored one). With
   `notify`: the item rules of 9 and 9.1, `no_reminders`, and the start-entry rule
   (`missed_requires_start_reminder`). With `ignore`: `reminders` is not required and not validated; it is stored
   only if it parses, else the effective rules are kept (9). The duration of an item is free text (`-15min`, `2h`,
   `4h05`, `1d2h30`, `6j`, a bare number = minutes); pre-filled in the compact display (defaults
   `{"offset": "-15min", ...}`, `{"offset": "0", ...}`). The missed-notice check looks for the value `0`, however it
   was typed (`0`, `0min`, `0h0`). The
   `data_description` of `timed_ignored_log` says it is used only when timed events are ignored, once per event,
   title and start only. The description placeholder `{markers}` lists `KNOWN_MARKERS`.
3. `all_day` (title "Reminders - All-day events" / "Rappels - Événements de journée entière"), fields in this
   order: `all_day_mode` (`SelectSelector`, `translation_key="all_day_mode"`, required), `all_day_ignored_log`
   (`BooleanSelector`, optional), `all_day_time` (`TimeSelector`, required, stored as `"HH:MM:SS"` through
   `dt_util.parse_time`, default `08:00:00` if unparsable), `all_day_reminders` (the reminder list
   below, optional, pre-filled by `format_all_day_reminders`, defaults `{"days": "1d", ...}`,
   `{"days": "0", ...}`). `validate_all_day(user_input, missed_enabled,
timed_mode)` with `timed_mode = KindMode(self._pending[timed_mode] or the stored one)`: the same rules as step 2
   for its field (`missed_requires_day0_reminder` when notified), plus `nothing_to_notify` on `all_day_mode` when
   both modes are `ignore` (9). `all_day_time` is always stored.
4. `texts`: `title_text`, `ongoing_text`, `past_text`, `missed_text` (`TextSelector`, multiline for the last three;
   the `missed_text` description lists `{missed_by}`). `validate_texts`. Then
   `self.async_create_entry(data=strip_defaults(merged_options, defaults))` (4.4); `OptionsFlowWithReload` reloads
   the entry and the queue survives through the Store (5.2). Switching a kind to `ignore` drops, at that reload,
   its pending steps and its queued missed notices (`catchup.apply_config`, 5.3, owner decision O7).

The calendar entity is not editable (it is the unique id); to change it, delete and re-add (no reconfigure step, out
of scope).

**Reminder lists (revision 11, owner decision U1; built, revision 12).** Both reminder fields use one
`ObjectSelector` each, built by one private helper of `config_flow.py`, under `Optional` as before:

```python
def _reminders_selector(key: str, duration_field: str) -> Selector[Any]:
    return ObjectSelector(ObjectSelectorConfig(
        multiple=True,
        fields={
            duration_field: {"required": True, "selector": TextSelector()},
            ITEM_TEXT: {"required": True, "selector": TextSelector(TextSelectorConfig(multiline=True))},
        },
        label_field=duration_field,   # the list row shows the duration ...
        description_field=ITEM_TEXT,  # ... with the reminder text under it
        translation_key=key,
    ))
# step `reminders`: Optional(CONF_REMINDERS): _reminders_selector(CONF_REMINDERS, ITEM_OFFSET)
# step `all_day`:   Optional(CONF_ALL_DAY_REMINDERS): _reminders_selector(CONF_ALL_DAY_REMINDERS, ITEM_DAYS)
```

- **Both sub-fields are `required: True`** (as built; the revision 11 spec proposed `required: False`). The
  frontend may therefore mark them as mandatory [DEDUCED, 23.6]. Server side [VERIFIED by reading
  `helpers/selector.py` lines 1862-1892, not run]: an item **without** the key `offset` / `days` / `text` fails the
  selector's own check (`Invalid("Field ... is required")`), which the flow turns into `InvalidData` with an
  untranslated message (13, facts) before our validation runs. An item whose key is **present with an empty
  string** passes the selector (a `TextSelector` accepts `""`) and reaches `validate_timed` / `validate_all_day`:
  an empty duration gives the translated `invalid_line`, a valid duration with an empty text gives `empty_text`, a
  row with both empty is skipped (9). Which of the two cases the frontend produces for an emptied field is part of
  23.6. No `default` on the sub-fields (a new item starts empty) and no `label` (a plain string would not be
  translated; the labels come from `translation_key`).
- **Duration as text.** The duration sub-field is a single-line `TextSelector`, never a `NumberSelector`: the syntax
  of 9.1 (`-15min`, `2h`, `4h35`, `1d`, `1j`) needs text, and a bare number stays valid text (`15` = minutes). The
  text sub-field is multiline (a reminder text may hold line breaks, as before).
- **Submitted shape.** `user_input["reminders"]` is a list of dicts `{"offset": str, "text": str}` (both keys
  required by the selector); `user_input["all_day_reminders"]` a list of `{"days": str, "text": str}`. The key may
  be absent when the list is empty [DEDUCED: frontend behaviour]; absent and `[]` are read the same (9).
- **Pre-fill.** `add_suggested_values_to_schema` receives the lists built by `format_reminders` /
  `format_all_day_reminders` from the effective rules (`self._current`) (stored, else language defaults), in canonical order, with the
  compact display of 9.1 (`-15min`, `0`, `4h05`, `1d1h`; all-day `1d`, `0`). The user's own order is not kept: after
  a save the list comes back sorted (offsets ascending, days descending) and with the compact spelling
  (`0h15` comes back as `15min`).
- **Saving.** `_timed_options` / `_all_day_options` replace the submitted list by the parsed integers
  (`[{"offset": -15, "text": "..."}]`) under the same key, as `_general_options` does for the expiry texts. An
  untouched form therefore stores the same integers and `strip_defaults` still drops the default lists (round trip
  of 9.1).
- **Errors.** Unchanged codes and placeholders (9), attached to the list field (`reminders` or
  `all_day_reminders`); one code per field, the first error wins, placeholders merged into
  `description_placeholders`. `{line}` names the item and only exists for an unreadable duration (9). On error the
  form is shown again with the submitted list as suggested value (`suggested.update(user_input)`), so the user's
  items and order are kept until the save succeeds. Whether the frontend shows a field error under an object list
  is part of what is not verified (13.1, 23.6).
- **Step descriptions.** The `reminders` and `all_day` descriptions no longer explain the `duration | text` line
  format; they explain the list (one item per reminder, a duration and a text, "add one with the add button"), the
  duration syntax and keep the `{markers}` placeholder (18).
- **Revision 14 (13.3):** the `0` entry leaves the list. The pre-fill above no longer shows `{"offset": "0", ...}` /
  `{"days": "0", ...}`; the start reminder is a checkbox with its text before the list, a `0` typed in the list is
  refused, and the missed-notice errors go on the checkbox. Items 2 and 3 above and this list read accordingly.

### 13.1 Not verified: rendering of the reminder list, and the fallback plan

**Not verified** [DEDUCED risk]: the backend pieces above were read in the installed code, but nobody has seen how
the frontend of the owner's Home Assistant renders an `ObjectSelector` with `multiple` and `fields` inside an
options-flow form: whether it shows a list with add / edit / delete controls, whether the item sub-form uses the
`selector.<translation_key>.fields.*` labels (else raw field names `offset` / `text`), whether `label_field` and
`description_field` show the duration and text in each row, whether the suggested value (pre-filled list) is
displayed, and whether a form error on the field is visible. The pinned version is `2026.11.2`; the frontend
version shipped with it was not read. Manual check on the owner's instance (now that the list is built, 23.6):
open the options of a notifier, add, edit and delete a reminder on both pages, submit an invalid duration
and a duplicate, check the labels in French and in English.

**Fallback if it renders badly (owner decision U1): a menu of pages.** Only `config_flow.py` and the translations
change; the stored options, `validation.py` (item parser `_parse_pair` / `_parse_items`, `_RuleSyntax`, codes) and everything else stay as they
are. Per reminder page (`reminders`, then `all_day`), with the working list kept in `self._pending` as items:

1. The page form keeps its other fields (`timed_mode`, `timed_ignored_log`; or `all_day_mode`,
   `all_day_ignored_log`, `all_day_time`) and drops the list field.
2. A menu step (`async_show_menu` [VERIFIED: installed `data_entry_flow.py` line 936]) `reminders_menu` with
   options `reminders_add`, `reminders_edit`, `reminders_delete`, `reminders_done` (and `all_day_*` for the
   all-day page); its description lists the current reminders in compact display.
3. `add`: a form with `offset` (text) and `text`; the item is checked with the same item parser against the current
   list (so `invalid_line`, `invalid_offset`, `duplicate_offset`, `empty_text`, marker errors appear on that form),
   then back to the menu.
4. `edit`: a `SelectSelector` of the current items (label = compact duration and the start of the text), then the
   add form pre-filled with it; the edited item replaces the old one.
5. `delete`: a `SelectSelector` with `multiple` of the current items; the chosen ones are removed.
6. `done`: the list checks (`no_reminders`, `missed_requires_start_reminder` / `missed_requires_day0_reminder`,
   `nothing_to_notify` on the all-day page) run here; an error shows the menu again with the error in its
   description (a menu has no `errors` argument [DEDUCED from the `async_show_menu` signature], so it is a
   description placeholder), else the flow goes to the next page.

Cost: about six more steps per page, menu and step translations in three files, more tests. Not built unless the
manual check fails; the owner decides.

With the menu of revision 13 (13.2), this fallback would become a **sub-menu** reached from the `reminders` /
`all_day` page; its `done` option would return to the main menu `init` instead of "the next page", and its list
checks would use the effective values like every other page (9.3). Nothing else in this plan changes.

### 13.2 Options flow as a menu (revision 13, specification)

**Owner request** (verbatim, French): "Le flow ne convient pas ... Il faudrait suivre celui-ci :
https://github.com/bastgau/ha-custom-universal-media-player avec un ecran principal et des ecran secondaire. chaque
validation d'un ecran secondaire nous permet de revenir sur l'ecran [principal]". Scope decided by the main session
with the owner informed (`CLAUDE.md`, M1): keep `OptionsFlowWithReload` (the "Options" button), no reconfigure flow,
the config step `user` unchanged; the options flow becomes a menu.

**Reference pattern** [VERIFIED: local clone of the reference, `custom_components/custom_universal_media_player/
config_flow.py`, read]: `async_step_config_menu` returns `self.async_show_menu(step_id="config_menu",
menu_options={...})`; each secondary form, once valid, stores its values in `self._data` and returns `await
self.async_step_config_menu()`; an option `config_save` finalises. It is a config / reconfigure flow with plain-text
labels in the `menu_options` dict; ours keeps the options flow and takes the labels from the translations.

**Facts** [VERIFIED: installed `.venv/lib/python3.14/site-packages/homeassistant/data_entry_flow.py` (2026.11.2),
read, not run]:

- `FlowHandler.async_show_menu(self, *, step_id: str | None = None, menu_options: Container[str], sort: bool =
False, description_placeholders: Mapping[str, str] | None = None)` (lines 935-962). It has **no `errors`
  argument**, but it does accept `description_placeholders`. Its result carries `data_schema =
probatio.Schema({"next_step_id": probatio.In(menu_options)})`. Docstring: "Options dict maps step_id => i18n
  label"; with a list, the labels come from the translations [DEDUCED from the docstring and the type `Container`].
- **A menu option id is a step id.** `FlowManager._async_configure`: when the current step is a menu and input is
  given, it calls `self._async_handle_step(flow, user_input["next_step_id"], None)` (lines 424-428);
  `_async_handle_step` calls `getattr(flow, f"async_step_{step_id}")(user_input)` (line 545) after
  `_raise_if_step_does_not_exist`, which raises `UnknownStep` (and removes the flow) when the method is missing
  (lines 618-628). So choosing option `x` calls `async_step_x(None)`. An option id with no matching method would
  only fail when chosen, so a test must choose every option.
- A form or menu result is checked the same way (`_raise_if_step_does_not_exist(flow, result["step_id"])`, line
  598), so a step may return a form of **another** step id (e.g. `save` returning the `reminders` form): the next
  submit goes to `async_step_reminders(user_input)`, because the manager dispatches on `cur_step["step_id"]` (line
  431).
- An options flow writes the entry **only** when a step returns `CREATE_ENTRY`: `OptionsFlowManager.
async_finish_flow` returns any other result untouched, and for `CREATE_ENTRY` calls
  `hass.config_entries.async_update_entry(entry, options=result["data"])` and schedules a reload **only when that
  call returns True** and the flow is an `OptionsFlowWithReload` [VERIFIED: installed `config_entries.py`, lines
  4158-4197]. So closing the dialog before `save` changes nothing [DEDUCED: no `CREATE_ENTRY` is ever produced],
  and `save` with no change writes nothing new and does **not** reload [DEDUCED: `async_update_entry` returns False
  when nothing changed, seen in the fetched `config_entries.py` at the tag, `_async_update_entry` "if not changed:
  return False"].
- hassfest translation schema for a step: optional `title`, `description`, `data`, `data_description`,
  `menu_options` (`{str: translation value}`), `menu_option_descriptions`, `submit`, `sections`; no rule ties
  `menu_options` keys to step ids; options-flow step titles are optional [VERIFIED: `script/hassfest/translations.py`
  at tag 2026.11.2 on GitHub, read through a fetch summary; `script/hassfest` is not installed locally]. The
  frontend reads the label of option `x` of menu step `init` at `options.step.init.menu_options.x` [DEDUCED from the
  schema; not seen in the frontend source].

**Steps and menu.**

```python
_STEP_INIT: Final = "init"            # the menu (the options flow always starts at init)
_STEP_GENERAL: Final = "general"      # new step id of the former init form
_STEP_REMINDERS: Final = "reminders"  # unchanged
_STEP_ALL_DAY: Final = "all_day"      # unchanged
_STEP_TEXTS: Final = "texts"          # unchanged
_STEP_SAVE: Final = "save"            # menu option only, never a form of its own
_MENU_OPTIONS: Final = (_STEP_GENERAL, _STEP_REMINDERS, _STEP_ALL_DAY, _STEP_TEXTS, _STEP_SAVE)
# revision 16 (13.5): _STEP_TEST ("test") is inserted between _STEP_TEXTS and _STEP_SAVE
# revision 17 (13.6): _STEP_HIDE ("hide") and _STEP_REPLACE ("replace") are inserted between _STEP_ALL_DAY and _STEP_TEXTS
# fields of the two pages that save may reopen with a cross-rule error
_PAGE_FIELDS: Final = {
    _STEP_REMINDERS: frozenset({CONF_TIMED_MODE, CONF_REMINDERS}),
    _STEP_ALL_DAY: frozenset({CONF_ALL_DAY_MODE, CONF_ALL_DAY_REMINDERS}),
}
```

- `async_step_init(user_input=None)`: `await self._async_defaults()`, then `return self.async_show_menu(
step_id=_STEP_INIT, menu_options=list(_MENU_OPTIONS))`. A list, not a dict: the labels come from the
  translations (18). `sort` left `False` (order as listed). No `description_placeholders` (no summary, 23.7 M-a).
  It ignores `user_input` (the manager never passes it one for a menu).
- Every page method keeps its name, fields, selectors, error codes and storage conversion (13 above, 9, 9.2), with
  these changes:
  - `async_step_general` = the former `async_step_init` form, `step_id="general"`.
  - **On success**: `self._pending.update(<page values in stored shape>)` (as today; for `texts`, the stripped
    texts are now put in `_pending` too), then `return await self.async_step_init()`. No page calls the next page
    any more, and `texts` no longer creates the entry.
  - **Pre-fill from the effective values**: a private `_effective() -> dict[str, Any]` returns `{**self._current,
**self._pending}`; every suggested value (`_expiry_texts(...)`, `format_reminders(...)`,
    `format_all_day_reminders(...)`, modes, booleans, time, texts) and every "keep the effective rules" fallback of
    `_timed_options` / `_all_day_options` reads it instead of `self._current`. So reopening a page shows what was
    accepted on it earlier in this flow. `_missed_enabled()` becomes `bool(self._effective()[CONF_MISSED_ENABLED])`.
  - **Exception, recipients (owner decision H1):** the set of names exempt from the existence check stays the
    names **stored in the entry** (`self._current`, both lists). The dropdown offers `available_notify_services`
    ∪ stored names ∪ pending names, so a name accepted earlier in the flow is still listed when the page is
    reopened (it is checked again on that submit; it existed a moment ago). **Revision 15 (13.4):** the existence
    check is removed; the dropdown keeps exactly this union, which is now what makes stored and pending names
    selectable.
  - `last_step=False` on every page form (a page never ends the flow). The button label this gives is a frontend
    matter [DEDUCED, not verified], see 23.7 M-b.
  - Each page's form building moves to a private method, so `save` can show it with errors:
    `_general_form(suggested, errors, placeholders)`, `_reminders_form(...)`, `_all_day_form(...)`,
    `_texts_form(...)`, each returning `self.async_show_form(step_id=<its id>, ...)`. The handler calls it with
    the effective pre-fill (plus `user_input` after an error, as today).

**Cross-page checks per page** (rules and pure functions: 9.3):

1. `general`: after `_general_errors(...)` is empty, `validate_missed_enabled({**self._effective(),
**self._general_options(values)})`; an error → the form again with `missed_requires_zero_reminders` on
   `missed_enabled`. Field errors of the page itself win (the cross check runs only when the page is valid).
2. `reminders`: `validate_timed(user_input, self._missed_enabled(), KindMode(self._effective()[CONF_ALL_DAY_MODE]))`.
   New: `nothing_to_notify` on `timed_mode` when both kinds would be ignored.
3. `all_day`: unchanged call, with `timed_mode = KindMode(self._effective()[CONF_TIMED_MODE])`.
4. `texts`: no cross rule.

**`save`** (`async_step_save(user_input=None)`, reached only from the menu):

```python
defaults = await self._async_defaults()
known = default_options(defaults)
merged = {key: value for key, value in self._effective().items() if key in known}   # as today's texts step
found = validate_combination(merged)
if not found:
    return self.async_create_entry(data=strip_defaults(merged, defaults))
page = _STEP_REMINDERS if found[0].field == CONF_REMINDERS else _STEP_ALL_DAY
# errors of that page only (reminders: field `reminders`; all_day: `all_day_mode`, `all_day_reminders`)
errors, placeholders = _form_errors([e for e in found if e.field in _PAGE_FIELDS[page]])
return <that page's form>(suggested=<effective pre-fill>, errors=errors, placeholders=placeholders)
```

- The first error decides the page, in the order of `validate_combination`: `nothing_to_notify` (→ `all_day`,
  field `all_day_mode`), then the timed start entry (→ `reminders`, field `reminders`), then the all-day one (→
  `all_day`, field `all_day_reminders`). A menu cannot show errors (fact above), so the offending **page** is shown
  with the error on its field; its usual `{markers}` placeholder is merged in.
- Submitting that page goes through its normal handler (`cur_step` is that page): valid → back to the **menu**; the
  user chooses `save` again. No automatic save after a forced page (one rule: a valid page always returns to the
  menu).
- By the invariant of 9.3 this branch is reached only when the entry was already invalid when the flow opened. The
  user can also fix it from another page (turn missed notices off on `general`), then `save`.
- `save` with nothing changed: `strip_defaults(merged)` equals the stored options, the entry is not changed and
  not reloaded (fact above). The flow still ends with `CREATE_ENTRY` (the frontend shows its success dialog).

**Closing the dialog** before `save` discards every page: `_pending` lives only in the flow object, which Home
Assistant drops [DEDUCED]. The frontend does not ask for confirmation [DEDUCED, not verified]; the menu
description says so (18). A form has no "back" button [DEDUCED]: to leave a page without changing it, the user
submits it as pre-filled, which is valid when the effective options are valid (invariant of 9.3).

**Unchanged:** the config flow `user`; `OptionsFlowWithReload`; every field, selector, error code and stored key of
the four pages; `strip_defaults`, `default_options`, the filtering of unknown stored keys at save (O6); the reload
and what it does to the queue (`apply_config`, 5.3).

**Left out, and why:** a summary on the menu (counts, modes): `description_placeholders` values are not translated,
so a readable summary needs per-language words built in code or extra translation keys; not needed to meet the
request (23.7 M-a). `menu_option_descriptions` (accepted by hassfest): frontend rendering not verified, and the page
titles are self-explanatory. A "discard" or "back" menu option: closing the dialog already discards. Moving the
calendar or the creation step into the menu: out of the decided scope.

### 13.3 Start reminder checkbox on the reminder pages (revision 14, specification)

Owner decision Z1 (23.8); pure side in 9.4. Only `config_flow.py`, `validation.py`, `const.py`, the translations and
`README.md` change. Not touched: stored keys and shapes, `default_options`, `strip_defaults`, `models`, `planner`,
`catchup`, the coordinator, step ids `o0` / `d0`, the menu and `save` logic of 13.2 apart from `_PAGE_FIELDS`.

**Fields, in this order** (the box and its text come **before** the list, so the user reads "at the start" first,
then "the others"):

- `reminders`: `timed_mode`, `timed_ignored_log`, `start_reminder`, `start_text`, `reminders`.
- `all_day`: `all_day_mode`, `all_day_ignored_log`, `all_day_time`, `same_day_reminder`, `same_day_text`,
  `all_day_reminders`.

```python
probatio.Optional(FORM_START_REMINDER): BooleanSelector(),
probatio.Optional(FORM_START_TEXT): TextSelector(TextSelectorConfig(multiline=True)),
# all_day: the same with FORM_SAME_DAY_REMINDER / FORM_SAME_DAY_TEXT
```

Both `Optional`: an unticked box may come with an empty text, and an absent box reads as unticked (`False`).
No conditional display: a Home Assistant form cannot hide a field depending on another [DEDUCED: no such option in
the selectors read in `helpers/selector.py`]; the text field stays visible and is ignored while the box is unticked
(its description says so, 18). Not a `section` either (23.8, Z-c). The list selector (`_reminders_selector`,
`ITEM_*`, `ObjectSelector`) is unchanged.

**Pre-fill** (`_reminders_suggested` / `_all_day_suggested`, from `self._effective()`; the default texts come from
`self._defaults`, loaded by `_async_defaults`):

```python
text = start_rule_text(effective[CONF_REMINDERS], ITEM_OFFSET)
{
    CONF_TIMED_MODE: ..., CONF_TIMED_IGNORED_LOG: ...,                       # unchanged
    FORM_START_REMINDER: text is not None,
    FORM_START_TEXT: text if text is not None else defaults.reminder_start,
    CONF_REMINDERS: format_reminders(effective[CONF_REMINDERS]),             # now without the 0 rule
}
# all_day: start_rule_text(effective[CONF_ALL_DAY_REMINDERS], ITEM_DAYS), defaults.all_day_start,
#          format_all_day_reminders(...) without the 0 rule
```

- Default options (nothing stored): the stored defaults hold `-15` and `0` (timed), `1` and `0` (all-day), so the box
  is **ticked** with the language default start text ("Event \"{event_name}\" is starting." / "L'événement «
  {event_name} » commence."; all-day "... is today." / "... a lieu aujourd'hui."), and the list shows only `-15min`
  (timed) and `1d` (all-day).
- No start rule stored: box **unticked**, text pre-filled with the language default, so ticking the box alone gives
  a sensible text.
- After an error on the page, the form is shown again with the submitted values, as today (`suggested.update(
user_input)`), with one addition: `suggested[box] = bool(user_input.get(box, False))`, because an unticked
  `BooleanSelector` may be submitted as absent rather than `False` [DEDUCED, frontend behaviour not verified], and
  the pre-fill must not tick it back.

**Submit** (`async_step_reminders` / `async_step_all_day`): the calls are unchanged
(`validate_timed(user_input, self._missed_enabled(), all_day_mode)`, `validate_all_day(...)`); the box and its
text are in `user_input` and read by `validation.py` (9.4). Errors go to their field: `start_in_list` on the list,
text errors on `start_text` / `same_day_text`, `missed_requires_*` on the box (9.4).

**Saving a page** (`_timed_options` / `_all_day_options`):

```python
rules = self._effective()[CONF_REMINDERS]
with contextlib.suppress(OptionsInvalid):          # only reachable when the kind is ignored
    rules = [{ITEM_OFFSET: r.offset, ITEM_TEXT: r.text} for r in parse_timed_page(user_input)]
return {CONF_TIMED_MODE: ..., CONF_TIMED_IGNORED_LOG: ..., CONF_REMINDERS: rules}   # no FORM_* key
```

The box and its text are folded into the stored list (the `0` rule, text stripped) and **never** put in
`self._pending` under their own names. An untouched default page therefore yields `[-15 before-text, 0 start-text]`,
equal to the default list, and `strip_defaults` still drops it at `save` (round trip). An unticked box with text:
the text is dropped; reopening the page later in the same flow shows the language default text again (23.8, Z-a).

**Ignored kind.** The box and its text are shown and editable like the list; nothing on the page is validated (the
missed rule does not apply to an ignored kind, O5). The page is stored only if `parse_timed_page` /
`parse_all_day_page` accepts it as a whole, else the effective rules are kept (9.4). So unticking the box on an
ignored page with a valid list stores the list without its `0` rule; switching the kind back to `notify` later
with missed notices on then asks to tick the box (the missed error, on the box).

**`save`.** `validate_combination` now returns the R-missed errors on `start_reminder` / `same_day_reminder`
(9.4). `_PAGE_FIELDS` becomes:

```python
_PAGE_FIELDS: Final = {
    _STEP_REMINDERS: frozenset({CONF_TIMED_MODE, FORM_START_REMINDER}),
    _STEP_ALL_DAY: frozenset({CONF_ALL_DAY_MODE, FORM_SAME_DAY_REMINDER}),
}
```

and the page is chosen from the first error's field through that mapping (`next(page for page, fields in
_PAGE_FIELDS.items() if found[0].field in fields)`) instead of the `found[0].field == CONF_REMINDERS` test, which
would now always pick `all_day`. The reopened page is pre-filled as above: box unticked (no start rule stored), the
error on the box. Everything else in 13.2 stands.

**Left out, and why.** A separate stored option for the box (e.g. `start_enabled` plus `start_text`): it would
change the stored shape, the planner input and `strip_defaults` for no gain, since "box ticked" and "a 0 rule
exists" carry the same information; decided by the main session (stored rules unchanged). Keeping the unticked
text: needs a stored key (same reason). A `section` around the box and its text: rendering not verified (Z-c).

### 13.4 Recipients chosen from a selection list only (revision 15, specification)

**Superseded by revision 18 (13.7)** for what is offered and how it is stored: the pick list of legacy notify services
(`_service_selector`, `available_notify_services`, the union of offered names, the abort `no_notify_services`) is
replaced by an entity picker of notify entities. Still valid from this section: "pick, then add, no free typing",
`no_recipients`, `fallback_overlap`, and the removal of `invalid_service`, `unknown_service` and the normalisation.

Owner decision P1 (23.9): "Je veux une liste de selection uniquement, on choisit un notify puis add pour le suivant,
etc, etc pas de champ libre. On reformule les descriptions en fonction de cela. [...] On nettoie le code en
conséquence, on ne conserve pas de code mort." Applies to `recipients` and `fallback_recipients`, in the config step
`user` and on the options page `general`.

**Facts.**

- **The selector itself refuses a value that is not offered once `custom_value` is off** [VERIFIED: installed
  `.venv/lib/python3.14/site-packages/homeassistant/helpers/selector.py` (2026.11.2), `SelectSelector`, lines
  1980-2019, read, not run]. `custom_value` defaults to `False` in `CONFIG_SCHEMA`. `__call__` builds `parent_schema =
probatio.In(options)` (the option strings, or the `value` of option dicts) and only widens it to
  `probatio.Any(parent_schema, str)` when `custom_value` is true. With `multiple`, the value must be a `list` (else
  `Invalid("Value should be a list")`) and **each item** goes through `probatio.Schema(str)` then `parent_schema`. So
  every submitted name is exactly one of the offered strings; an empty list passes (no item to check).
- **The check runs before our step, against the options of the form that was shown** [VERIFIED: installed
  `data_entry_flow.py`, `FlowManager._async_configure`, lines 392-422]: `user_input` is validated with
  `cur_step["data_schema"]`, the schema of the last form shown; a `probatio.Invalid` becomes `InvalidData` with
  untranslated `schema_errors` and the step method is **not** called. The offered names are therefore frozen when
  the form is shown.
- **Rendering** [VERIFIED for the frontend `dev` branch: `src/components/ha-selector/ha-selector-select.ts`, read
  through a fetch summary (stored copy of 2026-11-23); DEDUCED for the frontend shipped with 2026.11.2, not read]:
  the mode is the configured `mode`, else `list` below 6 options and `dropdown` from 6. `list` with `multiple`
  renders **checkboxes**. Any other `multiple` select renders the chosen values as **chips** (each removable) and an
  **add** button that opens a picker; the picker hides the options already chosen and ignores duplicates; typing a
  free value is allowed only with `custom_value`. A value that is not among the options is still shown as a chip
  with its raw value. This chips-plus-add form is the owner's "on choisit un notify puis add pour le suivant".
- Consequence: `mode=SelectSelectorMode.DROPDOWN` stays **explicit**. `LIST` would be wrong (checkboxes, not "add
  the next"), and leaving `mode` out would give checkboxes whenever fewer than 6 notify services exist [VERIFIED
  rule above].

**Selector** (`config_flow.py`):

```python
def _service_selector(options: list[str]) -> Selector[Any]:
    """Build the pick list of notify services: choose one, then add the next; no free typing."""
    return SelectSelector(SelectSelectorConfig(options=options, multiple=True, mode=SelectSelectorMode.DROPDOWN))
```

No `custom_value` (default `False`), no `translation_key` (the options are service names, shown as they are, e.g.
`mobile_app_pixel`), no `sort` (the lists are built sorted). Options offered, unchanged from revision 14:

- step `user`: `available_notify_services(hass)` (sorted `notify` services minus `EXCLUDED_NOTIFY_SERVICES`, so
  `send_message` is never offered);
- page `general` (`_general_form`): `sorted(available ∪ stored lists ∪ effective lists)`, i.e. the services that
  exist, the names stored in the entry (both lists) and the names accepted earlier in this flow. This union is what
  keeps a stored name whose service is not registered right now **listed, pre-filled as a chip and selectable**:
  without it, the selector would refuse the pre-filled value at submit. It also lets the user re-add a stored name
  removed on an earlier visit of the page.

**Checks: kept and removed.**

| check (code)                                    | revision 14                                     | revision 15                                                                           | why                                                                                                                                                                                                                                                                                                                                                                       |
| ----------------------------------------------- | ----------------------------------------------- | ------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `no_recipients` on `recipients`                 | pure, after normalisation                       | **kept** (`validate_general`, list read with `service_names`)                         | an empty list passes the selector (fact above)                                                                                                                                                                                                                                                                                                                            |
| `fallback_overlap` `{service}`                  | pure, on normalised names                       | **kept**, on the exact names                                                          | the same name may be picked in both lists                                                                                                                                                                                                                                                                                                                                 |
| `invalid_service` `{service}` (slug)            | pure, `_SERVICE_SLUG`                           | **removed**: code, regex, translations, tests                                         | unreachable: every value is an offered string, i.e. a registered service name or a name already stored (itself validated when it was stored). Worse, it could refuse a real service whose name is not `[a-z0-9_]+`.                                                                                                                                                       |
| `unknown_service` `{service}` (existence)       | HA side, `_general_errors`, newly added only    | **removed**: `ERROR_UNKNOWN_SERVICE`, `_general_errors`, translations, tests          | a new name can only be an offered service, which existed when the form was shown. Left reachable only by a race (a service unregistered between showing and submitting, seconds), which ends like a service removed after saving: sends fail with "Service notify.<name> not found", retried until expiry (section 19). Kept as dead weight otherwise; open question P-b. |
| H1 exemption of stored names                    | the `stored` set passed to `_general_errors`    | **removed** with the existence check                                                  | nothing is checked for existence any more; H1's effect (a stored, unregistered name is accepted) now comes from the union of offered names                                                                                                                                                                                                                                |
| D2 name normalisation (strip, lower, `notify.`) | `normalize_service_name(s)`, twice in the flows | **removed**: both functions, `_NOTIFY_PREFIX`, the `NOTIFY_DOMAIN` import of `models` | the values are exact service names; nothing typed remains to clean. D2 (`"notify. foo"`) can no longer happen (23.3 closed).                                                                                                                                                                                                                                              |
| a name not offered (typed, `send_message`, ...) | `invalid_service` / `unknown_service`           | refused by the selector, `InvalidData` (untranslated), step not run                   | only reachable by a client that does not use the picker (the frontend offers no free typing without `custom_value`) or by the race above                                                                                                                                                                                                                                  |
| no notify service at all (step `user`)          | form shown, every typed name `unknown_service`  | **new**: abort `no_notify_services` before the form                                   | an empty picker cannot be filled; the abort says what to do. Open question P-a.                                                                                                                                                                                                                                                                                           |

**Pure side** (`models.py`, `validation.py`):

- `models.service_names(raw: Any) -> list[str]` replaces `normalize_service_name` and `normalize_service_names`
  (removed, no alias, O6): `[]` when `raw` is not a `list` or `tuple`; otherwise the items that are a non-empty
  `str`, unchanged, duplicates dropped keeping the first occurrence and the order. It never raises. Callers:
  `_as_names` (stored `recipients` / `fallback_recipients` in `from_entry`, stored `missed_by` in `_missed_from_dict`),
  `validate_general`, `config_flow`. Why keep the duplicate drop: the frontend never sends a duplicate, but the
  selector does not refuse one (each item is checked alone), so a direct API call could; one cheap line keeps the
  stored lists clean [DEDUCED reachability]. Why no type coercion (`str(item)`) any more: the selector only lets
  strings through, and stored lists are written by our flows only (O6: no tolerance code for other writers beyond
  dropping what is not a string).
- `models`: `_NOTIFY_PREFIX` and the `NOTIFY_DOMAIN` import go (their only use was the prefix removal).
- `validation.py`: `ERROR_INVALID_SERVICE`, `_SERVICE_SLUG`, the slug loop of `validate_general`, the imports and
  `__all__` entries `normalize_service_name` / `normalize_service_names` / `ERROR_INVALID_SERVICE` go;
  `validate_general` reads both lists with `service_names`; its other checks (expiry fields) are unchanged. Order of
  the recipient errors: `no_recipients`, then `fallback_overlap` (one per overlapping name, the form shows the
  first).

**Flow side** (`config_flow.py`):

- Removed: `ERROR_UNKNOWN_SERVICE`, `_general_errors`, the `stored` set computed in `async_step_general`, the import
  of `normalize_service_names`.
- `_normalised(user_input)` becomes `_with_recipient_lists(user_input: Mapping[str, Any]) -> dict[str, Any]`: a copy
  of the submitted values where `recipients` and `fallback_recipients` are `service_names(...)` lists (an absent
  optional `fallback_recipients` becomes `[]`). Same role as before (the stored shape), new name since nothing is
  normalised.
- `async_step_user`: first `services = available_notify_services(self.hass)`; when it is empty, `return
self.async_abort(reason="no_notify_services")` (before reading `user_input`, so the form is never shown empty).
  On submit: `values = _with_recipient_lists(user_input)`, `found = validate_general(values)`, then unique id, title
  and entry as before; the form uses `_service_selector(services)`.
- `async_step_general`: `found = validate_general(values)` (no existence check, no `stored` set), then
  `validate_missed_enabled` as before; `_general_form` unchanged apart from the selector and the removal of the
  `catch_up` field (10.6). Docstring of `async_step_general`: "... the grouping" (no "catch-up mode").
- `_service_selector` docstring: a pick list of the services that exist, no free typing.

**What the user sees.** A field with the chosen services as chips and an add button; the add button opens the list
of the services not yet chosen; nothing can be typed [DEDUCED for the owner's frontend version, see facts]. A
stored name whose service is currently missing still shows as a chip and can be kept or removed. Errors:
`no_recipients` ("Choose at least one recipient." / "Choisissez au moins un destinataire.", unchanged) and
`fallback_overlap` (unchanged). Adding a notifier when no notify service exists: abort `no_notify_services` (18).

**Left out, and why.** Friendly labels for the options (e.g. the device name of a `mobile_app_*` service): a
`notify` service has no friendly name [DEDUCED, as in section 8], and building one would need the device registry
for one platform only; the raw service name is what `{missed_by}`, the bus events and the entities already show.
`sort=True` on the selector: the lists are already sorted. A separate translation key for the picker: the values
are service names, not words to translate.

### 13.5 Test a reminder from the options (revision 16, specification)

Owner request (verbatim, in order): "Est-ce qu'il est possible de mettre un bouton pour tester une notification et
envoyer un test." / "Il faut un bouton par rappel et pour un envoie le jour j ou a l'heure" / after being told that a
form cannot hold a button per item: "Créons une spécifique" (a dedicated page). Scope decided by the main session,
owner informed (`CLAUDE.md`, "Owner decision on testing reminders"; row T1 of 23.10).

**Facts.**

- A Home Assistant form has no button per field or per item: `async_show_form` has no button parameter, the
  selectors have no button selector, and `preview` only previews an entity state [VERIFIED by the main session:
  installed `data_entry_flow.py` and `helpers/selector.py`]. Hence one page with a dropdown, not one button per
  reminder.
- `async_show_menu(*, step_id, menu_options, sort=False, description_placeholders=None)`: a **menu can carry
  description placeholders** (but no `errors`) [VERIFIED: installed `data_entry_flow.py`, lines 935-962]. So the
  result of a test can be shown on a menu, which also gives the navigation buttons.
- Choosing a menu option `x` calls `async_step_x(None)` (lines 424-428, 536-547); an option `init` therefore shows
  the main menu again (`async_step_init(None)`). Every result's `step_id` must have its `async_step_<id>` method,
  checked when the result is returned (`_raise_if_step_does_not_exist`, lines 597-628), so the result menu needs a
  method `async_step_test_result` [VERIFIED: same file].
- `SelectSelectorConfig.options` accepts `{"value": str, "label": str}` dicts; the label is a plain string, and
  `translation_key` translates labels **per value** from the translation files [VERIFIED: installed
  `helpers/selector.py`, lines 1938-1993]. Our values are dynamic (`o-15`, `d2`), so they cannot be listed in a
  translation file: the labels are built in code from translated words (`SampleLabels`). Without `custom_value`, the
  selector refuses any value not offered, before our step runs (lines 1999-2019; `data_entry_flow.py` 392-422).
- `async_show_progress` with a `progress_task` exists (lines 864-904); not used (left out below).

**Steps and navigation.**

```python
_STEP_TEST: Final = "test"                 # form: the dropdown
_STEP_TEST_RESULT: Final = "test_result"   # menu: the result, then "test another" or "back to the menu"
_MENU_OPTIONS: Final = (_STEP_GENERAL, _STEP_REMINDERS, _STEP_ALL_DAY, _STEP_TEXTS, _STEP_TEST, _STEP_SAVE)
_TEST_RESULT_OPTIONS: Final = (_STEP_TEST, _STEP_INIT)
```

```
menu init --"Test a reminder"--> form test --choice "Back to the menu"--> menu init
                                     |
                                     +--a reminder--> send --> menu test_result --"Test another reminder"--> form test
                                                                               --"Back to the menu"------> menu init
```

- A form cannot lead to the menu without being submitted, so the dropdown itself holds a last choice "Back to the
  menu, send nothing" (`TEST_CHOICE_BACK`): submitting it returns to `init` and sends nothing. This is the only way
  out of the `test` form other than sending; closing the dialog would discard the unsaved pages (13.2).
- After a send, the result is a **menu** (`test_result`): its description lists the result per service and its two
  options are "Test another reminder" (`test`, the form again, pre-filled with the reminder just tested) and "Back
  to the menu" (`init`). No submit-only result form is needed, and the user never has to send twice to leave.

**Flow attributes** (added to `NeverMissOptionsFlow.__init__`): `_labels: SampleLabels | None = None` (loaded once),
`_test_choice: str | None = None` (last value submitted), `_test_report: dict[str, str] | None = None` (the
placeholders of the result menu).

**Private helpers** (`config_flow.py`):

```python
async def _async_labels(self) -> SampleLabels: ...          # once per flow: await i18n.async_load_sample_labels(self.hass)
def _known_effective(self, defaults: DefaultTexts) -> dict[str, Any]: ...
    # {k: v for k, v in self._effective().items() if k in default_options(defaults)}; also used by async_step_save
    # (which computes the same dict today inline: moved, not duplicated)
def _effective_config(self, defaults: DefaultTexts) -> NotifierConfig: ...
    # NotifierConfig.from_entry(self.config_entry.data, self._known_effective(defaults), defaults): the pages
    # accepted in this flow, else what the entry stores, else the defaults; pure, needs no coordinator
def _test_form(self, choices: list[tuple[str, str]], suggested: Mapping[str, Any],
               errors: dict[str, str]) -> ConfigFlowResult: ...
def _results_text(results: Mapping[str, str]) -> str: ...   # module level: "\n".join(f"- `{name}`: {result}")
```

**`async_step_test(user_input=None)`:**

```python
defaults = await self._async_defaults()
labels = await self._async_labels()
config = self._effective_config(defaults)
choices = [*sample_choices(config, labels), (TEST_CHOICE_BACK, labels.back)]
errors: dict[str, str] = {}
if user_input is not None:
    value = user_input[FORM_TEST_REMINDER]            # one of the values offered (checked by the selector)
    if value == TEST_CHOICE_BACK:
        return await self.async_step_init()
    self._test_choice = value
    messages = sample_messages(value, config, dt_util.utcnow(), dt_util.get_default_time_zone(),
                             calendar_name(self.hass, config.calendar_entity_id), self.hass.config.language,
                             labels.event_name)
    if messages:
        results = await async_send_each(self.hass, [(m.service, m.title, m.message) for m in messages])
        self._test_report = {"reminder": dict(choices)[value], "results": _results_text(results)}
        return await self.async_step_test_result()
    errors = {"base": "no_recipients"}
default = self._test_choice if self._test_choice in dict(choices) else choices[0][0]
return self._test_form(choices, {FORM_TEST_REMINDER: default}, errors)
```

- `_test_form`: `probatio.Schema({probatio.Required(FORM_TEST_REMINDER): SelectSelector(SelectSelectorConfig(
options=[{"value": v, "label": l} for v, l in choices], mode=SelectSelectorMode.DROPDOWN))})`, pre-filled with
  `add_suggested_values_to_schema`, `step_id="test"`, `errors`, `last_step=False`. Single choice: no `multiple`,
  no `custom_value`, no `translation_key`, no `sort` (the order is meaningful).
- Pre-fill: the reminder tested last in this flow while it is still offered, else the first choice (a reminder, or
  "Back to the menu" when nothing can be tested).
- `{"base": "no_recipients"}`: only when the chosen reminder has nobody to go to, i.e. the effective `recipients`
  list is empty (and, for the missed notice, the fallback list too). The pages never accept that (`no_recipients`,
  13.4), so it is reachable only with an entry edited by hand; the existing message "Choose at least one recipient."
  points to the General page. Nothing is sent.
- The sends take up to `SEND_TIMEOUT_S` (20 s, in parallel); the submit waits for them [DEDUCED: the frontend shows
  its usual busy state while the step runs].

**`async_step_test_result(user_input=None)`:** `self._test_report is None` (only reachable by a direct call: the
step is never offered before a test) → `return await self.async_step_test()`; else `return self.async_show_menu(
step_id=_STEP_TEST_RESULT, menu_options=list(_TEST_RESULT_OPTIONS), description_placeholders=self._test_report)`.

**What is tested: the effective configuration.** `_effective_config` reads the values accepted on the pages of this
flow, **saved or not**, so the user can edit a text, test it, and only then choose Save. Choosing Save afterwards is
unchanged (13.2): the test changes nothing in `_pending`, so testing alone and saving gives no change and no reload.

**The choices** (`sample.sample_choices`, pure), in this order (the order of the reminder lists, 9):

| kind / condition                                    | value    | label (en / fr), `{duration}` replaced                                                        |
| --------------------------------------------------- | -------- | --------------------------------------------------------------------------------------------- |
| timed, `timed_mode == notify`, rule offset `< 0`    | `o-15`   | "Timed events: 15min before" / "Événements horaires : 15min avant"                            |
| timed, notified, rule offset `0` (box ticked)       | `o0`     | "Timed events: reminder at the start" / "Événements horaires : rappel au début"               |
| timed, notified, rule offset `> 0`                  | `o30`    | "Timed events: 30min after the start" / "Événements horaires : 30min après le début"          |
| all-day, `all_day_mode == notify`, rule days `>= 1` | `d1`     | "All-day events: 1d before" / "Événements de journée entière : 1d avant"                      |
| all-day, notified, rule days `0` (box ticked)       | `d0`     | "All-day events: reminder on the day" / "Événements de journée entière : rappel le jour même" |
| `missed_enabled` and at least one kind notified     | `missed` | "Missed notice" / "Avis manqué"                                                               |
| always (added by the flow, last)                    | `back`   | "Back to the menu, send nothing" / "Retour au menu, sans envoi"                               |

- Values are the step ids (`ReminderRule.step_id`, `AllDayRule.step_id`), unique by construction (offsets and days
  are unique, 9). Timed rules in `config.reminders` order (offsets ascending), all-day rules in
  `config.all_day_reminders` order (days descending), as `NotifierConfig.from_entry` sorts them.
- `{duration}`: `validation.format_duration_minutes(abs(offset))` for timed rules, `validation.format_days(days)` for
  all-day rules, i.e. **the compact display of the reminder lists** (`15min`, `4h05`, `1d2h`, `2d`), so a label
  shows the duration exactly as written in the list. Not the humanised wording of the messages: `humanize_minutes`
  drops the minutes above one day (`1d` and `1d30min` would both read "1 day", two identical labels), the compact
  display is exact and round-trips (9.1). The sign is carried by the word ("before" / "after the start").
- **Only the notified kinds are listed.** A rule of an ignored kind is stored but never sent (7, "Steps"); offering
  it would test a message that cannot happen. Likewise, the missed notice is listed only when missed notices are on
  and something is notified (no notice can be created otherwise, 10.4). Switching a kind to notify on its page, then
  opening the test page, lists it (effective values). Open question T-a.

**The fictitious event** (`sample.sample_event`, pure). `now` is the current time in UTC truncated to the minute
(`replace(second=0, microsecond=0)`), as a real step is due on a whole minute. Placed so that the reminder is due
**now**, which makes every marker of 8 match that reminder:

| value            | event (summary = `SampleLabels.event_name`; description and location empty)                                        | status at `now` | text used (`planner.choose_text`) | e.g. markers                                                             |
| ---------------- | ------------------------------------------------------------------------------------------------------------------ | --------------- | --------------------------------- | ------------------------------------------------------------------------ |
| `o<n>`, `n < 0`  | timed, `start = now - n min` (in the future), `end = start + 1 h`                                                  | `future`        | the rule's text                   | `-15`: `{minutes_until}` 15, `{event_date}` "15 min", `{minutes_ago}` 0  |
| `o0`             | timed, `start = now`, `end = now + 1 h`                                                                            | `ongoing`       | the rule's text (start step)      | `{minutes_until}` 0, `{minutes_ago}` 0, `{event_date}` "0 min"           |
| `o<n>`, `n > 0`  | timed, `start = now - n min`, `end = now + 1 h`                                                                    | `ongoing`       | the rule's text (offset `>= 0`)   | `30`: `{minutes_ago}` 30                                                 |
| `d<n>`, `n >= 1` | all-day, one day: `start = local_midnight(today_local + n days)`, `end = local_midnight(today_local + n + 1 days)` | `future`        | the rule's text                   | `{days_until}` n, `{event_date}` `humanize_days(n)` ("1 day" / "1 jour") |
| `d0`             | all-day, today: `start = local_midnight(today_local)`, `end = local_midnight(today_local + 1 day)`                 | `ongoing`       | the rule's text (`d0`)            | `{days_until}` 0                                                         |
| `missed`         | timed notified: timed, `start = now - config.expiry`, `end = now + 1 h`; else (all-day only): the `d0` event above | `ongoing`       | `config.missed_text`              | `{minutes_ago}` = the expiry (e.g. 30), `{missed_by}` per recipient      |

- `today_local = now.astimezone(tz).date()`; `local_midnight` is the existing `models.local_midnight(date, tz)`. Dates
  are shifted with `timedelta(days=...)` on a `date` (calendar days), as in the planner (2, 7).
- `end = now + 1 h` (or `start + 1 h` before the start) keeps the event from being over, so `choose_text` never picks
  `past_text`; and the rule's text is picked in every row [DEDUCED from `choose_text` as built: `ongoing_text` only
  for an early step once started, which never happens here]. The test therefore always shows the reminder's own
  text, as a real send at its moment does; `ongoing_text` and `past_text` are not testable here (23.10, T-d).
- The missed sample: a notice is created when the start step expires undelivered (10.4), i.e. at the earliest
  `start + expiry`; so `start = now - expiry`. An all-day-only configuration uses today's all-day event.
- Accepted difference: a real all-day reminder is sent at `all_day_time`, the test at once, so time-of-day markers
  (`{minutes_until}`, `{minutes_ago}`) of an all-day test show the values of now; `{days_until}`, `{event_date}` and
  `{event_start}` match.

**The messages** (`sample.sample_messages`, pure), same render path as a real delivery of a single item
(`coordinator._render_delivery`, 6.1):

```python
@dataclass(frozen=True, slots=True)
class SampleMessage:
    service: str
    title: str
    message: str

def sample_choices(config: NotifierConfig, labels: SampleLabels) -> list[tuple[str, str]]: ...   # (value, label), table
def sample_event(value: str, config: NotifierConfig, now: datetime, tz: tzinfo, name: str) -> CalendarEventData: ...
def sample_messages(value: str, config: NotifierConfig, now: datetime, tz: tzinfo, calendar_name: str, lang: str,
                  event_name: str) -> list[SampleMessage]: ...
    # raises ValueError when `value` is not a value of sample_choices(config, ...) other than "back" (a bug: the
    # selector only lets offered values through)
```

- Naming: no public name of `sample.py` or `models.py` starts with `test` / `Test`. Test modules import them, and
  pytest would collect a function `test_*` as a test (and warn on a class `Test*` with an `__init__`) [DEDUCED from
  pytest's default `python_functions` / `python_classes` patterns]. Hence `sample_choices`, `sample_messages`,
  `SampleMessage`, `SampleLabels`, `async_load_sample_labels`. Upper-case constants (`TEST_LABEL_KEYS`,
  `TEST_CHOICE_*`, `TK_TEST_*`) and the translation keys `test_*` are not affected.
- A reminder `s`: `event = sample_event(...)`; `context = build_context(event, now, tz, calendar_name, lang)`; `text =
choose_text(s, event_status(event, now), config)`; title context = `context` when `config.group` is off (a lone
  step, as `_render_delivery`), else `{"calendar_name": calendar_name}` (a grouped message has no event in its
  title); `title = render_title(config.title_text, title_context)`, `message = render_message(text, context)`; one
  `SampleMessage` per name of `config.recipients` (a step never goes to the fallback recipients).
- The missed notice: title = `render_title(config.title_text, {"calendar_name": calendar_name})` (a notice delivery
  never carries the event in its title); for each `R` of `config.recipients` the context has `missed_by=(R,)` (its
  own notice); for each `F` of `config.fallback_recipients`, `missed_by=config.recipients` (a fallback notice naming
  every recipient, the case "all of them missed it", 10.4); `message = render_message(config.missed_text, context)`.
- `render_title` / `render_message` cap the lengths (`TITLE_MAX_LEN`, `MESSAGE_MAX_LEN`) as real sends do.
- An empty result (no recipient, and for the missed notice no fallback either) → the flow's `no_recipients` error.

**Sending.** `sender.async_send_each(hass, [(m.service, m.title, m.message) ...])` (11.2): concurrently, outside the
queue, through the same `async_send` as real reminders (same timeout, same error texts). **Nothing is recorded:** no
pending item, no ledger entry, no store write, no change to `_pending` or to the entry, no bus event (the existing
`test_notification` action fires none either [VERIFIED by reading `coordinator.async_test_notification`]), no
coordinator call. So the test works when the entry is not loaded (setup error, disabled after being loaded, still
starting) [DEDUCED: only `hass.services` and `hass.states` are used]; whether Home Assistant offers the Options
button for such an entry is the frontend's matter and was not checked. A test sent while a pass sends the real
reminder simply gives two messages.

**The result menu.** Placeholders: `{reminder}` = the label of the tested choice; `{results}` = one Markdown list
line per service, in the order of the messages: ``- `mobile_app_pixel`: ok`` or ``- `mobile_app_ipad`: Service
notify.mobile_app_ipad not found`` (the error text of `SendResult`, at most 255 characters, English as in the
`last_error` sensor). Service names in backticks so that Markdown never reads their underscores [DEDUCED: step
descriptions are rendered as Markdown by the frontend]. `ok` is not translated (placeholder values are not
translated; it is also the value the `test_notification` action returns). The description recalls that "ok" means
the service accepted the message, not that it reached the device (fact 0.1.3).

**Translations** (18, revision 16). **Tests** (21). **Build** (22, items 36-40).

**Left out, and why.**

- A button per reminder on the reminder pages: impossible in a form (facts).
- A progress screen while sending (`async_show_progress` with a task): at most 20 s, concurrent; the plain submit is
  simpler and a progress step adds two steps and translations. Can come later if the wait is felt.
- Choosing which recipients receive the test: the test is meant to show what a real reminder does, so it goes where
  that reminder would go.
- Testing `ongoing_text` / `past_text` (texts of a late reminder): not reminders the user set; they would need a
  late sample event and a second dimension in the dropdown (T-d).
- A sample description / location: the fictitious event has none, as many real events; `{event_description}` and
  `{event_location}` render empty (8). T-e.
- Changing the `test_notification` action: unchanged by decision; it keeps its generic test message.

### 13.6 Hide events and replace words (revision 17, specification)

Owner request (verbatim, French): "Mettons en place deux fonctionnalités : 1. La possibilité de masquer des
évènements. Par exemple : "poubelle" va ignorer tous les évènements dont le nom est "sortir les poubelles". On donne
la possibilité de masquer des mots (avec un add pour plusieurs mots) ou un pattern (séparé). 2. On donne la
possibilité de remplacer des mots. Par exemple : " - anniversaire" est remplacé par "". Mon événement "Bastien -
anniversaire" deviens "Bastien"." Scope decided by the main session, owner informed (`CLAUDE.md`, "Owner decisions on
hiding events and replacing words"; rows W1 and W2 of 23.11).

**Goal and scope.** In: (W1) a page `hide` with a list of words and one optional regular expression; an event whose
title matches is treated as absent from the calendar, timed and all-day alike. (W2) a page `replace` with an ordered
list of `{search, replace}` pairs applied to the title shown in messages. Out, and why: matching on the description
or the location (the owner spoke of the title only; one more field per rule for no stated need); accent-insensitive
replacement (the positions of a match in a decomposed title do not map back to the original text without extra
code; case-insensitive is enough for the owner's example); regular expressions in replacements (literal text answers
the request; one pattern field already exists for hiding); a per-event preview of the filters (no form can show it
without a test title field; the README gives examples); logging of hidden events (H-b).

**Facts.**

- `TextSelectorConfig` has `multiple: bool` (default `False`); with `multiple`, `TextSelector.__call__` requires a
  `list` (else `Invalid("Value should be a list")`) and checks each item with `probatio.Schema(str)`, returning the
  list unchanged; an empty list and empty strings pass [VERIFIED: installed `.venv/lib/python3.14/site-packages/
  homeassistant/helpers/selector.py` (2026.11.2), lines 2257-2318, read, not run].
- Frontend: `ha-selector-text` with `multiple` renders `ha-input-multi`: one input per item, a remove (trash) button
  per item, and an add button below whose label is the localised `ui.components.multi-textfield.add_item` with the
  field label as `{item}` (else "Add"); adding appends `""`; **empty strings are kept** in the emitted list
  [VERIFIED for the frontend `dev` branch: `src/components/ha-selector/ha-selector-text.ts` and
  `src/components/input/ha-input-multi.ts`, read through a fetch summary (stored copies of 2026-12-04); DEDUCED for
  the frontend shipped with 2026.11.2, not read]. This is the owner's "avec un add pour plusieurs mots"; our code
  drops the blank items.
- The `ObjectSelector` facts of 13 (revision 11) apply to the replacements list unchanged.
- Python's `re`: `compile(pattern, flags=0)` and `search(pattern, string, flags=0)` take **no timeout**; `re.sub`
  processes backslash escapes and group references (`\n`, `\1`) in a **string** `repl`; a function `repl` "returns
  the replacement string" (used as is [DEDUCED from the wording]); possessive quantifiers and atomic groups exist since
  3.11 [VERIFIED: `https://raw.githubusercontent.com/python/cpython/3.13/Doc/library/re.rst`, read through a fetch
  summary]. Consequences: a pathological pattern runs in the event loop for as long as it backtracks (guard below),
  and replacements use a function `repl` so that a `\` typed by the user is inserted literally.
- `unicodedata.normalize("NFKD", ...)` splits `é` into `e` + a combining accent, which `unicodedata.combining`
  identifies; `œ`, `æ`, `ø` have no decomposition and stay as they are [DEDUCED from the Unicode data as
  remembered; covered by `test_titles.py`].

**Pure module `titles.py`** (imports `const` only, and the stdlib `re`, `unicodedata`, `logging`):

```python
@dataclass(frozen=True, slots=True)
class Replacement:
    search: str          # literal text, as typed (leading / trailing spaces kept), never blank
    replace: str         # as typed, may be ""

@dataclass(frozen=True, slots=True)
class TitleRules:
    words: tuple[str, ...] = ()                    # NORMALISED words (normalize_title), non-empty, unique
    pattern: re.Pattern[str] | None = None         # compiled with re.IGNORECASE; None = no pattern
    replacements: tuple[Replacement, ...] = ()     # in the order of the list
    @classmethod
    def from_options(cls, words: object, pattern: object, replacements: object) -> TitleRules: ...
        # tolerant, never raises (stored values are written by our flow; O6: no tolerance beyond dropping):
        # words -> hidden_words(words), each normalised, empties and duplicates dropped;
        # pattern -> compile_pattern(pattern) when it is a str whose strip() is not empty; a value that does not
        #   compile (hand-edited entry) -> None and one warning "The hidden pattern of ... cannot be used: ...";
        # replacements -> replacement_list(replacements).
        # Lengths are not checked here (the form checks them, as for the expiry bounds).
    def is_hidden(self, title: str) -> bool: ...
        # normalised = normalize_title(title)
        # any(word in normalised for word in self.words)
        #   or (self.pattern is not None and self.pattern.search(title) is not None)   # ORIGINAL title
    def display(self, title: str) -> str: ...
        # result = title; for each replacement in order:
        #   result = re.sub(re.escape(r.search), <function returning r.replace>, result, flags=re.IGNORECASE)
        #   result = result[:EVENT_FIELD_MAX_LEN]      # bounds growth (search >= 1 char, replace <= 200 chars)
        # result = " ".join(result.split()); return result or title   # empty result -> the original title
        # No replacement -> `title` unchanged (no whitespace collapsing either).

def normalize_title(text: str) -> str: ...
    # NFKD, drop the characters for which unicodedata.combining() is non-zero, casefold(), then " ".join(split()):
    # "  Sortir les  Poubelles " -> "sortir les poubelles"; "Évènement" -> "evenement"; "Straße" -> "strasse"
def hidden_words(raw: object) -> list[str]: ...
    # stored / submitted shape: [] when raw is not a list or tuple; else its str items stripped, blank ones dropped,
    # duplicates dropped on their normalised form (first kept, as typed), order kept; a word whose normalised form
    # is empty (only combining marks) dropped. Used by from_options, validation and the form pre-fill.
def replacement_list(raw: object) -> list[Replacement]: ...
    # [] when raw is not a list or tuple; each item that is a Mapping whose ITEM_SEARCH is a str with a non-blank
    # strip(); ITEM_REPLACE read as the str value, else "" (absent or not a str); other items dropped; order kept.
def compile_pattern(text: str) -> re.Pattern[str]: ...
    # re.compile(text, re.IGNORECASE); OverflowError / RecursionError are re-raised as re.error(str(err)) so the
    # callers catch one exception type [DEDUCED: what re.compile may raise besides re.error on extreme input]
```

- Normalisation is applied to both sides of a word match: case, accents and repeated spaces never matter, and a word
  matches **anywhere** in the title, also inside a longer word: `poubelle` hides "Sortir les poubelles" (the owner's
  example), but `art` also hides "Départ" (23.11, H-a).
- The pattern is searched (`re.search`, not `fullmatch`) in the **original** title, case-insensitive, accents as
  they are. A user who wants the whole title writes `^...$`.
- `display` is case-insensitive and literal: `" - anniversaire"` matches `" - Anniversaire"`, not `" - anniversaíre"`.
  A function `repl` is required (fact above); a closure created in the loop trips ruff `B023`, so the developer
  builds it once per replacement (for example a small module-level `_literal(text) -> Callable[[re.Match[str]], str]`).
- Names: nothing public starts with `test` (13.5 rule).

**Stored options and `NotifierConfig`** (`const.py`, `models.py`):

- `CONF_HIDDEN_WORDS` (`list[str]`, the words **as typed**, cleaned by `hidden_words`), `CONF_HIDDEN_PATTERN` (`str`,
  the pattern as typed, `""` = none), `CONF_REPLACEMENTS` (`list[{"search": str, "replace": str}]`, as typed, in
  order). Defaults `[]`, `""`, `[]`, in `default_options` (so `save` keeps them, 13.2) and not in `strip_defaults`
  (no language). The words are stored as typed, not normalised, so the form shows them back as written.
- `NotifierConfig.titles: TitleRules = TitleRules()`, last field; `from_entry` sets it with
  `TitleRules.from_options(options.get(CONF_HIDDEN_WORDS), options.get(CONF_HIDDEN_PATTERN),
options.get(CONF_REPLACEMENTS))`. The default instance is frozen and hashable, so it is an allowed dataclass default
  [DEDUCED from the `dataclasses` rule that refuses unhashable defaults].
- The pattern is compiled **once per setup** (in `from_entry`), not per pass; the words are normalised once too.

**Where hiding acts** (an event is hidden when `config.titles.is_hidden(event.summary)`):

| place                                | effect                                                                                                                                                                                                                                 |
| ------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `planner.build_steps`                | the event gets no step, whatever its kind (7)                                                                                                                                                                                          |
| `planner.ignored_events`             | the event is never logged as ignored (6.1)                                                                                                                                                                                             |
| `catchup.reconcile`                  | nothing new: with no step, a queued step of the event is cancelled (`CANCELLED`) when the window covers it, as for a vanished event; and an unseen expired start step creates no notice (rule 4 needs a step)                          |
| `catchup.apply_config` (every setup) | pending items **and** notices (own and fallback) whose stored event copy is hidden are dropped, without ledger entry nor transition (10). Needed for notices, which `reconcile` never cancels; it also drops the pending items at once |
| `planner.read_window`                | unchanged: hidden events are read, then dropped                                                                                                                                                                                        |
| `sample` (test page)                 | not applied: the test page always sends the chosen reminder, with the fixed "Test event" title                                                                                                                                         |

An options save reloads the entry (`OptionsFlowWithReload`), so a newly hidden event is dropped by `apply_config` at
that reload and by `build_steps` at every pass after it. **Un-hiding** (word removed, save, reload): the event is
planned again at the next pass. A step dropped by `apply_config` left no ledger entry, and a step cancelled by
`reconcile` left `CANCELLED`, which does not block re-queueing (F3), so a step **still due** is queued and sent
(`attempts` from 0); a step sent before the event was hidden stays `SENT` and is not sent again; a step that became
due and expired while the event was hidden is not recorded and creates no notice, because the passes kept scanning
(`notify_at <= last_scan_at`, 10.1 rule 4) [DEDUCED from 10.1]. The event key does not depend on the filters, so
nothing is re-keyed.

**Where replacements act.** Only in `templates.build_context`: `"event_name": titles.display(event.summary)` through
the new keyword-only argument `titles: TitleRules = TitleRules()`. So `{event_name}` in every text **and** in the
title of a lone step (whose title context is the step's context, 6.1) shows the replaced title; grouped and notice
titles carry no event (unchanged). Callers pass `titles=self._config.titles` (`coordinator._render_delivery`, both
calls) and `titles=config.titles` (`sample.sample_messages`, both calls): the test page goes through the same path,
so a replacement that matches "Test event" / "Événement de test" applies there too (accepted, R-d). **Not**
replaced (original title kept): the event key and the stored event copies (4.3, 5.1), `Transition.event_name`, so the
bus events (12), `ErrorInfo` / `SuccessInfo` and the `last_error` / `last_success` sensors, the `items` attribute of
the `pending` sensor (15), the ignored-event log line (6.1). Reason: these identify the event in the source, for
automations and debugging; the request is about the wording of the notification (R-a). `{event_description}` and
`{event_location}` are not touched.

**Options flow** (`config_flow.py`).

```python
_STEP_HIDE: Final = "hide"
_STEP_REPLACE: Final = "replace"
_MENU_OPTIONS: Final = (_STEP_GENERAL, _STEP_REMINDERS, _STEP_ALL_DAY, _STEP_HIDE, _STEP_REPLACE, _STEP_TEXTS,
                        _STEP_TEST, _STEP_SAVE)
```

`async_step_hide(user_input=None)` / `async_step_replace(user_input=None)` follow the page pattern of 13.2 (defaults,
effective pre-fill, validate, `_pending.update(...)`, back to the menu; on error the form again with the submitted
values; form built by `_hide_form(suggested, errors, placeholders)` / `_replace_form(...)`, `last_step=False`). No
cross-page rule involves them: `save` and `validate_combination` are unchanged, and `_PAGE_FIELDS` keeps its two
entries (a combination error never reopens these pages).

Page `hide`, fields in this order, both `probatio.Optional`:

```python
probatio.Optional(CONF_HIDDEN_WORDS): TextSelector(TextSelectorConfig(multiple=True)),
probatio.Optional(CONF_HIDDEN_PATTERN): TextSelector(),
```

- Pre-fill: `{CONF_HIDDEN_WORDS: hidden_words(effective[CONF_HIDDEN_WORDS]), CONF_HIDDEN_PATTERN:
effective[CONF_HIDDEN_PATTERN] if it is a str else ""}`.
- Submit: `found = validate_hide(user_input)`; valid → `self._pending.update(hide_options(user_input))`. An absent
  key reads as `[]` / `""` (the frontend may omit an emptied optional field [DEDUCED]).

Page `replace`, one field:

```python
probatio.Optional(CONF_REPLACEMENTS): ObjectSelector(ObjectSelectorConfig(
    multiple=True,
    fields={
        ITEM_SEARCH: {"required": True, "selector": TextSelector()},
        ITEM_REPLACE: {"required": False, "selector": TextSelector()},
    },
    label_field=ITEM_SEARCH,          # the row shows the text searched ...
    description_field=ITEM_REPLACE,   # ... and its replacement under it (nothing when empty)
    translation_key=CONF_REPLACEMENTS,
)),
```

- `replace` is **not** required: an empty replacement is the owner's example, and a required field may be refused
  empty by the frontend [DEDUCED, U-a of 23.6]. `search` is required like the reminder durations; an item without
  the key gives the untranslated `InvalidData` of the selector (13), an item with `""` reaches our `empty_search`.
- Pre-fill: `[{ITEM_SEARCH: r.search, ITEM_REPLACE: r.replace} for r in replacement_list(effective[...])]`, in the
  stored order (no sorting: order matters).
- Submit: `found = validate_replacements(user_input)`; valid → `self._pending.update(replacement_options(user_input))`.

**Validation** (`validation.py`, pure; new public codes in `__all__`):

```python
ERROR_INVALID_PATTERN: Final = "invalid_pattern"              # placeholder {error}
ERROR_PATTERN_MATCHES_EMPTY: Final = "pattern_matches_empty"  # no placeholder
ERROR_EMPTY_SEARCH: Final = "empty_search"                    # no placeholder

def validate_hide(user_input: Mapping[str, Any]) -> list[FieldError]: ...
def hide_options(user_input: Mapping[str, Any]) -> dict[str, Any]: ...
    # {CONF_HIDDEN_WORDS: hidden_words(user_input.get(...)), CONF_HIDDEN_PATTERN: pattern or ""}; called once valid
def validate_replacements(user_input: Mapping[str, Any]) -> list[FieldError]: ...
def replacement_options(user_input: Mapping[str, Any]) -> dict[str, Any]: ...
    # {CONF_REPLACEMENTS: [{"search": s, "replace": r}, ...]} as typed, blank rows dropped; called once valid
```

| check (in this order, per field)                                                                   | field            | code                                     |
| -------------------------------------------------------------------------------------------------- | ---------------- | ---------------------------------------- |
| a word (after `strip()`) longer than `FILTER_TEXT_MAX_LEN`                                         | `hidden_words`   | `text_too_long` `{max}` (`200`)          |
| pattern: not a str or `strip()` empty → no pattern, no error (stored `""`)                         | —                | —                                        |
| pattern longer than `FILTER_TEXT_MAX_LEN` (raw length, not compiled)                               | `hidden_pattern` | `text_too_long` `{max}` (`200`)          |
| pattern does not compile (`compile_pattern` raises `re.error`)                                     | `hidden_pattern` | `invalid_pattern` `{error}` = `str(err)` |
| pattern matches the empty text (`compiled.search("") is not None`: `x\|`, `.*`, `a?`, `^$`)        | `hidden_pattern` | `pattern_matches_empty`                  |
| replacement item: not a mapping → skipped; `search` and `replace` both blank → skipped (empty row) | —                | —                                        |
| replacement item: `search` blank (`strip()` empty), `replace` not blank                            | `replacements`   | `empty_search`                           |
| replacement item: `search` or `replace` longer than `FILTER_TEXT_MAX_LEN`                          | `replacements`   | `text_too_long` `{max}` (`200`)          |

- Words: blank items dropped and duplicates (normalised) merged **silently** (the frontend keeps empty inputs, fact
  above); no "no words" error, an empty list is valid. Duplicate searches are allowed (applied in order; the second
  usually finds nothing). An empty replacement list is valid.
- The pattern is kept **as typed** (not stripped: spaces may be meaningful in a regular expression); only a blank
  value means "none". The search is kept as typed too (leading and trailing spaces are part of it, as in the owner's
  `" - anniversaire"`); whether the frontend trims an input is not verified (R-b).
- `{error}` is Python's English message (`missing ), unterminated subpattern at position 0`), like the untranslated
  send errors of the test page; placeholder values are never translated.
- One cap for the four texts keeps a single `{max}` value per page (`_form_errors` merges the placeholders of all
  fields shown).

**Guard against slow patterns** (pragmatic, H-c). `re` has no timeout (fact above), and the pattern runs in the event
loop for each event read, every minute. Guards: the pattern is at most 200 characters; titles are at most
`EVENT_FIELD_MAX_LEN` (500) characters (4.2); the pattern is compiled once per setup; only an administrator can edit
options; a pattern matching the empty text is refused (the common typo that would hide everything). Not guarded: a
pattern with nested quantifiers such as `(a+)+$` can take exponential time on a crafted title. The README warns about
it and suggests simple patterns (alternatives of plain words, anchors). Left out, as more code than the risk deserves
for a single-household option: refusing nested quantifiers by a heuristic, or matching in an executor thread (a
runaway match cannot be stopped there either).

**Restart.** Nothing new is persisted outside the entry options: `TitleRules` is rebuilt from the options at every
setup, and `apply_config` enforces the hiding on the stored queue at every setup (idempotent).

**What the user sees.** Menu entries "Hide events" / "Masquer des événements" and "Replace words" / "Remplacer des
mots" after the two reminder pages. The hide page: a list of word inputs with an add button and a trash button per
word, then a single text field for the expression. The replace page: a list like the reminder lists, each row
showing the text searched and its replacement. Hidden events never produce a message; replaced titles appear in the
messages only.

### 13.7 Recipients are notify entities (revision 18, specification)

Owner decision N1 (23.12), verbatim: "Je veux uniquement le système le plus récent." Applies to `recipients` and
`fallback_recipients` (config step `user`, options page `general`), to every send (queue, test page,
`test_notification`) and to everything that names a recipient. Revises Q17 and the offering part of 13.4.

**Facts.**

- `notify.send_message` is an **entity service** with `message` (required) and `title` (optional) [VERIFIED by the
  main session: `homeassistant/components/notify/services.py:33-40`, branch `dev`].
- `NotifyEntity.async_send_message` passes the title only when the entity supports `NotifyEntityFeature.TITLE`;
  otherwise the title is **silently dropped** [VERIFIED by the main session: `notify/entity.py:79-90`].
- An entity service called on a referenced entity that does not exist or is unavailable **does not raise**: the
  entity is skipped (`entity_candidates` filtered on `available`) and only a log line "referenced entities missing"
  is written [VERIFIED by the main session: `helpers/service.py:747-764`]. Hence the pre-check in the sender: without
  it a send to a missing phone would be counted as delivered.
- `mobile_app` provides one `NotifyEntity` per phone besides its legacy services [VERIFIED by the main session:
  `mobile_app/notify.py:66-84`]. Its entity declares `NotifyEntityFeature.TITLE` and, on the cloud push path,
  **raises** `HomeAssistantError` on a non-success HTTP status, a timeout or a client error, where the legacy service
  only logs (fact 0.1.3) [VERIFIED: `mobile_app/notify.py` on `dev`, read through a fetch summary (stored copy of
  2026-10-30), not run]. Failures on the local push channel are handled inside `PushChannel` [DEDUCED: not read]. So
  the entity path reports more failures than the legacy one, which makes retry useful for phones.
- `EntitySelector.__call__` validates each value with `cv.entity_id_or_uuid`, checks the configured `domain` and
  the include / exclude lists, and with `multiple` requires a list and checks each item; it **never looks at the
  state machine**, so a stored entity id that does not exist right now passes [VERIFIED: `helpers/selector.py` on
  `dev`, read through a fetch summary (stored copy of 2026-10-23), not run; DEDUCED identical in 2026.11.2].
  `cv.entity_id_or_uuid` accepts a valid entity id or a 32-character lowercase hex registry id, else raises
  `Invalid` [VERIFIED: `helpers/config_validation.py` on `dev`, same way]. A bare name such as `mobile_app_pixel` has
  no dot, so it is not a valid entity id [DEDUCED: `core.valid_entity_id` requires `<domain>.<object_id>`, not
  re-read] and is refused by the selector.
- The manifest declares `notify` in `dependencies` [VERIFIED: `manifest.json`], so the `notify` integration, and with
  it `notify.send_message`, is set up before ours [DEDUCED: standard dependency order].

**Storage** (`options`, unchanged keys `recipients`, `fallback_recipients`): lists of notify entity ids, e.g.
`["notify.mobile_app_pixel_8"]`. The pending items, the ledger, the notices (`recipient`, `missed_by`) and the
bus events hold the same entity ids; they are opaque strings to the pure modules, which do not change.

Old bare names (owner rule O6: no migration, no compatibility code). An entry saved before revision 18 keeps its
bare names. What happens, with no code written for it:

- Every send to such a name fails with `Notify entity mobile_app_pixel not found` (sender pre-check below), is
  retried every minute until expiry, gives a missed notice for the start step, and shows in `last_error` and the
  send-problem binary sensor. Nothing is sent to a legacy service any more.
- Options page `general`: the form is shown (no crash: `add_suggested_values_to_schema` only sets suggested values,
  nothing validates them when the form is shown [DEDUCED]); the bare names appear as raw values in the picker
  [DEDUCED for the frontend]. Submitting them unchanged is refused by the selector (`InvalidData`, untranslated
  message "Entity mobile_app_pixel is neither a valid entity ID nor a valid UUID", step not run, fact above). The
  user removes them and picks the entities. Choosing **Save** without visiting `general` keeps them (the save step
  does not check the recipients, as before).
- The fix for the owner's own entry: delete the notifier and add it again (N-a, decided by the owner: no migration,
  no compatibility code).
- Queued items of the old names are dropped at the next setup after the recipients change (`catchup.apply_config`
  drops items whose recipient is no longer configured [VERIFIED by reading `catchup.py`, lines 481-505]). A step
  already delivered to an old name is not in the ledger of the new entity id, so it may be sent once more if still
  due. Accepted (nothing released).

**Selector** (`config_flow.py`), replacing `_service_selector`:

```python
_RECIPIENT_SELECTOR: Final = EntitySelector(EntitySelectorConfig(domain=NOTIFY_DOMAIN, multiple=True))
```

- One module constant used for both fields in both steps (no argument any more: nothing to offer by hand). Same
  shape as the calendar selector already built (`EntitySelectorConfig(domain=CALENDAR_DOMAIN)`).
- The frontend entity picker lists every notify entity of the state machine by friendly name, the same set as the
  targets of `notify.send_message` in an automation [DEDUCED: both filter entities on the `notify` domain]; the
  widget differs (an entity list with an add field, not the target chips of an action) [DEDUCED, open question N-c].
- No free typing: the picker only offers existing entities; a value outside the domain is refused by the selector
  (fact above).
- **Stored entities currently missing** (phone app removed, integration still loading): they stay pre-filled and
  are accepted unchanged on submit, since the selector does not check existence (fact). The frontend shows such a
  value by its raw entity id [DEDUCED]. Once removed, it cannot be picked again until it exists (accepted: the
  picker offers what exists). This keeps the effect of H1 without the union of names of 13.4.

**Config step `user`.**

```python
if not self.hass.states.async_entity_ids(NOTIFY_DOMAIN):
    return self.async_abort(reason="no_notify_entities")
```

- Abort renamed `no_notify_services` → `no_notify_entities` (same role, P-a). `hass.states.async_entity_ids(domain)`
  returns the entity ids of the state machine for that domain [DEDUCED: core API, not re-read]. An unavailable notify
  entity counts (it exists and is offered by the picker).
- On submit: `values = _with_recipient_lists(user_input)`, `validate_general(values)`, unique id, title and entry as
  built. The form uses `_RECIPIENT_SELECTOR` for both fields.

**Options page `general`.** `_general_form` loses the computation of `services` (the union of
`available_notify_services` and the stored / effective lists) and uses `_RECIPIENT_SELECTOR`. Everything else is
unchanged (validation, cross-page rule, pending values).

**Pure side.**

- `models.service_names(raw)` is renamed `models.recipient_ids(raw)` (same behaviour: `[]` unless a list or tuple;
  non-empty `str` items kept unchanged, duplicates dropped keeping the first). No alias (O6). Callers: `_as_names`,
  `validate_general`, `config_flow._with_recipient_lists`. The pure modules do not check the `notify.` prefix: the
  selector guarantees it for new values and the sender reports anything else (one place).
- `validation.validate_general`: unchanged logic; `no_recipients` and `fallback_overlap` stay. The placeholder of
  `fallback_overlap` keeps its name `{service}` and now holds an entity id (`"notify.mobile_app_ipad" is both a
recipient and a fallback recipient.`); renaming it would only churn three translation files.
- `sample.py`: `SampleMessage.service` is renamed `recipient`; `sample_messages` gains a keyword-only argument
  `names: Mapping[str, str]` (entity id → display name), used only to build `missed_by` (`names.get(r, r)` for each
  `r`), so the module stays free of `homeassistant`.

```python
@dataclass(frozen=True, slots=True)
class SampleMessage:
    recipient: str          # notify entity id
    title: str
    message: str

def sample_messages(value: str, config: NotifierConfig, now: datetime, tz: tzinfo, calendar_name: str, lang: str,
                    event_name: str, *, names: Mapping[str, str]) -> list[SampleMessage]: ...
```

**Sender** (`sender.py`, the only place that talks to notify):

```python
async def async_send(hass: HomeAssistant, entity_id: str, title: str, message: str) -> SendResult: ...
async def async_send_each(hass: HomeAssistant, messages: Sequence[tuple[str, str, str]]) -> dict[str, str]: ...
    # unchanged behaviour; tuples are (entity_id, title, message); result keyed by entity id
@callback
def recipient_name(hass: HomeAssistant, entity_id: str) -> str: ...
    # the ATTR_FRIENDLY_NAME of hass.states.get(entity_id) when it is a non-empty str, else entity_id; never raises
```

`async_send`, in order:

1. `state = hass.states.get(entity_id) if entity_id.startswith(f"{NOTIFY_DOMAIN}.") else None`; `None` →
   `_failure(f"Notify entity {entity_id} not found")`. Covers a bare name, another domain, a removed or disabled
   entity (no state).
2. `state.state == STATE_UNAVAILABLE` → `_failure(f"Notify entity {entity_id} is unavailable")`. `unknown` is a
   normal state (never sent through) and passes.
3. Call, under `asyncio.timeout(SEND_TIMEOUT_S)`:

   ```python
   data = {"message": message} | ({"title": title} if title else {})
   await hass.services.async_call(NOTIFY_DOMAIN, NOTIFY_SERVICE_SEND_MESSAGE, data,
                                  target={"entity_id": entity_id}, blocking=True)
   ```

   An empty title is not sent (it would only reach entities with the title feature as an empty title).

4. `TimeoutError` → `"Timeout after 20 s"`; any other `Exception` (`HomeAssistantError` from the entity,
   `ServiceNotSupported`, `ServiceNotFound`, `Invalid`) → `f"{type(err).__name__}: {err}"`, traceback at debug.
   The dedicated `ServiceNotFound` branch goes: `notify.send_message` exists whenever we are loaded (dependency
   fact), so it could only be a bug, reported by the generic branch. All texts truncated to 255 (`STATE_MAX_LEN`).

Accepted race: an entity that becomes unavailable between the check and the call is skipped by Home Assistant and
counted as sent [DEDUCED: window of microseconds within one event-loop turn; the check and the call do not yield
between them except inside `async_call`].

**The title.** Proposed: accept Home Assistant's drop for an entity without `NotifyEntityFeature.TITLE`, exactly as
an automation calling `notify.send_message` gets. The default texts keep the event in the message
(`default_*` texts name `{event_name}`, 18.1), and the default title is only `{calendar_name}`, so nothing essential
is lost. **Decided by the owner (N-b): accepted**, the title is not prepended. Alternative left out: read `supported_features` from the state and prepend `title + "\n"` to the
message when the feature is missing (one branch in the sender, one test). Not done without the owner's answer.

**`{missed_by}`** = the **friendly name** of each entity, falling back to the entity id when the entity has no state
or no friendly name, joined with `, ` (e.g. `Pixel 8, iPad`). Computed on the HA side at render time, never stored:

- `coordinator._render_delivery`: `build_context(..., tuple(recipient_name(self.hass, r) for r in
notice.missed_by), ...)`. A rename of the phone shows at the next send; after a restart the names are read again
  from the state machine (nothing in memory).
- options flow `async_step_test`: `names = {r: recipient_name(self.hass, r) for r in config.recipients}` passed to
  `sample_messages`.
- `recipient_name` repeats the three-line rule of `calendar_reader.calendar_name` rather than importing a calendar
  helper into the notify adapter: each adapter owns the naming of its domain. Accepted duplication.

**Everything else that names a recipient** (values are now entity ids; no other change):

| place                                                                    | change                                                                                                                                                                                  |
| ------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `const.py`                                                               | `EXCLUDED_NOTIFY_SERVICES` removed; `NOTIFY_SERVICE_SEND_MESSAGE: Final = "send_message"` added (no import of `homeassistant.components.notify` needed)                                 |
| `coordinator.async_test_notification`                                    | unchanged logic: recipients then fallbacks, deduplicated, through `async_send_each`; response keyed by entity id                                                                        |
| options page `test` / `test_result`                                      | `async_send_each(self.hass, [(m.recipient, m.title, m.message) ...])`; `{results}` lines ``- `notify.mobile_app_pixel_8`: ok`` (entity id, as the action)                               |
| `services.py` / `services.yaml` (`resend`)                               | `recipient`: `cv.entity_id` instead of `cv.string`; selector `entity: {filter: {domain: notify}}` [DEDUCED services.yaml syntax, hassfest checks it]; example `notify.mobile_app_pixel` |
| sensors (`pending` items, `last_error`, `last_success`) and bus events   | `recipient` attribute / field holds the entity id; no friendly name added (left out)                                                                                                    |
| `diagnostics.py`                                                         | no code change (17); the comment "Service notify.alice not found" becomes "Notify entity notify.alice not found"                                                                        |
| `sender.available_notify_services`                                       | removed with its tests                                                                                                                                                                  |
| `config_flow._service_selector`, the `services` union in `_general_form` | removed                                                                                                                                                                                 |
| `manifest.json`                                                          | unchanged (`notify` already a dependency)                                                                                                                                               |

**Translations** (`strings.json`, `translations/en.json`, `translations/fr.json`; same keys in the three):

| key                                                                                                                     | en                                                                                                                                                                                                                                  | fr                                                                                                                                                                                                                                                                           |
| ----------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `config.abort.no_notify_services`                                                                                       | **removed**                                                                                                                                                                                                                         | **removed**                                                                                                                                                                                                                                                                  |
| `config.abort.no_notify_entities` (new)                                                                                 | No notify entity exists. Set up an integration that provides one (for example the mobile app), then add the notifier again.                                                                                                         | Aucune entité de notification n'existe. Configurez d'abord une intégration qui en fournit une (par exemple l'application mobile), puis ajoutez de nouveau le notificateur.                                                                                                   |
| `config.step.user.description`                                                                                          | Choose the calendar to watch and the notify entities that receive its reminders. The reminders, texts and delays take sensible defaults; change them afterwards from the options of the notifier.                                   | Choisissez l'agenda à surveiller et les entités de notification qui reçoivent ses rappels. Les rappels, les textes et les délais ont des valeurs par défaut ; modifiez-les ensuite dans les options du notificateur.                                                         |
| `config.step.user.data_description.recipients`                                                                          | Notify entities that receive the reminders: the same list as the targets of the notify.send_message action in an automation. Pick one, then add the next.                                                                           | Entités de notification qui reçoivent les rappels : la même liste que les cibles de l'action notify.send_message dans une automatisation. Choisissez-en une, puis ajoutez la suivante.                                                                                       |
| `config.step.user.data_description.fallback_recipients` and `options.step.general.data_description.fallback_recipients` | Optional. Notify entities told at once when a recipient could not be notified of the start of an event, picked like the recipients. An entity cannot be both a recipient and a fallback.                                            | Facultatif. Entités de notification prévenues immédiatement quand un destinataire n'a pas pu être notifié du début d'un événement, choisies comme les destinataires. Une entité ne peut pas être à la fois destinataire et de secours.                                       |
| `options.step.general.data_description.recipients`                                                                      | Notify entities that receive the reminders: the same list as the targets of the notify.send_message action in an automation. Pick one, then add the next. An entity already saved stays selected even when it is missing right now. | Entités de notification qui reçoivent les rappels : la même liste que les cibles de l'action notify.send_message dans une automatisation. Choisissez-en une, puis ajoutez la suivante. Une entité déjà enregistrée reste sélectionnée même si elle est absente en ce moment. |
| `options.step.texts.description` (end)                                                                                  | ... The missed text may also use {missed_by}, the name of the notify entity that could not be notified.                                                                                                                             | ... Le texte de l'avis manqué peut aussi utiliser {missed_by}, le nom de l'entité de notification qui n'a pas pu être notifiée.                                                                                                                                              |
| `options.step.test_result.description`                                                                                  | "Result per service" → "Result per notify entity"; "ok means the service accepted the message" → "ok means the entity accepted the message"                                                                                         | « Résultat par service » → « Résultat par entité de notification » ; « ok signifie que le service a accepté » → « ok signifie que l'entité a accepté »                                                                                                                       |
| `services.resend.fields.recipient.description`                                                                          | The notify entity, for example notify.mobile_app_pixel. Every recipient when left empty.                                                                                                                                            | L'entité de notification, par exemple notify.mobile_app_pixel. Tous les destinataires si ce champ est vide.                                                                                                                                                                  |
| `fallback_overlap`, `no_recipients`, `default_missed`                                                                   | unchanged                                                                                                                                                                                                                           | unchanged                                                                                                                                                                                                                                                                    |

Wording rule: "entité de notification" / "notify entity" everywhere a recipient is described; "service notify" no
longer appears in user-facing text. The developer greps the three files for `service` and checks each hit.

**README** (`README.md`): "Recipients" and "Fallback recipients" describe notify entities picked from the entity
list, the same as the targets of `notify.send_message` in an automation (remove "by their name without `notify.`",
"`notify.send_message` is not offered"); the options paragraph on names saved while missing reads "entities"; the
`{missed_by}` line says "the names of the notify entities"; `resend` field `recipient` is the entity id; the
`test_notification` response maps each entity id; the "Notify services that fail silently" limitation is rewritten:
the mobile app entity reports cloud push failures (fact), local push and other integrations may still not; a missing
or unavailable entity is reported as a failure. No line for owners of an entry made before this version (N-a, decided:
nothing released, the owner re-creates his notifier). A "Titles" limitation says that an entity without the title
feature receives the message without its title (N-b, decided).

**Restart.** Nothing new persisted. Entity ids are stored as the recipient names were; friendly names are read from
the state machine at each render, so they are right after a restart once the notify entities are loaded. While
Home Assistant is starting, a notify entity not yet added has no state: the first sends of the pass fail with "not
found" and are retried the next minute (the loop starts once Home Assistant has started, section 6, so this is rare)
[DEDUCED].

**Tests** (single `integration` scope, 95 % branch coverage).

- `tests/ha_helpers.py`: `FakeNotify` registers real notify **entities** instead of legacy services, so that the
  real `notify.send_message` path (including the silent skip) is exercised: a `NotifyEntity` subclass per name with
  `supported_features = NotifyEntityFeature.TITLE` by default, a per-entity error (`failing`) raised as
  `HomeAssistantError`, a switch for `available`, and the record `SentMessage(entity_id, title, message)` (`title`
  is `None` when dropped). Mechanism: a test integration forwarding to a `notify` platform with
  `mock_integration` / `mock_platform` / `MockConfigEntry`, as Home Assistant's own notify tests do [DEDUCED, the
  test writer checks the helpers of the pinned `pytest-homeassistant-custom-component`]. `NOTIFY_NAMES` and
  `BASE_OPTIONS["recipients"]` become entity ids (`notify.alice`, ...); friendly names set (`Alice`, ...).
- `test_sender.py` (rewrite): sent through `notify.send_message` with the target and the title; empty title not
  sent; title dropped by an entity without `TITLE` (documents N-b); bare name, other domain, no state → "Notify entity
  ... not found" and nothing called; `unavailable` → "is unavailable" and nothing called; `unknown` state sends;
  entity raising → `HomeAssistantError: ...`; timeout; error truncated to 255; `async_send_each` keyed by entity id,
  deduplicated, in order; `recipient_name`: friendly name, no state → id, empty friendly name → id. Removed: the
  tests of `available_notify_services` and of the `ServiceNotFound` message.
- `test_config_flow.py`: step `user` aborts `no_notify_entities` with no notify entity (an unavailable one is
  enough to show the form); stores entity ids; a value of another domain is refused by the selector (`InvalidData`);
  `general` accepts unchanged a stored entity id that has no state; a stored bare name is pre-filled and refused on
  an unchanged submit (`InvalidData`, documents N-a); test page: results keyed by entity id, `{missed_by}` rendered
  with friendly names. Removed: the tests of the offered-names union and of `send_message` not being offered.
- `test_models.py`: `service_names` → `recipient_ids` (same cases).
- `test_sample.py`: `names` argument (friendly name used in `{missed_by}`, id when absent from `names`);
  `SampleMessage.recipient`.
- `test_coordinator.py`: a missed notice renders friendly names; a renamed entity shows its new name at the next
  pass; a missing / unavailable entity records a failure, is retried, and the start step yields a missed notice;
  the other recipients still receive (per-recipient tracking).
- `test_services.py`: `test_notification` response keyed by entity id; `resend` with `recipient` refused when not an
  entity id.
- `test_translations.py`: `no_notify_entities` present in the three files, `no_notify_services` absent.
- `test_diagnostics.py`: last error "Notify entity notify.alice not found" redacted.
- Fixture data only (entity ids through `ha_helpers`): `test_init.py`, `test_sensor.py`, `test_binary_sensor.py`,
  `test_validation.py` (`fallback_overlap` with entity ids). Unchanged: `test_catchup.py`, `test_planner.py`,
  `test_templates.py`, `test_titles.py`, `test_store.py` (recipients are opaque strings there).

**Build** (one commit each, test file after its item; continues 22):

48. `const.py` + `sender.py` — `NOTIFY_SERVICE_SEND_MESSAGE`; `EXCLUDED_NOTIFY_SERVICES` and
    `available_notify_services` removed; `async_send` on entities with the pre-check; `recipient_name`
    (→ `ha_helpers.py` and `test_sender.py`).
49. `models.py` + `validation.py` — `service_names` → `recipient_ids` (→ `test_models.py`, `test_validation.py`).
50. `sample.py` + `coordinator.py` — `SampleMessage.recipient`, `names` argument; `_render_delivery` resolves
    `missed_by` names (→ `test_sample.py`, `test_coordinator.py`).
51. `config_flow.py` + `strings.json` / `en.json` / `fr.json` — `_RECIPIENT_SELECTOR`, abort `no_notify_entities`,
    `_general_form` without the union, test page names; the keys above (→ `test_config_flow.py`,
    `test_translations.py`).
52. `services.py` + `services.yaml` + `diagnostics.py` (comment) — `recipient` as entity id (→ `test_services.py`,
    `test_diagnostics.py`).
53. `README.md` — the wording above. No test file.

**Left out, and why.**

- Legacy notify services, even as an option: the owner wants only the new system; keeping both would double the
  sender, the selector and the tests.
- A migration of stored bare names to entity ids (e.g. `mobile_app_pixel` → the mobile app entity of the same
  device): O6, nothing released; and there is no reliable mapping for other platforms.
- Friendly names in the entities, bus events and test results: the entity id is stable and unique, what automations
  match on; the friendly name is only for the message text (`{missed_by}`).
- Prepending the title for entities without the title feature: refused by the owner (N-b).
- `notify.send_message` with several targets in one call: one call per recipient keeps per-recipient results and
  retries (a multi-target call fails or succeeds as a whole and skips missing ones silently).

## 14. Setup, unload, removal, restart (`__init__.py`)

```python
async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool: ...            # services.async_register_services(hass)
async def async_setup_entry(hass: HomeAssistant, entry: NeverMissConfigEntry) -> bool: ...
async def async_unload_entry(hass: HomeAssistant, entry: NeverMissConfigEntry) -> bool: ...
async def async_remove_entry(hass: HomeAssistant, entry: NeverMissConfigEntry) -> None: ...
```

`CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)` [DEDUCED helper name; hassfest wants it when
`async_setup` exists].

`async_setup_entry`: `defaults = await i18n.async_load_default_texts(hass)` (4.4); `config =
NotifierConfig.from_entry(entry.data, entry.options, defaults)`; the coordinator keeps `defaults` for
`test_notification`; `store = NeverMissStore(...)`;
`state = await store.async_load(tz)`. If it raises `UnsupportedStorageVersionError`, create the issue, then raise
`ConfigEntryError` (14.1). If it raises any other `HomeAssistantError` or an `OSError` (the file exists but cannot be
read now, 5.3), raise `ConfigEntryNotReady(translation_domain=DOMAIN, translation_key="storage_unreadable",
translation_placeholders={"storage_key": ...})`: the entry goes to `SETUP_RETRY` and Home Assistant retries the
setup with its back-off (revision 5; the design said "no `ConfigEntryNotReady`"). If it succeeds,
`ir.async_delete_issue(hass, DOMAIN, unsupported_storage_issue_id(entry.entry_id))` (a no-op when there is no issue).
Then `catchup.apply_config(state, config)` (info log of the number dropped); build the coordinator,
`coordinator.async_set_updated_data(coordinator.snapshot())` (entities have data before the first pass);
`entry.runtime_data = coordinator`; `await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)`
[VERIFIED signature: `ce`]; `coordinator.async_start()`. Apart from the store, nothing at setup depends on the
calendar or notify services — a missing calendar is a read failure handled by the loop, so the queue keeps retrying.

`async_unload_entry`: `ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)` [VERIFIED: `ce`];
timers are cancelled by `async_on_unload`; then, only if `ok`, `await coordinator.async_shutdown_save()` (cancels the
timers, `DataUpdateCoordinator.async_shutdown()`, waits for the lock, saves at once, which also cancels a pending
delayed write).

`async_remove_entry`: if the entry still has runtime data (`getattr(entry, "runtime_data", None)`), `await
coordinator.async_shutdown_save()`, so no pending delayed write recreates the file after its removal. Then
`await async_remove_store(hass, entry.entry_id)`, then `ir.async_delete_issue(hass, DOMAIN,
unsupported_storage_issue_id(entry.entry_id))`. The explicit delete does the same as Home Assistant's clean-up of
linked issues, which runs just after `async_remove_entry` (fact 0.1.7). It keeps the rule visible in our code and
testable without relying on that link.

### 14.1 Stored data from a newer version: Repairs issue and purge (`__init__.py`, `repairs.py`)

**Why Repairs.** The owner wants a button that purges the stored data (decision "coordinator review"). An entry in
`SETUP_ERROR` has no entities, so no `button` entity can exist. The `ConfigEntryError` message is only text on the
integration card. A fixable Repairs issue is the documented way to offer an action for an entry that cannot start
[VERIFIED mechanism: fact 0.1.7]. This confirms the deduced mechanism of `CLAUDE.md`.

**When.** Only for `UnsupportedStorageVersionError` at setup. A corrupt file is already handled by Store: it renames
the file, opens its own issue and returns `None`, which gives an empty state (section 19). A file that cannot be read
for another reason gives `ConfigEntryNotReady`, not this issue (5.3, 14). A newer minor version loads normally (5.3).

**Setup (in `async_setup_entry`, as built; the `except (HomeAssistantError, OSError)` clause that follows it, raising
`ConfigEntryNotReady`, is described in section 14):**

```python
store = NeverMissStore(hass, entry.entry_id)
try:
    state = await store.async_load(dt_util.get_default_time_zone())
except UnsupportedStorageVersionError as err:
    ir.async_create_issue(
        hass,
        DOMAIN,
        unsupported_storage_issue_id(entry.entry_id),
        config_entry_id=entry.entry_id,            # hidden while disabled, cleared on removal (fact 0.1.7)
        data={ISSUE_DATA_ENTRY_ID: entry.entry_id},
        is_fixable=True,
        is_persistent=False,                       # recreated at every setup attempt; nothing to keep across restarts
        severity=ir.IssueSeverity.ERROR,
        translation_key=ISSUE_UNSUPPORTED_STORAGE,
        translation_placeholders={"title": entry.title, "storage_key": storage_key(entry.entry_id)},
    )
    raise ConfigEntryError(
        translation_domain=DOMAIN,
        translation_key="unsupported_storage_version",
        translation_placeholders={"storage_key": storage_key(entry.entry_id)},
    ) from err
ir.async_delete_issue(hass, DOMAIN, unsupported_storage_issue_id(entry.entry_id))
```

- The issue is created **before** the raise, because nothing in our code runs after it.
- One issue per entry. The id contains the `entry_id`, so two notifiers in error give two issues, and the user sees
  which one from the `{title}` placeholder (the entry title = the calendar name).
- The issue `data` carries the `entry_id` because `async_create_fix_flow` receives `data` but not the entry
  (fact 0.1.7). The id prefix is not parsed back. `data` is the single source.
- `breaks_in_ha_version` and `learn_more_url` are left out: they do not apply.
- **Deleted** when setup gets past the load (the user installed the newer version again, or purged), in
  `async_remove_entry`, and by Home Assistant's own clean-up of linked issues. The fix flow also deletes it when it
  finishes (Repairs does this for any non-abort result, fact 0.1.7).

**`repairs.py`:**

```python
from homeassistant.components.repairs import ConfirmRepairFlow, RepairsFlow, RepairsFlowResult   # all exported (v/rep)
from homeassistant.config_entries import ConfigEntryState

class PurgeStorageRepairFlow(ConfirmRepairFlow):
    """Confirm, then delete the stored data of one notifier and reload it."""

    def __init__(self, entry_id: str | None) -> None: ...
    async def async_step_confirm(self, user_input: dict[str, str] | None = None) -> RepairsFlowResult: ...

async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow: ...
```

- `async_create_fix_flow`: if `issue_id` starts with `ISSUE_UNSUPPORTED_STORAGE`, return
  `PurgeStorageRepairFlow(entry_id)`. Here `entry_id = data.get(ISSUE_DATA_ENTRY_ID)` when it is a `str`, else
  `None`. Any other id cannot happen (it is the only fixable issue we create). For it, return a plain
  `ConfirmRepairFlow()`, which just closes the issue, so the function never raises.
- `async_step_confirm(user_input)`:
  - `user_input is None`: return `await super().async_step_confirm(None)`. The base class shows the `confirm` form
    with the issue's placeholders (`{title}`, `{storage_key}`) [VERIFIED: `v/rep-ih`].
  - With input:
    1. Check the entry. `entry = self.hass.config_entries.async_get_entry(entry_id)` if `entry_id` is set, else
       `None`. If `entry is None` or `entry.domain != DOMAIN`, return
       `self.async_abort(reason="entry_not_found")`.
    2. If `entry.state is not ConfigEntryState.SETUP_ERROR`, return `self.async_abort(reason="not_in_error")`. A
       form opened earlier may be confirmed after the entry started again, and then the file holds live data that
       must not be deleted. An abort keeps the issue, but setup has deleted it already in that case (fact 0.1.7).
    3. Purge: `await async_remove_store(self.hass, entry.entry_id)`. The entry in error owns no `NeverMissStore`
       with pending writes, because setup raised before building the coordinator.
    4. `self.hass.config_entries.async_schedule_reload(entry.entry_id)`.
    5. `return self.async_create_entry(data={})`. Repairs then deletes the issue (fact 0.1.7).
  - Log at warning: "Purged the stored data of %s (written by a newer version)" with the entry title.
- The reload sets the entry up from an empty state. If setup fails again for another reason, Home Assistant shows
  that error. If the file came back with a newer version (impossible unless something wrote it again), the issue
  comes back too.

**What the purge loses (said in the confirm text).** The queue, the missed notices and the ledger. After the
reload there is no `last_scan_at`, so the first pass is a first run (section 7): reminders still due within the
normal read window are sent again, even if the newer version had already delivered them. There is no outage
catch-up and there are no missed notices for the gap [DEDUCED from 7 and 10.1: an empty ledger skips nothing].
Open question R1.

**What the user sees.**

- Integration card: the translated `ConfigEntryError` message (`exceptions.unsupported_storage_version`), updated
  to point to Repairs.
- Settings → Repairs: the issue `{title}: stored data from a newer version`, with a Submit button that opens the
  confirm step.
- After confirmation: the entry reloads and its entities appear with empty counters.

**Restart behaviour.** Persisted: pending items with their event copies, notices, ledger, `last_scan_at`, last
error/success. Not persisted: timers, lock, snapshot — recreated at setup and recomputed from the state and the
current time. After a restart the first pass (on `async_at_started`) reads with the look-back extended to
`last_scan_at` (capped at 7 days): still-due steps are sent (only the latest per event and recipient; no option since
revision 15), start steps that expired during
the outage become notices, other expired steps are dropped without messages. Retries resume from the stored
`attempts`. There is no "fresh data, skip the call" logic: the data source is a local action and freshness matters
every minute; the template's freshness rule does not fit a notifier (deliberate deviation). Entities show stored
counters at once after setup; they never show something older than the last pass (one minute).

## 15. Entities

Base class `NeverMissEntity(CoordinatorEntity[NeverMissCoordinator])` in `entity.py`: `_attr_has_entity_name = True`,
`unique_id = f"{entry.entry_id}_{key}"`, `DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=entry.title,
entry_type=DeviceEntryType.SERVICE)` [DEDUCED standard API]. Names come from `translation_key`.

| platform        | key / translation_key | state                                                       | attributes (English keys)                                                                                                     |
| --------------- | --------------------- | ----------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `sensor`        | `pending`             | `pending_count` (int, `state_class=measurement`, unit none) | `missed_count`, `items` (≤ 20 dicts: `event_name`, `event_key`, `step_id`, `recipient`, `attempts`, `notify_at`, `expire_at`) |
| `sensor`        | `last_error`          | `last_error.message` truncated to 255, `None` → unknown     | `at`, `recipient`, `step_id`, `event_key`, `event_name`                                                                       |
| `sensor`        | `last_success`        | `last_success.at` (`device_class=timestamp`)                | `recipient`, `step_id`, `event_key`, `event_name`                                                                             |
| `binary_sensor` | `send_problem`        | `failing_count > 0` (`device_class=problem`)                | `failing_count`                                                                                                               |

`items` is excluded from the recorder with `_unrecorded_attributes = frozenset({"items"})` [DEDUCED attribute name]
and capped at 20 to bound state size. Event titles are values from the source and keep the source's language. The
`last_error` sensor gets `entity_category=diagnostic`.

## 16. Actions (`services.py`, `services.yaml`)

Revision 18 (13.7): the `recipient` field of `resend` is a notify entity id (`cv.entity_id`, entity selector on the
`notify` domain); `test_notification` answers `{"results": {"notify.<id>": "ok" | "<error>"}}`.

Registered in `async_setup` with `hass.services.async_register` [VERIFIED rule: `qs/action`]. Each takes
`config_entry_id` (`ConfigEntrySelector(integration=DOMAIN)` in `services.yaml`). Lookup per the rule: entry not
found → `ServiceValidationError(translation_domain=DOMAIN, translation_key="entry_not_found")`; not loaded →
`entry_not_loaded` [VERIFIED pattern: `qs/action`].

| action                                 | fields                                                            | effect                                                                                                                                                                                                                | response                                                                       |
| -------------------------------------- | ----------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| `calendar_nevermiss.run_now`           | `config_entry_id` (optional: all loaded entries)                  | `await coordinator.async_refresh()` (skipped if a pass is running)                                                                                                                                                    | none                                                                           |
| `calendar_nevermiss.resend`            | `config_entry_id`, `event_key`, `step_id`, `recipient` (optional) | `catchup.forget`: removes the ledger entries; if the step is still due the next pass (run right away) re-queues it. `0` removed → `ServiceValidationError` `nothing_to_resend`                                        | none                                                                           |
| `calendar_nevermiss.clear_queue`       | `config_entry_id`                                                 | `catchup.clear_queue`: every pending item and notice removed, pending steps written to the ledger as `DISMISSED` (not `CANCELLED`, which a later read may undo, 10.1) so no later scan re-adds them, no notice; saved | none                                                                           |
| `calendar_nevermiss.test_notification` | `config_entry_id`                                                 | sends `DefaultTexts.test_title` / `test_message` (HA language, 4.4; `{calendar_name}` rendered) to every recipient and fallback recipient, outside the queue                                                          | `SupportsResponse.OPTIONAL`: `{"results": {"<recipient>": "ok" \| "<error>"}}` |

Schemas: `probatio.Schema({probatio.Required("config_entry_id"): cv.string, ...})` (fact 0.1.2). The "resend"
semantics are narrower than the plan's "remet une étape au stock": a step can only be re-sent while it is due (it needs
its event from a calendar read) — accepted by the owner (decision Q14). `forget` removes ledger entries of any
outcome, `DISMISSED` included, so `resend` can undo a `clear_queue` for a step that is still due. `clear_queue` also clears missed notices and
`test_notification` also reaches fallback recipients (decision Q15).

Revision 16: `test_notification` is unchanged for the user (same fields, message, recipients and response; no bus
event). Its implementation shares `sender.async_send_each` and `calendar_reader.calendar_name` with the "Test a
reminder" page of the options (13.5), which tests one configured reminder instead of a generic message.

## 17. Diagnostics (`diagnostics.py`)

Revision 18 (13.7): no code change; the redacted lists now hold entity ids, and the redaction of `last_error.message`
(`replace(error.recipient, REDACTED)`) covers the sender's own messages, which name the entity id.

`async_get_config_entry_diagnostics(hass, entry)` → `{"entry": {"data": ..., "options": async_redact_data(options,
{"recipients", "fallback_recipients"})}, "state": {"pending_count", "missed_count", "ledger_count", "last_scan_at",
"last_pass_at", "last_read_ok", "last_error": {without recipient and event_name}}}` [DEDUCED: `async_redact_data` from
`homeassistant.components.diagnostics`]. No event titles (personal data). As built, `last_error` holds `at`,
`step_id`, `event_key` and `message`, with every occurrence of the recipient's name in the message replaced by
`REDACTED` (a send error usually names the service, e.g. "Service notify.alice not found").

Revision 17 (13.6): `TO_REDACT` also holds `hidden_words`, `hidden_pattern` and `replacements`. They are written
from event titles (for example "Bastien - anniversaire"), which the diagnostics already leave out as personal data.

`TO_REDACT` also holds `calendar_entity`, and the entry data goes through `async_redact_data` like the options: a
calendar entity id often carries a person's name.

## 18. Translations

Revision 18: the changed keys are listed in 13.7 ("Translations").

`strings.json` (English source) mirrored in `translations/en.json` and `translations/fr.json`:

- `config.step.user` (title, description, `data`, `data_description` for the three fields), `config.error` (`no_recipients`,
  `invalid_service`, `unknown_service`, `fallback_overlap`), `config.abort.already_configured`. `invalid_service`
  reads "\"{service}\" is not a valid notify service name (letters, digits and _ only)." / "« {service} » n'est pas un
  nom de service notify valide (lettres, chiffres et _ uniquement)." (double quotes, not single, per fact 0.1.5).
- `options.step.init|reminders|all_day|texts` with `title`, `data` and `data_description` (the reminder fields
  explain the list of reminders (revision 11; was the `duration | text` line format) and the list of markers), `options.error` (every code of section 9,
  including `invalid_service`, `unknown_service`, `invalid_duration` and `nothing_to_notify`).
- (Revision 15 removes `selector.catch_up`, `invalid_service`, `unknown_service` and the `catch_up` field keys, and
  adds `config.abort.no_notify_services`; see "Recipients and catch-up" at the end of this section.)
- `selector.catch_up.options.{latest_only,all}`, `selector.timed_mode.options.{ignore,notify}` and
  `selector.all_day_mode.options.{ignore,notify}` (one selector translation key per field, equal to the option
  key: `config_flow._mode_selector(key)` passes `translation_key=key`; there is no shared `event_mode` key).
- `entity.sensor.{pending,last_error,last_success}.name`, `entity.binary_sensor.send_problem.name`.
- `services.{run_now,resend,clear_queue,test_notification}` with `name`, `description`, `fields`.
- `exceptions.{entry_not_found,entry_not_loaded,nothing_to_resend,storage_unreadable,unsupported_storage_version}.message`.
  `storage_unreadable` (placeholder `{storage_key}`, revision 5): "The stored data of this notifier ({storage_key})
  cannot be read for now. Home Assistant will try again."
- `issues.unsupported_storage_version`: `title` and `fix_flow`, with **no** top-level `description`. hassfest makes
  `description` and `fix_flow` exclusive (fact 0.1.7). Placeholders `{title}` and `{storage_key}` come from the
  issue's `translation_placeholders`. The double quotes are escaped in JSON, and there is no `'{...}'` (fact 0.1.5).

  | key                                 | `en`                                                                                                                                                                                                                                                                                                                                        | `fr`                                                                                                                                                                                                                                                                                                                                                                                      |
  | ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
  | `title`                             | `{title}: stored data from a newer version`                                                                                                                                                                                                                                                                                                 | `{title} : données enregistrées par une version plus récente`                                                                                                                                                                                                                                                                                                                             |
  | `fix_flow.step.confirm.title`       | `Purge the stored data`                                                                                                                                                                                                                                                                                                                     | `Purger les données enregistrées`                                                                                                                                                                                                                                                                                                                                                         |
  | `fix_flow.step.confirm.description` | `The notifier "{title}" cannot start: its stored data ({storage_key}) was written by a newer version of Calendar NeverMiss. Install that version again to keep the data, or submit to delete it. The pending reminders, the missed notices and the history of sent reminders are lost, and reminders that are still due may be sent again.` | `Le notificateur « {title} » ne peut pas démarrer : ses données enregistrées ({storage_key}) ont été écrites par une version plus récente de Calendar NeverMiss. Réinstallez cette version pour les conserver, ou validez pour les supprimer. Les rappels en attente, les avis manqués et l'historique des rappels envoyés sont perdus, et des rappels encore dus peuvent être renvoyés.` |
  | `fix_flow.abort.entry_not_found`    | `This notifier no longer exists.`                                                                                                                                                                                                                                                                                                           | `Ce notificateur n'existe plus.`                                                                                                                                                                                                                                                                                                                                                          |
  | `fix_flow.abort.not_in_error`       | `This notifier has started since; its data was kept.`                                                                                                                                                                                                                                                                                       | `Ce notificateur a démarré entre-temps ; ses données ont été conservées.`                                                                                                                                                                                                                                                                                                                 |

  The `exceptions.unsupported_storage_version.message` (committed) is reworded to point to Repairs. It keeps the
  `{storage_key}` placeholder: "The stored data of this notifier ({storage_key}) was written by a newer version of
  the integration and cannot be read. Install that version again, or purge the data from Settings > Repairs." /
  "Les données enregistrées de ce notificateur ({storage_key}) ont été écrites par une version plus récente de
  l'intégration et ne peuvent pas être lues. Réinstallez cette version, ou purgez les données depuis Paramètres >
  Réparations." Where the abort strings live (`issues.<key>.fix_flow.abort.<reason>`) is [DEDUCED from the hassfest
  `fix_flow` data-entry schema, `hf/transl`]. Placeholder substitution in the issue `title` is [DEDUCED: frontend
  behaviour, not read].

- `common.*`: the default notification texts (18.1).

**Options keys of the second round (revision 10, as built** [VERIFIED by reading `strings.json`,
`translations/en.json`, `translations/fr.json`]**).** The form fields carry the stored key names, so the
translation keys do too:

- `options.step.init`: title "General" / "Général"; `data.expiry_minutes` "Expiry" / "Expiration";
  `data.missed_expiry_minutes` "Missed notice lifetime" / "Durée de vie de l'avis manqué"; their
  `data_description` gives the format (a duration with a unit, `15min`, `2h`, `1d`, `1j` in French, from `6min` to
  `7d`, a bare number refused).
- `options.step.reminders`: title "Reminders - Timed events" / "Rappels - Événements horaires"; `data.timed_mode`
  "Timed events" / "Événements horaires"; `data.timed_ignored_log` "Log ignored events" / "Journaliser les
  événements ignorés"; `data.reminders` "Reminders of timed events" / "Rappels des événements horaires". The
  description explains the list (revision 11; was `duration | text`), the units (`d`, `j` in French, `h`, `min`), the sign, and has the
  `{markers}` placeholder.
- `options.step.all_day`: title "Reminders - All-day events" / "Rappels - Événements de journée entière";
  `data.all_day_mode` "All-day events" / "Événements de journée entière"; `data.all_day_ignored_log`,
  `data.all_day_time`, `data.all_day_reminders`; `{markers}` placeholder.
- `options.error.invalid_duration` (no placeholder): "This duration cannot be read. Write a number followed by a
  unit, without a sign, for example 15min, 2h, 1h30 or 1d. A bare number is not accepted." / "Cette durée est
  illisible. Écrivez un nombre suivi d'une unité, sans signe, par exemple 15min, 2h, 1h30 ou 1j. Un nombre seul
  n'est pas accepté."
- `options.error.invalid_expiry` (`{min}`, `{max}` = `6min`, `7d`): "The duration must be between {min} and
  {max}. Examples: 15min, 2h, 1d." / "La durée doit être comprise entre {min} et {max}. Exemples : 15min, 2h, 1j."
- `options.error.nothing_to_notify` (no placeholder): "Timed events and all-day events are both ignored, so nothing
  would be notified. Notify at least one of them." / "Les événements horaires et les événements de journée entière
  sont tous deux ignorés : rien ne serait notifié. Notifiez-en au moins un."
- `selector.timed_mode.options` and `selector.all_day_mode.options`: `ignore` "Ignore" / "Ignorer", `notify`
  "Notify" / "Notifier".

The `data_description` of both `*_ignored_log` fields says it applies only when that kind is ignored, once per
event, title and start only. `invalid_line`, `invalid_offset` and `invalid_days` state the formats and the bounds
`-7d` / `7d` (`-7j` / `7j` in French) and `0` to `7` (B1).

**Reminder lists (revision 11, built; wording as read in the files, revision 12).** Keys added or reworded in
`strings.json`, `en.json`, `fr.json`:

- `selector.reminders.fields.offset`, `selector.reminders.fields.text`, `selector.all_day_reminders.fields.days`
  and `selector.all_day_reminders.fields.text`, each in the new hassfest format `{"name": ..., "description": ...}`
  (13, facts):
  - `offset`: "Duration" / "Durée"; "Counted from the start of the event: -15min (before), 0 (at the start), 2h or
    4h35 (after), 1d or 1j. Units: d or j, h, min." / "Comptée depuis le début de l'événement : -15min (avant), 0
    (au début), 2h ou 4h35 (après), 1j ou 1d. Unités : j ou d, h, min."
  - `days`: "Days before" / "Jours avant"; "Number of days before the event: 1, 1d, 2 or 0 for the day itself.
    Hours and minutes are not accepted." / "Nombre de jours avant l'événement : 1, 1j, 2 ou 0 pour le jour même.
    Les heures et les minutes ne sont pas acceptées."
  - `text` (both lists): "Text" / "Texte"; "The message sent. The markers listed in the description of the page
    are replaced." / "Le message envoyé. Les marqueurs listés dans la description de la page sont remplacés." No
    marker in braces in a selector translation (the markers are listed by the `{markers}` placeholder of the step).
    Whether the frontend reads these labels is not verified (13.1, 23.6).
- `options.step.reminders.data.reminders` ("Reminders of timed events" / "Rappels des événements horaires") and
  `options.step.all_day.data.all_day_reminders` ("Reminders of all-day events" / "Rappels des événements de journée
  entière") keep their labels. Their `data_description`: "One item per reminder. Duration, for example -15min, 0,
  -2h, 4h35, 1d or 1j, then the text, for example: The event starts soon." and "One item per reminder. Days before
  the event, for example 1d, 2 or 0 (the day itself), then the text, for example: The event is tomorrow." (French
  equivalents with `1j`). The step `description`s say "one item per reminder, with a duration (all-day: a number of
  days before the event) and a text (add one with the add button)", then the duration syntax (sign, `d` or `j`,
  `h`, `min`, combinable, a bare number in minutes, spaces ignored; all-day: a number or `<n>d` / `<n>j`, no hours
  or minutes), "When missed notices are on, a reminder at 0 is required." and `Markers: {markers}.`
- `options.error.invalid_line` (`{line}` kept): "This reminder cannot be read: {line}. The duration must be a number
  with a unit, for example -15min, 2h, 4h35, 1d or 1j (a bare number is in minutes), or for all-day events a number
  of days such as 1d or 0." / "Ce rappel est illisible : {line}. La durée doit être un nombre avec une unité, par
  exemple -15min, 2h, 4h35, 1j ou 1d (un nombre seul est en minutes), ou pour les événements de journée entière un
  nombre de jours comme 1j ou 0." The other codes and their messages are unchanged (`empty_text`: "The text must
  not be empty." / "Le texte ne doit pas être vide.", which also covers an item with a valid duration and no text).
- No `label` strings in the code (13): every user-facing label of the list comes from the translation files.

**Options flow menu (revision 13, spec).** Changes in `strings.json`, `translations/en.json`,
`translations/fr.json` (same keys in the three; `strings.json` = English). Wording is a proposal; the owner may edit
it without code change. No placeholder in any of them.

- `options.step.general` (new): the whole former `options.step.init` block moves here unchanged (`title` "General"
  / "Général", `description`, `data`, `data_description`), except the `data_description.missed_enabled` sentence
  about the `0` entry, which becomes: "Send a notice when the start of an event could not be notified. Each kind of
  event that is notified then needs a reminder at 0: add it on its reminders page before turning this on. Turning it
  off drops the notices that are queued and not yet sent." / "Envoyer un avis quand le début d'un événement n'a pas
  pu être notifié. Chaque type d'événement notifié doit alors avoir un rappel à 0 : ajoutez-le dans sa page de
  rappels avant d'activer cette option. Désactiver cette option supprime les avis en file d'attente et pas encore
  envoyés."
- `options.step.init` (replaced, now the menu; no `data`):
  - `title`: "Notifier options" / "Options du notificateur".
  - `description`: "Choose a page to edit. Each page comes back here once its values are valid. Nothing is saved
    until you choose Save; closing this window discards the changes." / "Choisissez une page à modifier. Chaque page
    revient ici une fois ses valeurs valides. Rien n'est enregistré avant de choisir Enregistrer ; fermer cette
    fenêtre abandonne les modifications."
  - `menu_options`: `general` "General" / "Général"; `reminders` "Reminders - Timed events" / "Rappels - Événements
    horaires"; `all_day` "Reminders - All-day events" / "Rappels - Événements de journée entière"; `texts` "Texts" /
    "Textes"; `save` "Save" / "Enregistrer". The keys are exactly `_MENU_OPTIONS` (13.2).
- `options.step.texts.description`: unchanged (it no longer ends the flow, but it never said so).
- `options.error.missed_requires_zero_reminders` (new, on `missed_enabled`): "Missed notices need a reminder at the
  start of each kind of event that is notified: offset 0 for timed events, 0 days for all-day events. Add it on the
  reminders page first, or leave missed notices off." / "Les avis manqués exigent un rappel au début de chaque type
  d'événement notifié : décalage 0 pour les événements horaires, 0 jour pour les événements de journée entière.
  Ajoutez-le d'abord dans la page de rappels, ou laissez les avis manqués désactivés."
- `options.error.missed_requires_start_reminder` (reworded): "Missed notices are on: add a reminder at offset 0, or
  first turn missed notices off on the General page." / "Les avis manqués sont activés : ajoutez un rappel au
  décalage 0, ou désactivez d'abord les avis manqués dans la page Général."
- `options.error.missed_requires_day0_reminder` (reworded): "Missed notices are on: add a reminder at 0 days, or
  first turn missed notices off on the General page." / "Les avis manqués sont activés : ajoutez un rappel à 0
  jour, ou désactivez d'abord les avis manqués dans la page Général."
- `options.error.nothing_to_notify` (reworded, now shown on `timed_mode` too): "Timed events and all-day events
  would both be ignored, so nothing would be notified. Notify at least one of them: change the other page first if
  needed." / "Les événements horaires et les événements de journée entière seraient tous deux ignorés : rien ne
  serait notifié. Notifiez-en au moins un, en modifiant d'abord l'autre page si besoin."
- Not added: `menu_option_descriptions`, a `submit` label, a `save` step block (`save` never shows a form of its
  own), an abort reason.

**Start reminder checkbox (revision 14, spec).** Changes in `strings.json`, `translations/en.json`,
`translations/fr.json` (same keys in the three). Rule: **no remaining text explains `0` as "at the start" or "the day
itself"**; the box names it instead. The labels "Reminder at the start" / "Rappel au début" and "Reminder on the day"
/ "Rappel le jour même" are quoted in the messages (double quotes, escaped in JSON, `« »` in French; no single quotes,
fact 0.1.5). No new placeholder anywhere except the existing `{markers}`, `{line}`, `{value}`, `{max}`, `{marker}`.
Wording is a proposal; the owner may edit it without code change.

New keys:

- `options.step.reminders.data.start_reminder`: "Reminder at the start" / "Rappel au début".
- `options.step.reminders.data.start_text`: "Text of the reminder at the start" / "Texte du rappel au début".
- `options.step.reminders.data_description.start_reminder`: "Send a reminder when the event starts. Required when
  missed notices are on: a missed notice is sent when this reminder could not be delivered." / "Envoyer un rappel
  au moment où l'événement commence. Obligatoire quand les avis manqués sont activés : un avis manqué est envoyé
  quand ce rappel n'a pas pu être remis."
- `options.step.reminders.data_description.start_text`: "The message sent at the start of the event. Used only when
  the box above is ticked. The markers listed in the description of the page are replaced." / "Le message envoyé au
  début de l'événement. Utilisé seulement quand la case ci-dessus est cochée. Les marqueurs listés dans la
  description de la page sont remplacés."
- `options.step.all_day.data.same_day_reminder`: "Reminder on the day" / "Rappel le jour même".
- `options.step.all_day.data.same_day_text`: "Text of the reminder on the day" / "Texte du rappel le jour même".
- `options.step.all_day.data_description.same_day_reminder`: "Send a reminder on the first day of the event, at the
  time above. Required when missed notices are on: a missed notice is sent when this reminder could not be
  delivered." / "Envoyer un rappel le premier jour de l'événement, à l'heure ci-dessus. Obligatoire quand les avis
  manqués sont activés : un avis manqué est envoyé quand ce rappel n'a pas pu être remis."
- `options.step.all_day.data_description.same_day_text`: "The message sent on the day of the event. Used only when
  the box above is ticked. The markers listed in the description of the page are replaced." / "Le message envoyé le
  jour de l'événement. Utilisé seulement quand la case ci-dessus est cochée. Les marqueurs listés dans la
  description de la page sont remplacés."
- `options.error.start_in_list`: "The reminder at the start is not set in the list: remove this item and tick
  \"Reminder at the start\" above the list." / "Le rappel au début ne se règle pas dans la liste : supprimez cet
  élément et cochez « Rappel au début » au-dessus de la liste."
- `options.error.same_day_in_list`: "The reminder on the day is not set in the list: remove this item and tick
  \"Reminder on the day\" above the list." / "Le rappel le jour même ne se règle pas dans la liste : supprimez cet
  élément et cochez « Rappel le jour même » au-dessus de la liste."

Reworded keys (every mention of `0` removed):

- `options.step.reminders.description`: "Choose whether timed events are notified, then set the reminders: the
  reminder at the start with its box and its text, and the other reminders in the list, one item per reminder with
  a duration and a text (add one with the add button). The duration is counted from the start of the event: with a
  minus sign before it, without a sign after it. It accepts -15min, 2h, 1d, 4h35 or 1j for example: d or j for
  days, h for hours, min for minutes, combinable (1d12h, -1d2h30min); a bare number is in minutes and spaces do not
  matter. When missed notices are on, the reminder at the start is required. Markers: {markers}." / "Choisissez si
  les événements horaires sont notifiés, puis réglez les rappels : le rappel au début avec sa case et son texte, et
  les autres rappels dans la liste, un élément par rappel avec une durée et un texte (ajoutez-en un avec le bouton
  d'ajout). La durée est comptée depuis le début de l'événement : avec un signe moins avant, sans signe après. Elle
  accepte par exemple -15min, 2h, 1j, 4h35 ou 1d : j ou d pour les jours, h pour les heures, min pour les minutes,
  combinables (1j12h, -1j2h30min) ; un nombre seul est en minutes et les espaces sont sans importance. Quand les
  avis manqués sont activés, le rappel au début est obligatoire. Marqueurs : {markers}."
- `options.step.reminders.data_description.reminders`: "The other reminders, one item per reminder: a duration, for
  example -15min, -2h, 30min, 4h35 or 1j, then the text, for example: The event starts soon. The reminder at the
  start is set with the box above." / "Les autres rappels, un élément par rappel : une durée, par exemple -15min,
  -2h, 30min, 4h35 ou 1j, puis le texte, par exemple : L'événement commence bientôt. Le rappel au début se règle
  avec la case ci-dessus."
- `options.step.all_day.description`: "Choose whether all-day events are notified and the time of day at which
  their reminders are sent, then set the reminders: the reminder on the day with its box and its text, and the
  reminders of the days before in the list, one item per reminder with a number of days before the event and a text
  (add one with the add button). The days are a number from 1 to 7, or a number followed by d (or j), such as 1, 1d
  or 2j; hours and minutes are not accepted. When missed notices are on, the reminder on the day is required.
  Markers: {markers}." / "Choisissez si les événements de journée entière sont notifiés et l'heure à laquelle leurs
  rappels sont envoyés, puis réglez les rappels : le rappel le jour même avec sa case et son texte, et les rappels
  des jours précédents dans la liste, un élément par rappel avec un nombre de jours avant l'événement et un texte
  (ajoutez-en un avec le bouton d'ajout). Les jours sont un nombre de 1 à 7, ou un nombre suivi de j (ou d), comme
  1, 1j ou 2d ; les heures et les minutes ne sont pas acceptées. Quand les avis manqués sont activés, le rappel le
  jour même est obligatoire. Marqueurs : {markers}."
- `options.step.all_day.data_description.all_day_reminders`: "The reminders of the days before, one item per
  reminder: the number of days before the event, for example 1d or 2, then the text, for example: The event is
  tomorrow. The reminder on the day is set with the box above." / "Les rappels des jours précédents, un élément par
  rappel : le nombre de jours avant l'événement, par exemple 1j ou 2, puis le texte, par exemple : L'événement a lieu
  demain. Le rappel le jour même se règle avec la case ci-dessus."
- `selector.reminders.fields.offset.description`: "Counted from the start of the event: -15min or -2h (before),
  30min, 2h or 4h35 (after), 1d or 1j. Units: d or j, h, min. The reminder at the start has its own box." /
  "Comptée depuis le début de l'événement : -15min ou -2h (avant), 30min, 2h ou 4h35 (après), 1j ou 1d. Unités : j
  ou d, h, min. Le rappel au début a sa propre case."
- `selector.all_day_reminders.fields.days.description`: "Number of days before the event, from 1 to 7: 1, 1d, 2 or
  2j. Hours and minutes are not accepted. The reminder on the day has its own box." / "Nombre de jours avant
  l'événement, de 1 à 7 : 1, 1j, 2 ou 2d. Les heures et les minutes ne sont pas acceptées. Le rappel le jour même a
  sa propre case."
- `options.step.general.data_description.missed_enabled`: "Send a notice when the start of an event could not be
  notified. Each kind of event that is notified then needs its \"Reminder at the start\" (timed events) or
  \"Reminder on the day\" (all-day events): tick it on its reminders page before turning this on. Turning it off
  drops the notices that are queued and not yet sent." / "Envoyer un avis quand le début d'un événement n'a pas pu
  être notifié. Chaque type d'événement notifié doit alors avoir son « Rappel au début » (événements horaires) ou son
  « Rappel le jour même » (événements de journée entière) : cochez-le dans sa page de rappels avant d'activer cette
  option. Désactiver cette option supprime les avis en file d'attente et pas encore envoyés."
- `options.error.missed_requires_start_reminder`: "Missed notices are on: tick \"Reminder at the start\", or first
  turn missed notices off on the General page." / "Les avis manqués sont activés : cochez « Rappel au début », ou
  désactivez d'abord les avis manqués dans la page Général."
- `options.error.missed_requires_day0_reminder`: "Missed notices are on: tick \"Reminder on the day\", or first turn
  missed notices off on the General page." / "Les avis manqués sont activés : cochez « Rappel le jour même », ou
  désactivez d'abord les avis manqués dans la page Général."
- `options.error.missed_requires_zero_reminders`: "Missed notices need the reminder at the start of each kind of
  event that is notified: \"Reminder at the start\" for timed events, \"Reminder on the day\" for all-day events.
  Tick it on its reminders page first, or leave missed notices off." / "Les avis manqués exigent le rappel au début
  de chaque type d'événement notifié : « Rappel au début » pour les événements horaires, « Rappel le jour même » pour
  les événements de journée entière. Cochez-le d'abord dans sa page de rappels, ou laissez les avis manqués
  désactivés."
- `options.error.no_reminders`: "Add at least one reminder: tick the box above the list, or add an item to the
  list." / "Ajoutez au moins un rappel : cochez la case au-dessus de la liste, ou ajoutez un élément à la liste."
- `options.error.invalid_line` (`{line}` kept): "This reminder cannot be read: {line}. The duration must be a number
  with a unit, for example -15min, 2h, 4h35, 1d or 1j (a bare number is in minutes), or for all-day events a number
  of days such as 1d or 2." / "Ce rappel est illisible : {line}. La durée doit être un nombre avec une unité, par
  exemple -15min, 2h, 4h35, 1j ou 1d (un nombre seul est en minutes), ou pour les événements de journée entière un
  nombre de jours comme 1j ou 2."
- `options.error.invalid_days` (`{value}` kept): "The number of days {value} is out of bounds: in the list it must
  be between 1 and 7 (the day itself has its own box). Write for example 2 or 2d." / "Le nombre de jours {value} est
  hors limites : dans la liste il doit être compris entre 1 et 7 (le jour même a sa propre case). Écrivez par
  exemple 2 ou 2j."

Unchanged: `invalid_offset` (bounds `-7d` / `7d`, no `0`), `duplicate_*`, the text codes, `nothing_to_notify`, the
`common` default texts (18.1), the `services.resend.fields.step_id` description (it names the ids `o-15` / `d0`,
which are unchanged ids, not form input).

**Recipients and catch-up (revision 15, spec).** Changes in `strings.json`, `translations/en.json`,
`translations/fr.json` (same keys in the three; `strings.json` = English). The descriptions of the two recipient
fields describe a pick list ("choose one, then add the next"); none says "type", "by name" or "prefix" any more.
The label of the frontend's add button is the frontend's own; the texts say "the add button" / "le bouton d'ajout",
as the reminder pages already do. Wording is a proposal; the owner may edit it without code change. No placeholder
is added; the existing `{service}` stays only in `fallback_overlap`.

Removed keys:

- `config.error.invalid_service`, `config.error.unknown_service`, `options.error.invalid_service`,
  `options.error.unknown_service`.
- `options.step.general.data.catch_up`, `options.step.general.data_description.catch_up`, the whole
  `selector.catch_up` block.

New key:

- `config.abort.no_notify_services`: "No notify service is available. Set up an integration that provides one (for
  example the mobile app), then add the notifier again." / "Aucun service notify n'est disponible. Configurez d'abord
  une intégration qui en fournit un (par exemple l'application mobile), puis ajoutez de nouveau le notificateur."

Reworded keys:

- `config.step.user.data_description.recipients`: "Notify services that receive the reminders. Choose one in the
  list, then use the add button for the next one. Only the notify services that exist are listed." / "Services
  notify qui reçoivent les rappels. Choisissez-en un dans la liste, puis utilisez le bouton d'ajout pour le suivant.
  Seuls les services notify existants sont proposés."
- `config.step.user.data_description.fallback_recipients`: "Optional. Notify services told at once when a recipient
  could not be notified of the start of an event, chosen in the list like the recipients. A service cannot be both a
  recipient and a fallback." / "Facultatif. Services notify prévenus immédiatement quand un destinataire n'a pas pu
  être notifié du début d'un événement, choisis dans la liste comme les destinataires. Un service ne peut pas être à
  la fois destinataire et de secours."
- `options.step.general.data_description.recipients`: "Notify services that receive the reminders. Choose one in
  the list, then use the add button for the next one. The list shows the notify services that exist and the ones
  already saved, even when their service is not registered right now." / "Services notify qui reçoivent les rappels.
  Choisissez-en un dans la liste, puis utilisez le bouton d'ajout pour le suivant. La liste propose les services
  notify existants et ceux déjà enregistrés, même si leur service n'est pas disponible en ce moment."
- `options.step.general.data_description.fallback_recipients`: the same text as
  `config.step.user.data_description.fallback_recipients` (en and fr).
- `options.step.general.description`: "Recipients, how long a reminder and a missed notice are retried, and how the
  messages are grouped." / "Les destinataires, la durée pendant laquelle un rappel et un avis manqué sont réessayés,
  et le regroupement des messages." (the former text announced "how several due reminders are sent", i.e. the
  catch-up option.)

Unchanged: `config.step.user.description` ("Choose the calendar to watch and the notify services that receive its
reminders. ..."), the `data` labels "Recipients" / "Destinataires" and "Fallback recipients" / "Destinataires de
secours", `no_recipients`, `fallback_overlap`, `services.resend.fields.recipient` (an action field typed in YAML,
not the form: "The notify service, without the notify. prefix" stays true).

**Test a reminder (revision 16, spec; 13.5).** Same keys in `strings.json`, `translations/en.json`,
`translations/fr.json` (`strings.json` = English). Double quotes escaped in JSON, `« »` in French, no single quotes
around a placeholder (fact 0.1.5). Wording is a proposal; the owner may edit it without code change.

New keys, options flow:

- `options.step.init.menu_options.test`: "Test a reminder" / "Tester un rappel" (between `texts` and `save`; the
  keys stay exactly `_MENU_OPTIONS`).
- `options.step.test.title`: "Test a reminder" / "Tester un rappel".
- `options.step.test.description` (no placeholder): "Choose a reminder and submit: its message is built with a
  fictitious event placed so that the reminder is due now, and sent at once to the recipients (the missed notice
  also to the fallback recipients). The values of this window are used, even when they are not saved yet. Nothing
  is recorded: the queue and the history of sent reminders do not change. Only the reminders of the kinds of event
  that are notified are listed." / "Choisissez un rappel et validez : son message est construit avec un événement
  fictif placé pour que le rappel soit dû maintenant, et envoyé tout de suite aux destinataires (l'avis manqué aussi
  aux destinataires de secours). Les valeurs de cette fenêtre sont utilisées, même si elles ne sont pas encore
  enregistrées. Rien n'est conservé : la file d'attente et l'historique des rappels envoyés ne changent pas. Seuls
  les rappels des types d'événement notifiés sont proposés."
- `options.step.test.data.reminder`: "Reminder to test" / "Rappel à tester".
- `options.step.test.data_description.reminder`: "Choose \"Back to the menu, send nothing\" to leave this page
  without sending." / "Choisissez « Retour au menu, sans envoi » pour quitter cette page sans envoyer."
- `options.step.test_result.title`: "Test result" / "Résultat du test".
- `options.step.test_result.description` (placeholders `{reminder}`, `{results}`): "Test of \"{reminder}\" sent
  with a fictitious event. Result per service:\n\n{results}\n\nok means that the service accepted the message, not
  that it reached the device." / "Test de « {reminder} » envoyé avec un événement fictif. Résultat par
  service :\n\n{results}\n\nok signifie que le service a accepté le message, pas qu'il est arrivé sur
  l'appareil." (The space before the French colon is written as in the rest of `fr.json`.)
- `options.step.test_result.menu_options`: `test` "Test another reminder" / "Tester un autre rappel"; `init` "Back
  to the menu" / "Retour au menu".
- Error: `{"base": "no_recipients"}` reuses `options.error.no_recipients` (unchanged); no new error code.

Reworded key:

- `options.step.init.description`: "Choose a page to edit. Each page comes back here once its values are valid.
  Test a reminder sends one reminder now, with the values of this window, saved or not. Nothing is saved until you
  choose Save; closing this window discards the changes." / "Choisissez une page à modifier. Chaque page revient ici
  une fois ses valeurs valides. Tester un rappel envoie tout de suite un rappel, avec les valeurs de cette fenêtre,
  enregistrées ou non. Rien n'est enregistré avant de choisir Enregistrer ; fermer cette fenêtre abandonne les
  modifications."

New keys under `common` (read by `i18n.async_load_sample_labels`, never shown by the frontend as such; not default
texts, so not in 18.1 nor checked by `validate_template`; `{duration}` is the only placeholder, in three keys):

| key                           | `en`                                       | `fr`                                                  |
| ----------------------------- | ------------------------------------------ | ----------------------------------------------------- |
| `test_event_name`             | `Test event`                               | `Événement de test`                                   |
| `test_label_timed_before`     | `Timed events: {duration} before`          | `Événements horaires : {duration} avant`              |
| `test_label_timed_start`      | `Timed events: reminder at the start`      | `Événements horaires : rappel au début`               |
| `test_label_timed_after`      | `Timed events: {duration} after the start` | `Événements horaires : {duration} après le début`     |
| `test_label_all_day_before`   | `All-day events: {duration} before`        | `Événements de journée entière : {duration} avant`    |
| `test_label_all_day_same_day` | `All-day events: reminder on the day`      | `Événements de journée entière : rappel le jour même` |
| `test_label_missed`           | `Missed notice`                            | `Avis manqué`                                         |
| `test_label_back`             | `Back to the menu, send nothing`           | `Retour au menu, sans envoi`                          |

The labels and the event name follow the Home Assistant language (`hass.config.language`), like the default texts
(4.4), not the language of the user's profile, while the rest of the page is translated by the frontend for the user
[DEDUCED: `async_get_translations` is called with `hass.config.language`]. Same for `test_event_name` inside the sent
message, which is what a real reminder would also show. 23.10, T-f.

Unchanged: `services.test_notification` (name, description, field), `common.test_notification_title` /
`test_notification_message`.

**Hide events and replace words (revision 17, spec; 13.6).** Same keys in `strings.json`, `translations/en.json`,
`translations/fr.json` (`strings.json` = English). Rules: double quotes escaped in JSON, `« »` in French, no single
quotes around a placeholder, **no brace** in any example (a `{...}` in a translation is read as a placeholder; fact
0.1.5), so the regular expression examples use only `^ $ ( | )`. Wording is a proposal; the owner may edit it without
code change.

- `options.step.init.menu_options`: `hide` "Hide events" / "Masquer des événements", `replace` "Replace words" /
  "Remplacer des mots", between `all_day` and `texts` (the keys stay exactly `_MENU_OPTIONS`).
- `options.step.hide.title`: "Hide events" / "Masquer des événements".
- `options.step.hide.description`: "Events whose title contains one of these words, or matches the regular
  expression, are treated as if they were not in the calendar: no reminder and no missed notice, and their reminders
  already waiting are dropped when you save. This applies to timed and all-day events. For the words, case, accents
  and repeated spaces do not matter, and a word also matches inside a longer word: poubelle hides \"Sortir les
  poubelles\"." / "Les événements dont le titre contient l'un de ces mots, ou correspond à l'expression régulière,
  sont traités comme s'ils n'étaient pas dans le calendrier : aucun rappel ni avis manqué, et leurs rappels déjà en
  attente sont supprimés à l'enregistrement. Cela s'applique aux événements horaires et de journée entière. Pour les
  mots, la casse, les accents et les espaces répétés sont sans importance, et un mot correspond aussi à l'intérieur
  d'un mot plus long : poubelle masque « Sortir les poubelles »."
- `options.step.hide.data.hidden_words`: "Words to hide" / "Mots à masquer".
- `options.step.hide.data_description.hidden_words`: "One word or group of words per input; use the add button for
  the next one. Empty inputs are ignored." / "Un mot ou groupe de mots par champ ; utilisez le bouton d'ajout pour le
  suivant. Les champs vides sont ignorés."
- `options.step.hide.data.hidden_pattern`: "Regular expression" / "Expression régulière".
- `options.step.hide.data_description.hidden_pattern`: "Optional. A Python regular expression searched in the
  title, whatever the case, for example `^(sortir|rentrer) les poubelles$`. Leave empty to hide by words only. Keep
  it short and simple: it is checked against every event at every reading of the calendar." / "Facultatif. Une
  expression régulière Python recherchée dans le titre, sans tenir compte de la casse, par exemple `^(sortir|rentrer)
les poubelles$`. Laissez vide pour masquer par mots seulement. Gardez-la courte et simple : elle est testée sur
  chaque événement à chaque lecture du calendrier."
- `options.step.replace.title`: "Replace words" / "Remplacer des mots".
- `options.step.replace.description`: "Change the title of the events in the messages. Each item replaces a text by
  another, in the order of the list, whatever the case; leave the replacement empty to remove the text. For example
  \" - anniversaire\" replaced by nothing turns \"Bastien - anniversaire\" into \"Bastien\". Repeated spaces are then
  merged and the title is trimmed; if nothing is left, the original title is kept. Only the messages change: hiding,
  the entities and the events of the integration use the original title." / "Modifie le titre des événements dans les
  messages. Chaque élément remplace un texte par un autre, dans l'ordre de la liste, sans tenir compte de la casse ;
  laissez le remplacement vide pour supprimer le texte. Par exemple « - anniversaire » remplacé par rien transforme
  « Bastien - anniversaire » en « Bastien ». Les espaces répétés sont ensuite fusionnés et le titre est rogné ; s'il
  ne reste rien, le titre d'origine est conservé. Seuls les messages changent : le masquage, les entités et les
  événements de l'intégration utilisent le titre d'origine."
- `options.step.replace.data.replacements`: "Replacements" / "Remplacements"; `data_description.replacements`: "One
  item per replacement: the text to replace and its replacement (add one with the add button)." / "Un élément par
  remplacement : le texte à remplacer et son remplacement (ajoutez-en un avec le bouton d'ajout)."
- `selector.replacements.fields.search`: `{"name": "Text to replace", "description": "Searched in the title whatever
the case; spaces at the start and at the end count."}` / `{"name": "Texte à remplacer", "description": "Recherché
dans le titre sans tenir compte de la casse ; les espaces au début et à la fin comptent."}`.
- `selector.replacements.fields.replace`: `{"name": "Replace with", "description": "Leave empty to remove the
text."}` / `{"name": "Remplacer par", "description": "Laissez vide pour supprimer le texte."}`.
- `options.error.invalid_pattern` (`{error}`): "This regular expression is not valid: {error}." / "Cette expression
  régulière n'est pas valide : {error}."
- `options.error.pattern_matches_empty`: "This regular expression also matches an empty text, so it would hide most
  events, or all of them. Make it require at least one character." / "Cette expression régulière correspond aussi à
  un texte vide : elle masquerait la plupart des événements, voire tous. Faites-lui exiger au moins un caractère."
- `options.error.empty_search`: "Each replacement needs a text to replace: fill it in, or remove the item." /
  "Chaque remplacement a besoin d'un texte à remplacer : remplissez-le, ou supprimez l'élément."
- Reused: `options.error.text_too_long` (`{max}` = `200` on these pages).
- `options.step.init.description`: unchanged (it names no page).

The add button label of the word list comes from the frontend ("Add" plus the field label, [DEDUCED] from the fact
of 13.6); "Words to hide" was chosen so that it reads well there. To check by the owner (R-e).

### 18.1 Default notification texts (`common`)

Read at setup through `async_get_translations` (4.4); never shown by the frontend. Constraints from hassfest (fact
0.1.5): no `'{marker}'`, no leading/trailing space, no HTML, no URL. Every value must also pass
`templates.validate_template` (with `MISSED_MARKERS` for `default_missed`) — a unit test checks this for every
language file.

| key                         | `en` (also in `strings.json`)                                | `fr`                                                                  |
| --------------------------- | ------------------------------------------------------------ | --------------------------------------------------------------------- |
| `default_reminder_before`   | `Event "{event_name}" starts in {event_date}.`               | `L'événement « {event_name} » se déroulera dans {event_date}.`        |
| `default_reminder_start`    | `Event "{event_name}" is starting.`                          | `L'événement « {event_name} » commence.`                              |
| `default_all_day_before`    | `Event "{event_name}" is in {event_date}.`                   | `L'événement « {event_name} » aura lieu dans {event_date}.`           |
| `default_all_day_start`     | `Event "{event_name}" is today.`                             | `L'événement « {event_name} » a lieu aujourd'hui.`                    |
| `default_ongoing`           | `Event "{event_name}" started {event_date} ago.`             | `L'événement « {event_name} » a commencé il y a {event_date}.`        |
| `default_past`              | `Event "{event_name}" has ended.`                            | `L'événement « {event_name} » est terminé.`                           |
| `default_missed`            | `Event "{event_name}" could not be notified to {missed_by}.` | `L'événement « {event_name} » n'a pas pu être notifié à {missed_by}.` |
| `test_notification_title`   | `Calendar NeverMiss`                                         | `Calendar NeverMiss`                                                  |
| `test_notification_message` | `Test notification for {calendar_name}.`                     | `Notification de test pour {calendar_name}.`                          |

The `default_missed` wording is neutral ("could not be notified to {missed_by}") because one `missed_text` serves both
the recipient's own notice and the fallback notice (open question N1). Wording is a proposal; the owner may edit
these strings without any code change.

## 19. Errors — who raises what, what the user sees

| situation                                           | where              | handling                                                    | user sees                                               |
| --------------------------------------------------- | ------------------ | ----------------------------------------------------------- | ------------------------------------------------------- |
| calendar missing/unavailable/provider error/timeout | `calendar_reader`  | `CalendarReadError` → pass without add/cancel               | warning log once per streak; queue keeps going          |
| malformed event in response                         | `models`           | item skipped                                                | debug log                                               |
| notify service missing / raises / times out         | `sender`           | `SendResult(False, msg)` → retry next minute                | `last_error` sensor, `send_problem` on, `_failed` event |
| step expires undelivered                            | `catchup`          | removed; start step → notices                               | `_expired` event; notice later                          |
| notice expires                                      | `catchup`          | removed                                                     | warning log, `_expired` event (kind missed)             |
| corrupt store file (invalid JSON)                   | `Store`            | Store renames the file, returns `None` → empty state        | error log + Home Assistant's own Repairs issue          |
| malformed records in the store                      | `models`           | record dropped, the others kept                             | warning log                                             |
| store file unreadable (I/O error)                   | `__init__` (setup) | `ConfigEntryNotReady` (`storage_unreadable`)                | setup retried by Home Assistant; translated message     |
| store written by a newer version (major)            | `__init__` (setup) | fixable issue created, then `ConfigEntryError` (14.1)       | translated error on the card; Repairs issue with purge  |
| purge confirmed but entry gone / no longer in error | `repairs`          | flow aborts, file untouched                                 | translated abort reason                                 |
| unexpected exception while planning                 | `coordinator`      | treated as a failed read (`steps=None`): queue still sent   | error log with traceback, once per streak               |
| unexpected exception in one delivery                | `coordinator`      | logged; other deliveries go on; pass saved, then re-raised  | `UpdateFailed`: entities unavailable until a good pass  |
| other unexpected exception in a pass                | `coordinator`      | propagates out of `_async_update_data` as `UpdateFailed`    | entities unavailable until the next good pass           |
| bad options                                         | `config_flow`      | form error                                                  | translated field error                                  |
| recipient name not offered (rev. 15, API or race)   | `SelectSelector`   | `InvalidData` before the step runs (13.4)                   | untranslated schema error; not reachable with the UI    |
| no notify service when adding a notifier (rev. 15)  | `config_flow`      | abort `no_notify_services` (13.4)                           | translated abort message                                |
| action on unknown/unloaded entry                    | `services`         | `ServiceValidationError` with translation key               | translated error                                        |
| test of a reminder fails for a service (rev. 16)    | `sender`           | `SendResult(False, msg)` in the result map, nothing retried | its line in the `test_result` menu (13.5)               |
| test of a reminder with no recipient (rev. 16)      | `config_flow`      | form error `base: no_recipients`, nothing sent              | translated error on the `test` page                     |
| hidden pattern invalid / too long / matches empty   | `validation`       | form error on `hidden_pattern` (rev. 17, 13.6)              | translated error, Python's message in `{error}`         |
| stored hidden pattern does not compile (hand-edit)  | `titles`           | pattern ignored (words still apply), entry starts           | one warning log at setup                                |
| replacement without a text to replace (rev. 17)     | `validation`       | form error `empty_search` on `replacements`                 | translated error on the `replace` page                  |

No `ConfigEntryAuthFailed` (no authentication). `ConfigEntryNotReady` only for a store file that exists but cannot
be read now (5.3, 14): a retry may succeed, and starting empty would re-send what the file records as sent.
`ConfigEntryError` only for the newer-version store (14.1): retrying cannot help, and the user has to act.

## 20. `manifest.json`

`"config_flow": true`, `"dependencies": ["calendar", "notify"]`, `"iot_class": "calculated"`,
`"integration_type": "service"`, `"requirements": []`, version bumped at release. `calculated` replaces the template's
`cloud_polling`: the integration polls nothing itself [DEDUCED from the iot_class definitions].

## 21. Test plan (single `integration` scope, 95 % branch coverage)

Revision 18: the changes to this plan are in 13.7 ("Tests").

All tests live in `tests/` and count toward the one `integration` gate (`scripts/test`, `--cov-branch`,
`coverage_fail_under = 95`). Pure modules are tested **without** the `hass` fixture (plain functions, fixed `now`,
`ZoneInfo("Europe/Paris")`), so they are fast and cover most branches. Fixtures in `tests/fixtures/`:
`get_events_timed.json`, `get_events_all_day.json`, `get_events_multi_day.json`, `get_events_recurring.json`,
`get_events_malformed.json`, shaped as section 4.1 (`{"calendar.test": {"events": [...]}}`, no `uid`).

| file                                      | covers                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| ----------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `test_models.py`                          | rule step ids; `NotifierConfig.from_entry` defaults (numbers, modes and booleans from const: `expiry_minutes` 30, `missed_expiry_minutes` 1440, `timed_mode`/`all_day_mode` `notify`, both `*_ignored_log` False; texts and default rule lists from a `DefaultTexts` fixture, stored texts win, an unknown key ignored, a float `expiry_minutes` → default), `expiry`/`missed_expiry` as `timedelta(minutes=...)`, `rule_for` finds the rule whatever the mode, `None` for an unknown step; `DefaultTexts.from_translations` (all keys, missing key → fallback); `default_options`; `strip_defaults` (equal text dropped, edited text kept, equal list dropped, list with one edited rule kept, numbers always kept); parsing timed/all-day/mixed/naive/missing/cancelled items; malformed response → `ModelError`; `event_key` stable across tz representations, changes with time and title, uid branch; state `to_dict`/`from_dict` round trip, bad records dropped                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `test_templates.py`                       | validate: ok, `{missed_by}` with `MISSED_MARKERS` ok and with `KNOWN_MARKERS` → `unknown_marker`, unknown marker, `{{ }}`, unbalanced, format spec, attribute access; render: missing value → `""`, unknown left verbatim; humanize fr/en boundaries (0, 59, 60, 90, 1439, 1440, 1500, 2880 min; 0/1/2 days); `format_when` timed/all-day, all-day end shown inclusive; truncate; `build_context` `missed_by` for one and for two recipients, absent by default                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `test_validation.py`                      | duration syntax (9.1, revisions 6 and 7), through the public `parse_duration_minutes`, `parse_days`, `format_duration_minutes`, `format_days` and through `parse_reminders` / `parse_all_day_reminders` (items, revision 12): every row of the 9.1 example table parsed to its value in minutes and displayed in its compact form; whitespace removed anywhere (`4 h 35`, `- 15 min`, `1 5` → 15); upper case (`2H`, `15MIN`, `6J`); sign rule (`-` before, `+` or none after, `-0` → 0, sign on the whole of `-1d12h`, `--15`, `+-15`, `-+15` → `None`); pattern order and fullmatch (`15` by pattern 1, `4h35min` by pattern 2, `4h35` and `4h5` by the bare-after-`h` pattern 3, `1d30` refused, `30min2h`, `1h1h`, `15m`, `15mn`, `1.5h`, sign alone, empty left side → `None` / `invalid_line`); 18-digit cap (an 18-digit number → `invalid_offset`, a 19-digit one → `invalid_line`); `j` synonym of `d` (revision 7: `6j`, `1j2h`, `1j2h30`, `1j30min` read as with `d`, `6d`/`6j` → `duplicate_offset`, all-day `2j` → 2, `1`/`1j` → `duplicate_days`, `1j2h` → `invalid_line`); bounds on the total (revision 8: `-7d` (−10080), `-168h` and `7d` (10080) accepted, `-7d1min` (−10081) and `7d1min` (10081) → `invalid_offset` with `{value}` `-7d1min` / `7d1min`, `-8d` and `-28d` (formerly valid) → `invalid_offset`); duplicates on the value (`15min`/`0h15`, `90`/`1h30`, `1d`/`24h` → `duplicate_offset` with the compact `{value}`); missed rule satisfied by `0min`; all-day: `2`, `2d`, `2 D` accepted, `1d2h`, `12h`, `30min` → `invalid_line`, `7` and `7d` accepted, `-1d`, `8`, `8d` and `61d` → `invalid_days` (`{value}` `-1d`, `8d`, `8d`, `61d`), `1`/`1d` → `duplicate_days`; `format_duration_minutes` for 0, ±15, 60, 120, 245 (`4h05`, revision 7), 65 (`1h05`), 275, 1440, 1470, 1500, 1565 (`1d2h05`), 1590, −2160, 8640 (never `j`, never `+`) and `format_days` 0, 1, 2, −1; round trip `parse_duration_minutes(format_duration_minutes(v)) == v` for every value in the bounds (or a dense sample) and `parse_days(format_days(v)) == v` for 0..7; defaults pre-filled as `-15min`, `0`, `1d`, `0`; `{line}` of `invalid_line` truncated to 60 characters. Existing: line grammar, `+15`, blanks, first `\|` split, every error code of section 9 (`{missed_by}` accepted in `missed_text`, `unknown_marker` elsewhere), missed-enabled rule for timed and all-day; expiry durations (9.2, revision 10) through `parse_expiry_minutes` and `validate_general`, for both `expiry_minutes` and `missed_expiry_minutes`: every row of the 9.2 table, `invalid_expiry` at `5min` / `6min` / `7d` / `7d1min` with `{min}` `6min` and `{max}` `7d`, `invalid_duration` for a bare number (`30`, `0`), a sign (`-1h`, `+1h`), a decimal, an unknown unit and an empty text with no placeholder (none in the message), `invalid_duration` winning over `invalid_expiry`, round trip `parse_expiry_minutes(format_duration_minutes(v)) == v` for 6..10080; ignored kinds: `validate_timed` with `timed_mode` ignore and an empty or invalid `reminders` → no error, with `notify` → `no_reminders` / line errors / `missed_requires_start_reminder`; `validate_all_day` the same for `all_day_reminders`; `missed_requires_*` only for a notified kind (timed ignored + all-day notified without `0` days → `missed_requires_day0_reminder`, and the reverse); both ignored → `nothing_to_notify` on `all_day_mode`, one notified → no such error; `normalize_service_names` (`" Notify.Alice "` → `alice`, blank dropped, duplicates after normalisation dropped keeping first order, `notify.` dropped once only, never raises); `invalid_service` for space, dot, dash, accent, with `{service}`; `fallback_overlap` on normalised names; check order per field; round trip format/parse, canonical rule order |
| `test_planner.py`                         | steps for negative/zero/positive offsets, several rules, all-day d2/d1/d0 at 08:00, multi-day first day only, ignore mode, timed events ignore all-day rules; `expire_at` with `expiry_minutes` 30 and 150; timed ignore → no `o` step, all-day ignore → no `d` step; `ignored_events` returns only events of an ignored kind whose log option is on and not yet in `seen` (keys added in place), and `[]` when the log option is off or the kind is notified; DST spring gap and autumn fold (Europe/Paris 2027-03-28, 2027-10-31), day rule crossing DST; read window with and without negative offsets, all-day (including a `d0` of two days ago still due with an expiry of 4320 min), read window with timed ignored (timed offsets not counted: `[now - expiry, now + 1 min]` plus the all-day widening) and with all-day ignored (no all-day widening), after outage, 7-day cap; outage formula never narrows (expiry 4320 min and offset `+1440` with `last_scan_at` 1 h ago → base start kept; 3-day outage → `last_scan_at - expiry - max_after`; 10-day outage → `now - 7 days` unless the base start is earlier), all-day window bounds across a DST night computed in UTC (the `- expiry` margin is exact hours); inputs in `Europe/Paris` and UTC give identical results (UTC normalisation, `as_utc` rejects naive); status at start-1 s / start / end-1 s / end, all-day exclusive end; `choose_text` table                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `test_catchup.py`                         | add due step; skip ledger; refresh copy; expiry at `expire_at - 1 s` / `expire_at`; latest_only with three due steps (only latest attempted, held ones superseded on success, held `o0` expiring with no later delivery → notice); `all` order; start step expiry → notice, non-start → none, `o-15` delivered then `o0` expired → notice; `missed_enabled=False` → none; notice `expire_at = created_at + missed_expiry` (1440 min default); `apply_config` with `timed_mode` ignore drops pending `o` items and with `all_day_mode` ignore pending `d` items, drops queued notices of that kind too, own and fallback; fallback dedup with `missed_by` (two recipients in the same pass → one fallback notice naming both; fallback already delivered → new one); notice dropped when a later step is delivered, not dropped by an earlier step (`o-15` via `forget`), fallback notice never dropped; notice and later step `o30` due in the same pass → notice skipped by `select_deliveries`, dropped on `o30` success, still queued and skipped on `o30` failure, attempted after `o30` expires; event vanished (read OK) → `CANCELLED`, back while due → re-queued with `attempts = 0`, back after expiry → ignored, no notice; `clear_queue` → `DISMISSED`, event still present and due → not re-queued; `forget` removes `DISMISSED`; `apply_config` with `missed_enabled=False` drops own and fallback notices, idempotent; notice created for an event already ended (outage) with `{status}` = `past` at send; outage: unseen expired `o0` with `notify_at > last_scan_at` → notice, `<=` or first run → nothing; cancellation only with a read and window coverage; read failure → no add/cancel; per-recipient failure isolation; grouping; `apply_config`; `clear_queue`; `forget`; ledger purge                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `test_calendar_reader.py`                 | (hass) a fake `calendar.get_events` handler registered on `hass.services` with `SupportsResponse.ONLY`: happy path through the real `async_call`; missing service, handler raising `HomeAssistantError`, timeout (patched constant), malformed response → `CalendarReadError`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `test_sender.py`                          | (hass) fake `notify.alice` / `notify.bob`; success with `message`/`title`; `ServiceNotFound`; handler raising; timeout; `available_notify_services` excludes `send_message`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `test_i18n.py`                            | (hass, real translation files) `hass.config.language = "fr"` → French defaults, `"en"` → English, `"de"` → English fallback; every `common` key present in `strings.json`, `en.json`, `fr.json`; every default text passes `validate_template` (`MISSED_MARKERS` for `default_missed`) and contains no `'{`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `test_init.py`                            | setup/unload/remove with `MockConfigEntry`; store removed on removal; queue saved at unload and reloaded; options change reloads without losing pending items; entry with no text options → texts in the HA language, change of `hass.config.language` + reload → texts follow, stored text kept; newer-version store (`hass_storage[storage_key(entry_id)] = {"version": 2, "minor_version": 1, "key": ..., "data": {}}`) → entry `SETUP_ERROR`, file still in `hass_storage`, issue present in the `issue_registry` fixture with `is_fixable`, `severity == ERROR`, `translation_key`, placeholders `title`/`storage_key`, `data == {"entry_id": ...}`, `config_entry_id`; newer **minor** version (`"version": 1, "minor_version": 2`) loads and opens no issue; stale issue (created by hand) deleted by a successful setup; `async_remove_entry` of an entry in error → file and issue gone                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `test_coordinator.py`                     | (hass, `freezer`, reader/sender patched at module boundary) pass at second 0; lock skip; one of three recipients failing → only it retried, others never duplicated; retry over minutes then success; retry until expiry then notice; calendar failing for several passes → nothing removed; event deleted/moved → cancelled, deleted then restored while due → sent; options save with `missed_enabled` off → queued notices gone after reload; restart in the middle of a retry with `hass_storage` pre-filled → resumes with stored attempts; multi-hour outage (`last_scan_at` hours ago) → one grouped notice, no stale reminders; first pass waits for `async_at_started`; bus events payloads; unexpected exception → entities unavailable then recover; ignored events (revision 9, `caplog`): timed ignored with `timed_ignored_log` on → one info line per event key with title, start and `timed`, not repeated at the next passes, no recipient name in it, nothing sent; log option off → no line; all-day the same with `all-day`; no line after a failed read                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `test_repairs.py`                         | (hass, `hass_storage`, `issue_registry`; `await async_setup_component(hass, "repairs", {})`; flows driven with `repairs_flow_manager(hass).async_init(DOMAIN, context={"issue_id": ...})` then `.async_configure(flow_id, {})` [VERIFIED API: `v/rep`, `v/rep-ih`], or with `start_repair_fix_flow` / `process_repair_fix_flow` and `hass_client` [VERIFIED helpers: `v/pt-rep`]) newer-version entry → init shows form `confirm` with placeholders `title`/`storage_key`; submit → `create_entry`, key removed from `hass_storage`, after `async_block_till_done` the entry is `LOADED` with an empty queue and the issue is gone; entry removed while the issue exists (issue recreated by hand without `config_entry_id`) → abort `entry_not_found`, issue kept; entry loaded in the meantime → abort `not_in_error`, file kept; issue `data` missing or not a `str` → abort `entry_not_found`; unknown fixable issue id → plain `ConfirmRepairFlow` that closes it; `issues.unsupported_storage_version` present in `strings.json`, `en.json`, `fr.json` with the same placeholders, and no top-level `description`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `test_config_flow.py`                     | user step: success (data, options holding only `recipients`/`fallback_recipients`, normalised, unique id, title), `no_recipients`, `invalid_service`, `unknown_service`, `fallback_overlap`, duplicate calendar → abort; options flow (revision 9): four steps in the order `init`, `reminders`, `all_day`, `texts`, each error code reachable, missed rule errors only for a notified kind, `nothing_to_notify` on the `all_day` step when both are ignored (and the flow goes on once all-day is set to notify); `expiry_minutes` / `missed_expiry_minutes` pre-filled `30min` / `1d`, `2h` stored as `expiry_minutes` 120 (int), `30`, `-1h` → `invalid_duration`, `5min` → `invalid_expiry`, the text replaced by the integer under the same key; with timed ignored an invalid `reminders` text is accepted and the stored rules kept, a valid one is stored; `timed_ignored_log` / `all_day_ignored_log` stored; `all_day_time` on the `all_day` step; saved options hold only the keys of `default_options` (an unknown key in `entry.options` is not carried over); forms pre-filled with language defaults, untouched defaults not stored and edited texts stored (`strip_defaults`), values saved and entry reloaded                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `test_sensor.py`, `test_binary_sensor.py` | states and attributes from a pre-filled store; items capped at 20; state truncated to 255; problem on/off                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `test_services.py`                        | each action: entry not found / not loaded; `run_now` all entries; `resend` nothing → error, due step re-sent; `clear_queue` writes `DISMISSED` and nothing returns next pass; `test_notification` response per recipient and fallback recipient, text in the HA language                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `test_diagnostics.py`                     | recipients redacted, counts present                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |

**Reminder lists (revision 11, built; aligned with the code in revision 12): changes to the plan above.**

- `test_validation.py`: the line-based cases (`|` split, blank lines, first `|`) are replaced by item cases through
  `parse_reminders` / `parse_all_day_reminders` and `validate_timed` / `validate_all_day`: every row of the 9.1
  example tables as the duration of one item (`{"offset": "4 h 35", "text": "x"}` → 275); `None`, absent key, `[]`,
  a tuple and a string → no item (then `no_reminders` when notified); an item that is not a mapping → skipped (no
  error; with no other item → `no_reminders`); an item with both fields empty or blank → skipped; empty duration
  with a text → `invalid_line` `{line}` ` | text`; an unreadable duration with an empty text → `invalid_line`
  `{line}` `abc | `; a valid duration with an empty text → `empty_text` (no `{line}`); a missing key read as empty;
  extra keys ignored by the parser; `{line}` = `duration | text` with the text whitespace collapsed, truncated to 60
  characters; bounds, duplicates across items (`15min` and `0h15` in two items → `duplicate_offset` `{value}`
  `15min`); an item refused only for its text still makes a later item with the same duration a duplicate; marker
  errors; missed-start rule found through any spelling of `0`; items submitted out of order → rules in canonical
  order; `format_reminders` / `format_all_day_reminders` give `[{"offset": "-15min", "text": ...}, {"offset": "0",
...}]` and `[{"days": "1d", ...}, {"days": "0", ...}]` for the defaults, a malformed stored rule (bool, float,
  missing key, non-str text) skipped; round trip `parse_reminders(format_reminders(rules))` and
  `parse_all_day_reminders(format_all_day_reminders(rules))` equal to the rules for a sample in the bounds.
- `test_config_flow.py`: the `reminders` and `all_day` steps submitted with lists of dicts (durations as text) store
  the integers under the same key; the forms are pre-filled with the item lists in compact display (suggested
  values read from the schema); an empty list with the kind notified → `no_reminders`, with the kind ignored → the
  effective rules kept (an empty list does not parse); an invalid item on an ignored page → accepted, stored rules
  kept; an item with an extra key, a missing `offset` / `days` / `text` key (both sub-fields `required`) or a
  non-string duration → `InvalidData` from the selector (proves the selector is attached to the field); the
  serialised schema (`voluptuous_serialize` with `cv.custom_serializer`) shows `object` with `multiple: True`,
  `label_field` `offset` / `days`, `description_field` `text`, the two fields with `required: True` (the text one
  `multiline`) and `translation_key`; each error code on the list field, including `invalid_line` with its `{line}`
  in `description_placeholders`; after an error the form shows the submitted list; saving an untouched form stores
  no reminder key (`strip_defaults`).
- `test_translations.py`: `selector.reminders.fields.{offset,text}` and `selector.all_day_reminders.fields.{days,text}`
  present with `name` in `strings.json`, `en.json`, `fr.json`; `invalid_line` keeps `{line}` in the three files.
- Manual (13.1, not automatable here): the list renders and works in the owner's Home Assistant, French and
  English.

**Options flow menu (revision 13, spec): changes to the plan above.** All in the one `integration` scope (there is
no separate client scope: no client package).

- `test_validation.py` (pure, no `hass`):
  - `validate_timed` with the new `all_day_mode` argument: timed ignore + all-day ignore → `nothing_to_notify` on
    `timed_mode`; timed ignore + all-day notify → `[]`; timed notify → the existing cases, whatever `all_day_mode`.
  - `validate_missed_enabled` (stored shape): missed off → `[]` whatever the rules; missed on with both kinds
    notified and both `0` entries → `[]`; missing timed `0` → one error on `missed_enabled`, code
    `missed_requires_zero_reminders`, no placeholder; missing all-day `0` → the same single error; both missing →
    still one error; a kind ignored without `0` → no error for it; a rule `{"offset": False}` or `{"offset": 0.0}`,
    a non-mapping rule, a non-list value → counted as no start entry.
  - `validate_combination`: valid defaults → `[]`; both ignored → `nothing_to_notify` on `all_day_mode`; timed `0`
    missing with missed on → `missed_requires_start_reminder` on `reminders`; all-day `0` missing →
    `missed_requires_day0_reminder` on `all_day_reminders`; all three at once → the three errors in that order;
    missed off → no missed error.
- `test_config_flow.py` (hass, options flow driven with `hass.config_entries.options.async_init(entry_id)` and
  `async_configure(flow_id, {"next_step_id": ...})` [VERIFIED key: `data_entry_flow.py` line 427]):
  - `init` → result type `MENU`, `step_id == "init"`, `menu_options == ["general", "reminders", "all_day",
"texts", "save"]`.
  - Every menu option reached once (an option without its `async_step_*` would raise `UnknownStep` only when
    chosen): `general`, `reminders`, `all_day`, `texts` → a `FORM` with that `step_id`; `save` → `CREATE_ENTRY`.
  - Each page, submitted valid → back to the `MENU` `init`, and `entry.options` **unchanged** at that point; then
    `save` → `entry.options` holds the new values (stored shape, `strip_defaults` applied) and the entry is
    reloaded.
  - Pending values survive navigation: change `expiry_minutes` to `2h` on `general`, open `general` again → the
    form's suggested value is `2h`; same for a reminders list (compact display of the pending integers) and a text.
  - `save` with no page opened, and `save` after pages submitted unchanged → `CREATE_ENTRY`, options equal to the
    stored ones, **no reload** (the entry's setup is not run again; e.g. a patched `async_setup_entry` call count,
    or `entry.state` and the coordinator object unchanged).
  - Abandon: open pages, submit valid values, then `hass.config_entries.options.async_abort(flow_id)` → `entry.options`
    unchanged.
  - The former sequence is gone: submitting `general` returns the menu, not `reminders`; submitting `texts` returns
    the menu, not `CREATE_ENTRY`.
  - Cross rules on pages, both orders: (a) stored missed off and timed rules without `0`; `general` with missed on
    → `missed_requires_zero_reminders` on `missed_enabled`; then `reminders` with a `0` entry added → menu; then
    `general` with missed on → menu; `save` → stored. (b) missed on; `general` with missed off → menu;
    `reminders` without `0` → menu (accepted); `save` → stored. (c) all-day ignored pending, `reminders` with
    `timed_mode` ignore → `nothing_to_notify` on `timed_mode`. (d) timed ignored pending, `all_day` with
    `all_day_mode` ignore → `nothing_to_notify` on `all_day_mode` (existing case, now through the menu). (e)
    missed on pending and a page error of the general page itself (`no_recipients`) → that error, not the cross
    one.
  - `save` with an entry already invalid (`MockConfigEntry` options `missed_enabled: True` and `reminders:
[{"offset": -15, "text": "x"}]`) → `FORM` `step_id == "reminders"` with `errors == {"reminders":
"missed_requires_start_reminder"}`, pre-filled with the effective list; submit a list with `0` → `MENU`; `save`
    → `CREATE_ENTRY`. Same with `timed_mode` and `all_day_mode` both `ignore` stored → `FORM` `all_day` with
    `errors == {"all_day_mode": "nothing_to_notify"}`; and with only the all-day `0` missing → `FORM` `all_day`,
    error on `all_day_reminders`. Also: the invalid entry fixed from another page (`general` with missed off) then
    `save` → `CREATE_ENTRY`.
  - The existence check of recipients still exempts only stored names (H1): a stored unregistered name is
    accepted, a new unregistered one → `unknown_service`, also on a second visit of `general`.
  - All existing per-page cases (every error code, selectors, ignored-kind storage, `strip_defaults`, unknown stored
    keys dropped) kept, now reached through the menu, with `general` instead of `init` as the step id.
- `test_translations.py`: `options.step.init.menu_options` keys equal to `_MENU_OPTIONS` in `strings.json`,
  `en.json`, `fr.json`; `options.step.init` has no `data`; `options.step.general` holds every field of the general
  form (`data` and `data_description`); `options.error.missed_requires_zero_reminders` present in the three files;
  no step block named `save`.
- Manual (owner): the menu shows the five translated labels in French and in English; after a page, the dialog
  shows the menu again; the button label of a page (23.7 M-b); closing the dialog discards the changes.

**Start reminder checkbox (revision 14, spec): changes to the plan above.** Single `integration` scope (no client
package).

- `test_validation.py` (pure):
  - `parse_timed_page` / `parse_all_day_page` replace `parse_reminders` / `parse_all_day_reminders` in every
    existing item case; those cases pass a page mapping `{"reminders": [...], "start_reminder": ..., "start_text":
...}`. Cases that put `0` in the list now expect `start_in_list` (or `same_day_in_list`).
  - `start_in_list` for every spelling of 0 in a timed item (`0`, `-0`, `+0`, `0min`, `0h`, `0h0`, `0d`, `0j`, `0 h
0`), no placeholder, on `reminders`; `same_day_in_list` for `0`, `0d`, `0j`, `-0` on `all_day_reminders`, and
    **not** `invalid_days`; a `0` item with an invalid text still gives `start_in_list` (text not checked); two `0`
    items → two errors, first shown; a `0` item does not make a later `0` a duplicate.
  - Box ticked with a valid text → the `0` rule in the result, canonical order (timed: between `-15` and `30`;
    all-day: last), text stripped; box ticked and empty list → one rule, no `no_reminders`; box ticked with blank
    text → `empty_text` on `start_text` / `same_day_text`; 1001 characters → `text_too_long` `{max}` `1000`;
    `{missed_by}` → `unknown_marker` on the text field; `{` → `invalid_template`.
  - Box unticked: text ignored (blank, too long or invalid text → no error); box absent, `None` or `False` → unticked;
    unticked and empty list → `no_reminders` on the list field; unticked, empty list and a text error elsewhere →
    no `no_reminders`.
  - `validate_timed` / `validate_all_day` notified with missed on and box unticked → `missed_requires_*` on
    `start_reminder` / `same_day_reminder`, also when the list is empty (together with `no_reminders` on the list);
    box ticked → no missed error even if its text is invalid; missed off → no missed error; ignored kind → `[]`
    whatever the box, the text and the list (and `nothing_to_notify` unchanged).
  - `format_reminders` / `format_all_day_reminders` leave out the `0` rule: defaults → `[{"offset": "-15min", ...}]`
    and `[{"days": "1d", ...}]`; a list holding only the `0` rule → `[]`.
  - `start_rule_text`: default lists → the start texts; no `0` rule → `None`; `{"offset": False}`, `{"offset":
0.0}`, `0` with a non-str text, a non-mapping rule, a non-list value → `None`.
  - `validate_combination`: the timed and all-day R-missed errors now on `start_reminder` / `same_day_reminder` (the
    three-error case keeps its order); `validate_missed_enabled` unchanged, its cases still pass.
  - Round trip: for a sample of stored rule lists with and without the `0` rule, building the page input from
    `format_*` + `start_rule_text` (box = text is not None) and parsing it with `parse_*_page` gives the same rules.
- `test_config_flow.py` (hass):
  - Schema of `reminders`: field order `timed_mode`, `timed_ignored_log`, `start_reminder`, `start_text`,
    `reminders`; `start_reminder` a boolean selector, `start_text` a multiline text selector, both optional; same
    for `all_day` with `same_day_reminder` / `same_day_text` after `all_day_time`.
  - Pre-fill with default options: box ticked, text = language default start text (`fr` and `en`), list without
    `0` (`-15min` only; all-day `1d` only). Stored rules without `0`: box unticked, text = language default. Stored
    `0` rule with a custom text: box ticked with that text.
  - Submit the default page untouched → menu; `save` → no `reminders` / `all_day_reminders` key stored
    (`strip_defaults`), no `start_*` / `same_day_*` key anywhere in `entry.options`.
  - Untick the box with missed off → stored list without the `0` rule; tick it with a new text → stored `{"offset":
0, "text": <stripped text>}`; the next visit of the page in the same flow shows the pending state (box and text).
  - `0` typed in the list → `errors == {"reminders": "start_in_list"}` (all-day: `same_day_in_list`); missed on and
    box unticked → `errors == {"start_reminder": "missed_requires_start_reminder"}` (all-day on
    `same_day_reminder`); box ticked with empty text → `errors == {"start_text": "empty_text"}`; after an error with
    the box unticked, the form shows it unticked (suggested value `False`, also when the key was absent from the
    submit).
  - Ignored kind: box unticked and a valid list → stored without `0`; `0` in the list, or a ticked box with an empty
    text → accepted, effective rules kept.
  - `save` on an entry already invalid (missed on, stored timed rules without `0`) → `FORM` `reminders` with
    `errors == {"start_reminder": "missed_requires_start_reminder"}` and the box unticked; tick it → menu; `save` →
    `CREATE_ENTRY`. Same for all-day → `FORM` `all_day`, error on `same_day_reminder`. Both kinds ignored stored →
    `FORM` `all_day`, `nothing_to_notify` on `all_day_mode` (page chosen through `_PAGE_FIELDS`).
  - General page: `missed_requires_zero_reminders` unchanged (stored shape), reached by unticking the box with
    missed off, then turning missed on.
- `test_translations.py`: the new `data` / `data_description` keys and the codes `start_in_list`,
  `same_day_in_list` present in the three files; for every value under `options.step.reminders`,
  `options.step.all_day`, `options.step.general.data_description.missed_enabled`, `selector.reminders`,
  `selector.all_day_reminders` and `options.error`, none of the substrings `0 (`, `at 0`, `à 0`, `0 jour`, `0 day`,
  `offset 0`, `décalage 0`, ` or 0`, ` ou 0` (a small list, so a later edit cannot bring the explanation of zero
  back; the revision 14 wording of 18 contains none of them); placeholders unchanged per key across the three files.
- Manual (owner): on both pages, in French and English, the box and its text appear before the list with their
  labels; ticking / unticking works; the list no longer shows `0`; typing `0` in the list shows the new message.

**Recipients and catch-up (revision 15, spec): changes to the plan above.** Single `integration` scope (no client
package, so no client tests); the pure modules are still tested without `hass`. Every test of a removed behaviour is
deleted, not skipped (no dead code, owner).

- `test_models.py` (pure):
  - `service_names`: `None`, a string, a dict → `[]`; a list and a tuple → the names; non-`str` items (`1`, `None`,
    a dict) and `""` dropped; duplicates dropped keeping first occurrence and order; names kept as given
    (`" Alice"`, `"Notify.Alice"`, `"notify.alice"` unchanged and distinct: no normalisation any more).
  - `from_entry`: recipients read through `service_names`; an entry whose options hold `catch_up: "all"` builds a
    config (key ignored) and `NotifierConfig` has no `catch_up` attribute; `default_options` has no `catch_up` key.
  - Deleted: the `normalize_service_name(s)` cases (`" Notify.Alice "` → `alice`, prefix removed once).
- `test_validation.py` (pure): `validate_general` → `no_recipients` for an empty or absent list and for a list of
  non-strings; `fallback_overlap` `{service}` for a name in both lists (exact names: `alice` and `Alice` do **not**
  collide); a name with a space, dot, dash or accent → **no** error (the slug check is gone); the expiry cases
  unchanged. Deleted: every `invalid_service` case, the check-order case that included it.
- `test_catchup.py` (pure):
  - The latest-only cases run with a config that has no mode: three due steps of one event → only the latest
    attempted, held ones `SUPERSEDED` after its success; held `o0` expiring with no later delivery → notice; a due
    step whose later step was already `SENT` → `SUPERSEDED` at `reconcile` without being queued.
  - `apply_result(state, delivery, result, now)` (no `config`): success supersedes the earlier queued steps of the
    same event and recipient, drops the recipient's own earlier notice, keeps fallback notices; failure unchanged.
  - Deleted: the `all` order case and every parametrisation over the mode.
- `test_coordinator.py` (hass): unchanged scenarios; it passes through the new `apply_result` signature (a multi-step
  catch-up after an outage sends only the latest reminder per event and recipient).
- `test_config_flow.py` (hass):
  - Step `user`: no notify service registered → abort `no_notify_services` at the first call (no form). With
    `notify.alice` and `notify.bob` registered: the schema of `recipients` / `fallback_recipients` serialises as a
    `select` with `multiple: True`, `mode: "dropdown"`, `options == ["alice", "bob"]` and `custom_value: False` (or
    absent); `send_message` registered too is not among the options. Submit `["alice"]` → entry with
    `options == {"recipients": ["alice"], "fallback_recipients": []}`. Submit `["carol"]` (not offered),
    `["notify.alice"]`, `["send_message"]` or `["Alice"]` → `InvalidData` raised by `async_configure` (the selector,
    proving `custom_value` is off), no entry. Submit `[]` → `errors == {"recipients": "no_recipients"}`. Same name in
    both lists → `fallback_overlap`.
  - Page `general`: a stored name whose service is not registered (`MockConfigEntry` options `recipients:
["gone"]`) is among the options and pre-filled; submitting it unchanged → menu (accepted, no error); removing it
    then re-adding it on a second visit → accepted. A name accepted on a first visit, then its service removed, is
    still offered on the second visit. A name never stored and not registered → `InvalidData`. The schema has no
    `catch_up` field; an entry storing `catch_up` → after `save`, `entry.options` has no `catch_up` key.
  - Deleted: `invalid_service`, `unknown_service` (config and options), `send_message` typed by hand →
    `unknown_service`, the H1 cases "new unregistered name → `unknown_service`", every `catch_up` case.
- `test_translations.py`: `config.abort.no_notify_services` present in the three files; `invalid_service`,
  `unknown_service` absent from `config.error` and `options.error`; `selector.catch_up`,
  `options.step.general.data.catch_up` and `data_description.catch_up` absent; in the three files, the
  `data_description` of `recipients` and `fallback_recipients` (config `user` and options `general`) contain none of
  `type`, `typed`, `prefix`, `saisi`, `tapez`, `préfixe` (case-insensitive), so the free-typing wording cannot come
  back.
- Manual (owner, French and English): adding a notifier shows the recipients as a pick list with an add button and
  no free typing; the add list hides services already chosen; the options page shows a stored name whose service is
  missing as a chip; the general page has no catch-up field.

**Test a reminder (revision 16, spec): changes to the plan above.** Single `integration` scope (no client package,
so no client tests); `sample.py` is pure and tested without `hass`.

- `test_sample.py` (new, pure; `ZoneInfo("Europe/Paris")`, fixed `now` with seconds, e.g. 14:07:42 UTC; a
  `SampleLabels` fixture with recognisable words):
  - `sample_choices`: default config → `o-15` ("...15min before"), `o0` (start label), `d1` ("...1d before"), `d0`
    (same-day label), `missed`, in that order; offsets `-1d2h`, `30`, `245` → `{duration}` `1d2h`, `30min`, `4h05`
    with the before / after labels; all-day `2` → `2d`; timed ignored → no `o` value; all-day ignored → no `d` value;
    `missed_enabled` off → no `missed`; no `back` value (the flow adds it); every value unique.
  - `sample_event` + `sample_messages`, for each row of the 13.5 table: the rendered message of a text made of every
    marker (`{status} {minutes_until} {minutes_ago} {days_until} {event_date} {event_start} {event_end}
{event_name}`) equals the expected string: `o-15` → `future 15 0 0 15 min ...`, `o0` → `ongoing 0 0 0 ...`,
    `o30` → `ongoing 0 30 ...`, `d1` → `future ... 1 1 day` with `{event_start}` the date of tomorrow, `d0` →
    `ongoing ... 0`; seconds of `now` ignored (start on the whole minute); `{event_name}` = the labels' event name;
    description and location empty.
  - Text choice: the rule's own text in every row, never `ongoing_text` / `past_text` (configs whose ongoing and past
    texts are distinct strings).
  - Title: `group` off → the title context holds the event (`{event_name}` in `title_text` rendered); `group` on →
    only `{calendar_name}`; missed → only `{calendar_name}`, whatever `group`.
  - Recipients: a step → one message per recipient, none for a fallback; `missed` → recipients with `{missed_by}` =
    their own name, fallbacks with every recipient joined by `", "`; `missed` with timed ignored → the all-day `d0`
    sample (`{days_until}` 0); missed with timed notified and `expiry_minutes` 90 → `{minutes_ago}` 90.
  - Caps: a text rendering above 4000 characters and a title above 250 are truncated with `…`.
  - Unknown value (`o-99` not configured, `o-15` of an ignored kind, `back`, `xyz`) → `ValueError`.
  - DST: `d1` on 2027-03-27 (spring-forward night ahead) → `{days_until}` 1 and the start date 2027-03-28.
- `test_models.py`: `SampleLabels.from_translations` reads every key of `TEST_LABEL_KEYS`; a missing key → the key name.
- `test_i18n.py` (hass, real files): `async_load_sample_labels` in `fr` (French words), `en`, `de` (English fallback);
  every key of `TEST_LABEL_KEYS` present in `strings.json`, `en.json`, `fr.json`; `{duration}` present in exactly the
  three keys `test_label_timed_before`, `test_label_timed_after`, `test_label_all_day_before`, in the three files,
  and no other placeholder in any of the keys.
- `test_sender.py` (hass): `async_send_each` → `{}` for no message; two services, one failing → `{"alice": "ok",
"bob": "<error>"}` in order; a service twice → sent once, the first message; sends run concurrently (two handlers
  that each wait on an event the other sets, or a patched `async_send` recording overlap).
- `test_calendar_reader.py` (hass): `calendar_name` → the friendly name; no state → the entity id; a state without
  friendly name or with `""` → the entity id.
- `test_coordinator.py` / `test_services.py`: unchanged expectations for `test_notification` (same response, same
  title and message, recipients and fallbacks, a failing service reported); `_async_deliver` still renders
  `{calendar_name}` from the friendly name.
- `test_config_flow.py` (hass, `notify.alice`, `notify.bob`, `notify.carol` registered with recording handlers,
  options driven through the menu):
  - `init` → `menu_options == ["general", "reminders", "all_day", "texts", "test", "save"]`.
  - `test` → `FORM` `step_id == "test"`; the serialised schema shows a single `select` (not `multiple`), `mode:
"dropdown"`, no `custom_value`, options `[{"value": "o-15", ...}, {"value": "o0", ...}, {"value": "d1", ...},
{"value": "d0", ...}, {"value": "missed", ...}, {"value": "back", ...}]` with the English labels; with
    `hass.config.language = "fr"` the French labels.
  - `back` → `MENU` `init`, no handler called.
  - `o-15` → handlers of the recipients called once each with the rendered `title` / `message` (event name "Test
    event", "15 min" in the default text), the fallback handler not called; result `MENU` `step_id ==
"test_result"`, `menu_options == ["test", "init"]`, `description_placeholders["reminder"]` = the label,
    `["results"]` = ``- `alice`: ok`` lines in order.
  - A failing recipient (handler raising `HomeAssistantError`) and an unregistered stored one (`"gone"`) → their
    lines carry the error texts; the others still `ok`.
  - `missed` → recipients and fallbacks called, `{missed_by}` as specified.
  - From `test_result`: `test` → the `test` form pre-filled with the value just tested; `init` → the main menu.
  - Effective values: on `reminders` change the text of `-15min` (not saved), then `test` / `o-15` → the new text is
    sent; set timed events to ignore on `reminders` (pending) → the `test` form lists no `o` value; turn missed
    notices off on `general` (pending) → no `missed`.
  - Nothing recorded: after tests, `entry.options` unchanged, the coordinator's state (pending, ledger) and the
    stored file in `hass_storage` unchanged, no `calendar_nevermiss_*` bus event (listener on the three event
    types), `_pending` unchanged (then `save` → `CREATE_ENTRY` with the stored options, **no reload**).
  - Entry not loaded (`MockConfigEntry` added without setup, or setup patched to fail): the options flow `test` page
    sends and shows the result.
  - Entry stored with `recipients: []` (hand-edited) → `test` / `o-15` → `errors == {"base": "no_recipients"}`, no
    handler called.
- `test_translations.py`: `options.step.init.menu_options` keys equal `_MENU_OPTIONS` (now with `test`);
  `options.step.test` (`title`, `description`, `data.reminder`, `data_description.reminder`) and
  `options.step.test_result` (`title`, `description` with exactly `{reminder}` and `{results}`, `menu_options` keys
  `test` and `init`) in the three files; the `common.test_*` keys of `TEST_LABEL_KEYS` in the three files.
- Manual (owner, French and English): the menu shows "Test a reminder" before "Save"; the dropdown lists the
  reminders as written in the lists; a test arrives on the phone with the expected text and title; the result menu
  shows one line per service and its two options work; closing after a test and reopening shows the stored values.

**Hide events and replace words (revision 17, spec): changes to the plan above.** Single `integration` scope (no
client package, so no client tests); `titles.py` is pure and tested without `hass`.

- `test_titles.py` (new, pure):
  - `normalize_title`: case (`POUBELLES` → `poubelles`), accents (`Évènement` → `evenement`), `Straße` → `strasse`,
    repeated and edge spaces, tabs and newlines collapsed; `œ` kept as `œ` (documents the limit).
  - `hidden_words`: `None`, a string, a dict → `[]`; blanks and non-str items dropped; stripped; duplicates on the
    normalised form (`Poubelle`, `poubelle `, `POUBELLE`) → first kept as typed; a word made only of a combining
    accent dropped; order kept.
  - `replacement_list`: non-list → `[]`; non-mapping, blank or non-str `search` dropped; missing or non-str `replace`
    → `""`; spaces of `search` kept; order kept.
  - `TitleRules.from_options`: empty → no word, no pattern, no replacement; a blank pattern → `None`; an invalid
    stored pattern (`"("`) → `None` and one warning (`caplog`), words still used; compiled once (the object holds a
    `re.Pattern` with `IGNORECASE`).
  - `is_hidden`: owner example `poubelle` hides "Sortir les poubelles", "SORTIR LES POUBELLES", "sortir les
    poubelles " and "Sortir les poubelles"; `evenement` hides "Événement"; word with inner spaces `les  poubelles`
    hides "Sortir les poubelles"; a word inside a longer word hides (`art` / "Départ", documents H-a); no match →
    False; pattern `^sortir` hides "Sortir les poubelles" (case-insensitive) and not "Ne pas sortir"; pattern on the
    original title (accents not folded: `evenement` as a pattern does not hide "Événement"); words or pattern
    either suffices; no rules → never hidden.
  - `display`: owner example `" - anniversaire"` → `""` turns "Bastien - anniversaire" into "Bastien" and "Bastien
    - Anniversaire" too; order matters (two replacements whose result differs when swapped); literal search (`.` and
      `(` match only themselves); a replacement holding `\1` or `\n` inserted literally; every occurrence replaced;
      result whitespace collapsed and stripped; empty result → original title unchanged; no replacement → title
      returned unchanged (inner double spaces kept); growth bounded: 500 × `a` with `a` → 200 characters gives at most
      `EVENT_FIELD_MAX_LEN` characters.
  - `compile_pattern`: valid → `re.Pattern`; `"("` → `re.error`.
- `test_validation.py` (pure): `validate_hide` / `hide_options`: empty input → no error, `{hidden_words: [],
hidden_pattern: ""}`; blank and duplicate words dropped silently; a 201-character word → `text_too_long` on
  `hidden_words` with `{max}` `200`, 200 accepted; pattern `"   "` → stored `""`; pattern `"("` → `invalid_pattern`
  with a non-empty `{error}`; 201 characters → `text_too_long` (no compile attempted); `x|`, `.*`, `a?`, `^$` →
  `pattern_matches_empty`; `^(sortir|rentrer) les poubelles$` → valid and stored as typed (leading / trailing spaces
  of a pattern kept). `validate_replacements` / `replacement_options`: `[]`, absent, not a list → valid, `[]`
  stored; an empty row skipped; `{"search": "  ", "replace": "x"}` → `empty_search`; `{"search": " - anniversaire",
"replace": ""}` stored as typed; `replace` absent → `""`; 201 characters in either → `text_too_long`; non-mapping
  item skipped; order kept; duplicates accepted.
- `test_models.py`: `default_options` holds the three keys with `[]`, `""`, `[]`; `strip_defaults` keeps them;
  `from_entry` builds `titles` from the options (words normalised, pattern compiled, replacements in order) and the
  empty `TitleRules()` when they are absent; a `NotifierConfig` built without `titles` has the empty rules.
- `test_planner.py`: `build_steps` gives no step to a hidden timed event nor to a hidden all-day event, and the
  usual steps to the others in the same read; `ignored_events` never returns a hidden event (kind ignored, log on);
  `read_window` unchanged by the rules.
- `test_catchup.py`: `apply_config` drops the pending items and the notices (own and fallback) of a hidden event,
  keeps those of others, writes no ledger entry; `reconcile` with the steps of a read where the event is hidden →
  its queued step `CANCELLED`; then un-hidden while the step is due → re-queued with `attempts = 0`; a step `SENT`
  before hiding is not re-queued after un-hiding; an `o0` that expired while hidden (passes kept scanning) creates no
  notice after un-hiding.
- `test_templates.py`: `build_context(..., titles=TitleRules(replacements=...))` → `event_name` replaced; default →
  `summary`; `event_description` / `event_location` untouched.
- `test_sample.py`: a configuration with a replacement matching the test event name → the sent `{event_name}` is
  replaced; a hidden word matching the test event name → the test is still sent.
- `test_coordinator.py` (hass, reader / sender patched): a hidden event in the read → nothing sent, no bus event, its
  stored pending item gone after an options change and reload; replacement → the sent message and the lone-step
  title hold the replaced name while the `calendar_nevermiss_sent` event data and the `last_success` sensor hold the
  original summary; changing the replacements and reloading does not re-send a step already sent.
- `test_config_flow.py` (hass, through the menu):
  - `init` → `menu_options == ["general", "reminders", "all_day", "hide", "replace", "texts", "test", "save"]`.
  - `hide` → `FORM`; the serialised schema shows `hidden_words` as `text` with `multiple: True` and
    `hidden_pattern` as single `text`, both optional; pre-filled from the entry (words as typed, pattern).
  - Submit words `["Poubelle", "", "poubelle ", "anniversaire"]` and a pattern → menu; `save` → `entry.options`
    holds `hidden_words == ["Poubelle", "anniversaire"]` and the pattern; reload done.
  - Each error code on its field (`text_too_long`, `invalid_pattern` with `{error}` in `description_placeholders`,
    `pattern_matches_empty`); after an error the form shows the submitted values.
  - `replace` → `FORM`; the schema serialises as `object`, `multiple: True`, `label_field` `search`,
    `description_field` `replace`, `search` required, `replace` not required, `translation_key` `replacements`;
    submit `[{"search": " - anniversaire", "replace": ""}]` → menu, `save` → stored as typed; an item without
    `search` → `InvalidData`; `{"search": "", "replace": "x"}` → `empty_search`.
  - Pending values survive navigation (reopen `hide` / `replace` → the pending values); closing before `save` →
    options unchanged; the test page (13.5) uses the pending replacements.
- `test_diagnostics.py`: `hidden_words`, `hidden_pattern`, `replacements` redacted.
- `test_translations.py`: `menu_options` keys equal `_MENU_OPTIONS`; `options.step.hide` (`title`, `description`,
  `data` / `data_description` of both fields), `options.step.replace` (`title`, `description`,
  `data.replacements`, `data_description.replacements`), `selector.replacements.fields.{search,replace}` with
  `name`, `options.error.{invalid_pattern,pattern_matches_empty,empty_search}` in the three files;
  `invalid_pattern` holds exactly `{error}`; no other placeholder (no `{` at all) in the hide and replace keys.
- Manual (owner, French and English): the word list shows one input per word with add and remove buttons and a
  readable add label; the replacement list shows its rows; a hidden event of the real calendar sends nothing; a
  replaced title arrives on the phone; leading space of a search kept (R-b).

As built (revision 5), the suite also has `test_store.py` (the store wrapper through `hass_storage`),
`test_translations.py` (keys and placeholders of `strings.json`, `en.json`, `fr.json`, including
`exceptions.storage_unreadable`) and `test_integration_loads.py`. `test_init.py` covers the unreadable store
(`HomeAssistantError` and `OSError` from `Store.async_load` → `SETUP_RETRY`, translation key `storage_unreadable`);
`test_config_flow.py` covers `send_message` typed by hand → `unknown_service` and the options flow accepting stored
but unregistered recipients.

Real-world checks that stay manual (plan "Niveau 3"): paste real `calendar.get_events` output for timed, all-day,
recurring and multi-day events on the owner's calendar, confirm the date formats and the absence of `uid`, then turn
them into fixtures.

## 22. Ordered implementation list (one commit each)

Revision 18: items 48 to 53 are in 13.7 ("Build").

Status (revision 5): every item below is implemented, with its test file. The list is kept as the record of the
build order.

Production items are for `ha-developer`; after each, `ha-test-writer` adds the matching test file as its own commit
(`test: ...`). Pure modules first, so most logic is tested before any HA code exists.

1. `const.py` — constants, enums, defaults (default expiries, default offsets, translation keys of the default
   texts), limits (and `manifest.json`: `config_flow`, `dependencies`, `iot_class`).
2. `models.py` — dataclasses, `DefaultTexts`, `default_options`, `strip_defaults`,
   (de)serialisation, `event_from_response_item`, `parse_get_events_response`, `event_key`.
3. `templates.py` — tokenizer, validation with `KNOWN_MARKERS` / `MISSED_MARKERS`, rendering, `{missed_by}` context,
   humanised durations, date formatting.
4. `validation.py` — line parsing/formatting (canonical order), option validation (expiry bounds), error codes.
5. `planner.py` — read window, steps, all-day/DST, status, text choice.
6. `catchup.py` — reconcile, expiry, notices (`missed_by`), catch-up selection, results, purge, clear/forget.
7. `store.py` — `NeverMissStore`, schema v1, removal helper.
8. `i18n.py` + `strings.json`, `translations/en.json`, `translations/fr.json` holding only the `common` default
   texts (18.1) — `async_load_default_texts`.
9. `calendar_reader.py` — `calendar.get_events` call and error mapping.
10. `sender.py` — notify call, timeout, error mapping, service listing.
11. `coordinator.py` — snapshot, pass orchestration, timer, lock, bus events, action helpers.
12. `__init__.py` — setup/unload/remove entry, default texts loaded, runtime data, `CONFIG_SCHEMA` (platform list
    empty until 15–16).
13. `repairs.py` + the Repairs pieces of `__init__.py`, `const.py` and the translations (14.1, 18):
    `ISSUE_UNSUPPORTED_STORAGE`, `ISSUE_DATA_ENTRY_ID` and `unsupported_storage_issue_id` in `const.py`. In
    `async_setup_entry`: create the issue before raising `ConfigEntryError`, and delete it after a successful load.
    In `async_remove_entry`: delete it. `repairs.py`: `async_create_fix_flow` and `PurgeStorageRepairFlow`.
    `issues.unsupported_storage_version` in `strings.json`, `en.json`, `fr.json`, plus the reworded
    `exceptions.unsupported_storage_version` message. No manifest change (fact 0.1.7).
14. `config_flow.py` + config/options sections of `strings.json`/translations — user step and options flow
    (pre-fill with language defaults, `strip_defaults` on save).
15. `entity.py` + `sensor.py` + entity translations — three sensors.
16. `binary_sensor.py` + translation — problem sensor.
17. `services.py` + `services.yaml` + service/exception translations — four actions registered in `async_setup`.
18. `diagnostics.py`.
19. `translations/fr.json` complete review and `README.md` configuration section (`{missed_by}`, default
    texts following the HA language, the purge through Repairs).

**Options flow, second round (revision 9 spec, built; revision 10 records what was built):**

20. `const.py` + `models.py` — `KindMode` (replaces `AllDayMode`), the new `CONF_*` names,
    `DEFAULT_EXPIRY_MINUTES` / `DEFAULT_MISSED_EXPIRY_MINUTES`, `DEFAULT_TIMED_IGNORED_LOG` /
    `DEFAULT_ALL_DAY_IGNORED_LOG`, `EXPIRY_MINUTES_MIN` / `EXPIRY_MINUTES_MAX`; `NotifierConfig` fields of section
    4, `default_options` with the new keys (→ `test_models.py`).
21. `validation.py` — `parse_expiry_minutes` (9.2), `invalid_duration` / `invalid_expiry` in `validate_general`,
    `validate_timed` / `validate_all_day` with the ignore rules and `nothing_to_notify` (→ `test_validation.py`).
22. `planner.py` — no steps for an ignored kind, read window sized by the notified kinds,
    `ignored_events(events, config, seen)` (→ `test_planner.py`); `catchup.apply_config` with the step ids of the
    notified kinds, and the queued notices of an ignored kind dropped (O7) (→ `test_catchup.py`).
23. `coordinator.py` — `_log_ignored`, the once-per-event info log of ignored events (6.1) (→ `test_coordinator.py`).
24. `config_flow.py` + `strings.json` / `en.json` / `fr.json` — four-step options flow, text expiry fields, the
    keys of section 18 (→ `test_config_flow.py`, `test_translations.py`).

**Reminder lists (revision 11, owner decision U1; built, revision 12):**

25. Built: `const.py` `ITEM_OFFSET` / `ITEM_DAYS` / `ITEM_TEXT`; `validation.py` `parse_reminders` /
    `parse_all_day_reminders`, `format_reminders` / `format_all_day_reminders`, `_RuleSyntax` with `_TIMED_SYNTAX` /
    `_ALL_DAY_SYNTAX`, `_submitted_pairs`, `_parse_pair`, `_parse_items` with the item grammar of 9; the line
    functions (`parse_reminder_lines`, `parse_all_day_lines`, `format_reminder_lines`, `format_all_day_lines`,
    `_parse_line`, `_parse_lines`, `_LineSyntax`) removed (→ `test_validation.py`).
26. Built: `config_flow.py` `_reminders_selector(key, duration_field)` for the two lists (13), pre-fill and save;
    `strings.json` / `en.json` / `fr.json` the `selector.*.fields` keys and reworded descriptions and
    `invalid_line` (18) (→ `test_config_flow.py`, `test_translations.py`). Still to do: the manual check of 13.1 /
    23.6 by the owner; the fallback menu only if it fails and the owner asks for it.

**Options flow menu (revision 13, owner request M1; spec, not built):**

27. `validation.py` — `ERROR_MISSED_REQUIRES_ZERO`, the `all_day_mode` parameter of `validate_timed`,
    `validate_missed_enabled`, `validate_combination`, `_has_start_entry` (9.3) (→ `test_validation.py`).
28. `config_flow.py` + `strings.json` / `en.json` / `fr.json` — `init` as the menu, step `general`, every page back
    to the menu, `_effective()` pre-fill, the page form helpers, `save` with `validate_combination` and the reopened
    page; the translation keys of 18 (→ `test_config_flow.py`, `test_translations.py`). `README.md`: the options
    section describes the menu and the Save option.

**Start reminder checkbox (revision 14, owner decision Z1; spec, not built):**

29. `const.py` + `validation.py` — `FORM_START_REMINDER`, `FORM_START_TEXT`, `FORM_SAME_DAY_REMINDER`,
    `FORM_SAME_DAY_TEXT`; `ERROR_START_IN_LIST`, `ERROR_SAME_DAY_IN_LIST`; the four new `_RuleSyntax` attributes;
    step 4b of `_parse_pair`; `_start_text`, `_page_pairs`; `parse_timed_page` / `parse_all_day_page` replacing
    `parse_reminders` / `parse_all_day_reminders`; `format_*` without the `0` rule; `start_rule_text` (and
    `_has_start_entry` on top of it); `validate_timed` / `validate_all_day` / `validate_combination` with the missed
    errors on the box fields (9.4) (→ `test_validation.py`).
30. `config_flow.py` + `strings.json` / `en.json` / `fr.json` — the box and text fields on both pages, pre-fill,
    the unticked box kept after an error, `_timed_options` / `_all_day_options` through `parse_*_page`,
    `_PAGE_FIELDS` and the page choice of `save` (13.3); every key of 18 (revision 14) (→ `test_config_flow.py`,
    `test_translations.py`).
31. `README.md` — remove every explanation of `0` as "at the start" / "the day itself": the reminder pages describe
    the "Reminder at the start" / "Reminder on the day" box and its text before the list; the duration line reads
    "with `-` before the start, without a sign after it"; the `0` rows of the two example tables and of the
    "Writing durations" table go (the box is shown as a line above each example table); "Days before ... from `1`
    to `7`"; the "Some rules span two pages" paragraph, **Missed notices** in General, the rules paragraph after the
    durations table and the "Missed notices" section say "tick the reminder at the start / on the day" instead of
    "a reminder at `0`"; the default values table reads "`-15min` and the reminder at the start" / "`1d` and the
    reminder on the day"; the compact display examples drop `0`. The `step_id` explanation in "Entities" keeps `o0`
    / `d0` (ids, unchanged) and says `o0` is the reminder at the start, `d0` the reminder on the day. No test file.

**Recipients and catch-up (revision 15, owner decisions P1 and K1; spec, not built).** One commit each, test file
after its item:

32. `const.py` + `models.py` + `catchup.py` + `coordinator.py` — remove `CatchUp`, `CONF_CATCH_UP`,
    `DEFAULT_CATCH_UP`, `NotifierConfig.catch_up`, the `catch_up` entry of `default_options` and its read in
    `from_entry`; latest-only code unconditional in `_plan_one`, `select_deliveries`, `_after_step_sent`; `config`
    removed from `_after_step_sent`, `_apply_success`, `apply_result` and the coordinator call (10.6)
    (→ `test_models.py`, `test_catchup.py`).
33. `models.py` + `validation.py` — `service_names` replacing `normalize_service_name(s)`, `_NOTIFY_PREFIX` and the
    `NOTIFY_DOMAIN` import removed; `ERROR_INVALID_SERVICE`, `_SERVICE_SLUG`, the slug loop and the re-exports
    removed from `validation.py` (13.4) (→ `test_models.py`, `test_validation.py`).
34. `config_flow.py` + `strings.json` / `en.json` / `fr.json` — `_service_selector` without `custom_value`,
    `ERROR_UNKNOWN_SERVICE` and `_general_errors` removed, `_with_recipient_lists`, abort `no_notify_services`, the
    `catch_up` field removed from `_general_form`; the keys of 18 (revision 15) (→ `test_config_flow.py`,
    `test_translations.py`).
35. `README.md` — "Add a notifier": **Recipients** "chosen from a list: pick one, then use the add button for the
    next; only the notify services that exist are listed, by their name without `notify.` (for example
    `mobile_app_pixel`); nothing can be typed; `notify.send_message` is not offered (it needs an entity target); with
    no notify service the notifier cannot be added: set one up first"; **Fallback recipients** "chosen from the same
    list". "1. General": **Recipients** and **Fallback recipients** "chosen from the list as above; names already
    saved stay in the list and selected even when their service is not registered right now (for example while the
    mobile app integration is still loading)"; the **Catch-up** bullet removed. "Default values": the Catch-up row
    removed. "Retry and catch-up": the bullet on the two modes becomes "When several reminders of the same event are
    due at once for a recipient (for example after an outage), only the latest one is sent. The earlier ones are
    held, and dropped once the later one is delivered; if the later one never gets through, the earlier ones expire
    normally."; the outage bullet loses "(subject to the catch-up mode)" and says "(only the latest one per event, as
    above)". The tagline "retry and catch-up" stays (catch-up still happens). No test file.

**Test a reminder (revision 16, owner decision T1; spec, not built).** One commit each, test file after its item:

36. `sender.py` + `calendar_reader.py` + `coordinator.py` — `async_send_each` (11.2) and `calendar_name` (11.1);
    the coordinator's `_calendar_name` removed and `async_test_notification` rewritten on top of both, behaviour
    unchanged (6) (→ `test_sender.py`, `test_calendar_reader.py`; `test_coordinator.py` / `test_services.py` only if
    a patch target moved).
37. `const.py` + `models.py` + `i18n.py` + `strings.json` / `en.json` / `fr.json` (the `common.test_*` keys only) —
    `TK_TEST_*`, `TEST_LABEL_KEYS`, `DURATION_PLACEHOLDER`, `FORM_TEST_REMINDER`, `TEST_CHOICE_MISSED`,
    `TEST_CHOICE_BACK`; `SampleLabels`; `async_load_sample_labels` with `_async_common` / `_warn_missing` (4.4, 18)
    (→ `test_models.py`, `test_i18n.py`).
38. `sample.py` — `SampleMessage`, `sample_choices`, `sample_event`, `sample_messages` (13.5) (→ `test_sample.py`).
39. `config_flow.py` + `strings.json` / `en.json` / `fr.json` (options keys) — `_STEP_TEST`, `_STEP_TEST_RESULT`,
    `test` in `_MENU_OPTIONS` before `save`, `_TEST_RESULT_OPTIONS`, `async_step_test`, `async_step_test_result`,
    `_async_labels`, `_known_effective` (also used by `async_step_save`), `_effective_config`, `_test_form`,
    `_results_text`; the options keys of 18 (revision 16) (→ `test_config_flow.py`, `test_translations.py`).
40. `README.md` — in "Options": a "Test a reminder" entry after "Texts": choose a reminder of a notified kind (or the
    missed notice), it is sent at once to the recipients (the missed notice also to the fallback recipients) with a
    fictitious event "Test event", using the values of the window even if not saved; nothing is recorded; the result
    lists each service ("ok" = accepted by the service, not necessarily delivered); "Back to the menu, send nothing"
    leaves the page. Mention that the `test_notification` action still sends the generic test message. No test file.

**Hide events and replace words (revision 17, owner decisions W1 and W2; spec, not built).** One commit each, test
file after its item:

41. `const.py` + `titles.py` — `CONF_HIDDEN_WORDS`, `CONF_HIDDEN_PATTERN`, `CONF_REPLACEMENTS`, `ITEM_SEARCH`,
    `ITEM_REPLACE`, `FILTER_TEXT_MAX_LEN`; `Replacement`, `TitleRules` (`from_options`, `is_hidden`, `display`),
    `normalize_title`, `hidden_words`, `replacement_list`, `compile_pattern` (13.6) (→ `test_titles.py`).
42. `models.py` — `NotifierConfig.titles` (last field, default `TitleRules()`), read in `from_entry`; the three keys
    in `default_options` (→ `test_models.py`).
43. `planner.py` + `catchup.py` — hidden events skipped by `build_steps` and `ignored_events`; `apply_config` drops
    the pending items and notices of hidden events (7, 10) (→ `test_planner.py`, `test_catchup.py`).
44. `templates.py` + `coordinator.py` + `sample.py` — `build_context(..., *, titles=...)`, `event_name` through
    `titles.display`; the four calls pass the config's `titles` (8, 13.6) (→ `test_templates.py`,
    `test_sample.py`, `test_coordinator.py`).
45. `validation.py` — `ERROR_INVALID_PATTERN`, `ERROR_PATTERN_MATCHES_EMPTY`, `ERROR_EMPTY_SEARCH`, `validate_hide`,
    `hide_options`, `validate_replacements`, `replacement_options` (13.6) (→ `test_validation.py`).
46. `config_flow.py` + `diagnostics.py` + `strings.json` / `en.json` / `fr.json` — `_STEP_HIDE`, `_STEP_REPLACE`,
    the new `_MENU_OPTIONS`, `async_step_hide` / `_hide_form`, `async_step_replace` / `_replace_form`; `TO_REDACT`
    with the three keys; the keys of 18 (revision 17) (→ `test_config_flow.py`, `test_diagnostics.py`,
    `test_translations.py`).
47. `README.md` — in "Options", two entries after "3. Reminders - All-day events": "4. Hide events" (words: one per
    input with the add button, case / accents / spaces ignored, matched anywhere in the title including inside a
    longer word, example `poubelle`; regular expression: optional, Python syntax, searched in the title whatever the
    case, example `^(sortir|rentrer) les poubelles$`, keep it simple, a pattern matching an empty text is refused;
    hidden events get no reminder and no missed notice, their waiting reminders are dropped at save, un-hiding
    brings back the reminders still due) and "5. Replace words" (ordered pairs, case-insensitive literal text, empty
    replacement removes, example "Bastien - anniversaire" → "Bastien", spaces merged, empty result keeps the
    original, only the messages change, not the entities, the bus events nor the hiding); "Texts" becomes 6 and
    "Test a reminder" 7 (it notes that replacements apply to the test and hiding does not); "Default values" gains
    three rows (none). No test file.

Matching test files, one commit each after their item: `test_const.py` is not needed (constants are covered through
the others); 2 → `test_models.py`, 3 → `test_templates.py`, 4 → `test_validation.py`, 5 → `test_planner.py`,
6 → `test_catchup.py`, 7 → covered in `test_init.py`/`test_coordinator.py` (store round trip through `hass_storage`),
8 → `test_i18n.py`, 9 → `test_calendar_reader.py`, 10 → `test_sender.py`, 11 → `test_coordinator.py`,
12 → `test_init.py`, 13 → `test_repairs.py` plus the newer-version cases added to `test_init.py` (section 21),
14 → `test_config_flow.py`, 15/16 → `test_sensor.py`/`test_binary_sensor.py`, 17 → `test_services.py`,
18 → `test_diagnostics.py`.

Item numbers changed in revision 4 (old 13–18 are now 14–19). The item-number comments that `__init__.py` carried
then are gone from the built code.

## 23. Decisions

Owner answers to the questions of revision 1 (recorded in `CLAUDE.md`, section "Owner decisions from the architecture
review"), and where each one lives in this document. F-rows come from the review of the pure modules, C-rows from
the coordinator review, S-rows from the duration syntax, B1 from the owner decision on the bounds of reminders (all
also in `CLAUDE.md`).

| #   | question (revision 1)                                | decision                                                                                                                                                                                                                                                  | sections           |
| --- | ---------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------ |
| Q1  | no `uid` from `calendar.get_events`                  | Event key = fingerprint including the title; a title edit during a due step may re-send it, accepted. Official action only, no internal API.                                                                                                              | 0.1.1, 4.3         |
| Q2  | `missed_enabled` option                              | Kept, default on; when on, an entry at offset `0` (and at `0` days when all-day events are notified) is required.                                                                                                                                         | 9, 13              |
| Q3  | start missed after an earlier reminder was delivered | A notice is sent when the start step expires undelivered, even if an earlier reminder was delivered.                                                                                                                                                      | 10.1, 10.4         |
| Q4  | held versus superseded                               | In `latest_only`, earlier due steps are held and become superseded only when a later step is delivered.                                                                                                                                                   | 10.2, 10.3         |
| Q5  | drop a queued notice after a later delivery          | Yes, when a later step of the same event reaches that recipient; never for fallback notices.                                                                                                                                                              | 10.3               |
| Q6  | lifetime of the missed notice                        | Own setting: the missed notice lifetime, default `1d`, separate from the step expiry (default `30min`). Both typed as text durations and stored in minutes (O1, O2).                                                                                      | 3, 4, 9, 13, 18    |
| Q7  | who missed it                                        | `{missed_by}` marker (service names) for `missed_text` only.                                                                                                                                                                                              | 8, 10.4, 18.1      |
| Q8  | reminder editing UI                                  | Multi-line text, one `offset \| text` rule per line. **Superseded by U1 (revision 11)**: a list of objects.                                                                                                                                               | 9, 13              |
| Q9  | notifiers per calendar                               | One; unique id = the calendar entity id.                                                                                                                                                                                                                  | 13                 |
| Q10 | language of the default texts                        | Default texts follow the Home Assistant language (`fr`, `en`; anything else → `en`), loaded from the translation files at setup.                                                                                                                          | 4.4, 18.1          |
| Q11 | length caps                                          | Message 4000, title 250, event fields 500 characters.                                                                                                                                                                                                     | 3, 8               |
| Q12 | read frequency                                       | Read the calendar every minute.                                                                                                                                                                                                                           | 6                  |
| Q13 | `CANCELLED` events                                   | Count as absent (pending steps cancelled).                                                                                                                                                                                                                | 4.2                |
| Q14 | `resend` semantics                                   | Replays only a step that is still due.                                                                                                                                                                                                                    | 16                 |
| Q15 | `clear_queue`, `test_notification` scope             | `clear_queue` also clears missed notices; `test_notification` also reaches fallback recipients.                                                                                                                                                           | 16                 |
| Q16 | recipient and fallback at once                       | Refused (`fallback_overlap`).                                                                                                                                                                                                                             | 9                  |
| Q17 | notify failures HA does not report                   | **Revised in revision 18 (N1, 23.12):** every send uses `notify.send_message` on notify entities. Originally: no entity-based `notify.send_message` for now; the fallback recipients are the answer.                                                      | 0.1.3, 1           |
| F3  | vanished event comes back                            | Re-queued if the step is still due (`CANCELLED` does not block); `clear_queue` keeps its effect (`DISMISSED` blocks).                                                                                                                                     | 3, 10.1, 16        |
| F7  | `missed_enabled` switched off                        | Queued, unsent missed notices are dropped (at the reload, `apply_config`).                                                                                                                                                                                | 5.3, 13            |
| F8  | notice for an event already ended                    | Still created (plan rule kept); `{status}` lets the text say so.                                                                                                                                                                                          | 10.4, 8            |
| C1  | store written by a newer version                     | Entry refuses to start (`ConfigEntryError`, translated) and offers a purge: a fixable Repairs issue whose fix deletes the file and reloads.                                                                                                               | 0.1.7, 5.3, 14.1   |
| C2  | one delayed store write per pass                     | Accepted for now; optimise later if needed.                                                                                                                                                                                                               | 5.2                |
| S1  | duration syntax of reminder lines (after PR #1)      | Left part: durations `d`/`h`/`min` (`-15min`, `2h`, `4h35`, `1d2h30`), bare number = minutes, bare minutes only after `h`; `-` = before; bounds and duplicates on the value in minutes. All-day: `n` or `nd`. Compact display. Stored integers unchanged. | 9, 9.1, 13, 18, 21 |
| S1b | minutes after `h` in the display (follow-up)         | Two digits: `4h05`, `1h05`, `1d2h05` (`4h5` is still read).                                                                                                                                                                                               | 9.1, 21            |
| S1d | French unit letter (follow-up)                       | `j` (jour) accepted as a synonym of `d` in the timed and all-day fields (`6j`, `1j2h`, `2j`); the display always writes `d`.                                                                                                                              | 9.1, 13, 18, 21    |
| B1  | bounds of reminders (owner, revision 8)              | Timed offsets `-7d` to `7d` (−10080..10080 min; was −40320), all-day `0` to `7` days (was 60); out of bounds keeps `invalid_offset` / `invalid_days`. Read lookahead ≤ about 8 days. The 7-day outage look-back cap is unchanged.                         | 3, 7, 9, 9.1, 21   |

Owner decisions on the options flow, second round after PR #1 (revision 9, `CLAUDE.md`):

| #   | question                         | decision                                                                                                                                                                                                                                                                             | sections              |
| --- | -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------- |
| O1  | how expiry durations are typed   | Text, same parser as the reminders (`15min`, `2h`, `1d`, `1h30`, `1j`); a bare number and any sign are refused (`invalid_duration`); bounds `6min` to `7d` (`invalid_expiry`).                                                                                                       | 3, 9, 9.2, 13, 18, 21 |
| O2  | how expiry durations are stored  | Integer minutes `expiry_minutes` / `missed_expiry_minutes`, defaults 30 and 1440, shown `30min` / `1d` with the compact formatter.                                                                                                                                                   | 3, 4, 13              |
| O3  | layout of the reminders          | Two pages: `reminders` "Reminders - Timed events" (`timed_mode`, `timed_ignored_log`, `reminders`) and `all_day` "Reminders - All-day events" (`all_day_mode`, `all_day_ignored_log`, `all_day_time`, `all_day_reminders`). Order: general, timed, all-day, texts.                   | 13, 18                |
| O4  | ignoring a kind of event         | Each page has `notify` (default) / `ignore`. Ignored: the reminders field is not required (stored only if it parses); optional "log ignored events" (default off): info log once per event key per Home Assistant run (in memory), with title, start and kind, never the recipients. | 4, 6.1, 7, 9, 13      |
| O5  | both ignored; missed-notice rule | Both kinds ignored is refused (`nothing_to_notify`). The entry at `0` required by missed notices applies only to the notified kinds.                                                                                                                                                 | 9, 13                 |
| O6  | migrations                       | None of any kind before a first release: renamed or removed options and stored keys are dropped, no compatibility code for config entries, options or store content.                                                                                                                 | 4, 5.1, 13            |

Owner decisions on the reminders UI, third round after PR #1 (revision 11, `CLAUDE.md`):

| #   | question                 | decision                                                                                                                                                                                                                                                                                                                                                           | sections                 |
| --- | ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------ |
| U1  | how reminders are edited | A list UI on each reminder page: `ObjectSelector` with `multiple`, `fields`, `label_field`, `description_field`; one object per reminder, a free-text duration (syntax of 9.1, validated at save with the existing parser) and a text. Stored data unchanged (integers and texts). Frontend rendering not verified; fallback: a menu of pages add / edit / delete. | 9, 9.1, 13, 13.1, 18, 21 |
| U2  | validation of the list   | Validation, bounds, duplicates, `invalid_*` errors and the missed-start rule unchanged; errors attached to the reminders field (`reminders` / `all_day_reminders`).                                                                                                                                                                                                | 9, 13, 18                |

Owner decisions that closed the questions of 23.5 (revision 10, `CLAUDE.md`, last bullets of "Owner decisions on the
options flow"):

- O7 (closes O-a): switching a kind to `ignore` also drops the queued, unsent missed notices of that kind, own and
  fallback, as switching `missed_enabled` off does. Built in `catchup.apply_config` (5.3, 13).
- O8 (closes O-d): ignored events are logged at the moment they would have been handled, i.e. when they enter the
  normal read window; the read window is not widened for an ignored kind (6.1, 7).
- O9 (closes O-e): names in the code are `KindMode`, the stored keys `timed_mode`, `all_day_mode`,
  `timed_ignored_log`, `all_day_ignored_log`, `expiry_minutes`, `missed_expiry_minutes`, and the form field names
  equal the stored keys (3, 9, 13, 18).
- O6 is confirmed by the code: no migration; an old `expiry_hours` is ignored by `from_entry` and dropped at the
  next options save (4).
- O-c is closed as built: `nothing_to_notify` is raised on the `all_day` step, field `all_day_mode` only (9).

Owner decisions from the review of the Home Assistant side (also in `CLAUDE.md`):

- H1: the options flow checks the existence of a `notify.*` service only for recipients newly added; stored ones
  are accepted even if not registered right now (section 13). **Revision 15 (P1):** the existence check is gone (a
  new name can only be picked among existing services); "stored ones are accepted" still holds, through the list of
  offered names (13.4).
- H2: the read frequency stays every minute. Hypothesis to check on the owner's real Google or local calendar
  [DEDUCED from the HA source, not run]: every `calendar.get_events` also forces an update of the calendar entity at
  its provider (`should_poll`), which may be costly for polling providers such as CalDAV.

Review outcomes of revision 3 that needed no owner decision: outage read-window formula only widens (7); pure
functions normalise datetimes to UTC at entry (2); Q5 also applies within one pass (10.2) and only to later steps
(10.3); recipient names normalised by `normalize_service_names` and checked as slugs (`invalid_service`, 9).

### 23.1 Open questions (new in revision 2)

- **N1 — One `missed_text` for two audiences.** The same text serves the recipient's own notice (`{missed_by}` = its
  own service) and the fallback notice (`{missed_by}` = the recipients who missed it). The proposed default is
  therefore neutral: "L'événement « {event_name} » n'a pas pu être notifié à {missed_by}." Is that wording acceptable,
  or do you want a separate `fallback_missed_text` option (one more text, one more translation key)?
- **N2 — Duration wording and date formats** (left from Q10, which answered only the language): "15 min", "1 h 30",
  "1 jour 3 h", "0 jour" / "1 h 30 min", "1 day 3 h", and dates `%d/%m/%Y %H:%M` (fr) / `%Y-%m-%d %H:%M` (en), section 8. Kept as designed unless you object.
- **N3 — Bounds of the expiry fields:** decided by the owner in revision 9 (O1): `6min` to `7d` for both.

### 23.2 Questions of revision 4 (decided)

Both were answered by the owner ("Owner decisions on the purge repair" in `CLAUDE.md`): R1 accepted, the confirm
text warns about it; R2 the purge deletes the file, no copy. The questions are kept as asked.

- **R1 — Duplicates after a purge.** A purge empties the ledger and `last_scan_at`. The first pass after the reload
  is a first run, so reminders still due in the normal read window go out again, even if the newer version had
  already sent them. Nothing is caught up for the gap, and no missed notices are created for it (14.1). The confirm
  text warns about this. Is that acceptable? Without the ledger, no design can tell which reminders were already
  sent, so the only way to avoid these duplicates is to not purge.
- **R2 — Delete or keep a copy.** The design deletes the file (`Store.async_remove`), as the owner's word "purge"
  says. Renaming it instead (for example `calendar_nevermiss.<entry_id>.newer`) would let a later upgrade recover the
  queue, but it needs file I/O of our own in the executor and leaves files that nothing cleans up. Keep the plain
  delete?

### 23.3 Code versus design: points not settled (revision 5)

Places where the built code differs from what this document designed and where the difference may matter. The
document above describes the code; these need an owner or developer decision, not a silent fix.

- **D1 — Read-window guard (section 7).** The code keeps `last_scan_at < start` before the outage extension;
  revision 3 had dropped it. Consequence: after a short outage, an expired positive-offset step of an event that
  ended before the base window may never be recorded as `EXPIRED` (no ledger entry, no `_expired` event). Notices
  are not affected. Drop the guard to match revision 3, or keep it and accept the gap?
- **D2 — `"notify. foo"` (section 9).** The name is not stripped again after `notify.` is removed, and the flows
  normalise twice (once in the flow, once in `validate_general`). Through the forms the user sees `unknown_service`
  for `" foo"` rather than `invalid_service`. Nothing invalid is stored, but the message is less clear. Either strip
  after the prefix (design) or validate the flow's normalised list without re-normalising it. **Closed by revision
  15 (P1):** names are no longer typed nor normalised (13.4), so the case cannot occur; the owner's answer D2 ("leave
  as is") is superseded.
- **D3 — Naive datetimes (section 2).** `as_utc` was not built, so pure functions do not reject a naive `datetime`;
  `astimezone` would read it as the system's local time. No caller passes one today. The test plan line "`as_utc`
  rejects naive" (section 21, `test_planner.py`) has no matching code.
- **D4 — Planner errors and `last_scan_at` (section 6.1).** A planner exception is treated like a failed read, so
  `last_scan_at` is not advanced and the next successful pass extends the window back to the last good scan. This
  is consistent, but a persistent planner bug would leave `last_read_ok` False with only one error log per streak.
  Confirm this is the wanted visibility (the `last_error` sensor shows send errors only).

### 23.4 Duration syntax: architect choices still to confirm (revisions 6 and 7)

S1b and S1d were decided by the owner (rows in the table above). The three choices below are what the code does
today (`validation.py`, read); they stay open only in the sense that the owner has not confirmed them. Each is cheap
to change in one function.

- **S1a — `+` sign.** Accepted as an explicit "after" in reminder lines (`+30` = `30`); refused in the expiry fields
  (9.2). The display never writes it. (`_split_sign`)
- **S1c — Unit parts not range-checked.** `25h` and `4h75` are accepted (only the total is bounded) and shown back
  as `1d1h` and `5h15`. Refusing `h > 23` or minutes `> 59` would be stricter but adds error cases.
  (`parse_duration_minutes`)
- **S1e — `{value}` of `invalid_offset` / `duplicate_offset`.** The compact display of the value, not the text as
  typed, so two colliding spellings show one value. (`_RuleSyntax.display`, was `_LineSyntax.display`)

### 23.5 Options flow, second round: still open (revision 10)

O-a, O-c, O-d and O-e are closed (O7, O-c as built, O8, O9 in the table above). What remains:

- **O-b — Scope of "once per event per Home Assistant run" (6.1).** The set of logged event keys
  (`coordinator._ignored_logged`) lives in the coordinator and is cleared at unload, so an entry reload (every
  options save) starts a new set and an ignored event is logged once more. Keeping it across reloads would need a
  set in `hass.data`, outside the entry. Is "once per entry setup" enough?
- **O-f — `_log_ignored` outside the planning `try` (6.1)** [DEDUCED from the code, not run]. It is called after
  the `try` of `_async_plan`, so an unexpected exception in `ignored_events` (or in the log call) would not be
  treated as a planning failure: it would fail the whole pass (`UpdateFailed`) before the queue is sent. The risk
  is low (pure code over already parsed events), but moving the call inside the `try`, or guarding it, would keep
  the rule "a planning bug never stops the queue". Developer's call.

### 23.6 Reminder lists: still open (revision 12)

The list is built (revision 12); U-b to U-d are built as proposed and stay cheap to change. What is still open is
the frontend, which only the owner can check on a real Home Assistant (13.1).

- **U-e — Frontend rendering, to check by the owner (13.1).** On both pages, in French and in English: the list
  shows add / edit / delete controls; each row shows the duration (`label_field`) and the text
  (`description_field`); the item sub-form shows the translated labels "Duration" / "Durée", "Days before" / "Jours
  avant", "Text" / "Texte" and their descriptions (not the raw keys `offset` / `days` / `text`); the pre-filled list
  appears (`-15min`, `0`; `1d`, `0`); a field error (submit `-15 mn`, a duplicate, an empty text) is visible on the
  list. If it renders badly, the owner decides whether the fallback menu of 13.1 is built.
- **U-a — Required sub-fields (as built, behaviour to observe).** Both sub-fields are `required: True` text
  selectors (the text one multiline), so the frontend should mark them as mandatory and may refuse to close the
  item sub-form while one is empty [DEDUCED]. Server side, a missing key gives an untranslated `InvalidData` error,
  while a key present with `""` reaches our translated `invalid_line` (empty duration) or `empty_text` (empty
  text). To observe during U-e: what the frontend sends when a sub-field is left empty or cleared (key absent, or
  `""`), and whether the error shown is ours. If it is the untranslated one, switching both to `required: False`
  is a one-line change in `_reminders_selector` (the parser already reads a missing key as empty).
- **U-b — Content of `{line}` (built).** `duration | text` (text whitespace collapsed, 60 characters), only for an
  unreadable duration; a valid duration with an empty text gives `empty_text` without a placeholder.
- **U-c — List shown sorted after a save (built).** Stored rules are canonical; the list comes back sorted and in
  compact spelling after a save (the submitted list is kept as typed while the form shows an error).
- **U-d — Empty rows skipped (built).** An item whose duration and text are both blank is ignored; an item that is
  not a mapping is ignored too (the selector refuses it first).

### 23.7 Options flow menu (revision 13)

Owner request and decided scope (`CLAUDE.md`, "Owner decisions on the options flow menu"):

| #   | question                  | decision                                                                                                                                                                                                                                                                                                                    | sections              |
| --- | ------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------- |
| M1  | navigation of the options | Follow the reference integration: a main menu (`init`: `general`, `reminders`, `all_day`, `texts`, `save`); each secondary page, once valid, returns to the menu; only `save` writes the entry. `OptionsFlowWithReload` kept, no reconfigure flow, config step `user` unchanged. Closing the dialog before saving discards. | 9.3, 13.2, 18, 21, 22 |

Open questions (the spec takes the option marked "proposed"; each is cheap to change):

- **M-a — Summary on the menu.** Proposed: none (static description only). Alternative: `description_placeholders`
  on the menu with, for example, the compact reminder lists (`-15min, 0` / `1d, 0`) and the recipients. The words
  "ignored" / "notified" would need extra translation keys or per-language strings in code, since placeholder values
  are not translated. Do you want a summary, and which items?
- **M-b — Button label of a page.** Every page is shown with `last_step=False`, so the frontend probably labels
  its button "Next" / "Suivant" although it leads back to the menu [DEDUCED, not verified]. hassfest accepts a
  per-step `submit` translation (fact in 13.2); whether this frontend version uses it is not verified. Keep the
  default label, or try a `submit` label such as "OK" / "Valider" (to check on your Home Assistant)?
- **M-c — Order of edits for the cross rules (9.3).** Proposed: every page refuses a combination that breaks a
  cross rule, so turning missed notices on requires the `0` entries to be added first, and swapping which kind is
  ignored requires enabling the other kind first; the messages say so. Alternative: accept each page alone and
  check only at `save` (fewer refusals, but the error then appears later, on a page the user did not open).
  Acceptable as proposed?
- **M-d — After a page reopened by `save`.** Proposed: once fixed, it returns to the menu and the user chooses Save
  again (same rule as every page). Alternative: save at once after that page. Only reachable when the stored
  options were already invalid (9.3), so rare.

### 23.8 Start reminder checkbox (revision 14)

Owner request: "Le 0 dans le rappel n'est pas très clair, pourrait-on le remplacer par autre chose." Owner choice on
the decision card, then scope fixed by the main session:

- **Z1 — How the start reminder is entered.** A dedicated box outside the list on each page, "Rappel au début" /
  "Rappel le jour même", with its text; the list keeps the other reminders and refuses 0. Stored rules unchanged
  (the `0` rule stays in the stored list); missed notices require the box to be ticked for each notified kind; no
  remaining text explains `0` as the start. Sections 9, 9.3, 9.4, 13.3, 18, 21, 22.

Open questions (the spec takes the option marked "proposed"; each is cheap to change):

- **Z-a — Text of an unticked box.** Proposed: not stored; the next time the page is shown (later in the same flow,
  or after a save) the text is the language default again. Keeping a custom text while the box is off would need a
  stored key, which the decided scope excludes. Acceptable?
- **Z-b — Field names and labels.** Proposed: `start_reminder` / `start_text` ("Reminder at the start" / "Rappel au
  début") and `same_day_reminder` / `same_day_text` ("Reminder on the day" / "Rappel le jour même"). Labels are
  translation strings, so rewording them needs no code; the field names are internal.
- **Z-c — Layout.** Proposed: two plain fields before the list. Alternative: a collapsible `section` holding the box
  and its text; hassfest accepts `sections` (13.2 facts) but its rendering in your Home Assistant is not verified.
  To decide after seeing the pages.
- **Z-d — Unticked box sent as absent or `False`** [DEDUCED, frontend not read]. The spec treats both as unticked and
  re-shows the box unticked after an error, so either works; to confirm during the manual check.
- **Z-e — `CLAUDE.md` wording.** The fixed decision "The options flow must therefore require an entry at offset 0
  (and `0` days for all-day)" still holds for the stored rules; the form now expresses it as the ticked box. The
  owner decision section proposed for `CLAUDE.md` (returned to the main session, not written by the architect) says
  so.

### 23.9 Recipients and catch-up (revision 15)

Owner questions (relayed): "pourquoi pas une liste sur les notify ??" for the recipients and the fallback recipients,
and "Je pense que l'option : "Catch-up" est peu utilise, cela signifie que si on a raté 2 rappels pour un même
evenement durant une interruption on recevra deux messages quand HA reviendra avec l'option : "Every due reminder"
??". Owner answer, verbatim: "1 et 2 ... Je veux une liste de selection uniquement, on choisit un notify puis add pour
le suivant, etc, etc pas de champ libre. On reformule les descriptions en fonction de cela. / oui on conserve que le
lastest. / On nettoie le code en conséquence, on ne conserve pas de code mort." Recorded in `CLAUDE.md`, "Owner
decisions on recipients and catch-up".

| #   | question                   | decision                                                                                                                                                                                                                                                                                                                                                             | sections                          |
| --- | -------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------- |
| P1  | how recipients are entered | A selection list only (pick one, then add the next), no free typing, for `recipients` and `fallback_recipients` in the config step and the general page. Descriptions reworded for a pick list. Checks that served typed names removed (`invalid_service`, `unknown_service`, normalisation); `no_recipients` and `fallback_overlap` kept; stored names stay listed. | 4, 9, 13, 13.4, 18, 19, 21, 22    |
| K1  | catch-up option            | Removed: only "latest reminder only" is kept, with no option; the `all` mode and every branch on the mode are deleted.                                                                                                                                                                                                                                               | 1, 3, 4, 10, 10.6, 14, 18, 21, 22 |
| K0  | dead code                  | No dead code is kept: every symbol, key, translation and test that only served the removed behaviours goes.                                                                                                                                                                                                                                                          | 10.6, 13.4, 21, 22                |

Superseded by P1: D2 (23.3, closed) and the mechanism of H1 (its effect is kept, 13.4). Superseded by K1: the
"`latest_only` by default (`all` optional)" fixed decision (now "latest only, no option") and the `all` parts of Q4.

Open questions (the spec takes the option marked "proposed"; each is cheap to change):

- **P-a — No notify service when adding a notifier.** Proposed: abort `no_notify_services` before the form, with a
  message saying to set up a notify integration first. Alternative: show the form with an empty picker; the user can
  then only submit nothing and gets `no_recipients`, which does not say why. Acceptable as proposed?
- **P-b — The race on `unknown_service`.** Proposed: remove `unknown_service` entirely. It would only catch a service
  unregistered in the seconds between showing the form and submitting it, which then behaves like a service that
  disappears after saving (sends fail with "not found", retried until expiry, missed notice for the start step, the
  `send_problem` sensor). Keeping it means keeping `_general_errors`, a translated code and its tests for that race
  alone. Agree to remove?
- **P-c — Rendering in your Home Assistant** [DEDUCED for your frontend version; VERIFIED on the frontend `dev`
  branch]: chips plus an add button, the add list without the services already chosen, no typing. To check by
  opening "Add integration" and the general page, in French and English. If your version shows something else
  (for example checkboxes), tell us: the selector mode is the only knob.
- **P-d — Labels of the list.** Proposed: the raw service name (`mobile_app_pixel`), as `{missed_by}`, the entities
  and the bus events show it. Alternative: a friendlier label (for example the phone's device name) built from the
  device registry, for `mobile_app_*` only (13.4, "Left out"). Keep the raw names?
- **K-a — Stored `catch_up: "all"`.** Proposed: no code; an entry that stored `all` switches to latest-only at its
  next setup and the key is dropped at the next options save (O6). Nothing is released, so no user is affected.
- **K-b — `clear_queue`'s unused `config` parameter** (`noqa: ARG001`, predates this revision). Not part of the
  decision; proposed: remove it in the same clean-up spirit (one signature, one caller in the coordinator, its
  tests), as a separate commit. Or leave it? (Revision 16: the built coordinator calls `clear_queue(self._state,
dt_util.utcnow())`, so this was done [VERIFIED by reading `coordinator.py`].)

### 23.10 Test a reminder (revision 16)

Owner requests (verbatim, in order): "Est-ce qu'il est possible de mettre un bouton pour tester une notification et
envoyer un test." / "Il faut un bouton par rappel et pour un envoie le jour j ou a l'heure" / after being told that a
form cannot hold a button per item: "Créons une spécifique". Recorded in `CLAUDE.md`, "Owner decision on testing
reminders".

| #   | question                 | decision                                                                                                                                                                                                                                                                                                                                                                                                                                                                | sections                             |
| --- | ------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------ |
| T1  | how to test one reminder | A dedicated options page `test` ("Tester un rappel"), between `texts` and `save` in the menu: a dropdown of the reminders as set in the flow (saved or not), the missed notice, and "back"; the chosen one is rendered with a fictitious event and sent at once outside the queue (missed notice also to the fallbacks); nothing recorded; the result is a menu ("test another" / "back to the menu"). The `test_notification` action is unchanged; shared sender code. | 2, 3, 4, 6, 11, 13.5, 16, 18, 21, 22 |

Open questions (the spec takes the option marked "proposed"; each is cheap to change):

- **T-a — Which reminders are listed.** Proposed: only the kinds that are notified, and the missed notice only when
  missed notices are on (what cannot be sent is not offered). Alternative: list every stored reminder, an ignored
  kind marked as such (one more label word per kind). Acceptable as proposed?
- **T-b — Leaving the test page.** Proposed: a last dropdown choice "Back to the menu, send nothing", since a form
  cannot reach the menu without being submitted; after a send, the result menu has "Test another reminder" and "Back
  to the menu". Alternative: none simpler exists with the flow API read (13.5, facts). Acceptable?
- **T-c — Labels of the dropdown.** Proposed: the compact durations of the lists (`15min`, `4h05`, `1d`), with "before"
  / "after the start" and the kind ("Timed events: 15min before", "All-day events: 1d before"); the start reminders
  named as their boxes ("reminder at the start" / "reminder on the day"). In French the duration keeps `d`
  ("1d avant"), as the lists display it. Alternative: humanised words ("1 jour avant"), but two different durations
  could then show the same label (13.5). Keep the compact form?
- **T-d — Late texts.** `ongoing_text` and `past_text` (a reminder that arrives after the start or after the end) are
  not testable: the sample always makes the reminder due now, so its own text is sent. Add choices such as "Text of
  an event that already started" later if wanted?
- **T-e — Content of the fictitious event.** Proposed: title "Test event" / "Événement de test", no description, no
  location (those markers render empty), one hour long. Do you want a sample description and location, so that
  texts using `{event_description}` / `{event_location}` show something?
- **T-f — Language of the labels.** The dropdown labels and "Test event" follow the Home Assistant language, like the
  default texts; the rest of the page follows the user's profile language (frontend). Both are the same for a
  single-language household [DEDUCED]. Acceptable?
- **T-g — Waiting while sending.** The submit waits for the sends (at most 20 s, in parallel), with no progress
  screen. Add a progress step if the wait is noticeable on your phone services?

### 23.11 Hide events and replace words (revision 17)

Owner request (verbatim): "Mettons en place deux fonctionnalités : 1. La possibilité de masquer des évènements. Par
exemple : "poubelle" va ignorer tous les évènements dont le nom est "sortir les poubelles". On donne la possibilité de
masquer des mots (avec un add pour plusieurs mots) ou un pattern (séparé). 2. On donne la possibilité de remplacer des
mots. Par exemple : " - anniversaire" est remplacé par "". Mon événement "Bastien - anniversaire" deviens "Bastien"."
Recorded in `CLAUDE.md`, "Owner decisions on hiding events and replacing words".

| #   | question        | decision (main session, owner informed)                                                                                                                                                                                                                                                                                                                                      | sections                          |
| --- | --------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------- |
| W1  | hiding events   | Options page `hide` after `all_day`: a list of words (one input each, add button) and one optional Python regular expression. Words matched in the normalised title (case, accents, spaces ignored; substring); the pattern searched case-insensitively in the original title. A hidden event is absent from the read: no step, no notice, queued items and notices dropped. | 2, 3, 4, 6.1, 7, 10, 13.6, 18, 21 |
| W2  | replacing words | Options page `replace` after `hide`: an ordered list of `{search, replace}`, case-insensitive literal, applied to `{event_name}` only; spaces merged, empty result keeps the original. Event key, stored copies, entities, bus events and logs keep the original title.                                                                                                      | 4.3, 8, 13.6, 18, 21              |

Open questions (the spec takes the option marked "proposed"; each is cheap to change, in `titles.py` or the flow):

- **H-a — Word match inside longer words.** Proposed: substring of the normalised title, so `poubelle` hides "Sortir
  les poubelles" (the owner's example needs it: singular word, plural title), but `art` also hides "Départ".
  Alternative: whole words only (then `poubelle` would not hide "poubelles"). Keep substrings?
- **H-b — Logging hidden events.** Proposed: not logged at all (the user asked to hide them; the "log ignored
  events" options are about ignored kinds). Alternative: reuse those options, or a debug line. Keep silent?
- **H-c — Slow regular expressions.** Proposed guards: 200 characters at most, titles at most 500, compiled once per
  setup, a pattern matching an empty text refused, a warning in the README. Not guarded: nested quantifiers such as
  `(a+)+$`, which can block Home Assistant on a crafted title (Python's `re` has no timeout). Enough for a
  single-household option, or do you want a heuristic refusal of nested quantifiers?
- **H-d — Pattern on the original title.** Proposed: case-insensitive, accents as typed in the calendar (the
  regular expression is the precise tool; the words are the forgiving one). Alternative: search it in the normalised
  title (lower case, no accents), which would also change what `[A-Z]` or `É` mean in it. Keep the original?
- **H-e — Title only.** Proposed: hiding and replacing look at the title only, not the description or the location.
  Wanted elsewhere?
- **R-a — Where the replaced title appears.** Proposed: only in the messages (`{event_name}`, also in the title of a
  lone reminder). The entities (`pending` items, `last_success`, `last_error`), the bus events and the logs keep the
  calendar's title, so automations and debugging see the real event. Alternative: replace everywhere (one more call
  in `catchup` for `Transition.event_name`, and the stored copies would still hold the original). Keep messages only?
- **R-b — Spaces of the text to replace.** Proposed: kept as typed (`" - anniversaire"` with its leading space, as in
  your example; it also allows `" de "` to match a whole word). Not verified: whether your frontend trims an input.
  If it does, `"- anniversaire"` still gives "Bastien" because the result is trimmed.
- **R-c — Empty result.** Proposed: when every word of the title is replaced away, the original title is used, so a
  message never says `Event "" is starting.` Acceptable?
- **R-d — Test page.** Proposed: replacements apply to the test (same render path, no special case), hiding does not
  (the test always sends the chosen reminder). The test event title is fixed, so a replacement is visible there only
  if it matches "Test event" / "Événement de test". A field to type a sample title on the test page would show the
  replacements better; add it later if wanted?
- **R-e — Rendering, to check on your Home Assistant.** The word list (one input per word, add and trash buttons, the
  add label "Add Words to hide" or similar) [VERIFIED on the frontend `dev` branch, DEDUCED for your version], and
  the replacement list (rows showing the text and its replacement, an empty replacement accepted by the item form).

### 23.12 Recipients are notify entities (revision 18)

Owner question (relayed): "Pourquoi la liste est différente lorsque j'utilise une target dans les notifications d'une
automatisation ?" Answer given: the integration listed the legacy `notify.<service>` actions, an automation's
`notify.send_message` targets notify entities. Owner decision, verbatim: "Je veux uniquement le système le plus
récent." To be recorded in `CLAUDE.md` by the main session.

| #   | question            | decision (owner)                                                                                                                                                                                                                                                                                                              | sections                                |
| --- | ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------- |
| N1  | which notify system | Only notify entities: recipients and fallback recipients are notify entity ids picked with an entity selector (domain `notify`, multiple); every send is `notify.send_message` with the entity as target, after a check that it exists and is not unavailable. Legacy services are neither offered nor used; their code goes. | 8, 11.2, 13.4, 13.7, 16, 17, 18, 21, 22 |

Superseded by N1: Q17 ("no entity-based `notify.send_message` for now"), the offering part of P1 / 13.4 (pick list
of services, `EXCLUDED_NOTIFY_SERVICES`, `available_notify_services`, `no_notify_services`) and P-b, P-d (23.9).

Open points. N-a, N-b, N-d and N-e were answered by the owner (relayed by the main session); the code follows them.
N-c stays open.

- **N-a — Your current notifier still holds bare service names.** **Decided (owner):** no migration and no
  compatibility code at all; the owner deletes and re-creates his notifier. No README line for older entries either
  (nothing released, rule O6).
- **N-b — Title on entities without the title feature.** **Decided (owner):** accept Home Assistant's silent drop of
  the title; the title is not prepended to the message. The README says so under the known limitations.
- **N-c — Rendering of the picker, to check on your Home Assistant.** Still open. Expected: the same notify entities
  as the automation targets, shown by their friendly name, with a field to add the next one [DEDUCED]. The widget is
  the entity picker of forms, not the target chips of an action. Tell us if the list differs from your automation's.
- **N-d — Name in `{missed_by}`.** **Decided (owner):** the entity's friendly name, its entity id when it has none or
  no longer exists. The entities, bus events, test results and the `test_notification` response keep the entity id.
- **N-e — "unknown" versus "unavailable".** **Decided (owner):** only a missing entity or the `unavailable` state is
  a failure before sending; `unknown` is sent through.
