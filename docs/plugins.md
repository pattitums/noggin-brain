# Writing a plugin

New here? [architecture.md](architecture.md) shows where plugins sit; [features.md](features.md) lists the ones that ship with Noggin.

Every feature beyond the brain and memory is a plugin. A plugin has a backend folder and, if it has a UI, a dashboard folder with the same id.

## Backend: `backend/app/plugins/<id>/`

```
<id>/
  __init__.py     exposes `plugin = Plugin(...)`
  settings.py     its own env vars (pydantic BaseSettings with env_prefix)
  client.py       talks to the outside service (if any)
  routes.py       FastAPI router, mounted at /api/<id>/
  tools.py        tools the brain can call
```

`__init__.py`:

```python
from ...core.plugin import Chip, Job, Plugin, Status
from .routes import router
from .tools import TOOLS

plugin = Plugin(
    id="weather",
    name="Weather",
    description="Today's forecast.",
    router=router,              # optional, token-protected, at /api/weather/
    public_router=None,         # optional, at /auth/weather/ (OAuth redirects). Gets no token: a route that
                                # starts a sign-in calls core.tickets.require(ticket) first (the dashboard adds ?ticket=)
    tools=TOOLS,                # list[ToolSpec(name, description, input_schema, async handler, effect, before, undo)]
    jobs=[Job("weather-alert", "Morning rain check", "06:30", check)],  # daily; days_of_month=[1, 15] for monthly,
                                                                       # every_minutes=5 to run all day
    requires=[],                # other plugin ids this builds on, e.g. ["notion"]
    brings=[],                  # plugins turned on with this one even when PLUGINS doesn't list them (todoist brings tasks)
    split_from="",              # the plugin this one was part of before: lists naming only that one turn this on too ("-<id>" in a list keeps it off)
    status=lambda: Status("ready"),  # or Status("needs_setup", "Set WEATHER_API_KEY")
    context=lambda: None,       # optional line added to the brain's context each turn
    guidance=["Weather questions: weather_today."],  # filing rules, see below
    link_search=None,           # optional: async (q, limit) -> things a note can link to, see below
    chips=[Chip("rain", "Rain", "Answer with weather_today.", ["weather_today"])],  # quick prefixes, see below
    live_item=None,             # optional: async (ref) -> the item as the source has it now, see below
    background=[],              # optional: long-running async () -> None tasks (a chat bot), see below
    setup=None,                 # optional: () -> SetupGuide, how to connect it in the setup guide, see below
    setting_choices={},         # optional: {"WEATHER_CITY": async () -> [...]} lists for the Settings tab
)
```

### Settings and the Settings tab

The dashboard's **Settings** tab lists every field of the `BaseSettings` classes in your `settings.py`, under the plugin's name, with no extra code. The comment beside a field (or the lines just above it) becomes its help text, so write one; a leading `WEATHER_UNITS:` is dropped. Read settings through a cached `settings()` function (`@lru_cache`, or `per_space(...)` where spaces exist): a save in the tab clears those caches, so the next call sees the new value. Names ending in `token`, `key`, `secret` or `password` are treated as secrets and never sent to the browser. Fields named `at` or ending in `_at` are marked as needing a restart, since jobs read their time at start. To say more, use pydantic's `Field(json_schema_extra=...)`: `{"restart": True}` for anything read only once at start, `{"env_only": True}` to keep a field out of the tab, `{"how": "..."}` for the **?** text, `{"keywords": "sign in connect"}` for words the tab's search should find it by, and `{"choices": [...], "strict": True}` for a fixed list to pick from (a `Literal[...]` type does the same). For a list that comes from your source, such as projects or databases, give the plugin `setting_choices={"WEATHER_CITY": async_fn}`: the tab calls it, in the space being edited, when the list opens, and you can still type a value that isn't listed.

**Explain every setting in plain words.** The tab is for people who have never seen a `.env` file, so give each field an entry in a module-level `EXPLAIN` dict in the same `settings.py`, keyed by field name:

```python
EXPLAIN = {
    "api_key": {
        "label": "Weather key",                       # a plain name, shown above the setting
        "what": "Lets Noggin look up the forecast. You need one before the Weather tab works.",  # what it does, when to change it
        "example": "a1b2c3d4e5",                      # a made-up example value
        "get": "Sign in at the weather site, open Account > API keys and copy one.",  # where to get it (keys, ids)
    },
    "units": {"label": "Temperature units", "what": "metric shows °C, imperial shows °F.", "example": "metric"},
}
```

