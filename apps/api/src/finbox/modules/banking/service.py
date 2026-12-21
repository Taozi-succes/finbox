"""银行流水 5 步状态机、规则模板引擎与期末银行余额调节表领域服务。"""

import hashlib
import re
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from finbox.core.audit import record_audit
from finbox.core.money import ZERO_MONEY, to_money
from finbox.core.responses import ConflictAppError, NotFoundAppError, ValidationAppError
from finbox.core.storage import build_bank_statement_key, put_object, sanitize_filename
from finbox.models.banking import (
    BankAccount,
    BankClassificationRule,
    BankRuleDirection,
    BankRuleMatchField,
    BankTransaction,
    BankTxnDirection,
    BankTxnStatus,
)
from finbox.models.book import AuxiliaryItem, AuxType, Book
from finbox.models.invoice import Invoice, InvoiceDirection, InvoiceStatus
from finbox.models.ledger import (
    Account,
    PeriodAccountBalance,
    Voucher,
    VoucherLine,
    VoucherSourceType,
    VoucherStatus,
)
from finbox.models.tenant import Tenant
from finbox.modules.banking.importer import parse_bank_statement
from finbox.modules.banking.schemas import (
    BankAccountResponse,
    BankImportResponse,
    BankReconciliationResponse,
    BankRuleResponse,
    BankStepSummaryResponse,
    BankTxnItem,
    BankTxnListPageResponse,
    BatchGenerateBankVouchersRequest,
    CreateBankAccountRequest,
    CreateBankRuleRequest,
    ReconciliationUnmatchedItem,
    UpdateBankAccountRequest,
    UpdateBankTxnRequest,
)
from finbox.modules.invoice.service import (
    check_tenant_storage_quota,
    resolve_aux_for_account,
    validate_aux_item_in_book,
)
from finbox.modules.ledger.locks_service import assert_not_locked, period_date_bounds
from finbox.modules.ledger.schemas import CreateVoucherRequest, VoucherLineInput
from finbox.modules.ledger.voucher_service import (
    approve_voucher,
    create_voucher_draft,
    format_voucher_no,
    post_voucher,
)


def _fmt(val: Decimal) -> str:
    return f"{to_money(val):.2f}"


def _default_rule_specs(accounting_standard: str) -> list[dict[str, object]]:
    is_ent = accounting_standard == "ENTERPRISE"
    return [
        {
            "name": "内部账户互转/资金调拨",
            "priority": 10,
            "direction": "BOTH",
            "match_field": "SUMMARY",
            "match_keyword": "内部互转,资金调拨,同名转账,账户互转,归集",
            "target_account_code": "",
            "is_internal_transfer": True,
            "summary_template": "银行账户内部互转",
        },
        {
            "name": "银行手续费",
            "priority": 20,
            "direction": "OUT",
            "match_field": "SUMMARY",
            "match_keyword": "手续费,年费,账户管理费,短信费,工本费,回单费,汇款费",
            "target_account_code": "660303" if is_ent else "560303",
            "is_internal_transfer": False,
            "summary_template": "支付银行手续费",
        },
        {
            "name": "银行存款利息收入",
            "priority": 30,
            "direction": "IN",
            "match_field": "SUMMARY",
            "match_keyword": "结息,利息,存款息",
            "target_account_code": "660302" if is_ent else "560302",
            "is_internal_transfer": False,
            "summary_template": "收到银行存款利息",
        },
        {
            "name": "缴纳税款（增值税/附加/企税）",
            "priority": 40,
            "direction": "OUT",
            "match_field": "BOTH",
            "match_keyword": "税务,国库,税款,ETS扣税,三方协议缴税",
            "target_account_code": "222102",
            "is_internal_transfer": False,
            "summary_template": "缴纳应交税费",
        },
        {
            "name": "发放员工工资",
            "priority": 50,
            "direction": "OUT",
            "match_field": "SUMMARY",
            "match_keyword": "代发工资,工资,薪酬,奖金",
            "target_account_code": "221101",
            "is_internal_transfer": False,
            "summary_template": "发放本月员工工资",
        },
        {
            "name": "房租及物业水电费",
            "priority": 60,
            "direction": "OUT",
            "match_field": "SUMMARY",
            "match_keyword": "房租,租金,物业费,水电费",
            "target_account_code": "660206" if is_ent else "560206",
            "is_internal_transfer": False,
            "summary_template": "支付房租及物业费",
        },
        {
            "name": "收到客户货款/服务费",
            "priority": 80,
            "direction": "IN",
            "match_field": "SUMMARY",
            "match_keyword": "货款,回款,服务费,销售款,结算款",
            "target_account_code": "1122",
            "is_internal_transfer": False,
            "summary_template": "收到客户货款",
        },
        {
            "name": "支付供应商货款/采购款",
            "priority": 90,
            "direction": "OUT",
            "match_field": "SUMMARY",
            "match_keyword": "货款,采购款,结算款,应付",
            "target_account_code": "2202",
            "is_internal_transfer": False,
            "summary_template": "支付供应商货款",
        },
    ]


async def seed_default_rules(
    db: AsyncSession,
    *,
    book: Book,
    only_if_empty: bool = False,
) -> list[BankClassificationRule]:
    existing_rows = (
        await db.execute(
            select(BankClassificationRule).where(BankClassificationRule.book_id == book.id)
        )
    ).scalars().all()
    if only_if_empty and existing_rows:
        return list(existing_rows)

    existing_names = {r.name for r in existing_rows}
    created: list[BankClassificationRule] = []
    for spec in _default_rule_specs(book.accounting_standard):
        name = str(spec["name"])
        if name in existing_names:
            continue
        rule = BankClassificationRule(
            tenant_id=book.tenant_id,
            book_id=book.id,
            name=name,
            priority=int(spec["priority"]),  # type: ignore[arg-type]
            direction=str(spec["direction"]),
            match_field=str(spec["match_field"]),
            match_keyword=str(spec["match_keyword"]),
            target_account_code=str(spec["target_account_code"]),
            is_internal_transfer=bool(spec["is_internal_transfer"]),
            summary_template=str(spec["summary_template"]),
            is_active=True,
        )
        db.add(rule)
        created.append(rule)
    await db.flush()
    return [*existing_rows, *created]


async def _get_cash_leaf_account(
    db: AsyncSession, *, book_id: uuid.UUID, account_code: str
) -> Account:
    acct = (
        await db.execute(
            select(Account).where(Account.book_id == book_id, Account.code == account_code)
        )
    ).scalar_one_or_none()
    if acct is None or not acct.is_active:
        raise ValidationAppError(
            f"科目 {account_code} 不存在或已停用", error_code="INVALID_ACCOUNT"
        )
    if not acct.is_leaf:
        raise ValidationAppError(f"科目 {account_code} 非末级科目", error_code="NON_LEAF_ACCOUNT")
    if not (acct.code.startswith(("1002", "1012")) or acct.cash_flow_flag == "CASH"):
        raise ValidationAppError(
            f"银行账户必须映射至货币资金/银行存款类科目（如 1002 或其子科目），当前为 {acct.code}",
            error_code="INVALID_BANK_LEDGER_ACCOUNT",
        )
    return acct


