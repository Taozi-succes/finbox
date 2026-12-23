"""SeaweedFS S3 兼容对象存储异步客户端（凭证附件/票据原件持久化）。"""

import re
import uuid
from urllib.parse import quote

import httpx

from finbox.core.config import get_settings
from finbox.core.responses import AppException, NotFoundAppError

_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_filename(name: str) -> str:
    """移除路径穿越与控制字符，保留安全的 Unicode/ASCII 文件名。"""
    base = (name or "attachment").replace("\\", "/").split("/")[-1].strip()
    cleaned = _INVALID_FILENAME_CHARS.sub("_", base).strip(". ")
    if not cleaned:
        cleaned = "attachment"
    if len(cleaned) > 120:
        if "." in cleaned:
            stem, ext = cleaned.rsplit(".", 1)
            ext = ext[:16]
            cleaned = f"{stem[:120 - len(ext) - 1]}.{ext}"
        else:
            cleaned = cleaned[:120]
    return cleaned


def build_voucher_attachment_key(
    tenant_id: uuid.UUID,
    book_id: uuid.UUID,
    voucher_id: uuid.UUID,
    attachment_id: uuid.UUID,
    file_name: str,
) -> str:
    """生成隔离到租户/账套/凭证维度的对象存储键。"""
    safe = sanitize_filename(file_name)
    return f"tenants/{tenant_id}/books/{book_id}/vouchers/{voucher_id}/{attachment_id}_{safe}"


def build_invoice_file_key(
    tenant_id: uuid.UUID,
    book_id: uuid.UUID,
    invoice_id: uuid.UUID,
    file_name: str,
) -> str:
    """生成隔离到租户/账套/发票维度的原件对象存储键。"""
    safe = sanitize_filename(file_name)
    return f"tenants/{tenant_id}/books/{book_id}/invoices/{invoice_id}_{safe}"


def build_bank_statement_key(
    tenant_id: uuid.UUID,
    book_id: uuid.UUID,
    batch_id: uuid.UUID,
    file_name: str,
) -> str:
    """生成隔离到租户/账套/银行流水批次维度的原件对象存储键。"""
    safe = sanitize_filename(file_name)
    return f"tenants/{tenant_id}/books/{book_id}/banking/{batch_id}_{safe}"


def build_contract_file_key(
    tenant_id: uuid.UUID,
    book_id: uuid.UUID,
    contract_id: uuid.UUID,
    file_name: str,
) -> str:
    """生成隔离到租户/账套/业务合同维度的原件对象存储键。"""
    safe = sanitize_filename(file_name)
    return f"tenants/{tenant_id}/books/{book_id}/contracts/{contract_id}_{safe}"


def _object_url(key: str) -> str:
    settings = get_settings()
    endpoint = settings.s3_endpoint_url.rstrip("/")
    bucket = quote(settings.s3_bucket, safe="")
    encoded_key = quote(key.lstrip("/"), safe="/")
    return f"{endpoint}/{bucket}/{encoded_key}"


async def put_object(key: str, data: bytes, content_type: str) -> None:
    """上传二进制对象到 SeaweedFS S3。"""
    url = _object_url(key)
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.put(
                url,
                content=data,
                headers={"Content-Type": content_type or "application/octet-stream"},
            )
    except httpx.HTTPError as exc:
        raise AppException(
            f"附件存储服务连接失败：{type(exc).__name__}",
            error_code="STORAGE_UPLOAD_FAILED",
            status_code=502,
        ) from exc
    if resp.status_code >= 300:
        raise AppException(
            f"附件上传失败（HTTP {resp.status_code}）",
            error_code="STORAGE_UPLOAD_FAILED",
            status_code=502,
        )


async def get_object(key: str) -> tuple[bytes, str]:
    """从 SeaweedFS S3 下载对象内容与 Content-Type。"""
    url = _object_url(key)
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(url)
    except httpx.HTTPError as exc:
        raise AppException(
            f"附件存储服务连接失败：{type(exc).__name__}",
            error_code="STORAGE_DOWNLOAD_FAILED",
            status_code=502,
        ) from exc
    if resp.status_code == 404:
        raise NotFoundAppError("附件原件不存在或已被清理", error_code="ATTACHMENT_FILE_NOT_FOUND")
    if resp.status_code >= 300:
        raise AppException(
            f"附件下载失败（HTTP {resp.status_code}）",
            error_code="STORAGE_DOWNLOAD_FAILED",
            status_code=502,
        )
    return resp.content, resp.headers.get("content-type", "application/octet-stream")


async def delete_object(key: str) -> None:
    """删除对象存储中的文件（404 视为幂等成功）。"""
    url = _object_url(key)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.delete(url)
    except httpx.HTTPError:
        return
    if resp.status_code not in (200, 204, 404):
        return
