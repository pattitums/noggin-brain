# Setup: every app and setting, step by step

New to Docker or the terminal? Start with [getting-started.md](getting-started.md); this page is the full reference it points to.

Everything goes in `.env` at the repo root (copy `.env.example`). `.env` is gitignored, so real keys never reach GitHub. After changing `.env`, restart with `docker compose up -d` (it picks up the new values).

Each step below unlocks something you can try straight away. You can stop after any step.

| Step | Key in `.env` | Unlocks |
|---|---|---|
| 1 | `ANTHROPIC_API_KEY` | Brain chat, the capture box, written briefs and reviews |
| 2 | `NOTION_TOKEN` + share your pages | The Notion tab; Money in your Notion trackers if you want it there (Money works without Notion) |
| 3 | `CAPACITIES_TOKEN` | Notes and links from capture, brief and review in your daily note |
| 4 | Nothing (optional `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`) | The Calendar tab, events from capture and in the brief; your Google calendars beside them if you use Google |
| 5 | `API_TOKEN` | Safe access from your phone |
| 6 | `NOTES_LIBRARY_PATH` (optional) | Your Markdown / Obsidian folders |
| 7 | Nothing (optional `TODOIST_TOKEN`) | The Tasks tab, tasks in the Today view and brief, "remind me to…" captures; in Todoist if you use it |
| 8 | Nothing (optional `BACKUP_PATH`) | Daily backups of the database |
| 9 | Nothing | Routines: the brain does things on your schedule, such as a weekly spending summary |
| 9b | Nothing | Skills: the brain does a procedure you worked out together the same way each time |
| 10 | `SPACES` (optional) | A Work space (or more), with its own apps, memories and chats |
| 11 | `TELEGRAM_BOT_TOKEN` (optional) | Ask the brain and capture from Telegram |
| – | `MAIL_USER`, `MAIL_PASSWORD` (optional) | Your bank's payment emails recorded in Money |

## 0. Start it

```sh
cp .env.example .env
docker compose up -d --build
docker compose logs backend | grep "setup code"
open http://localhost:8080
```

**The setup guide.** On a new install the dashboard opens a setup guide that walks you through the rest of this page a step at a time, so you can do most of it without editing `.env`. Its first step sets your password (`API_TOKEN`): because anyone who can open the dashboard could otherwise do it, it asks for the one-time setup code the backend prints when it starts without a password (the `grep` above shows it). The code works once; after five wrong tries a new one is printed. Then come your name and time zone, the brain's provider and key (with a test), which plugins to keep (the backend restarts to load them), a step per plugin with how to connect it (the exact Google redirect URI to paste, a **Find databases** list for Notion), and optional spaces and remote access. Every step after the password can be skipped and opened again later from **Settings > Open the setup guide**. Until a password is set, nothing but the guide works; to run without one on a computer nobody else can reach, set `ALLOW_NO_PASSWORD=true` in `.env`. The password it sets is kept in the data volume (`settings.json`); if you set `API_TOKEN` in `.env` instead, the guide skips that step and doesn't open by itself.

**Forgot the password?** If the setup guide set it, run `docker compose exec backend python -m app.core.setup reset`, then `docker compose restart backend`, and type the new setup code from `docker compose logs backend`. If it's in `.env`, change it there.

The status line at the bottom of the sidebar says "All connected" or how many plugins need setup; click it to see what each one still needs. On a phone the same list is under **More**.

**Something not working?** **Send feedback** under the status list opens a bug report, an idea or a question on GitHub with your Noggin version and plugins filled in; you read it and press submit there. `FEEDBACK_URL` sets which repository it goes to (a fork can use its own); empty hides it. See [feedback.md](feedback.md).

**Updating.** `scripts/update.sh` moves Noggin to the newest monthly release and rebuilds it; `scripts/update.sh main` follows every change instead. To run on the newest release from the start, run `scripts/update.sh` once instead of the `docker compose up` above. Ready-built images, pinning a release and going back are in [releases.md](releases.md).

**Port 8080 or 8000 already taken?** Set `DASHBOARD_PORT=8090` (or `BACKEND_PORT`) in `.env`, and change `PUBLIC_BASE_URL`, `DASHBOARD_URL` and the Google redirect URI to the new port. Then open http://localhost:8090.

### Change settings in the dashboard

Once it runs, most settings can be changed in the **Settings** tab instead of `.env`: the core ones (owner, currency, brain models, search by meaning, MCP) and every plugin's, grouped by plugin. What you save there wins over `.env`, is kept in the backend's data volume (`settings.json`) and works at once; settings marked **Restart** (scheduled times, `PLUGINS`, `SCHEDULER`, `MCP_ENABLED`) need the **Restart backend** button that appears after you save them. **Use .env** on a setting drops the saved value. Tokens and keys can be replaced or cleared there but are never shown.

The **?** beside a setting says how to fill it in, its default and the line to put in `.env`. The search box finds a setting by what it's for ("calendar sign in", "how often"), and settings with a set of values, such as the time zone, open a list you can narrow by typing.

With more than one space, **Copy from another space** brings settings over one by one: you tick each setting this space should share (Google's client id and secret, say) and leave the rest. Tokens are copied on the server and never shown. In a space other than the main one, **Plugins in Work** (or your space's name) has a tickbox per plugin, so you can leave out the ones you don't use there; it saves `WORK_PLUGINS` for you.

To move settings to another install, such as a server, use **Export to a file** and then **Import a file** there, ticking what to bring in. The file has no tokens or keys unless you tick **Include tokens and keys**; then keep it private and delete it once imported.

Changing settings needs `API_TOKEN` (set by the setup guide or in `.env`): without it the tab is read-only, because anyone who can open the dashboard could otherwise change where the brain sends your data. A few things stay in `.env` because Docker Compose, not the backend, reads them: `API_TOKEN`, the ports and `BIND_ADDRESS`, `BACKUP_PATH`, `COMPOSE_PROFILES` and the notes folder mounts. Change those in `.env` and run `docker compose up -d`.

**The backend's user.** The backend runs as user and group `PUID`:`PGID` (1000:1000), not root. If you edit notes in Noggin, set both in `.env` to the owner of your notes folder (`id -u` and `id -g` on the computer running Noggin) and run `docker compose up -d`. When that user can't write to your notes, the backend keeps running as root and its log says so (`docker compose logs backend | grep Noggin:`).

## 1. Claude (the brain)

1. Go to https://console.anthropic.com > API keys > Create key.
2. Put it in `.env`: `ANTHROPIC_API_KEY=sk-ant-...`
3. The default model is `claude-opus-5-6`. For a cheaper run set `LLM_MODEL=claude-sonnet-5-6`.

To use a local model instead: `LLM_PROVIDER=openai_compat`, `OPENAI_COMPAT_BASE_URL=http://host.docker.internal:11434/v1`, `LLM_MODEL=<model>`. For photo capture pick a vision model (for example `llama3.2-vision`).

### Optional: easy jobs on a cheaper model

