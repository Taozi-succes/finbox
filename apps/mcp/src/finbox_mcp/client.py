"""FinBox REST API 异步客户端（支持令牌自动刷新、租户/账套解析、幂等键与本地发票上传）。"""

from __future__ import annotations

import logging
import mimetypes
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger("finbox_mcp.client")

ALLOWED_INVOICE_EXTENSIONS = frozenset({".xml", ".ofd", ".pdf"})
ALLOWED_BANK_STATEMENT_EXTENSIONS = frozenset({".csv", ".xlsx"})
ALLOWED_CONTRACT_EXTENSIONS = frozenset({".pdf", ".docx", ".txt", ".md"})
MAX_INVOICE_BATCH_FILES = 50
MAX_INVOICE_FILE_BYTES = 20 * 1024 * 1024
MAX_BANK_STATEMENT_FILE_BYTES = 20 * 1024 * 1024
MAX_CONTRACT_FILE_BYTES = 20 * 1024 * 1024

_MIME_FALLBACKS = {
    ".xml": "application/xml",
    ".ofd": "application/ofd",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


class FinBoxApiError(RuntimeError):
    """FinBox REST API 调用异常。"""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "API_ERROR",
        status_code: int = 500,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.status_code = status_code
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error": True,
            "error_code": self.error_code,
            "status_code": self.status_code,
            "message": self.message,
        }
        if self.details is not None:
            payload["details"] = self.details
        return payload


_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})


def _parse_bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in _TRUE_VALUES


@dataclass(slots=True)
class FinBoxMcpConfig:
    api_url: str = "http://127.0.0.1:8100"
    access_token: str | None = None
    email: str | None = None
    password: str | None = None
    tenant_id: str | None = None
    default_book_id: str | None = None
    timeout_seconds: float = 30.0
    allow_l2_post: bool = False

    @classmethod
    def from_env(cls) -> FinBoxMcpConfig:
        raw_url = (os.getenv("FINBOX_API_URL") or "http://127.0.0.1:8100").strip().rstrip("/")
        raw_timeout = (os.getenv("FINBOX_TIMEOUT_SECONDS") or "30").strip()
        try:
            timeout = max(5.0, float(raw_timeout))
        except ValueError:
            timeout = 30.0
        return cls(
            api_url=raw_url,
            access_token=(os.getenv("FINBOX_ACCESS_TOKEN") or "").strip() or None,
            email=(os.getenv("FINBOX_EMAIL") or "").strip() or None,
            password=(os.getenv("FINBOX_PASSWORD") or "").strip() or None,
            tenant_id=(os.getenv("FINBOX_TENANT_ID") or "").strip() or None,
            default_book_id=(os.getenv("FINBOX_DEFAULT_BOOK_ID") or "").strip() or None,
            timeout_seconds=timeout,
            allow_l2_post=_parse_bool_env("FINBOX_MCP_ALLOW_POST", default=False),
        )


def collect_invoice_files(raw_paths: list[str]) -> list[Path]:
    """展开本地文件或目录（单层扫描 .xml / .ofd / .pdf），校验扩展名、数量与单文件上限。"""
    if not raw_paths:
        raise FinBoxApiError(
            "请至少提供一个本地发票文件或文件夹路径",
            error_code="EMPTY_FILE_LIST",
            status_code=422,
        )

    collected: list[Path] = []
    seen: set[Path] = set()
    for raw in raw_paths:
        p = Path(raw).expanduser().resolve()
        if not p.exists():
            raise FinBoxApiError(
                f"本地路径不存在：{raw}",
                error_code="FILE_NOT_FOUND",
                status_code=404,
            )
        if p.is_dir():
            matches = sorted(
                child
                for child in p.iterdir()
                if child.is_file() and child.suffix.lower() in ALLOWED_INVOICE_EXTENSIONS
            )
            if not matches:
                raise FinBoxApiError(
                    f"目录中未找到 .xml / .ofd / .pdf 发票文件：{raw}",
                    error_code="NO_INVOICE_FILES",
                    status_code=422,
                )
            for m in matches:
                if m not in seen:
                    seen.add(m)
                    collected.append(m)
        elif p.is_file():
            ext = p.suffix.lower()
            if ext not in ALLOWED_INVOICE_EXTENSIONS:
                raise FinBoxApiError(
                    f"不支持的发票格式（仅支持 .xml / .ofd / .pdf）：{p.name}",
                    error_code="UNSUPPORTED_FILE_TYPE",
                    status_code=422,
                )
            if p not in seen:
                seen.add(p)
                collected.append(p)
        else:
            raise FinBoxApiError(
                f"不支持的路径类型：{raw}",
                error_code="INVALID_PATH",
                status_code=422,
            )

    if len(collected) > MAX_INVOICE_BATCH_FILES:
        raise FinBoxApiError(
            f"单次最多上传 {MAX_INVOICE_BATCH_FILES} 张发票，当前选中 {len(collected)} 张",
            error_code="TOO_MANY_FILES",
            status_code=422,
        )

    for f in collected:
        size = f.stat().st_size
        if size == 0:
            raise FinBoxApiError(
                f"文件内容为空：{f.name}",
                error_code="EMPTY_FILE",
                status_code=422,
            )
        if size > MAX_INVOICE_FILE_BYTES:
            raise FinBoxApiError(
                f"单个文件超过 20MB 上限：{f.name}",
                error_code="FILE_TOO_LARGE",
                status_code=422,
            )
    return collected


