"""Pipeline Engine — DAG executor."""
import json
import time
from collections import defaultdict, deque
from datetime import datetime
from typing import Any, Dict, List, Optional

from nanoid import generate
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import db as database
from app.core.logging import get_logger
from app.pipelines.dsl import PipelineDefinition, NodeDef, Context, NodeResult
from app.pipelines.models import Pipeline, PipelineRun, PipelineNodeRun, PipelineVersion
from app.pipelines.nodes import get_node_runner
from app.pipelines.validator import validator

logger = get_logger(__name__)


class PipelineEngine:
    async def run(
        self,
        pipeline: Pipeline,
        trigger: str = "manual",
        input_data: Any = None,
    ) -> PipelineRun:
        """Execute a pipeline from its published definition_json."""
        if not pipeline.definition_json:
            raise ValueError(f"Pipeline {pipeline.code} has no published definition")

        definition = PipelineDefinition.model_validate_json(pipeline.definition_json)

        # Create run record
        trace_id = generate(size=16)
        run = PipelineRun(
            pipeline_id=pipeline.id,
            pipeline_version=pipeline.version,
            trace_id=trace_id,
            status="running",
            trigger=trigger,
            started_at=datetime.utcnow(),
        )

        async with database.session() as session:
            session.add(run)
            await session.flush()
            run_id = run.id

        try:
            ctx = self._build_context(run_id, trace_id, definition, input_data)
            sorted_nodes = self._topo_sort(definition)
            all_ok = True

            for node in sorted_nodes:
                # Check if this node should be skipped due to upstream failure
                node_result = await self._execute_node(node, ctx, definition)
                await self._persist_node_run(run_id, node, node_result)

                if node_result.status == "failed":
                    if node.on_error == "stop":
                        all_ok = False
                        run.error = f"Node {node.id} failed: {node_result.error}"
                        break
                    elif node.on_error == "skip":
                        continue

            run.status = "success" if all_ok else "partial"
            run.finished_at = datetime.utcnow()
            run.output_summary = json.dumps(
                {k: str(v)[:200] for k, v in ctx.node_outputs.items()},
                ensure_ascii=False,
            )

        except Exception as e:
            run.status = "failed"
            run.error = str(e)
            run.finished_at = datetime.utcnow()
            logger.error("pipeline_run_failed", extra={"run_id": run_id, "error": str(e)})

        # Persist final run status
        async with database.session() as session:
            existing = await session.get(PipelineRun, run.id)
            if existing:
                existing.status = run.status
                existing.error = run.error
                existing.finished_at = run.finished_at
                existing.output_summary = run.output_summary
            await session.flush()

        return run

    def _build_context(
        self, run_id: int, trace_id: str, definition: PipelineDefinition, input_data: Any
    ) -> Context:
        return Context(
            run_id=run_id,
            trace_id=trace_id,
            vars={**definition.context.get("vars", {}), **(input_data or {})},
            secrets=definition.context.get("secrets", {}),
            log=logger,
        )

    def _topo_sort(self, definition: PipelineDefinition) -> List[NodeDef]:
        """Kahn's algorithm for topological sort of nodes."""
        node_map = {n.id: n for n in definition.nodes}
        in_degree = defaultdict(int)
        adj = defaultdict(list)

        for n in definition.nodes:
            in_degree[n.id] = 0

        for edge in definition.edges:
            adj[edge.from_node].append(edge.to)
            in_degree[edge.to] += 1

        queue = deque([n.id for n in definition.nodes if in_degree[n.id] == 0])
        sorted_ids = []

        while queue:
            nid = queue.popleft()
            sorted_ids.append(nid)
            for neighbor in adj[nid]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        # If not all nodes were sorted, fall back to definition order
        if len(sorted_ids) != len(definition.nodes):
            sorted_ids = [n.id for n in definition.nodes]

        return [node_map[nid] for nid in sorted_ids if nid in node_map]

    async def _execute_node(
        self, node: NodeDef, ctx: Context, definition: PipelineDefinition
    ) -> NodeResult:
        logger.info("node_start", extra={"node_id": node.id, "type": node.type})
        try:
            runner = get_node_runner(node.type)
            result = await runner.execute(node, ctx)
            return result
        except Exception as e:
            logger.error("node_error", extra={"node_id": node.id, "error": str(e)})
            return NodeResult(node_id=node.id, status="failed", error=str(e))

    async def _persist_node_run(self, run_id: int, node: NodeDef, result: NodeResult) -> None:
        try:
            async with database.session() as session:
                nr = PipelineNodeRun(
                    run_id=run_id,
                    node_id=node.id,
                    node_type=node.type,
                    status=result.status,
                    input_json=json.dumps(node.params, ensure_ascii=False, default=str)[:4000],
                    output_json=json.dumps(result.output, ensure_ascii=False, default=str)[:4000] if result.output else None,
                    error=result.error,
                    duration_ms=result.duration_ms,
                    started_at=datetime.utcnow(),
                    finished_at=datetime.utcnow(),
                )
                session.add(nr)
                await session.flush()
        except Exception as e:
            logger.warning("node_persist_failed", extra={"error": str(e)})

    # ── Pipeline CRUD helpers ──────────────────────────────────────

    async def publish(self, pipeline: Pipeline, user_id: Optional[int] = None) -> Pipeline:
        """Publish a pipeline: draft_json → definition_json, version+1."""
        if not pipeline.draft_json:
            raise ValueError("No draft to publish")

        # Validate draft
        definition = PipelineDefinition.model_validate_json(pipeline.draft_json)
        result = validator.validate(definition)
        if not result.valid:
            raise ValueError(f"Validation failed: {'; '.join(result.errors)}")

        new_version = pipeline.version + 1
        pipeline.definition_json = pipeline.draft_json
        pipeline.version = new_version
        pipeline.status = "published"
        pipeline.published_at = datetime.utcnow()

        async with database.session() as session:
            # Save version snapshot
            snap = PipelineVersion(
                pipeline_id=pipeline.id,
                version=new_version,
                definition_json=pipeline.draft_json,
                published_by=user_id,
            )
            session.add(snap)
            # Update pipeline
            existing = await session.get(Pipeline, pipeline.id)
            if existing:
                existing.definition_json = pipeline.definition_json
                existing.version = pipeline.version
                existing.status = pipeline.status
                existing.published_at = pipeline.published_at
            await session.flush()

        return pipeline

    async def rollback(self, pipeline: Pipeline, target_version: int) -> Pipeline:
        """Roll back to a previous published version."""
        async with database.session() as session:
            result = await session.execute(
                select(PipelineVersion).where(
                    PipelineVersion.pipeline_id == pipeline.id,
                    PipelineVersion.version == target_version,
                )
            )
            snap = result.scalar_one_or_none()
            if not snap:
                raise ValueError(f"Version {target_version} not found")

            pipeline.definition_json = snap.definition_json
            pipeline.version = pipeline.version + 1
            pipeline.published_at = datetime.utcnow()

            existing = await session.get(Pipeline, pipeline.id)
            if existing:
                existing.definition_json = pipeline.definition_json
                existing.version = pipeline.version
                existing.published_at = pipeline.published_at
            await session.flush()

        return pipeline

    async def get_runs(self, pipeline_id: int, limit: int = 50) -> List[PipelineRun]:
        async with database.session() as session:
            result = await session.execute(
                select(PipelineRun)
                .where(PipelineRun.pipeline_id == pipeline_id)
                .order_by(PipelineRun.created_at.desc())
                .limit(limit)
            )
            return list(result.scalars().all())

    async def get_node_runs(self, run_id: int) -> List[PipelineNodeRun]:
        async with database.session() as session:
            result = await session.execute(
                select(PipelineNodeRun)
                .where(PipelineNodeRun.run_id == run_id)
                .order_by(PipelineNodeRun.id)
            )
            return list(result.scalars().all())


# Singleton
pipeline_engine = PipelineEngine()
