"""健康检查、就绪探针与财税标准元数据接口。"""

import asyncio
import time
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import httpx
import redis.asyncio as aioredis
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from finbox.core.config import get_settings
from finbox.core.database import get_engine
from finbox.core.responses import ApiResponse, get_request_id, ok
from finbox.seeds.loader import get_standards_summary

router = APIRouter(tags=["系统探针与元数据"])

# Windows 默认不含 IANA tzdata，中国标准时间全年固定 UTC+08:00（无夏令时）
SHANGHAI_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")


@router.get("/healthz", response_model=ApiResponse[dict[str, Any]], summary="存活探针")
async def healthz() -> ApiResponse[dict[str, Any]]:
    settings = get_settings()
    now_utc = datetime.now(UTC)
    return ok(
        {
            "service": settings.app_name,
            "version": settings.app_version,
            "deployment_mode": settings.deployment_mode,
            "env": settings.app_env,
            "timestamp_utc": now_utc.isoformat(),
            "timestamp_shanghai": now_utc.astimezone(SHANGHAI_TZ).isoformat(),
        }
    )


async def _check_postgres() -> dict[str, Any]:
    start = time.perf_counter()
    try:
        engine = get_engine()
        async with engine.connect() as conn:
            result = await conn.execute(text("SELECT 1"))
            result.scalar_one()
        return {
            "status": "up",
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
        }
    except Exception as exc:
        return {
            "status": "down",
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
            "error": type(exc).__name__,
        }


async def _check_redis() -> dict[str, Any]:
    settings = get_settings()
    start = time.perf_counter()
    client = aioredis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
    try:
        pong = await client.ping()
        return {
            "status": "up" if pong else "down",
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
        }
    except Exception as exc:
        return {
            "status": "down",
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
            "error": type(exc).__name__,
        }
    finally:
        await client.aclose()


async def _check_storage() -> dict[str, Any]:
    settings = get_settings()
    start = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(settings.s3_endpoint_url)
        is_up = resp.status_code < 500
        return {
            "status": "up" if is_up else "down",
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
        }
    except Exception as exc:
        return {
            "status": "down",
            "latency_ms": round((time.perf_counter() - start) * 1000, 2),
            "error": type(exc).__name__,
        }


@router.get("/readyz", summary="就绪探针（检查 PostgreSQL、Redis 与 S3 存储）")
async def readyz() -> JSONResponse:
    settings = get_settings()
    pg_status, redis_status, storage_status = await asyncio.gather(
        _check_postgres(),
        _check_redis(),
        _check_storage(),
    )
    all_ready = (
        pg_status["status"] == "up"
        and redis_status["status"] == "up"
        and storage_status["status"] == "up"
    )

    payload = {
        "code": "OK" if all_ready else "DEGRADED",
        "message": "ready" if all_ready else "dependency_unavailable",
        "data": {
            "service": settings.app_name,
            "version": settings.app_version,
            "deployment_mode": settings.deployment_mode,
            "components": {
                "postgres": pg_status,
                "redis": redis_status,
                "storage": storage_status,
            },
        },
        "request_id": get_request_id(),
    }
    return JSONResponse(status_code=200 if all_ready else 503, content=payload)


@router.get(
    "/meta/standards",
    response_model=ApiResponse[dict[str, Any]],
    summary="获取已加载的会计准则、税收政策与报表模板摘要",
)
async def meta_standards() -> ApiResponse[dict[str, Any]]:
    return ok(get_standards_summary())