async def list_bank_accounts(db: AsyncSession, *, book: Book) -> list[BankAccountResponse]:
    rows = (
        await db.execute(
            select(BankAccount, Account)
            .join(Account, BankAccount.account_id == Account.id)
            .where(BankAccount.book_id == book.id)
            .order_by(BankAccount.created_at.asc())
        )
    ).all()
    if not rows:
        return []
    acct_ids = [ba.id for ba, _ in rows]
    cnt_rows = (
        await db.execute(
            select(BankTransaction.bank_account_id, func.count(BankTransaction.id))
            .where(BankTransaction.bank_account_id.in_(acct_ids))
            .group_by(BankTransaction.bank_account_id)
        )
    ).all()
    cnt_map = {aid: int(cnt) for aid, cnt in cnt_rows}
    return [
        BankAccountResponse(
            id=ba.id,
            bank_name=ba.bank_name,
            account_name=ba.account_name,
            account_no=ba.account_no,
            account_id=ba.account_id,
            account_code=acct.code,
            account_name_ledger=acct.name,
            opening_bank_balance=_fmt(ba.opening_bank_balance),
            currency=ba.currency,
            is_active=ba.is_active,
            txn_count=cnt_map.get(ba.id, 0),
            created_at=ba.created_at,
        )
        for ba, acct in rows
    ]


async def create_bank_account(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: CreateBankAccountRequest,
    ip_address: str | None = None,
) -> BankAccountResponse:
    exists = (
        await db.execute(
            select(BankAccount.id).where(
                BankAccount.book_id == book.id,
                BankAccount.account_no == payload.account_no.strip(),
            )
        )
    ).scalar_one_or_none()
    if exists is not None:
        raise ConflictAppError(
            f"银行账号 {payload.account_no.strip()} 已存在",
            error_code="BANK_ACCOUNT_EXISTS",
        )
    acct = await _get_cash_leaf_account(
        db, book_id=book.id, account_code=payload.account_code.strip()
    )
    ba = BankAccount(
        tenant_id=book.tenant_id,
        book_id=book.id,
        bank_name=payload.bank_name.strip(),
        account_name=payload.account_name.strip(),
        account_no=payload.account_no.strip(),
        account_id=acct.id,
        opening_bank_balance=to_money(payload.opening_bank_balance),
        currency=payload.currency.strip().upper() or "CNY",
        is_active=True,
    )
    db.add(ba)
    await db.flush()
    await seed_default_rules(db, book=book, only_if_empty=True)

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="BANK_ACCOUNT_CREATED",
        entity_type="BANK_ACCOUNT",
        entity_id=ba.id,
        after_data={
            "bank_name": ba.bank_name,
            "account_no": ba.account_no,
            "account_code": acct.code,
        },
        ip_address=ip_address,
    )
    return BankAccountResponse(
        id=ba.id,
        bank_name=ba.bank_name,
        account_name=ba.account_name,
        account_no=ba.account_no,
        account_id=ba.account_id,
        account_code=acct.code,
        account_name_ledger=acct.name,
        opening_bank_balance=_fmt(ba.opening_bank_balance),
        currency=ba.currency,
        is_active=ba.is_active,
        txn_count=0,
        created_at=ba.created_at,
    )


async def update_bank_account(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    bank_account_id: uuid.UUID,
    payload: UpdateBankAccountRequest,
    ip_address: str | None = None,
) -> BankAccountResponse:
    ba = (
        await db.execute(
            select(BankAccount).where(BankAccount.id == bank_account_id).with_for_update()
        )
    ).scalar_one_or_none()
    if ba is None:
        raise NotFoundAppError("银行账户不存在", error_code="BANK_ACCOUNT_NOT_FOUND")
    if payload.bank_name is not None:
        ba.bank_name = payload.bank_name.strip()
    if payload.account_name is not None:
        ba.account_name = payload.account_name.strip()
    if payload.opening_bank_balance is not None:
        ba.opening_bank_balance = to_money(payload.opening_bank_balance)
    if payload.is_active is not None:
        ba.is_active = payload.is_active
    await db.flush()
    acct = (await db.execute(select(Account).where(Account.id == ba.account_id))).scalar_one()
    cnt = int(
        (
            await db.execute(
                select(func.count(BankTransaction.id)).where(
                    BankTransaction.bank_account_id == ba.id
                )
            )
        ).scalar_one()
    )
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="BANK_ACCOUNT_UPDATED",
        entity_type="BANK_ACCOUNT",
        entity_id=ba.id,
        after_data={
            "opening_bank_balance": _fmt(ba.opening_bank_balance),
            "is_active": ba.is_active,
        },
        ip_address=ip_address,
    )
    return BankAccountResponse(
        id=ba.id,
        bank_name=ba.bank_name,
        account_name=ba.account_name,
        account_no=ba.account_no,
        account_id=ba.account_id,
        account_code=acct.code,
        account_name_ledger=acct.name,
        opening_bank_balance=_fmt(ba.opening_bank_balance),
        currency=ba.currency,
        is_active=ba.is_active,
        txn_count=cnt,
        created_at=ba.created_at,
    )


async def list_rules(db: AsyncSession, *, book: Book) -> list[BankRuleResponse]:
    rows = (
        await db.execute(
            select(BankClassificationRule)
            .where(BankClassificationRule.book_id == book.id)
            .order_by(
                BankClassificationRule.priority.asc(),
                BankClassificationRule.created_at.asc(),
            )
        )
    ).scalars().all()
    return [
        BankRuleResponse(
            id=r.id,
            name=r.name,
            priority=r.priority,
            direction=r.direction,
            match_field=r.match_field,
            match_keyword=r.match_keyword,
            target_account_code=r.target_account_code,
            aux_type=r.aux_type,
            aux_item_id=r.aux_item_id,
            is_internal_transfer=r.is_internal_transfer,
            summary_template=r.summary_template,
            is_active=r.is_active,
            created_at=r.created_at,
        )
        for r in rows
    ]


async def create_rule(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    payload: CreateBankRuleRequest,
    ip_address: str | None = None,
) -> BankRuleResponse:
    if not payload.is_internal_transfer and not payload.target_account_code.strip():
        raise ValidationAppError("非内部互转规则必须指定目标会计科目编码")
    if payload.target_account_code.strip():
        acct = (
            await db.execute(
                select(Account).where(
                    Account.book_id == book.id, Account.code == payload.target_account_code.strip()
                )
            )
        ).scalar_one_or_none()
        if acct is None or not acct.is_leaf:
            raise ValidationAppError(
                f"目标科目 {payload.target_account_code} 不存在或非末级科目",
                error_code="INVALID_ACCOUNT",
            )
    aux_type, aux_item_id = await validate_aux_item_in_book(
        db,
        book_id=book.id,
        aux_item_id=payload.aux_item_id,
        aux_type=payload.aux_type,
    )
    rule = BankClassificationRule(
        tenant_id=book.tenant_id,
        book_id=book.id,
        name=payload.name.strip(),
        priority=payload.priority,
        direction=payload.direction,
        match_field=payload.match_field,
        match_keyword=payload.match_keyword.strip(),
        target_account_code=payload.target_account_code.strip(),
        aux_type=aux_type,
        aux_item_id=aux_item_id,
        is_internal_transfer=payload.is_internal_transfer,
        summary_template=payload.summary_template.strip(),
        is_active=payload.is_active,
    )
    db.add(rule)
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="BANK_RULE_CREATED",
        entity_type="BANK_RULE",
        entity_id=rule.id,
        after_data={"name": rule.name, "keyword": rule.match_keyword},
        ip_address=ip_address,
    )
    return BankRuleResponse(
        id=rule.id,
        name=rule.name,
        priority=rule.priority,
        direction=rule.direction,
        match_field=rule.match_field,
        match_keyword=rule.match_keyword,
        target_account_code=rule.target_account_code,
        aux_type=rule.aux_type,
        aux_item_id=rule.aux_item_id,
        is_internal_transfer=rule.is_internal_transfer,
        summary_template=rule.summary_template,
        is_active=rule.is_active,
        created_at=rule.created_at,
    )