Write it for a newcomer: what it does for them, when they'd change it, and where to click to get a key or id. Only `label` and `what` are needed. The tab shows the label and `what` on each row; the example and where to get it are under **?**, and the tab's search matches all of them. The source comment still shows there as a technical note. `kms_plugins.py check` warns about fields without an entry, and `kms_plugins.py new` writes one for its starter setting. (`Field(json_schema_extra={"explain": {...}})` works too.)

The quickest start is the scaffold, which also adds a test, a dashboard tab and a `.env.example` block:

```sh
python3 scripts/kms_plugins.py new weather --name "Weather" --description "Today's forecast."
```

The registry imports every folder in `app/plugins/` on startup. `PLUGINS=all` (default) loads them all; `PLUGINS=calendar,money` loads only those. A plugin whose `requires` aren't loaded is skipped.

**Filing rules (`guidance`).** The brain's system prompt has a "Where things go" list, built from the `guidance` of every loaded plugin; the capture box follows the same list. Write one line per kind of item, naming the tool: `"Something with a date or time (appointment, deadline): calendar_add."`. Mark at most one rule across all plugins as `(the default)` for anything that fits nowhere else. `{owner}` and `{currency}` are filled in. A rule can also be a function that returns the line, or `None` to leave it out; it runs each time the prompt is built. Use that for a rule that depends on the setup, such as the notes plugin taking the default only while it has a folder it can write to (and Capacities giving it up then).

**Link targets (`link_search`).** The dashboard's `[[` link picker (core `LinkField`, route `GET /api/links`) asks every ready plugin that has `link_search`. Return up to `limit` items as `{"title", "url", "subtitle"}`, plus `kind` and `label` when your plugin holds items of different kinds (the notes plugin: `noggin` or `obsidian`; `label` replaces the plugin's name in the picker), best match first, and the most recent or most useful ones when `q` is empty. `url` must open the item. A notes source can add `wikilink` (the name inside `[[ ]]`) and `scope` (its folder): the picker writes `[[wikilink]]` when the note being written has the same scope, else `[title](url)`. Each source gets 6 seconds; one that fails or is slow is listed under "Not searched" and the rest still show. To put the picker in your own panel, use `<LinkField value={text} onValue={setText} />` in place of a textarea (`as="input"` for one line).

**Quick prefixes (`chips`).** The brain chat shows chips above its input, like **Todo** or **Note**. Tapping one starts the message with `todo: `; a message that starts with a chip's prefix gets the chip's `hint` as a note to the brain, so it goes straight to the right tool. Give each chip a short lower-case `prefix`, a `label`, a `hint` that names the tool (`{owner}` and `{currency}` are filled in), and the `tools` that count as using it. The dashboard shows the six used most in the last 90 days of chats (route `GET /api/brain/chips`): a turn counts when it started with the prefix or the brain used one of the chip's tools. Unused chips keep plugin order. Only ready plugins' chips show, and when two plugins use one prefix the first loaded wins. The core adds **Remember**.

**Changes, confirmation and undo (`ToolSpec.effect`, `before`, `undo`).** Mark every tool that changes something: `effect="write"` for adds and edits, `effect="delete"` for deletes (reading tools keep the default `"read"`). The core records each write and delete in its `changes` table so the owner can undo it from the reply or the Memory tab, or ask the brain to (`changes_undo`). A delete, and every write after the first `BRAIN_CONFIRM_OVER` (5) in one reply, doesn't run at once: the brain gets `waiting_for_ok` and the owner confirms with a button or a "yes". Give `before(input)` to save the item as it was (include `"title"`, which names the change in the dashboard), and `undo(change)` to reverse it: it gets `{"input", "result", "before"}` and returns a short line. Raise `ConnectorError` with the reason when it can't, for example when the item changed again since. Leave `undo` out when the source has no way back (the dashboard says so). Set `confirm=True` on a write that keeps acting after the chat (a schedule, a saved procedure), so it always waits for the OK, or give `confirm_if(input)`, an async check that returns a sentence saying why this call must wait (for example, it writes where other people can read it) or `None` to run it now. Example:

```python
ToolSpec("weather_alert_delete", "Delete a rain alert.", obj_schema({"id": S}, ["id"]), _delete,
         effect="delete", before=lambda a: client.get_alert(a["id"]), undo=_restore_alert)
```

