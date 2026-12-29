---
name: add-plugin
description: Add a new source or feature to this Noggin as a plugin (backend tools and routes, optional dashboard tab, settings, tests, docs). Use when asked to connect a new app or service or add a feature.
---

# Add a plugin

Read `AGENTS.md` and `docs/plugins.md` first. A feature never goes in the core.

1. **Pick an id**: lowercase, short, the URL prefix and folder name (`weather`, `todoist`). Check `python3 scripts/kms_plugins.py list` for one that already covers it; extending an existing plugin may be the better fit.
2. **Scaffold**:
   ```sh
   python3 scripts/kms_plugins.py new <id> --name "Name" --description "One line." [--requires notion] [--no-ui]
   ```
   This creates `backend/app/plugins/<id>/` (`__init__.py`, `settings.py`, `routes.py`, `tools.py`), `backend/tests/test_<id>.py`, a dashboard tab in `dashboard/src/plugins/<id>/`, and a tagged block in `.env.example`.
   For a plugin the owner wants to share as its own repository, or keep out of this repo's code, add `--extra`: everything goes in `extra-plugins/<id>/` (tab in `dashboard/`, tests in `tests/`, a README listing its settings instead of an `.env.example` block). See docs/plugins.md, "Extra plugins".
3. **Outside service**: read its current API docs, then write `client.py` with httpx. Settings come from `settings.py` (`<ID>_*` in `.env`). Raise `ConnectorError` when it isn't configured or the service fails. `status()` returns `needs_setup` with the exact setting to fill in. Give every setting a plain-word entry in `EXPLAIN` in `settings.py` (label, what it does and when to change it, an example, where to get a key), so the Settings tab reads for a newcomer (docs/plugins.md, "Settings and the Settings tab").
4. **Brain tools** in `tools.py`: names start with the id, descriptions say when to use them, inputs are a JSON schema (`obj_schema`). Return small JSON. Mark tools that change something with `effect="write"` or `effect="delete"`, and give `before=` and `undo=` where the source allows a way back (see docs/plugins.md, "Changes, confirmation and undo").
5. **Filing rules**: if the brain or capture box should put things here, add `guidance=["<kind of item>: <tool>."]` to the `Plugin(...)`. Add `context=` for a line of state the brain should always see (e.g. names of the owner's lists).
6. **Jobs** (optional): `jobs=[Job("<id>-something", "What it does", "07:00", handler)]`; handlers return a one-line result.
7. **Other plugins**: a hard dependency goes in `requires=[...]`. An optional one: import inside a function after `if plugin_ready("<other>"):`. In the dashboard, `.catch()` calls to another plugin's API.
8. **Dashboard tab**: `Panel.jsx` receives `{ version, onChange }`. In `index.js` set `label`, `order`, an `icon` (an SVG path on a 24x24 grid) and one or two `examples` for the brain chat.
9. **Docs**: a section in `docs/setup.md` between `<!-- plugin: <id> -->` and `<!-- /plugin: <id> -->` (keys, where to get them, "Try it"); rows in `docs/api.md` using `/api/<id>/...`; a row in the plugin table of `docs/features.md` named ``**Name** (`<id>`)``; a line under **Unreleased** in `CHANGELOG.md`. A doc that belongs only to this plugin carries `[plugin: <id>]` in its first five lines.
10. **Tests** in `backend/tests/test_<id>*.py`: mock the outside service (monkeypatch the client); never call the real one.
11. **Verify**: `python3 scripts/kms_plugins.py check`, `cd backend && pytest`, `cd dashboard && npm run build`.

No real tokens, ids, names or URLs in any tracked file: those go in `.env`.
