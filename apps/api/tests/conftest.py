"""FinBox 后端自动化测试公共夹具。"""

import os
from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from finbox.core.config import get_settings
from finbox.core.database import dispose_engine
from finbox.main import app


@pytest.fixture(scope="session")
def test_database_url() -> str:
    return os.environ.get("TEST_DATABASE_URL") or get_settings().test_database_url


@pytest.fixture
async def db_session(test_database_url: str) -> AsyncGenerator[AsyncSession, None]:
    """每个测试函数在独立外层事务中执行并回滚，保证数据库状态零污染。"""
    engine = create_async_engine(test_database_url, echo=False)
    try:
        async with engine.connect() as conn:
            transaction = await conn.begin()
            session_factory = async_sessionmaker(
                bind=conn,
                class_=AsyncSession,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            )
            async with session_factory() as session:
                try:
                    yield session
                finally:
                    await session.close()
                    if transaction.is_active:
                        await transaction.rollback()
    finally:
        await engine.dispose()


@pytest.fixture
async def api_client() -> AsyncGenerator[AsyncClient, None]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    await dispose_engine()
