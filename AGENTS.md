# AGENTS.md

Instructions for coding agents (Claude Code, Codex, Cursor, Copilot, Gemini and others) working in this repository. People are welcome to read it too. `CLAUDE.md` points here.

## What this is

**Noggin**, a self-hosted personal knowledge management system (KMS): a FastAPI backend with an LLM "brain" (tools + long-term memory in SQLite), a React dashboard, and later phone widgets. Everything beyond the brain and memory is a **plugin**, so the project is meant to be forked and reshaped: an owner keeps the plugins for the tools they use, removes the rest, and adds their own.

If you were asked to **adopt, fork, set up or tailor** this Noggin for someone, follow the `adopt-kms` skill in [.agents/skills/adopt-kms/SKILL.md](.agents/skills/adopt-kms/SKILL.md). To add or remove one plugin, use `add-plugin` or `remove-plugin` in the same folder. To prepare the monthly release, use `release`. They work as plain checklists in any tool.

## Map

```
backend/app/core/          brain (LLM + tool loop, providers), memory and activity log (db.py), plugin
                           contract and registry (plugin.py), scheduler, notifications, settings
backend/app/plugins/<id>/  one folder per plugin: __init__.py exposes `plugin = Plugin(...)`
backend/tests/             pytest; core tests + test_<plugin id>*.py per plugin
dashboard/src/core/        app shell pieces: brain chat, memory, schedule, API client, icons
dashboard/src/plugins/<id>/ the plugin's tab: index.js (id, label, order, Panel, icon, examples)
extra-plugins/<id>/        plugins from other people (gitignored): same contract, one folder each (docs/plugins.md)
scripts/kms_plugins.py     list / check / new / install / remove plugins (standard library only)
scripts/kms_release.py     next / prepare / notes / check a monthly release (standard library only)
scripts/update.sh          the owner's update: newest release, one release, or main
docs/                      index in docs/README.md; getting-started.md, features.md, setup.md (keys, step by step),
                           architecture.md, plugins.md (plugin guide), api.md (routes), faq.md, design.md, ...
widgets/                   phone widget plans
```

`python3 scripts/kms_plugins.py list` prints every installed plugin with its dependencies, settings prefix and brain tools. Read that before reading code.

## Commands

| What | Command |
|---|---|
| Plugin rules (run after any plugin change) | `python3 scripts/kms_plugins.py check` |
| Version files agree | `python3 scripts/kms_release.py check` |
| Backend tests | `cd backend && pip install -r requirements.txt -r requirements-dev.txt && pytest` |
| Dashboard build | `cd dashboard && npm ci && npm run build` |
| Run everything | `cp .env.example .env` then `docker compose up -d --build` (dashboard on :8080) |
| Backend alone | `cd backend && DATA_DIR=./data ALLOW_NO_PASSWORD=true uvicorn app.main:app --reload` |
| Dashboard alone | `cd dashboard && npm run dev` (proxies /api to :8000) |

All three checks (plugin check, pytest, dashboard build) must pass before you finish. CI runs the same.

## Rules

1. **Features are plugins.** New sources and features go in `backend/app/plugins/<id>/` and, with a UI, `dashboard/src/plugins/<id>/`. Change the core only for something every plugin needs, and keep it generic.
2. **The core never names a plugin.** No imports of `app.plugins.*` in `backend/app/core/` or `main.py`, and no plugin ids in `dashboard/src/core/` or `App.jsx`. Plugins bring their own tools, routes, jobs, context, filing rules (`guidance`), icon and example questions. `check` enforces this.
3. **Every plugin can be deleted.** A plugin that needs another lists it in `requires=[...]` (it is dropped when that one is missing). A plugin that only *uses* another when available imports it inside a function after `if plugin_ready("<id>"):`. A dashboard panel that calls another plugin's API must `.catch()` the error. Plugin tests live in `backend/tests/test_<id>*.py`; a test file that imports a missing plugin is skipped by `conftest.py`. Core tests never import plugins.
4. **Tag what belongs to a plugin** so `kms_plugins.py remove` can take it out: settings in `.env.example` under a header `# --- <Name> plugin --- [plugin: <id>]`; setup docs between `<!-- plugin: <id> -->` and `<!-- /plugin: <id> -->`; a whole file that belongs to a plugin carries `[plugin: <id>]` in its first five lines (see `docs/money.md`).
5. **No personal data in tracked files.** Names, database ids, folder paths, calendar or feed URLs, tokens and account numbers go in `.env` or `docker-compose.override.yml` (both gitignored). Code and prompts refer to the owner through `OWNER_NAME` and to money through `CURRENCY` and `LOCALE`. Examples in docs and tests use made-up data. Never commit `.env`.
6. **Record changes.** Add a line under **Unreleased** in `CHANGELOG.md` for anything a user would notice; never edit a released section or the version by hand (`scripts/kms_release.py` does both; docs/releases.md). When the owner must do something after updating (a renamed setting or tool), say so in the line. Update `docs/setup.md` and `.env.example` when a setting or setup step changes, `docs/api.md` when a route changes (a row in its section; a plugin's section sits between `<!-- plugin: <id> -->` marks), and the plugin table in `docs/features.md` when a plugin is added or removed.
7. **Times are local.** Use `core.config.local_today()` for "today"; the container runs in UTC and `TIMEZONE` is the owner's.
8. **Prompts are plain text with `{owner}` and `{currency}`**, filled by `core.config.personalize`. The brain's "Where things go" list is built from the loaded plugins' `guidance`; don't hard-code routing in the core or in the capture plugin.

## Conventions

- Backend: Python 3.13, FastAPI, pydantic-settings (one `settings.py` per plugin with its own `env_prefix`, read through `core.spaces.per_space` so each space has its own copy; see docs/plugins.md, "Spaces"), httpx for outside APIs through `core.http.client(...)`, which keeps connections open between calls. Slow file or CPU work in an async tool or route goes through `asyncio.to_thread`, so other calls carry on. Raise `core.errors.ConnectorError` for "not configured" and upstream failures. Log adds and changes with `core.db.log_activity(...)`; tell the owner something with `core.db.notify(...)`.
- Brain tool names are unique across plugins and start with the plugin id where possible (`money_add_expense`).
- Dashboard: React 19 + Vite, no UI library, styles in `src/styles.css`. Panels receive `{ version, onChange }`; call `onChange()` after adding something.
- Writing (UI text, docs, prompts): short, plain sentences in the second person; say what to do and what happens.
- Naming: anything a person reads says **Noggin** ("kept in Noggin", "Noggin's database"); the brain chat may speak as Noggin in the first person. Technical names keep `kms` so installs keep working: the `kms-data` volume, `X-KMS-*` headers, `scripts/kms_*.py`, the `kms` MCP server, `kms.*` localStorage keys, `kms-plugin.json`. Don't rename those.
- Keep commits small and describe the user-visible change.

## Where to look

- Releases, versions and updating: [docs/releases.md](docs/releases.md).
- Plugin contract and every field: [docs/plugins.md](docs/plugins.md) and `backend/app/core/plugin.py`.
- Keys and setup steps per plugin: [docs/setup.md](docs/setup.md).
- Product ideas and the feature list: [docs/design.md](docs/design.md).
- The plan for a built-in calendar, tasks, notes and tables with services as connectors: [docs/built-ins.md](docs/built-ins.md).
