# API reference

Everything the dashboard does goes through this HTTP API, so anything you can click you can also script. Chat bots and Claude apps use the same routes.

## Quick start

1. **Find the address.** On the computer running Noggin the API is at `http://localhost:8000` (your `BACKEND_PORT`). From other devices, use the dashboard's address: it passes `/api` on to the backend.
2. **Send your password** as a bearer token on every `/api` route. It is the password you chose in the setup guide (`API_TOKEN`).
3. **Send and read JSON.**

```sh
# What's due today
curl -H "Authorization: Bearer $NOGGIN_PASSWORD" http://localhost:8000/api/tasks/today

# Add a task
curl -X POST http://localhost:8000/api/tasks/tasks \
  -H "Authorization: Bearer $NOGGIN_PASSWORD" -H "Content-Type: application/json" \
  -d '{"content": "Call the plumber", "due": "tomorrow 10am"}'

# Let the brain file something, as the capture box does
curl -X POST http://localhost:8000/api/capture \
  -H "Authorization: Bearer $NOGGIN_PASSWORD" -H "Content-Type: application/json" \
  -d '{"text": "lunch 12.50 food"}'
```

Good to know:

- **Try routes in the browser.** `http://localhost:8000/docs` on a running install lists every route with its fields and lets you call them; `/openapi.json` is the same as a file for generating clients.
- **Errors** come back as JSON with an `error` or `detail` message. `401` means the password is missing or wrong. `502` or `503` means a connected service (Notion, Google...) refused, is down, or isn't set up yet; the message says which.
- **Plugins.** Plugin routes live under `/api/<plugin id>/`, so a route is only there while its plugin is on. `GET /api/plugins` says which are.
- **Spaces.** Send `X-KMS-Space: <space>` (or `?space=`) to work in a space other than the main one.
- **For AI agents**, the MCP server is usually the better door: see [claude-apps.md](claude-apps.md).

The core routes come first, then one section per plugin.

## Basics

| Method | Path | What |
|---|---|---|
| GET | `/health` | Brain model and plugin status |
| POST | `/api/auth/ticket` | A one-time ticket (5 minutes) for a sign-in link the browser opens itself, such as `/auth/<plugin>/start?ticket=` |
| GET | `/api/plugins` | Plugins on in this space, their status and brain tools |
| GET | `/api/plugins/catalog?space=` | Every plugin there is, built in or extra, loaded or not: status in the space, dependencies, tools, jobs, manifest (version, author, source) and plugins that fail to load |
| PUT | `/api/plugins/switch` | Turn a plugin on or off in a space (`{space, id, on}`), with what it requires or what requires it. Main space: saves `PLUGINS`, applies after a restart. Needs `API_TOKEN` |
| GET | `/api/spaces` | The spaces (Personal, Work...) and which one the request is in (`X-KMS-Space` header or `?space=`) |

## Brain, memory and search

