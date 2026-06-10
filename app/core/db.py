"""Database connection pool and session management."""
from contextlib import asynccontextmanager
from typing import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.settings import settings


class Base(DeclarativeBase):
    pass


class Database:
    def __init__(self, url: str = ""):
        self.url = url or settings.db_url_resolved
        self.engine = None
        self._session_factory = None

    async def connect(self) -> None:
        connect_args = {}
        if "sqlite" in self.url:
            connect_args = {"check_same_thread": False}

        self.engine = create_async_engine(
            self.url,
            echo=settings.debug,
            connect_args=connect_args,
        )
        self._session_factory = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

        # Enable WAL mode for SQLite
        if "sqlite" in self.url:
            async with self.engine.begin() as conn:
                await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
                await conn.exec_driver_sql("PRAGMA synchronous=NORMAL")
                await conn.exec_driver_sql("PRAGMA foreign_keys=ON")

    async def disconnect(self) -> None:
        if self.engine:
            await self.engine.dispose()

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        if not self._session_factory:
            raise RuntimeError("Database not connected. Call connect() first.")
        async with self._session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def ping(self) -> bool:
        try:
            async with self.session() as session:
                await session.execute(Base.metadata.tables.values().__iter__().__next__().select().limit(1))
            return True
        except Exception:
            return False


# Global database instance
db = Database()


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency for database sessions."""
    async with db.session() as session:
        yield session
