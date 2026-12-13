# CLAUDE.md — Calendar NeverMiss

Home Assistant custom integration, domain `calendar_nevermiss` (`custom_components/calendar_nevermiss/`), built from the `ha-dev-environment` Copier template. No bundled client package, no Lovelace card.

## What it does

A "notifier" is one config entry: one `calendar.*` entity, a list of recipients (HA `notify.*` services), reminder rules. It notifies the recipients of the calendar's events, with several reminders per event, a retry every minute, catch-up after an outage and a "could not be notified to you" notice when the start of an event was missed.

The full design is in `docs/plan.md` (French, written by the owner). It is the source of the requirements; the architect turns it into `docs/architecture.md`. Where the plan says `calendar_notifier` (services, bus events), the domain is `calendar_nevermiss`: `calendar_nevermiss.run_now`, `calendar_nevermiss_sent`, etc.

## Convention: verified versus deduced

Mark every claim about Home Assistant, a calendar provider or a library as **verified** (with the source: doc URL, source file, real output) or **deduced** (assumed, not checked). The plan's list of unverified hypotheses (section "Hypothèses non vérifiées") stays open until checked against real output of `calendar.get_events`. Do not code a hypothesis as a fact: isolate it behind one function so it is cheap to change.

## Data source

Any `calendar.*` entity, read with the `calendar.get_events` action (response data). Pitfalls known from the plan (unverified beyond the doc page): entity refresh is about every 15 minutes; CalDAV may return all-day events wrongly; fields `uid`, `recurrence_id`, end exclusivity for all-day events are not confirmed.

## Fixed decisions (owner-approved, override the template defaults)

