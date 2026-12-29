"""Routines that hand a prompt to Noggin count as habits when looking back for skills (needs the routines plugin)."""

import asyncio

from app.core.brain import brain
from app.plugins.routines import manage as routines, store as rstore  # skipped if either plugin is removed
from app.plugins.skills import lookback, store
from tests.test_skills_lookback import Writer, clean  # noqa: F401  (clean is an autouse fixture)


def test_routines_that_hand_a_prompt_to_noggin_are_habits(monkeypatch):
    for r in rstore.all_routines():
        rstore.delete(r["id"])
    routines.create({"name": "Sunday plan", "schedule": {"every": "week", "days": ["sun"], "at": "18:00"},
                     "prompt": "Look at next week's calendar and my open tasks and plan the week."})
    routines.create({"name": "Follows a skill", "schedule": {"every": "day", "at": "08:00"},
                     "prompt": "Follow the skill Weekly review"})
    writer = Writer('[{"habit": 1, "name": "Plan the week", "steps": "1. calendar_list next week"}]')
    monkeypatch.setattr(brain, "get_provider", lambda: writer)
    try:
        out = asyncio.run(lookback.look())
        assert out["habits"] == 1 and out["suggested"] == ["Plan the week"]
        assert 'the routine "Sunday plan"' in writer.sent[0] and "Follows a skill" not in writer.sent[0]
        assert store.find("Plan the week", status="suggested")["why"] == "Your routine Sunday plan does this on a schedule"
        assert asyncio.run(lookback.look())["new"] == 0                                    # sent once
    finally:
        for r in rstore.all_routines():
            rstore.delete(r["id"])