The brain can hand easy jobs to a smaller, cheaper model and keep your main model (the frontier tier, Claude Opus by default) for the rest. In the settings this is the "local" tier, though the model can also be in the cloud.

| Job | Default tier |
|---|---|
| Brain chat | frontier |
| Filing a capture (text only) | local |
| Filing a capture with a photo | frontier, unless the local model reads images (Claude does) |
| Writing the morning brief and the monthly money review | local |

If the local model can't be reached, isn't set up, or gets a tool call wrong, the job goes to the frontier model instead, which is told what was already done so nothing is filed twice.

Pick one option and add its lines to `.env`, then restart with `docker compose up -d`.

**A. Claude Haiku (simplest).** Uses the `ANTHROPIC_API_KEY` you already have; nothing to install. Haiku costs a small fraction of Opus per token and reads photos.

```
LLM_LOCAL_PROVIDER=anthropic
LLM_LOCAL_MODEL=claude-haiku-5-5
LLM_LOCAL_EFFORT=low
```

**B. Ollama on your own computer (free, private).**

1. Install Ollama on the computer that runs Docker (on a Mac, from https://ollama.com/download, not in Docker).
2. Pull a model that handles tools well. With 16 GB of memory, `qwen3:8b` fits next to Docker: `ollama pull qwen3:8b`.
3. Add to `.env`:

   ```
   LLM_LOCAL_PROVIDER=ollama
   LLM_LOCAL_MODEL=qwen3:8b
   LLM_LOCAL_THINK=false
   ```

   `LLM_LOCAL_URL` defaults to `http://host.docker.internal:11434`, which reaches Ollama on the same computer from inside Docker Desktop or OrbStack. On Linux, add `extra_hosts: ["host.docker.internal:host-gateway"]` to the backend in `docker-compose.override.yml`, and start Ollama with `OLLAMA_HOST=0.0.0.0`. The model is asked for a 16k-token context (`LLM_LOCAL_CONTEXT`); Ollama's own default is too short for the brain's tools.

**C. Another cloud host with an OpenAI-style API** (Groq, DeepInfra, OpenRouter...). Create a key there, pick a model that supports tool calls, and set its `/v1` URL:

```
LLM_LOCAL_PROVIDER=openai_compat
LLM_LOCAL_URL=https://api.groq.com/openai/v1
LLM_LOCAL_API_KEY=<your key>
LLM_LOCAL_MODEL=<model name>
```

Set `LLM_LOCAL_VISION=true` if that model reads images.

**Check it:** open http://localhost:8080/api/brain/models. It shows which model each tier uses; for Ollama, `local.reachable` and `local.installed` should both be `true`. After a capture, `last_fallback` stays `null` if the local model did the job; otherwise it says why the frontier took over. The activity log also records which model filed each capture.

To move a job, set `LLM_ROUTES`, for example `LLM_ROUTES=capture=frontier` to keep captures on the frontier, or `chat=local` to chat with the local model.

#### Small first, then bigger models

The models form a ladder: the local model, any middle models, then the frontier model. A job starts where its tier says and climbs one step at a time when it needs help. To have Haiku try first, Sonnet next and Opus last, also for chat:

```
LLM_LOCAL_PROVIDER=anthropic
LLM_LOCAL_MODEL=claude-haiku-5-5
LLM_MIDDLE_MODELS=claude-sonnet-5-6
LLM_MODEL=claude-opus-5-6
LLM_ROUTES=chat=local
```

A model hands the job to the next one when it can't be reached or times out, a tool call fails, it runs out of steps or gives an empty reply, or it calls the `escalate` tool because it isn't sure (every model below the frontier gets that tool; `LLM_ESCALATE_TOOL=false` takes it away). The next model is told which tool calls already succeeded, and if it makes the same call with the same input it gets the saved result instead of a second run, so nothing is added twice. The frontier model has no one to ask, so it always answers.

`LLM_MIDDLE_MODELS` takes several models, smallest first, separated by commas. Claude models need no prefix; `openai_compat:<model>` uses `OPENAI_COMPAT_BASE_URL`, and `ollama:<model>` uses `LLM_LOCAL_URL`. `LLM_MIDDLE_EFFORT` (default `medium`) sets the effort for Claude middle models. `LLM_ROUTES=chat=middle` starts chat at the first middle model.

**See which model answers:** under the brain's message box, the dashboard says which model tries first and who it asks next, before you send. Under each reply it says which model answered and, if one handed over, why. `GET /api/brain/route?task=chat` gives the same list for any job. The status panel (the line at the bottom of the sidebar, or More on a phone) lists every model in use: the ladder, the model each job tries first and the one that answered it last, and the embedding model.

**Try it:** type "remember that my electricity account number ends in 4471" in the capture box at the top. It should reply that it saved a memory, and the Memory tab shows it.

### Asking first, and undo

Nothing to set up. When the brain wants to delete something (a task, a Notion row, an event), it doesn't do it at once: the reply says what is waiting and shows **Confirm** and **Cancel**. You can also answer "yes" in your next message. The same goes for every change after the first 5 in one reply, so a request like "clean up my tasks" can't change dozens of things in one go. A change you don't confirm within a day expires.

Every change the brain makes is listed under its reply and in the Memory tab under **Changes by the brain**, with **Undo** where there's a way back: Todoist, Notion, Google Calendar, notes, Money and memories. A deleted Todoist task or calendar event comes back as a new one, and a note that changed again since isn't touched. Capacities has no way to delete through its API, so those changes say "can't be undone here". You can also ask the brain: "undo that". Changes made from Claude apps (MCP) are listed too; those apps ask you before each tool call themselves.

`BRAIN_CONFIRM_DELETES=false` lets the brain delete without asking. `BRAIN_CONFIRM_OVER=10` raises the batch limit, and `0` turns it off.

Photos you capture are kept for `BRAIN_KEEP_IMAGES_DAYS` (14) days in the data folder (`images/`), so a reply to a capture can show the brain the photo again. Older photos are deleted the next time you capture one. `0` keeps none. The same goes for photos you send in the brain chat (the camera button beside the message box), which also show in Past chats while they're kept.

### Voice input (the mic)

The mic beside the brain chat's message box turns what you say into text. By default your browser does that: Chrome and Edge do it on your phone or computer when they can (they may download a language pack once), and otherwise send the audio to Google or Microsoft; Safari uses Apple's speech service. Your words then go to the brain like anything you type, so the model that answers (local or Claude, see "Easy jobs on a cheaper model") sees the text, not your voice.

To keep your voice on your own machines:

- **Your own speech-to-text server:** run a Whisper server that speaks the OpenAI audio API (for example speaches, or whisper.cpp's server) and set `VOICE_URL` to its address ending in `/v1`, such as `http://host.docker.internal:8000/v1`, and `VOICE_MODEL` to the model it serves. The dashboard then records a short clip and Noggin sends it to that server. An online service that speaks the same API works too with `VOICE_API_KEY`.
- **On the device only:** `VOICE_ON_DEVICE_ONLY=true` keeps the browser's speech-to-text but only where it runs on the device. Where it can't, the mic is hidden.

The mic needs the dashboard opened over HTTPS (or on localhost), such as through Tailscale Serve.

**Try it:** in the brain chat, tap the mic, say "what's on today", tap it again and press Send.

**Try it:** ask the brain to delete a test task. It should ask first, with a Confirm button; confirm, then press Undo and the task is back.

### Memory suggestions

Nothing to set up. When a brain chat has had no new message for 5 minutes, the brain reads it and suggests lasting facts to remember: people, preferences, projects and plans you mentioned that it doesn't already keep. They show at the top of the Memory tab under **Suggested from your chats**. Keep one as is, Edit it first, or Skip it. Nothing is saved until you keep it, and skipped ones aren't suggested again. A notification tells you when new ones are waiting. If a chat continues, only the new part is read.

Each suggestion costs one short model call per chat, so it runs on the local tier when you set one up (above). `LLM_ROUTES=memory_suggest=frontier` keeps it on the frontier. `MEMORY_SUGGEST_IDLE=10` waits 10 minutes instead of 5, and `MEMORY_SUGGEST=false` turns it off. It only reads chats from after the first time it runs, not your older ones. It needs `SCHEDULER` on (the default); `POST /api/brain/suggestions/run` reads quiet chats right away.

### Search by meaning (works out of the box)

The brain's `recall` and the Memory tab's search match meaning as well as words: "who does my taxes" finds "Ana is my accountant", and "remittance fees" finds a note that says "padala charges". It searches memories, the activity log and documents that sources store for search (for example synced Capacities and Notion pages).

You don't need to set anything up. The backend has a small built-in embedding model, [multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small) (about 100 languages, including Filipino), that runs on the CPU inside the backend container, on Apple silicon and on Intel/AMD. On the first start it downloads the model once (about 120 MB) into the data volume, so rebuilds don't download it again. Until it is ready, search matches words. It then indexes everything in the background, newest first, and keeps up as things are added.

What it costs: the backend image is about 135 MB bigger, and the model uses about 170 MB of memory while the backend runs, up to about 300 MB while it indexes a long document. That fits next to everything else on a 16 GB desktop and on a 2 GB server. It uses 2 CPU threads (`EMBED_THREADS`); indexing about 1,000 pages takes a few minutes.

The Memory tab shows "Search by meaning with the built-in model: N of M items indexed", with **Index now** to hurry it along. `/api/brain/index` shows the same.

To turn it off and match words only (for a very small server), set `EMBED_BUILTIN=false`. To use another built-in model, set `EMBED_BUILTIN_MODEL` to any [fastembed model](https://qdrant.github.io/fastembed/examples/Supported_Models/) name, for example `BAAI/bge-small-en-v1.5` (English only, smaller).

**Optional: your own embedding model instead.** Set `EMBED_MODEL` and it is used instead of the built-in one.

*A. Ollama on your own computer (free, private).* With Ollama installed (see B above), pull an embedding model, for example `embeddinggemma` (about 600 MB, many languages):

```
ollama pull embeddinggemma
```

Then add to `.env`:

```
EMBED_PROVIDER=ollama
EMBED_MODEL=embeddinggemma
EMBED_QUERY_PREFIX=task: search result | query: 
EMBED_DOC_PREFIX=title: none | text: 
```

The prefixes are what `embeddinggemma` expects (keep the space at the end). For `nomic-embed-text`, use `search_query: ` and `search_document: `; other models need none. It uses `LLM_LOCAL_URL` to reach Ollama; set `EMBED_URL` if Ollama runs elsewhere.

*B. A cloud embedding API* with an OpenAI-style `/embeddings` endpoint (OpenAI, Voyage...):

```
EMBED_PROVIDER=openai_compat
EMBED_URL=https://api.openai.com/v1
EMBED_API_KEY=<your key>
EMBED_MODEL=text-embedding-3-small
```

Save these in the Settings tab, or in `.env` and restart the backend (`docker compose up -d --build`).

When the model changes (another `EMBED_MODEL`, back to the built-in one, or another `EMBED_BUILTIN_MODEL`), the backend notices within a minute, drops the old vectors and indexes everything again with the new model; search matches words while that runs. If the model can't be reached (Ollama stopped, the Mac asleep, no internet for the first download), search falls back to matching words and tries again two minutes later; the Memory tab says it is paused and why. If results look unrelated, raise `EMBED_MIN_SCORE` (default 0.3).

### Optional: use it from Claude apps

Turn on the MCP server and Claude Code or Claude Desktop get the brain's tools and the same memory: what you tell one remembers in the other. Set `MCP_ENABLED=true` and a `MCP_TOKEN` in `.env`, restart, and add `<dashboard address>/api/mcp` to the app. [claude-apps.md](claude-apps.md) has the steps for each app.

<!-- plugin: notion -->
## 2. Notion

1. Go to https://www.notion.so/profile/integrations > New integration. Type: Internal. Pick your workspace.
2. Under Capabilities, allow Read content, Update content and Insert content.
3. Copy the Internal Integration Secret into `.env`: `NOTION_TOKEN=ntn_...`
4. In Notion, open the page that holds your trackers > `...` menu > Connections > add your integration. This shares every database under it.
5. In `NOTION_DATABASES`, replace each `<database id>` with the id from that database's URL (the 32 characters before `?v=`). Any databases work. If you keep your money trackers in Notion too, Money uses them when the expense tracker is listed here (see "Money" below and [money.md](money.md)).

**Try it:**
- Notion tab: change a row's status, option, tick or date right in the table, or tap its name to edit every field.
- Column order: by default the title comes first. To choose the order of the Notion tab's columns and add-form fields, list the properties in `.env`, with `;` between databases: `NOTION_COLUMNS=Expense Tracker=Date,Expense,Category,Payment Method,Amount Paid,Notes,Windfall Source`.
- Capture box: "add 'Dune' to my reading list". It adds a row to the database you named.

**Nightly copy.** At 03:30 (your `TIMEZONE`) Noggin copies Notion into its local store, so the brain's `recall` can search it without calling Notion. It takes the rows of your `NOTION_DATABASES` with their properties, plus every other page shared with the integration, as Markdown. After the first run only pages edited since are fetched again. To copy more pages, share them with the integration the same way as the trackers.
- Copy only some databases: `NOTION_SYNC_DATABASES=Expense Tracker,Salary Tracker`. Skip other pages: `NOTION_SYNC_PAGES=false`. Skip page content: `NOTION_SYNC_BODIES=false`. Change the time: `NOTION_SYNC_AT=02:00`. Turn it off: `NOTION_SYNC=false`.
- Pages deleted in Notion, or no longer shared, leave the local copy at the next run that lists everything without errors.
- **Try it:** Schedule tab > **Copy changed Notion pages and rows to the local store** > Run now. The result line says how many pages were updated. Then ask the brain about something written in a Notion page.
<!-- /plugin: notion -->

<!-- plugin: money -->
## Money (no keys needed)

Money works on its own: money in and out, bills and loans, and utility bills are kept in Noggin's database, one copy per space. Nothing to set up.

**Try it:**
- Money tab: log an expense under **Money out**, or salary and other money you received under **Money in**, then open **Add a bill or a utility reading** to add your bills (each due around the 15th or 30th).
- Capture box: "lunch 250 card food". It logs the expense and replies with the amount and category it used.
- Capture box, 📷: drop a receipt photo or a payment-app screenshot. It reads the amount, merchant and payment method and logs the expense. If it got something wrong, open **Captures**, press **Reply** on that capture and say what to fix ("that was 500, not 50"): the brain looks at the photo again and changes what it filed. Photos are kept for `BRAIN_KEEP_IMAGES_DAYS` (14) days, then deleted; `0` keeps none.
- Capture box: "paid electricity 3,420 today". It logs the expense and ticks that bill as paid for this month.
- Money tab > Write review: a short month-end review. It is also written automatically on the 1st at 08:00 for the month before.
- Schedule tab > Bill reminders > Run now: a notification for bills due around the 15th/30th that aren't ticked. The **Bills due** tab also keeps showing ones you missed.

Choices in the expense form come from `MONEY_CATEGORIES` and `MONEY_PAYMENT_METHODS`, plus any you've used.

**Keep money in Notion instead.** If you already track money in Notion with the layout in [money.md](money.md), list the four trackers in `NOTION_DATABASES`. With the expense tracker listed, Money uses Notion (`MONEY_STORE=auto`). Set `MONEY_STORE=local` or `MONEY_STORE=notion` to choose for yourself. Each bill tracker covers one year: for 2027, make a new one and add it to `NOTION_DATABASES` as `Bill Loan Tracker 2027=<id>`, next to the 2026 one. Until you do, Money lists the 2026 bills as unpaid for the new year and keeps your ticks in Noggin.

**Move from Notion to Noggin.** On the Money tab, **Copy into Noggin** copies your Notion trackers (expenses, salary, utilities, bills, and the paid months in each bill tracker you list) into Noggin's database. Notes come too; payslip files stay in Notion. Running it again while Money is still kept in Notion adds new rows and brings the ones copied before up to date. Then set `MONEY_STORE=local` on the Settings tab straight away, so nothing new goes to Notion in between; it works at once, with no restart. Your Notion trackers stay as they are.
<!-- /plugin: money -->

<!-- plugin: capacities -->
## 3. Capacities

1. In the Capacities desktop app: Settings > Capacities API > create a token for your space with read and write access.
2. `.env`: `CAPACITIES_TOKEN=...`

**Try it:** capture "https://example.com/article worth reading later". It saves a weblink. Capture a loose thought and it lands in today's daily note. The morning brief and month-end review are appended to the daily note too. The **Today** tab shows today's daily note beside your agenda and tasks, with a box to add to it.

Everything Noggin adds to the daily note starts with where it came from: **Capture:** for the capture box, **Brain:** for the chat, **Note:** for the Capacities tab, and **Brief:** and **Money:** in the headings of the morning brief and the month-end review. To turn this off, set `CAPACITIES_DAILY_NOTE_PREFIX=false`.

**Nightly copy.** At 03:00 (your `TIMEZONE`) Noggin copies Capacities objects that changed since the last run into its local store, so the brain's `recall` can search them without calling Capacities. On Sundays (`CAPACITIES_SYNC_FULL_WEEKDAY`) it lists the whole space, which also removes objects you deleted. Capacities allows about 30 calls a minute, so the **first** run fetches about one object every 2 seconds: around 30 minutes for 900 objects. Later runs take seconds.
**Links to Capacities objects.** The `[[` link picker in note boxes links to Capacities objects at `https://app.capacities.io/<space id>/<object id>`. Noggin asks Capacities for the space id. If Capacities results say to set it, open Capacities on the web: the address starts `app.capacities.io/` followed by the space id. Put it in `.env` as `CAPACITIES_SPACE_ID=...`.

- Leave out object types: `CAPACITIES_SYNC_SKIP_TYPES=Image,File`. Change the time: `CAPACITIES_SYNC_AT=02:00`. Turn it off: `CAPACITIES_SYNC=false`.
- **Try it:** Schedule tab > **Copy changed Capacities objects to the local store** > Run now. Because the first run takes a while, you can also just leave it for the night. Then ask the brain about a note by a word in it.
<!-- /plugin: capacities -->

<!-- plugin: calendar -->
## 4. Calendar

The Calendar tab works without any account: events are kept in Noggin.

- **Add an event** with **+ New**, by tapping an empty time in Week or Day, or in one line: `Dentist Fri 3pm`, `Lunch with Ana Friday 12pm to 1:30pm at Cafe Luna`, `Standup every weekday 9am for 15 minutes`. The brain and the capture box add events too.
- **Repeat** covers every day, weekday, week, 2 weeks, month (by day or by "second Tuesday") and year. **Custom** takes plain words, such as `every mon, thu` or `every 3 days`. A repeat can stop on a date or after a number of times. When you change or delete a repeating event, pick only this one, this and later ones, or all of them.
- **Reminders** come 10 minutes before an event (`EVENTS_REMIND_BEFORE`), under the bell. Each event can have its own, or none. All-day events remind you only if you set one. `EVENTS_REMINDERS=false` turns them all off.
- **Several calendars:** press **Edit calendars** to add one, rename it or change its colour. Deleting a calendar moves its events to your first one.
- **Where new events go:** to Noggin, or to your first Google calendar once Google is connected. `EVENTS_DEFAULT_CALENDAR=Noggin` keeps new events in Noggin either way.

**Try it:** capture "dentist Tuesday 3pm". It adds the event and replies with the date it picked.
<!-- /plugin: calendar -->

<!-- plugin: google_calendar -->
### Google Calendar (optional)

Shows your Google calendars beside Noggin's own, and lets you add, edit and delete events in them. The two aren't copied into each other. Repeats and reminders for Google events are set in Google Calendar.

1. https://console.cloud.google.com > create a project (or reuse one).
2. APIs & Services > Library > enable **Google Calendar API**.
3. OAuth consent screen: External, testing mode, add your own Google account as a test user.
4. Credentials > Create credentials > OAuth client ID > Web application. Authorized redirect URI: `http://localhost:8080/auth/calendar/callback`
5. `.env`: `GOOGLE_CLIENT_ID=...`, `GOOGLE_CLIENT_SECRET=...`
6. Restart, then open the status line at the bottom of the sidebar (**More** on a phone) and click **Sign in** next to Google Calendar. Do this on the computer running Noggin, at `http://localhost:8080`.

**More than one calendar?** List them in `GOOGLE_CALENDAR_IDS`, with a short name in front of each if you like:
```
GOOGLE_CALENDAR_IDS=Personal=primary,Family=abc123@group.calendar.google.com
```
The id is in Google Calendar > Settings > the calendar > *Integrate calendar* > **Calendar ID**. A calendar without a name shows its name from Google. Each one gets its own chip and colour (Google's colour unless you set `GOOGLE_CALENDAR_COLORS=Family=#d6336c`), and the add-event form lets you pick which one gets the new event; the first is the default.
<!-- /plugin: google_calendar -->

<!-- plugin: feeds -->
### Calendar subscriptions (iCal feeds)

Any calendar you can subscribe to by link (holidays, a school or team calendar, an Outlook or Apple calendar shared by link, a sports schedule) can be added, as many as you like. They're read-only and kept apart from your own calendars: each has its own name and colour in the Calendar tab, a chip to show or hide it, and the brain and morning brief say which calendar an event is from.

1. Get the feed's iCal/ICS link:
   - **Google calendar you don't own** (e.g. your country's public holidays): Google Calendar settings > the calendar > *Integrate calendar* > **Public address in iCal format**.
   - **Outlook**: Settings > Calendar > Shared calendars > Publish a calendar > **ICS** link.
   - **Apple iCloud**: Calendar app > right-click the calendar > Share Calendar > **Public Calendar**, copy the `webcal://` link.
2. In `.env`, one `Name=URL` per feed, comma-separated:
   ```
   CALENDAR_FEEDS=Holidays=https://calendar.google.com/calendar/ical/en.usa%23holiday%40group.v.calendar.google.com/public/basic.ics,Work=webcal://...
   ```
   Optional colours: `CALENDAR_FEED_COLORS=Holidays=#e8590c`.
3. `docker compose up -d`

Feeds are re-downloaded every 15 minutes (`CALENDAR_FEED_REFRESH_MINUTES`). If one can't be loaded, the Calendar tab shows its error and keeps the others.
<!-- /plugin: feeds -->

## 5. Phone access

Use Tailscale to open the dashboard from your phone, at home or away, without opening any ports: [remote-access.md](remote-access.md) has the steps. Afterwards, the computer running Noggin keeps using `http://localhost:8080` (your `DASHBOARD_PORT`), and every other device uses `https://<computer>.<tailnet>.ts.net` with no port. Also set `API_TOKEN` to a long random string (`openssl rand -hex 32`); the dashboard asks for it once on each device, and the widget sends it as a Bearer token.

For a browser that can't run Tailscale, such as a work computer, add the optional Cloudflare Tunnel: [cloudflare-tunnel.md](cloudflare-tunnel.md). It needs a domain on Cloudflare and sets `COMPOSE_PROFILES`, `CLOUDFLARE_TUNNEL_TOKEN`, `CF_ACCESS_TEAM_DOMAIN` and `CF_ACCESS_AUD`.

<!-- plugin: notes -->
## 6. Markdown and Obsidian folders

Add as many folders as you like. Each one becomes a source with its own name in the Notes tab and for the brain. The brain creates new notes and adds to the end of existing ones. It can also change text inside a note or rename one when you ask. It doesn't wait for your OK for a single edit, but each one is listed on the Memory tab under **Changes by the brain** with **Undo**. To keep the brain out of a folder's files, make the folder read-only. You can edit a whole note yourself in the Notes tab (**Edit**); if the file changed in Obsidian after you opened it, the save is refused so nothing is overwritten. Folders you make read-only can't be edited.

Each folder is one of two kinds, shown as a badge on its notes: **Obsidian** (it has a `.obsidian` folder, sits inside a vault, or is named in `NOTES_OBSIDIAN_VAULTS`; notes get **Open in Obsidian**) or **Noggin** (any other folder: Noggin's own notes, opened and edited in the Notes tab). Switch a folder in **Folders** with **Mark as Obsidian** or **Mark as Noggin**. With no Noggin folder yet, **Start Noggin notes** there makes one in the library. With Capacities set up, its objects show in the same list with a **Capacities** badge, read-only.

**Set your notes library once, then pick folders in the dashboard.** A container can't reach new folders on your computer while it runs, so it shares one parent folder, the library, and you pick notes folders inside it. Out of the box the library is the `notes` folder inside the Noggin folder (created on the first `docker compose up`), and a new install gets a **Noggin** notes folder in it by itself, so you can start writing with no setup. To use the notes you already have, point the library at the folder that holds them (for example the iCloud folder with all your Obsidian vaults):

1. In `.env`, set its full path in quotes (spaces and `~` inside the path are fine; don't start with `~/`):
   ```sh
   NOTES_LIBRARY_PATH="/Users/you/Library/Mobile Documents/iCloud~md~obsidian/Documents"
   ```
   `.env` is gitignored, so your path stays on your computer. If your notes are spread around, your home folder (`"/Users/you"`) works too: Noggin only reads the folders you pick, though the container can reach everything under it.
2. `docker compose up -d`
3. Notes tab > **Folders**. Browse into the library, click **Add** next to a folder (or **Add this folder** for the one you're in), name it, and choose whether Noggin may write to it. **Create** makes a new folder first. Folders marked **vault** are Obsidian vaults; Noggin finds the vault for "Open in Obsidian" links by itself. **Remove** only stops using a folder; your notes stay where they are.

Noggin can only see inside the library, so choose the highest folder you'll want to pick from. The Folders page shows which folder that is, under **Library**. Changing `NOTES_LIBRARY_PATH` later keeps the folders you picked as long as they're still inside the new library at the same place.

If you set up the library earlier with `scripts/add-notes-folder.sh --library`, it still works: the `/library` line in `docker-compose.override.yml` wins. To move it to `.env`, copy its `source:` path into `NOTES_LIBRARY_PATH` and delete those three lines from the override file.

**On a server**, leave `NOTES_LIBRARY_PATH` out and sync your notes into the Noggin folder's `notes` folder (for example with Syncthing), or set it to wherever they sync to.

**Or mount folders one by one** (only for a folder outside the library):

1. `scripts/add-notes-folder.sh "/Users/you/Notes/Podcast" Podcast` for each folder. You can also edit `docker-compose.override.yml` by hand; `docker-compose.override.example.yml` shows the format.
2. If the folder is part of a bigger Obsidian vault, tell Noggin which vault, so "Open in Obsidian" links work. In `.env`: `NOTES_OBSIDIAN_VAULTS=Podcast=My Vault/Podcast` (vault name, then the folder inside it).
3. `docker compose up -d`. Mounted folders show in Notes > Folders as **mounted**; change them in the file.

**iCloud:** files that iCloud has offloaded from your Mac can't be read until they download. In Finder, right-click the folder > **Keep Downloaded**. OrbStack also needs access to that folder: if macOS asks whether OrbStack may access files in iCloud Drive, allow it.

The text of your notes also goes into Noggin search, so `recall` and search by meaning find them as they find Capacities and Notion. Set `NOTES_INDEX_TEXT=false` to keep notes out of it.

**Try it:** Notes tab > search for a word from one of your notes; click a `[[link]]` to follow it. In the capture box, "Podcast idea: an episode on why bus fares differ by city" adds it to a matching note or starts a new one. In brain chat, "what have I written about ferries in my Podcast notes?"
<!-- /plugin: notes -->

<!-- plugin: writing -->
## Writing (for Obsidian)

The Writing plugin helps you write from your own notes and needs nothing beyond the brain. It gathers what you've already written on a topic (Markdown notes, Capacities, Notion and memories), finds notes that are close in meaning to one note, and runs writing steps: **mine** (a thinking map of your claims, stories and tensions), **interview** (questions about the gaps), **shape** (brief and outline), **draft** (a rough pass stitched from your own sentences), **sharpen** (a review) and **ship** (titles, description, spin-offs). The steps never make up opinions or stories: where your material is missing they leave a visible `[YOUR STORY: ...]` gap.

It is built for the Writing Support plugin in Obsidian, which calls `/api/writing/*` with your `API_TOKEN`. From Obsidian on the same computer use `http://localhost:8000`; from your phone, the dashboard's address over Tailscale with `/api` (section 5).

- Each step is its own task for the model ladder, so cheap steps can run on a local model: `LLM_ROUTES=writing_interview=local,writing_ship=local`.
- `WRITING_PROMPTS_DIR` points at a folder with your own versions of the step prompts.

**Try it:** in brain chat, "what have I written about critical thinking?" uses `writing_context`; "which notes are close to my note on renting but not linked?" uses `writing_related`.
<!-- /plugin: writing -->

<!-- plugin: tasks -->
## 7. Tasks (and Todoist)

Tasks work with nothing to set up: Noggin keeps its own list, one per space. The **Tasks** tab has
**Today**, **Upcoming** (the next two weeks by date, with deadlines on their day), **Inbox** and **All**,
a search box with priority and project, and an add box. Type dates in plain words: `tomorrow 9am`,
`fri`, `dec 20`, `in 3 days`, `every monday`, `every other friday`, `every month on 15`,
`every 3 days after done`. In the task name, `#Project`, `@label` and `p1` to `p3` work as in Todoist.
A **deadline** is the date something must be done by; the due date is when you plan to do it.
Only the tickbox completes a task; click the rest of a task to open it, change it, add comments or delete it. **Undo** shows for a few seconds after a tick, and the **Done** view lists the week's ticks with Undo. The calendar button next to **When** picks a date. Open a task to add **subtasks**. **Save this search** keeps a search as a chip under the search row. Tasks with a date also show on the Calendar tab (the **Tasks** chip hides them). A task with a time sends a notification when it's due (and a
Telegram message if you turned that on); `TASKS_REMIND_BEFORE=10` sends it 10 minutes early,
`TASKS_REMINDERS=false` turns them off.

**Lists.** The buttons under the views open a list of its own: **Follow up**, for people and replies
you're waiting on, and **To buy**. Pick one and the add box adds to it. Give a follow-up a date to check
back and it shows under Today that day. Each list is a project, so you can also move a task there from its
**Project** field. Change the lists with **Your lists** on the Settings tab (`TASKS_LISTS=Follow up, To buy, To read`).
With Todoist, a list is the Todoist project of that name, made the first time you add something to it.

Options: `TASKS_PROJECT` for new tasks (default the Inbox), `TASKS_IN_BRIEF=false` leaves tasks out of
the morning brief, `TASKS_INBOX_IN_TODAY=false` hides the Inbox in the Today view.

**Using Todoist?** Set it up below and everything above works on your Todoist tasks instead
(`TASKS_STORE=auto` picks Todoist while `TODOIST_TOKEN` is set). To move to Noggin's own list, press
**Copy into Noggin** on the Tasks tab (open tasks with their dates, repeats, deadlines, priorities,
projects and labels; Todoist is left as it is, and pressing it again skips tasks copied before), then
set `TASKS_STORE` to `local` on the Settings tab. Repeats Noggin can't read are copied as one-off
dates and listed after the copy.

**Try it:** "remind me to renew the passport next friday at 10am", "what's coming up this week?",
"which p1 tasks have a deadline?", "add milk and eggs to my to-buy list", "follow up with the bank on Friday
about the card", "I finished the passport form".
<!-- /plugin: tasks -->

<!-- plugin: todoist -->
### Todoist

1. In Todoist (web or desktop): **Settings > Integrations > Developer**, copy your **API token**.
2. `.env`: `TODOIST_TOKEN=...`
3. Optional: `TODOIST_PROJECT=Work` sends new tasks to that project instead of the Inbox. `TODOIST_TODAY_FILTER` changes what counts as today's list (any Todoist filter; the default is `today | overdue`). Noggin keeps a local copy of your open tasks (refreshed as you use them and in full at `TODOIST_SYNC_AT`, 03:45 by default) so the brain can find a task by name at once; `TODOIST_SYNC=false` turns it off.
4. `docker compose up -d`

The token gives full access to your Todoist account, so keep it in `.env` only. You can reset it on the same settings page at any time.

**Try it:** the Tasks tab says "Kept in Todoist" and shows your Todoist tasks. Ticking one completes it in Todoist.

**Move to Noggin's list and keep Todoist in step.** On the Tasks tab, use **Copy into Noggin**, then set `TASKS_STORE=local` (Settings tab, "Where your tasks live"). From then on the two stay in step both ways every five minutes: tasks you add, change, finish, delete or comment on in either place show up in the other, subtasks included. Tasks you copied in are paired with their Todoist task, not doubled, and tasks you had added only in Noggin go out to Todoist. If both sides change the same task between two syncs, the newer change wins and the other is listed on the Memory tab under **Kept in step**, where **Put the other back** restores it. **Sync now** there runs it at once. `TODOIST_TWO_WAY=false` keeps the lists apart. Todoist repeats Noggin can't read (such as "every 3rd friday") stay as they are in Todoist; in Noggin they show as their next date.
<!-- /plugin: todoist -->

<!-- plugin: backup -->
## 8. Backups

Nothing to set up: every day at 02:30 Noggin copies its database to the `backups` folder next to `docker-compose.yml` (on a Mac with OrbStack, that's a normal folder in Finder). The database holds your memories, chats, activity log, Google sign-in and the nightly copies of Capacities and Notion. Each copy is checked before it's kept, and it's named by when it was taken, such as `kms-2026-12-08-0230.db.gz`. The newest 14 stay, plus the first copy of each of the last 6 months.

To change it, in `.env`:

- `BACKUP_PATH=/Users/you/Library/Mobile Documents/com~apple~CloudDocs/Noggin Backups` puts the copies in iCloud Drive (or use any synced folder or external disk), so they survive the computer too. Use the absolute path. Then `docker compose up -d`.
- `BACKUP_AT`, `BACKUP_KEEP` and `BACKUP_KEEP_MONTHLY` change the time and how many stay. `BACKUP_KEEP=0` never deletes.

The copies hold the same personal data as Noggin, so keep them somewhere private. If the computer is off or asleep at 02:30, the backup runs when Noggin is next up that day.

**Try it:** Schedule tab > **backup** > **Run now**, then look in the `backups` folder. A failed backup shows as a notification.

**Restore a backup** (replaces the current database; the current one is kept beside it as `kms.db.before-restore-<time>`):

```sh
docker compose stop backend
docker compose run --rm --no-deps backend python -m app.plugins.backup.restore          # lists the backups
docker compose run --rm --no-deps backend python -m app.plugins.backup.restore latest   # or a name from the list
docker compose start backend
```

Running the backend without Docker? Set `BACKUP_DIR=./backups` in `.env`.
<!-- /plugin: backup -->

<!-- plugin: routines -->
## 9. Routines

Nothing to set up. Ask the brain for something on a schedule, such as "every Friday at 5pm, sum up my spending this month" or "each weekday at 8am, list my overdue tasks", or add one in the **Routines** tab. The result arrives in your notifications, and the tab keeps each routine's recent runs.

A routine has steps, a prompt, or both:

- **Steps only (No AI):** each step is a call to one of the brain's tools, such as `money_summary` with `{"month": "{month}"}`. The results are laid out as plain text. No model is called, so it costs nothing.
- **Steps and a prompt (AI write-up):** the steps run the same way, then one model call with no tools writes up what they returned. It starts on the easy model (`LLM_LOCAL_MODEL`) and climbs the ladder only if that fails.
- **A prompt only (AI with tools):** the brain carries out the prompt with all its tools, like a chat message. This costs the most.

Steps and prompts can use dates that are worked out on each run: `{today}`, `{yesterday}`, `{week_start}`, `{last_week_start}`, `{month}`, `{last_month}`, `{month_start}` and more (the Routines editor lists them all with today's values).

Each space has its own routines, and they use that space's sources. Times are in `TIMEZONE`. If Noggin was off when a routine was due, it runs when Noggin is back, unless that is more than 12 hours late (`ROUTINES_CATCH_UP_HOURS`); then the run is logged as missed. Pausing and resuming a routine doesn't run what it missed.

To pick the model per routine, choose it in the editor, or tell the brain. `LLM_ROUTES=routine=middle` starts every routine on a middle model, and `ROUTINES_TIER` changes the default start.

**Try it:** ask the brain "every Friday at 5pm, sum up my spending", then open the Routines tab and press **Run now**.
<!-- /plugin: routines -->

<!-- plugin: skills -->
## 9b. Skills

Nothing to set up. When you and the brain work out how to do something you'll want again, such as a weekly review, say "save that as my weekly review". The brain saves it as a skill: a name, when to use it, and the steps. Next time, "do my weekly review" makes it load those steps and follow them, so it's done the same way. If you correct it along the way, it offers to update the skill.

The brain only saves a skill when you ask, or when you say yes after it offers. It also reads chats where it worked through a longer procedure (at least `SKILLS_SUGGEST_MIN_STEPS` tool calls, 4 by default) once they've been quiet for `SKILLS_SUGGEST_IDLE` minutes, and may suggest one. Suggestions wait on the **Skills** tab: keep, edit or skip each one. Skipped ones don't come back. `SKILLS_SUGGEST=false` turns suggestions off; the job runs on the easy model (`SKILLS_TIER`, or `LLM_ROUTES=skills_suggest=middle`).

Noggin also looks back over what has happened so far. Once a week (`SKILLS_LOOKBACK_EVERY_DAYS`) it reads your past chats, captures and routines for things you do again and again: chats and captures that used about the same tools at least `SKILLS_REPEAT_MIN` times (3 by default) on different days, and routines that hand Noggin a prompt. This first pass uses no AI. Only when it finds a habit it hasn't shown the model before (or one that has happened more since) does one call on the easy model (`LLM_ROUTES=skills_lookback=...`) write up to three skills. They wait on the Skills tab with a line saying what they're based on, such as "You did this 4 times between Nov 3 and Dec 8". The first look covers the past year, so the history you already have counts; later looks cover `SKILLS_LOOKBACK_DAYS` (90). Press **Look for skills** on the Skills tab to look now. `SKILLS_LOOKBACK=false` turns it off.

In the **Skills** tab you can also add, edit and delete skills and see how often each was used. Saving, changing and deleting a skill from the chat can be undone like any change the brain makes, and a delete waits for your OK. Each space has its own skills. Claude apps connected over MCP can use them too (`skills_use`).

To run a skill on a schedule, add a routine with no steps whose prompt is "Follow the skill Weekly review".

**Try it:** ask the brain to review your week (overdue tasks, this week's spending, next week's calendar), steer it until you like the result, then say "save that as my weekly review". Next week, just say "weekly review".
<!-- /plugin: skills -->

## 10. A work space (or more)

Spaces keep work and personal apart inside one Noggin. Each space has its own Todoist, Notion,
Capacities, Google Calendar and notes folders, its own memories and chats, and its own copy of
what the nightly sync brings in. The dashboard gets a dropdown at the top of the sidebar (top
bar on a phone) and another in the brain chat, and everything you see switches with it.

1. Add the space to `.env` and say which plugins it shows:

   ```
   SPACES=Work
   WORK_PLUGINS=tasks,todoist,notion,capacities,calendar,google_calendar,notes,capture,brief
   ```

   Leave `WORK_PLUGINS` out to show every plugin. Plugins you don't set up show as "needs setup".
2. Give the space its own accounts. Use the same setting names as the sections above with
   `WORK_` in front. A space never borrows the main space's tokens, so nothing personal leaks in:

   ```
   WORK_TODOIST_TOKEN=...
   WORK_NOTION_TOKEN=...
   WORK_NOTION_DATABASES=Projects=...,Meetings=...
   WORK_CAPACITIES_TOKEN=...
   WORK_GOOGLE_CLIENT_ID=...         # the same OAuth client as the main space works
   WORK_GOOGLE_CLIENT_SECRET=...
   WORK_GOOGLE_CALENDAR_IDS=primary
   ```

3. Restart (`docker compose up -d`), pick **Work** in the dropdown, and open the status line
   at the bottom of the sidebar. **Connect** next to Google Calendar signs in to the work
   Google account; it is saved in the Work space only.
4. Notes: in Work, pick folders under the Notes tab > Folders. They come from the same library
   (`NOTES_LIBRARY_PATH`), and the list is kept per space, so Work only sees the folders you
   pick there. A folder outside the library can be mounted for Work with
   `scripts/add-notes-folder.sh --work "/path/to/folder" Name` (it goes under `/notes-work`).

How the brain uses spaces: it works in the space you picked. Its memory, `recall` and every tool
are that space's. When the answer isn't there, or you ask about the other space ("what's on my
personal calendar?"), it uses that space's tools through `other_space` and tells you which
space the answer came from. It doesn't copy things between spaces unless you ask.

Where things are kept: the main space stays in `DATA_DIR/kms.db`; Work is in
`DATA_DIR/spaces/work/kms.db`. Daily backups of Work go to a `work` folder inside the backups
folder. `python -m app.plugins.backup.restore` restores the main space only. Claude apps (MCP)
use the main space and can reach Work through `other_space`.

<!-- plugin: telegram -->
## 11. Telegram

Talk to the brain from Telegram on your phone: ask it things, and send it anything to file, including receipt photos. The bot reaches out to Telegram itself (long polling), so it works on a computer at home with no tunnel or public address. It answers only your own chat.

1. In Telegram, open a chat with **@BotFather**, send `/newbot`, and pick a name and a username (it must end in `bot`). Copy the token it gives you, like `123456789:AA...`.
2. Dashboard: **Settings > Telegram > TELEGRAM_BOT_TOKEN**, paste it and save (or `.env`: `TELEGRAM_BOT_TOKEN=...`, then `docker compose up -d`).
3. In Telegram, open your new bot and send it any message. It replies "Your chat id is 123456789". The Telegram line in the dashboard's status shows the same number.
4. **Settings > Telegram > TELEGRAM_CHAT_ID**: put that number in and save. From now on the bot answers that chat only and ignores everyone else. Use your own private chat with the bot: if you add it to a group and use the group's id, everyone in that group can ask Noggin about your data.
5. Optional: `TELEGRAM_MODE=capture` makes a plain message a quick capture (filed at once, one-line reply, not kept as a chat) instead of a chat. `TELEGRAM_NOTIFICATIONS=false` stops bill reminders, the morning brief and other dashboard notifications from being sent to the chat too.

The token lets anyone who has it run your bot, so keep it in the Settings tab or `.env` only. If it leaks, send `/revoke` to @BotFather and paste the new one. Messages go through Telegram's servers (normal chats are not end-to-end encrypted), so don't send what you wouldn't put in a cloud chat. With a work space, `WORK_TELEGRAM_BOT_TOKEN` and `WORK_TELEGRAM_CHAT_ID` give Work its own bot; one bot can't serve two spaces.

In the chat:

- Ask: "what's on today?", "how much did I spend on food this month?"
- Capture: "lunch 250", "dentist Friday 3pm", a link, or a photo of a receipt with or without a caption. Quick prefixes work too: "todo: call the plumber".
- When the brain holds a change for your OK (a delete, or a big batch), the reply lists it with **Confirm** and **Cancel** buttons.
- To fix a capture, reply to the bot's answer to it in Telegram ("that was 500, not 50"). The brain sees the capture, what it filed and the photo again, and changes it.
- `/c text` files it as a capture, `/ask text` chats even when capture is the default, `/new` starts a fresh conversation, `/help` lists these.

Chats from Telegram show in the brain's **Past chats** like any other, and captures in the capture list. Voice notes aren't understood yet: type, or use your phone keyboard's dictation.

**Try it:** after step 4, **POST /api/telegram/test** (or send the bot "hi") and you should get a reply in Telegram.
<!-- /plugin: telegram -->

<!-- plugin: mail -->
## Email payments

Your bank emails you after each payment. This records those payments in Money, so you don't type them in. It reads your mailbox over IMAP, read-only (nothing is marked read, moved or deleted), every 5 minutes, and only mail that arrives after you set it up: old emails are never recorded. Each email is recorded once.

1. Make an app password. Gmail: turn on 2-Step Verification, open [App passwords](https://myaccount.google.com/apppasswords), name it Noggin and copy the 16 letters. Other mail: use your provider's app password and set `MAIL_IMAP_HOST`.
2. **Settings > Email payments**: put your address in `MAIL_USER` and the app password in `MAIL_PASSWORD`.
3. `MAIL_SENDERS`: the address your bank's payment emails come from (open one and look at the sender).
4. `MAIL_PAYMENT_SUBJECTS`: the subjects of payment emails, comma-separated, with `*` where the payee goes, for example `Pay * via QR,Bills Payment Confirmation to *`. Emails from the bank whose subject doesn't match (fund transfers, notices) are skipped. `MAIL_SKIP_SUBJECTS` skips more, such as paying your own credit card: `*to My Card`.
5. `MAIL_PAYMENT_METHOD` (default `Bank account`) is the payment method recorded. It's matched to your Money payment methods in any case, so it can be `bank account` when your Notion option is `Bank Account`. `MAIL_CATEGORY` sets a category for all of them; empty leaves it blank for you to fill in. `MAIL_CATEGORIES` picks one by subject, as `subject=category` pairs: `*to My Card=Loans,Pay * via QR=Food` (the first match wins, others get `MAIL_CATEGORY`). Category names are matched to your Money categories in any case and with or without a final s.
6. Easiest: open the **Bank emails** tab (under Money). **Show them** lists your bank's emails from the last 30 days and what each one gives; next to a skipped transfer, **Always record** adds that payee with an expense name and category you pick. **Add a category rule** sets a category by subject. These save to `MAIL_PAYEES` and `MAIL_CATEGORIES` for you.
7. Or by hand: `MAIL_PAYEES` (optional): payees to record even from emails that aren't payment subjects, such as fund transfers, each with its own expense name and category: `payee=name|category`, comma-separated, for example `09XXXXX1234=Allowance|Family`. Write the payee as the email shows it in **Transfer To** or **Pay To** (spaces, dashes and case don't matter). Transfers to anyone else are still skipped. It also renames a payee in ordinary payment emails. When an email has a **Total Amount** (the amount plus any fee), that's what is recorded.

**Try it:** open the **Bank emails** tab (or `/api/mail/preview?days=30`). It lists what the last 30 days of your bank's emails would give (record, skip and why, payee, amount, date) without recording anything. Adjust the subjects until it's right. The first check after setup starts watching; each payment after that shows up in Money with the reference number in its notes, and as a notification (`MAIL_NOTIFY=false` turns those off). `POST /api/mail/check` checks now, and `GET /api/mail/recent` lists what was recorded. An email that looks like a payment but has no amount Noggin can read gives a notification so you can add it by hand.

The app password can read all your mail, so keep it in the Settings tab or `.env` only, and revoke it in your Google account if it leaks. It is stored as plain text in the data volume (`settings.json`, readable only by the backend) or in `.env`, so use an app password rather than your real one. The sender address in an email can be faked, so someone could send a lookalike payment email and add an expense; check the Money tab for expenses you don't recognise and delete them there.
<!-- /plugin: mail -->

## How capture decides where things go

| You type or send | It goes to |
|---|---|
| Spending, a receipt, a payment-app screenshot | Money: an expense |
| A bill or loan payment | Money: an expense, and the bill ticked as paid for the month |
| A meter reading or utility bill | Money: a utility bill |
| A payslip, salary or other money received | Money: money in |
| A to-do or "remind me to..." | A task (with its date, if any), in Noggin's list or Todoist |
| An appointment or meeting with a date and time | Google Calendar |
| Anything on a topic one of your notes folders covers, or meant for your Obsidian notes | Appended to a matching note, or a new note, in your notes folders |
| A link | Capacities weblink |
| "Remember that..." | Brain memory |
| Anything else | Today's Capacities daily note |

Every capture replies with what it did and where, and shows up in the Captured tab and the activity log. If the right source isn't set up yet, it falls back to the daily note, and if Capacities isn't set up either, it tells you.

The 🎤 button uses your browser's speech recognition (Chrome, Edge, Safari), in the language set by `LOCALE`. Firefox doesn't support it; type instead.
