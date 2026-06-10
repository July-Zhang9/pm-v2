"""Skill API routes."""
from fastapi import APIRouter, Depends, Form
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.auth_deps import get_current_user
from app.core.auth_service import UserContext
from app.skills.registry import skill_registry

skill_router = APIRouter(prefix="/admin/skill-sets", tags=["skills"])


@skill_router.get("")
async def list_sets(user: UserContext = Depends(get_current_user)):
    return {"sets": [], "message": "Use DB query for full list"}


@skill_router.post("")
async def create_set(
    name: str = Form(...),
    description: str = Form(""),
    user: UserContext = Depends(get_current_user),
):
    set_id = await skill_registry.create_set(name, description)
    return {"id": set_id, "name": name}


@skill_router.post("/{set_id}/files")
async def upload_file(
    set_id: int,
    name: str = Form(...),
    content: str = Form(...),
    user: UserContext = Depends(get_current_user),
):
    ok = await skill_registry.add_file(set_id, name, content)
    return {"ok": ok}


@skill_router.post("/files/{file_id}/approve")
async def approve_file(
    file_id: int,
    user: UserContext = Depends(get_current_user),
):
    ok = await skill_registry.approve_file(file_id)
    return {"ok": ok}
