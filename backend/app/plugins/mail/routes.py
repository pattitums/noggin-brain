from fastapi import APIRouter
from pydantic import BaseModel

from . import service

router = APIRouter()


@router.post("/check")
async def check_now():
    """Look for new payment emails now instead of waiting for the next round."""
    return {"result": await service.check()}


@router.get("/recent")
async def recent():
    """Payments recorded from email lately, and emails that looked like payments but couldn't be read."""
    return service.recent()


@router.get("/preview")
async def preview(days: int = 30):
    """What the last `days` of your bank's emails would give, without recording anything."""
    return await service.preview(min(max(days, 1), 120))


class Rules(BaseModel):
    payees: list[dict] | None = None      # [{"payee", "name", "category"}]
    categories: list[dict] | None = None  # [{"subject", "category"}]


@router.get("/rules")
async def get_rules():
    """Payees always recorded (with their own name and category) and categories by subject."""
    return service.rules()


@router.put("/rules")
async def put_rules(body: Rules):
    """Replace the payee rules, the subject rules, or both. Saved like a change in the Settings tab."""
    return service.save_rules(body.payees, body.categories)