- Any `calendar.*` entity, no provider dependency.
- Timed events: a list of `(offset in minutes, text)`; negative = before start, 0 = start, positive = after. All-day events: a list of `(days before, text)` sent at a chosen time `all_day_time`; multi-day events use the first day only, `d0` only once.
- Texts: simple `{marker}` substitution (no Jinja); one text per reminder plus three global texts `ongoing`, `past`, `missed`. Unknown marker refused at save time; a missing value renders as empty text.
- Expiry is measured from each step's send moment, set **in hours**: `expiry_hours` (default 0.5 = 30 min). The "missed" notice has its **own** lifetime `missed_expiry_hours` (default 24), distinct from `expiry_hours`. Reminder offsets stay in minutes. (These replace `expiry_minutes` / `missed_expiry_minutes` of the plan.)
- Catch-up: only the latest due reminder of an event is sent to a recipient (the former `latest_only`); there is no catch-up option and no `all` mode (owner decision on recipients and catch-up, below). Retry every minute until expiry. Tracking per recipient: one failure never re-sends to the others.
- Deleted or moved event: its pending steps are cancelled (only when the calendar read succeeded).
- Grouping option: one message per event, or one grouped message per recipient.
- Recipients are `notify.*` services chosen in a selection list (not `person` entities, no free typing; see "Owner decisions on recipients and catch-up"). `fallback_recipients` are kept, optional: they receive the "missed" notice immediately.
- **Missed notice rule (owner, replaces the plan's proposal 1):** a "missed" notice is created only when the **start** step (`o0`, or `d0` for all-day events) expires without delivery. Other missed reminders never produce a notice. The options flow must therefore require an entry at offset 0 (and `0` days for all-day) when notices are wanted; the architect specifies the exact validation and flags it as an open question if unclear.
- After an HA outage the backward read window extends to `meta.last_scan_at`, capped at 7 days (this is a read-window cap, not an expiry).
- Defaults: expiry 0.5 h, missed expiry 24 h, all-day time 08:00, reminders `-15` and `0`, all-day reminders `1` and `0`. Default texts follow the Home Assistant language (`fr` and `en` translations). Distributed through HACS.

## Owner decisions from the architecture review (answers to docs/architecture.md section 23)

- Q1: the event key is a fingerprint including the title (no `uid` from `calendar.get_events`, per the architect); a title edit during a due step may re-send it. Accepted. Use the official action only, no internal calendar API.
- Q2/Q3: keep the `missed_enabled` option (default on; then an entry at offset 0, and at 0 days for all-day events, is required). A notice is sent when the start step expires undelivered even if an earlier reminder was delivered.
- Q4/Q5: in `latest_only`, earlier due steps are held and become superseded only when a later step is delivered; a pending missed notice is dropped when a later step of the same event reaches that recipient (not for fallback recipients).
- Q7: add a `{missed_by}` marker (name of the service concerned) to the `missed` text. Q11: caps 4000 (message), 250 (title), 500 (event fields).
- Q8/Q9: reminders edited as multi-line text `offset | text`; one notifier per calendar entity (unique id = the entity).
- Q12/Q13: read the calendar every minute; events with status `CANCELLED` count as absent.
- Q14-Q17: `resend` replays only a step still due; `clear_queue` also clears missed notices; `test_notification` also reaches fallback recipients; a service cannot be both recipient and fallback; no entity-based `notify.send_message` for now.

## Pipeline and agents

Use the project agents in `.claude/agents/`, one role each:

1. `ha-architect` — design in `docs/` (never code).
2. `ha-developer` — production code in `custom_components/calendar_nevermiss/`; keeps `scripts/lint src` green.
3. `ha-test-writer` — tests, coverage gate `coverage_fail_under` (95).
4. `ha-reviewer` — read-only review before each commit batch.

Pure logic (`planner`, `catchup`, `models`, `const`) must import nothing from `homeassistant`, so it is tested without a HA instance. Dependency direction: `coordinator` calls the others, never the reverse.

## Git rules

- Branch: develop on the working branch, pull requests target `develop`; never open a pull request unless asked.
- Commits: author `Bastien Gautier <contact@bastiengautier.com>`, format `type: subject` (types `feat fix docs style refactor test chore ci`, lowercase subject of 15 to 100 characters, no scope, no trailing period), **no body, no footer, no co-author, no trailer**.
- One commit per function (one module, one feature or one test file at a time), never a big batch. Agents do not commit; the main session does.

## Owner decisions from the review of the pure modules

- F3: a step cancelled because its event vanished from a successful read is re-queued if the event comes back and the step is still due. `clear_queue` keeps its effect (what was cleared on purpose is not re-queued).
- F8: a "missed" notice is still created for an event that already ended (plan rule kept); `{status}` lets the text say so.
- F7: switching `missed_enabled` off drops the queued, unsent missed notices.

## Owner decisions from the coordinator review

- A stored data file written by a newer version: the entry refuses to start (`ConfigEntryError`, translated message) and offers a button to purge the stored data. Deduced mechanism, to be confirmed by the design: a Repairs issue with a fix flow (an entry in error has no entities).
- One small delayed write of the store per pass is accepted for now; optimise later if needed.

## Owner decisions on the purge repair

- R1: after a purge the history of sent reminders and `last_scan_at` are lost; accepted, the confirm text warns about it.
- R2: the purge deletes the stored file (no `.bak` copy).

## Owner decisions from the review of the Home Assistant side

- Options flow: the existence of a `notify.*` service is checked only for recipients newly added; recipients already stored are accepted even if their service is not registered right now.
- Read frequency stays every minute. Hypothesis to check on the owner's real Google or local calendar (deduced from HA source, not run): every `calendar.get_events` also forces an update of the calendar entity at its provider (`should_poll`), which may be costly for polling providers such as CalDAV.

## Owner decisions from the final alignment (docs/architecture.md section 23.3)

- D1: keep the `last_scan_at < start` guard in `planner.read_window`; accepted effect: after a short outage an expired positive-offset step of an already ended event may leave no ledger entry and no `_expired` event (missed notices unaffected).
- D2: superseded by the owner decisions on recipients and catch-up (recipients come from a selection list, names are kept as chosen, no normalisation and no `unknown_service`).
- D4: a persistent planner failure stays visible in the logs and in the diagnostics only (`last_read_ok`); add an entity only if the real trial shows the need.

## Owner decisions on the duration syntax of reminder lines (after PR #1)

- The left part of a `reminders` line (`<duration> | <text>`) accepts durations: `-15 min`, `15min`, `2h`, `2 h`, `4h35`, `4 h 35`, `6d`, `6 d`, and combinations `[d][h][min]` such as `1d2h`, `1 d 2 h 30`, `-1d12h`. Method: take the left part, remove every whitespace, lowercase, read an optional sign, then try the patterns in order (e.g. `[0-9]+min`), full match only. A bare number stays minutes (backward compatible); a bare trailing number counts as minutes only right after `h` (`4h35`); elsewhere minutes need `min`. No sign = after the start, `-` = before; the same bounds as before apply to the value in minutes, and duplicates are detected on the value in minutes (`15min` and `0h15` collide).
- All-day field (`all_day_reminders`): a bare number or `<n>d` (days); hours and minutes are refused (`invalid_line`).
- Display (what the form shows from stored values): compact, sign `-` only, largest exact units: `-15min`, `0`, `2h`, `4h35`, `6d`, `1d1h`, `1d30min`; all-day: `2d`, `0`. Stored data stays integers (minutes / days).
- Follow-up answers: minutes after `h` are displayed on two digits (`4h05`, `1h05`; `4h5` is still read). `j` (jour) is accepted as a synonym of `d` in timed and all-day fields (`6j`, `1j2h`); the display always uses `d`.

## Owner decision on the bounds of reminders

- Reminders are bounded to 7 days on both sides: timed offsets from -7 days to +7 days (`OFFSET_MIN` -10080, `OFFSET_MAX` 10080 minutes, was -40320), all-day reminders from 0 to 7 days before (`DAYS_MAX` 7, was 60). Out of bounds keeps `invalid_offset` / `invalid_days`. The 7-day look-back cap after an outage is unchanged.

## Owner decisions on the options flow (second round after PR #1)

- Expiry durations are typed as text, like the reminders: `expiry` and `missed_expiry` accept `15min`, `2h`, `1d`, `1h30`, `1j` (same parser as the reminders, `j` = `d`). A bare number is **refused** in these two fields (a unit is required). Negative or signed values are refused. Bounds: 6 minutes to 7 days (the former 0.1 h to 168 h). New error code `invalid_duration` for an unreadable text or a bare number; `invalid_expiry` stays for out of bounds.
- Storage (design choice, internal): integer minutes under `expiry_minutes` and `missed_expiry_minutes` (defaults 30 and 1440), displayed with the compact formatter (`30min`, `1d`). The former keys `expiry_hours` / `missed_expiry_hours` are dropped without migration (nothing released); an old stored value is ignored and the default applies.
- The reminders step is split in two pages: step `reminders` titled "Reminders - Timed events" (fields: `timed_mode` notify/ignore, `timed_ignored_log` boolean, `reminders`) and a new step `all_day` titled "Reminders - All-day events" (fields: `all_day_mode`, `all_day_ignored_log`, `all_day_time`, `all_day_reminders`). Order of the options flow: general, timed, all-day, texts (last step). `all_day_time` moves to the all-day page.
- Each page asks whether to ignore that kind of event (`notify` default, `ignore`). If ignored, the reminders field of that page is not required (stored only if it parses, as the all-day field already behaves) and the optional boolean "log ignored events" (default false) decides whether such an event is logged when detected.
- Logging of ignored events: level info, once per event (by event key) per Home Assistant run (in-memory set), with the event title, start and kind (timed / all-day); never the recipients.
- Both kinds ignored is refused (`nothing_to_notify`). The missed-notice requirement (an entry at 0) applies only to the kinds that are notified.
- General rule (owner): no migration of any kind until a first release exists, since nobody uses the integration yet. Renamed or removed options and stored keys are simply dropped; do not write compatibility code for old stored data (config entries, options, store content).
- Switching a kind to `ignore` also drops the queued, unsent missed notices of that kind (not only its pending steps), as switching `missed_enabled` off does.
- Ignored events are logged at the moment they would have been handled (they enter the normal read window); the read window is not widened for ignored kinds.
- Names in the code (owner-agnostic): the shared enum is `KindMode`; stored keys `timed_mode`, `all_day_mode`, `timed_ignored_log`, `all_day_ignored_log`, `expiry_minutes`, `missed_expiry_minutes`; form field names equal the stored keys.

## Owner decisions on the reminders UI (third round after PR #1)

- The multi-line text fields of the reminders are replaced by a list UI: an ObjectSelector (`multiple: true`, with `fields`, `label_field` and `description_field`) on each reminder page (timed and all-day), one object per reminder with a free-text duration field (same syntax as before: `-15min`, `2h`, `1d`, `4h35`, `1j`, validated at save with the existing parser) and the text field. Stored data stays the integer minutes / days and texts. The ObjectSelector exists in the installed HA code (helpers/selector.py); its rendering in the real frontend is not verified: if it renders badly in the owner's Home Assistant, fall back to a menu of pages (add / edit / delete).
- Validation, bounds, duplicates, `invalid_*` errors and the missed-start rule are unchanged; errors are attached to the reminders field.

## Owner decisions on the options flow menu

- Owner request: "Le flow ne convient pas ... Il faudrait suivre celui-ci : https://github.com/bastgau/ha-custom-universal-media-player avec un ecran principal et des ecran secondaire. chaque validation d'un ecran secondaire nous permet de revenir sur l'ecran [principal]".
- Decided scope (main session, owner informed): keep the options flow (`OptionsFlowWithReload`, the "Options" button), no reconfigure flow; the creation step `user` is unchanged. The options flow starts on a menu `init` (`async_show_menu`) with the options `general`, `reminders`, `all_day`, `texts`, `save` (menu option ids are step ids). Each secondary page validates its own fields, keeps its values in the flow and returns to the menu; only `save` writes the entry (same merge and `strip_defaults`). Closing the dialog before saving discards everything.
- Cross-page rules (`missed_enabled` needs a `0` entry on each notified kind; both kinds ignored is refused) are checked on every page against the values of the other pages, and once more at `save`, which reopens the offending page with its error instead of saving: an invalid combination is never saved. Spec: `docs/architecture.md` sections 9.3 and 13.2 (revision 13); open points in 23.7.

## Owner decision on the start reminder

- Owner request: "Le 0 dans le rappel n'est pas très clair, pourrait-on le remplacer par autre chose." Choice: a dedicated box outside the list on each reminder page, "Rappel au début" (timed, form fields `start_reminder` + `start_text`) and "Rappel le jour même" (all-day, `same_day_reminder` + `same_day_text`), placed before the list, with its text; the list keeps the other reminders and refuses a duration of 0 (`start_in_list` / `same_day_in_list`).
- Storage unchanged: the stored rules keep the 0 entry (steps `o0` / `d0`); planner, catch-up, `strip_defaults` and the missed-notice rule are unchanged. The requirement "an entry at offset 0 / 0 days when missed notices are on" is expressed in the form as "the box is ticked" for each notified kind; its errors are on the box.
- Pre-fill: box ticked with the stored text when a 0 rule exists, else unticked with the language default text; the text of an unticked box is not stored. No user-facing text (strings, translations, README) explains 0 as "at the start" any more. Spec: docs/architecture.md revision 14 (9.4, 13.3, 18, 21, 22, 23.8).

## Owner decisions on recipients and catch-up

- Owner answer (verbatim): "1 et 2 ... Je veux une liste de selection uniquement, on choisit un notify puis add pour le suivant, etc, etc pas de champ libre. On reformule les descriptions en fonction de cela. / oui on conserve que le lastest. / On nettoie le code en conséquence, on ne conserve pas de code mort."
- Recipients and fallback recipients (config step `user` and options page `general`) are chosen from a selection list only: pick one notify service, then add the next; no free typing (`custom_value` off, `mode` dropdown). This replaces "typed by name" in the fixed decisions above. The descriptions (strings, translations, README) describe a pick list.
- The checks that only served typed names are removed with their code, translations and tests: `invalid_service` (slug), `unknown_service` (existence check), the name normalisation (`normalize_service_name(s)`). This supersedes D2 and the existence-check mechanism of the Home Assistant side review; its effect is kept: names already stored stay in the list and selectable even when their service is not registered right now. `no_recipients` and `fallback_overlap` stay.
- Catch-up: only the latest due reminder of an event is sent (the former `latest_only`). The `catch_up` option, the `all` mode, the `CatchUp` enum and every branch on the mode are removed; a stored `catch_up` key is simply dropped (no migration).
- No dead code is kept. Spec: docs/architecture.md revision 15 (10.6, 13.4, 18, 21, 22, 23.9).

## Owner decision on testing reminders

- Owner requests (verbatim, in order): "Est-ce qu'il est possible de mettre un bouton pour tester une notification et envoyer un test." / "Il faut un bouton par rappel et pour un envoie le jour j ou a l'heure" / after being told that a Home Assistant form cannot hold a button per item: "Créons une spécifique".
- Decided (main session, owner informed): a dedicated options page `test` ("Tester un rappel" / "Test a reminder") in the menu, between `texts` and `save`. A dropdown lists the reminders as currently set in the flow (saved or not) of the notified kinds, the start reminders under their box names, the missed notice when missed notices are on, and "Back to the menu, send nothing". The chosen reminder is rendered with the real render path and a fictitious event ("Événement de test" / "Test event") placed so that it is due now, and sent at once through the sender to the recipients (the missed notice also to the fallback recipients). Nothing is stored, the queue and the ledger are untouched, no bus event. A result menu lists the result per service and offers "Test another reminder" / "Back to the menu". Works without the coordinator (entry not loaded).
- The `calendar_nevermiss.test_notification` action is unchanged for the user; it shares the send helper with the page. Spec: docs/architecture.md revision 16 (13.5, 18, 21, 22, 23.10); open points T-a to T-g.

## Owner decisions on hiding events and replacing words

- Owner request (verbatim): "Mettons en place deux fonctionnalités : 1. La possibilité de masquer des évènements. Par exemple : "poubelle" va ignorer tous les évènements dont le nom est "sortir les poubelles". On donne la possibilité de masquer des mots (avec un add pour plusieurs mots) ou un pattern (séparé). 2. On donne la possibilité de remplacer des mots. Par exemple : " - anniversaire" est remplacé par "". Mon événement "Bastien - anniversaire" deviens "Bastien"."
- Decided (main session, owner informed): options menu order `general`, `reminders`, `all_day`, `hide`, `replace`, `texts`, `test`, `save`.
- Hide (page `hide`, « Masquer des événements » / "Hide events"): `hidden_words`, a list of words with an add button (`TextSelector` with `multiple`), and `hidden_pattern`, one optional Python regular expression. A word matches when the normalised title (case-insensitive, accents removed, spaces collapsed) contains the normalised word, also inside a longer word; blank words are dropped and duplicates merged. The pattern is searched case-insensitively in the original title, refused at save when it does not compile (`invalid_pattern`), is longer than 200 characters (`text_too_long`) or matches an empty text (`pattern_matches_empty`). Timed and all-day events alike. A hidden event is treated as absent from the calendar read: no step, no missed notice; its queued steps and notices are dropped at the reload; un-hiding re-queues the steps still due (F3). Hidden events are not logged.
- Replace (page `replace`, « Remplacer des mots » / "Replace words"): `replacements`, an ObjectSelector list of `{search, replace}`; `search` required and kept as typed (leading and trailing spaces count), `replace` may be empty. Applied in order, case-insensitive literal text, to the title shown in messages only (`{event_name}`); then spaces are collapsed and the result stripped; an empty result keeps the original title. Hiding runs on the original title. The event key, the stored event copies, the entities, the bus events and the logs keep the original title. Title only (not description nor location). The test page uses the same render path (replacements apply, hiding does not).
- Spec: docs/architecture.md revision 17 (13.6, 18, 21, 22, 23.11); open points H-a to H-e and R-a to R-e.

## Owner decision on notify entities

- Owner answer (verbatim): "Je veux uniquement le système le plus récent." / "Ne t'embête pas pas la migration". Recipients and fallback recipients are notify **entities** (`notify.xxx`), picked with the standard entity selector (domain `notify`, multiple), the same list as the targets of `notify.send_message` in automations; every send goes through `notify.send_message` with `target: entity_id`. Legacy `notify.<service>` services are neither offered nor used. This revises Q17 and the pick list of services of "Owner decisions on recipients and catch-up".
- No migration: an existing notifier holding bare service names is deleted and created again by the owner. A missing or `unavailable` entity is a failed send (retried until expiry); the title is dropped by Home Assistant for an entity without the title feature (accepted); `{missed_by}` shows the friendly name, else the entity id. Spec: docs/architecture.md revision 18 (13.7, 23.12); N-c (picker list equals the automation targets on the owner's HA) stays open.
