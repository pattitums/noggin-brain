"""Find a setting by what it's for, not only by its name: "calendar sign in" finds
GOOGLE_CLIENT_ID, "how often" finds the refresh minutes, "password" finds the tokens.

Each setting is matched on the words of its name, its group (the plugin's name and id), its
plain-word label and explanation (EXPLAIN in its settings module), help and how-to text, and any keywords its settings class gives it with
Field(json_schema_extra={"keywords": "..."}). Query words are widened with a small list of
everyday synonyms below. When search by meaning is on (the built-in model or EMBED_MODEL), the
embedding model scores every setting too, so a question in your own words finds the right one; the
setting texts are embedded once per model and kept in memory.

The synonyms are generic words only: the core never names a plugin, so a plugin that wants
its own words found adds keywords to its fields."""

import hashlib
import logging
import re

import numpy as np

log = logging.getLogger("kms.settings")

# Words that mean the same thing when looking for a setting. Each group is one idea.
SYNONYMS = [
    "sign in signin login log logon auth authenticate authentication oauth connect account credentials client",
    "token key secret password api apikey credential access",
    "time when hour schedule daily nightly morning clock at",
    "often frequency interval refresh minutes every period",
    "turn on off enable disable toggle switch show hide",
    "model llm ai brain claude gpt ollama provider",
    "local small cheap cheaper fast smaller",
    "folder directory path location dir mount",
    "copy sync backup mirror offline store",
    "list database databases table db",
    "column columns field fields property properties order",
    "colour color colours colors",
    "currency money locale format number",
    "zone timezone tz",
    "name owner me",
    "search find meaning embed embedding embeddings semantic",
    "remind reminder reminders notify notification alert nudge",
    "url address link server host endpoint base",
    "limit max maximum most cap",
    "wait timeout seconds slow",
    "keep retain how many history",
    "skip exclude ignore leave hide",
    "space spaces work personal",
    "restart reload",
]
_GROUPS = [set(g.split()) for g in SYNONYMS]
STOP = {"a", "an", "the", "to", "of", "for", "my", "i", "in", "on", "and", "or", "is", "it", "how", "do",
        "does", "what", "where", "which", "set", "setting", "settings", "change", "with", "from", "up"}
# Kept as one word so "sign in" and "log in" don't lose their meaning to the stop list.
PHRASES = {"sign in": "signin", "log in": "login", "turn on": "enable", "turn off": "disable", "how often": "often",
           "time zone": "timezone", "api key": "apikey"}

W_NAME, W_GROUP, W_KEYWORD, W_HELP = 3.0, 2.5, 2.5, 1.0
SYNONYM_FACTOR = 0.6


def _stem(w: str) -> str:
    for end in ("ing", "ies", "es", "ed", "s"):
        if len(w) > len(end) + 2 and w.endswith(end):
            return w[: -len(end)] + ("y" if end == "ies" else "")
    return w


def words(text: str) -> list[str]:
    text = text.lower().replace("_", " ")
    for phrase, one in PHRASES.items():
        text = re.sub(rf"\b{phrase}\b", one, text)
    return [w for w in re.findall(r"[a-z0-9]+", text) if w not in STOP]


def _widen(word: str) -> set[str]:
    """The word's stem and the stems of its synonyms."""
    out = set()
    for g in _GROUPS:
        if word in g or _stem(word) in {_stem(x) for x in g}:
            out |= {_stem(x) for x in g}
    out.discard(_stem(word))
    return out


def _bags(f: dict, group: dict) -> dict[str, set[str]]:
    stems = lambda text: {_stem(w) for w in words(text)}  # noqa: E731
    return {
        "name": stems(f["key"]) | stems(f.get("name", "")),
        "group": stems(group.get("name", "")) | stems(group.get("id", "")),
        "keyword": stems(f.get("keywords", "")) | stems(f.get("label", "")),
        "help": stems(" ".join(f.get(k, "") or "" for k in ("help", "how", "what", "example", "get"))),
    }


