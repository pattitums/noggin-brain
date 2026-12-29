"""Semantic search: find memories, activity and documents by meaning, not only by words.

Each item is turned into a vector by an embedding model and kept in SQLite. Out of the box that is
a small built-in model (EMBED_BUILTIN_MODEL, run on the CPU in this process with fastembed/ONNX and
downloaded once into the data volume); EMBED_MODEL switches to Ollama or any OpenAI-style
/embeddings host instead. A search embeds the question, ranks items by
cosine similarity, and merges that list with the keyword (FTS) list, so exact names still win.

The fallback is keyword search: with search by meaning turned off, while the built-in model is
still downloading, or while the model can't be reached, search works as before. Indexing runs in the background (loop) and after a sync (index_pending), and
only embeds what is new or changed. When the model changes, the old vectors are dropped and
everything is embedded again with the new one. Plugins add outside text with db.upsert_document()."""

import asyncio
import logging
import os
import threading
import time

import httpx
import numpy as np

from . import db, spaces
from .config import get_settings

log = logging.getLogger("kms.semantic")

KINDS = ("memory", "activity", "document")
CHUNK_CHARS = 1200      # documents are split into pieces about this long
MAX_CHUNKS = 24         # per document; the rest of a very long page isn't embedded
BATCH = 32              # texts per embedding request
RRF_K = 60              # reciprocal rank fusion constant
RETRY_AFTER = 120       # seconds to wait after the model failed before trying again
LOOP_SECONDS = 60
CATCH_UP = 1.0          # seconds a search waits for new items to be indexed before going ahead

_state = {"down_until": 0.0, "last_error": None, "last_indexed": None}
_caches: dict[str, dict] = {}  # loaded vectors, per space
_version = 0  # bumped whenever this process writes embeddings
_index_lock = asyncio.Lock()
_seen_model: dict[str, str] = {}  # per space: the model the loop last indexed with


class EmbedError(Exception):
    pass


# --- the embedding model ---

BUILTIN_PREFIX = "builtin:"  # stored model ids of the built-in model start with this
LOCAL_BATCH = 4  # texts per run of the built-in model; small batches keep memory low

# Built-in models fastembed doesn't list itself: where to get them, and the prefixes they expect.
CUSTOM_MODELS = {
    "intfloat/multilingual-e5-small": {
        "hf": "Xenova/multilingual-e5-small", "file": "onnx/model_quantized.onnx", "dim": 384,
        "size_gb": 0.12, "query": "query: ", "doc": "passage: ",
    },
}
# Prefixes for built-in models fastembed lists (by name; others need none).
PREFIXES = {
    "intfloat/multilingual-e5-large": ("query: ", "passage: "),
    "nomic-ai/nomic-embed-text-v1.5": ("search_query: ", "search_document: "),
    "nomic-ai/nomic-embed-text-v1.5-Q": ("search_query: ", "search_document: "),
    "google/embeddinggemma-300m": ("task: search result | query: ", "title: none | text: "),
}


def builtin() -> bool:
    """True when the built-in model is the one in use (no EMBED_MODEL, EMBED_BUILTIN on)."""
    s = get_settings()
    return not s.embed_model.strip() and s.embed_builtin and bool(s.embed_builtin_model.strip())


def model() -> str:
    """The model in use, as stored with each vector ("" when search by meaning is off)."""
    s = get_settings()
    if s.embed_model.strip():
        return s.embed_model.strip()
    return BUILTIN_PREFIX + s.embed_builtin_model.strip() if builtin() else ""


def prefixes() -> tuple[str, str]:
    """(query prefix, document prefix) for the model in use."""
    s = get_settings()
    if not builtin():
        return s.embed_query_prefix, s.embed_doc_prefix
    name = s.embed_builtin_model.strip()
    if name in CUSTOM_MODELS:
        return CUSTOM_MODELS[name]["query"], CUSTOM_MODELS[name]["doc"]
    return PREFIXES.get(name, ("", ""))


def enabled() -> bool:
    return bool(model())


def available() -> bool:
    return enabled() and time.monotonic() >= _state["down_until"]


