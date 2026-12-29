from fastapi import APIRouter
from pydantic import BaseModel

from ...core import changes, db
from . import client
from .settings import settings

router = APIRouter()


@router.get("/databases")
async def databases():
    out = []
    order = settings().column_map
    for label, db_id in settings().db_map.items():
        try:
            out.append({"label": label, "id": db_id, "schema": client.schema(await client.data_source(label)),
                        "columns": order.get(label, [])})
        except Exception as e:
            out.append({"label": label, "id": db_id, "error": str(e)})
    return out


@router.get("/databases/{database}/rows")
async def rows(database: str, limit: int = 25):
    return await client.query(database, limit)


class RowIn(BaseModel):
    values: dict
    body: str | None = None


@router.post("/databases/{database}/rows")
async def add_row(database: str, row: RowIn):
    page = await client.create_page(database, row.values, row.body)
    title = next((str(v) for v in row.values.values() if v), "")
    db.log_activity("notion", "add", f"Row in {database}: {title[:200]}", page)
    return page


class RowPatch(BaseModel):
    values: dict


@router.patch("/databases/{database}/rows/{page_id}")
async def update_row(database: str, page_id: str, patch: RowPatch):
    page = await client.update_page(database, page_id, patch.values)
    db.log_activity("notion", "update", f"Updated row in {database}: {list(patch.values)}", page)
    return page


@router.delete("/databases/{database}/rows/{page_id}")
async def delete_row(database: str, page_id: str):
    """Moves a row to Notion's trash through the brain's own tool, so it's listed under Changes with Undo."""
    from .tools import TOOLS
    spec = next(t for t in TOOLS if t.name == "notion_delete")
    return await changes.call(spec, {"page_id": page_id}, via="Dashboard")
