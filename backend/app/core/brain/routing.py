"""Which model does a job, and in what order models are tried.

The models form a ladder, smallest first:
  1. the local tier (LLM_LOCAL_MODEL: on Ollama, or a cheaper cloud model such as Claude Haiku),
  2. any middle models (LLM_MIDDLE_MODELS, e.g. Claude Sonnet),
  3. the frontier (LLM_PROVIDER / LLM_MODEL, Claude Opus by default).
Rungs that aren't set up are skipped.

Each job names itself (`task`) and suggests where on the ladder it starts: plugins mark easy jobs
such as filing a capture or writing a brief as "local"; chat starts at "frontier". LLM_ROUTES
overrides any job, e.g. `chat=local` to try the smallest model first. A job climbs one rung at a
time when a model fails or asks for help (see brain._run), and stops at the frontier.

plan() is deterministic: the same settings, task and image flag always give the same list, so the
dashboard can show which model will answer before a message is sent (GET /api/brain/route)."""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from ..config import get_settings

FRONTIER, MIDDLE, LOCAL = "frontier", "middle", "local"
LEVELS = (LOCAL, MIDDLE, FRONTIER)
PROVIDERS = ("anthropic", "openai_compat", "ollama")

# The last time a job climbed the ladder (shown by /api/brain/models).
last_fallback: dict | None = None
# Every job that has run since the backend started: where it starts, and which model last finished it.
seen: dict[str, str] = {}
last_used: dict[str, dict] = {}


@dataclass(frozen=True)
class Rung:
    level: str     # local | middle | frontier
    provider: str  # anthropic | openai_compat | ollama
    model: str
    vision: bool   # reads images

    @property
    def label(self) -> str:
        return label(self.model)

    def as_dict(self) -> dict:
        return {**asdict(self), "label": self.label}


def label(model: str) -> str:
    """A short name for the dashboard: "claude-haiku-5-5" -> "Haiku 5.5". Other names stay as they are."""
    parts = (model or "").split("-")
    if len(parts) >= 2 and parts[0] == "claude":
        version = ".".join(p for p in parts[2:] if p.isdigit() and len(p) <= 2)
        return f"{parts[1].capitalize()} {version}".strip()
    return model or "?"


def parse_model(entry: str) -> tuple[str, str]:
    """ "claude-sonnet-5-5" -> ("anthropic", ...); "ollama:qwen3:14b" -> ("ollama", "qwen3:14b")."""
    head, sep, rest = entry.partition(":")
    if sep and head.strip().lower() in PROVIDERS:
        return head.strip().lower(), rest.strip()
    return "anthropic", entry.strip()


def ladder() -> list[Rung]:
    """Every model that is set up, smallest first. The frontier is always last."""
    s = get_settings()
    rungs = []
    if s.llm_local_model:
        kind = s.llm_local_provider.strip().lower()
        rungs.append(Rung(LOCAL, kind, s.llm_local_model, kind == "anthropic" or s.llm_local_vision))
    for entry in s.llm_middle_models.split(","):
        if entry.strip():
            kind, model = parse_model(entry)
            rungs.append(Rung(MIDDLE, kind, model, kind == "anthropic"))
    rungs.append(Rung(FRONTIER, s.llm_provider, s.llm_model, True))
    return rungs


def routes() -> dict[str, str]:
    out = {}
    for part in get_settings().llm_routes.split(","):
        task, _, level = part.partition("=")
        if task.strip() and level.strip().lower() in LEVELS:
            out[task.strip()] = level.strip().lower()
    return out


def plan(task: str, tier: str = FRONTIER, has_images: bool = False) -> list[Rung]:
    """The models a job tries, in order: from where it starts (its tier, or LLM_ROUTES) up to the
    frontier, skipping models that can't read the job's images. Never empty."""
    start = LEVELS.index(routes().get(task, tier if tier in LEVELS else FRONTIER))
    rungs = [r for r in ladder() if LEVELS.index(r.level) >= start]
    return [r for r in rungs if r.vision or not has_images or r.level == FRONTIER]


def pick(task: str, tier: str = FRONTIER, has_images: bool = False) -> str:
    """The level of the first model a job tries."""
    return plan(task, tier, has_images)[0].level


def record_use(task: str, tier: str, model: str, handoffs: int) -> None:
    seen[task] = tier
    last_used[task] = {"task": task, "model": model, "label": label(model), "handoffs": handoffs,
                       "at": datetime.now(timezone.utc).isoformat()}


def overview(default_tasks: dict[str, str]) -> dict:
    """Every model in use, for the status panel: the ladder, the models each known job tries
    (jobs that have run, jobs in LLM_ROUTES, and `default_tasks`), and the last one that answered."""
    tasks = {**default_tasks, **seen}
    tasks.update({t: tasks.get(t, FRONTIER) for t in routes()})
    jobs = [{"task": t, "models": [r.label for r in plan(t, tier)], "last": last_used.get(t)}
            for t, tier in sorted(tasks.items())]
    last = max(last_used.values(), key=lambda u: u["at"], default=None)
    return {"ladder": [r.as_dict() for r in ladder()], "tasks": jobs, "last_answer": last}


def record_fallback(task: str, reason: str, frm: str = "", to: str = "") -> None:
    global last_fallback
    last_fallback = {"task": task, "reason": reason[:300], "from": frm, "to": to,
                     "at": datetime.now(timezone.utc).isoformat()}


def done_note(calls: list[dict]) -> str:
    """Tells the next model what earlier attempts already did, so it doesn't do it twice."""
    if not calls:
        return ""
    lines = "\n".join(f"- {c['name']}({c.get('input')}) -> {str(c.get('result'))[:300]}" for c in calls)
    return ("\n\nAn earlier attempt at this request already made these tool calls, and they succeeded. "
            "Do not repeat them; finish the rest and include them in your reply:\n" + lines)
