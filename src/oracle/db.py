"""
Async SQLAlchemy engine, session factory, and base model.
Usage:
    from oracle.db import get_session, Base

    async with get_session() as session:
        result = await session.execute(select(Market))
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime

from sqlalchemy import DateTime
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from oracle.config import settings


class Base(DeclarativeBase):
    """Declarative base for all ORM models.

    All ``Mapped[datetime]`` columns map to TIMESTAMPTZ — matching the
    migration DDL and the timezone-aware datetimes used at runtime.
    """

    type_annotation_map = {datetime: DateTime(timezone=True)}


engine = create_async_engine(
    settings.database_url,
    pool_size=settings.database_pool_size,
    max_overflow=settings.database_max_overflow,
    echo=False,
    future=True,
)

AsyncSessionFactory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Provide a transactional async database session."""
    async with AsyncSessionFactory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def close_engine() -> None:
    """Dispose the engine — call on shutdown."""
    await engine.dispose()
