# Features

Noggin has a small core (the brain, its memory and the dashboard shell) and everything else is a plugin. This page tours what you can do, then lists every plugin with what it needs. How to set each one up is in [setup.md](setup.md).

## The brain

The brain is an AI assistant with tools for every plugin you have on. It's the same brain whether you use the dashboard, Telegram or a Claude app.

- **Ask across your apps.** "What's on this week, and is anything clashing?", "What did I decide about the garden, and when is it due?", "How much did I spend on food compared with last month?" It picks the tools it needs and shows each step as it works. Replies stream in as they're written.
- **Tell it to do things.** "Move the dentist to Friday 4pm", "Mark the internet bill paid", "Add milk to my errands list". Before it deletes anything or changes many things at once it asks you, and the **Changes** list lets you undo what it did.
- **Past chats** are saved, searchable, and can be reopened, renamed or deleted.
- **Quick chips** above the chat box ("todo", "note", "spent"…) steer a message to one kind of action; the ones you use most come first.
- **Model ladder.** Easy jobs (filing a capture, writing the brief) can run on a cheap or local model, and climb to a bigger one only when needed. The model that answered is shown under each reply.

## Memory and search

- **Memories** are short facts the brain always keeps in mind: your preferences, people, projects. Say "remember that…", or add and edit them on the **Memory** tab. **Reply** to a memory ("she moved to Cebu") and the brain corrects it, and anything it's about.
- **Memory suggestions.** After a chat goes quiet, the brain suggests things worth remembering, for you to keep, edit or skip.
- **Activity log.** Everything added through Noggin is logged in one line, so the brain can answer "what did I capture yesterday?".
- **Search by meaning.** "Who does my taxes" finds "Ana is my accountant". A small model runs inside Noggin with no setup; you can use Ollama or an online embedding service instead.
- **Nightly copy.** Notion and Capacities are copied into Noggin each night, so the brain can search them quickly and without hitting those apps' limits.

## Your day

- **Today view:** the morning brief, your agenda, tasks due today or overdue, bills due and today's note, on one page.
- **Morning brief** at 07:30 (your time): a few lines on the day, shown on the dashboard, sent as a notification and written to your daily note.
- **Capture box:** type, paste a link, drop a receipt photo or press the microphone and speak. The brain files it as an event, task, expense, note, link or memory, and tells you where. The rules it follows come from the plugins you have, so it only files into apps you use. Filed something wrong? **Reply** to it on the Captures tab ("actually it was 500", "move this to Work") and the brain fixes what it filed.
- **Photos and voice in the brain chat:** take a photo or pick one from your camera roll and ask about it ("add this receipt", "what does this letter want from me?"), or press the mic and speak. Speech-to-text runs in your browser, on the device where it can, or on your own Whisper server.
- **Notifications:** bill reminders, briefs, routine results and anything that failed, under the bell.

## Plugins

| Plugin | What it does | Needs |
|---|---|---|
| **Tasks** (`tasks`) | Your to-do list: Today, Upcoming, Inbox, follow-up and to-buy lists, projects, labels, priorities, deadlines, repeats ("every other friday") and reminders | Nothing; or Todoist |
| **Todoist** (`todoist`) | Keeps Tasks in Todoist instead, or keeps Noggin's own list in step with Todoist both ways (tasks, done, subtasks, comments) | A Todoist token |
| **Calendar** (`calendar`) | Your own calendars, kept in Noggin: month, week, day and list views, repeating events, reminders, several calendars with colours, adding in one line ("Dentist Fri 3pm"), a full-screen view | Nothing |
| **Google Calendar** (`google_calendar`) | Your Google calendars on the same tab: add, edit and delete events in them | A Google Cloud OAuth client |
| **Calendar subscriptions** (`feeds`) | Any number of read-only calendar links (holidays, school, Outlook or Apple calendars) beside your own, each in its own colour | The calendar's iCal link |
| **Notes** (`notes`) | Any number of Markdown or Obsidian folders, and Capacities objects beside them, each marked Noggin, Obsidian or Capacities: search, backlinks, edit in the dashboard, create folders; the brain adds notes, and can edit or rename yours when you ask, with Undo | A folder of notes, or nothing to start a new one |
| **Writing** (`writing`) | Help writing from your own notes: what you've written on a topic, related notes, and writing steps for the Obsidian Writing Support plugin | Notes, optional |
| **Notion** (`notion`) | Browse your databases, edit rows inline or in full, add and delete rows | A Notion integration token |
| **Capacities** (`capacities`) | Search and read notes as Markdown, create objects, add to the daily note, save links | A Capacities API token |
| **Money** (`money`) | A journal of money in (salary, freelance pay, gifts, refunds) and money out, spending by category, what's left per account, bills and loans paid or unpaid, utility readings and trends, month-end review; kept in Noggin or in Notion trackers | Nothing |
| **Bill reminders** (`reminders`) | A notification for unpaid bills around the 15th and 30th, and a **Bills due** tab that keeps missed ones listed | Money |
| **Email payments** (`mail`) | Your bank's payment emails become expenses in Money, read-only over IMAP. **Bank emails** tab for payees and categories | A mail app password, Money |
| **Morning brief** (`brief`) | The Today view and the morning brief | Nothing; uses whatever else is on |
| **Capture** (`capture`) | The capture box and the Captured tab | Nothing |
| **Routines** (`routines`) | Things the brain does on a schedule; plain data pulls use no AI and cost nothing | Nothing |
| **Skills** (`skills`) | Procedures you worked out with the brain ("save that as my weekly review"), done the same way next time; suggested after longer chats and from things you do again and again | Nothing |
| **Telegram** (`telegram`) | Ask the brain and capture from a Telegram chat, with Confirm and Cancel buttons for changes | A bot token from @BotFather |
| **Backups** (`backup`) | A daily, checked copy of the database, with old copies pruned | Nothing; optional folder |

Every plugin can be removed, and a plugin that needs another is turned off when that one is missing. `python3 scripts/kms_plugins.py list` prints the plugins in your copy with what they need and the brain tools they add. Plugins written by other people go in `extra-plugins/` ([plugins.md](plugins.md#extra-plugins)).

<p>
<img src="images/link-picker.png" width="70%" alt="Writing a note in the dashboard with the [[ link picker open, listing notes, Notion pages and tasks that match">
</p>

## Running it

- **Dashboard** for desktop and phone. On a phone it has a bottom bar, can be added to the home screen like an app, opens offline with the last copy it loaded, and sends what you added once you're back online.
- **Plugins tab** lists every plugin with its status and what it needs, and turns each on or off per space.
- **Setup guide** on first run, and a **Settings** tab for every setting with plain-word help, search and pick-lists, so you rarely touch a config file.
- **Spaces.** Keep Work and Personal apart in one install: each space has its own apps, memories, chats and plugins, and the brain checks the right one first.
- **Private by default.** Noggin listens only on the computer it runs on. Reach it from other devices through [Tailscale](remote-access.md), or from a locked-down browser through a [Cloudflare Tunnel](cloudflare-tunnel.md) behind a sign-in.
- **Claude apps.** Claude Code, Claude Desktop and other MCP clients can use the brain's tools and share its memory ([claude-apps.md](claude-apps.md)).
- **Schedule tab** lists every daily job (brief, reminders, sync, backups, routines) with its last run and **Run now**.

## What's next

Planned work is listed in [design.md](design.md#candidate-features-to-walk-through), including a phone home-screen widget, a weekly review, meeting prep, and built-in tables so every feature works without an outside app ([built-ins.md](built-ins.md)).