async def delete_rule(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    rule_id: uuid.UUID,
    ip_address: str | None = None,
) -> None:
    rule = (
        await db.execute(select(BankClassificationRule).where(BankClassificationRule.id == rule_id))
    ).scalar_one_or_none()
    if rule is None:
        raise NotFoundAppError("归类规则不存在", error_code="BANK_RULE_NOT_FOUND")
    await db.delete(rule)
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="BANK_RULE_DELETED",
        entity_type="BANK_RULE",
        entity_id=rule_id,
        ip_address=ip_address,
    )


# ---------------- Step 1: 模板化导入 ----------------


MAX_BANK_FILE_BYTES = 20 * 1024 * 1024


async def import_bank_statement(
    db: AsyncSession,
    *,
    tenant: Tenant,
    book: Book,
    actor_user_id: uuid.UUID,
    bank_account_id: uuid.UUID,
    file_name: str,
    content_type: str,
    data: bytes,
    bank_preset: str = "GENERIC",
    ip_address: str | None = None,
) -> BankImportResponse:
    if len(data) > MAX_BANK_FILE_BYTES:
        raise ValidationAppError("单个流水文件不能超过 20 MB", error_code="BANK_FILE_TOO_LARGE")
    await check_tenant_storage_quota(db, tenant, len(data))

    ba = (
        await db.execute(select(BankAccount).where(BankAccount.id == bank_account_id))
    ).scalar_one_or_none()
    if ba is None:
        raise NotFoundAppError("银行账户不存在", error_code="BANK_ACCOUNT_NOT_FOUND")

    parsed = parse_bank_statement(file_name, data, bank_preset=bank_preset)
    file_sha = hashlib.sha256(data).hexdigest()
    safe_name = sanitize_filename(file_name)
    batch_id = uuid.uuid4()
    storage_key = build_bank_statement_key(book.tenant_id, book.id, batch_id, safe_name)

    imported = 0
    duplicate = 0
    failed = len(parsed.errors)
    errors = list(parsed.errors)

    existing_hashes = set(
        (
            await db.execute(
                select(BankTransaction.dedup_hash).where(
                    BankTransaction.book_id == book.id,
                    BankTransaction.bank_account_id == ba.id,
                )
            )
        ).scalars().all()
    )

    checked_unlocked_dates: set[date] = set()
    to_insert: list[BankTransaction] = []
    for row in parsed.rows:
        if row.dedup_hash in existing_hashes:
            duplicate += 1
            continue
        period = row.txn_date.strftime("%Y-%m")
        if row.txn_date not in checked_unlocked_dates:
            try:
                await assert_not_locked(
                    db, book_id=book.id, tx_date=row.txn_date, period=period, module="BANKING"
                )
                checked_unlocked_dates.add(row.txn_date)
            except ConflictAppError as exc:
                failed += 1
                errors.append({"row_no": row.row_no, "message": exc.message})
                continue

        existing_hashes.add(row.dedup_hash)
        to_insert.append(
            BankTransaction(
                tenant_id=book.tenant_id,
                book_id=book.id,
                bank_account_id=ba.id,
                txn_date=row.txn_date,
                period=period,
                direction=row.direction,
                amount=row.amount,
                balance_after=row.balance_after,
                counterparty_name=row.counterparty_name,
                counterparty_account=row.counterparty_account,
                summary=row.summary,
                bank_serial_no=row.bank_serial_no,
                dedup_hash=row.dedup_hash,
                source_file_name=safe_name,
                source_file_sha256=file_sha,
                source_storage_key=storage_key,
                status=BankTxnStatus.IMPORTED.value,
                imported_by=actor_user_id,
            )
        )
        imported += 1

    if to_insert:
        db.add_all(to_insert)
        await db.flush()
        await put_object(storage_key, data, content_type or "application/octet-stream")

    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="BANK_STATEMENT_IMPORTED",
        entity_type="BANK_ACCOUNT",
        entity_id=ba.id,
        after_data={
            "file_name": safe_name,
            "imported": imported,
            "duplicate": duplicate,
            "failed": failed,
        },
        ip_address=ip_address,
    )
    return BankImportResponse(
        bank_account_id=ba.id,
        file_name=safe_name,
        bank_preset=bank_preset,
        total_rows=len(parsed.rows) + len(parsed.errors),
        imported_count=imported,
        duplicate_count=duplicate,
        failed_count=failed,
        detected_columns=parsed.detected_columns,
        errors=errors,
    )


# ---------------- Step 2: 规则自动归类 ----------------


def _rule_matches(rule: BankClassificationRule, txn: BankTransaction) -> bool:
    if rule.direction != BankRuleDirection.BOTH.value and rule.direction != txn.direction:
        return False
    keywords = [
        k.strip().lower()
        for k in re.split(r"[,，|;；]+", rule.match_keyword)
        if k.strip()
    ]
    if not keywords:
        return False
    if rule.match_field == BankRuleMatchField.COUNTERPARTY.value:
        haystack = txn.counterparty_name.lower()
    elif rule.match_field == BankRuleMatchField.SUMMARY.value:
        haystack = txn.summary.lower()
    else:
        haystack = f"{txn.counterparty_name} {txn.summary}".lower()
    return any(kw in haystack for kw in keywords)


async def classify_transactions(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    bank_account_id: uuid.UUID | None = None,
    period: str | None = None,
    ip_address: str | None = None,
) -> BankStepSummaryResponse:
    await seed_default_rules(db, book=book, only_if_empty=True)
    rules = (
        await db.execute(
            select(BankClassificationRule)
            .where(
                BankClassificationRule.book_id == book.id,
                BankClassificationRule.is_active.is_(True),
            )
            .order_by(
                BankClassificationRule.priority.asc(),
                BankClassificationRule.created_at.asc(),
            )
        )
    ).scalars().all()

    filters = [
        BankTransaction.book_id == book.id,
        BankTransaction.status == BankTxnStatus.IMPORTED.value,
    ]
    if bank_account_id is not None:
        filters.append(BankTransaction.bank_account_id == bank_account_id)
    if period:
        filters.append(BankTransaction.period == period)

    txns = (await db.execute(select(BankTransaction).where(*filters))).scalars().all()
    classified = 0
    transfers = 0
    for txn in txns:
        for rule in rules:
            if _rule_matches(rule, txn):
                txn.rule_id = rule.id
                if rule.is_internal_transfer:
                    txn.status = BankTxnStatus.INTERNAL_TRANSFER.value
                    txn.match_note = f"规则判定内部互转：{rule.name}"
                    transfers += 1
                else:
                    txn.target_account_code = rule.target_account_code
                    txn.matched_aux_type = rule.aux_type
                    txn.matched_aux_item_id = rule.aux_item_id
                    txn.status = BankTxnStatus.CLASSIFIED.value
                    txn.match_note = f"命中规则：{rule.name}"
                    classified += 1
                break
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="BANK_AUTO_CLASSIFIED",
        entity_type="BOOK",
        entity_id=book.id,
        after_data={"processed": len(txns), "classified": classified, "transfers": transfers},
        ip_address=ip_address,
    )
    return BankStepSummaryResponse(
        step="CLASSIFY",
        processed=len(txns),
        updated=classified + transfers,
        details={"classified": classified, "internal_transfers": transfers},
    )


# ---------------- Step 3: 智能匹配已有发票 / 凭证 / 往来 ----------------


