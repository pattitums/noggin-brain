from ...core.plugin import ToolSpec, obj_schema
from . import manage, store

S = {"type": "string"}
STEPS = {"type": "string", "description": "What to do, in order, as a Markdown numbered list. Name the tools to call "
         "and their inputs where it helps (\"tasks_list with filter overdue\"), and say what to write up at the end. "
         "Write it so it works next time: no one-off dates or amounts; say \"this week\" or \"last month\"."}


def _chat_id() -> str | None:
    from ...core.changes import current_turn  # here: changes imports the plugin contract
    turn = current_turn()
    return turn.conversation if turn else None


async def _list(a):
    out = {"skills": [manage.brief(s) for s in store.all_skills()]}
    waiting = len(store.all_skills("suggested"))
    if waiting:
        out["suggested"] = [manage.brief(s) for s in store.all_skills("suggested")]
        out["note"] = "Suggested skills wait for the owner on the Skills tab; skills_save with the same name keeps one."
    return out


async def _use(a):
    s = manage.get(a.get("name") or "", status="active")
    store.used(s["id"])
    return {"name": s["name"], "when": s["use_when"], "steps": s["steps"],
            "note": "Follow these steps now, with your tools. If the owner changes how it's done, offer to update the skill."}


async def _save(a):
    skill, new = manage.save(a, source="brain", chat_id=_chat_id())
    return {"saved": skill["name"], "id": skill["id"], "new": new}


async def _before_save(a):
    s = store.find(a.get("name") or "", status=None)
    return {**s, "title": s["name"]} if s else None


async def _undo_save(c):
    before = c.get("before")
    if before:
        store.restore(before)
        return f"Put the skill {before['name']} back as it was."
    sid = (c.get("result") or {}).get("id")
    if sid and store.delete(sid):
        return f"Removed the skill {(c.get('result') or {}).get('saved', '')}."
    return "The skill was already gone."


async def _delete(a):
    s = manage.get(a.get("name") or "")
    store.delete(s["id"])
    return f"Deleted the skill {s['name']}."


async def _before_delete(a):
    s = store.find(a.get("name") or "", status=None)
    return {**s, "title": s["name"]} if s else None


async def _undo_delete(c):
    before = c.get("before")
    if not before:
        return "Nothing to put back."
    store.restore(before)
    return f"Put the skill {before['name']} back."


TOOLS = [
    ToolSpec("skills_list", "The skills saved in this space (procedures you follow the same way each time), with when "
             "to use each and how often it was used, and any suggested ones waiting for the owner.",
             obj_schema({}), _list),
    ToolSpec("skills_use", "Load a saved skill's steps by name, then follow them. Call it before doing anything a saved "
             "skill covers, so it's done the way the owner settled on.",
             obj_schema({"name": S}, ["name"]), _use),
    ToolSpec("skills_save",
             "Save a procedure as a skill, so next time it's done the same way: a name (\"Weekly review\"), when to use "
             "it, and the steps. Saving with an existing skill's name replaces it (use this to improve a skill). "
             "Save only when the owner asks, or says yes after you offer.",
             obj_schema({"name": S, "when": {"type": "string", "description": "One line: the requests it is for, "
                         "e.g. \"When the owner asks for a weekly review or to plan the week\"."}, "steps": STEPS},
                        ["name", "steps"]),
             _save, effect="write", before=_before_save, undo=_undo_save, confirm=True),
    ToolSpec("skills_delete", "Delete a saved skill by name.", obj_schema({"name": S}, ["name"]), _delete,
             effect="delete", before=_before_delete, undo=_undo_delete),
]
