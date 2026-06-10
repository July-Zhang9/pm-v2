"""Pipeline and script API routes."""
from typing import Optional

from fastapi import APIRouter, Depends, Form
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.auth_deps import get_current_user
from app.core.auth_service import UserContext
from app.pipelines.service import pipeline_service

pipeline_router = APIRouter(prefix="/admin/pipelines", tags=["pipelines"])
script_router = APIRouter(prefix="/admin/scripts", tags=["scripts"])


# ── Pipeline routes ───────────────────────────────────────────────

@pipeline_router.get("")
async def list_pipelines(
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    pipelines = await pipeline_service.list_pipelines(db)
    return {
        "pipelines": [
            {"id": p.id, "code": p.code, "name": p.name,
             "version": p.version, "status": p.status}
            for p in pipelines
        ]
    }


@pipeline_router.post("")
async def create_pipeline(
    code: str = Form(...),
    name: str = Form(...),
    description: str = Form(""),
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    p = await pipeline_service.create_pipeline(
        db, code=code, name=name, description=description,
        status="draft", created_by=user.id,
    )
    return {"pipeline": {"id": p.id, "code": p.code, "name": p.name}}


@pipeline_router.get("/{p_id}")
async def get_pipeline(
    p_id: int,
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    p = await pipeline_service.get_pipeline(db, p_id)
    return {
        "id": p.id, "code": p.code, "name": p.name,
        "description": p.description,
        "definition_json": p.definition_json,
        "draft_json": p.draft_json,
        "version": p.version, "status": p.status,
    }


@pipeline_router.put("/{p_id}")
async def update_pipeline(
    p_id: int,
    name: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    draft_json: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    kwargs = {}
    if name is not None:
        kwargs["name"] = name
    if description is not None:
        kwargs["description"] = description
    if draft_json is not None:
        kwargs["draft_json"] = draft_json
    p = await pipeline_service.update_pipeline(db, p_id, **kwargs)
    return {"pipeline": {"id": p.id, "code": p.code, "version": p.version}}


@pipeline_router.post("/{p_id}/publish")
async def publish_pipeline(
    p_id: int,
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    p = await pipeline_service.publish(db, p_id, user.id)
    return {"pipeline": {"id": p.id, "version": p.version, "status": p.status}}


@pipeline_router.post("/{p_id}/run")
async def run_pipeline(
    p_id: int,
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    run = await pipeline_service.run(db, p_id, trigger="manual")
    return {
        "run_id": run.id, "trace_id": run.trace_id,
        "status": run.status,
    }


@pipeline_router.get("/{p_id}/runs")
async def list_runs(
    p_id: int,
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    runs = await pipeline_service.get_runs(db, p_id)
    return {
        "runs": [
            {"id": r.id, "trace_id": r.trace_id, "status": r.status,
             "trigger": r.trigger, "error": r.error,
             "started_at": r.started_at.isoformat() if r.started_at else None,
             "finished_at": r.finished_at.isoformat() if r.finished_at else None}
            for r in runs
        ]
    }


@pipeline_router.get("/{p_id}/runs/{run_id}/nodes")
async def get_run_nodes(
    p_id: int,
    run_id: int,
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    nodes = await pipeline_service.get_run_nodes(db, run_id)
    return {
        "nodes": [
            {"id": n.id, "node_id": n.node_id, "node_type": n.node_type,
             "status": n.status, "error": n.error, "duration_ms": n.duration_ms}
            for n in nodes
        ]
    }


@pipeline_router.post("/draft/validate")
async def validate_draft(
    definition_json: str = Form(...),
    user: UserContext = Depends(get_current_user),
):
    return await pipeline_service.validate_draft(definition_json)


# ── Script routes ─────────────────────────────────────────────────

@script_router.get("")
async def list_scripts(
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    scripts = await pipeline_service.list_scripts(db)
    return {
        "scripts": [
            {"id": s.id, "name": s.name, "version": s.version,
             "is_active": bool(s.is_active)}
            for s in scripts
        ]
    }


@script_router.post("")
async def create_script(
    name: str = Form(...),
    code: str = Form(...),
    description: str = Form(""),
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    s = await pipeline_service.create_script(
        db, name=name, code=code, description=description, created_by=user.id,
    )
    return {"script": {"id": s.id, "name": s.name, "version": s.version}}


@script_router.post("/test")
async def test_script(
    code: str = Form(...),
    mock_input: Optional[str] = Form(None),
    user: UserContext = Depends(get_current_user),
):
    import json as _json
    mock = _json.loads(mock_input) if mock_input else {}
    return await pipeline_service.test_script(code, mock)
