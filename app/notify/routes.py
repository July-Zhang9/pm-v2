"""Notification and bot binding API routes."""
from fastapi import APIRouter, Depends, Form
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.db import get_db
from app.core.auth_deps import get_current_user
from app.core.auth_service import UserContext
from app.notify.pusher import pusher
from app.notify.models import Bot, DeptBotBinding, NotificationTemplate, NotificationOutbox

notify_router = APIRouter(prefix="/admin/notifications", tags=["notifications"])
bot_router = APIRouter(prefix="/admin/bots", tags=["bots"])
binding_router = APIRouter(prefix="/admin/bindings", tags=["bindings"])


# ── Templates ─────────────────────────────────────────────────────

@notify_router.get("/templates")
async def list_templates(
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    result = await db.execute(select(NotificationTemplate).order_by(NotificationTemplate.name))
    templates = result.scalars().all()
    return {"templates": [{"id": t.id, "code": t.code, "name": t.name} for t in templates]}


@notify_router.post("/templates")
async def create_template(
    code: str = Form(...),
    name: str = Form(...),
    body_md: str = Form(...),
    channel: str = Form("wecom_markdown"),
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    t = NotificationTemplate(code=code, name=name, body_md=body_md, channel=channel)
    db.add(t)
    await db.flush()
    return {"id": t.id, "code": t.code}


# ── Outbox ────────────────────────────────────────────────────────

@notify_router.get("/outbox")
async def list_outbox(
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    result = await db.execute(
        select(NotificationOutbox).order_by(NotificationOutbox.created_at.desc()).limit(50)
    )
    entries = result.scalars().all()
    return {
        "entries": [
            {"id": e.id, "template_code": e.template_code, "status": e.status,
             "attempts": e.attempts, "dept_id": e.dept_id}
            for e in entries
        ]
    }


@notify_router.post("/outbox/{outbox_id}/retry")
async def retry_outbox(
    outbox_id: int,
    user: UserContext = Depends(get_current_user),
):
    await pusher.retry_outbox(outbox_id)
    return {"ok": True}


# ── Bots ──────────────────────────────────────────────────────────

@bot_router.get("")
async def list_bots(
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    result = await db.execute(select(Bot).order_by(Bot.name))
    bots = result.scalars().all()
    return {
        "bots": [
            {"id": b.id, "name": b.name, "type": b.type,
             "enabled": bool(b.enabled),
             "webhook_masked": pusher.cipher.mask(b.webhook_url)}
            for b in bots
        ]
    }


@bot_router.post("")
async def create_bot(
    name: str = Form(...),
    webhook_url: str = Form(...),
    type: str = Form("wecom_bot"),
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    encrypted = pusher.cipher.encrypt(webhook_url)
    b = Bot(name=name, webhook_url=encrypted, type=type)
    db.add(b)
    await db.flush()
    return {"id": b.id, "name": b.name}


@bot_router.delete("/{bot_id}")
async def delete_bot(
    bot_id: int,
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    b = await db.get(Bot, bot_id)
    if b:
        await db.delete(b)
        await db.flush()
    return {"ok": True}


# ── Bindings ──────────────────────────────────────────────────────

@binding_router.get("")
async def list_bindings(
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    result = await db.execute(
        select(DeptBotBinding, Bot.name)
        .join(Bot, DeptBotBinding.bot_id == Bot.id)
        .order_by(DeptBotBinding.priority)
    )
    rows = result.all()
    return {
        "bindings": [
            {"id": b.id, "dept_id": b.dept_id, "bot_id": b.bot_id,
             "bot_name": bot_name, "priority": b.priority}
            for b, bot_name in rows
        ]
    }


@binding_router.post("")
async def create_binding(
    dept_id: int = Form(...),
    bot_id: int = Form(...),
    priority: int = Form(10),
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    b = DeptBotBinding(dept_id=dept_id, bot_id=bot_id, priority=priority)
    db.add(b)
    await db.flush()
    return {"id": b.id, "dept_id": b.dept_id}


@binding_router.delete("/{binding_id}")
async def delete_binding(
    binding_id: int,
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    b = await db.get(DeptBotBinding, binding_id)
    if b:
        await db.delete(b)
        await db.flush()
    return {"ok": True}
