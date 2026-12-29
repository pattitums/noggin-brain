# Built-in calendar, tasks, notes and tables

The plan for making Noggin whole on its own: its own calendar, tasks, notes and tables, with the
brain tying them together, and every outside service (Google Calendar, Todoist, Notion, Capacities,
Obsidian) as a connector you can turn on or off without losing the feature. Money, Tasks and the Calendar are
built in already; the rest is a plan. The items are in docs/design.md under "Built-ins" (B1 to B8), so you
can pick them one at a time.

## Where things stand

Each source is already its own plugin, and each can be turned off on its own: in `PLUGINS` for the
whole install, or with the plugin tickboxes on the Settings tab for a space other than the main one.
`python3 scripts/kms_plugins.py list` shows how they fit together. What you lose when you turn one off:

| Turn off | What still works | What you lose |
|---|---|---|
| Todoist (`todoist`) | Everything else, including every task feature: the Tasks plugin keeps its own list in Noggin (`TASKS_STORE`) | Your Todoist tasks in Noggin. Copy them in first with **Copy into Noggin** on the Tasks tab. |
| Notion (`notion`) | Everything else, including Money and Bill reminders: Money keeps its data in Noggin, and uses your Notion trackers only if you choose (`MONEY_STORE`) | Your Notion databases in Noggin. |
| Google Calendar (`google_calendar`) | Everything else, including the Calendar tab: the Calendar plugin keeps its own events in Noggin | Your Google events in Noggin. |
| Capacities (`capacities`) | Notes folders, the brief on the dashboard | The daily note in the Today view, the brief and month-end review written to Capacities. |
| Obsidian | Obsidian is not a plugin: it is a notes folder of the Notes plugin with `NOTES_OBSIDIAN_VAULTS` set. Remove the folder, or the vault name, to drop it. | Nothing else. |

So each switch works, and no feature but the Notion and Capacities tabs belongs to an outside
service: Money, Tasks and the Calendar have their own store. The plan below moves each feature into a built-in plugin that keeps its data
in Noggin, and turns the services into connectors that sync into it.

## The shape

```
                    brain (tools, memory, find, links, Today view)
                                     │
   ┌──────────────┬──────────────────┼──────────────────┬─────────────────┐
 calendar        tasks              notes              tables
 (events)     (to-dos, projects)  (Markdown files)   (typed rows)        ← built-ins: own data, own tab,
   │               │                 │                    │                own brain tools
 Google Cal     Todoist            Obsidian folders      Notion           ← connectors: sync in and out,
 iCal feeds     Google Tasks?      Capacities            (CSV import)       each can be off
```

- **Built-ins are plugins too.** `calendar`, `tasks`, `notes` and `tables` are plugins like any
  other, so the core still never names one, and a fork can still remove them. They keep their data
  in Noggin's database (or, for notes, in Markdown folders) and own the dashboard tab and the brain
  tools: `tasks_add`, `events_add`, `notes_create`, `tables_add_row`.
- **Connectors sync, they don't own.** A connector plugin `requires` the built-in it feeds
  (`todoist` requires `tasks`), never the other way round. It pulls items into the built-in's store
  and pushes changes back. Turn the connector off and the items stay, marked as no longer synced.
- **One sync contract in the core** (B1, built: `core/twoway.py`). The built-in says what it keeps,
  a connector says what it syncs, and the core runs it as a job every few minutes:

  ```python
  Plugin(id="tasks", homes=[SyncHome(kind="tasks", get=..., apply=..., ids=...)])
  Plugin(id="todoist", sync=[Sync(kind="tasks", pull=pull, push=push, every_minutes=5)])
  ```

  Each synced item is paired in `sync_links` (local id, external id, `remote_updated`,
  `local_updated`); changes made in Noggin wait in `sync_log` until each connector has sent them.
  Two-way rule: the newer side wins, the other version goes to a conflict list on the Memory tab,
  under the brain's changes, where you can put it back. Finishing or deleting upstream archives
  locally. The nightly copy that fills the `documents` table for search (R2) stays as it is: it is
  read-only, for sources Noggin doesn't keep items of. How to write either side: docs/plugins.md,
  "Two-way sync".