def _party_matches(a: str, b: str) -> bool:
    na = (a or "").strip().lower().replace("有限公司", "").replace("股份", "")
    nb = (b or "").strip().lower().replace("有限公司", "").replace("股份", "")
    if not na or not nb:
        return False
    return na in nb or nb in na


async def match_transactions(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    bank_account_id: uuid.UUID | None = None,
    period: str | None = None,
    ip_address: str | None = None,
) -> BankStepSummaryResponse:
    filters = [
        BankTransaction.book_id == book.id,
        BankTransaction.status.in_(
            [BankTxnStatus.IMPORTED.value, BankTxnStatus.CLASSIFIED.value]
        ),
        BankTransaction.voucher_id.is_(None),
    ]
    if bank_account_id is not None:
        filters.append(BankTransaction.bank_account_id == bank_account_id)
    if period:
        filters.append(BankTransaction.period == period)

    txns = (await db.execute(select(BankTransaction).where(*filters))).scalars().all()
    if not txns:
        return BankStepSummaryResponse(step="MATCH", processed=0, updated=0, details={})

    already_matched_inv_ids = set(
        (
            await db.execute(
                select(BankTransaction.matched_invoice_id).where(
                    BankTransaction.book_id == book.id,
                    BankTransaction.matched_invoice_id.is_not(None),
                )
            )
        ).scalars().all()
    )
    invoices = (
        await db.execute(
            select(Invoice).where(
                Invoice.book_id == book.id,
                Invoice.status != InvoiceStatus.VOIDED.value,
            )
        )
    ).scalars().all()

    aux_items = (
        await db.execute(
            select(AuxiliaryItem).where(
                AuxiliaryItem.book_id == book.id,
                AuxiliaryItem.is_active.is_(True),
                AuxiliaryItem.aux_type.in_([AuxType.CUSTOMER.value, AuxType.SUPPLIER.value]),
            )
        )
    ).scalars().all()

    bank_accts = {
        ba.id: ba
        for ba in (
            await db.execute(select(BankAccount).where(BankAccount.book_id == book.id))
        ).scalars().all()
    }
    already_linked_voucher_ids = set(
        (
            await db.execute(
                select(BankTransaction.voucher_id).where(
                    BankTransaction.book_id == book.id,
                    BankTransaction.voucher_id.is_not(None),
                )
            )
        ).scalars().all()
    )

    matched_invoices = 0
    matched_vouchers = 0
    matched_aux = 0

    for txn in txns:
        ba = bank_accts.get(txn.bank_account_id)
        # 1) 优先匹配已有未关联流水的同银行科目已过账凭证（避免调节表重复出现）
        if ba is not None:
            v_stmt = (
                select(Voucher)
                .join(VoucherLine, Voucher.id == VoucherLine.voucher_id)
                .where(
                    Voucher.book_id == book.id,
                    Voucher.status == VoucherStatus.POSTED.value,
                    Voucher.source_type != VoucherSourceType.OPENING.value,
                    VoucherLine.account_id == ba.account_id,
                    VoucherLine.debit_amount == txn.amount
                    if txn.direction == BankTxnDirection.IN.value
                    else VoucherLine.credit_amount == txn.amount,
                )
                .order_by(Voucher.voucher_date.asc())
            )
            candidates = (await db.execute(v_stmt)).scalars().all()
            matched_v: Voucher | None = None
            for v in candidates:
                if v.id in already_linked_voucher_ids:
                    continue
                if abs((v.voucher_date - txn.txn_date).days) <= 7:
                    matched_v = v
                    break
            if matched_v is not None:
                already_linked_voucher_ids.add(matched_v.id)
                txn.voucher_id = matched_v.id
                txn.is_reconciled = True
                txn.reconciled_period = txn.period
                txn.status = BankTxnStatus.VOUCHERED.value
                txn.match_note = (
                    f"自动勾稽已过账凭证 "
                    f"{format_voucher_no(matched_v.voucher_word, matched_v.voucher_no)}"
                )
                matched_vouchers += 1
                continue

        # 2) 智能匹配数电票（方向对应 + 精确金额 + 对方名称或 ±45 天）
        expected_dir = (
            InvoiceDirection.OUTPUT.value
            if txn.direction == BankTxnDirection.IN.value
            else InvoiceDirection.INPUT.value
        )
        best_inv: Invoice | None = None
        for inv in invoices:
            if inv.id in already_matched_inv_ids or inv.direction != expected_dir:
                continue
            if to_money(abs(inv.total_amount)) != txn.amount:
                continue
            inv_party = inv.buyer_name if expected_dir == "OUTPUT" else inv.seller_name
            day_diff = abs((inv.issue_date - txn.txn_date).days)
            if _party_matches(inv_party, txn.counterparty_name) or day_diff <= 45:
                best_inv = inv
                if _party_matches(inv_party, txn.counterparty_name):
                    break

        if best_inv is not None:
            already_matched_inv_ids.add(best_inv.id)
            txn.matched_invoice_id = best_inv.id
            txn.target_account_code = (
                "1122" if txn.direction == BankTxnDirection.IN.value else "2202"
            )
            txn.matched_aux_type = (
                AuxType.CUSTOMER.value
                if txn.direction == BankTxnDirection.IN.value
                else AuxType.SUPPLIER.value
            )
            txn.status = BankTxnStatus.MATCHED.value
            txn.match_note = (
                f"智能匹配发票 {best_inv.invoice_no}（价税合计 {best_inv.total_amount}）"
            )
            matched_invoices += 1
            continue

        # 3) 按对方户名匹配往来辅助核算档案
        want_aux_type = (
            AuxType.CUSTOMER.value
            if txn.direction == BankTxnDirection.IN.value
            else AuxType.SUPPLIER.value
        )
        if txn.counterparty_name and (
            not txn.target_account_code or txn.target_account_code in ("1122", "2202")
        ):
            found_aux = next(
                (
                    item
                    for item in aux_items
                    if item.aux_type == want_aux_type
                    and _party_matches(item.name, txn.counterparty_name)
                ),
                None,
            )
            if found_aux is not None:
                txn.target_account_code = "1122" if want_aux_type == "CUSTOMER" else "2202"
                txn.matched_aux_type = found_aux.aux_type
                txn.matched_aux_item_id = found_aux.id
                txn.status = BankTxnStatus.MATCHED.value
                txn.match_note = f"智能匹配往来单位：{found_aux.code} {found_aux.name}"
                matched_aux += 1

    await db.flush()
    total_updated = matched_invoices + matched_vouchers + matched_aux
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="BANK_SMART_MATCHED",
        entity_type="BOOK",
        entity_id=book.id,
        after_data={
            "processed": len(txns),
            "matched_invoices": matched_invoices,
            "matched_vouchers": matched_vouchers,
            "matched_aux": matched_aux,
        },
        ip_address=ip_address,
    )
    return BankStepSummaryResponse(
        step="MATCH",
        processed=len(txns),
        updated=total_updated,
        details={
            "matched_invoices": matched_invoices,
            "matched_vouchers": matched_vouchers,
            "matched_aux": matched_aux,
        },
    )


# ---------------- Step 4: 内部互转检测与排除 ----------------


