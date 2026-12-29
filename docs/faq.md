# FAQ

## What is a second brain, and why would I want one?

A knowledge management system, or "second brain", is one place that holds what you need to remember and act on: plans, tasks, notes, money, people. Most of us already have pieces of one spread across several apps, none of which knows what the others hold. Noggin ties those pieces together and adds an assistant that can look across all of them, file new things in the right place, and remember your preferences, so the system works for you instead of the other way round.

## Who is it for?

Anyone who wants their notes, tasks, calendar and money in one place without paying for another subscription or giving their data to another company. You don't need to code: the setup guide and the Settings tab cover everything. You do need a computer that can run Docker, and a little patience the first time.

People who code get a small, readable codebase where every feature is a plugin they can change, remove or replace.

## Does it cost anything?

Noggin is free and MIT licensed. What can cost money:

- **The AI model.** Claude is billed per use by Anthropic. You can keep that low by sending easy jobs (filing captures, the morning brief, suggestions) to Claude Haiku or a free local model, and routines that only pull data use no AI at all. Or run everything on a local model and pay nothing.
- **Where it runs.** Your own computer is free. A small rented server costs a few dollars a month.
- **Optional services** you connect (Notion, Todoist and so on) keep their own pricing. Noggin doesn't need any of them.

## Which AI models can I use?

- **Claude** (Anthropic) is the default and the one Noggin is tested with most. It handles the brain's many tools best.
- **Local models through Ollama or LM Studio**, such as Qwen or Llama. Free and fully private. Smaller models are good at easy jobs and weaker at long, multi-step requests.
- **Any OpenAI-style service**: OpenAI, OpenRouter, Groq, DeepInfra and others.

You can mix them: a cheap or local model for easy jobs that climbs to a stronger one only when it gets stuck. See [setup.md](setup.md), "Easy jobs on a cheaper model".

## Where is my data, and who can see it?

Your data is in one database file on the machine running Noggin, plus your notes folders, which stay where they are. Noggin doesn't send anything to us; there is no "us" server.

What leaves your machine: requests to the AI model you chose (the message, the relevant memories and what the tools returned), and calls to the apps you connect. With a local model, the brain's part stays on your machine too.

Noggin only listens on the computer it runs on. To reach it from your phone, use Tailscale (a private network of your own devices) or a Cloudflare Tunnel with a sign-in in front. A password (`API_TOKEN`) protects the API either way.

## Do I need Notion, Google Calendar or any other app?

No. The calendar, tasks, money and notes work on their own inside Noggin. Connect the apps you already use, and turn off the plugins you don't. The plan for built-in tables is in [built-ins.md](built-ins.md).

## Can I use it on my phone?

Yes. The dashboard has a phone layout that you can add to your home screen like an app, and it opens offline with the last copy it loaded. You can also talk to the brain from Telegram. A home-screen widget is planned ([widgets/](../widgets/README.md)).

## Can the brain mess up my data?

It's built to be careful. Before it deletes anything, or changes several things at once, it shows you what it's about to do and waits for **Confirm**. Every change it makes is listed, and most can be undone. In your notes, it adds text at the end, and it changes what's already written or renames a note when that's what you asked for; a single edit like that doesn't wait for **Confirm**, but **Undo** puts the note back. And the database is backed up every day.

## Can I keep work and personal separate?

Yes, with spaces. Each space has its own connected apps, memories, chats and plugins, and you switch between them at the top of the sidebar. See [setup.md](setup.md), "A work space (or more)".

## Can it use my Obsidian vault?

Yes. Point Noggin at the folder that holds your vaults and pick the ones to use. It reads them in place, adds notes and appends to them, and opens notes in Obsidian. If your vault is in iCloud or another synced folder, make sure the files are downloaded on that computer.

## How do I add an app Noggin doesn't support?

Write a plugin, or ask a coding agent to: open the repository in Claude Code, Codex or Cursor and ask it to add a plugin for the app. It follows the `add-plugin` playbook in `.agents/skills/`. Plugins from other people install with `python3 scripts/kms_plugins.py install <git URL>`, which checks them and runs their tests first. See [plugins.md](plugins.md).

## How do I remove a feature I don't use?

Turn it off in the **Plugins** tab, or remove its code for good with `python3 scripts/kms_plugins.py remove <id>`. Nothing else breaks.

## How is Noggin different from similar projects?

Several open-source projects put an AI assistant over personal data. A few close ones, as of December 2026:

| Project | Focus |
|---|---|
| [Khoj](https://github.com/khoj-ai/khoj) (AGPL-3.0) | Chat and search over your notes and documents (Obsidian, Notion, files) |
| [OwnPilot](https://github.com/ownpilot/OwnPilot) (MIT) | An assistant with its own calendar, tasks, notes and expenses, Telegram, skills and MCP |
| [LifeOS](https://github.com/nbramia/LifeOS) (GPL-3.0) | An assistant and personal CRM over Google Calendar, Obsidian, Gmail and messages |

Where Noggin is different:

- **It meets you where you are.** It connects to the apps people already use (Notion, Capacities, Todoist, Google Calendar, Obsidian) and has built-in versions for when you don't.
- **Dashboard first.** A Today view and a tab per app, not only a chat box.
- **Every plugin is removable**, and the repository is written so a coding agent can reshape it for one person.
- **A model ladder** from local to frontier models, so easy jobs cost little or nothing.
- **Spaces** for work and personal in one install.
- **Safe changes:** the brain asks before deletes and bulk changes, and its changes can be undone.

## How do I report a bug or suggest something?

See [CONTRIBUTING.md](../CONTRIBUTING.md). Never post tokens, keys or personal data in an issue.