# --- the built-in model (fastembed, ONNX on the CPU) ---

_local: dict = {"key": None, "model": None, "task": None}
_background: set = set()  # keeps warm-up tasks alive until they finish
_run_lock = threading.Lock()  # one run at a time, so memory stays at one batch's worth


def _models_dir() -> str:
    return os.path.join(get_settings().data_dir, "models")


def _load_local(name: str, threads: int):
    """Loads (and the first time, downloads) a built-in model. Runs in a worker thread."""
    try:
        from fastembed import TextEmbedding
    except ImportError as e:
        raise EmbedError("the built-in model needs the fastembed package (pip install fastembed)") from e
    if name in CUSTOM_MODELS and not any(m["model"] == name for m in TextEmbedding.list_supported_models()):
        from fastembed.common.model_description import ModelSource, PoolingType
        spec = CUSTOM_MODELS[name]
        try:
            TextEmbedding.add_custom_model(model=name, pooling=PoolingType.MEAN, normalization=True,
                                           sources=ModelSource(hf=spec["hf"]), dim=spec["dim"],
                                           model_file=spec["file"], size_in_gb=spec["size_gb"])
        except ValueError:  # already registered
            pass
    log.info("loading the built-in embedding model %s (downloads once into %s)", name, _models_dir())
    os.makedirs(_models_dir(), exist_ok=True)
    m = TextEmbedding(name, cache_dir=_models_dir(), threads=max(1, threads), enable_cpu_mem_arena=False)
    log.info("built-in embedding model %s is ready", name)
    return m


def local_loading() -> bool:
    """True while the built-in model is being downloaded or loaded."""
    task = _local["task"]
    return task is not None and not task.done()


async def _local_model():
    """The loaded built-in model, loading it first if needed (several callers share one load)."""
    s = get_settings()
    key = (s.embed_builtin_model.strip(), max(1, s.embed_threads))
    if _local["key"] == key and _local["model"] is not None:
        return _local["model"]
    task = _local["task"]
    if _local["key"] != key or task is None or task.get_loop() is not asyncio.get_running_loop():
        _local.update(key=key, model=None, task=asyncio.ensure_future(asyncio.to_thread(_load_local, *key)))
    task = _local["task"]
    try:
        m = await asyncio.shield(task)
    except Exception:
        if _local["task"] is task:
            _local["task"] = None  # try again after RETRY_AFTER
        raise
    if _local["key"] == key:
        _local["model"] = m
    return m


def warm_up() -> None:
    """Starts loading the built-in model in the background, so a search doesn't wait for it."""
    if builtin() and available() and _local["model"] is None and not local_loading():
        async def load():
            try:
                await _local_model()
            except Exception as e:  # shows in status; search uses words meanwhile
                _down(f"{type(e).__name__}: {e}")
        task = asyncio.ensure_future(load())
        _background.add(task)
        task.add_done_callback(_background.discard)


def ready() -> bool:
    """True when a search can use the model now. While the built-in model is still downloading or
    loading it is False (and loading starts), so a search matches words instead of waiting."""
    if not available():
        return False
    if builtin() and _local["model"] is None:
        warm_up()
        return False
    return True


_questions = 0  # searches waiting for their question's vector


def _run_local(m, texts: list[str]) -> list:
    """Embeds a few texts at a time and lets a waiting search go first in between, so indexing a
    big sync never holds up a search for more than one small batch."""
    out: list = []
    for i in range(0, len(texts), LOCAL_BATCH):
        until = time.monotonic() + 2
        while i and _questions and time.monotonic() < until:
            time.sleep(0.002)
        with _run_lock:
            out += m.embed(texts[i:i + LOCAL_BATCH], batch_size=LOCAL_BATCH)
    return out


async def _embed_local(texts: list[str]) -> list:
    m = await _local_model()
    return await asyncio.to_thread(_run_local, m, texts)


transport: httpx.AsyncBaseTransport | None = None  # tests swap in a mock


