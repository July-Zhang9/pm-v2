"""Scheduler API routes."""
from fastapi import APIRouter, Depends, Form
from app.core.auth_deps import get_current_user
from app.core.auth_service import UserContext
from app.scheduler.service import scheduler_service

scheduler_router = APIRouter(prefix="/admin/schedules", tags=["schedules"])


@scheduler_router.get("")
async def list_schedules(user: UserContext = Depends(get_current_user)):
    return {"schedules": [], "message": "Use admin panel"}


@scheduler_router.post("")
async def create_schedule(
    pipeline_id: int = Form(...),
    cron_expr: str = Form(...),
    user: UserContext = Depends(get_current_user),
):
    sid = await scheduler_service.add_schedule(pipeline_id, cron_expr)
    return {"id": sid, "cron_expr": cron_expr}


@scheduler_router.post("/{schedule_id}/pause")
async def pause_schedule(schedule_id: int, user: UserContext = Depends(get_current_user)):
    await scheduler_service.pause(schedule_id)
    return {"ok": True}


@scheduler_router.post("/{schedule_id}/resume")
async def resume_schedule(schedule_id: int, user: UserContext = Depends(get_current_user)):
    await scheduler_service.resume(schedule_id)
    return {"ok": True}