**Live check (`live_item`).** The brain's `find` tool searches the local copy (documents your plugin stores with `db.upsert_document(source=<plugin id>, ...)`) first, then checks the best matches against the source. Give `live_item(ref)` to take part: return the item as the source has it now (`{"title", "url", ...}` plus any current fields worth showing), or `None` when it is gone (deleted, trashed, completed). Raising `ConnectorError` with status 404 also counts as gone; other errors leave the item marked unchecked. Gone items are dropped from the local copy. All checks together get 6 seconds.

**Setup guide (`setup`).** The dashboard's setup guide gives each loaded plugin a step. Give `setup` a function that returns a `SetupGuide`: `steps` (one line of Markdown each, with links), `fields` (the settings to ask for there, as env names such as `"WEATHER_API_KEY"`; the rest stay in the Settings tab), `copy` (values to paste somewhere else, `{label: value}`, such as an OAuth redirect URI built from `PUBLIC_BASE_URL`) and `optional=True` when there is nothing to connect (those share one **Extras** step). `pick=SetupPick(field, label, options)` adds a **Find** button: `options` is `async () -> [{"name", "value"}]` from your service, and what the owner ticks is saved to `field` as `Name=value` pairs. The step shows your `status()` and its action button (a sign-in). Without `setup`, the step lists all your settings.

**Background tasks (`background`).** For work that never ends, like a chat bot waiting for messages, give `background=[loop]` with `async def loop() -> None`. The backend starts it once per space when it starts and cancels it when it stops; inside, `settings()` and the database are that space's. It starts even where the plugin is off or not set up yet, so check `"<id>" in active_plugins()` and your settings at the top of each round and `await asyncio.sleep(...)` while there is nothing to do: that way a token saved in the Settings tab takes effect without a restart. Catch errors inside the loop and back off; a loop that raises is logged and stays stopped. The Telegram plugin is an example.

Rules of thumb:
- To tell the owner something, call `core.db.notify(source, title, body, url, key=...)`. It shows in the dashboard bell and the widget can read it; `key` stops duplicates.
- To use another plugin only when it's set up (without requiring it), check `core.plugin.plugin_ready("<id>")` first, as the brief does.
- Use `core.config.local_today()` for "today", since the container runs in UTC.
- Log adds and changes with `core.db.log_activity(...)` so the brain sees them.
- To make a source's text searchable (by words and by meaning), store it with `core.db.upsert_document(source, ref, title, text, url, updated_at)`, using your plugin id as `source` and the object's id as `ref`. Unchanged text is not re-embedded. `document_stamps(source)` returns `{ref: updated_at}` so a sync can skip what hasn't changed, and `delete_documents(source, keep_refs)` drops what's gone upstream. The brain's `recall` tool then finds it; after a big sync, `await core.semantic.index_pending()` indexes right away instead of within the minute.
- Brain tools are also offered to Claude apps through the MCP server (`docs/claude-apps.md`), so write each tool's description for a reader who knows nothing about Noggin. During those calls `origin()` is `"Claude"`.
- A tool that writes somewhere the owner reads (a daily note, a journal) can label it with `core.brain.brain.origin()`: `"Capture"` during a capture, `"Brain"` in the chat. A plugin that runs the brain itself passes its own label as `brain.chat(..., origin="<Label>")`.
- A plugin that calls `brain.chat` or `brain.write` names the job and suggests a model tier: `task="<plugin id>"` (or `<id>_<job>`), and `tier="local"` for easy jobs such as filing, tagging or short prose (`"middle"` starts at the first `LLM_MIDDLE_MODELS` model). The job starts on that model and climbs to bigger ones, ending at the frontier model (Claude), if it fails or asks for help. Leave the tier out for anything that needs judgement.
- Raise `core.errors.ConnectorError` for "not configured" or upstream failures; the API turns it into a clean JSON error.
- A plugin may import another plugin's `client` if it lists it in `requires` (the money plugin uses `plugins.notion.client`).

### Syncing a source into local search

A plugin can copy what an outside app holds into the core `documents` table, so `recall` (and semantic search) finds it without calling that app. The Capacities and Notion plugins do this in a nightly job (`<id>-sync`, in their `sync.py`).