async def _embed_http(texts: list[str]) -> list[list[float]]:
    s = get_settings()
    async with httpx.AsyncClient(timeout=s.embed_timeout, transport=transport) as c:
        if s.embed_provider == "openai_compat":
            url = (s.embed_url or s.openai_compat_base_url).rstrip("/")
            key = s.embed_api_key or s.openai_compat_api_key
            r = await c.post(f"{url}/embeddings", json={"model": model(), "input": texts},
                             headers={"Authorization": f"Bearer {key}"} if key else {})
            if r.status_code >= 400:
                raise EmbedError(f"{url} answered {r.status_code}: {r.text[:200]}")
            data = sorted(r.json()["data"], key=lambda d: d.get("index", 0))
            return [d["embedding"] for d in data]
        url = (s.embed_url or s.llm_local_url).rstrip("/")
        r = await c.post(f"{url}/api/embed", json={"model": model(), "input": texts, "truncate": True})
        if r.status_code >= 400:
            raise EmbedError(f"Ollama answered {r.status_code}: {r.text[:200]}")
        return r.json()["embeddings"]


async def embed(texts: list[str]) -> np.ndarray:
    """Unit-length float32 vectors, one row per text. Raises EmbedError when the model can't be used."""
    if not available():
        raise EmbedError(_state["last_error"] or "search by meaning is off (EMBED_BUILTIN=false and no EMBED_MODEL)")
    try:
        vecs = await (_embed_local(texts) if builtin() else _embed_http(texts))
    except EmbedError as e:
        _down(str(e))
        raise
    except asyncio.CancelledError:
        raise
    except Exception as e:  # network errors, bad answers, a failed download or a broken model file
        _down(f"{type(e).__name__}: {e}")
        raise EmbedError(_state["last_error"]) from e
    if len(vecs) != len(texts):
        _down(f"asked for {len(texts)} vectors, got {len(vecs)}")
        raise EmbedError(_state["last_error"])
    arr = np.asarray(vecs, dtype=np.float32)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    _state["last_error"] = None
    return arr / np.where(norms == 0, 1, norms)


def retry_now() -> None:
    """Forget a recent failure, so the next call tries the model again."""
    _state["down_until"] = 0.0


def _down(error: str) -> None:
    log.warning("embedding model unavailable: %s", error)
    _state["last_error"] = error
    _state["down_until"] = time.monotonic() + RETRY_AFTER


# --- indexing ---

def chunks(title: str, text: str) -> list[str]:
    """Splits a document into pieces of about CHUNK_CHARS, on paragraph breaks where possible.
    Each piece starts with the title, so a piece still says what it is about."""
    head = f"{title.strip()}\n" if title and title.strip() else ""
    paras = [p.strip() for p in (text or "").split("\n\n") if p.strip()]
    out, cur = [], ""
    for p in paras:
        while len(p) > CHUNK_CHARS:  # one huge paragraph: cut it
            if cur:
                out.append(cur)
                cur = ""
            out.append(p[:CHUNK_CHARS])
            p = p[CHUNK_CHARS:]
        if cur and len(cur) + len(p) + 2 > CHUNK_CHARS:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        out.append(cur)
    return [head + c for c in out[:MAX_CHUNKS]] or ([head.strip()] if head else [])


def _pending(kind: str, limit: int) -> list[tuple[int, list[str]]]:
    m = model()
    missing = "NOT EXISTS (SELECT 1 FROM embeddings e WHERE e.kind = ? AND e.item_id = x.id AND e.model = ?)"
    if kind == "memory":
        rows = db.query(f"SELECT id, text FROM memories x WHERE {missing} ORDER BY id DESC LIMIT ?", (kind, m, limit))
        return [(r["id"], [r["text"]]) for r in rows]
    if kind == "activity":
        rows = db.query(f"SELECT id, summary FROM activity x WHERE {missing} ORDER BY id DESC LIMIT ?", (kind, m, limit))
        return [(r["id"], [r["summary"]]) for r in rows]
    rows = db.query(f"SELECT id, title, text FROM documents x WHERE {missing} ORDER BY id DESC LIMIT ?", (kind, m, limit))
    return [(r["id"], chunks(r["title"], r["text"])) for r in rows]


