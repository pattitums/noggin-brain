# Noggin design: one brain, many clients

Noggin is the name of this project ("noggin" is slang for head). A few technical names still say `kms` (see the README).

## The mission

Make a second brain, a personal knowledge management system, available to everyone. A good second brain shouldn't need a stack of subscriptions, hours of system design, or the skills to build one. Noggin starts from the apps a person already uses, fills the gaps with built-in versions, keeps their data on a machine they control, and lets an assistant do the filing and recall. Every decision below is weighed against that: can someone who isn't technical set this up, afford to run it, and trust it with their life's details?

## The idea

Personal knowledge is often split across tools that are each good at one thing:

| Source | Good at | Example content |
|---|---|---|
| Google Calendar | Time: what happens when | Meetings, deadlines, trips |
| Notion | Structure: things with fields you track | Tasks, reading list, content pipeline |
| Capacities | Thinking: notes, people, ideas, links | Daily notes, research, drafts |

None of them knows what the others hold. Noggin adds a **brain** in the middle: an LLM (Claude by default, swappable) with its own long-term memory and tools over every source. Todoist, Markdown/Obsidian folders and iCal subscriptions joined the three above as plugins. Every client (the web dashboard and phone app, Claude apps over MCP, later a phone widget) talks to the same backend, so anything captured anywhere becomes context for the brain.

```
  Web dashboard / PWA ─┐                          ┌─ Google Calendar (OAuth) + iCal feeds
  Claude apps (MCP) ───┼──> Backend API ──────────┼─ Notion (integration token)
  (planned: widget) ───┘     brain (LLM + tools)  ├─ Capacities (API token)
                             memory, activity,    ├─ Todoist (API token)
                             chats, synced copies └─ Markdown/Obsidian folders (mounted)
                             (SQLite)
```

## What "the brain remembers" means

Three layers, from cheapest to richest:

1. **Explicit memories.** Facts, preferences, people and projects. Saved when you say "remember…", when the brain decides something will matter later, or by hand on the dashboard's Memory tab. Always included in the brain's context.
2. **Activity log.** Every add through the API (event created, Notion row added, note appended, link saved) is logged with a one-line summary. The brain sees the latest items in every turn and can search older ones. This is how it "gets context within the app" without re-reading every source.
3. **Live sources.** When it needs detail, the brain calls tools to read the calendar, query Notion or search and read Capacities objects.

Storage is a single SQLite file in a Docker volume. Search matches words (SQLite FTS) and meaning too, with a small built-in embedding model (fastembed/ONNX on the CPU, multilingual-e5-small, downloaded once into the data volume) or the model set in `EMBED_MODEL`: memories, activity and stored documents get vectors kept in the same file, and a search merges both rankings so exact names still come first (R1). Plugins put outside text into search with `db.upsert_document(source, ref, title, text, url, updated_at)`; `core/semantic.py` embeds it in the background. With search by meaning off, while the built-in model downloads, or while the model can't be reached, search falls back to words. Changing the model re-indexes everything.

## Examples of the value

These are things the platform can do once the plugins are set up. The first six work today; the rest map to candidate features.

1. **One inbox for everything.** In the capture box, type "Call Ana about the tax filing Thursday 10am". The brain puts a calendar event on Thursday, and because it remembers "Ana is my accountant", it adds a line to today's Capacities daily note linking the call to the tax project.
2. **Ask across sources.** "What did I decide about the pricing post, and when is it due?" The brain searches Capacities for the notes, reads the Content pipeline row in Notion for the due date, and answers in two lines with links to both.
3. **Context that sticks.** Tell it once: "I don't take meetings before 10 on weekdays." Next week, "find me an hour with Bea on Tuesday" proposes 10:30, not 8:00.
4. **Clash and load check.** "What's my week like?" It lists events, flags overlaps, and notes that three Notion tasks are due on the busiest day.
5. **Right home, no thinking.** "Read later: <link>" goes to Capacities as a weblink; "Track: renew passport by Jan 15" goes to the Tasks database with a due date; "Lunch with Mia Sat" goes to the calendar.
6. **Morning brief.** At 7:30 the brain writes today's agenda, due tasks and bills into the Capacities daily note and the Today view.
7. **Meeting prep.** Fifteen minutes before an event with a person it knows, the brain pulls their Capacities person page, past notes and open Notion items into a short brief.
8. **Weekly review.** Friday afternoon: what got done (Notion), what was captured (activity log), which notes have no follow-up, and a suggested plan for next week.
9. **Content pipeline (a blog).** "Start a post on transfer limits" creates the Notion pipeline row, a Capacities research page with linked sources, and a calendar block to write it.

