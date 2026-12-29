# Remote access with Tailscale

For a browser that can't run Tailscale (a locked-down work computer, say), see [cloudflare-tunnel.md](cloudflare-tunnel.md) instead.

The stack listens on your computer only (`BIND_ADDRESS=127.0.0.1`). To use the dashboard from your phone or another computer, at home or away, put it on your [Tailscale](https://tailscale.com) network (your *tailnet*). Only devices signed in to your tailnet can reach it, nothing is exposed to the internet, and you get an HTTPS address like:

```
https://<computer-name>.<tailnet-name>.ts.net
```

This uses [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve), which forwards that address to the dashboard on your computer. The dashboard already passes `/api` through to the backend, so the phone widget can use the same address.

## 1. Install Tailscale

- **On the computer running Noggin** (macOS): install Tailscale from https://tailscale.com/download or the Mac App Store, open it and sign in.
- **On your phone**: install the Tailscale app (iOS or Android), sign in with the same account and turn it on.

On macOS, the `tailscale` command comes with the app. If `tailscale version` isn't found in Terminal, open the Tailscale menu bar icon > Settings and install the CLI, or call the app directly:

```sh
alias tailscale="/Applications/Tailscale.app/Contents/MacOS/Tailscale"
```

## 2. Turn on HTTPS for your tailnet

In the [Tailscale admin console](https://login.tailscale.com/admin/dns), under **DNS**: make sure **MagicDNS** is on, then enable **HTTPS Certificates**. If you skip this, the next step shows a link that asks you to allow it.

Note: the certificate puts your computer's name and tailnet name in a public certificate log. Pick a computer name you're happy with (Tailscale admin console > Machines > ⋯ > Edit machine name) before this step.

## 3. Serve the dashboard

With the stack running (`docker compose up -d`), use the port from `DASHBOARD_PORT` (8080 by default):

```sh
tailscale serve --bg 8080
```

It prints your address. `--bg` keeps it running in the background and after restarts. Useful commands:

```sh
tailscale serve status        # show what's being served and the address
tailscale serve --bg 8080 off # stop serving it
```

Open the address on your phone (with Tailscale on). The first time, if you've set `API_TOKEN`, tap **Sign in** at the top and enter it. The very first request can take 10 to 20 seconds while Tailscale gets the certificate.

If it doesn't load:

- **Use the address without a port.** `https://<computer>.<tailnet>.ts.net` is right; `…ts.net:8080` is refused, because the stack only listens on the computer itself and Tailscale Serve is the way in.
- **On the computer running Noggin, use `http://localhost:<DASHBOARD_PORT>`.** A Mac often can't open its own `ts.net` address (connection reset) even when every other device can. Test the `ts.net` address from your phone or another computer.
- **Connection reset from other devices too:** HTTPS Certificates is probably off. Run `tailscale cert <computer>.<tailnet>.ts.net` on the computer; if it says HTTPS isn't enabled, turn it on (step 2) and run it again. You can delete the `.crt` and `.key` files it saves.

## 4. Settings to check

- **`API_TOKEN`**: set one in `.env`. Tailscale already limits who can connect, and the token adds a second lock if someone else is ever added to your tailnet.
- **Google sign-in**: nothing to change. Sign in once on the computer itself at `http://localhost:<DASHBOARD_PORT>`; the backend keeps the token and every device uses it. Leave `PUBLIC_BASE_URL`, `DASHBOARD_URL` and the Google redirect URI on `localhost`.
- **Voice capture** needs HTTPS in most browsers, which the `ts.net` address provides.

## 5. Add it to your home screen

On a phone the dashboard switches to a phone layout: a bottom bar with Today, Calendar, Money and Brain, and **More** for the other tabs and the status of each source. It can also be installed like an app, with its own icon and no browser bars:

- **iPhone (Safari):** open the `ts.net` address, tap **Share**, then **Add to Home Screen**.
- **Android (Chrome):** open the address, tap **⋮**, then **Add to home screen** or **Install app**.

The installed app opens on the tab you last used and picks up new versions of the dashboard the next time it opens. To check which version a phone has, open **More**: the bottom line says when the dashboard was built. If it's older than your last `docker compose up -d --build`, close the app fully (swipe it away) and open it again. It needs Tailscale to be on to reach Noggin, but it still opens without it (see below).

## 6. Offline

When the phone can't reach Noggin (no signal, Tailscale off, or the computer asleep), the dashboard still opens and shows what it last loaded:

- A strip at the top says you're offline and when the copy was saved. Tap **Retry** to check again.
- The Today, Tasks, Notion and Money tabs, and Capacities notes you opened, show the last copy this browser saw, marked "Offline copy … It may be out of date." A database, month or task view you never opened online has no copy.
- Expenses, Notion rows, bill ticks, captures and task changes (ticks, new tasks and Inbox items, edits, subtasks, comments) you make while offline wait on the phone and are sent, oldest first, when the connection is back (on reopening, when the phone comes back online, or every 30 seconds). **Show** in the strip lists them, and you can discard one. If Noggin refuses one (for example a Notion column was renamed), it's set aside with the reason instead of being retried.
- The brain, the morning brief and the calendar need the connection.

The copies live only in that browser (up to about 4 MB, oldest dropped first). The app opening without a connection needs HTTPS, which Tailscale Serve gives you; over plain `http://` on your Wi-Fi only the saved copies work, after the page has loaded.

## Behind another proxy

Brain replies stream from `/api/brain/chat/stream` as server-sent events. Tailscale Serve and the dashboard's nginx pass them on as they come. If you put another proxy in front (Caddy, your own nginx), turn off response buffering and compression for that path, or replies arrive all at once at the end. For Cloudflare, use the built-in tunnel in [cloudflare-tunnel.md](cloudflare-tunnel.md), which already does this.

## Without Tailscale

Setting `BIND_ADDRESS=0.0.0.0` makes the ports reachable from your Wi-Fi network at `http://<computer-ip>:<port>`. It only works at home, isn't encrypted, and anyone on that network can reach the login prompt, so set `API_TOKEN` if you do this. Don't forward these ports on your router.