- Store objects with `core.db.upsert_document` and skip unchanged ones with `document_stamps`, as described above.
- After a listing that finished without errors, drop what's gone upstream with `core.db.delete_documents(<plugin id>, keep_refs=<refs listed>)`. Never call it after a partial listing.
- `core.sync` has the shared parts: `Pace(min_interval)` spaces out calls and retries 429 and 5xx; `state(source)` and `save_state(source, {...})` keep what the next run needs (the time of the last run, objects to retry); `index_new()` hands new text to semantic search when the core has it; `summary(...)` writes the one-line result shown in the Schedule tab.
- Register the job only when the plugin's `<ID>_SYNC` setting is on, and say in the plugin's `context` how much is copied, so the brain knows to use `recall`.


### Two-way sync

When a built-in keeps items in Noggin (tasks; later events, notes, table rows) and an outside
service has the same items, the core keeps them in step both ways (`core/twoway.py`). Two sides:

- **The built-in** lists `homes=[SyncHome(kind, get, apply, ids, accepts, refs, id_fields)]`. Items
  cross as a plain dict in the kind's own shape, with at least `title`; document the shape in the
  plugin (see `plugins/tasks/sync.py`). `apply(local_id, item)` creates (`local_id` None), changes or
  archives (`item` None) an item; `get` returns it or None when it's gone; `ids` gives the open
  items to send out on the first sync; `accepts(connector)` says whether syncing makes sense now
  (tasks: only while kept in Noggin); `refs(connector)` pairs items copied in before, so they
  aren't doubled; `id_fields` names fields holding another item's local id (a subtask's `parent`),
  which the core swaps for the service's id. After each change of its own, the built-in calls
  `core.twoway.changed(kind, local_id, op)`: `"upsert"`, `"delete"`, or an op of its own such as
  `"complete"` that its connectors understand.
- **The connector** lists `sync=[Sync(kind, pull, push, every_minutes, enabled)]`. `pull(cursor)`
  returns `Pulled(items=[Remote(external_id, item or None, updated)], cursor, full)`: what changed
  since the cursor, everything when it's None. `push(op, external_id, item)` makes one change in the
  service and returns `Pushed(external_id, updated)`; raise `ConnectorError` with the service's
  status (a 404 on a change makes the core create the item again; 429 and 5xx stop the run and
  retry next time; other refusals are listed as conflicts). Each `Sync` becomes a job
  `<id>-<kind>-sync` on the Schedule. Give the owner a setting to turn it off (`TODOIST_TWO_WAY`).

Changes a pull applies are never sent back. When both sides changed an item since the last sync,
the newer one wins (by the service's `updated` and the time of the local change), and the other
version is listed on the Memory tab under **Kept in step**, with **Put the other back**. A finish
or delete in the service always wins. `GET /api/sync` shows each connection and its conflicts.

## Dashboard: `dashboard/src/plugins/<id>/`

```
<id>/
  index.js     export default { id: "<id>", label: "Tab name", order: 5, group: "Sources", Panel, icon, examples, Bar }
  Panel.jsx    React component; receives { version, onChange }
```

- `order`: lower is higher in the desktop sidebar (and earlier in the phone's bottom bar).
- `group` (optional): the desktop sidebar section the tab sits in: `Daily`, `Money`, `Sources` or `Brain`. A new name makes a new section after those; no group puts the tab at the end.
- `whenUnset` (optional): while the backend reports the plugin as not set up, its tab shows a **Connect** card that opens the setup guide at the plugin's step, instead of the panel. Set `whenUnset: "banner"` to show the card as a banner above the panel, for a panel that still works in part.
- `icon` (optional): an SVG path on a 24x24 grid for the desktop sidebar and the phone's bottom bar.
- `examples` (optional): one or two questions shown in the brain's empty chat.
- `kinds` (optional): `{ <kind>: { label, icon, color } }` for items of several kinds. `core/Kind.jsx` shows them as a coloured badge (`<Kind kind="obsidian" />`) wherever an item with that `kind` appears, in your panel, another plugin's, or the `[[` picker. The notes plugin has `noggin` and `obsidian`; Capacities has `capacities`.
- `Bar` (optional): a component shown above every tab, like the capture box.

Style a panel with the shared scales in `src/styles.css` so it matches the rest: text sizes `--fs-xs` (12px, the smallest) to `--fs-3xl` (24px), with body text at `--fs-base`, and spacing `--sp-1` (4px) to `--sp-8` (32px), as in `font-size: var(--fs-sm); padding: var(--sp-3);`.

Show that something is loading or running with `src/core/Spinner.jsx`: `<Loading />` for a list or tab that is still loading (or `<Loading text="Looking…" />`), `<Busy>Saving…</Busy>` inside a button while it works, and `<Spinner />` on its own. They follow the text colour, so they suit light and dark.

To let the owner change or delete one of your items, open it in `src/core/EditSheet.jsx`, the same pop-up every tab uses (a bottom sheet on a phone, a card on a computer). Put the fields in its children and pass `onSave` and, when the item can be deleted, `onDelete`; both may be async and throw, and the pop-up shows the error and stays open. It draws Delete (tap twice), Cancel and Save for you. Set `canSave` to whether anything changed, send only the changed fields, and use `note` for one line such as where the change is saved and `after` for parts that save on their own (a task's subtasks). See the Money panel's `EditExpense`.

For motion, use the shared timing in `src/styles.css` (`var(--dur-fast)`, `var(--dur)`, `var(--dur-slow)` with `var(--ease)`); they drop to 0 when the system asks for less motion. To let a ticked row fade and fold away before the list refreshes, use `useLeaving()` from `src/core/motion.js` and give the row `className="leaving"` while it goes (see the Tasks panel).

The dashboard picks up every folder automatically. A tab appears only when the backend reports that plugin as enabled. Call `onChange()` after adding something so other panels and the brain's activity view refresh. If the panel calls another plugin's API, `.catch()` the error so it still works when that plugin is removed.

## Spaces

One install can hold several spaces (Personal, Work...), each with its own database, settings
and plugin list (`core/spaces.py`). A plugin works in every space when it follows three rules:

- Read settings through `per_space`, not `lru_cache`, in `settings.py`:

  ```python
  from ...core.spaces import per_space
  settings = per_space(MySettings)
  ```

  The main space reads `MY_*` from `.env`; Work reads `WORK_MY_*` and otherwise keeps the class
  defaults. Pass a second argument to change a default for other spaces only, with `{space}` for
  the space id: `per_space(NotesSettings, {"root": "/notes-{space}"})`.
- Keep data in the database (`db.*`, `kv_set`), which is already per space. An in-memory cache
  that depends on the account goes through `spaces.local(dict)` (call it to get this space's copy).
- A browser redirect that leaves the dashboard (OAuth) carries the space in its `state` and
  restores it with `with spaces.use(space):` in the callback. See the google_calendar plugin.

Scheduled jobs run once per space, in that space.

## Keeping plugins removable

Anyone who forks this should be able to delete the plugins they don't use. That works because:

- The core never imports or names a plugin. Plugins bring their own tools, routes, jobs, context, filing rules, icon and example questions.
- Hard dependencies are declared in `requires`; a plugin whose requirement is missing is dropped, and so is anything that required it.
- Optional uses of another plugin sit inside `if plugin_ready("<id>"):`.
- Tests for a plugin are in `backend/tests/test_<id>*.py`. `conftest.py` skips any test file that imports a plugin that's no longer there. Core tests (`test_api.py`, `test_plugins.py`) import no plugin.
- What else belongs to a plugin is tagged: its `.env.example` block has a header ending in `[plugin: <id>]`; its setup instructions sit between `<!-- plugin: <id> -->` and `<!-- /plugin: <id> -->`; a file that is wholly the plugin's (like `docs/money.md`) has `[plugin: <id>]` in its first five lines.

`python3 scripts/kms_plugins.py check` checks these rules (CI runs it too).

## Extra plugins

A plugin doesn't have to live in this repository. Anyone can write one and share it as its own
repository; you install it by putting its folder in `extra-plugins/` at the top of your Noggin:

```sh
python3 scripts/kms_plugins.py install https://github.com/someone/kms-weather          # shows what it is
python3 scripts/kms_plugins.py install https://github.com/someone/kms-weather --yes    # installs it
docker compose up -d --build
```

`install` clones the repository (`--ref <tag>` for a version), reads its `kms-plugin.json`, refuses a
plugin written for a newer Noggin or with a built-in plugin's id, runs its tests and keeps the folder
only if they pass (`--no-tests` skips them). `--replace` installs a new version over the old one and
puts the old one back if the new one fails. A local folder works in place of the URL. A plugin
without a manifest can still be installed by hand: `git clone <URL> extra-plugins/<id>`.

### The manifest: `kms-plugin.json`

An extra plugin describes itself in `kms-plugin.json` at the top of its folder. The Plugins tab
shows its version, author, license and source, and `install` and `check` read it:

```json
{
  "id": "weather",
  "name": "Weather",
  "version": "1.2.0",
  "kms": 1,
  "description": "Today's forecast and rain alerts.",
  "author": "Ana Example",
  "homepage": "https://github.com/example/kms-weather",
  "license": "MIT"
}
```

`id`, `name`, `version` and `kms` are required. `kms` is the plugin contract version the plugin was
written for: `PLUGIN_API` in `backend/app/core/plugin.py`, now 1. It goes up only when a change to the
contract would break existing plugins, and the Plugins tab flags a plugin written for a newer one.
`new --extra` writes a manifest for you.

An extra plugin follows exactly the same contract as a built-in one, because the backend loads
`extra-plugins/<id>/` as `app.plugins.<id>`. Only the layout differs, so that one folder holds it all:

| Part | Built-in plugin | Extra plugin |
|---|---|---|
| Backend package | `backend/app/plugins/<id>/` | `extra-plugins/<id>/` (its `__init__.py` exposes `plugin`) |
| Dashboard tab | `dashboard/src/plugins/<id>/index.js` | `extra-plugins/<id>/dashboard/index.js` |
| App helpers in the tab | `import { api } from "../../core/api.js"` | `import { api } from "@kms/core/api.js"` |
| Tests | `backend/tests/test_<id>.py` | `extra-plugins/<id>/tests/`, run with `cd backend && pytest -p tests.conftest ../extra-plugins/<id>/tests` |
| Python packages | `backend/requirements.txt` | `extra-plugins/<id>/requirements.txt`, installed when the backend starts |
| Settings | a block in `.env.example` | listed in its own README; set them in `.env` or the Settings tab |

- Start one with `python3 scripts/kms_plugins.py new <id> --extra`. It writes the backend, a tab, a
  test, a README and `requirements.txt`, with the imports above.
- `list` marks extra plugins `[extra]`, `check` checks them with the same rules, and
  `remove <id> --yes` deletes the folder.
- Relative imports work as in a built-in plugin: `from ...core.plugin import Plugin`,
  `from ...core.spaces import per_space`. Use only the core's public pieces listed in this guide.
- A built-in plugin wins over an extra one with the same id, so pick an id that isn't taken.
- `PLUGINS`, the Plugins tab, the per-space tickboxes and the Settings tab treat extra plugins like the rest.
- In Docker, the folder is mounted into the backend at `/extra-plugins` and copied into the
  dashboard build, so a new or changed extra plugin needs `docker compose up -d --build`. Elsewhere,
  `EXTRA_PLUGINS_DIR` points the backend at another folder.
- `extra-plugins/` is ignored by git except its README, so your fork doesn't track other people's
  code. To keep one of your own in your fork, remove its folder from `.gitignore`, or make it built in.

An extra plugin runs with the same access as the rest of the backend: it can read your settings,
your data and your tokens. Install only plugins whose code you have read or whose author you trust.

## The Plugins tab

The dashboard's **Plugins** tab lists every plugin there is, built in or extra, loaded or not
(`GET /api/plugins/catalog`, `core/plugin_catalog.py`). For each one it shows the description,
whether it is on and set up in the chosen space, what it requires, what requires it, what it uses
when set up (its `plugin_ready("<id>")` checks), its brain tools and jobs, and links to its tab and
its settings. Plugins that fail to import are listed with their error.

The switch on each card turns a plugin on or off (`PUT /api/plugins/switch`). Turning one on also
turns on what it `requires`; turning one off also turns off what requires it, after asking. In the
main space this saves `PLUGINS` and needs a restart (the tab offers one), because routes are mounted
at start. In another space it saves `<SPACE>_PLUGINS` and works at once. A plugin needs nothing
extra to show there; a manifest adds its version and source.

## Removing a plugin

```sh
python3 scripts/kms_plugins.py list                    # who needs what
python3 scripts/kms_plugins.py remove money            # shows the plan
python3 scripts/kms_plugins.py remove money --yes      # does it
python3 scripts/kms_plugins.py remove money --cascade --yes    # also reminders and mail, which need money
```

It deletes the plugin's folders, tests and tagged files and blocks, its rows in `docs/api.md` and `docs/features.md`, and adds a CHANGELOG line. Then it lists every other mention for you to tidy by hand. To switch a plugin off without deleting it, set `PLUGINS=` in `.env` to the ids you want.