WEIGHTS = {"name": W_NAME, "group": W_GROUP, "keyword": W_KEYWORD, "help": W_HELP}


def _word_score(q: str, bags: dict[str, set[str]]) -> tuple[float, str | None]:
    """Best score for one query word, and where it matched."""
    stem, wide = _stem(q), _widen(q)
    best, where = 0.0, None
    for bag, ws in bags.items():
        w = WEIGHTS[bag]
        if stem in ws:
            score = w
        elif len(stem) >= 4 and any(x.startswith(stem) for x in ws):
            score = w * 0.8  # "calend" while typing
        elif wide & ws:
            score = w * SYNONYM_FACTOR
        else:
            continue
        if score > best:
            best, where = score, bag
    return best, where


def by_words(q: str, groups: list[dict]) -> dict[str, float]:
    """Score (0-1) per setting key from the words alone. Settings matching more of the query's
    words come first; one that matches none is left out."""
    qs = list(dict.fromkeys(words(q)))
    if not qs:
        return {}
    out = {}
    for g in groups:
        for f in g["fields"]:
            bags = _bags(f, g)
            scores = [_word_score(w, bags)[0] for w in qs]
            hit = sum(1 for s in scores if s)
            if not hit:
                continue
            # Share of the words found matters most, then how well they matched.
            out[f["key"]] = 0.7 * hit / len(qs) + 0.3 * sum(scores) / (len(qs) * W_NAME)
    return out


def doc(f: dict, group: dict) -> str:
    """The text the embedding model reads for a setting."""
    name = f.get("label") or f["key"].replace("_", " ").lower()
    return " ".join(x for x in (f"{group.get('name', '')}: {name}.", f.get("what") or f.get("help", ""),
                                f.get("get", ""), f.get("keywords", "")) if x)


_vectors: dict[str, np.ndarray] = {}  # sha1(model + text) -> unit vector


async def by_meaning(q: str, groups: list[dict]) -> dict[str, float] | None:
    """Cosine similarity per setting key, or None when search by meaning isn't set up or fails."""
    from . import semantic
    if not semantic.ready():
        return None
    model = semantic.model()
    query_prefix, doc_prefix = semantic.prefixes()
    items = [(f["key"], doc(f, g)) for g in groups for f in g["fields"]]
    ids = {k: hashlib.sha1(f"{model}\n{t}".encode()).hexdigest() for k, t in items}
    missing = [(k, t) for k, t in items if ids[k] not in _vectors]
    try:
        if missing:
            for i in range(0, len(missing), 64):
                part = missing[i:i + 64]
                for (k, _), v in zip(part, await semantic.embed([doc_prefix + t for _, t in part])):
                    _vectors[ids[k]] = v
        qv = (await semantic.embed([query_prefix + q]))[0]
    except Exception as e:  # noqa: BLE001 - the words still work
        log.info("settings search by meaning skipped: %s", e)
        return None
    return {k: float(np.dot(_vectors[ids[k]], qv)) for k, _ in items}


async def search(q: str, groups: list[dict], limit: int = 25) -> dict:
    """Settings that fit the query, best first: [{key, group, score}], and whether meaning was used."""
    from .config import get_settings
    words_ = by_words(q, groups)
    meaning = await by_meaning(q, groups)
    scores = dict(words_)
    if meaning is not None:
        floor = get_settings().embed_min_score
        for k, sim in meaning.items():
            if sim >= floor:
                # Meaning alone can bring a setting in; words and meaning together rank highest.
                scores[k] = 0.6 * words_.get(k, 0.0) + 0.6 * sim
            elif k in scores:
                scores[k] = 0.6 * scores[k] + 0.3 * max(sim, 0.0)
    group_of = {f["key"]: g["id"] for g in groups for f in g["fields"]}
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])[:limit]
    return {"q": q, "meaning": meaning is not None,
            "results": [{"key": k, "group": group_of[k], "score": round(s, 3)} for k, s in ranked]}
