# Noggin: a second brain for everyone

**A second brain you own.** Noggin connects the apps you already keep your life in (your calendar, notes, to-dos and money) and puts an AI assistant in the middle that can read and write all of them and remembers what matters to you. It runs on your own computer or server, and it's free and open source.

Our mission is to **make personal knowledge management available to everyone**: not only to people who can afford another subscription, who have time to design a perfect system, or who can code. You keep the tools you like, add the ones you're missing, and let the assistant do the filing.

![The Noggin dashboard on a computer: a sidebar of sections, the Today view with the morning brief, today's agenda, tasks and inbox, and the brain chat on the right](docs/images/dashboard.png)

## Why Noggin

- **Start from where you are.** Already use Google Calendar, Notion, Capacities, Todoist or a folder of Markdown/Obsidian notes? Noggin connects to them. Don't use any? It has its own calendar, tasks, money tracker and notes, so you can start from nothing.
- **One place to ask and one place to drop things.** Ask "what's on this week, and is anything clashing?" or "how much did I spend on food compared with last month?". Type "dentist Friday 3pm", "lunch 250" or paste a link, and the assistant files it in the right app and tells you where.
- **It remembers.** Tell it once that you don't take meetings before 10, or who your accountant is, and it uses that from then on.
- **Your data stays yours.** Everything is stored in one file on your machine. Nothing is open to the internet unless you choose to open it, and you choose which AI model sees your data, including models that run on your own computer.
- **Make it yours.** Every feature is a plugin you can keep, turn off or delete. A coding agent can reshape the whole thing for you in one conversation (see [Make it yours](#make-it-yours)).

## What you get

| | |
|---|---|
| **Today view** | Your agenda, tasks due, bills due and today's note on one page, with a short morning brief written for you at 07:30 |
| **Brain chat** | Ask across every connected app; replies stream in and show each step it takes. Past chats are saved and searchable |
| **Capture box** | Type, speak, paste a link or drop a receipt photo; the brain files it as an event, task, expense, note, link or memory |
| **Memory** | Facts and preferences the brain keeps, suggested after chats for you to keep or skip, and search by meaning ("who does my taxes" finds "Ana is my accountant") |
| **Calendar** | Your own calendar with month, week and day views, repeating events and reminders. Google Calendar and any number of read-only calendar links (holidays, school, work) can show beside it |
| **Tasks** | A full to-do list (Today, Upcoming, Inbox, projects, priorities, repeats, reminders), kept in Noggin or in Todoist |
| **Notes** | Any number of Markdown or Obsidian folders, with search, backlinks, `[[` links across every app, and editing |
| **Money** | A journal of money in and out, spending by category, bills and loans, utility trends, a month-end review and bill reminders; can read your bank's payment emails |
| **Routines and skills** | "Every Friday at 5pm, sum up my spending": the brain does it on a schedule. "Save that as my weekly review": it does it the same way next time |
| **Spaces** | Keep Work and Personal apart in one install, each with its own apps, memory and chats |
| **Everywhere** | Works on desktop and phone (installable as an app, works offline), from Telegram, and from Claude apps through MCP |
| **Safe by default** | The brain asks before deleting or changing many things at once, every change it makes can be undone, and the database is backed up daily |

The full tour, plugin by plugin, is in [docs/features.md](docs/features.md).

<p>
<img src="docs/images/tasks.png" width="49%" alt="The Tasks tab with Today, Upcoming, Inbox and All, the Follow up and To buy lists, a search box, filters and tasks with priorities and repeats">
<img src="docs/images/routines.png" width="49%" alt="The Routines tab with a weekly spending summary, an overdue tasks list and a paused bills check, and the brain chat beside it">
</p>

![The Calendar tab in week view, with events from two of Noggin's own calendars and tasks shown on their due days](docs/images/calendar.png)

## Try it

You need a computer that can run Docker (a Mac, Windows or Linux PC, or a small server) and a key for an AI model: an Anthropic API key for Claude, or a model you run yourself with Ollama.

```sh
git clone https://github.com/pattitums/noggin-brain.git
cd noggin-brain
cp .env.example .env
docker compose up -d --build
docker compose logs backend | grep "setup code"
```

Open http://localhost:8080. A setup guide walks you through your password (it asks for the setup code printed above), your name and time zone, the AI model, which plugins to keep, and how to connect each app. Every step can be skipped and opened again later.

New to Docker or the command line? [docs/getting-started.md](docs/getting-started.md) goes through it step by step, with no prior knowledge assumed.

## Documentation

| Start here | |
|---|---|
| [Getting started](docs/getting-started.md) | Install and first steps, in plain words |
| [Features](docs/features.md) | Everything Noggin does, and every plugin |
| [FAQ](docs/faq.md) | Cost, privacy, models, phones, and how Noggin compares with similar projects |
| [All docs](docs/README.md) | Setup per app, remote access, Claude apps, plugins, architecture, API |

## Make it yours

Fork the repository and keep only the plugins for the tools you use. With a coding agent (Claude Code, Codex, Cursor and others), open your fork and ask it to *adopt this Noggin for me*: it reads [AGENTS.md](AGENTS.md), asks which apps you use, removes the plugins you don't need, writes new ones and fills in your settings.

By hand, `python3 scripts/kms_plugins.py list` shows what's installed, and `remove <id>` and `new <id>` do the rest. To write a plugin or share one with others, see [docs/plugins.md](docs/plugins.md).

## Feedback and contributing

Noggin is young and built in the open. Found a bug, have an idea or a question? Use **Send feedback** in the dashboard (Status in the sidebar, or More on a phone): it opens the right form here with your version filled in. Or [report a bug](https://github.com/pattitums/noggin-brain/issues/new?template=bug_report.yml), ask in [Discussions](https://github.com/pattitums/noggin-brain/discussions), and report security problems privately as [SECURITY.md](SECURITY.md) explains. Plugins and fixes are welcome too: see [CONTRIBUTING.md](CONTRIBUTING.md).

A new release comes out each month. `scripts/update.sh` moves you to the newest one; [docs/releases.md](docs/releases.md) explains versions, pinning and going back. What changed is in [CHANGELOG.md](CHANGELOG.md).

## License

MIT. See [LICENSE](LICENSE).

> Some technical names still say `kms`, so existing installs keep working: the `kms-data` volume, the `X-KMS-Space` header, the `kms_plugins.py` and `kms_release.py` scripts, the `kms` MCP server name and the `kms.*` keys the dashboard keeps in your browser. They all mean Noggin.
