from ...core.plugin import ToolSpec, obj_schema
from . import manage, runner, store

S = {"type": "string"}

SCHEDULE = {
    "type": "object",
    "description": "When it runs, local time. {\"every\": \"day\", \"at\": \"07:30\"}; {\"every\": \"weekday\", \"at\": "
                   "\"08:00\"}; {\"every\": \"week\", \"days\": [\"fri\"], \"at\": \"17:00\"}; {\"every\": \"month\", "
                   "\"days\": [1, \"last\"], \"at\": \"09:00\"}; {\"every\": \"hours\", \"interval\": 3, \"at\": \"08:00\", "
                   "\"until\": \"20:00\"}.",
    "properties": {"every": {"type": "string", "enum": ["day", "weekday", "week", "month", "hours"]},
                   "at": S, "days": {"type": "array", "items": {}}, "interval": {"type": "integer"}, "until": S},
    "required": ["every"],
}
STEPS = {
    "type": "array",
    "description": "Tool calls run directly, with no AI, in order. Each is {\"tool\": <a tool you have>, \"input\": {...}, "
                   "\"label\": optional heading}. Inputs and the prompt may use dates worked out on each run: {today}, "
                   "{yesterday}, {tomorrow}, {week_start}, {week_end}, {last_week_start}, {last_week_end}, {month} "
                   "(YYYY-MM), {month_start}, {month_end}, {last_month}, {last_month_start}, {last_month_end}, {year}.",
    "items": {"type": "object", "properties": {"tool": S, "input": {"type": "object"}, "label": S}, "required": ["tool"]},
}
PROMPT = {"type": "string", "description": "What the brain should do. With steps: how to write up their results (one AI "
          "call, no tools). Without steps: a request the brain carries out with all its tools, like a chat message."}
LEVEL = {"type": "string", "enum": ["", "local", "middle", "frontier"],
         "description": "Where AI starts on the model ladder. Leave empty for the default (the easy tier)."}


def _no_routines_from_routines():
    from ...core.brain.brain import origin  # here: the brain imports every plugin's tools
    if origin() == "Routine":
        raise ValueError("A routine can't add, change or delete routines.")


async def _add(a):
    _no_routines_from_routines()
    r = manage.create(a)
    return {"routine": manage.summary_line(r), "id": r["id"], "kind": r["kind"], "next_runs": r["upcoming"]}


async def _list(a):
    return [{"id": r["id"], "name": r["name"], "when": v["when"], "kind": v["kind"], "enabled": r["enabled"],
             "next_run": r["next_run"], "steps": r["steps"], "prompt": r["prompt"], "level": r["level"],
             "last_run": {k: (v["last_run"] or {}).get(k) for k in ("started_at", "ok", "output")} if v["last_run"] else None}
            for r in store.all_routines() for v in [manage.view(r)]]


async def _update(a):
    _no_routines_from_routines()
    ref = a.pop("id", None) or a.pop("name_or_id", None)
    if not ref:
        raise ValueError("Say which routine: id (or its exact name).")
    r = manage.change(ref, a)
    return {"routine": manage.summary_line(r), "id": r["id"], "kind": r["kind"]}


async def _delete(a):
    _no_routines_from_routines()
    r = manage.get(a["id"])
    store.delete(r["id"])
    return f"Deleted the routine {r['name']}."


async def _run(a):
    _no_routines_from_routines()
    r = manage.get(a["id"])
    out = await runner.run(r, "manual")
    return {"ok": out["ok"], "output": out["output"], "model": out["model"] or "no AI"}


TOOLS = [
    ToolSpec("routines_add",
             "Set up a routine: something done on a schedule, e.g. \"every Friday at 5pm, sum up my spending\". Prefer "
             "steps (tool calls that run with no AI and cost nothing); their results are sent as plain text. Add a "
             "prompt only when the result needs writing up or judgement: then one cheap AI call writes it from the "
             "steps' results. A prompt with no steps lets the brain use all its tools each run (costs the most). "
             "Results arrive as notifications. Tell the owner when it will first run.",
             obj_schema({"name": S, "schedule": SCHEDULE, "steps": STEPS, "prompt": PROMPT, "level": LEVEL,
                         "notify": {"type": "boolean", "description": "post the result as a notification (default true)"}},
                        ["name", "schedule"]),
             _add, effect="write", confirm=True),
    ToolSpec("routines_list", "The routines set up in this space: schedule, steps, prompt, next run and the last result.",
             obj_schema({}), _list),
    ToolSpec("routines_update", "Change a routine (only the fields given), or pause it (enabled false) or resume it.",
             obj_schema({"id": S, "name": S, "schedule": SCHEDULE, "steps": STEPS, "prompt": PROMPT, "level": LEVEL,
                         "notify": {"type": "boolean"}, "enabled": {"type": "boolean"}}, ["id"]),
             _update, effect="write", confirm=True),
    ToolSpec("routines_delete", "Delete a routine by id or exact name.", obj_schema({"id": S}, ["id"]), _delete, effect="delete"),
    ToolSpec("routines_run", "Run a routine now (it still runs on its schedule) and return its result.",
             obj_schema({"id": S}, ["id"]), _run),
]
