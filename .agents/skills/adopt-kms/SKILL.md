---
name: adopt-kms
description: Tailor this Noggin fork to a new owner. Interview them about the tools they use, keep or remove plugins to match, plan new ones, and write their .env. Use when asked to adopt, fork, set up or personalise this Noggin.
---

# Adopt this Noggin for a new owner

Goal: a fork that fits one person's tools and habits, with every plugin they don't use removed and the rest configured, and nothing personal committed. Read `AGENTS.md` first.

## 1. See what's here

Run `python3 scripts/kms_plugins.py list` and `python3 scripts/kms_plugins.py check`. Note each plugin's `requires` (hard dependencies) and "uses when set up" (optional ones).

## 2. Interview the owner

Ask in one short message, then follow up only where an answer is unclear. Offer the likely answers so they can reply quickly. Cover:

1. **Name, time zone, currency, locale** (for `OWNER_NAME`, `TIMEZONE`, `CURRENCY`, `LOCALE`).
2. **Brain**: Claude (an Anthropic API key) or another model through an OpenAI-style API, such as local Ollama.
3. **Calendar**: Noggin's own (nothing to set up), Google Calendar beside it, iCal links (Outlook, iCloud, holidays), or none. Something else, such as CalDAV or Microsoft Graph, would be a new plugin.
4. **Notes**: Capacities, Obsidian or other Markdown folders, Notion pages, or something else (Logseq, Apple Notes, Bear...).
5. **Structured trackers**: Notion databases? Which ones?
6. **Money**: do they track spending, salary and bills? Where? The money plugin keeps its data in Noggin by default (nothing to set up), or in Notion trackers laid out as in `docs/money.md` (`MONEY_STORE`); another app needs a change to money's `store.py`.
7. **Daily rhythm**: a morning brief (when, and where it should be written), bill reminders (which days), a month-end review.
8. **Capture**: one box for text, photos and voice that the brain files away. Where should "anything else" go by default?
9. **Devices**: will they open it from a phone (see `docs/remote-access.md`)?

## 3. Propose a plan, then wait for a yes

Write a short table: plugin, keep / remove / new, and why, plus the settings each kept plugin needs. Say what removing a plugin also removes (`remove <id>` without `--yes` prints it). Removing is easy to undo with git, but confirm the plan before changing files.

## 4. Remove what they don't use

```sh
python3 scripts/kms_plugins.py remove <id> [<id> ...] [--cascade] --yes
```

Then work through the "Still mentioned" list it prints: README's feature table, `docs/features.md`, `docs/faq.md`, `docs/setup.md` (the "Setup" table at the top and "How capture decides" at the bottom), `docs/design.md`, comments, and optional uses in other plugins (`if plugin_ready("<id>")` blocks can go). Leave old CHANGELOG entries alone.

## 5. Add what's missing

For each new tool, follow `.agents/skills/add-plugin/SKILL.md`. Look up the service's current API docs before writing a client; APIs change.

## 6. Configure

- Copy `.env.example` to `.env` and fill in what the owner gave you. Never commit `.env`; put no real values in `.env.example`.
- Notes: if the notes plugin is kept, set `NOTES_LIBRARY_PATH` in `.env` to the folder that holds the owner's notes (default `./notes`); they pick folders in Notes > Folders. Only a folder outside it goes in `docker-compose.override.yml` (gitignored), with `scripts/add-notes-folder.sh`.
- Ports: if 8080 or 8000 is taken, set `DASHBOARD_PORT` / `BACKEND_PORT` and the matching URLs.

## 7. Make it theirs, generically

Adjust wording, example questions (`examples` in `dashboard/src/plugins/<id>/index.js`), filing rules (`guidance` in each backend plugin) and defaults to the owner's habits, but keep names, ids, paths and account details in `.env`. If the fork may be shared, keep examples made up.

## 8. Verify and record

- `python3 scripts/kms_plugins.py check`
- `cd backend && pytest`
- `cd dashboard && npm run build`
- Add the changes under **Unreleased** in `CHANGELOG.md`, and update `docs/api.md` and the plugin table in `docs/features.md` for added plugins.
- If Docker is available: `docker compose up -d --build`, open the dashboard and walk through `docs/setup.md`'s "Try it" steps for each kept plugin.

Finish with a short summary for the owner: what was kept, removed and added, which keys they still need to fill in, and the first thing to try.