async def index_pending(limit: int = 500) -> int:
    """Embeds up to `limit` items that have no vectors for the current model yet (newest first).
    Returns how many were indexed. Safe to call any time; does nothing when search by meaning is off."""
    global _version
    if not available():
        return 0
    async with _index_lock:
        done = 0
        prefix = prefixes()[1]
        for kind in KINDS:
            items = [(i, [p for p in parts if p.strip()]) for i, parts in _pending(kind, limit - done)]
            items = [(i, parts or ["(empty)"]) for i, parts in items]
            while items:
                batch, size = [], 0
                while items and (not batch or size + len(items[0][1]) <= BATCH):
                    batch.append(items.pop(0))
                    size += len(batch[-1][1])
                texts = [p for _, parts in batch for p in parts]
                try:
                    vecs = await embed([prefix + t for t in texts])
                except EmbedError:
                    return done
                rows, k = [], 0
                for item_id, parts in batch:
                    for n, part in enumerate(parts):
                        rows.append((kind, item_id, n, model(), part, vecs[k].tobytes()))
                        k += 1
                with db._lock:
                    c = db.conn()
                    c.executemany("INSERT OR REPLACE INTO embeddings(kind, item_id, chunk, model, text, vector) "
                                  "VALUES (?,?,?,?,?,?)", rows)
                    c.commit()
                _version += 1
                done += len(batch)
            if done >= limit:
                break
        if done:
            _state["last_indexed"] = db.now_iso()
        return done


def _prune() -> None:
    """Drops vectors of deleted items and of models no longer in use."""
    global _version
    if model():  # turned off: keep the vectors, in case it's turned back on
        db.execute("DELETE FROM embeddings WHERE model != ?", (model(),))
    db.execute("DELETE FROM embeddings WHERE kind = 'memory' AND item_id NOT IN (SELECT id FROM memories)")
    db.execute("DELETE FROM embeddings WHERE kind = 'document' AND item_id NOT IN (SELECT id FROM documents)")
    _version += 1


def check_model() -> bool:
    """Drops old vectors when the model changed since the last pass in this space (they are then
    embedded again with the new model). Returns True when it changed."""
    m, space = model(), spaces.current()
    if _seen_model.get(space) == m:
        return False
    if space in _seen_model:
        log.info("embedding model changed to %s in %s: indexing everything again", m or "(off)", space)
    _seen_model[space] = m
    _prune()
    return True


async def loop() -> None:
    """Background indexer: keeps vectors up to date while the backend runs. Settings can change
    while it runs (Settings tab), so it checks the model on every pass."""
    while True:
        warm_up()
        for space in spaces.ids():
            with spaces.use(space):
                try:
                    check_model()
                    while await index_pending() > 0:
                        await asyncio.sleep(0)
                except Exception:
                    log.exception("semantic indexing failed in %s", space)
        await asyncio.sleep(LOOP_SECONDS)


def status() -> dict:
    """What the Memory tab shows: model, whether it works, and how much is indexed."""
    s = get_settings()
    m = model()
    totals = {
        "memory": db.query("SELECT COUNT(*) AS n FROM memories")[0]["n"],
        "activity": db.query("SELECT COUNT(*) AS n FROM activity")[0]["n"],
        "document": db.query("SELECT COUNT(*) AS n FROM documents")[0]["n"],
    }
    indexed = {k: 0 for k in KINDS}
    if m:
        for r in db.query("SELECT kind, COUNT(DISTINCT item_id) AS n FROM embeddings WHERE model = ? GROUP BY kind", (m,)):
            indexed[r["kind"]] = r["n"]
    loading = builtin() and _local["model"] is None and (local_loading() or not _state["last_error"])
    return {
        "mode": "semantic" if available() and not loading else "keyword",
        "provider": ("builtin" if builtin() else s.embed_provider) if m else None,
        "model": (m.removeprefix(BUILTIN_PREFIX) if m else None),
        "loading": loading,
        "error": _state["last_error"], "last_indexed": _state["last_indexed"],
        "items": {k: {"indexed": min(indexed[k], totals[k]), "total": totals[k]} for k in KINDS},
        "documents_by_source": db.count_documents(),
    }


