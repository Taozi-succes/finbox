"""全局 ORM 租户与账套强隔离作用域（基于 SQLAlchemy 2.0 do_orm_execute）。

当 db_scope_ctx 被激活时，所有针对 TenantBookMixin、Book、TenantMember 的 ORM 查询
会自动注入 tenant_id（以及可选的 book_id）过滤条件，从底层防止手写查询漏传条件造成串账。
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from finbox.core.database import TenantBookMixin


@dataclass(frozen=True, slots=True)
class ScopeContext:
    tenant_id: uuid.UUID | None = None
    book_id: uuid.UUID | None = None
    bypass: bool = False


db_scope_ctx: ContextVar[ScopeContext | None] = ContextVar("db_scope_ctx", default=None)

_listener_registered = False


@contextmanager
def tenant_book_scope(
    *,
    tenant_id: uuid.UUID,
    book_id: uuid.UUID | None = None,
) -> Iterator[ScopeContext]:
    """在当前异步/同步上下文中激活租户（及可选账套）隔离作用域。"""
    ctx = ScopeContext(tenant_id=tenant_id, book_id=book_id, bypass=False)
    token = db_scope_ctx.set(ctx)
    try:
        yield ctx
    finally:
        db_scope_ctx.reset(token)


@contextmanager
def bypass_scope() -> Iterator[None]:
    """显式绕过全局隔离作用域（仅限认证、跨租户管理及幂等表内部查询使用）。"""
    token = db_scope_ctx.set(ScopeContext(bypass=True))
    try:
        yield
    finally:
        db_scope_ctx.reset(token)


def _apply_tenant_book_scope(execute_state: ORMExecuteState) -> None:
    ctx = db_scope_ctx.get()
    if ctx is None or ctx.bypass or ctx.tenant_id is None:
        return
    if (
        not execute_state.is_orm_statement
        or not execute_state.is_select
        or execute_state.is_column_load
        or execute_state.is_relationship_load
    ):
        return

    tenant_id = ctx.tenant_id
    book_id = ctx.book_id

    if book_id is not None:
        execute_state.statement = execute_state.statement.options(
            with_loader_criteria(
                TenantBookMixin,
                lambda cls: (cls.tenant_id == tenant_id) & (cls.book_id == book_id),
                include_aliases=True,
            )
        )
    else:
        execute_state.statement = execute_state.statement.options(
            with_loader_criteria(
                TenantBookMixin,
                lambda cls: cls.tenant_id == tenant_id,
                include_aliases=True,
            )
        )

    from finbox.models.book import Book
    from finbox.models.tenant import TenantMember

    if book_id is not None:
        execute_state.statement = execute_state.statement.options(
            with_loader_criteria(
                Book,
                lambda cls: (cls.tenant_id == tenant_id) & (cls.id == book_id),
                include_aliases=True,
            )
        )
    else:
        execute_state.statement = execute_state.statement.options(
            with_loader_criteria(
                Book,
                lambda cls: cls.tenant_id == tenant_id,
                include_aliases=True,
            )
        )

    execute_state.statement = execute_state.statement.options(
        with_loader_criteria(
            TenantMember,
            lambda cls: cls.tenant_id == tenant_id,
            include_aliases=True,
        )
    )


def register_scope_listener() -> None:
    """幂等注册 SQLAlchemy 全局作用域拦截器。"""
    global _listener_registered
    if _listener_registered:
        return
    event.listen(Session, "do_orm_execute", _apply_tenant_book_scope)
    _listener_registered = True


register_scope_listener()
