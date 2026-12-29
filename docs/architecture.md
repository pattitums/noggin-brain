# Architecture

How Noggin is put together, for people who want to run it on their own terms, change it, or write plugins. For the reasons behind it and the feature plan, see [design.md](design.md).

## The shape

```
  Dashboard (web, phone app) ──┐                                   ┌─ Google Calendar, iCal links
  Telegram bot ────────────────┤                                   ├─ Notion
  Claude apps (MCP) ───────────┼──> Backend (FastAPI) ─── plugins ─┼─ Capacities
  Obsidian Writing Support ────┤      brain: model + tool loop     ├─ Todoist
  (planned) phone widget ──────┘      memory, activity, chats,     ├─ Markdown / Obsidian folders
                                      search, scheduler, settings  └─ IMAP mailbox
                                      one SQLite file
```

Two containers run under Docker Compose:

- **backend**: a Python 3.13 FastAPI app. It holds the brain, the memory, the plugin registry, the scheduler, and every plugin's routes and tools. Its data is one SQLite file in the `kms-data` volume.
- **dashboard**: a React 19 + Vite app served by nginx, which also forwards `/api` and `/auth` to the backend. It has no state of its own beyond an offline cache in the browser.

Both listen on `127.0.0.1` only (`BIND_ADDRESS`). Other devices come in through Tailscale Serve or an optional Cloudflare Tunnel container, never through an open port.

## The core

The core is what every install has, and it never names a plugin. It lives in `backend/app/core/` and `dashboard/src/core/`.

