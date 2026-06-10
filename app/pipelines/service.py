"""Pipeline service — CRUD operations."""
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.pipelines.models import Pipeline, PipelineRun, PipelineNodeRun, Script, ScriptRun
from app.pipelines.engine import pipeline_engine
from app.pipelines.validator import validator
from app.pipelines.dsl import PipelineDefinition


class PipelineService:
    async def list_pipelines(self, db: AsyncSession) -> List[Pipeline]:
        result = await db.execute(select(Pipeline).order_by(Pipeline.name))
        return list(result.scalars().all())

    async def get_pipeline(self, db: AsyncSession, p_id: int) -> Pipeline:
        result = await db.execute(select(Pipeline).where(Pipeline.id == p_id))
        p = result.scalar_one_or_none()
        if not p:
            raise NotFoundError(f"Pipeline {p_id} not found")
        return p

    async def create_pipeline(self, db: AsyncSession, **kwargs) -> Pipeline:
        p = Pipeline(**kwargs)
        db.add(p)
        await db.flush()
        return p

    async def update_pipeline(self, db: AsyncSession, p_id: int, **kwargs) -> Pipeline:
        p = await self.get_pipeline(db, p_id)
        for key, value in kwargs.items():
            if hasattr(p, key) and value is not None:
                setattr(p, key, value)
        await db.flush()
        return p

    async def delete_pipeline(self, db: AsyncSession, p_id: int) -> None:
        p = await self.get_pipeline(db, p_id)
        await db.delete(p)
        await db.flush()

    async def publish(self, db: AsyncSession, p_id: int, user_id: Optional[int] = None) -> Pipeline:
        p = await self.get_pipeline(db, p_id)
        return await pipeline_engine.publish(p, user_id)

    async def run(self, db: AsyncSession, p_id: int, trigger: str = "manual") -> PipelineRun:
        p = await self.get_pipeline(db, p_id)
        if not p.definition_json:
            raise ValueError("Pipeline is not published")
        return await pipeline_engine.run(p, trigger)

    async def get_runs(self, db: AsyncSession, p_id: int) -> List[PipelineRun]:
        result = await db.execute(
            select(PipelineRun)
            .where(PipelineRun.pipeline_id == p_id)
            .order_by(PipelineRun.created_at.desc())
            .limit(50)
        )
        return list(result.scalars().all())

    async def get_run_nodes(self, db: AsyncSession, run_id: int) -> List[PipelineNodeRun]:
        result = await db.execute(
            select(PipelineNodeRun)
            .where(PipelineNodeRun.run_id == run_id)
            .order_by(PipelineNodeRun.id)
        )
        return list(result.scalars().all())

    async def validate_draft(self, definition_json: str) -> dict:
        definition = PipelineDefinition.model_validate_json(definition_json)
        return validator.validate(definition).to_dict()

    # ── Script operations ──────────────────────────────────────────

    async def list_scripts(self, db: AsyncSession) -> List[Script]:
        result = await db.execute(select(Script).order_by(Script.name))
        return list(result.scalars().all())

    async def create_script(self, db: AsyncSession, **kwargs) -> Script:
        s = Script(**kwargs)
        db.add(s)
        await db.flush()
        return s

    async def get_script(self, db: AsyncSession, s_id: int) -> Script:
        result = await db.execute(select(Script).where(Script.id == s_id))
        s = result.scalar_one_or_none()
        if not s:
            raise NotFoundError(f"Script {s_id} not found")
        return s

    async def update_script(self, db: AsyncSession, s_id: int, **kwargs) -> Script:
        s = await self.get_script(db, s_id)
        new_code = kwargs.get("code")
        if new_code:
            kwargs["version"] = (s.version or 1) + 1
        for key, value in kwargs.items():
            if hasattr(s, key) and value is not None:
                setattr(s, key, value)
        await db.flush()
        return s

    async def test_script(self, code: str, mock_input: dict = None) -> dict:
        from app.sandbox.runner import sandbox_runner
        result = await sandbox_runner.test(code, mock_input)
        return {
            "status": result.status,
            "exit_code": result.exit_code,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "duration_ms": result.duration_ms,
            "truncated": result.truncated,
        }


pipeline_service = PipelineService()
