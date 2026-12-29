---
name: remove-plugin
description: Remove a plugin from this Noggin cleanly (code, dashboard tab, settings, docs, tests) and tidy what still mentions it. Use when the owner doesn't use a source or feature.
---

# Remove a plugin

1. **See what depends on it**: `python3 scripts/kms_plugins.py list`. "needed by" plugins go too (`--cascade`); "uses when set up" plugins keep working without it.
2. **Preview**: `python3 scripts/kms_plugins.py remove <id>` prints what it will delete and edit. Tell the owner if it takes other plugins with it.
3. **Do it**: `python3 scripts/kms_plugins.py remove <id> [--cascade] --yes`. It deletes the backend and dashboard folders, the plugin's own tests and tagged files, its `.env.example` block, tagged `docs/setup.md` sections, its rows in `docs/api.md` and `docs/features.md`, and adds a CHANGELOG line.
4. **Tidy**: go through the "Still mentioned" list it prints. Fix prose in README, `docs/features.md`, `docs/faq.md`, `docs/setup.md` (the table at the top, "How capture decides"), `docs/design.md`; remove `if plugin_ready("<id>")` blocks in other plugins and settings that only fed them (e.g. `BRIEF_TO_CAPACITIES`); edit tests listed as "also cover other plugins". Many hits are ordinary words ("money", "notes") and need no change. Leave old CHANGELOG entries alone.
5. **Verify**: `python3 scripts/kms_plugins.py check`, `cd backend && pytest`, `cd dashboard && npm run build`.
6. The owner's `.env` may still hold the plugin's settings; they are ignored, and the owner can delete them.

Only want it off for now? Don't remove it: set `PLUGINS=` in `.env` to the ids to keep.
