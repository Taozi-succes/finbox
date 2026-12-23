"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { BookOpen, Building2, FileSpreadsheet, Search, Users } from "lucide-react";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { apiRequest, type AccountItem, type AuxItem } from "@/lib/api";
import { useAuth } from "@/lib/auth";

interface UniversalSearchProps {
  open: boolean;
  onClose: () => void;
}

const NAV_ENTRIES = [
  { label: "经营总览", path: "/", keywords: "驾驶舱 首页 kpi 趋势" },
  { label: "会计科目", path: "/accounts", keywords: "科目 编码 准则 科目表" },
  { label: "辅助核算", path: "/aux-items", keywords: "客户 供应商 部门 项目 员工 五维" },
  { label: "期初余额", path: "/opening-balances", keywords: "建账 期初 试算平衡" },
  { label: "凭证", path: "/vouchers", keywords: "凭证 工作台 审核 过账 冲销 套打" },
  { label: "录入记账凭证", path: "/vouchers/new", keywords: "新增 记账 找平 拼音" },
  { label: "期末结转", path: "/closing", keywords: "结账 反结账 锁账" },
  { label: "账簿", path: "/ledgers", keywords: "余额表 明细账 总账 序时账 多栏账 六大" },
  { label: "财务报表", path: "/reports", keywords: "资产负债表 利润表 现金流量表 三大 三表" },
  { label: "数电票", path: "/invoices", keywords: "发票 解析中心 xml pdf ofd" },
  { label: "业务合同", path: "/contracts", keywords: "合同 应收 应付 核销 印花税 对账单" },
  { label: "银行流水", path: "/banking", keywords: "网银 对账 调节表" },
  { label: "股东往来", path: "/owner", keywords: "股东 垫付 报销 借款 公私往来 2241 1221" },
  { label: "固定资产", path: "/assets", keywords: "折旧 卡片 处置" },
  { label: "薪酬个税", path: "/payroll", keywords: "工资 社保 累计预扣" },
  { label: "税务申报", path: "/tax", keywords: "增值税 企税 印花税 风控" },
  { label: "新建账套", path: "/setup", keywords: "建账 向导 企业" },
  { label: "设置", path: "/settings", keywords: "租户 账套 成员 套餐 审计 系统状态" },
];

type SearchAction = {
  key: string;
  run: () => void;
};