def validate_bank_statement_file(raw_path: str) -> Path:
    """校验本地银行对账单文件路径、格式（.csv / .xlsx）与大小上限（20MB）。"""
    cleaned = (raw_path or "").strip()
    if not cleaned:
        raise FinBoxApiError(
            "请提供本地银行对账单文件路径（.csv / .xlsx）",
            error_code="EMPTY_FILE_LIST",
            status_code=422,
        )
    p = Path(cleaned).expanduser().resolve()
    if not p.exists():
        raise FinBoxApiError(
            f"本地路径不存在：{raw_path}",
            error_code="FILE_NOT_FOUND",
            status_code=404,
        )
    if not p.is_file():
        raise FinBoxApiError(
            f"仅支持单个对账单文件（不支持文件夹）：{raw_path}",
            error_code="INVALID_PATH",
            status_code=422,
        )
    ext = p.suffix.lower()
    if ext not in ALLOWED_BANK_STATEMENT_EXTENSIONS:
        raise FinBoxApiError(
            f"不支持的对账单格式（仅支持 .csv / .xlsx）：{p.name}",
            error_code="UNSUPPORTED_FILE_TYPE",
            status_code=422,
        )
    size = p.stat().st_size
    if size == 0:
        raise FinBoxApiError(
            f"文件内容为空：{p.name}",
            error_code="EMPTY_FILE",
            status_code=422,
        )
    if size > MAX_BANK_STATEMENT_FILE_BYTES:
        raise FinBoxApiError(
            f"文件超过 20MB 上限：{p.name}",
            error_code="FILE_TOO_LARGE",
            status_code=422,
        )
    return p


def validate_contract_file(raw_path: str) -> Path:
    """校验本地业务合同原件路径、格式（.pdf/.docx/.txt/.md）与大小上限（20MB）。"""
    cleaned = (raw_path or "").strip()
    if not cleaned:
        raise FinBoxApiError(
            "请提供本地合同原件文件路径（.pdf / .docx / .txt）",
            error_code="EMPTY_FILE_LIST",
            status_code=422,
        )
    p = Path(cleaned).expanduser().resolve()
    if not p.exists():
        raise FinBoxApiError(
            f"本地路径不存在：{raw_path}",
            error_code="FILE_NOT_FOUND",
            status_code=404,
        )
    if not p.is_file():
        raise FinBoxApiError(
            f"仅支持单个合同文件：{raw_path}",
            error_code="INVALID_PATH",
            status_code=422,
        )
    if p.suffix.lower() not in ALLOWED_CONTRACT_EXTENSIONS:
        raise FinBoxApiError(
            f"不支持的合同格式（仅支持 .pdf / .docx / .txt / .md）：{p.name}",
            error_code="UNSUPPORTED_FILE_TYPE",
            status_code=422,
        )
    size = p.stat().st_size
    if size == 0:
        raise FinBoxApiError(
            f"文件内容为空：{p.name}",
            error_code="EMPTY_FILE",
            status_code=422,
        )
    if size > MAX_CONTRACT_FILE_BYTES:
        raise FinBoxApiError(
            f"文件超过 20MB 上限：{p.name}",
            error_code="FILE_TOO_LARGE",
            status_code=422,
        )
    return p


