---
name: release
description: Prepare this month's Noggin release: close Unreleased in CHANGELOG.md into a version, sweep the docs to match the code, run the checks and open a release pull request. Use when asked to cut, prepare or ship a release.
---

# Prepare a release

Releases are monthly and named `YEAR.MONTH.PATCH` (docs/releases.md). Merging the release pull request is what releases it: `.github/workflows/release.yml` tags it, builds the images and publishes the GitHub release. You only prepare the pull request; never push a tag or a release yourself.

1. **Start from the newest main**: `git fetch origin main && git checkout -b release-$(python3 scripts/kms_release.py next) origin/main`. Use the branch name your environment requires, if it gives one.
2. **Anything to release?** Read `## [Unreleased]` in CHANGELOG.md. If it's empty, stop and say there's nothing to release this month.
3. **Close it**: `python3 scripts/kms_release.py prepare` (or `prepare <version>` for a patch). It moves Unreleased into `## [<version>] - <date>` and sets the version in `backend/app/core/version.py`, `dashboard/package.json` and `dashboard/package-lock.json`.
4. **Edit the new section** so an owner can read it:
   - Start with a short introduction in plain words: one sentence on what this release is about and up to four bullets on the biggest changes. If Unreleased already starts with one, keep it and check it's still true. Use full `https://` links, because the text is also the GitHub release page.
   - Put `### Before you update` next, listing what the owner must do: settings renamed or removed (old name -> new name), brain tools renamed (routines that call them), a new `docker compose` step, plugin contract changes that break extra plugins. Find these under Changed and Removed and by searching the section for "renamed", "now", "gone", "instead". Leave it out when there's nothing.
   - Merge entries that describe the same feature across several pull requests into one, keeping the newest behaviour. Keep Added, Changed, Removed, Fixed in that order. Don't rewrite history: entries stay true to what shipped.
5. **Sweep the docs** against the code as it is now. For each, fix what's out of date; don't add new material:
   - `README.md` and `docs/features.md`: the feature list and plugin table; `docs/api.md`: the routes, checked against the code (`grep -rn "@router\.\(get\|post\|put\|delete\|patch\)\|@app\.\(get\|post\|put\|delete\)" backend/app`).
   - `.env.example` and `docs/setup.md`: every setting in `backend/app/core/config.py` and `backend/app/plugins/*/settings.py` that an owner sets is in both, with the same default; renamed ones use the new name.
   - `docs/plugins.md`: every `Plugin(...)` field in `backend/app/core/plugin.py` is described.
   - `docs/design.md`: the status of each feature (built, planned) matches what's merged.
   - `AGENTS.md`, `CONTRIBUTING.md`, `docs/releases.md`: commands and paths still exist.
   - `python3 scripts/kms_plugins.py list` agrees with what the docs say each plugin does.
6. **Security check**: `cd dashboard && npm audit --omit=dev` and `pip-audit -r backend/requirements.txt` (if installed) show no known vulnerabilities; fix or note any. Raise the pinned `cloudflare/cloudflared` image in `docker-compose.yml` to the newest version on Docker Hub.
7. **No personal data**: `git diff origin/main` has no names, ids, paths, URLs or tokens (AGENTS.md, rule 5).
8. **Walk a new install.** Tests don't cover the dashboard, and the bugs that reach owners sit between the parts. Start the backend with an empty `DATA_DIR`, no keys and no `API_TOKEN` (docs/setup.md, "Backend alone"), run `npm run dev`, and with a headless browser (or by hand):
   - Go through the setup guide from the setup code to **Open Noggin**. Type a value into a pick-list box (the model name) and click Save at once: it must be saved.
   - With nothing connected, `/health` shows tasks, notes, money, capture and the brain's own plugins as `ready`, and the brain's tool list (`GET /api/mcp/status` with MCP on) has no tools from plugins that need setup.
   - Do the "Try it" lines from docs/getting-started.md, then add, edit, tick and delete something in each tab, and confirm and undo one brain delete. A model isn't needed: a small scripted OpenAI-style server that returns tool calls is enough.
   - Open every tab at 1440, 1180 and 390 pixels wide, light and dark: no console errors, nothing wider than the page, no status or error text that blames the owner for an app they never connected.
   - Remove each plugin in a copy of the repo (`kms_plugins.py remove <id> --yes`, with `--cascade` for one others require) and run check, pytest and the build; then remove all of them at once.
   - Look at the screenshots in `docs/images/`: the name, layout and tabs match the app as it is. Retake them from a seeded demo install with made-up data if not.
9. **Check**: `python3 scripts/kms_release.py check`, `python3 scripts/kms_plugins.py check`, `cd backend && pytest`, `cd dashboard && npm ci && npm run build`. All must pass.
10. **Open the pull request** titled `Release <version>`. In the body: the version, the Before you update list (or "nothing to do"), a short summary of the biggest changes, which docs you changed in the sweep, and that merging it publishes the release and the images. For the first public release, add that the owner must then make the two images public (docs/releases.md, "The public repository").

If open pull requests are about to merge, say which ones in the body; they'll go in next month's release unless the owner merges them first and asks you to run `prepare` again on a fresh branch.
