"""Looking back for skills: now and then, Noggin reads what has happened so far (past chats, captures
and routines) for things the owner does again and again, and suggests saving them as skills.

It works in two passes so most looks cost nothing:
  1. No AI: every chat and capture becomes an "episode" (what was asked, and the set of tools used).
     Episodes that used about the same tools are grouped; a group seen at least SKILLS_REPEAT_MIN
     times, on different days, is a habit. Routines that hand a prompt to the brain are habits too.
  2. Only when there are new habits: one AI call (task "skills_lookback") turns them into at most
     three suggested skills, which wait on the Skills tab like the ones suggested after a chat.

A habit is sent to the model once, and again only after it has happened more times. The first look
covers a year, so turning this on (or updating) looks over the history already there."""

import json
import logging
import re
from datetime import date, datetime, timedelta, timezone

from ...core import db
from ...core.config import local_today, personalize
from ...core.plugin import plugin_ready
from . import store
from .settings import settings
from .suggest import OWN_TOOLS

log = logging.getLogger("kms.skills")
TASK = "skills_lookback"
MAX_HABITS = 6        # habits shown to the model in one look
MAX_SUGGESTIONS = 3   # skills suggested in one look
FIRST_LOOK_DAYS = 365
# Tools that show up in almost any chat, so they say nothing about what was being done.
COMMON = {"recall", "remember", "find", "escalate", "changes_list", "changes_confirm", "changes_undo"} | OWN_TOOLS
SIMILAR = 0.6         # share of tools two episodes must have in common to count as the same thing

PROMPT = """Below are things {owner} has done again and again with you, found in past chats, captures and \
routines. Each habit shows how often it happened, the tools you used, and what {owner} asked.

Turn the habits that are real, repeatable procedures into skills, so you do them the same way each time. \
Skip habits that are just the same kind of single entry (adding one expense, one task) and anything already \
listed under "Skills that exist". At most 3.

For each skill:
- habit: the habit's number.
- name: two to four words, such as "Weekly review".
- when: one line on the requests it is for.
- steps: a Markdown numbered list of what to do, in order, naming the tools to call and their inputs where it \
helps, and ending with what to write up. No one-off dates, amounts or names: say "this week", "last month".

Answer with JSON only, no other text: [{"habit": 1, "name": "...", "when": "...", "steps": "..."}], or [] \
when none is worth saving."""


def _day(iso: str | None) -> str:
    return (iso or "")[:10]


def _tools(names) -> set[str]:
    return {n for n in names if n and n not in COMMON}


def episodes(since: str) -> list[dict]:
    """Every chat and capture since `since` (ISO time) that used at least two different tools:
    {"kind", "ref", "day", "asked", "tools"}."""
    out = []
    for r in db.query("SELECT id, title, transcript, updated_at FROM chats WHERE updated_at >= ? ORDER BY updated_at",
                      (since,)):
        msgs = json.loads(r["transcript"])
        used = [t.get("name") for m in msgs if m.get("role") == "brain" for t in m.get("tools") or []]
        if OWN_TOOLS & set(used):
            continue  # already saved or followed as a skill
        tools = _tools(used)
        if len(tools) >= 2:
            asked = [m.get("text", "") for m in msgs if m.get("role") == "user" and m.get("text")]
            out.append({"kind": "chat", "ref": r["id"], "day": _day(r["updated_at"]), "asked": asked[:3], "tools": tools})
    for r in db.query("SELECT summary, payload, created_at FROM activity WHERE source = 'capture' AND created_at >= ? "
                      "ORDER BY id", (since,)):
        try:
            filed = (json.loads(r["payload"] or "{}") or {}).get("tools") or []
        except ValueError:
            continue
        tools = _tools(t.get("name") if isinstance(t, dict) else t for t in filed)
        if len(tools) >= 2:
            out.append({"kind": "capture", "ref": None, "day": _day(r["created_at"]), "asked": [r["summary"]],
                        "tools": tools})
    return out


