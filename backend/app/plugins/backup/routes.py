from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from . import service
from .settings import settings

router = APIRouter()


@router.get("/")
async def backups():
    return {"dir": settings().dir, "mounted": service.mounted(), "backups": service.list_backups()}


@router.post("/run")
async def run():
    return await service.backup_now()


@router.get("/download/{name}")
async def download(name: str):
    if not service.NAME.match(name) or not (service.backup_dir() / name).is_file():
        raise HTTPException(404, "No such backup")
    return FileResponse(service.backup_dir() / name, media_type="application/gzip", filename=name)