## Components in this repo

The core is small: the brain, memory and the plugin registry. Every source and every feature is a plugin with its own folder in `backend/app/plugins/` and `dashboard/src/plugins/` (guide: [plugins.md](plugins.md)).

| Folder | What it is | Status |
|---|---|---|
| `backend/app/core/` | Brain (chat loop, streaming, context, LLM providers and tiers), memory, activity log, chats, search by meaning, memory suggestions, MCP server, plugin registry, scheduler, notifications | Done; Claude, Ollama and OpenAI-style providers |
| `backend/app/plugins/calendar/` | Calendar: Noggin's own calendars, repeating events and reminders (B4) | Done |
| `backend/app/plugins/google_calendar/` | Google Calendar (OAuth) beside them: view, add, edit and delete events | Done |
| `backend/app/plugins/feeds/` | Calendar subscriptions: any number of read-only iCal/ICS feeds beside your calendars | Done |
| `backend/app/plugins/notion/` | Notion (API 2026-12-01): view/add/update rows, nightly copy | Done |
| `backend/app/plugins/capacities/` | Capacities (API v1): search/read, daily note, links, nightly copy | Done |
| `backend/app/plugins/tasks/` | Tasks: Noggin's own to-do list (B3), or Todoist through the Todoist plugin | Done (first part of B3) |
| `backend/app/plugins/todoist/` | Todoist as a connector for Tasks | Done |
| `backend/app/plugins/notes/` | Markdown/Obsidian folders (any number): search, read with backlinks, create, append | Done |
| `backend/app/plugins/money/` | Monthly spending, salary, bills, utilities, quick expense entry, month-end review; kept in Noggin, or in Notion trackers | Done |
| `backend/app/plugins/reminders/` | Unpaid-bill reminders around the 15th and 30th (on money) | Done |
| `backend/app/plugins/brief/` | Today view and the morning brief | Done |
| `backend/app/plugins/capture/` | One capture box; the brain files it | Done |
| `backend/app/plugins/backup/` | Daily database backups | Done |
| `dashboard/` | React + Vite app, served by nginx, proxies the API; one tab per plugin; desktop sidebar, phone layout, installable and offline-capable | Done |
| `widgets/` | Android (Glance) and iOS (WidgetKit) widgets, clients of the same API | Plan only |
| `backend/app/plugins/routines/` | Things the brain does on a schedule; plain data pulls with no AI | Done |
| `backend/app/plugins/telegram/` | Ask and capture from a Telegram chat | Done |
| `backend/app/plugins/mail/` | Bank payment emails become Money expenses (IMAP, read-only) | Done |
| `backend/app/plugins/writing/` | Writing from your own notes, for the Obsidian Writing Support plugin | Done |
| `docker-compose.yml` | Backend + dashboard for Docker (Docker Desktop, OrbStack or Docker Engine) | Done |

### Pluggable LLM

`LLM_PROVIDER=anthropic` uses Claude through the official Anthropic SDK (default model `claude-opus-5-6`, adaptive thinking, server-side refusal fallback on). `LLM_PROVIDER=openai_compat` talks to any OpenAI-style `/chat/completions` server, which covers OpenAI, OpenRouter and local models through Ollama or LM Studio. Both run the same tools and memory. Adding another provider means one file implementing `Provider.run`.

