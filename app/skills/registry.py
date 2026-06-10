"""Skill registry — manages skill sets and files, injects them into LLM prompts."""
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import db as database
from app.core.logging import get_logger

logger = get_logger(__name__)


class SkillFile:
    """In-memory representation of a skill file."""
    def __init__(self, name: str, content: str, status: str = "approved"):
        self.name = name
        self.content = content
        self.status = status


class SkillSet:
    """In-memory representation of a skill set."""
    def __init__(self, id: int, name: str, files: List[SkillFile] = None):
        self.id = id
        self.name = name
        self.files = files or []


class SkillRegistry:
    """Manages skill sets — file-based storage in data/skills/."""

    def __init__(self):
        self._skills_dir = Path("data/skills")
        self._skills_dir.mkdir(parents=True, exist_ok=True)

    async def get_set(self, set_id: int) -> Optional[SkillSet]:
        """Get a skill set from the database."""
        try:
            async with database.session() as session:
                from sqlalchemy import text
                result = await session.execute(
                    text("SELECT id, name FROM skill_sets WHERE id = :id"),
                    {"id": set_id},
                )
                row = result.fetchone()
                if not row:
                    return None
                skill_set = SkillSet(id=row[0], name=row[1])
                skill_set.files = await self.get_files(set_id)
                return skill_set
        except Exception:
            return None

    async def get_files(self, set_id: int) -> List[SkillFile]:
        """Get approved files for a skill set."""
        try:
            async with database.session() as session:
                from sqlalchemy import text
                result = await session.execute(
                    text("SELECT name, content_text FROM skill_files WHERE set_id = :id AND review_status = 'approved'"),
                    {"id": set_id},
                )
                return [SkillFile(name=row[0], content=row[1] or "", status="approved") for row in result.fetchall()]
        except Exception:
            return []

    async def get_injectable_content(self, set_id: int) -> str:
        """Build the system prompt injection for a skill set."""
        skill_set = await self.get_set(set_id)
        if not skill_set or not skill_set.files:
            return ""

        parts = [f'<skill_set id="ss-{skill_set.id}" name="{skill_set.name}" total_files="{len(skill_set.files)}">']
        for f in skill_set.files:
            parts.append(f'<skill name="{f.name}">')
            parts.append(f.content)
            parts.append("</skill>")
        parts.append("</skill_set>")
        return "\n".join(parts)

    async def create_set(self, name: str, description: str = "") -> Optional[int]:
        """Create a new skill set. Returns the new set ID."""
        try:
            async with database.session() as session:
                from sqlalchemy import text
                result = await session.execute(
                    text("INSERT INTO skill_sets (name, description, status) VALUES (:name, :desc, 'active') RETURNING id"),
                    {"name": name, "desc": description},
                )
                set_id = result.fetchone()[0]
                await session.flush()
                return set_id
        except Exception as e:
            logger.error("skill_set_create_failed", extra={"error": str(e)})
            return None

    async def add_file(self, set_id: int, name: str, content: str) -> bool:
        """Add a file to a skill set."""
        try:
            async with database.session() as session:
                from sqlalchemy import text
                import hashlib
                content_hash = hashlib.sha256(content.encode()).hexdigest()
                await session.execute(
                    text("""INSERT INTO skill_files (set_id, path, name, content_text, content_hash, review_status, size, version)
                             VALUES (:set_id, :path, :name, :content, :hash, 'draft', :size, 1)"""),
                    {
                        "set_id": set_id,
                        "path": f"skills/{set_id}/{name}",
                        "name": name,
                        "content": content,
                        "hash": content_hash,
                        "size": len(content),
                    },
                )
                await session.flush()
                return True
        except Exception as e:
            logger.error("skill_file_add_failed", extra={"error": str(e)})
            return False

    async def approve_file(self, file_id: int) -> bool:
        """Approve a skill file for use in LLM calls."""
        try:
            async with database.session() as session:
                from sqlalchemy import text
                await session.execute(
                    text("UPDATE skill_files SET review_status = 'approved', reviewed_at = :now WHERE id = :id"),
                    {"id": file_id, "now": datetime.utcnow().isoformat()},
                )
                await session.flush()
                return True
        except Exception as e:
            logger.error("skill_file_approve_failed", extra={"error": str(e)})
            return False


# Singleton
skill_registry = SkillRegistry()