- **The brain prefers built-ins.** Filing rules ("a to-do goes to tasks_add") point at the built-in,
  and the built-in pushes to the connected service. The connector-specific tools (`todoist_add` and
  so on) stay for things only that service does, then fade out.
- **Spaces stay as they are.** Each space has its own built-in data and its own connectors.

## The plan

| # | What | Size | Unblocks |
|---|---|---|---|
| B0 | **Extra plugins** from other people: `extra-plugins/<id>/`, loaded and built in like built-in ones | Done | Third parties add their own sources and features |
| B1 | Sync contract in the core: `Sync(kind, pull, push)`, change log, conflict list. Done, with Todoist and Noggin's tasks as the first pair | Done | B2 to B6 |
| B2 | `tables` built-in, with Notion as an optional connector (Money already works without Notion) | L | Your own databases without Notion |
| B3 | `tasks` built-in, with Todoist as a connector (folds in the Todoist-on-Google-Calendar backlog item). Part 1 done: the Tasks plugin with its own list; tasks on the calendar still to come | L | Tasks without Todoist |
| B4 | `calendar` built-in, with Google Calendar and iCal feeds as connectors. Part 1 done: Noggin's own calendars; two-way Google sync still to come | L | The Calendar tab without Google |
| B5 | Notes as the home for writing, with Capacities as a connector | M | Daily note and brief without Capacities |
| B6 | The brain across the four: links, one search, "turn this note into a task", weekly review | M | P2, P4, R4 |
| B7 | Extra plugins: manifest, install from a URL, a Plugins page (done); community list next | M | Sharing plugins |
| B8 | Import/export: Todoist and Notion CSV, iCal export, Markdown export | S each | Leaving a service for good |

Suggested order: B2, the rest of B4, the rest of B3, B5, B6. B7 and B8 fit anywhere.

### B2. Tables (Notion parity)

The most common Notion uses, and what the built-in needs for each:

| Use | Needs | Priority |
|---|---|---|
| Trackers (expenses, salary, habits, reading list) | Tables with typed columns: text, number, select, multi-select, date, checkbox, URL, person-free relation; add/edit rows inline (the Notion tab already does this, D2) | Must |
| Views | Table, board (by status/select), calendar (by date), list; filter, sort and group per view, saved | Must |
| Sums and totals | Column totals, a simple formula column (`price * qty`, `if(paid, 0, amount)`), rollup over a relation | Should |
| Pages in rows | A row opens as a note (Markdown body) | Should |
| Templates | New-row and new-table templates (the money trackers become one) | Should |
| Relations | Link rows across tables (bill ↔ payments) | Could |
| Automations and forms | "When status is Done, set date"; a share-free add form | Later |

Steps: tables store (SQLite: tables, columns, rows as JSON with a typed schema), dashboard tab with
the four views, brain tools (`tables_list`, `tables_query`, `tables_add_row`, `tables_update_row`).
Money already keeps its own data in Noggin, with the Notion trackers as an option (`MONEY_STORE`,
and **Copy into Noggin** on the Money tab). Later, Money's tables could show up in the tables tab
too. The Notion connector syncs chosen databases both ways, so nothing changes for you until you
turn it off.

### B3. Tasks (Todoist parity, on the calendar)

This folds in the earlier backlog item "Todoist-level tasks built on Google Calendar". Before
building, map how you use Todoist today (projects, labels and filters actually in use) with the
Todoist plugin's API, so the first version covers your real use and nothing more.

| Use | Needs | Priority |
|---|---|---|
| Quick add | One line with dates in plain words ("every other Friday 9am", "next week"), `#project`, `@label`, `p1`; the brain parses it locally | Must |
| Today and Upcoming | Today (with overdue), next 7 days, Inbox; the Today view and brief read these | Must |
| Recurring tasks | Every day/weekday/week/month/nth weekday, "every 3 days after done" | Must |
| Projects and sections, priorities, labels | As in Todoist | Must |
| Reminders | A notification at a time or before the due time (core notifications, phone PWA push later) | Must |
| Subtasks, descriptions, comments | Nested tasks, a Markdown note per task | Should |
| Deadlines vs due dates | Due = when you plan to do it; deadline = when it must be done | Should |
| Filters | Saved queries (`today & @errands`, `p1 | overdue`) | Should |
| Tasks on the calendar | Timed tasks show in the Calendar tab and Today agenda; drag to schedule; optional time blocks pushed to Google Calendar as events (P4) | Should |
| Completed history, karma-style streaks | A done log; streaks optional | Could |
| Sharing and assigning | Out of scope: Noggin is for one person | No |

