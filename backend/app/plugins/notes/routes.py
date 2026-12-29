import asyncio

from fastapi import APIRouter
from pydantic import BaseModel

from . import elsewhere, library, vault

router = APIRouter()


def _kinds(srcs: list[dict]) -> list[dict]:
    """Where notes come from, for the filter above the list: Noggin's own folders, Obsidian
    vaults, then other apps such as Capacities. Only kinds you have are listed."""
    out = [{"kind": k, "label": label, "notes": sum(s["notes"] for s in srcs if s["kind"] == k)}
           for k, label in vault.KINDS.items() if any(s["kind"] == k for s in srcs)]
    return out + [{"kind": k, "label": elsewhere.LABELS[k], "notes": n} for k, n in elsewhere.counts().items()]


@router.get("/sources")
async def sources():
    srcs, folders = await asyncio.to_thread(lambda: (vault.source_list(), vault.folders()))
    # new_note_folder: the subfolder new notes go in when you don't name one (NOTES_NEW_NOTE_FOLDER).
    return {"sources": srcs, "folders": folders, "kinds": _kinds(srcs),
            "new_note_folder": vault.settings().new_note_folder.strip("/")}


@router.get("/search")
async def search(q: str = "", source: str | None = None, folder: str | None = None, tag: str | None = None,
                 limit: int = 50, kind: str | None = None):
    """Notes from every folder and, with no folder or tag chosen, from other apps too, taken in
    turns so each kind's best matches come first. kind keeps one: noggin, obsidian or capacities."""
    if kind in elsewhere.LABELS:
        return await elsewhere.search(q, limit)
    local = await asyncio.to_thread(vault.search, q, source=source, folder=folder, tag=tag, limit=limit, kind=kind)
    if kind or source or folder or tag:
        return local
    other = await elsewhere.search(q, limit)
    merged: list[dict] = []
    for i in range(max(len(local), len(other))):
        merged += [x[i] for x in (local, other) if i < len(x)]
    return merged[:limit]


@router.get("/note")
async def read(path: str):
    if elsewhere.is_elsewhere(path):
        return await elsewhere.read(path)
    return await asyncio.to_thread(vault.read, path)


class NewNote(BaseModel):
    title: str
    body: str = ""
    source: str | None = None
    folder: str | None = None
    tags: list[str] | None = None


@router.post("/notes")
async def create(n: NewNote):
    return vault.create(n.title, n.body, source=n.source, folder=n.folder, tags=n.tags)


class AppendIn(BaseModel):
    path: str
    text: str
    heading: str | None = None


@router.post("/note/append")
async def append(a: AppendIn):
    return vault.append(a.path, a.text, heading=a.heading)


class SaveIn(BaseModel):
    path: str
    text: str
    version: str


@router.put("/note")
async def save(s: SaveIn):
    return vault.save(s.path, s.text, s.version)


class RenameIn(BaseModel):
    path: str
    title: str
    version: str | None = None


@router.post("/note/rename")
async def rename(r: RenameIn):
    return vault.rename(r.path, r.title, r.version)


@router.post("/reindex")
async def reindex():
    return await asyncio.to_thread(vault.sync, force=True)


# --- folders: pick notes folders inside the library mount (library.py) ---

@router.get("/library")
async def library_browse(path: str = ""):
    return library.browse(path)


class NewFolder(BaseModel):
    parent: str = ""
    name: str


@router.post("/library/folders")
async def library_new_folder(f: NewFolder):
    return library.make_folder(f.parent, f.name)


class PickIn(BaseModel):
    name: str
    path: str = ""
    read_only: bool = False


@router.post("/library/sources")
async def library_add(s: PickIn):
    return library.add(s.name, s.path, s.read_only)


class PickUpdate(BaseModel):
    read_only: bool | None = None
    name: str | None = None
    kind: str | None = None  # "obsidian" or "noggin"


@router.patch("/library/sources/{name}")
async def library_update(name: str, u: PickUpdate):
    return library.update(name, read_only=u.read_only, new_name=u.name, kind=u.kind)


@router.post("/library/noggin")
async def library_noggin():
    """Start Noggin's own notes: a Noggin folder in the library, used as a notes folder."""
    return library.start_noggin()


@router.delete("/library/sources/{name}")
async def library_remove(name: str):
    return library.remove(name)