class FinBoxApiClient:
    """面向 FinBox `/api/v1` 的轻量异步客户端。"""

    def __init__(
        self,
        config: FinBoxMcpConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config
        self._access_token: str | None = config.access_token
        self._refresh_token: str | None = None
        self._tenant_id: str | None = config.tenant_id
        self._http = httpx.AsyncClient(
            base_url=config.api_url,
            timeout=config.timeout_seconds,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    def _unwrap(self, response: httpx.Response) -> Any:
        try:
            body = response.json()
        except ValueError:
            body = None

        if response.status_code >= 400:
            if isinstance(body, dict):
                err_code = str(body.get("code") or body.get("error_code") or "API_ERROR")
                message = str(body.get("message") or body.get("detail") or response.text)
                details = body.get("details") or body.get("data")
            else:
                err_code = "HTTP_ERROR"
                message = response.text or f"HTTP {response.status_code}"
                details = None
            raise FinBoxApiError(
                message,
                error_code=err_code,
                status_code=response.status_code,
                details=details,
            )

        if isinstance(body, dict) and "data" in body and "code" in body:
            if str(body.get("code")) != "OK":
                raise FinBoxApiError(
                    str(body.get("message") or "请求失败"),
                    error_code=str(body.get("code")),
                    status_code=response.status_code,
                    details=body.get("details"),
                )
            return body["data"]
        return body

    async def _login(self) -> None:
        if not self.config.email or not self.config.password:
            raise FinBoxApiError(
                "未配置 FinBox 鉴权信息：请设置 FINBOX_ACCESS_TOKEN，"
                "或同时设置 FINBOX_EMAIL 与 FINBOX_PASSWORD",
                error_code="MISSING_CREDENTIALS",
                status_code=401,
            )
        payload: dict[str, Any] = {
            "email": self.config.email,
            "password": self.config.password,
        }
        if self._tenant_id:
            payload["tenant_id"] = self._tenant_id
        resp = await self._http.post("/api/v1/auth/login", json=payload)
        data = self._unwrap(resp)
        self._access_token = data["access_token"]
        self._refresh_token = data.get("refresh_token")
        active_tenant = data.get("active_tenant") or {}
        if not self._tenant_id and active_tenant.get("id"):
            self._tenant_id = str(active_tenant["id"])
        logger.info("Authenticated with FinBox API as %s", self.config.email)

    async def _try_refresh_or_relogin(self) -> bool:
        if self._refresh_token:
            payload: dict[str, Any] = {"refresh_token": self._refresh_token}
            if self._tenant_id:
                payload["tenant_id"] = self._tenant_id
            resp = await self._http.post("/api/v1/auth/refresh", json=payload)
            if resp.status_code < 400:
                data = self._unwrap(resp)
                self._access_token = data["access_token"]
                self._refresh_token = data.get("refresh_token") or self._refresh_token
                return True
        if self.config.email and self.config.password:
            await self._login()
            return True
        return False

    async def ensure_authenticated(self) -> None:
        if not self._access_token:
            await self._login()

    def _build_headers(
        self,
        *,
        method: str,
        idempotency_key: str | None = None,
    ) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"
        if self._tenant_id:
            headers["X-Tenant-ID"] = self._tenant_id
        if method.upper() in ("POST", "PUT", "PATCH"):
            headers["Idempotency-Key"] = idempotency_key or str(uuid.uuid4())
        return headers

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        files: Any = None,
        form_data: dict[str, str] | None = None,
        idempotency_key: str | None = None,
        _retried: bool = False,
    ) -> Any:
        await self.ensure_authenticated()
        clean_params = (
            {k: v for k, v in params.items() if v is not None and v != ""}
            if params
            else None
        )
        headers = self._build_headers(method=method, idempotency_key=idempotency_key)
        resp = await self._http.request(
            method.upper(),
            path,
            params=clean_params,
            json=json_body,
            files=files,
            data=form_data,
            headers=headers,
        )
        if resp.status_code == 401 and not _retried:
            refreshed = await self._try_refresh_or_relogin()
            if refreshed:
                return await self.request(
                    method,
                    path,
                    params=params,
                    json_body=json_body,
                    files=files,
                    form_data=form_data,
                    idempotency_key=idempotency_key,
                    _retried=True,
                )
        return self._unwrap(resp)

    async def list_books(self) -> list[dict[str, Any]]:
        data = await self.request("GET", "/api/v1/books")
        return list(data) if isinstance(data, list) else []

    async def resolve_book_id(self, book_id: str | None = None) -> str:
        explicit = (book_id or "").strip()
        if explicit:
            return explicit
        if self.config.default_book_id:
            return self.config.default_book_id

        books = await self.list_books()
        active = [b for b in books if str(b.get("status", "ACTIVE")).upper() == "ACTIVE"]
        if len(active) == 1:
            return str(active[0]["id"])
        if len(active) == 0:
            raise FinBoxApiError(
                "当前工作区尚无启用中的企业账套，请先在 FinBox 网页端创建账套",
                error_code="NO_ACTIVE_BOOK",
                status_code=404,
            )
        options = "；".join(f"{b.get('name')} ({b.get('id')})" for b in active)
        raise FinBoxApiError(
            "检测到多个启用账套，请显式传入 book_id 或配置 "
            f"FINBOX_DEFAULT_BOOK_ID。可选：{options}",
            error_code="MULTIPLE_BOOKS",
            status_code=400,
            details=[{"id": b.get("id"), "name": b.get("name")} for b in active],
        )

    async def upload_files(
        self,
        book_id: str,
        file_paths: list[str],
        *,
        direction: str = "AUTO",
    ) -> Any:
        resolved_dir = direction.strip().upper()
        if resolved_dir not in ("AUTO", "INPUT", "OUTPUT"):
            raise FinBoxApiError(
                "direction 仅支持 AUTO / INPUT / OUTPUT",
                error_code="INVALID_DIRECTION",
                status_code=422,
            )
        paths = collect_invoice_files(file_paths)
        multipart: list[tuple[str, tuple[str, bytes, str]]] = []
        for f in paths:
            ext = f.suffix.lower()
            guessed, _ = mimetypes.guess_type(f.name)
            mime = guessed or _MIME_FALLBACKS.get(ext, "application/octet-stream")
            multipart.append(("files", (f.name, f.read_bytes(), mime)))
        return await self.request(
            "POST",
            f"/api/v1/books/{book_id}/invoices/upload",
            files=multipart,
            form_data={"direction": resolved_dir},
        )

    async def resolve_bank_account_id(
        self, book_id: str, bank_account_id: str | None = None
    ) -> str:
        explicit = (bank_account_id or "").strip()
        if explicit:
            return explicit
        data = await self.request("GET", f"/api/v1/books/{book_id}/banking/accounts")
        accounts = list(data) if isinstance(data, list) else []
        active = [a for a in accounts if a.get("is_active", True)]
        if len(active) == 1:
            return str(active[0]["id"])
        if len(active) == 0:
            raise FinBoxApiError(
                "当前账套尚无启用中的银行账户，请先调用 create_bank_account 创建对公户",
                error_code="NO_ACTIVE_BANK_ACCOUNT",
                status_code=404,
            )
        options = "；".join(
            f"{a.get('bank_name')} {a.get('account_name')} ({a.get('id')})" for a in active
        )
        raise FinBoxApiError(
            f"检测到多个启用中的银行账户，请显式传入 bank_account_id。可选：{options}",
            error_code="MULTIPLE_BANK_ACCOUNTS",
            status_code=400,
            details=[
                {
                    "id": a.get("id"),
                    "bank_name": a.get("bank_name"),
                    "account_name": a.get("account_name"),
                }
                for a in active
            ],
        )

    async def upload_bank_statement(
        self,
        book_id: str,
        file_path: str,
        *,
        bank_account_id: str | None = None,
        bank_preset: str = "GENERIC",
    ) -> tuple[str, Any]:
        path = validate_bank_statement_file(file_path)
        resolved_bank_id = await self.resolve_bank_account_id(book_id, bank_account_id)
        ext = path.suffix.lower()
        guessed, _ = mimetypes.guess_type(path.name)
        mime = guessed or _MIME_FALLBACKS.get(ext, "application/octet-stream")
        preset = (bank_preset or "GENERIC").strip().upper() or "GENERIC"
        data = await self.request(
            "POST",
            f"/api/v1/books/{book_id}/banking/import",
            files=[("file", (path.name, path.read_bytes(), mime))],
            form_data={"bank_account_id": resolved_bank_id, "bank_preset": preset},
        )
        return resolved_bank_id, data

    async def extract_contract_file(self, book_id: str, file_path: str) -> Any:
        path = validate_contract_file(file_path)
        ext = path.suffix.lower()
        guessed, _ = mimetypes.guess_type(path.name)
        mime = guessed or _MIME_FALLBACKS.get(ext, "application/octet-stream")
        return await self.request(
            "POST",
            f"/api/v1/books/{book_id}/contracts/extract",
            files=[("file", (path.name, path.read_bytes(), mime))],
        )