Connectors: Todoist (two-way, replaces today's direct calls), and optionally Google Tasks.

**Status (first part built).** The `tasks` plugin keeps its own list with quick add, plain-word dates,
repeats, projects, labels, priorities, deadlines, Today/Upcoming/Inbox, filters (`p1 | p2`,
`#Work & p1`, `deadline 7 days`) and reminders through core notifications. Todoist is a store you
pick with `TASKS_STORE` (auto keeps Todoist while it's set up), the same pattern as Money and Notion,
with **Copy into Noggin** to move over. Since then: comments, undo of a tick and a Done view, subtasks, saved filters and tasks on the
Calendar grid, and two-way sync with Todoist (B1): with `TASKS_STORE=local`, Todoist stays in step
both ways every five minutes (tasks, done, subtasks and comments; `TODOIST_TWO_WAY`).

### B4. Calendar (Google Calendar parity)

| Use | Needs | Priority |
|---|---|---|
| Day, week, month, agenda views; several calendars with colours | Exists today in the Google plugin's tab; moves to the built-in | Must |
| Create, edit, delete events; all-day; time zones | As today, stored locally | Must |
| Recurring events with exceptions | RRULE, EXDATE, "this and following" | Must |
| Reminders before events | Core notifications | Must |
| Subscribed calendars | The iCal feeds plugin becomes a read-only connector, so subscriptions stay visible with Google off | Must |
| Two-way Google sync | Google as a connector (sync tokens, per calendar), several accounts | Must |
| Invites, guests, video links | Read them from Google; sending invites stays in Google | Could |
| Tasks on the grid | From B3 | Should |
| Find a free slot, travel time | Brain tool over the merged calendar | Could |

**Status (first part built).** The `calendar` plugin keeps its own calendars and events, with
repeats (this one, this and later, or all), reminders, several calendars and one-line adding.
Google moved to its own plugin, `google_calendar`, with the same `GOOGLE_*` settings and sign-in; a
`PLUGINS` or `<SPACE>_PLUGINS` list that names only `calendar` still turns it on (`split_from`).
Google's events show beside Noggin's and are edited in Google. Next: two-way sync of chosen Google
calendars on the B1 contract. Events already keep iCal rules (RRULE) and when they last changed,
which that needs.

### B5. Notes (Capacities and Obsidian parity)

Notes are already built in: the Notes plugin reads and writes Markdown folders, with backlinks,
`[[` links and editing. Obsidian is simply a folder. What's left is the Capacities side:

| Use | Needs | Priority |
|---|---|---|
| Daily note | A daily note in a chosen notes folder (`Daily/2026-12-10.md`); Today view and brief use it when Capacities is off | Must |
| Search, backlinks, links | Exists (Notes, R1, `[[` picker) | Done |
| Object types (Person, Book, Meeting, Idea) | Note types from front matter (`type: person`) with a template per type and a list view per type, like Capacities' object types | Should |
| Tags and collections | Front-matter tags; a tag view | Should |
| Web links saved as notes | `notes_save_link` with title and summary | Should |
| Tasks inside notes | `- [ ]` lines found and shown with B3 tasks | Could |
| Graph view | Later, if wanted | Could |

Connector: Capacities two-way for the daily note and chosen object types (the API supports read
and create); a nightly copy already exists for search.

### B6. The brain across the four

Links between any two items (note ↔ task ↔ event ↔ row), one search over all four (R1 already
covers synced copies), "make this a task / event / row" actions, the weekly review (P2), meeting
prep (P3), time-blocking (P4) and the people view (R4), all on the built-ins, so they work the same
whatever is connected.

### B7. Extra plugins, next steps

B0 lets anyone drop a plugin into `extra-plugins/<id>/` (see docs/plugins.md, "Extra plugins").
Done: a `kms-plugin.json` manifest (id, name, version, the plugin contract `kms` it was written for,
author, homepage, license), `kms_plugins.py install <git URL>` that checks the manifest and runs the
tests, and a Plugins tab in the dashboard listing every plugin, extras with their version and source.
Next: a short list of community plugins in the README, once there are some.