Two tiers: the provider above is the **frontier** tier, and `LLM_LOCAL_MODEL` adds an optional **local** tier for easy jobs. `LLM_LOCAL_PROVIDER` picks Ollama (native `/api/chat`, so each request sets the context length and can turn thinking off), `anthropic` (a cheaper Claude such as Haiku) or `openai_compat` (any OpenAI-style host); all three run strict. `brain.chat` and `brain.write` take a `task` name and a suggested `tier`; plugins mark easy jobs (capture filing, the brief, the money review) as local, and `LLM_ROUTES` overrides per task. The local provider is strict: a failed or unknown tool call, an empty reply or an error raises, and the job reruns on the frontier with a note listing tool calls that already succeeded. `LLM_MIDDLE_MODELS` adds rungs between the two, so the tiers become a ladder (local, middle, frontier) that `routing.plan` lists deterministically; a job climbs one rung at a time. Every rung below the frontier is strict and gets an `escalate` tool, and identical tool calls from a lower rung are answered from the saved result instead of running again.

The brain runs its own tool loop on the Messages API rather than a hosted agent service, because its tools and memory live in this stack (SQLite on the owner's machine) and it has to work with non-Claude models too.

### API notes found while building

- **Capacities API v1 is much richer than the old beta.** It can now read full object content (`GET /object`, `GET /object/markdown`), create any object type (`POST /object`, `POST /object/markdown`), list by type/tag/collection/time, and search. The old limits (daily note, weblinks and title lookup only) no longer apply. Rate limits are about 30 calls/minute per endpoint, with a 10,000-object creation quota. Tokens are per space.
- **Notion API version 2026-12-01** queries go through data sources, and query results only include the title unless `filter_properties` names the other properties. The connector handles both.
- **Google Calendar** uses a standard OAuth web flow. The refresh token lives in the backend, so the dashboard can use a different Google account from the phone.

### Security

- Secrets live in `.env` (gitignored); `.env.example` documents each one.
- `API_TOKEN` protects the API with a bearer token. Set it before other devices can reach the stack.
- The ports listen on this computer only (`BIND_ADDRESS=127.0.0.1`). Other devices come in through Tailscale Serve over HTTPS ([remote-access.md](remote-access.md)), so nothing is exposed to the internet.
- The MCP server for Claude apps is off until `MCP_ENABLED=true`, always needs a token, and refuses calls from web pages ([claude-apps.md](claude-apps.md)).

## Candidate features to walk through

Each feature below would ship as its own plugin. Grouped so we can pick an order. Effort is a rough guess: S is under a day, M a few days, L a week or more.

### Money
| # | Feature | Effort |
|---|---|---|
| M1 | **Money plugin**: month view of spending by category, salary, bills/loans unpaid by 15th/30th, latest utilities, quick expense entry, tick bills paid | Done |
| M2 | **Bill reminders** around the 15th/30th for unpaid bills (notification, optional calendar event) | Done |
| M3 | Expense from a receipt photo or payment-app screenshot (the LLM reads amount, merchant, payment method) | Done (via capture) |
| M4 | Month-end review: spending vs last month and vs salary, written to Capacities | Done |
| M5 | Utility trend: kWh, cubic metres and fuel litres over time from the Consumption Tracker | Done |

### Capture
| # | Feature | Effort |
|---|---|---|
| C1 | **Smart capture box**: one input on dashboard and widget; the brain routes to calendar, Notion or Capacities and says where it went | Done (dashboard; widget later) |
| C2 | Voice capture from the widget (speech-to-text, then C1) | Dashboard mic done; widget later |
| C3 | Share-sheet target on Android: share a link or text into Noggin | M |
| C4 | Email/forward-to-KMS address that turns emails into notes or tasks | L |

### Recall and understanding
| # | Feature | Effort |
|---|---|---|
| R1 | Semantic memory: embeddings over memories, activity and synced notes, so "that thing about remittance fees" finds it without exact words | Done |
| R2 | **Nightly sync** of Capacities and Notion into a local index, so the brain answers without hitting rate limits and can search everything | Done |
| R3 | Auto-memory: after each chat, the brain proposes memories and you approve them on the Memory tab | Done |
| R4 | People graph: one view per person merging Capacities person pages, calendar events with them and Notion items | M |

### Planning and review
| # | Feature | Effort |
|---|---|---|
| P1 | **Morning brief** written to the Capacities daily note, the dashboard and notifications | Done |
| P2 | Weekly review page (done, captured, open loops, next week) | M |
| P3 | Meeting prep briefs before events with known people | M |
| P4 | Time-blocking: turn Notion tasks into calendar blocks around existing events, respecting stated preferences | M |

### Dashboard
| # | Feature | Effort |
|---|---|---|
| D1 | **Today view**: agenda, due tasks, bills due and today's daily note side by side | Done |
| D2 | Edit and complete Notion rows inline (status, dates) | Done |
| D3 | Streaming chat replies and visible tool progress | Done |
| D4 | Mobile-friendly layout as a PWA (could stand in for the iOS widget) | Done, with offline mode |

### Built-ins: calendar, tasks, notes and tables
Noggin gets its own calendar, tasks, notes and tables, with Google Calendar, Todoist, Notion, Capacities and Obsidian as connectors that sync into them, so turning a service off keeps the feature. The full plan, with the most common uses of each service, is in [built-ins.md](built-ins.md).

| # | Feature | Effort |
|---|---|---|
| B0 | **Extra plugins**: anyone can write a plugin and share it; it goes in `extra-plugins/<id>/` and loads like a built-in one | Done |
| B1 | Sync contract in the core: connectors pull and push items into a built-in, with conflicts listed (done: core/twoway.py, Todoist with tasks) | M |
| B2 | Tables built-in (Notion parity: typed columns, table/board/calendar views, totals). Money already works without Notion (its own store, Notion optional) | L |
| B3 | Tasks built-in (Todoist parity: quick add, recurring, projects, labels, reminders, filters), shown on the calendar; Todoist as a connector. Replaces the "Todoist on Google Calendar" backlog item | Part 1 done (Tasks plugin); calendar view to come |
| B4 | Calendar built-in (Google parity: views, recurring events, reminders), Google Calendar and iCal feeds as connectors | Built-in done; two-way Google sync to come |
| B5 | Notes as home for writing: daily note, note types, tags, saved links in Markdown; Capacities as a connector | M |
| B6 | The brain across the four: links, one search, "make this a task", weekly review and time-blocking on the built-ins | M |
| B7 | Extra plugins: manifest, install from a URL, a Plugins page (done); next: a list of community plugins | M |
| B8 | Import and export: Todoist and Notion CSV, iCal, Markdown | S each |

### Platform
| # | Feature | Effort |
|---|---|---|
| X1 | Android widget calling this API (from the widgets plan) | L |
| X2 | Reach the stack from the phone outside home (Tailscale or Cloudflare Tunnel) | Done (Tailscale Serve) |
| X3 | **Scheduler**: daily plugin jobs inside the backend (used by M2, P1) | Done |
| X4 | Backups of the SQLite volume | Done |
| X5 | Expose the brain's tools as an MCP server, so Claude apps can use the same memory | Done |

### Brain habits
Ideas borrowed from personal AI agents: the brain acts on its own more, so it also needs to be safe to let it.

| # | Feature | Effort |
|---|---|---|
| A1 | Self-written skills: the brain saves a procedure it worked out (such as a weekly review) as a named skill, and reuses it next time | Done |
| A2 | Scheduled routines: ask the brain to do something on a schedule ("every Sunday evening, plan my week") | Done |
| A3 | Capture from chat apps: send the brain a message from a chat app (such as Telegram) and it files it like the capture box | Done (Telegram) |
| A4 | Voice: voice memos as captures, and the morning brief read aloud | M |
| A5 | A persona file per space: standing instructions and tone for the brain, kept apart from memories | S |
| A6 | Search past chats by meaning, so "what did we decide about the car" finds the chat | S |
| A7 | Backup model providers and keys, used when the main one is down or rate-limited | M |
| A8 | The brain asks before deleting or changing many things at once, and every change it makes can be undone | Done |

Done so far: M1 to M5, C1, C2 (dashboard mic), R1 to R3, P1, D1 to D4, X2 to X5, B0, part of B3, B1, A1, A2, A3, A8. Still open: C2 on the widget, C3, C4, R4, P2 to P4, X1, B2 to B8 (part of B7 done: the Plugins tab and install command), and A4 to A7. Suggested next: the Android widget (**X1**).