async def detect_internal_transfers(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    period: str | None = None,
    ip_address: str | None = None,
) -> BankStepSummaryResponse:
    bank_accts = (
        await db.execute(select(BankAccount).where(BankAccount.book_id == book.id))
    ).scalars().all()
    own_nos = {ba.account_no.strip().upper() for ba in bank_accts if ba.account_no.strip()}
    book_name_norm = book.name.strip().replace(" ", "")

    filters = [
        BankTransaction.book_id == book.id,
        BankTransaction.status.in_(
            [
                BankTxnStatus.IMPORTED.value,
                BankTxnStatus.CLASSIFIED.value,
                BankTxnStatus.MATCHED.value,
                BankTxnStatus.INTERNAL_TRANSFER.value,
            ]
        ),
        BankTransaction.voucher_id.is_(None),
        BankTransaction.transfer_pair_id.is_(None),
    ]
    if period:
        filters.append(BankTransaction.period == period)

    txns = (
        await db.execute(
            select(BankTransaction).where(*filters).order_by(BankTransaction.txn_date.asc())
        )
    ).scalars().all()

    paired_ids: set[uuid.UUID] = set()
    pair_count = 0
    single_count = 0

    # 1) 跨银行账户成对互转匹配（同金额、相反方向、±3 天）
    outs = [t for t in txns if t.direction == BankTxnDirection.OUT.value]
    ins = [t for t in txns if t.direction == BankTxnDirection.IN.value]
    transfer_keywords = ("互转", "调拨", "同名", "归集", "转款", "划转")

    for out_t in outs:
        if out_t.id in paired_ids:
            continue
        for in_t in ins:
            if in_t.id in paired_ids or in_t.bank_account_id == out_t.bank_account_id:
                continue
            if in_t.amount != out_t.amount:
                continue
            if abs((in_t.txn_date - out_t.txn_date).days) > 3:
                continue
            out_cp_acct = out_t.counterparty_account.strip().upper()
            in_cp_acct = in_t.counterparty_account.strip().upper()
            is_self = (
                out_cp_acct in own_nos
                or in_cp_acct in own_nos
                or _party_matches(out_t.counterparty_name, book_name_norm)
                or _party_matches(in_t.counterparty_name, book_name_norm)
                or any(kw in f"{out_t.summary} {in_t.summary}" for kw in transfer_keywords)
            )
            if is_self:
                out_t.transfer_pair_id = in_t.id
                in_t.transfer_pair_id = out_t.id
                out_t.status = BankTxnStatus.INTERNAL_TRANSFER.value
                in_t.status = BankTxnStatus.INTERNAL_TRANSFER.value
                out_t.match_note = f"已配对内部互转（转入流水 {in_t.txn_date} {in_t.amount}）"
                in_t.match_note = f"已配对内部互转（转出流水 {out_t.txn_date} {out_t.amount}）"
                paired_ids.add(out_t.id)
                paired_ids.add(in_t.id)
                pair_count += 1
                break

    # 2) 单边对方账号命中本公司自有账户
    for txn in txns:
        if txn.id in paired_ids or txn.status == BankTxnStatus.INTERNAL_TRANSFER.value:
            continue
        cp_acct = txn.counterparty_account.strip().upper()
        if cp_acct and cp_acct in own_nos:
            txn.status = BankTxnStatus.INTERNAL_TRANSFER.value
            txn.match_note = f"对方账号 {txn.counterparty_account} 为本账套自有账户，标记内部互转"
            single_count += 1

    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="BANK_INTERNAL_TRANSFERS_DETECTED",
        entity_type="BOOK",
        entity_id=book.id,
        after_data={"paired_sets": pair_count, "single_flagged": single_count},
        ip_address=ip_address,
    )
    return BankStepSummaryResponse(
        step="DETECT_TRANSFERS",
        processed=len(txns),
        updated=pair_count * 2 + single_count,
        details={"paired_sets": pair_count, "single_flagged": single_count},
    )


# ---------------- 流水查询与单条调整 ----------------