| Method | Path | What |
|---|---|---|
| POST | `/api/brain/chat` | Chat with the brain (it can use all of the below). Body: `message`, `conversation_id`, and `images` (up to 4 data: URLs or `{media_type, data}`, JPEG/PNG/WebP/GIF, 5 MB each); the answer's `images` are the refs they are kept under |
| POST | `/api/brain/chat/stream` | The same chat, streamed as server-sent events: reply text, tool calls, then `done` |
| GET | `/api/brain/chats` | Past chats, newest first (`q` searches them) |
| GET/PATCH/DELETE | `/api/brain/chats/{id}` | Open, rename or delete a past chat |
| GET | `/api/brain/chips` | Quick prefixes for the chat input ("todo", "note"…), most used first |
| GET | `/api/brain/models` | Every model in use: the ladder, the models each job tries and the last that answered, the embedding model, whether the local model is reachable, last fallback |
| GET | `/api/brain/route` | Which models a job tries, in order, before it runs (`task=chat` by default) |
| GET/POST/DELETE | `/api/brain/memories`, `/api/brain/memories/{id}` (DELETE) | View, add, forget memories (`q` searches by words and meaning); a forget can be undone under changes |
| PATCH | `/api/brain/memories/{id}` | Change a memory's `text` or `kind`; recorded as a change, so it can be undone |
| POST | `/api/brain/reply` | Reply to a memory or a log entry such as a capture (`kind` = `memory` or `activity`, `id`, `message`, optional `conversation_id`): the brain acts on it with its tools and answers like `/chat`. A capture's kept photos go with it |
| POST | `/api/brain/transcribe` | Speech to text through your own server (`VOICE_URL`): the body is the audio clip (`audio/webm`, `audio/mp4`...), `lang` the language; answers `{"text"}` |
| GET | `/api/brain/images/{day}/{name}` | A photo kept from a capture or sent in the brain chat (refs come in `/api/capture/recent` and in a chat's user messages as `images`); 404 once it is deleted after `BRAIN_KEEP_IMAGES_DAYS` |
| GET | `/api/brain/suggestions` | Memories the brain suggested after chats, waiting for you (`status=kept` or `skipped` for past ones) |
| POST | `/api/brain/suggestions/{id}/keep`, `/api/brain/suggestions/{id}/skip` | Save a suggestion as a memory (send `text` or `kind` to change it first) / skip it for good |
| GET/POST | `/api/brain/suggestions/status`, `/api/brain/suggestions/run` | Last suggestion run / read quiet chats now |
| GET | `/api/links?q=` | Notes, pages, objects and tasks a note can link to, from every plugin that offers links (the `[[` picker) |
| GET | `/api/brain/search` | Search memories, activity and documents by words and meaning (`q`, `kinds`, `source`) |
| GET/POST | `/api/brain/index`, `/api/brain/index/run` | Search by meaning: model, errors, how much is indexed / index the rest now |
| GET | `/api/brain/activity` | What was added through the app |
| GET | `/api/brain/changes` | Changes the brain made, newest first, and ones waiting for your OK (`ids=` for some, `status=pending`) |
| POST | `/api/brain/changes/confirm`, `/api/brain/changes/cancel` | Run or drop changes waiting for your OK (`{"ids": [...]}`) |
| POST | `/api/brain/changes/undo` | Undo changes the brain made (`{"ids": [...]}`); one that can't be undone comes back with `error` |

## Notifications, schedule and sync

| Method | Path | What |
|---|---|---|
| GET | `/api/notifications?unread=true` | Reminders, briefs and other notices |
| POST | `/api/notifications/{id}/read`, `/api/notifications/read-all` | Mark read |
| GET/POST | `/api/jobs`, `/api/jobs/{id}/run` | Scheduled jobs with last run / run one now |
| GET | `/api/sync` | Two-way sync: each connection (a service kept in step with a built-in, such as Todoist with tasks) with its state and last run, and the conflicts not yet looked at |
| POST | `/api/sync/conflicts/{id}/undo`, `/api/sync/conflicts/{id}/dismiss` | Put back the version that lost (or try a refused change again) / keep the one that won |

## Settings and setup

| Method | Path | What |
|---|---|---|
| GET/PUT | `/api/settings?space=` | Every core and plugin setting with its value and source (secrets only say if they're set) / save changes, `null` goes back to `.env`. Saving needs `API_TOKEN` |
| GET/POST | `/api/settings/copy?source=&target=` | Settings set in one space that another can take, and whether it has them (secrets only compared) / copy the chosen `keys` (needs `API_TOKEN`) |
| GET | `/api/settings/export?space=&secrets=` | A space's set settings as a file; `secrets=true` adds tokens and keys (needs `API_TOKEN`) |
| PUT | `/api/settings/plugins` | Turn plugins on or off in a space other than the main one (`<SPACE>_PLUGINS`) |
| GET | `/api/settings/search?q=&space=` | Settings that fit a question or a few words, best first (names, help, plugin, synonyms, and meaning) |
| GET | `/api/settings/choices?key=&space=` | Values to pick from for one setting, fetched now (Claude or Ollama models, Todoist projects, notes folders...) |
| POST | `/api/settings/restart` | Restart the backend so every setting is read again (needs `API_TOKEN`) |
| POST | `/api/setup/claim`, `/api/setup/dismiss` | First run only: trade the setup code from the backend's log for a password (`API_TOKEN`) / close the guide on an install that runs without a password |
| GET | `/api/setup` | The setup guide: which steps are done or skipped, every plugin (loaded or not) and how to connect it |
| PUT/POST | `/api/setup/step`, `/api/setup/finish` | Mark a guide step done or skipped / finish or reopen the guide |
| GET | `/api/setup/pick/{plugin}` | Items to tick in a plugin's guide, such as the Notion databases shared with your integration |
| POST | `/api/setup/test-brain` | Ask the brain's model for one word, to check the provider and key |

## Claude apps (MCP)

| Method | Path | What |
|---|---|---|
| POST | `/api/mcp` | MCP server for Claude apps (own token, `MCP_ENABLED`); see `docs/claude-apps.md` |
| GET | `/api/mcp/status` | Whether the MCP server is on, its tools and the last call (`ms`: how long it took) |

<!-- plugin: calendar -->
## Calendar (`calendar`)

| Method | Path | What |
|---|---|---|
| GET | `/api/calendar/calendars` | Noggin's calendars and the Google ones in use: name, colour, `source` (`noggin` or `google`) and which is the `default` |
| POST, PATCH, DELETE | `/api/calendar/calendars`, `/api/calendar/calendars/{id}` | Add, rename or recolour (`{name, color}`) or delete one of Noggin's calendars; a deleted one's events move to the first |
| GET/POST | `/api/calendar/events` | List events from every calendar as `{events, errors}` (`?start=&days=`) / add (fields, or one line as `quick`). `repeat` (plain words or an RRULE) and `remind` (minutes, -1 for none) work on Noggin's calendars |
| GET, PATCH, DELETE | `/api/calendar/events/{id}` | Read, edit or delete an event. For a repeating one kept in Noggin, `scope` is `this` (default), `following` or `all`; a Google one changes that occurrence only |
<!-- /plugin: calendar -->

<!-- plugin: google_calendar -->
## Google Calendar (`google_calendar`)

| Method | Path | What |
|---|---|---|
| GET | `/auth/google_calendar/start?ticket=` | Sign in to Google; the dashboard gets the one-time ticket from `POST /api/auth/ticket`. Google comes back to `/auth/calendar/callback`, which passes it on |
<!-- /plugin: google_calendar -->

<!-- plugin: feeds -->
## Calendar subscriptions (`feeds`)

| Method | Path | What |
|---|---|---|
| GET | `/api/feeds/events?days=7` | Events from subscribed iCal calendars, each with its calendar name and colour |
| GET/POST | `/api/feeds/feeds`, `/api/feeds/refresh` | Subscriptions with last fetch and errors / fetch again now |
<!-- /plugin: feeds -->

<!-- plugin: notion -->
## Notion (`notion`)

| Method | Path | What |
|---|---|---|
| GET | `/api/notion/databases` | Configured databases with their schemas |
| GET/POST | `/api/notion/databases/{label}/rows` | List recent rows / add a row from plain values |
| PATCH | `/api/notion/databases/{label}/rows/{id}` | Update some properties of a row (empty clears one) |
| DELETE | `/api/notion/databases/{label}/rows/{id}` | Move a row to Notion's trash (listed under Changes, with Undo) |
<!-- /plugin: notion -->

<!-- plugin: capacities -->
## Capacities (`capacities`)

| Method | Path | What |
|---|---|---|
| GET | `/api/capacities/search?q=` | Search objects |
| GET | `/api/capacities/objects/{id}` | Read an object as Markdown |
| GET | `/api/capacities/structures` | Object types in the space |
| GET/POST | `/api/capacities/daily-note` | Read today's (or `day`'s) daily note as Markdown / append to today's |
| POST | `/api/capacities/weblinks` | Save a link |
<!-- /plugin: capacities -->

<!-- plugin: tasks -->
## Tasks (`tasks`)

| Method | Path | What |
|---|---|---|
| GET | `/api/tasks/today`, `/api/tasks/inbox`, `/api/tasks/upcoming?days=` | Open tasks due today or overdue / in the Inbox / overdue and the next days |
| GET | `/api/tasks/lists` | The lists from `TASKS_LISTS` (Follow up, To buy) in order, each with its open tasks. Add to one with `project` set to its name |
| GET/POST | `/api/tasks/tasks?filter=` | Open tasks matching a filter (`#Work & p1`, `@errand`, `search: milk`, `7 days`) / add a task (`content`, `due`, `deadline`, `priority`, `project`, `labels`, or `inbox: true`; `#Project @label p1` in `content` work too) |
| GET/PATCH/DELETE | `/api/tasks/tasks/{id}` | One task / change / delete it |
| GET | `/api/tasks/done?days=` | Tasks ticked off lately, with `can_undo` |
| GET/POST | `/api/tasks/tasks/{id}/comments` | A task's comments / add one (`text`) |
| DELETE | `/api/tasks/comments/{id}` | Delete a comment |
| GET | `/api/tasks/tasks/{id}/subtasks` | A task's open subtasks (add one with `parent_id` on POST `/api/tasks/tasks`) |
| GET | `/api/tasks/range?start=&days=` | Open tasks due in a date range, for the calendar |
| GET/POST | `/api/tasks/filters` | Saved filters / save one (`name`, `query`; the same name replaces it) |
| DELETE | `/api/tasks/filters/{id}` | Delete a saved filter |
| POST | `/api/tasks/tasks/{id}/close`, `/api/tasks/tasks/{id}/reopen` | Complete (a repeating task moves on) / undo the latest tick |
| GET | `/api/tasks/projects`, `/api/tasks/store` | Project names / where tasks live (local or todoist) |
| POST | `/api/tasks/import-todoist` | Copy every open Todoist task into Noggin's list, skipping ones copied before |
<!-- /plugin: tasks -->

<!-- plugin: todoist -->
## Todoist (`todoist`)

| Method | Path | What |
|---|---|---|
| GET | `/api/todoist/today`, `/api/todoist/inbox`, `/api/todoist/tasks`, `/api/todoist/projects` | Todoist directly (the Tasks routes above use it while tasks are kept in Todoist) |
<!-- /plugin: todoist -->

<!-- plugin: telegram -->
## Telegram (`telegram`)

| Method | Path | What |
|---|---|---|
| GET | `/api/telegram/status` | Telegram bot name, whether your chat is set, and the id of a chat waiting to be allowed |
| POST | `/api/telegram/test` | Send a test message to your Telegram chat |
<!-- /plugin: telegram -->

<!-- plugin: mail -->
## Email payments (`mail`)

| Method | Path | What |
|---|---|---|
| POST | `/api/mail/check` | Look for new payment emails now and record them in Money |
| GET | `/api/mail/recent` | Payments recorded from email lately, and payment emails that couldn't be read |
| GET | `/api/mail/preview?days=30` | What your bank's recent emails would give, without recording anything |
| GET | `/api/mail/rules` | Payees always recorded (name, category) and categories by subject |
| PUT | `/api/mail/rules` | Replace the payee rules, the subject rules or both (`{payees, categories}`), saved like a Settings change |
<!-- /plugin: mail -->

<!-- plugin: notes -->
## Notes (`notes`)

| Method | Path | What |
|---|---|---|
| GET | `/api/notes/sources` | Notes folders (each with `kind`: `noggin` or `obsidian`), their subfolders, and `kinds`: where notes come from with counts, Capacities included when it's set up; `new_note_folder`, the subfolder new notes go in when none is given. `default: true` marks the folder new notes go to |
| GET | `/api/notes/search?q=&source=&tag=&kind=` | Full-text search across the notes folders, mixed with Capacities objects when no folder or tag is chosen; `kind` keeps `noggin`, `obsidian` or `capacities` |
| GET | `/api/notes/note?path=` | One note: frontmatter, body, tags, links, backlinks. `path=capacities:<id>` opens a Capacities object read-only |
| POST | `/api/notes/notes`, `/api/notes/note/append` | New note / add to the end of a note |
| PUT | `/api/notes/note` | Save a note edited in the dashboard (`path`, `text`, `version`); 409 if the file changed since |
| POST | `/api/notes/note/rename` | Give a note a new title (`path`, `title`, optional `version`): renames the file, its `title:` property and `[[links]]` to it in the same folder; 409 if the name is taken or the file changed |
| POST | `/api/notes/reindex` | Read the notes folders again |
| GET | `/api/notes/library?path=` | Folders inside the notes library, for picking notes folders |
| POST | `/api/notes/library/sources`, `/api/notes/library/folders` | Use a library folder as a notes folder / create a folder |
| PATCH, DELETE | `/api/notes/library/sources/{name}` | Rename, make read-only or mark as `obsidian`/`noggin` (`kind`) / stop using a notes folder (files stay) |
| POST | `/api/notes/library/noggin` | Start Noggin's own notes: a Noggin folder in the library, used as a notes folder |
<!-- /plugin: notes -->

<!-- plugin: writing -->
## Writing (`writing`)

| Method | Path | What |
|---|---|---|
| GET | `/api/writing/steps` | The writing steps and the section each one writes |
| GET | `/api/writing/context?topic=&limit=` | What you've already written on a topic (notes, Capacities, Notion, memories), with excerpts and links to cite |
| GET | `/api/writing/related?ref=&source=notes` | Items closest in meaning to one note, marked linked or not |
| POST | `/api/writing/run` | Run one writing step (`step`, `title`, `text`, `topic`) and get the Markdown for its section |
<!-- /plugin: writing -->

<!-- plugin: money -->
## Money (`money`)

| Method | Path | What |
|---|---|---|
| GET | `/api/money/summary?month=YYYY-MM` | Spent by category, money in (`income`), `left`, the month's `journal` and `accounts`, salary, bills paid/unpaid, utilities |
| GET/POST | `/api/money/expenses?month=` | Expenses for a month / log one (`item`, `amount`, optional `category`, `payment`, `date`, `notes`, `windfall`: the extra money that paid for it, such as a bonus or a loan; still counted as spending) |
| GET | `/api/money/bills?month=` | Bills and loans for a month, paid or not; `note` when Notion has no bill tracker for that year |
| POST | `/api/money/bills/{id}/paid` | Tick a bill or loan paid for a month |
| POST/DELETE | `/api/money/bills`, `/api/money/bills/{id}` | Start or stop tracking a bill or loan |
| PATCH | `/api/money/expenses/{id}` | Change an expense: send only the fields to change (`item`, `amount`, `category`, `payment`, `date`, `notes`, `windfall`). Answers with the row, `before` (the old values) and `notion` (`synced`, `not synced: …`, or null when there's no Notion row to keep in step) |
| DELETE | `/api/money/expenses/{id}` | Delete an expense (with money in Notion, the row goes to Notion's trash) |
| POST | `/api/money/salary` | Record salary received (the same as money in with category `Salary`) |
| GET | `/api/money/journal?month=` | Money in and money out in one list, newest first (`kind`: `in` or `out`), with totals `in`, `out`, `left` and `accounts` (in, out and net per account) |
| GET/POST | `/api/money/income?month=` | Money in for a month / log some (`source`, `amount`, optional `category`, `account`, `date`, `notes`, `gross`) |
| PATCH/DELETE | `/api/money/income/{id}` | Change money in (send only the fields to change; answers with `before`) / delete it |
| POST | `/api/money/utilities` | Record a utility bill (`type`, optional `start`, `end`, `due`: the amount, `used`, `rate`) |
| GET | `/api/money/store` | Where Money keeps its data: `local` or `notion` |
| POST | `/api/money/import-notion` | Copy the Notion money trackers into Noggin (run again, it adds new rows; while money is kept in Notion it also updates the ones copied before) |
| GET | `/api/money/options` | Categories, payment methods and windfall sources for expenses |
| GET | `/api/money/compare?month=` | Spending by category vs the month before, plus salary |
| GET | `/api/money/utilities` | Utility readings and amounts over time, per bill type |
| GET/POST | `/api/money/review?month=` | Month-end review: read the stored one / write it now |
<!-- /plugin: money -->

<!-- plugin: reminders -->
## Bill reminders (`reminders`)

| Method | Path | What |
|---|---|---|
| GET/POST | `/api/reminders/upcoming`, `/api/reminders/check` | Bills that aren't ticked, due around the next 15th/30th or late from the last ones (`days_left` below 0) / check now |
<!-- /plugin: reminders -->

<!-- plugin: brief -->
## Morning brief (`brief`)

| Method | Path | What |
|---|---|---|
| GET | `/api/brief/view?day=&fresh=` | The Today view: agenda, tasks, bills due and the daily note, with the brief. Reused for `BRIEF_VIEW_CACHE_SECONDS` unless `fresh=true` |
| GET | `/api/brief/today`, `/api/brief/{day}` | Today's (or that day's) morning brief |
| POST | `/api/brief/generate` | Write today's brief now |
<!-- /plugin: brief -->

<!-- plugin: capture -->
## Capture (`capture`)

| Method | Path | What |
|---|---|---|
| POST | `/api/capture` | Smart capture: `{text, images: [data URLs], source}`; the brain files it and says where |
| GET | `/api/capture/recent` | Recent captures, each with `images`: refs of its photos still kept |
<!-- /plugin: capture -->

<!-- plugin: backup -->
## Backups (`backup`)

| Method | Path | What |
|---|---|---|
| GET/POST | `/api/backup/`, `/api/backup/run` | Database backups, newest first / take one now |
| GET | `/api/backup/download/{name}` | Download one backup (`kms-YYYY-MM-DD-HHMM.db.gz`) |
<!-- /plugin: backup -->

<!-- plugin: routines -->
## Routines (`routines`)

| Method | Path | What |
|---|---|---|
| GET/POST | `/api/routines` | Routines in this space, with the schedule in words, next runs and last result / add one |
| PUT, DELETE | `/api/routines/{id}` | Change, pause (`enabled: false`) or delete a routine |
| POST | `/api/routines/{id}/run` | Run it now and return the result |
| GET | `/api/routines/{id}/runs` | Past runs with their results |
| GET | `/api/routines/tools`, `/api/routines/placeholders` | Tools a step can call / dates a step or prompt can use, with today's values |
<!-- /plugin: routines -->

<!-- plugin: skills -->
## Skills (`skills`)

| Method | Path | What |
|---|---|---|
| GET/POST | `/api/skills?status=` | Skills in this space (`active`, `suggested` or `skipped`) / add one (`{name, when, steps}`) |
| PUT, DELETE | `/api/skills/{id}` | Change or delete a skill |
| POST | `/api/skills/{id}/keep`, `/api/skills/{id}/skip` | Keep a suggested skill (send fields to edit it first) / skip it |
| GET/POST | `/api/skills/suggest/status`, `/api/skills/suggest/run` | Whether suggestions are on and the last run / read quiet chats for skills now |
| GET/POST | `/api/skills/lookback/status`, `/api/skills/lookback/run?days=` | Whether Noggin looks back for habits, how often, and the last look / look back now |
<!-- /plugin: skills -->
