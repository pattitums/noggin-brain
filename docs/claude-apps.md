# Use Noggin from Claude apps (MCP)

Noggin can act as an [MCP](https://modelcontextprotocol.io) server. Claude Code, Claude Desktop and other MCP clients then get the same tools the brain chat has: `recall` and `remember` (Noggin's memory), the tools of every plugin that is set up (notes, money, tasks...) and `kms_context` (what Noggin knows right now). Something you tell Claude Desktop to remember shows up in the dashboard's Memory tab, and the other way round.

It's off by default. It exposes your memory and can add, change and delete things in your sources, so it always needs a token.

In short: turn it on in Settings, give your Claude app the address `<your Noggin address>/api/mcp` and a token, and ask Claude to remember something.

## 1. Turn it on

In the dashboard, open **Settings > Claude apps (MCP)**, turn on **Let Claude apps use your Noggin** (`MCP_ENABLED`) and save. It works at once, with no restart.

Then choose the token Claude apps will send:

- **Simplest:** leave **Password for Claude apps** (`MCP_TOKEN`) empty. Claude apps then use your Noggin password (`API_TOKEN`).
- **Safer:** make a separate token, so you can cut Claude off later without changing your password. Run `openssl rand -hex 32` in a terminal and paste the result into that box.

With no password and no token set, the MCP server refuses every request.

Prefer files? The same two settings go in `.env` (`MCP_ENABLED=true`, `MCP_TOKEN=<the token>`), followed by `docker compose up -d`.

The server's address is the dashboard's address plus `/api/mcp`:

- On the computer running Noggin: `http://localhost:8080/api/mcp` (use your `DASHBOARD_PORT`). Note `http`, not `https`: the dashboard itself has no certificate.
- From your other devices: `https://<computer>.<tailnet>.ts.net/api/mcp`, with no port. This address only works after you've set up Tailscale Serve ([remote-access.md](remote-access.md)); `tailscale serve status` shows it.

Use the `localhost` address for Claude apps on the computer running Noggin, even when the other devices use `ts.net`: a Mac often can't reach its own `ts.net` address.

The Memory tab says when a Claude app last connected and which tool it last used. `GET /api/mcp/status` shows the same; it takes your dashboard `API_TOKEN`, not `MCP_TOKEN`. It also says how long the last tool took (`ms`). If Claude feels slow, `docker compose logs backend | grep "MCP tool"` names the tools that took over 3 seconds.

## 2. Connect Claude Code

```
claude mcp add --transport http --scope user kms https://<computer>.<tailnet>.ts.net/api/mcp \
  --header "Authorization: Bearer <the token>"
```

Run `/mcp` in Claude Code to check it's connected. Ask "what do you remember about my accountant?" and it calls `recall`.

## 3. Connect Claude Desktop

Claude Desktop starts local servers from its config file, so use the small `mcp-remote` bridge (it needs [Node.js](https://nodejs.org)). Open Claude Desktop > Settings > Developer > **Edit Config** and add:

```json
{
  "mcpServers": {
    "kms": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "https://<computer>.<tailnet>.ts.net/api/mcp",
               "--header", "Authorization:${KMS_AUTH}"],
      "env": { "KMS_AUTH": "Bearer <the token>" }
    }
  }
}
```

On the computer running Noggin, use the `http://localhost:…` address and add `--allow-http` (mcp-remote refuses plain `http` otherwise):

```json
"args": ["-y", "mcp-remote", "http://localhost:8080/api/mcp", "--allow-http",
         "--header", "Authorization:${KMS_AUTH}"],
```

Quit Claude Desktop fully (Cmd+Q) and reopen it. Settings > Developer should show `kms` as running, and the Noggin tools appear under the tools (slider) icon in a new chat.

## Connect another MCP client

Any client that speaks MCP over Streamable HTTP can connect (Cursor, VS Code, Codex and others). Give it:

| | |
|---|---|
| Transport | Streamable HTTP (sometimes shown as `http`) |
| URL | `http://localhost:8080/api/mcp`, or your `ts.net` address |
| Header | `Authorization: Bearer <the token>` |

A client that can only start local programs can use the `mcp-remote` bridge, as in the Claude Desktop example above.

## Check that it works

Ask Claude: "use the kms remember tool to save that my dentist is Dr. Reyes". Look for a `remember` tool box in Claude's reply; the first time, Claude asks you to allow the tool. If Claude only answers in words, it didn't use Noggin: Claude Desktop has its own memory, so name the tool, or add a line to your Claude profile preferences such as "Save facts about me with the kms remember tool."

Then open the dashboard's Memory tab (it reloads when you switch back to it). The memory is there, and the line under the search box says `last used remember`. If that line says "no app has connected yet", Claude never reached Noggin: check the address and token. If it says "connected", the app reached it but didn't call a tool.

## Claude on the web and phone

The claude.ai website and the Claude phone apps connect to MCP servers from Anthropic's servers, not from your device, so they can't reach an address that only exists on your tailnet. They also sign in with OAuth rather than a fixed token. Neither is set up here yet; use Claude Code or Claude Desktop on a device in your tailnet.

## Choose which tools Claude gets

By default every tool the brain has is offered: memory, plus the tools of each plugin that is set up. A plugin you haven't connected brings no tools, so the list grows as you connect apps. To narrow it:

```
MCP_EXCLUDE=calendar_delete,notion_update     # hide these
MCP_TOOLS=recall,remember,kms_context,notes_search,notes_read   # or offer only these
```

`python3 scripts/kms_plugins.py list` shows every plugin's tool names.

## What Claude sees

- **Instructions**: how Noggin is organised and the "Where things go" filing rules from your plugins, so Claude files things where the brain would.
- **Labels**: what Claude writes is labelled `Claude` where tools label their writes (for example `Claude:` in the Capacities daily note), and memories it saves are marked with the source `claude`.

## Safety

- Keep Noggin on your tailnet (`BIND_ADDRESS=127.0.0.1` plus Tailscale Serve). Don't use Tailscale Funnel or open a port for it: the token would be the only thing between the internet and your memory.
- Requests from a web page (they carry an `Origin` header) are refused unless you list the origin in `MCP_ALLOWED_ORIGINS`, so a site you visit can't call it from your browser.
- To cut Claude off, change or clear `MCP_TOKEN` (or set `MCP_ENABLED=false`) and restart the backend.
