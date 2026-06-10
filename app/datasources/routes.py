"""Data source API routes."""
import json
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.auth_deps import get_current_user, require_permission
from app.core.auth_service import UserContext
from app.datasources.service import datasource_service

datasource_router = APIRouter(prefix="/admin/datasources", tags=["datasources"])


@datasource_router.get("")
async def list_sources(
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    sources = await datasource_service.list_sources(db)
    return {
        "sources": [
            {
                "id": s.id, "code": s.code, "name": s.name,
                "type": s.type, "status": s.status,
                "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
            }
            for s in sources
        ]
    }


@datasource_router.post("")
async def create_source(
    code: str = Form(...),
    name: str = Form(...),
    type: str = Form("excel_upload"),
    config_json: str = Form("{}"),
    description: str = Form(""),
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    ds = await datasource_service.create_source(
        db, code=code, name=name, type=type,
        config_json=config_json, description=description,
        created_by=user.id,
    )
    return {"datasource": {"id": ds.id, "code": ds.code, "name": ds.name}}


@datasource_router.get("/{ds_id}")
async def get_source(
    ds_id: int,
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    ds = await datasource_service.get_source(db, ds_id)
    return {
        "id": ds.id, "code": ds.code, "name": ds.name,
        "type": ds.type, "config_json": ds.config_json,
        "status": ds.status, "description": ds.description,
    }


@datasource_router.post("/{ds_id}/test")
async def test_source(
    ds_id: int,
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    ok = await datasource_service.test_source(db, ds_id)
    return {"ok": ok}


@datasource_router.post("/{ds_id}/preview")
async def preview_source(
    ds_id: int,
    limit: int = 10,
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    rows = await datasource_service.preview(db, ds_id, limit)
    return {"rows": rows, "count": len(rows)}


@datasource_router.post("/{ds_id}/run")
async def run_source(
    ds_id: int,
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    run = await datasource_service.run_source(db, ds_id, triggered_by="manual")
    return {"run_id": run.run_id, "status": run.status, "row_count": run.row_count}


@datasource_router.get("/{ds_id}/runs")
async def list_runs(
    ds_id: int,
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    runs = await datasource_service.get_runs(db, ds_id)
    return {
        "runs": [
            {"id": r.id, "run_id": r.run_id, "status": r.status,
             "row_count": r.row_count, "error": r.error,
             "started_at": r.started_at.isoformat() if r.started_at else None}
            for r in runs
        ]
    }


@datasource_router.post("/upload")
async def upload_file(
    ds_id: int = Form(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    content = await file.read()
    uf = await datasource_service.upload_file(
        db, ds_id, file.filename or "unknown", content, uploader_id=user.id,
    )
    return {
        "id": uf.id, "original_name": uf.original_name,
        "sha256": uf.sha256, "size": uf.size,
        "is_duplicate": bool(uf.is_duplicate),
    }
