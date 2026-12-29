# Reach Noggin from any browser with Cloudflare Tunnel

Tailscale ([remote-access.md](remote-access.md)) is the easiest way in from your own phone and computers. When a device can't run Tailscale, like a locked-down work computer where only the web browser is allowed, a [Cloudflare Tunnel](https://developers.cloudflare.com/tunnel/) gives the dashboard an address such as `https://kms.example.com` that works in any browser. [Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/) asks for a sign-in before anything reaches your computer.

How it fits together:

```
browser ──HTTPS──> Cloudflare (Access sign-in) ──tunnel──> cloudflared container ──> dashboard :8081 ──> backend
```

- **No ports are opened.** The `cloudflared` container makes an outgoing connection to Cloudflare; your router and `BIND_ADDRESS` stay as they are.
- **Tailscale keeps working.** The tunnel uses its own port inside Docker (8081), separate from the one Tailscale Serve and `localhost` use.
- **Three locks.** Cloudflare Access lets in only the email addresses you list. The backend then checks the sign-in itself (`CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD`) and refuses every tunnel request without a valid one, so a mistake in the Cloudflare settings fails closed. The dashboard still asks for your `API_TOKEN` as well.
- **The dashboard isn't hosted anywhere else.** The tunnel serves the same dashboard and API from your computer, so there's nothing extra to deploy and no cross-site settings.

## What you need

- **A domain on Cloudflare.** The tunnel's address is a subdomain of a domain whose DNS is on Cloudflare (the free plan is enough). If you don't have one, you can buy one in the Cloudflare dashboard under **Domain Registration**, or move an existing domain's nameservers to Cloudflare.
- **Cloudflare Zero Trust**, free plan (up to 50 users). The first time you open **Zero Trust** it asks you to pick a team name and a plan. It may ask for a card even for the free plan.
- **`API_TOKEN` set in `.env`** (`openssl rand -hex 32`). Don't use the tunnel without it.

Cloudflare moves its menus from time to time. If a name below doesn't match, search the dashboard for the same words.

## 1. Create the tunnel

