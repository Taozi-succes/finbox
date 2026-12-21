"""Redis 分布式互斥锁（保护期末结账、反结账等强串行化关键流程）。"""

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

import redis.asyncio as aioredis

from finbox.core.config import get_settings
from finbox.core.responses import ConflictAppError

_RELEASE_LUA = """
if redis.call("GET", KEYS[1]) == ARGV[1] then
    return redis.call("DEL", KEYS[1])
end
return 0
"""


def closing_lock_key(book_id: uuid.UUID) -> str:
    """生成账套级结账分布式锁键。"""
    return f"finbox:lock:closing:{book_id}"


@asynccontextmanager
async def distributed_lock(
    key: str,
    *,
    ttl_ms: int = 30_000,
    wait_ms: int = 0,
    error_message: str = "当前操作正在执行中，请稍后重试",
) -> AsyncIterator[str]:
    """获取基于 Redis SET NX PX + Lua 安全释放的分布式互斥锁。"""
    settings = get_settings()
    token = uuid.uuid4().hex
    client = aioredis.from_url(settings.redis_url, socket_connect_timeout=3, socket_timeout=5)
    acquired = False
    try:
        deadline = time.monotonic() + max(0, wait_ms) / 1000.0
        while True:
            result = await client.set(key, token, nx=True, px=ttl_ms)
            if result:
                acquired = True
                break
            if time.monotonic() >= deadline:
                raise ConflictAppError(error_message, error_code="RESOURCE_LOCKED")
            await asyncio.sleep(0.05)
        yield token
    finally:
        if acquired:
            # 释放失败交由 TTL 自动过期，避免覆盖原始业务异常
            with suppress(Exception):
                await client.eval(_RELEASE_LUA, 1, key, token)
        await client.aclose()