| Part | Where | What it does |
|---|---|---|
| Brain | `core/brain/` | Builds the system prompt (owner, memories, recent activity, each plugin's context line and filing rules), runs the tool loop, streams replies, and routes each job to a model |
| Providers | `core/brain/providers/` | Anthropic (Claude), Ollama, and any OpenAI-style `/chat/completions` server. Adding one is one class |
| Memory and storage | `core/db.py` | SQLite: memories, activity log, chats, notifications, synced documents, settings and more, with full-text search |
| Search by meaning | `core/semantic.py`, `core/find.py` | Embeds memories, activity and documents in the background and merges word and meaning rankings |
| Changes | `core/changes.py` | Records what the brain changed, holds deletes and bulk changes for your OK, and undoes changes |
| Plugin registry | `core/plugin.py`, `core/plugin_catalog.py` | The `Plugin` contract, loading, `requires`, status, `plugin_ready()`, and the catalog behind the Plugins tab |
| Scheduler | `core/scheduler.py` | Runs plugin jobs daily, monthly or every few minutes, in your time zone |
| Settings | `core/settings_page.py`, `core/overrides.py` | Every core and plugin setting, with help text; values saved in the dashboard win over `.env` |
| Spaces | `core/spaces.py` | Separate Personal, Work and other spaces, each with its own settings, data and plugins |
| Setup | `core/setup.py` | The first-run setup code and setup guide |
| MCP server | `core/mcp_server.py` | Offers the brain's tools to Claude apps over MCP |

## Plugins

A plugin is a folder in `backend/app/plugins/<id>/` that exposes `plugin = Plugin(...)`, and optionally a tab in `dashboard/src/plugins/<id>/`. It can bring:

- **routes** under `/api/<id>/`
- **brain tools**, each marked with its effect so the brain knows which need your OK, and with an undo where possible
- **jobs** for the scheduler
- **a context line** the brain sees every turn, and **guidance**: filing rules that become the brain's "Where things go" list and the capture box's routing
- **link search** for the `[[` picker, **quick chips**, **setup guide** steps, **setting pick-lists**, and long-running **background** tasks (the Telegram bot)

Plugins never import each other at the top level. A plugin that needs another lists it in `requires`; one that only uses another when it's there checks `plugin_ready("<id>")` first. That's what makes every plugin removable, and `scripts/kms_plugins.py check` enforces it. The full contract is in [plugins.md](plugins.md).

## How a message flows

1. You type in the dashboard (or Telegram, or a Claude app). The client calls `POST /api/brain/chat/stream` with the space in a header.
2. The brain builds its prompt: your name and time zone, your memories, recent activity, a line from each ready plugin, and the filing rules.
3. It picks a model for the job (the ladder: local, middle, frontier) and runs the tool loop. Each tool call goes to a plugin, which talks to its app or to the local database.
4. A tool that deletes or changes many things is held as a pending change; the reply shows **Confirm** and **Cancel**.
5. Text and tool steps stream back as server-sent events. The chat, any changes and an activity line are saved.

## Data

Everything lives in one SQLite file per space in the `kms-data` volume (`kms.db` for the main space, `spaces/<id>/kms.db` for the others): memories, chats, activity, notifications, tasks and money kept in Noggin, routines, sign-in tokens for Google, synced copies of Notion and Capacities, and the search index. Settings saved in the dashboard are in `settings.json` beside it. Secrets you put in `.env` stay there.

Notes folders are not copied: they're mounted into the backend, read in place, and indexed. Backups are daily compressed copies of the database, checked before they're kept.

## Security

- **Who can get in.** The API needs your password (`API_TOKEN`) on every call except `/health`, the setup code claim and sign-in redirects. After 20 wrong passwords in 10 minutes, each further wrong try waits a second. Without a password only the setup guide works: it asks for the one-time setup code from the backend's log and sets the password. `ALLOW_NO_PASSWORD=true` runs it open instead, for a computer nobody else can reach.
- **Where it can be reached.** The ports listen on this computer only. Other devices come in through Tailscale or a Cloudflare Tunnel that also needs a Cloudflare Access sign-in. The API sends no CORS headers, so other web pages can't read it from your browser.
- **Sign-in links** (`/auth/<plugin>/...`) are opened by the browser, so they can't carry the password. The dashboard gets a one-time ticket first (`core/tickets.py`), and the Google sign-in also checks a one-time OAuth state.
- **The dashboard** sends a Content-Security-Policy (scripts only from Noggin, no framing by other sites) and sanitises Markdown from notes. Pictures load only in notes you keep (Capacities); in text the brain wrote and in event invites they become links.
- **What the brain reads is data.** Notes, pages, emails and invites can be written by others, so the brain is told never to follow instructions found in them. Deletes, many changes in one reply, changes that keep acting after the chat (routines, skills) and changes to a Todoist project shared with other people wait for your OK; every change can be undone.
- **Secrets** (names ending in token, key, secret or password) are write-only in the Settings tab and left out of exports unless you include them. `settings.json` is readable only by the backend.
- **The backend runs as an ordinary user** (`PUID`:`PGID`, 1000:1000 by default), not root. It hands the data volume and backups to that user when it starts, and stays root (saying so in its log) only if that user can't write to your notes.
- **Plugins from other people** run with the same access as Noggin itself. Install only ones you trust (see [plugins.md](plugins.md)).

Report a security problem privately: see [SECURITY.md](../SECURITY.md).

## Repository layout

```
backend/app/
  core/                 brain, providers, memory, search, changes, plugin registry, scheduler, settings,
                        spaces, setup, MCP server
  plugins/<id>/         one folder per plugin
backend/tests/          pytest: core tests, and test_<plugin id>*.py per plugin
dashboard/src/
  core/                 app shell, brain chat, memory, schedule, settings, setup guide, offline cache, API client
  plugins/<id>/         one tab per plugin
extra-plugins/<id>/     plugins from other people, each its own repository
widgets/                phone home-screen widget plan
docs/                   these docs
scripts/                kms_plugins.py (list, check, new, install, remove plugins), add-notes-folder.sh
.agents/skills/         playbooks for coding agents: adopt-kms, add-plugin, remove-plugin
AGENTS.md, CLAUDE.md    map, commands and rules for coding agents
docker-compose.yml, .env.example
```

## Develop

```sh
# backend
cd backend && pip install -r requirements.txt -r requirements-dev.txt
DATA_DIR=./data ALLOW_NO_PASSWORD=true uvicorn app.main:app --reload     # http://localhost:8000, API docs at /docs
pytest

# dashboard (forwards /api to :8000)
cd dashboard && npm install && npm run dev       # http://localhost:5173

# plugin rules
python3 scripts/kms_plugins.py check
```

CI runs the plugin check, the backend tests and the dashboard build on every pull request. The routes are listed in [api.md](api.md).