async def list_transactions(
    db: AsyncSession,
    *,
    book: Book,
    bank_account_id: uuid.UUID | None = None,
    period: str | None = None,
    status: str | None = None,
    direction: str | None = None,
    keyword: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> BankTxnListPageResponse:
    base_filters = [BankTransaction.book_id == book.id]
    if bank_account_id is not None:
        base_filters.append(BankTransaction.bank_account_id == bank_account_id)
    if period:
        base_filters.append(BankTransaction.period == period)

    status_rows = (
        await db.execute(
            select(BankTransaction.status, func.count(BankTransaction.id))
            .where(*base_filters)
            .group_by(BankTransaction.status)
        )
    ).all()
    status_counts = {str(st): int(cnt) for st, cnt in status_rows}

    filters = list(base_filters)
    if status:
        filters.append(BankTransaction.status == status)
    if direction:
        filters.append(BankTransaction.direction == direction)
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        filters.append(
            or_(
                BankTransaction.counterparty_name.ilike(kw),
                BankTransaction.summary.ilike(kw),
                BankTransaction.bank_serial_no.ilike(kw),
            )
        )

    total = int(
        (await db.execute(select(func.count(BankTransaction.id)).where(*filters))).scalar_one()
    )
    sum_in = to_money(
        (
            await db.execute(
                select(func.coalesce(func.sum(BankTransaction.amount), ZERO_MONEY)).where(
                    *filters, BankTransaction.direction == BankTxnDirection.IN.value
                )
            )
        ).scalar_one()
    )
    sum_out = to_money(
        (
            await db.execute(
                select(func.coalesce(func.sum(BankTransaction.amount), ZERO_MONEY)).where(
                    *filters, BankTransaction.direction == BankTxnDirection.OUT.value
                )
            )
        ).scalar_one()
    )

    rows = (
        await db.execute(
            select(BankTransaction)
            .where(*filters)
            .order_by(BankTransaction.txn_date.desc(), BankTransaction.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()

    acct_ids = {t.bank_account_id for t in rows}
    acct_map = {}
    if acct_ids:
        acct_rows = (
            await db.execute(select(BankAccount).where(BankAccount.id.in_(acct_ids)))
        ).scalars().all()
        acct_map = {a.id: f"{a.bank_name} · {a.account_name}" for a in acct_rows}

    rule_ids = {t.rule_id for t in rows if t.rule_id is not None}
    rule_map = {}
    if rule_ids:
        rule_rows = (
            await db.execute(
                select(BankClassificationRule.id, BankClassificationRule.name).where(
                    BankClassificationRule.id.in_(rule_ids)
                )
            )
        ).all()
        rule_map = {rid: rname for rid, rname in rule_rows}

    inv_ids = {t.matched_invoice_id for t in rows if t.matched_invoice_id is not None}
    inv_map = {}
    if inv_ids:
        inv_rows = (
            await db.execute(select(Invoice.id, Invoice.invoice_no).where(Invoice.id.in_(inv_ids)))
        ).all()
        inv_map = {iid: ino for iid, ino in inv_rows}

    v_ids = {t.voucher_id for t in rows if t.voucher_id is not None}
    v_map = {}
    if v_ids:
        v_rows = (
            await db.execute(
                select(Voucher.id, Voucher.voucher_word, Voucher.voucher_no, Voucher.status).where(
                    Voucher.id.in_(v_ids)
                )
            )
        ).all()
        v_map = {vid: (format_voucher_no(w, n), st) for vid, w, n, st in v_rows}

    items = [
        BankTxnItem(
            id=t.id,
            bank_account_id=t.bank_account_id,
            bank_account_name=acct_map.get(t.bank_account_id, ""),
            txn_date=t.txn_date,
            period=t.period,
            direction=t.direction,
            amount=_fmt(t.amount),
            balance_after=_fmt(t.balance_after) if t.balance_after is not None else None,
            counterparty_name=t.counterparty_name,
            counterparty_account=t.counterparty_account,
            summary=t.summary,
            bank_serial_no=t.bank_serial_no,
            source_file_name=t.source_file_name,
            status=t.status,
            rule_id=t.rule_id,
            rule_name=rule_map.get(t.rule_id) if t.rule_id else None,
            target_account_code=t.target_account_code,
            matched_invoice_id=t.matched_invoice_id,
            matched_invoice_no=inv_map.get(t.matched_invoice_id) if t.matched_invoice_id else None,
            matched_aux_type=t.matched_aux_type,
            matched_aux_item_id=t.matched_aux_item_id,
            transfer_pair_id=t.transfer_pair_id,
            voucher_id=t.voucher_id,
            voucher_no_display=v_map[t.voucher_id][0] if t.voucher_id in v_map else None,
            voucher_status=v_map[t.voucher_id][1] if t.voucher_id in v_map else None,
            match_note=t.match_note,
            is_reconciled=t.is_reconciled,
            reconciled_period=t.reconciled_period,
            created_at=t.created_at,
        )
        for t in rows
    ]

    return BankTxnListPageResponse(
        total=total,
        limit=limit,
        offset=offset,
        sum_in=_fmt(sum_in),
        sum_out=_fmt(sum_out),
        status_counts=status_counts,
        items=items,
    )


async def get_transaction_detail(db: AsyncSession, *, txn_id: uuid.UUID) -> BankTxnItem:
    txn = (
        await db.execute(select(BankTransaction).where(BankTransaction.id == txn_id))
    ).scalar_one_or_none()
    if txn is None:
        raise NotFoundAppError("银行流水不存在或无权访问", error_code="BANK_TXN_NOT_FOUND")
    ba = (
        await db.execute(select(BankAccount).where(BankAccount.id == txn.bank_account_id))
    ).scalar_one_or_none()
    rule_name = None
    if txn.rule_id:
        rule_name = (
            await db.execute(
                select(BankClassificationRule.name).where(BankClassificationRule.id == txn.rule_id)
            )
        ).scalar_one_or_none()
    inv_no = None
    if txn.matched_invoice_id:
        inv_no = (
            await db.execute(
                select(Invoice.invoice_no).where(Invoice.id == txn.matched_invoice_id)
            )
        ).scalar_one_or_none()
    v_display, v_status = None, None
    if txn.voucher_id:
        vrow = (
            await db.execute(
                select(Voucher.voucher_word, Voucher.voucher_no, Voucher.status).where(
                    Voucher.id == txn.voucher_id
                )
            )
        ).first()
        if vrow:
            v_display = format_voucher_no(vrow[0], vrow[1])
            v_status = vrow[2]
    return BankTxnItem(
        id=txn.id,
        bank_account_id=txn.bank_account_id,
        bank_account_name=f"{ba.bank_name} · {ba.account_name}" if ba else "",
        txn_date=txn.txn_date,
        period=txn.period,
        direction=txn.direction,
        amount=_fmt(txn.amount),
        balance_after=_fmt(txn.balance_after) if txn.balance_after is not None else None,
        counterparty_name=txn.counterparty_name,
        counterparty_account=txn.counterparty_account,
        summary=txn.summary,
        bank_serial_no=txn.bank_serial_no,
        source_file_name=txn.source_file_name,
        status=txn.status,
        rule_id=txn.rule_id,
        rule_name=rule_name,
        target_account_code=txn.target_account_code,
        matched_invoice_id=txn.matched_invoice_id,
        matched_invoice_no=inv_no,
        matched_aux_type=txn.matched_aux_type,
        matched_aux_item_id=txn.matched_aux_item_id,
        transfer_pair_id=txn.transfer_pair_id,
        voucher_id=txn.voucher_id,
        voucher_no_display=v_display,
        voucher_status=v_status,
        match_note=txn.match_note,
        is_reconciled=txn.is_reconciled,
        reconciled_period=txn.reconciled_period,
        created_at=txn.created_at,
    )


async def update_transaction(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    txn_id: uuid.UUID,
    payload: UpdateBankTxnRequest,
    ip_address: str | None = None,
) -> BankTxnItem:
    txn = (
        await db.execute(
            select(BankTransaction).where(BankTransaction.id == txn_id).with_for_update()
        )
    ).scalar_one_or_none()
    if txn is None:
        raise NotFoundAppError("银行流水不存在或无权访问", error_code="BANK_TXN_NOT_FOUND")
    if txn.status == BankTxnStatus.VOUCHERED.value:
        raise ConflictAppError(
            "已生成凭证的流水不允许修改", error_code="BANK_TXN_ALREADY_VOUCHERED"
        )
    await assert_not_locked(
        db, book_id=book.id, tx_date=txn.txn_date, period=txn.period, module="BANKING"
    )
    if payload.target_account_code is not None:
        code = payload.target_account_code.strip()
        if code:
            acct = (
                await db.execute(
                    select(Account).where(Account.book_id == book.id, Account.code == code)
                )
            ).scalar_one_or_none()
            if acct is None or not acct.is_leaf:
                raise ValidationAppError(
                    f"科目 {code} 不存在或非末级科目", error_code="INVALID_ACCOUNT"
                )
            txn.target_account_code = code
            if txn.status == BankTxnStatus.IMPORTED.value and payload.status is None:
                txn.status = BankTxnStatus.CLASSIFIED.value
        else:
            txn.target_account_code = None
    if payload.matched_aux_item_id is not None:
        expected_type = (
            payload.matched_aux_type.strip() or None
            if payload.matched_aux_type is not None
            else None
        )
        txn.matched_aux_type, txn.matched_aux_item_id = await validate_aux_item_in_book(
            db,
            book_id=book.id,
            aux_item_id=payload.matched_aux_item_id,
            aux_type=expected_type,
        )
    elif payload.matched_aux_type is not None:
        cleaned_type = payload.matched_aux_type.strip() or None
        if cleaned_type is not None and txn.matched_aux_item_id is not None:
            txn.matched_aux_type, txn.matched_aux_item_id = await validate_aux_item_in_book(
                db,
                book_id=book.id,
                aux_item_id=txn.matched_aux_item_id,
                aux_type=cleaned_type,
            )
        else:
            txn.matched_aux_type = cleaned_type
    if payload.status is not None:
        txn.status = payload.status
    if payload.match_note is not None:
        txn.match_note = payload.match_note.strip()
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="BANK_TXN_UPDATED",
        entity_type="BANK_TXN",
        entity_id=txn.id,
        after_data={"status": txn.status, "target_account_code": txn.target_account_code},
        ip_address=ip_address,
    )
    return await get_transaction_detail(db, txn_id=txn.id)


# ---------------- Step 5A: 批量生成凭证 ----------------


async def generate_voucher_for_bank_txn(
    db: AsyncSession,
    *,
    book: Book,
    actor_user_id: uuid.UUID,
    txn_id: uuid.UUID,
    options: BatchGenerateBankVouchersRequest,
    ip_address: str | None = None,
) -> str:
    txn = (
        await db.execute(
            select(BankTransaction).where(BankTransaction.id == txn_id).with_for_update()
        )
    ).scalar_one_or_none()
    if txn is None:
        raise NotFoundAppError("银行流水不存在或无权访问", error_code="BANK_TXN_NOT_FOUND")
    if txn.status == BankTxnStatus.VOUCHERED.value:
        raise ConflictAppError(
            "该流水已关联记账凭证，请勿重复生成", error_code="BANK_TXN_ALREADY_VOUCHERED"
        )
    if txn.status == BankTxnStatus.IGNORED.value:
        raise ConflictAppError("已忽略的流水不可生成凭证", error_code="BANK_TXN_IGNORED")

    await assert_not_locked(
        db, book_id=book.id, tx_date=txn.txn_date, period=txn.period, module="BANKING"
    )

    ba = (
        await db.execute(select(BankAccount).where(BankAccount.id == txn.bank_account_id))
    ).scalar_one()
    bank_acct = (await db.execute(select(Account).where(Account.id == ba.account_id))).scalar_one()

    # 内部互转默认排除，防止双倍虚增收支
    if txn.status == BankTxnStatus.INTERNAL_TRANSFER.value:
        if not options.include_internal_transfers:
            raise ValidationAppError(
                "该流水为内部互转，默认已排除避免重复入账",
                error_code="INTERNAL_TRANSFER_EXCLUDED",
            )
        if txn.transfer_pair_id is None or txn.direction != BankTxnDirection.OUT.value:
            raise ValidationAppError(
                "内部互转仅允许从已配对的转出端统一生成一次划转凭证",
                error_code="INTERNAL_TRANSFER_PAIR_REQUIRED",
            )
        pair = (
            await db.execute(
                select(BankTransaction)
                .where(BankTransaction.id == txn.transfer_pair_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if pair is None:
            raise ValidationAppError(
                "未找到配对转入流水", error_code="INTERNAL_TRANSFER_PAIR_REQUIRED"
            )
        pair_ba = (
            await db.execute(select(BankAccount).where(BankAccount.id == pair.bank_account_id))
        ).scalar_one()
        pair_acct = (
            await db.execute(select(Account).where(Account.id == pair_ba.account_id))
        ).scalar_one()
        if pair_acct.id == bank_acct.id:
            raise ValidationAppError(
                "两笔互转流水映射至同一总账科目（1002），无需生成总账凭证",
                error_code="INTERNAL_TRANSFER_SAME_LEDGER",
            )
        summary = f"内部账户划转 {ba.bank_name} → {pair_ba.bank_name}"
        lines = [
            VoucherLineInput(
                account_id=pair_acct.id,
                summary=summary,
                debit_amount=txn.amount,
                credit_amount=ZERO_MONEY,
            ),
            VoucherLineInput(
                account_id=bank_acct.id,
                summary=summary,
                debit_amount=ZERO_MONEY,
                credit_amount=txn.amount,
            ),
        ]
        voucher = await create_voucher_draft(
            db,
            book=book,
            actor_user_id=actor_user_id,
            payload=CreateVoucherRequest(
                period=txn.period,
                voucher_word=options.voucher_word,
                voucher_date=txn.txn_date,
                summary=summary,
                attachment_count=0,
                lines=lines,
            ),
            source_type=VoucherSourceType.BANKING.value,
            source_id=txn.id,
            ip_address=ip_address,
        )
        if options.auto_post:
            await approve_voucher(
                db,
                book=book,
                actor_user_id=actor_user_id,
                voucher_id=voucher.id,
                ip_address=ip_address,
            )
            voucher = await post_voucher(
                db,
                book=book,
                actor_user_id=actor_user_id,
                voucher_id=voucher.id,
                ip_address=ip_address,
            )
        for row in (txn, pair):
            row.voucher_id = voucher.id
            row.status = BankTxnStatus.VOUCHERED.value
            row.is_reconciled = True
            row.reconciled_period = txn.period
        await db.flush()
        return voucher.voucher_no_display

    if not txn.target_account_code:
        raise ValidationAppError(
            "流水尚未归类对方科目，请先执行“规则归类”或“智能匹配”",
            error_code="BANK_TXN_UNCLASSIFIED",
        )
    target_acct = (
        await db.execute(
            select(Account).where(
                Account.book_id == book.id, Account.code == txn.target_account_code
            )
        )
    ).scalar_one_or_none()
    if target_acct is None or not target_acct.is_leaf:
        raise ValidationAppError(
            f"对方科目 {txn.target_account_code} 不存在或非末级科目",
            error_code="INVALID_ACCOUNT",
        )

    party_hint = (
        AuxType.CUSTOMER.value
        if txn.direction == BankTxnDirection.IN.value
        else AuxType.SUPPLIER.value
    )
    target_aux = await resolve_aux_for_account(
        db,
        book=book,
        account=target_acct,
        preferred_aux_type=txn.matched_aux_type,
        preferred_aux_item_id=txn.matched_aux_item_id,
        counterparty_name=txn.counterparty_name,
        party_hint=party_hint,
        auto_create_aux=options.auto_create_aux,
    )
    summary = (
        txn.summary.strip()
        or f"{'收款' if txn.direction == 'IN' else '付款'} {txn.counterparty_name}".strip()
        or "银行流水入账"
    )
    if txn.direction == BankTxnDirection.IN.value:
        lines = [
            VoucherLineInput(
                account_id=bank_acct.id,
                summary=summary,
                debit_amount=txn.amount,
                credit_amount=ZERO_MONEY,
            ),
            VoucherLineInput(
                account_id=target_acct.id,
                summary=summary,
                debit_amount=ZERO_MONEY,
                credit_amount=txn.amount,
                aux_items=target_aux,
            ),
        ]
    else:
        lines = [
            VoucherLineInput(
                account_id=target_acct.id,
                summary=summary,
                debit_amount=txn.amount,
                credit_amount=ZERO_MONEY,
                aux_items=target_aux,
            ),
            VoucherLineInput(
                account_id=bank_acct.id,
                summary=summary,
                debit_amount=ZERO_MONEY,
                credit_amount=txn.amount,
            ),
        ]

    voucher = await create_voucher_draft(
        db,
        book=book,
        actor_user_id=actor_user_id,
        payload=CreateVoucherRequest(
            period=txn.period,
            voucher_word=options.voucher_word,
            voucher_date=txn.txn_date,
            summary=summary,
            attachment_count=0,
            lines=lines,
        ),
        source_type=VoucherSourceType.BANKING.value,
        source_id=txn.id,
        ip_address=ip_address,
    )
    if options.auto_post:
        await approve_voucher(
            db, book=book, actor_user_id=actor_user_id, voucher_id=voucher.id, ip_address=ip_address
        )
        voucher = await post_voucher(
            db, book=book, actor_user_id=actor_user_id, voucher_id=voucher.id, ip_address=ip_address
        )

    txn.voucher_id = voucher.id
    txn.status = BankTxnStatus.VOUCHERED.value
    txn.is_reconciled = True
    txn.reconciled_period = txn.period
    await db.flush()
    await record_audit(
        db,
        tenant_id=book.tenant_id,
        book_id=book.id,
        actor_user_id=actor_user_id,
        action="BANK_TXN_VOUCHER_GENERATED",
        entity_type="BANK_TXN",
        entity_id=txn.id,
        after_data={
            "voucher_id": str(voucher.id),
            "voucher_no": voucher.voucher_no_display,
            "auto_post": options.auto_post,
        },
        ip_address=ip_address,
    )
    return voucher.voucher_no_display


# ---------------- Step 5B: 期末银行余额调节表 ----------------


async def get_bank_reconciliation(
    db: AsyncSession,
    *,
    book: Book,
    bank_account_id: uuid.UUID,
    period: str,
) -> BankReconciliationResponse:
    ba = (
        await db.execute(select(BankAccount).where(BankAccount.id == bank_account_id))
    ).scalar_one_or_none()
    if ba is None:
        raise NotFoundAppError("银行账户不存在", error_code="BANK_ACCOUNT_NOT_FOUND")
    ledger_acct = (
        await db.execute(select(Account).where(Account.id == ba.account_id))
    ).scalar_one()

    _, period_end = period_date_bounds(period)

    # 1. 企业日记账期末余额（来自总账余额表；若该期间尚未初始化，则取最近 ≤ period 的期末余额）
    bal_row = (
        await db.execute(
            select(PeriodAccountBalance)
            .where(
                PeriodAccountBalance.book_id == book.id,
                PeriodAccountBalance.account_id == ba.account_id,
                PeriodAccountBalance.aux_hash == "",
                PeriodAccountBalance.period <= period,
            )
            .order_by(PeriodAccountBalance.period.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    book_ending = (
        to_money(bal_row.ending_debit - bal_row.ending_credit)
        if bal_row is not None
        else ZERO_MONEY
    )

    # 企业期初余额（用于计算期初差异提示）
    open_row = (
        await db.execute(
            select(PeriodAccountBalance).where(
                PeriodAccountBalance.book_id == book.id,
                PeriodAccountBalance.account_id == ba.account_id,
                PeriodAccountBalance.aux_hash == "",
                PeriodAccountBalance.period == book.start_period,
            )
        )
    ).scalar_one_or_none()
    book_opening = (
        to_money(open_row.opening_debit - open_row.opening_credit)
        if open_row is not None
        else ZERO_MONEY
    )

    # 2. 银行对账单期末余额与流水未达账项（银已收企未收 / 银已付企未付）
    txns_upto = (
        await db.execute(
            select(BankTransaction)
            .where(
                BankTransaction.bank_account_id == ba.id,
                BankTransaction.txn_date <= period_end,
                BankTransaction.status != BankTxnStatus.IGNORED.value,
            )
            .order_by(BankTransaction.txn_date.asc(), BankTransaction.created_at.asc())
        )
    ).scalars().all()

    latest_with_balance = next(
        (t for t in reversed(txns_upto) if t.balance_after is not None), None
    )
    if latest_with_balance is not None and latest_with_balance.balance_after is not None:
        idx = txns_upto.index(latest_with_balance)
        running = to_money(latest_with_balance.balance_after)
        for t in txns_upto[idx + 1 :]:
            running += t.amount if t.direction == BankTxnDirection.IN.value else -t.amount
        bank_ending = to_money(running)
    else:
        running = to_money(ba.opening_bank_balance)
        for t in txns_upto:
            running += t.amount if t.direction == BankTxnDirection.IN.value else -t.amount
        bank_ending = to_money(running)

    txn_v_ids = {t.voucher_id for t in txns_upto if t.voucher_id is not None}
    posted_v_periods: dict[uuid.UUID, str] = {}
    if txn_v_ids:
        v_rows = (
            await db.execute(
                select(Voucher.id, Voucher.period, Voucher.status).where(Voucher.id.in_(txn_v_ids))
            )
        ).all()
        for vid, v_period, v_status in v_rows:
            if v_status == VoucherStatus.POSTED.value:
                posted_v_periods[vid] = v_period

    bank_in_not_book: list[ReconciliationUnmatchedItem] = []
    bank_out_not_book: list[ReconciliationUnmatchedItem] = []
    reconciled_voucher_ids: set[uuid.UUID] = set()

    for t in txns_upto:
        v_period = posted_v_periods.get(t.voucher_id) if t.voucher_id else None
        is_booked_in_period = v_period is not None and v_period <= period
        if is_booked_in_period and t.voucher_id is not None:
            reconciled_voucher_ids.add(t.voucher_id)
            continue
        item = ReconciliationUnmatchedItem(
            item_id=str(t.id),
            txn_date=t.txn_date,
            counterparty_or_summary=t.counterparty_name or t.summary or "银行流水",
            reference_no=t.bank_serial_no or t.status,
            amount=_fmt(t.amount),
            status=t.status,
        )
        if t.direction == BankTxnDirection.IN.value:
            bank_in_not_book.append(item)
        else:
            bank_out_not_book.append(item)

    # 3. 企已收银未收 / 企已付银未付（已过账非期初凭证分录，未匹配截至期末本账户流水）
    book_lines = (
        await db.execute(
            select(VoucherLine, Voucher)
            .join(Voucher, VoucherLine.voucher_id == Voucher.id)
            .where(
                Voucher.book_id == book.id,
                Voucher.status == VoucherStatus.POSTED.value,
                Voucher.source_type != VoucherSourceType.OPENING.value,
                Voucher.period <= period,
                VoucherLine.account_id == ba.account_id,
            )
            .order_by(Voucher.voucher_date.asc(), Voucher.voucher_no.asc())
        )
    ).all()

    book_in_not_bank: list[ReconciliationUnmatchedItem] = []
    book_out_not_bank: list[ReconciliationUnmatchedItem] = []
    for ln, v in book_lines:
        if v.id in reconciled_voucher_ids:
            continue
        if ln.debit_amount > ZERO_MONEY:
            book_in_not_bank.append(
                ReconciliationUnmatchedItem(
                    item_id=str(ln.id),
                    txn_date=v.voucher_date,
                    counterparty_or_summary=ln.summary or v.summary,
                    reference_no=format_voucher_no(v.voucher_word, v.voucher_no),
                    amount=_fmt(ln.debit_amount),
                    status="POSTED",
                )
            )
        elif ln.credit_amount > ZERO_MONEY:
            book_out_not_bank.append(
                ReconciliationUnmatchedItem(
                    item_id=str(ln.id),
                    txn_date=v.voucher_date,
                    counterparty_or_summary=ln.summary or v.summary,
                    reference_no=format_voucher_no(v.voucher_word, v.voucher_no),
                    amount=_fmt(ln.credit_amount),
                    status="POSTED",
                )
            )

    bank_in_sum = sum((Decimal(i.amount) for i in bank_in_not_book), ZERO_MONEY)
    bank_out_sum = sum((Decimal(i.amount) for i in bank_out_not_book), ZERO_MONEY)
    book_in_sum = sum((Decimal(i.amount) for i in book_in_not_bank), ZERO_MONEY)
    book_out_sum = sum((Decimal(i.amount) for i in book_out_not_bank), ZERO_MONEY)

    adjusted_book = to_money(book_ending + bank_in_sum - bank_out_sum)
    adjusted_bank = to_money(bank_ending + book_in_sum - book_out_sum)
    diff = to_money(adjusted_book - adjusted_bank)
    opening_diff = to_money(book_opening - ba.opening_bank_balance)

    return BankReconciliationResponse(
        bank_account_id=ba.id,
        bank_name=ba.bank_name,
        account_name=ba.account_name,
        account_no=ba.account_no,
        ledger_account_code=ledger_acct.code,
        ledger_account_name=ledger_acct.name,
        period=period,
        book_ending_balance=_fmt(book_ending),
        bank_ending_balance=_fmt(bank_ending),
        bank_in_not_book_items=bank_in_not_book,
        bank_out_not_book_items=bank_out_not_book,
        book_in_not_bank_items=book_in_not_bank,
        book_out_not_bank_items=book_out_not_bank,
        bank_in_not_book_total=_fmt(bank_in_sum),
        bank_out_not_book_total=_fmt(bank_out_sum),
        book_in_not_bank_total=_fmt(book_in_sum),
        book_out_not_bank_total=_fmt(book_out_sum),
        adjusted_book_balance=_fmt(adjusted_book),
        adjusted_bank_balance=_fmt(adjusted_bank),
        diff=_fmt(diff),
        opening_diff=_fmt(opening_diff),
        is_balanced=(diff == ZERO_MONEY),
    )
