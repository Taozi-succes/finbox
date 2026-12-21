"""FinBox 后端自动化测试公共夹具。"""

import os
from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from finbox.core.config import get_settings
from finbox.core.database import dispose_engine, get_db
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


@pytest.fixture
async def api_db_client(
    test_database_url: str,
) -> AsyncGenerator[tuple[AsyncClient, AsyncSession], None]:
    """连接独立测试库 finbox_test 并在用例结束时整体回滚的 API 客户端。"""
    engine = create_async_engine(test_database_url, echo=False)
    async with engine.connect() as conn:
        transaction = await conn.begin()
        session_factory = async_sessionmaker(
            bind=conn,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
            join_transaction_mode="create_savepoint",
        )
        async with session_factory() as shared_session:

            async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
                yield shared_session

            app.dependency_overrides[get_db] = _override_get_db
            transport = ASGITransport(app=app)
            try:
                async with AsyncClient(transport=transport, base_url="http://testserver") as client:
                    yield client, shared_session
            finally:
                app.dependency_overrides.pop(get_db, None)
                await shared_session.close()
                if transaction.is_active:
                    await transaction.rollback()
    await engine.dispose()
    await dispose_engine()