# --- search ---

def _matrix() -> tuple[list[tuple[str, int, int]], np.ndarray]:
    m = model()
    _cache = _caches.setdefault(spaces.current(), {"model": None, "version": -1})
    if _cache["model"] != m or _cache["version"] != _version:
        rows = db.query("SELECT kind, item_id, chunk, vector FROM embeddings WHERE model = ?", (m,))
        keys = [(r["kind"], r["item_id"], r["chunk"]) for r in rows]
        mat = np.vstack([np.frombuffer(r["vector"], dtype=np.float32) for r in rows]) if rows else np.zeros((0, 1), np.float32)
        _cache.update(model=m, version=_version, keys=keys, mat=mat)
    return _cache["keys"], _cache["mat"]


async def _catch_up() -> None:
    """Indexes what was added in the last minute, without holding up a search: nothing to wait for
    while the background index is at it already, and at most CATCH_UP seconds otherwise (the rest
    carries on in the background). Words still find what isn't indexed yet."""
    if _index_lock.locked():
        return
    task = asyncio.ensure_future(index_pending(limit=64))
    _background.add(task)
    task.add_done_callback(_background.discard)
    done, _ = await asyncio.wait({task}, timeout=CATCH_UP)
    if done:
        task.result()


async def _by_meaning(q: str, kinds: tuple[str, ...], limit: int) -> dict[str, list[tuple[int, float, int]]] | None:
    """{kind: [(item id, similarity, best chunk)]}, best first. None when the model can't be used."""
    if not ready():
        return None
    global _questions
    await _catch_up()
    _questions += 1
    try:
        qv = (await embed([prefixes()[0] + q]))[0]
    except EmbedError:
        return None
    finally:
        _questions -= 1
    keys, mat = _matrix()
    if keys and mat.shape[1] != qv.shape[0]:
        return None
    if not keys:
        return {k: [] for k in kinds}
    sims = mat @ qv
    floor = get_settings().embed_min_score
    best: dict[tuple[str, int], tuple[float, int]] = {}
    for idx in np.argsort(-sims):
        sim = float(sims[idx])
        if sim < floor:
            break
        kind, item_id, chunk = keys[idx]
        if kind in kinds and (kind, item_id) not in best:
            best[(kind, item_id)] = (sim, chunk)
    out: dict[str, list] = {k: [] for k in kinds}
    for (kind, item_id), (sim, chunk) in best.items():
        if len(out[kind]) < limit:
            out[kind].append((item_id, sim, chunk))
    return out


async def similar(kind: str, item_id: int, limit: int = 10, kinds: tuple[str, ...] = ("document",),
                  source: str | None = None) -> list[dict] | None:
    """Items nearest in meaning to one already-indexed item (say, a document): the mean of its
    chunk vectors against everything else. [{"kind", "id", "score"}], best first, the item itself
    left out; documents can be limited to one `source`. None when the model can't be used or the
    item has no vectors yet."""
    if not ready():
        return None
    await _catch_up()
    keys, mat = _matrix()
    mine = [i for i, (k, iid, _) in enumerate(keys) if k == kind and iid == item_id]
    if not mine:
        return None
    v = mat[mine].mean(axis=0)
    norm = float(np.linalg.norm(v))
    if norm == 0:
        return None
    sims = mat @ (v / norm)
    allowed = None
    if source and "document" in kinds:
        allowed = {r["id"] for r in db.query("SELECT id FROM documents WHERE source = ?", (source,))}
    floor = get_settings().embed_min_score
    best: dict[tuple[str, int], float] = {}
    for idx in np.argsort(-sims):
        sim = float(sims[idx])
        if sim < floor:
            break
        k, iid, _ = keys[idx]
        if k not in kinds or (k == kind and iid == item_id) or (k, iid) in best:
            continue
        if allowed is not None and k == "document" and iid not in allowed:
            continue
        best[(k, iid)] = sim
        if len(best) >= limit:
            break
    return [{"kind": k, "id": iid, "score": round(sim, 3)} for (k, iid), sim in best.items()]


