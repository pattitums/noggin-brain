# Getting started

This guide takes you from nothing to a working Noggin, without assuming you've used Docker or a terminal before. It takes about 20 minutes, most of it waiting for downloads.

If you're comfortable with Docker, the short version is in the [README](../README.md#try-it), and every setting is in [setup.md](setup.md).

## What you need

- **A computer that's on when you want to use Noggin.** Your own Mac, Windows or Linux computer works. If you want it reachable all day from your phone, use a computer that stays on (a desktop or a small home server), or rent a small server. 8 GB of memory is enough; 16 GB if you also want to run an AI model on the same machine.
- **An AI model.** The simplest is an Anthropic API key for Claude (you pay per use, billed by Anthropic). You can also run a free model on your own computer with [Ollama](https://ollama.com), or use any service that speaks the OpenAI API. See the [FAQ](faq.md#which-ai-models-can-i-use) for the trade-offs.
- **About 3 GB of free disk space** for the program and its data.

You don't need a Notion, Google or any other account to start. Noggin has its own calendar, tasks, money tracker and notes; you can connect other apps later.

## 1. Install Docker

Docker runs Noggin in its own sealed box, so it doesn't change anything else on your computer.

- **Mac:** install [OrbStack](https://orbstack.dev) (light and fast) or [Docker Desktop](https://www.docker.com/products/docker-desktop/). Open it once so it finishes setting up.
- **Windows:** install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and let it turn on WSL 2 when it asks. Restart if it asks.
- **Linux:** install Docker Engine and the Compose plugin for your distribution ([docs.docker.com/engine/install](https://docs.docker.com/engine/install/)).

To check it works, open a terminal (Mac: the **Terminal** app; Windows: **PowerShell**) and type:

```sh
docker compose version
```

You should see a version number. If you see "command not found", open Docker Desktop or OrbStack first and try again.

## 2. Download Noggin

In the same terminal:

```sh
git clone https://github.com/pattitums/noggin-brain.git
cd noggin-brain
```

No `git`? On a Mac, the first `git` command offers to install it; on Windows, install [Git for Windows](https://git-scm.com/download/win). Or download the ZIP from the repository's green **Code** button, unzip it, and `cd` into the folder.

## 3. Start it

```sh
cp .env.example .env
docker compose up -d --build
```

On Windows PowerShell, use `copy .env.example .env` for the first line.

The first start downloads and builds everything, which takes a few minutes. When it's done, get the one-time setup code:

```sh
docker compose logs backend | grep "setup code"
```

(On Windows: `docker compose logs backend | findstr "setup code"`.)

## 4. Follow the setup guide

Open http://localhost:8080 in your browser. A setup guide opens:

1. **Password.** Type the setup code from step 3, then choose a password. Every device you use Noggin on will ask for it once.
2. **About you.** Your name, time zone and currency, so dates, times and amounts are right.
3. **The brain.** Pick the AI provider and paste your key. **Test** checks that it answers.
   - For Claude: sign in at [console.anthropic.com](https://console.anthropic.com), open **API keys**, **Create key**, and copy it.
   - For Ollama: install it, run `ollama pull qwen3:8b` (or another model), and choose **Another provider** with the address `http://host.docker.internal:11434/v1`, no key, and the model's name.
4. **Plugins.** Untick the ones you won't use. You can turn them back on later in the **Plugins** tab.
5. **Connect your apps.** One step per plugin you kept, with what to click in that app. Skip any you'd like to do later.

Every step can be skipped, and **Settings > Open the setup guide** brings it back.

## 5. Try it

- In the **capture box** at the top, type `call the plumber tomorrow 10am` and press **Capture**. The brain makes a task and says where it put it.
- Type `lunch 12.50 food`. It logs an expense in Money.
- Open the **brain** and ask `what's on today?`, then `remember that I prefer deep work before noon`.
- Open the **Today** tab: the agenda, tasks, bills and notes for today. Tomorrow at 07:30 the brain writes a short morning brief at the top.

## 6. Use it from your phone

Noggin only listens on the computer it runs on, so nobody on the internet can reach it. To use it from your phone, the safest way is [Tailscale](https://tailscale.com), a free private network between your own devices: [remote-access.md](remote-access.md) has the steps. Then open the address it gives you on your phone and choose **Add to Home Screen** to use Noggin like an app.

You can also talk to it from Telegram ([setup.md](setup.md), Telegram section) without any of this.

## Everyday care

| To | Do |
|---|---|
| Stop Noggin | `docker compose stop` in the `noggin-brain` folder |
| Start it again | `docker compose up -d` |
| Update to the newest version | `scripts/update.sh` in the `noggin-brain` folder: it moves to the newest monthly release and rebuilds ([releases.md](releases.md)) |
| Find your backups | The `backups` folder inside `noggin-brain`, one copy a day. To keep them off the computer, set **Backups > BACKUP_PATH** to a synced folder or external disk |
| Change a setting | The **Settings** tab. The **?** beside each setting explains it |

Your data (memories, chats, tasks, money, sign-ins) lives in a Docker volume called `kms-data`, not in the `noggin-brain` folder, so updating or re-downloading the code doesn't touch it.

## If something goes wrong

- **The page doesn't open.** Run `docker compose ps`: both `backend` and `dashboard` should say `running`. If not, `docker compose logs backend` shows why.
- **Port 8080 is taken.** Add `DASHBOARD_PORT=8090` to `.env`, run `docker compose up -d`, and open http://localhost:8090.
- **Forgot your password.** Run `docker compose exec backend python -m app.core.setup reset`, then `docker compose restart backend`, and use the new setup code from the logs.
- **A plugin says it needs setup.** Click the status line at the bottom of the sidebar (on a phone, **More**): it says what each plugin still needs.
- **Still stuck?** Ask in the repository's Discussions, or see [CONTRIBUTING.md](../CONTRIBUTING.md) for how to report a problem.

Next: the [feature tour](features.md), or [setup.md](setup.md) for every app and setting in detail.
