# Contributing

Thanks for helping. A few things keep this project easy to work on.

## Feedback, questions and bugs

- **A bug:** open an issue with the **Something isn't working** form. The quickest way is **Send feedback** in the dashboard (Status in the sidebar, or More on a phone), which fills in your version and plugins.
- **A question:** ask in Discussions, Q&A.
- **An idea:** start it in Discussions, Ideas; open an issue with the **Idea or feature request** form once it's clear.
- **A security problem:** report it privately, as [SECURITY.md](SECURITY.md) explains. Never in a public issue.

Issues and discussions are public: leave out tokens, keys, database ids, private links and real names. [docs/feedback.md](docs/feedback.md) explains how it all fits together.

## Run it

```sh
cp .env.example .env            # fill in the keys you have; see docs/setup.md
docker compose up -d --build    # dashboard on http://localhost:8080
```

For backend work without Docker: `cd backend && pip install -r requirements.txt -r requirements-dev.txt && pytest`.
For the dashboard: `cd dashboard && npm install && npm run dev`.

## Add a feature as a plugin

New sources and features go in their own plugin, never in the core: `backend/app/plugins/<id>/` and, if it needs a panel, `dashboard/src/plugins/<id>/`. Read [docs/plugins.md](docs/plugins.md) first; `python3 scripts/kms_plugins.py new <id>` scaffolds one. Every plugin must stay removable, and `python3 scripts/kms_plugins.py check` tells you if it isn't.

## Working with a coding agent

[AGENTS.md](AGENTS.md) holds the map, commands and rules for Claude Code, Codex, Cursor and similar tools (`CLAUDE.md` points to it). The skills in `.agents/skills/` (linked at `.claude/skills/`) walk an agent through adopting Noggin for a new owner, adding a plugin, removing one and preparing a release. If you change a rule here, change it there too.

## Keep personal data out of the repo

This repo is meant to be shared. Anything specific to one person (names, database ids, folder paths, calendar links, tokens) belongs in `.env` or `docker-compose.override.yml`, which are both gitignored. Code and prompts refer to the owner through `OWNER_NAME`, and money through `CURRENCY`. Examples in docs and tests use made-up data.

## Record changes

Add a line under **Unreleased** in [CHANGELOG.md](CHANGELOG.md) for anything a user would notice, and update `docs/setup.md` when a setting or setup step changes. Releases are monthly and close everything under Unreleased into a version ([docs/releases.md](docs/releases.md)), so don't edit released sections or the version yourself. Run `python3 scripts/kms_plugins.py check`, `pytest` in `backend/` and `npm run build` in `dashboard/` before opening a pull request. CI runs the same on every pull request.