def _similar(a: set, b: set) -> bool:
    return len(a & b) / len(a | b) >= SIMILAR


def habits(eps: list[dict], repeat_min: int) -> list[dict]:
    """Groups episodes that used about the same tools; keeps groups seen repeat_min times on different days,
    most frequent first. Each: {"signature", "count", "days", "first", "last", "tools", "asked", "chat_id"}."""
    groups: list[list[dict]] = []
    for e in eps:
        for g in groups:
            if _similar(e["tools"], g[0]["tools"]):
                g.append(e)
                break
        else:
            groups.append([e])
    out = []
    for g in groups:
        days = sorted({e["day"] for e in g})
        if len(g) < repeat_min or len(days) < min(repeat_min, 2):
            continue
        counts: dict[str, int] = {}
        for e in g:
            for t in e["tools"]:
                counts[t] = counts.get(t, 0) + 1
        tools = sorted(counts, key=lambda t: (-counts[t], t))
        asked = []
        for e in reversed(g):  # newest first
            for a in e["asked"]:
                a = " ".join(a.split())[:200]
                if a and a not in asked:
                    asked.append(a)
        chats = [e["ref"] for e in g if e["kind"] == "chat"]
        out.append({"signature": ",".join(sorted(g[0]["tools"])), "count": len(g), "days": len(days),
                    "first": days[0], "last": days[-1], "tools": tools[:8], "asked": asked[:4],
                    "chat_id": chats[-1] if chats else None})
    return sorted(out, key=lambda h: (-h["count"], h["first"]))


def routine_habits() -> list[dict]:
    """Routines that hand a prompt to Noggin: each is a procedure already done on a schedule."""
    if not plugin_ready("routines"):
        return []
    from ..routines import store as routines  # here: routines is optional (see AGENTS.md, rule 3)

    out = []
    for r in routines.all_routines():
        prompt = (r.get("prompt") or "").strip()
        if prompt and not re.search(r"\bskill\b", prompt, re.I):  # one that follows a skill is covered already
            # count 1: sent to the model once, and again only when the prompt changes (the signature does)
            out.append({"signature": f"routine:{r['id']}:{len(prompt)}", "routine": r["name"], "count": 1,
                        "runs": len(routines.runs(r["id"], 50)), "steps": [s.get("tool") for s in r.get("steps") or []],
                        "asked": [prompt[:400]], "chat_id": None})
    return out


def _seen() -> dict:
    raw = db.kv_get("skills_lookback:seen")
    return json.loads(raw) if raw else {}


def _fresh(found: list[dict]) -> list[dict]:
    """Habits not sent to the model before, or seen more often since."""
    seen = _seen()
    return [h for h in found if h["count"] > seen.get(h["signature"], 0)]


def _when(day: str) -> str:
    try:
        d = date.fromisoformat(day)
    except ValueError:
        return day
    return f"{d.strftime('%b')} {d.day}"


def why(h: dict) -> str:
    if h.get("routine"):
        return f"Your routine {h['routine']} does this on a schedule"
    return f"You did this {h['count']} times between {_when(h['first'])} and {_when(h['last'])}"


def material(found: list[dict]) -> str:
    lines = []
    for i, h in enumerate(found, 1):
        if h.get("routine"):
            lines.append(f"Habit {i}: the routine \"{h['routine']}\" (ran {h['runs']} times) asks you to:\n  "
                         + h["asked"][0] + (f"\n  after running: {', '.join(t for t in h['steps'] if t)}" if h["steps"] else ""))
        else:
            asked = "\n".join(f"  - \"{a}\"" for a in h["asked"])
            lines.append(f"Habit {i}: {h['count']} times on {h['days']} days, {h['first']} to {h['last']}.\n"
                         f"  Tools: {', '.join(h['tools'])}\n  {{owner}} asked:\n{asked}")
    known = [s for status in ("active", "suggested", "skipped") for s in store.all_skills(status)]
    text = "\n\n".join(lines)
    if known:
        text += "\n\nSkills that exist (don't suggest these again):\n" + "\n".join(f"- {s['name']}: {s['use_when']}" for s in known)
    return personalize(text)


