"""Data source service — CRUD operations and run orchestration."""
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from nanoid import generate
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.core.errors import NotFoundError, ValidationError
from app.datasources.models import DataSource as DSModel, DataSourceRun, UploadedFile
from app.datasources.registry import get_source

logger = get_logger(__name__)


class DataSourceService:
    async def list_sources(self, db: AsyncSession) -> List[DSModel]:
        result = await db.execute(select(DSModel).order_by(DSModel.name))
        return list(result.scalars().all())

    async def get_source(self, db: AsyncSession, ds_id: int) -> DSModel:
        result = await db.execute(select(DSModel).where(DSModel.id == ds_id))
        ds = result.scalar_one_or_none()
        if not ds:
            raise NotFoundError(f"Data source {ds_id} not found")
        return ds

    async def create_source(self, db: AsyncSession, **kwargs) -> DSModel:
        ds = DSModel(**kwargs)
        db.add(ds)
        await db.flush()
        return ds

    async def update_source(self, db: AsyncSession, ds_id: int, **kwargs) -> DSModel:
        ds = await self.get_source(db, ds_id)
        for key, value in kwargs.items():
            if hasattr(ds, key) and value is not None:
                setattr(ds, key, value)
        await db.flush()
        return ds

    async def delete_source(self, db: AsyncSession, ds_id: int) -> None:
        ds = await self.get_source(db, ds_id)
        await db.delete(ds)
        await db.flush()

    async def test_source(self, db: AsyncSession, ds_id: int) -> bool:
        ds = await self.get_source(db, ds_id)
        config = json.loads(ds.config_json) if ds.config_json else {}
        source = get_source(ds.type, config)
        return await source.test()

    async def preview(self, db: AsyncSession, ds_id: int, limit: int = 10) -> List[Dict[str, Any]]:
        ds = await self.get_source(db, ds_id)
        config = json.loads(ds.config_json) if ds.config_json else {}
        source = get_source(ds.type, config)
        return await source.preview(limit)

    async def run_source(
        self, db: AsyncSession, ds_id: int,
        file_path: Optional[Path] = None,
        triggered_by: str = "manual",
    ) -> DataSourceRun:
        ds = await self.get_source(db, ds_id)
        run_id = generate(size=16)

        run = DataSourceRun(
            datasource_id=ds_id,
            run_id=run_id,
            status="pending",
            started_at=datetime.utcnow(),
        )
        db.add(run)
        await db.flush()

        try:
            config = json.loads(ds.config_json) if ds.config_json else {}
            source = get_source(ds.type, config, str(file_path) if file_path else None)
            rows = await source.run(file_path)

            run.status = "success"
            run.row_count = len(rows)
            run.finished_at = datetime.utcnow()

            ds.last_run_at = datetime.utcnow()

        except Exception as e:
            run.status = "failed"
            run.error = str(e)
            run.finished_at = datetime.utcnow()
            logger.error("datasource_run_failed", extra={"ds_id": ds_id, "error": str(e)})

        await db.flush()
        return run

    async def get_runs(self, db: AsyncSession, ds_id: int) -> List[DataSourceRun]:
        result = await db.execute(
            select(DataSourceRun)
            .where(DataSourceRun.datasource_id == ds_id)
            .order_by(DataSourceRun.created_at.desc())
            .limit(50)
        )
        return list(result.scalars().all())

    # ── File upload ────────────────────────────────────────────────

    async def upload_file(
        self, db: AsyncSession, ds_id: int,
        original_name: str, content: bytes,
        uploader_id: Optional[int] = None,
    ) -> UploadedFile:
        ds = await self.get_source(db, ds_id)

        # Compute SHA256 for dedup
        file_hash = hashlib.sha256(content).hexdigest()

        # Check for duplicate
        result = await db.execute(
            select(UploadedFile).where(
                UploadedFile.sha256 == file_hash,
                UploadedFile.datasource_id == ds_id,
            )
        )
        existing = result.scalar_one_or_none()

        # Store file
        upload_dir = Path("data/excel")
        upload_dir.mkdir(parents=True, exist_ok=True)
        stored_name = f"{ds.code}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}_{original_name}"
        stored_path = upload_dir / stored_name
        stored_path.write_bytes(content)

        uf = UploadedFile(
            datasource_id=ds_id,
            original_name=original_name,
            stored_path=str(stored_path),
            sha256=file_hash,
            size=len(content),
            uploader_id=uploader_id,
            is_duplicate=1 if existing else 0,
        )
        db.add(uf)
        await db.flush()

        # If not duplicate, run the source with the uploaded file
        if not existing:
            await self.run_source(db, ds_id, stored_path, triggered_by="upload")

        return uf


# Singleton
datasource_service = DataSourceService()