def _fuse(keyword_ids: list[int], meaning: list[tuple[int, float, int]]) -> list[tuple[int, str, float | None]]:
    """Reciprocal rank fusion of the two lists: (id, how it matched, similarity)."""
    score: dict[int, float] = {}
    how: dict[int, set] = {}
    sim = {i: s for i, s, _ in meaning}
    for rank, i in enumerate(keyword_ids):
        score[i] = score.get(i, 0) + 1 / (RRF_K + rank)
        how.setdefault(i, set()).add("words")
    for rank, (i, _, _) in enumerate(meaning):
        score[i] = score.get(i, 0) + 1 / (RRF_K + rank)
        how.setdefault(i, set()).add("meaning")
    ordered = sorted(score, key=lambda i: -score[i])
    return [(i, "both" if len(how[i]) == 2 else next(iter(how[i])), sim.get(i)) for i in ordered]


def _safe(fn, *args):
    try:
        return fn(*args)
    except Exception:  # an FTS syntax edge case must not break search
        log.exception("keyword search failed")
        return []


async def search(q: str, limit: int = 10, kinds: tuple[str, ...] = KINDS, source: str | None = None) -> dict:
    """Memories, activity and documents that match `q` by words or by meaning.
    Returns {"mode": "semantic" | "keyword", "memories": [...], "activity": [...], "documents": [...]};
    each item has "match": words | meaning | both, and "score" (cosine similarity) when it matched by meaning.
    `source` limits documents to one source."""
    kinds = tuple(k for k in kinds if k in KINDS)
    meaning = await _by_meaning(q, kinds, limit * 2)
    out: dict = {"mode": "keyword" if meaning is None else "semantic"}
    meaning = meaning or {}

    if "memory" in kinds:
        kw = _safe(db.search_memories, q, limit * 2)
        rows = {r["id"]: r for r in kw}
        items = []
        for i, how, sim in _fuse([r["id"] for r in kw], meaning.get("memory", [])):
            r = rows.get(i) or next(iter(db.query("SELECT * FROM memories WHERE id = ?", (i,))), None)
            if r:
                items.append({**r, "match": how, "score": round(sim, 3) if sim is not None else None})
        out["memories"] = items[:limit]

    if "activity" in kinds:
        kw = _safe(db.search_activity, q, limit * 2)
        rows = {r["id"]: r for r in kw}
        items = []
        for i, how, sim in _fuse([r["id"] for r in kw], meaning.get("activity", [])):
            r = rows.get(i) or next(iter(db.query(
                "SELECT id, source, action, summary, created_at FROM activity WHERE id = ?", (i,))), None)
            if r:
                items.append({**r, "match": how, "score": round(sim, 3) if sim is not None else None})
        out["activity"] = items[:limit]

    if "document" in kinds:
        kw = _safe(db.search_documents, q, limit * 2, source)
        rows = {r["id"]: r for r in kw}
        chunk_of = {i: c for i, _, c in meaning.get("document", [])}
        items = []
        for i, how, sim in _fuse([r["id"] for r in kw], meaning.get("document", [])):
            r = rows.get(i)
            if r is None:
                d = db.get_document(i)
                if not d or (source and d["source"] != source):
                    continue
                part = db.query("SELECT text FROM embeddings WHERE kind = 'document' AND item_id = ? AND chunk = ? "
                                "AND model = ?", (i, chunk_of.get(i, 0), model()))
                snippet = part[0]["text"] if part else d["text"]
                if d["title"] and snippet.startswith(d["title"]):
                    snippet = snippet[len(d["title"]):].strip()
                r = {k: d[k] for k in ("id", "source", "ref", "title", "url", "updated_at")}
                r["snippet"] = snippet[:400] + ("…" if len(snippet) > 400 else "")
            items.append({**r, "match": how, "score": round(sim, 3) if sim is not None else None})
        out["documents"] = items[:limit]
    return out