1. In the [Cloudflare dashboard](https://dash.cloudflare.com), go to **Networking > Tunnels** (in Zero Trust: **Networks > Connectors > Cloudflare Tunnels**).
2. Select **Create a tunnel**, choose **Cloudflared**, name it (for example `kms`) and save.
3. On the install page, pick **Docker**. The command it shows ends in `--token eyJ…`. **Copy only the token** (the long value after `--token`). Don't run the command: Noggin starts cloudflared for you.
4. Select **Next** (it can say "no connectors" until step 4 below; that's fine).

## 2. Add the route

On the tunnel's **Routes** tab (or the **Public hostname** step of the wizard), add a **Published application**:

| Field | Value |
|---|---|
| Subdomain | `kms` (or anything you like) |
| Domain | your domain |
| Path | leave empty |
| Service URL | `http://dashboard:8081` |

`dashboard:8081` is the dashboard's tunnel port inside Docker. Not `localhost`, and not your `DASHBOARD_PORT`.

## 3. Add the Access sign-in

1. Go to **Zero Trust > Access controls > Applications** and select **Create new application** (or **Add an application**), then **Self-hosted** (**Self-hosted and private**).
2. Name it `Noggin`, select **Add public hostname** and enter the same subdomain and domain as the route.
3. **Access policies:** create a policy named `Owner`, action **Allow**, with an **Include** rule **Emails** = your email address. Add more addresses only for people who should see everything in your Noggin.
4. **Login methods:** **One-time PIN** (Cloudflare emails you a code) works everywhere. Add Google too if you like.
5. **Session duration:** how long a sign-in lasts before Cloudflare asks again. `24 hours` is a good start; shorter on a shared computer.
6. Save the application.
7. Open it again and copy the **Application Audience (AUD) Tag** (under **Additional settings** or on the application's overview).
8. Note your **team domain**, like `yourteam.cloudflareaccess.com`. It's under **Zero Trust > Settings** (Team name and domain).

## 4. Turn it on

Add these to `.env` on the computer running Noggin:

```sh
COMPOSE_PROFILES=cloudflare
CLOUDFLARE_TUNNEL_TOKEN=eyJ...                       # from step 1
CF_ACCESS_TEAM_DOMAIN=yourteam.cloudflareaccess.com  # from step 3
CF_ACCESS_AUD=...                                    # from step 3
```

Then rebuild and start, so the dashboard gets its tunnel port and cloudflared starts:

```sh
docker compose up -d --build
docker compose logs -f cloudflared   # "Registered tunnel connection" means it's up; Ctrl+C to stop watching
```

The tunnel should show **Healthy** in the Cloudflare dashboard.

## 5. Try it

On the work computer, open `https://kms.<your domain>`:

1. Cloudflare asks for your email and sends a code. Enter it.
2. The dashboard opens and asks for your `API_TOKEN` once (**Sign in** at the top). This browser keeps it.

## Good to know

- **Brain replies still stream.** The tunnel port has the same no-buffering settings as the normal one, and the backend sends a keep-alive line every 15 seconds, well inside Cloudflare's 100-second limit.
- **When the sign-in expires,** the strip at the top says **Signed out** instead of Offline. Press **Sign in again** to get a new code. Changes you made meanwhile wait in the outbox and are sent once you're back.
- **Google Calendar sign-in:** connect Google on the computer itself at `http://localhost:<DASHBOARD_PORT>`, as before. The backend keeps the token, so the calendar works through the tunnel too. Leave `PUBLIC_BASE_URL`, `DASHBOARD_URL` and the Google redirect URI on `localhost`.
- **Claude apps (MCP)** can't sign in to Cloudflare Access, so keep connecting them to `localhost` or your Tailscale address ([claude-apps.md](claude-apps.md)).
- **A work computer isn't yours.** The browser keeps your `API_TOKEN` and offline copies of what you opened (Notion rows, money, notes) in its local storage, and your employer may be able to see browser traffic and files. Use a separate browser profile if you can, keep the session duration short, and clear the site's data (browser settings > site data for your Noggin address) when you're done with that computer.
- **Some work networks block new or unknown domains.** If the address doesn't load at work but does on your phone's mobile data, that's the network's filter, not Noggin.
- **The phone app keeps using Tailscale.** You can open the tunnel address on a phone too, but it adds a sign-in every session.

## Turn it off

Remove `COMPOSE_PROFILES=cloudflare` from `.env` and stop the container:

```sh
docker compose --profile cloudflare stop cloudflared
docker compose --profile cloudflare rm -f cloudflared
```

To remove it for good, also delete the tunnel and the Access application in Cloudflare. Without cloudflared running, nothing reaches the tunnel port.

## If it doesn't work

| What you see | What to check |
|---|---|
| Cloudflare error **1033** | cloudflared isn't connected. Run `docker compose logs cloudflared`. A token error means `CLOUDFLARE_TUNNEL_TOKEN` is wrong or missing; no container means `COMPOSE_PROFILES=cloudflare` is missing. |
| **502 Bad Gateway** | The route's Service URL. It must be `http://dashboard:8081`. Also rebuild the dashboard (`docker compose up -d --build`) so it listens on 8081. |
| The dashboard loads with **no Cloudflare sign-in** | The Access application's hostname doesn't match the route. Fix it now. (The backend still refuses the data, so you'll see errors instead of your Noggin.) |
| `Set CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD` | Add both to `.env` and run `docker compose up -d`. |
| `Cloudflare Access token refused: Audience doesn't match` (or "Invalid audience") | `CF_ACCESS_AUD` is from a different application. Copy the AUD tag again. |
| `Couldn't fetch Cloudflare Access keys` | `CF_ACCESS_TEAM_DOMAIN` is misspelled. It's `<team name>.cloudflareaccess.com`. |
| Brain replies arrive all at once | Something between Cloudflare and Noggin is buffering. Make sure the route points at the dashboard, not straight at the backend. |
