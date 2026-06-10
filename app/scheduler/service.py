"""Scheduler service — CRON-based pipeline scheduling via APScheduler."""
import json
from datetime import datetime
from typing import List, Optional

try:
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    from apscheduler.triggers.cron import CronTrigger
except ImportError:
    AsyncIOScheduler = None
    CronTrigger = None
from nanoid import generate
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import db as database
from app.core.settings import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class ScheduleModel:
    """Lightweight in-memory schedule representation."""
    def __init__(self, id: int, pipeline_id: int, cron_expr: str, status: str = "active"):
        self.id = id
        self.pipeline_id = pipeline_id
        self.cron_expr = cron_expr
        self.status = status


class ScheduleRun:
    """Lightweight schedule run record."""
    def __init__(self, id: int, schedule_id: int, status: str, error: str = "",
                 started_at: datetime = None, finished_at: datetime = None):
        self.id = id
        self.schedule_id = schedule_id
        self.status = status
        self.error = error
        self.started_at = started_at
        self.finished_at = finished_at


class SchedulerService:
    """Manages CRON schedules using APScheduler."""

    def __init__(self):
        self._scheduler: Optional[AsyncIOScheduler] = None
        self._jobs: dict = {}  # schedule_id → job_id

    async def start(self) -> None:
        if AsyncIOScheduler is None:
            logger.warning("scheduler_unavailable", extra={"error": "apscheduler not installed"})
            return
        self._scheduler = AsyncIOScheduler(timezone=settings.tz)
        self._scheduler.start()
        await self._load_schedules()
        logger.info("scheduler_started")

    async def stop(self) -> None:
        if self._scheduler:
            self._scheduler.shutdown(wait=False)
        logger.info("scheduler_stopped")

    async def _load_schedules(self) -> None:
        """Load active schedules from the database."""
        try:
            async with database.session() as session:
                from sqlalchemy import text
                result = await session.execute(
                    text("SELECT id, pipeline_id, cron_expr FROM schedules WHERE status = 'active'")
                )
                for row in result.fetchall():
                    self._add_job(row[0], row[1], row[2])
        except Exception as e:
            logger.warning("scheduler_load_failed", extra={"error": str(e)})

    def _add_job(self, schedule_id: int, pipeline_id: int, cron_expr: str) -> None:
        if not self._scheduler:
            return
        try:
            parts = cron_expr.strip().split()
            trigger = CronTrigger(
                minute=parts[0], hour=parts[1], day=parts[2],
                month=parts[3], day_of_week=parts[4],
                timezone=settings.tz,
            )
            job = self._scheduler.add_job(
                self._execute_schedule,
                trigger=trigger,
                args=[schedule_id, pipeline_id],
                id=f"schedule_{schedule_id}",
                replace_existing=True,
            )
            self._jobs[schedule_id] = job.id
            logger.info("schedule_added", extra={"schedule_id": schedule_id, "cron": cron_expr})
        except Exception as e:
            logger.error("schedule_add_failed", extra={"schedule_id": schedule_id, "error": str(e)})

    async def _execute_schedule(self, schedule_id: int, pipeline_id: int) -> None:
        """Execute a scheduled pipeline run."""
        logger.info("schedule_trigger", extra={"schedule_id": schedule_id, "pipeline_id": pipeline_id})
        try:
            # Create schedule_run record
            run_id = generate(size=16)
            async with database.session() as session:
                from sqlalchemy import text
                await session.execute(
                    text("""INSERT INTO schedule_runs (schedule_id, run_id, status, started_at)
                             VALUES (:sid, :rid, 'running', :now)"""),
                    {"sid": schedule_id, "rid": run_id, "now": datetime.utcnow().isoformat()},
                )
                await session.flush()

            # Execute pipeline
            from app.pipelines.service import pipeline_service
            async with database.session() as session:
                run = await pipeline_service.run(session, pipeline_id, trigger="cron")

            # Update schedule_run as success
            async with database.session() as session:
                from sqlalchemy import text
                await session.execute(
                    text("UPDATE schedule_runs SET status = 'success', finished_at = :now, run_id_ref = :pid WHERE run_id = :rid"),
                    {"now": datetime.utcnow().isoformat(), "pid": run.id, "rid": run_id},
                )
                await session.flush()

        except Exception as e:
            logger.error("schedule_execute_failed", extra={"schedule_id": schedule_id, "error": str(e)})
            try:
                async with database.session() as session:
                    from sqlalchemy import text
                    await session.execute(
                        text("UPDATE schedule_runs SET status = 'failed', error = :err, finished_at = :now WHERE run_id = :rid"),
                        {"err": str(e)[:500], "now": datetime.utcnow().isoformat(), "rid": run_id},
                    )
                    await session.flush()
            except Exception:
                pass

    async def add_schedule(self, pipeline_id: int, cron_expr: str) -> int:
        """Create a new schedule."""
        async with database.session() as session:
            from sqlalchemy import text
            result = await session.execute(
                text("""INSERT INTO schedules (pipeline_id, trigger_type, cron_expr, status)
                         VALUES (:pid, 'cron', :cron, 'active') RETURNING id"""),
                {"pid": pipeline_id, "cron": cron_expr},
            )
            schedule_id = result.fetchone()[0]
            await session.flush()

        self._add_job(schedule_id, pipeline_id, cron_expr)
        return schedule_id

    async def pause(self, schedule_id: int) -> None:
        """Pause a schedule."""
        if self._scheduler:
            job_id = self._jobs.get(schedule_id)
            if job_id:
                self._scheduler.pause_job(job_id)
        async with database.session() as session:
            from sqlalchemy import text
            await session.execute(
                text("UPDATE schedules SET status = 'paused' WHERE id = :id"),
                {"id": schedule_id},
            )
            await session.flush()

    async def resume(self, schedule_id: int) -> None:
        """Resume a schedule."""
        # Get schedule info
        async with database.session() as session:
            from sqlalchemy import text
            result = await session.execute(
                text("SELECT pipeline_id, cron_expr FROM schedules WHERE id = :id"),
                {"id": schedule_id},
            )
            row = result.fetchone()
            if row:
                self._add_job(schedule_id, row[0], row[1])
                await session.execute(
                    text("UPDATE schedules SET status = 'active' WHERE id = :id"),
                    {"id": schedule_id},
                )
                await session.flush()


# Singleton
scheduler_service = SchedulerService()