def parse(reply: str) -> list[dict]:
    from .suggest import parse as parse_one

    reply = re.sub(r"<think>.*?</think>", "", reply or "", flags=re.S)
    start, end = reply.find("["), reply.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        items = json.loads(reply[start:end + 1])
    except ValueError:
        return []
    out = []
    for it in items if isinstance(items, list) else []:
        one = parse_one(json.dumps(it)) if isinstance(it, dict) else None
        if one:
            try:
                one["habit"] = int(it.get("habit") or 0)
            except (TypeError, ValueError):
                one["habit"] = 0
            out.append(one)
    return out[:MAX_SUGGESTIONS]


def last_look() -> dict | None:
    raw = db.kv_get("skills_lookback:last")
    return json.loads(raw) if raw else None


async def look(days: int | None = None) -> dict:
    """Looks back over the past `days` (default SKILLS_LOOKBACK_DAYS; a year the first time) and suggests skills
    for new habits. Returns {"at", "days", "episodes", "habits", "new", "suggested", "error"}."""
    from ...core.brain import brain  # here: the brain imports every plugin's tools

    first = last_look() is None
    days = days or (max(FIRST_LOOK_DAYS, settings().lookback_days) if first else settings().lookback_days)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    eps = episodes(since)
    found = habits(eps, max(settings().repeat_min, 2)) + routine_habits()
    fresh = _fresh(found)[:MAX_HABITS]
    out = {"at": db.now_iso(), "days": days, "episodes": len(eps), "habits": len(found), "new": len(fresh),
           "suggested": [], "error": None}
    if fresh:
        try:
            reply = await brain.write(personalize(PROMPT), material(fresh), task=TASK, tier=settings().tier or "local")
        except Exception as e:  # LLM not configured, rate limit, network...: try these habits again next time
            log.warning("looking back for skills failed: %s", e)
            out["error"] = (str(e) or type(e).__name__)[:300]
        else:
            known = {store.norm(s["name"]) for st in ("active", "suggested", "skipped") for s in store.all_skills(st)}
            for item in parse(reply):
                if store.norm(item["name"]) in known:
                    continue
                h = fresh[item["habit"] - 1] if 0 < item["habit"] <= len(fresh) else None
                s = store.create(item["name"], item["when"], item["steps"], status="suggested", source="suggested",
                                 chat_id=h["chat_id"] if h else None, why=why(h) if h else "From what you've done so far")
                known.add(store.norm(s["name"]))
                out["suggested"].append(s["name"])
            seen = _seen()
            seen.update({h["signature"]: h["count"] for h in fresh})
            db.kv_set("skills_lookback:seen", json.dumps(seen))
    db.kv_set("skills_lookback:last", json.dumps(out))
    if out["suggested"]:
        n = len(out["suggested"])
        db.notify("skills", f"Noggin suggests {n} skill{'s' if n != 1 else ''} from what you've done so far",
                  ", ".join(out["suggested"]) + ". Keep, edit or skip them on the Skills tab.", "/?tab=skills",
                  key=f"skill-lookback:{out['at']}")
    return out


def due(today: date | None = None) -> bool:
    last = last_look()
    if not last:
        return True
    try:
        then = datetime.fromisoformat(last["at"]).date()
    except (KeyError, ValueError):
        return True
    return ((today or local_today()) - then).days >= max(settings().lookback_every_days, 1)


async def job() -> str:
    if not settings().lookback:
        return "SKILLS_LOOKBACK is off"
    if not due():
        return f"Looked back on {last_look()['at'][:10]}; next look in {settings().lookback_every_days} days"
    out = await look()
    msg = f"Looked back {out['days']} days: {out['habits']} habit{'s' if out['habits'] != 1 else ''}"
    msg += f", suggested {', '.join(out['suggested'])}" if out["suggested"] else ", nothing new to suggest"
    return msg + (f" (error: {out['error']})" if out["error"] else "")
