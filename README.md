# Calendar NeverMiss

[![Maintainer: bastgau](https://img.shields.io/badge/maintainer-bastgau-orange?logo=github&logoColor=%23959da5&labelColor=%232d333a)](https://github.com/bastgau)
[![Made with Python](https://img.shields.io/badge/Made_with-Python-blue?style=flat&logo=python&logoColor=%23959da5&labelColor=%232d333a)](https://www.python.org/)
[![Made for Home Assistant](https://img.shields.io/badge/Made_for-Homeassistant-blue?style=flat&logo=homeassistant&logoColor=%23959da5&labelColor=%232d333a)](https://www.home-assistant.io/)
[![GitHub Release](https://img.shields.io/github/v/release/bastgau/ha-calendar-nevermiss?logo=github&logoColor=%23959da5&labelColor=%232d333a&color=%230e80c0)](https://github.com/bastgau/ha-calendar-nevermiss/releases)
[![HACS validation](https://github.com/bastgau/ha-calendar-nevermiss/actions/workflows/validate-for-hacs.yml/badge.svg)](https://github.com/bastgau/ha-calendar-nevermiss/actions/workflows/validate-for-hacs.yml)
[![HASSFEST validation](https://github.com/bastgau/ha-calendar-nevermiss/actions/workflows/validate-with-hassfest.yml/badge.svg)](https://github.com/bastgau/ha-calendar-nevermiss/actions/workflows/validate-with-hassfest.yml)

Notify calendar events with reminders, retry and catch-up

## Installation

### Installation via HACS

1. Add this repository as a custom repository to HACS:

[![Add Repository](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=bastgau&repository=ha-calendar-nevermiss&category=Integration)

2. Use HACS to install the integration.
3. Restart Home Assistant.
4. Set up the integration using the UI:

[![Add Integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=calendar_nevermiss)

### Manual Installation

1. Download the integration files from the GitHub repository.
2. Place the `calendar_nevermiss` folder in the `custom_components` directory of Home Assistant.
3. Restart Home Assistant.
4. Set up the integration using the UI:

[![Add Integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=calendar_nevermiss)

## Configuration

### What it does

Calendar NeverMiss watches a Home Assistant calendar and sends reminders about its events to notify entities, through the `notify.send_message` action. An event can get several reminders, for example 15 minutes before and at the start. A reminder that fails is retried every minute until it expires. After Home Assistant or the calendar was unavailable, the reminders that became due in the meantime are caught up. When the start of an event could not be notified to someone, a "missed" notice tells them afterwards, and optional fallback recipients are told at once. One configured calendar is called a notifier, and each calendar entity can have one notifier. Any `calendar.*` entity works: the integration reads it with the `calendar.get_events` action and needs no account of its own.

### Add a notifier

Go to Settings > Devices & services > Add integration > Calendar NeverMiss. One form asks for:

- **Calendar**: the calendar entity to watch. Adding a calendar that already has a notifier is refused.
- **Recipients** (required): the notify entities that receive the reminders, picked from the entity list (for example `notify.mobile_app_pixel`, shown by its name): pick one, then add the next. It is the same list as the targets of the `notify.send_message` action in an automation; nothing can be typed. With no notify entity at all the notifier cannot be added: set one up first (for example the mobile app).
- **Fallback recipients** (optional): notify entities that are told at once when a recipient could not be notified of the start of an event, picked from the same list. An entity cannot be both a recipient and a fallback recipient.

Every other setting takes its default value (see [Default values](#default-values)), so the notifier works as soon as it is created. It is named after the calendar.

### Options

Open the notifier in Settings > Devices & services > Calendar NeverMiss and choose **Configure**. A menu opens with eight entries: General, Reminders - Timed events, Reminders - All-day events, Hide events, Replace words, Texts, Test a reminder and Save (in French: Général, Rappels - Événements horaires, Rappels - Événements de journée entière, Masquer des événements, Remplacer des mots, Textes, Tester un rappel, Enregistrer). Open any page, in any order: once its values are accepted you come back to the menu. Nothing is saved until you choose **Save**; closing the dialog before that discards the changes. After saving, the notifier reloads, and its queue of pending reminders is kept.

Some rules span two pages, so the order of the edits matters in two cases. To turn on missed notices, first tick the reminder at the start (timed events) and the reminder on the day (all-day events) on each reminder page that is notified, then turn the option on in General. To swap which kind of event is ignored, first set the other kind back to notify. If the saved options already break one of these rules, **Save** opens the page to fix, with the error shown.

#### 1. General

- **Recipients** and **Fallback recipients**: picked from the entity list as above. Entities already saved stay selected even when they are missing right now (for example while the mobile app integration is still loading).
- **Expiry**: how long a reminder is retried after its time. Write a number with a unit: `15min`, `2h`, `1h30`, `1d` (`1j` works too). A number without a unit is refused, and so is a sign (`-1h`, `+1h`): both are reported as a duration that cannot be read. From `6min` to `7d`; outside these limits the form says so.
- **Missed notices**: send a notice when the start of an event could not be notified (see [Missed notices](#missed-notices)). When it is on, each kind of event that is notified needs its **Reminder at the start** (timed events) or **Reminder on the day** (all-day events) ticked on its reminders page. Turning it off drops the notices that are queued and not yet sent.
- **Missed notice lifetime**: how long a missed notice is retried, counted from the moment it is created. Same format and limits as **Expiry** (`1d` by default). It is separate from the expiry of the reminders.
- **Group the messages**: off, each reminder is sent as its own message (and the missed notices of a recipient are gathered in one message). On, each recipient gets one message per minute that lists all its due reminders and notices.

#### 2. Reminders - Timed events

- **Timed events**: **Notify** (default) or **Ignore**. When they are ignored, no reminder is sent for events that have a start time, and the reminders below are not required (what you set there is kept only if it is valid as a whole). Switching them to **Ignore** also drops their queued reminders and their queued missed notices when the notifier reloads.
- **Log ignored events**: used only when timed events are ignored. When it is on, each ignored event is written once to the Home Assistant log (info level) with its kind, its title and its start, so you can check what is skipped. Recipients are never written. An event is logged when the notifier would have handled it, that is when it comes into the part of the calendar read every minute (around its start, or earlier if the reminders of all-day events make that read reach further ahead); the calendar is not read further ahead for ignored events. The list of logged events is kept in memory only, so after a restart or a change of options an ignored event is logged once more. Off by default.
- **Reminder at the start**: a box; when it is ticked, a reminder is sent when the event starts. It is required when **Missed notices** is on, since a missed notice comes from this reminder. Ticked by default.
- **Text of the reminder at the start**: its message, which may use the markers listed below. It is used only when the box is ticked; the text of an unticked box is not saved, and the form shows the default text again the next time.
- **Reminders**: the other reminders, as a list in the form, one item per reminder. Use the list's controls to add a reminder, edit one or delete one. Each reminder has two required fields:
  - **Duration**: when to send it, counted from the start of the event: with `-` before the start, without a sign after it. From `-7d` (7 days before) to `7d` (7 days after). A duration of zero is refused here: use the box above. See [Writing durations](#writing-durations) for the formats.
  - **Text**: the message, which may use the markers listed below.

For example, the box **Reminder at the start** ticked with the text `Event "{event_name}" is starting.`, and three reminders in the list:

| Duration | Text                                             |
| -------- | ------------------------------------------------ |
| `-1d`    | `Event "{event_name}" is tomorrow at this time.` |
| `-15min` | `Event "{event_name}" starts in {event_date}.`   |
| `30min`  | `"{event_name}" started half an hour ago.`       |

#### 3. Reminders - All-day events

- **All-day events**: **Notify** (default) or **Ignore**. When they are ignored, the reminders below are not required (what you set there is kept only if it is valid as a whole). Switching them to **Ignore** also drops their queued reminders and missed notices.
- **Log ignored events**: as on the previous page, for all-day events (logged with the date of their first day).
- **Time of the all-day reminders**: the local time at which all-day reminders are sent.
- **Reminder on the day**: a box; when it is ticked, a reminder is sent on the first day of the event, at the time above. It is required when **Missed notices** is on. Ticked by default. A multi-day event is reminded for its first day only, so this reminder is sent once.
- **Text of the reminder on the day**: its message, used only when the box is ticked (as on the previous page).
- **Reminders**: the reminders of the days before, as a list edited as on the previous page (add, edit, delete), one item per reminder with two required fields:
  - **Days before**: the number of days before the first day of the event, written `2`, `2d` or `2j`, from `1` (the day before) to `7` (a week before). Hours and minutes are refused here, and so is zero: use the box above.
  - **Text**: the message.

For example, the box **Reminder on the day** ticked with the text `Event "{event_name}" is today.`, and one reminder in the list:

| Days before | Text                                |
| ----------- | ----------------------------------- |
| `1d`        | `Event "{event_name}" is tomorrow.` |

Timed and all-day events cannot both be ignored: this page then shows an error on **All-day events** and refuses to go on. Set all-day events to **Notify**, or cancel and start again to notify timed events.

#### Writing durations

How the **Duration** of a reminder is written (the formats are the same as with the former one-line-per-reminder form):

- Units: `d` (days; `j` for "jour" is accepted too), `h` (hours) and `min` (minutes), in this order, each at most once, and combined freely: `15min`, `2h`, `6d`, `6j`, `1d2h`, `1j2h`, `1d30min`, `-1d12h`.
- In the **Duration** of a reminder, a number without a unit is minutes: `-15` is the same as `-15min`. In the **Expiry** and **Missed notice lifetime** fields a unit is required.
- After `h`, the minutes can be written without `min`: `4h35`, `4h5`, `1d2h30`. Anywhere else, minutes need `min`: write `1d30min`, not `1d30`.
- Spaces and upper case do not matter: `4 h 35`, `- 15 min`, `2H` and `6 J` are accepted.
- The sign applies to the whole duration: `-1d12h` is 36 hours before the start. No sign (or `+`) means after the start.
- Other units (`m`, `mn`, `s`) and decimals (`1.5h`) are refused.

| You type                    | Minutes | The form shows |
| --------------------------- | ------- | -------------- |
| `-15`, `-15 min`            | -15     | `-15min`       |
| `90`, `1h30`                | 90      | `1h30`         |
| `2h`, `2 h`, `120`          | 120     | `2h`           |
| `4h35`, `4 h 35`, `4h35min` | 275     | `4h35`         |
| `4h5`, `4h05`, `4h5min`     | 245     | `4h05`         |
| `6d`, `6 d`, `6j`           | 8640    | `6d`           |
| `25h`, `1d1h`, `1j1h`       | 1500    | `1d1h`         |
| `1d30min`                   | 1470    | `1d30min`      |
| `1d2h30`, `1 d 2 h 30`      | 1590    | `1d2h30`       |
| `-1d12h`                    | -2160   | `-1d12h`       |

The limits and the duplicate check apply to the total in minutes: `15min` and `0h15` are the same reminder and cannot both be in the list, nor can `6d` and `6j`. The next time you open the options, the list shows the reminders sorted (earliest first; for all-day events the most days before first), each duration written in the shortest form with the largest whole units, the minutes after hours on two digits, and always `d` for days (`-15min`, `2h`, `4h05`, `4h35`, `6d`, `1d1h`, `1d30min`; for all-day events `2d`). The saved value does not depend on how it was typed.

Other rules for the list: a reminder whose duration and text are both empty is ignored; a reminder with a text but no duration, or with a duration that cannot be read, is refused and the error quotes it as `duration | text`; a reminder with a valid duration but no text is refused with "The text must not be empty."; a duration of zero is refused (the reminder at the start, or on the day, has its own box); at least one reminder, the box or an item of the list, is needed for a kind of event that is notified; the text must not be empty and may use the markers listed below. When **Missed notices** is on, tick **Reminder at the start** for timed events when they are notified, and **Reminder on the day** for all-day events when they are notified. Errors of the list are shown on the list, errors of the box on the box and errors of its text on the text.

The text actually sent depends on where the event stands at the moment of sending:

- the event has ended: the **past** text of the Texts form;
- the event has started and the reminder was meant for before the start (a negative offset, or one day or more for an all-day event), because it arrived late: the **ongoing** text;
- otherwise: the text of the rule.

#### 4. Hide events

Events can be hidden by words of their title, by a regular expression, or both. A hidden event is treated as if it were not in the calendar, whether it is a timed or an all-day event: it gets no reminder and no missed notice, and its reminders and missed notices already waiting are dropped when you save. If you un-hide it later (remove the word and save), the reminders that are still due are sent again; a reminder already sent before it was hidden is not sent twice. Hidden events are not written in the log.

- **Words to hide**: one word or group of words per input; use the add button for the next one. Case, accents and repeated spaces do not matter, and a word matches anywhere in the title, also inside a longer word: `poubelle` hides "Sortir les poubelles" (and `art` would also hide "Départ"). Empty inputs are ignored and duplicates merged. At most 200 characters per word.
- **Regular expression** (optional): a Python regular expression searched in the title, whatever the case, accents as written in the calendar, for example `^(sortir|rentrer) les poubelles$` (use `^` and `$` to match the whole title). At most 200 characters. An expression that cannot be read is refused with Python's error message, and so is an expression that matches an empty text (such as `.*` or `a|`), which would hide every event. Keep it short and simple: it is checked against every event at every reading of the calendar, every minute, and an expression with nested repetitions such as `(a+)+$` can make Home Assistant slow on some titles.

#### 5. Replace words

A list of replacements changes the title of the events in the messages (the `{event_name}` marker, also in the title of a message). Each item has a **Text to replace** and a **Replace with**; they are applied in the order of the list, as literal text, whatever the case. Leave **Replace with** empty to remove the text: " - anniversaire" replaced by nothing turns "Bastien - anniversaire" into "Bastien". Spaces at the start and at the end of the text to replace count. After the replacements, repeated spaces are merged and the title is trimmed; if nothing is left, the original title is kept. At most 200 characters per text.

Only the messages change. Hiding, the entities, the events fired by the integration and the log use the original title of the calendar, and changing the replacements never sends a reminder again. The description and the location of the event are not changed.

#### 6. Texts

- **Title**: the title of every message. When a message carries a single reminder (grouping off), the title can use every marker. For a grouped message or a missed notice only `{calendar_name}` has a value; the other markers are empty.
- **Text of an event that already started** (ongoing) and **Text of an event that already ended** (past): used instead of the rule's text, as described above.
- **Text of the missed notice**: the text of the missed notices. It is the only text that may use `{missed_by}`.

A text left at its default value is not saved, so it keeps following the language of Home Assistant (English or French; other languages get English).

Markers, written in braces:

- `{event_name}`: the title of the event, after the replacements of Replace words.
- `{event_date}`: the time between now and the start, for example `15 min`, `1 h 30 min`, `2 days` or `1 day 3 h`; for an all-day event, the number of days, for example `1 day`.
- `{event_start}`: the start, `YYYY-MM-DD HH:MM` (`DD/MM/YYYY HH:MM` in French); the date only for an all-day event.
- `{event_end}`: the end, in the same format; for an all-day event, its last day.
- `{event_description}` and `{event_location}`: the description and the location of the event, empty when it has none.
- `{calendar_name}`: the name of the calendar entity.
- `{days_until}`: the number of days from today to the start date; negative once it has passed.
- `{minutes_until}`: the minutes until the start; `0` once the event has started.
- `{minutes_ago}`: the minutes since the start; `0` before it.
- `{status}`: `future`, `ongoing` or `past`, at the moment of sending.
- `{missed_by}`: in the missed text only, the names of the notify entities that could not be notified (their friendly name, or their entity id when they have none), separated by commas.

Write `{{` and `}}` for a literal brace. An unknown marker or an unbalanced brace is refused when you save; a marker that has no value is replaced by nothing. A text is limited to 1000 characters. When sending, the title, description and location of an event are cut to 500 characters, a message to 4000 and a title to 250 (ending with `…`).

#### 7. Test a reminder

Choose a reminder in the list and submit: its message is sent at once to the recipients, built with a fictitious event named "Test event" ("Événement de test" in French) placed so that the reminder is due now. The list holds the reminders of the kinds of event that are notified (for example "Timed events: 15min before", "All-day events: reminder on the day") and, when missed notices are on, the missed notice, which also goes to the fallback recipients. The values of the dialog are used even if they are not saved yet, so you can edit a text, test it, then save. Nothing is recorded: the queue and the history of sent reminders do not change, and no event is fired. The result lists each notify entity with `ok` or the error; `ok` means the entity accepted the message, not necessarily that it reached the device. Then choose "Test another reminder" or "Back to the menu"; to leave the page without sending, choose "Back to the menu, send nothing" in the list. Word replacements apply to the test, as to any message (visible only if one matches "Test event"); hiding does not, so the chosen reminder is always sent. The `calendar_nevermiss.test_notification` action still sends its generic test message.

#### Default values

| Setting                        | Default                                | Accepted values                           |
| ------------------------------ | -------------------------------------- | ----------------------------------------- |
| Expiry                         | `30min`                                | `6min` to `7d`, with a unit               |
| Missed notices                 | On                                     | On or off                                 |
| Missed notice lifetime         | `1d`                                   | `6min` to `7d`, with a unit               |
| Group the messages             | Off                                    | On or off                                 |
| Timed events                   | Notify                                 | Notify or ignore                          |
| Log ignored timed events       | Off                                    | On or off                                 |
| Reminders of timed events      | `-15min` and the reminder at the start | `-7d` to `7d` (-10080 to 10080 minutes)   |
| All-day events                 | Notify                                 | Notify or ignore (not both kinds ignored) |
| Log ignored all-day events     | Off                                    | On or off                                 |
| Time of the all-day reminders  | 08:00                                  | Any time of day                           |
| Reminders of all-day events    | `1d` and the reminder on the day       | `1d` to `7d` in the list                  |
| Title                          | `{calendar_name}`                      | Up to 1000 characters                     |
| Ongoing, past and missed texts | In the Home Assistant language         | Up to 1000 characters                     |
| Words to hide                  | None                                   | Up to 200 characters each                 |
| Regular expression             | None                                   | Up to 200 characters                      |
| Replacements                   | None                                   | Up to 200 characters per text             |

The default reminder texts are in the language of Home Assistant too, for example `Event "{event_name}" starts in {event_date}.` and `Event "{event_name}" is starting.`; the default missed text is `Event "{event_name}" could not be notified to {missed_by}.`

### Retry and catch-up

- The calendar is read every minute, once Home Assistant has finished starting. Each reminder of each event is tracked separately for each recipient: a failure for one recipient never sends the message again to the others.
- A reminder is due from its time until its expiry (its time plus **Expiry**). While it is due, a failed send is retried every minute. A send fails when the notify entity does not exist or is unavailable (checked before sending), raises an error, or does not answer within 20 seconds. A reminder that expires without being delivered is dropped (and, for the start reminder, gives a missed notice).
- When several reminders of the same event are due at once for a recipient (for example after an outage), only the latest one is sent. The earlier ones are held, and dropped once the later one is delivered; if the later one never gets through, the earlier ones expire normally.
- After an outage of Home Assistant or of the calendar, the first successful read looks back to the last successful read, at most 7 days. Reminders that are still due are sent (only the latest one per event, as above). Reminders that became due and expired during the outage are not sent, except that an expired start reminder gives a missed notice.
- A reminder whose expiry had already passed when the notifier first saw the event (an event added late, or a new notifier) is not sent.
- When an event is deleted, moved or cancelled (status `CANCELLED`), its pending reminders are cancelled, but only after a read of the calendar that succeeded: a calendar that cannot be read cancels nothing and the queue keeps being retried. If the event comes back while a reminder is still due, the reminder is queued again.
- The queue, the history of sent reminders and the time of the last read are saved on disk, so a restart neither loses nor repeats them. In the rare case of a restart right after a send, that message may be sent twice, never lost.

### Missed notices

- A missed notice is created only when the reminder at the start (**Reminder at the start**, or **Reminder on the day** for an all-day event) expires without being delivered to a recipient, including when it became due and expired while Home Assistant was down. Other reminders that expire never create a notice.
- It is created even if an earlier reminder of the event was delivered, and even if the event has already ended (`{status}` lets the text say so).
- The recipient who missed the start gets the notice, retried every minute during **Missed notice lifetime** from its creation (`1d` by default), for example when a phone was out of reach for a while. Each fallback recipient gets a notice at once; it names in `{missed_by}` every recipient who missed the start.
- A recipient's own notice is dropped when a later reminder of the same event (a positive offset) reaches that recipient, and waits while such a reminder is being sent. Notices to fallback recipients are never dropped.
- A recipient may therefore stay uninformed of an event for up to the expiry plus the notice lifetime after its start (`30min` plus `1d` by default); after that only the fallback recipients may know.

### Entities

Each notifier is a device named after the calendar, with four entities:

- **Pending reminders** (sensor): the number of reminders in the queue, missed notices not included. Attributes: `missed_count` (queued missed notices) and `items`, the first 20 queued reminders by time, each with `event_name`, `event_key`, `step_id`, `recipient`, `attempts`, `notify_at` and `expire_at`. `items` is not recorded in the history.
- **Last error** (diagnostic sensor): the message of the last failed send, cut to 255 characters, or unknown when nothing failed. Attributes: `at`, `recipient`, `step_id`, `event_key`, `event_name`.
- **Last reminder sent** (timestamp sensor): when the last reminder was delivered (missed notices are not counted). Attributes: `recipient`, `step_id`, `event_key`, `event_name`.
- **Send problem** (problem binary sensor): on while at least one queued reminder or notice has failed and is still being retried. Attribute: `failing_count`.

A `step_id` names a reminder: `o` and the offset in minutes for a timed event, however it was typed (`o-15`, `o30`; `2h` gives `o120`), `d` and the number of days for an all-day event (`d1`). `o0` is the reminder at the start and `d0` the reminder on the day. An `event_key` is a short code that identifies an event within the notifier.

### Actions

- `calendar_nevermiss.run_now`: reads the calendar and sends what is due now, without waiting for the next minute. Field `config_entry_id` (optional): the notifier; every loaded notifier when left empty. Nothing happens for a notifier that is already running a pass.
- `calendar_nevermiss.resend`: forgets that a reminder was handled, so that it is sent again if it is still due (before its expiry, with its event still in the calendar), then runs a pass. Fields: `config_entry_id` (required), `event_key` (required), `step_id` (required, for example `o-15` or `d0`), `recipient` (optional, the notify entity id, for example `notify.mobile_app_pixel`; every recipient when left empty). It fails with "Nothing to resend" when no record of that reminder exists.
- `calendar_nevermiss.clear_queue`: removes every pending reminder and every missed notice of a notifier. The reminders removed are not queued again by later reads (`resend` can still bring back one that is due). Field: `config_entry_id` (required).
- `calendar_nevermiss.test_notification`: sends a test message to every recipient and fallback recipient, outside the queue, and returns the result for each one. Field: `config_entry_id` (required). Response: `results`, mapping each notify entity id to `ok` or to the error.

```yaml
action: calendar_nevermiss.test_notification
data:
  config_entry_id: YOUR_ENTRY_ID
response_variable: test
```

An action given an unknown notifier, or one that is not loaded, fails with an error message.

### Events

The integration fires these events on the Home Assistant event bus; you can use them as triggers in automations. Every event carries `entry_id`, `calendar_entity_id`, `event_key`, `event_name`, `step_id`, `recipient` and `kind` (`step` for a reminder, `missed` for a missed notice, whose `step_id` is that of the start reminder).

- `calendar_nevermiss_sent`: a reminder or a missed notice was delivered. Extra key: `attempts` (number of attempts, this one included).
- `calendar_nevermiss_failed`: a send failed and will be retried. Extra keys: `attempts`, `error` (the reason) and `expire_at` (when retrying stops, ISO format).
- `calendar_nevermiss_expired`: a reminder or a missed notice expired without being delivered. Extra key for a reminder: `notice_created` (`true` when this expiry created missed notices).

A grouped message fires one event per reminder or notice it carries.

```yaml
triggers:
  - trigger: event
    event_type: calendar_nevermiss_expired
    event_data:
      kind: step
      notice_created: true
```

### Repair: stored data from a newer version

Each notifier saves its queue in the `.storage` folder of Home Assistant, under the key `calendar_nevermiss.<entry id>`. If that data was written by a newer version of Calendar NeverMiss (for example after going back to an older version), the notifier refuses to start rather than overwrite it. The integration card shows the error, and Settings > System > Repairs shows "_name_: stored data from a newer version". You can either install the newer version again, which keeps the data, or open the repair and submit it to delete the stored data; the notifier then restarts with an empty queue. The pending reminders, the missed notices, the history of sent reminders and the time of the last read are lost: reminders that are still due may be sent again, and there is no catch-up for the time before the purge. If the notifier has started in the meantime, the repair stops and keeps the data.

If the stored data cannot be read for another reason (a disk error), Home Assistant retries the setup later. Deleting a notifier deletes its stored data.

### Known limits

- **Notify entities that fail silently.** A missing or unavailable notify entity is reported as a failure and retried. The mobile app entity reports the failures of a cloud push (error status, timeout), so they are retried too (read in the Home Assistant source, not checked on a real device); failures of its local push channel, and of other integrations, may still go unreported. Retry cannot help there; add fallback recipients for the events that matter.
- **Titles.** A notify entity that does not support titles receives the message without its title, as with `notify.send_message` in an automation. The default texts name the event in the message itself.
- **Editing an event.** `calendar.get_events` gives no stable event id, so an event is recognised by its start, end and title. Changing the title or the time while a reminder is due makes it a new event: its pending reminders are cancelled, and a reminder that is still due is sent again under the new title.
- **Read every minute.** Every notifier reads its calendar every minute. Some calendar providers may be slow; a read is given up after 30 seconds and a read still running skips the next minute. Each read may also make the calendar integration refresh from its provider (deduced from the Home Assistant source, not observed), which may be costly for providers that poll, such as CalDAV. On the other hand, changes made in a remote calendar may take some time (about 15 minutes for some providers) to reach Home Assistant.
- **Hypotheses not yet checked on a real calendar.** The integration was not yet run against the real output of `calendar.get_events` from Google, CalDAV or a local calendar. Not checked yet: the format of all-day events (start without a time, end exclusive; some CalDAV servers are reported to return all-day events wrongly), that events which started before the read window are returned, how providers report cancelled events, the cost of a read for the provider, and which notify entities raise an error when a send fails.

## Development

The repository comes with a devcontainer: open it in VS Code and choose "Reopen in Container". Then:

```bash
scripts/lint     # ruff, pylint, pyright, docstring-linter, Prettier
scripts/test     # pytest with the coverage gate
scripts/develop  # Home Assistant on http://localhost:8123, configuration in ./config
```

The scripts are described in [scripts/README.md](scripts/README.md). The development environment is managed by [ha-dev-environment](https://github.com/bastgau/ha-dev-environment): `uvx --from copier copier update` brings in its changes.

## License

MIT, see [LICENSE](LICENSE).