export function UniversalSearch({ open, onClose }: UniversalSearchProps) {
  const router = useRouter();
  const { books, activeBook, setActiveBook } = useAuth();
  const [query, setQuery] = useState("");
  const [accounts, setAccounts] = useState<AccountItem[]>([]);
  const [auxItems, setAuxItems] = useState<AuxItem[]>([]);
  const [activeIdx, setActiveIdx] = useState(0);

  useEffect(() => {
    if (!open) {
      setQuery("");
      setActiveIdx(0);
      return;
    }
    if (!activeBook) {
      setAccounts([]);
      setAuxItems([]);
      return;
    }
    let cancelled = false;
    Promise.all([
      apiRequest<AccountItem[]>(`/books/${activeBook.id}/accounts`),
      apiRequest<AuxItem[]>(`/books/${activeBook.id}/aux-items`),
    ])
      .then(([accts, aux]) => {
        if (!cancelled) {
          setAccounts(accts);
          setAuxItems(aux);
        }
      })
      .catch(() => {
        // 静默忽略临时网络错误
      });
    return () => {
      cancelled = true;
    };
  }, [open, activeBook]);

  const kw = query.trim().toLowerCase();

  const matchedNav = useMemo(
    () =>
      NAV_ENTRIES.filter(
        (n) => !kw || n.label.toLowerCase().includes(kw) || n.keywords.toLowerCase().includes(kw),
      ),
    [kw],
  );

  const matchedBooks = useMemo(
    () =>
      books.filter(
        (b) =>
          !kw ||
          b.name.toLowerCase().includes(kw) ||
          b.credit_code.toLowerCase().includes(kw),
      ),
    [books, kw],
  );

  const matchedAccounts = useMemo(
    () =>
      accounts
        .filter(
          (a) =>
            kw.length > 0 &&
            (a.code.toLowerCase().includes(kw) || a.name.toLowerCase().includes(kw)),
        )
        .slice(0, 8),
    [accounts, kw],
  );

  const matchedAux = useMemo(
    () =>
      auxItems
        .filter(
          (item) =>
            kw.length > 0 &&
            (item.code.toLowerCase().includes(kw) || item.name.toLowerCase().includes(kw)),
        )
        .slice(0, 6),
    [auxItems, kw],
  );

  const go = (path: string) => {
    onClose();
    router.push(path);
  };

  const actions = useMemo<SearchAction[]>(() => {
    const list: SearchAction[] = [];
    for (const item of matchedNav) {
      list.push({ key: `nav-${item.path}`, run: () => go(item.path) });
    }
    for (const b of matchedBooks) {
      list.push({
        key: `book-${b.id}`,
        run: () => {
          setActiveBook(b);
          onClose();
        },
      });
    }
    for (const a of matchedAccounts) {
      list.push({
        key: `acct-${a.id}`,
        run: () => go(`/accounts?keyword=${encodeURIComponent(a.code)}`),
      });
    }
    for (const item of matchedAux) {
      list.push({
        key: `aux-${item.id}`,
        run: () => go(`/aux-items?type=${item.aux_type}`),
      });
    }
    return list;
  }, [matchedNav, matchedBooks, matchedAccounts, matchedAux, setActiveBook, onClose]);

  useEffect(() => {
    setActiveIdx(0);
  }, [kw, open]);

  let cursor = -1;
  const navBase = 0;
  const bookBase = navBase + matchedNav.length;
  const acctBase = bookBase + matchedBooks.length;
  const auxBase = acctBase + matchedAccounts.length;

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
    >
      <DialogContent
        aria-label="万能搜索"
        className="w-[92vw] max-w-xl p-0"
      >
        <DialogTitle className="sr-only">万能搜索</DialogTitle>
        <div className="flex items-center gap-3 border-b border-[#eceef4] px-4 py-3">
          <Search className="h-4 w-4 shrink-0 text-[#8a92a6]" />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (actions.length === 0) return;
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setActiveIdx((prev) => (prev + 1) % actions.length);
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setActiveIdx((prev) => (prev - 1 + actions.length) % actions.length);
              } else if (e.key === "Enter") {
                e.preventDefault();
                actions[activeIdx]?.run();
              }
            }}
            placeholder="搜索功能、账套、科目编码/名称或辅助核算…"
            className="w-full bg-transparent text-sm text-[#1e2433] placeholder:text-[#a0a7b8] focus:outline-none"
          />
          <kbd className="rounded border border-[#dfe4ee] bg-[#f8f9fc] px-1.5 py-0.5 text-[10px] font-medium text-[#8a92a6]">
            ESC
          </kbd>
        </div>

        <div className="max-h-[58vh] overflow-y-auto p-2">
          {matchedNav.length > 0 && (
            <div className="mb-1.5">
              <div className="px-3 py-1 text-[10px] font-medium tracking-wider text-[#9aa1b3]">
                功能导航
              </div>
              {matchedNav.map((item, i) => {
                cursor = navBase + i;
                const active = cursor === activeIdx;
                return (
                  <button
                    key={item.path}
                    type="button"
                    onMouseEnter={() => setActiveIdx(navBase + i)}
                    onClick={() => go(item.path)}
                    className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-xs transition ${
                      active ? "bg-[#f2f4fa] text-[#1e2433]" : "text-[#2f364d] hover:bg-[#f6f7fb]"
                    }`}
                  >
                    <FileSpreadsheet className="h-3.5 w-3.5 shrink-0 text-[#454a78]" />
                    <span className="font-medium">{item.label}</span>
                  </button>
                );
              })}
            </div>
          )}

          {matchedBooks.length > 0 && (
            <div className="mb-1.5">
              <div className="px-3 py-1 text-[10px] font-medium tracking-wider text-[#9aa1b3]">
                企业账套
              </div>
              {matchedBooks.map((b, i) => {
                const idx = bookBase + i;
                const active = idx === activeIdx;
                return (
                  <button
                    key={b.id}
                    type="button"
                    onMouseEnter={() => setActiveIdx(idx)}
                    onClick={() => {
                      setActiveBook(b);
                      onClose();
                    }}
                    className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs transition ${
                      active ? "bg-[#f2f4fa] text-[#1e2433]" : "text-[#2f364d] hover:bg-[#f6f7fb]"
                    }`}
                  >
                    <span className="flex min-w-0 items-center gap-2.5">
                      <Building2 className="h-3.5 w-3.5 shrink-0 text-[#168a5a]" />
                      <span className="truncate font-medium">{b.name}</span>
                    </span>
                    <span className="shrink-0 text-[11px] text-[#8a92a6]">
                      {b.taxpayer_type === "SMALL_SCALE" ? "小规模" : "一般纳税人"} ·{" "}
                      {b.accounting_standard === "SMALL_ENTERPRISE" ? "小企业准则" : "企业准则"}
                    </span>
                  </button>
                );
              })}
            </div>
          )}

          {matchedAccounts.length > 0 && (
            <div className="mb-1.5">
              <div className="px-3 py-1 text-[10px] font-medium tracking-wider text-[#9aa1b3]">
                会计科目
              </div>
              {matchedAccounts.map((a, i) => {
                const idx = acctBase + i;
                const active = idx === activeIdx;
                return (
                  <button
                    key={a.id}
                    type="button"
                    onMouseEnter={() => setActiveIdx(idx)}
                    onClick={() => go(`/accounts?keyword=${encodeURIComponent(a.code)}`)}
                    className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs transition ${
                      active ? "bg-[#f2f4fa] text-[#1e2433]" : "text-[#2f364d] hover:bg-[#f6f7fb]"
                    }`}
                  >
                    <span className="flex min-w-0 items-center gap-2.5">
                      <BookOpen className="h-3.5 w-3.5 shrink-0 text-[#454a78]" />
                      <span className="num font-mono text-[11px] text-[#8a92a6]">{a.code}</span>
                      <span className="truncate font-medium">{a.name}</span>
                    </span>
                    <span className="shrink-0 text-[11px] text-[#8a92a6]">
                      {a.normal_balance === "DEBIT" ? "借" : "贷"} · {a.is_leaf ? "末级" : "父级"}
                    </span>
                  </button>
                );
              })}
            </div>
          )}

          {matchedAux.length > 0 && (
            <div>
              <div className="px-3 py-1 text-[10px] font-medium tracking-wider text-[#9aa1b3]">
                辅助核算档案
              </div>
              {matchedAux.map((item, i) => {
                const idx = auxBase + i;
                const active = idx === activeIdx;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onMouseEnter={() => setActiveIdx(idx)}
                    onClick={() => go(`/aux-items?type=${item.aux_type}`)}
                    className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs transition ${
                      active ? "bg-[#f2f4fa] text-[#1e2433]" : "text-[#2f364d] hover:bg-[#f6f7fb]"
                    }`}
                  >
                    <span className="flex min-w-0 items-center gap-2.5">
                      <Users className="h-3.5 w-3.5 shrink-0 text-amber-600" />
                      <span className="num font-mono text-[11px] text-[#8a92a6]">{item.code}</span>
                      <span className="truncate font-medium">{item.name}</span>
                    </span>
                    <span className="shrink-0 text-[11px] text-[#8a92a6]">{item.aux_type}</span>
                  </button>
                );
              })}
            </div>
          )}

          {actions.length === 0 && (
            <div className="py-10 text-center text-xs text-[#8a92a6]">暂无匹配结果</div>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
