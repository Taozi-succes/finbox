"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { BookOpen, Building2, FileSpreadsheet, Search, Users } from "lucide-react";
import { apiRequest, type AccountItem, type AuxItem } from "@/lib/api";
import { useAuth } from "@/lib/auth";

interface UniversalSearchProps {
  open: boolean;
  onClose: () => void;
}

const NAV_ENTRIES = [
  { label: "经营总览", path: "/", hint: "工作台与环境监控" },
  { label: "会计科目表", path: "/accounts", hint: "双准则多级科目管理" },
  { label: "五维辅助核算", path: "/aux-items", hint: "客户/供应商/部门/项目/员工" },
  { label: "期初余额与试算平衡", path: "/opening-balances", hint: "建账期初与恒等式校验" },
  { label: "凭证工作台", path: "/vouchers", hint: "列表筛选、批量审过、红字冲销与套打" },
  { label: "录入记账凭证", path: "/vouchers/new", hint: "键盘流拼音搜索与自动找平" },
  { label: "期末结转与锁账", path: "/closing", hint: "结账体检、反结账与税期锁账" },
  { label: "账簿查询（六大账簿）", path: "/ledgers", hint: "科目余额/明细/总账/序时/多栏/辅助" },
  { label: "财务报表（三大报表）", path: "/reports", hint: "资产负债表/利润表/现金流量表与穿透" },
  { label: "数电票中心", path: "/invoices", hint: "XML/PDF/OFD 批量解析、防重核验与生凭证" },
  { label: "银行流水与余额调节表", path: "/banking", hint: "5步状态机、规则归类、互转排除与调节表" },
  { label: "固定资产与折旧", path: "/assets", hint: "卡片台账、月度折旧计提与处置清理" },
  { label: "薪酬社保与个税中心", path: "/payroll", hint: "累计预扣七级算税、扣缴端导出与工资凭证" },
  { label: "全税种核算与申报中心", path: "/tax", hint: "增值税/企税/印花税算税、风控体检与电子税局导出" },
  { label: "新建企业账套（3 步向导）", path: "/setup", hint: "自动初始化科目与税规" },
  { label: "租户设置与成员权限", path: "/settings", hint: "账套、RBAC、配额与审计日志" },
];

export function UniversalSearch({ open, onClose }: UniversalSearchProps) {
  const router = useRouter();
  const { books, activeBook, setActiveBook } = useAuth();
  const [query, setQuery] = useState("");
  const [accounts, setAccounts] = useState<AccountItem[]>([]);
  const [auxItems, setAuxItems] = useState<AuxItem[]>([]);

  useEffect(() => {
    if (!open) {
      setQuery("");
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

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  const kw = query.trim().toLowerCase();

  const matchedNav = useMemo(
    () =>
      NAV_ENTRIES.filter(
        (n) => !kw || n.label.toLowerCase().includes(kw) || n.hint.toLowerCase().includes(kw),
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

  if (!open) return null;

  const go = (path: string) => {
    onClose();
    router.push(path);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center pt-[12vh]">
      <div
        className="fixed inset-0 bg-slate-900/40 backdrop-blur-[1px]"
        onClick={onClose}
        aria-hidden="true"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="万能搜索"
        className="relative z-10 w-full max-w-2xl overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xl"
      >
        <div className="flex items-center gap-3 border-b border-slate-200 px-4 py-3">
          <Search className="h-4 w-4 shrink-0 text-slate-400" />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="搜索功能页面、企业账套、会计科目编码/名称或辅助核算…"
            className="w-full bg-transparent text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none"
          />
          <kbd className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">
            ESC
          </kbd>
        </div>

        <div className="max-h-[60vh] overflow-y-auto p-2">
          {matchedNav.length > 0 && (
            <div className="mb-2">
              <div className="px-3 py-1.5 text-[11px] font-medium text-slate-400">功能导航</div>
              {matchedNav.map((item) => (
                <button
                  key={item.path}
                  type="button"
                  onClick={() => go(item.path)}
                  className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm transition hover:bg-slate-100"
                >
                  <span className="flex items-center gap-2.5 text-slate-800">
                    <FileSpreadsheet className="h-4 w-4 text-teal-600" />
                    {item.label}
                  </span>
                  <span className="text-xs text-slate-400">{item.hint}</span>
                </button>
              ))}
            </div>
          )}

          {matchedBooks.length > 0 && (
            <div className="mb-2">
              <div className="px-3 py-1.5 text-[11px] font-medium text-slate-400">
                切换企业账套
              </div>
              {matchedBooks.map((b) => (
                <button
                  key={b.id}
                  type="button"
                  onClick={() => {
                    setActiveBook(b);
                    onClose();
                  }}
                  className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm transition hover:bg-slate-100"
                >
                  <span className="flex items-center gap-2.5 text-slate-800">
                    <Building2 className="h-4 w-4 text-emerald-600" />
                    {b.name}
                  </span>
                  <span className="text-xs text-slate-400">
                    {b.taxpayer_type === "SMALL_SCALE" ? "小规模" : "一般纳税人"} ·{" "}
                    {b.accounting_standard === "SMALL_ENTERPRISE" ? "小企业准则" : "企业准则"}
                  </span>
                </button>
              ))}
            </div>
          )}

          {matchedAccounts.length > 0 && (
            <div className="mb-2">
              <div className="px-3 py-1.5 text-[11px] font-medium text-slate-400">
                会计科目（{activeBook?.name}）
              </div>
              {matchedAccounts.map((a) => (
                <button
                  key={a.id}
                  type="button"
                  onClick={() => go(`/accounts?keyword=${encodeURIComponent(a.code)}`)}
                  className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm transition hover:bg-slate-100"
                >
                  <span className="flex items-center gap-2.5 text-slate-800">
                    <BookOpen className="h-4 w-4 text-sky-600" />
                    <span className="font-mono text-xs text-slate-600">{a.code}</span>
                    <span>{a.name}</span>
                  </span>
                  <span className="text-xs text-slate-400">
                    {a.normal_balance === "DEBIT" ? "借" : "贷"} ·{" "}
                    {a.is_leaf ? "末级" : "父级"}
                  </span>
                </button>
              ))}
            </div>
          )}

          {matchedAux.length > 0 && (
            <div>
              <div className="px-3 py-1.5 text-[11px] font-medium text-slate-400">辅助核算档案</div>
              {matchedAux.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => go(`/aux-items?type=${item.aux_type}`)}
                  className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm transition hover:bg-slate-100"
                >
                  <span className="flex items-center gap-2.5 text-slate-800">
                    <Users className="h-4 w-4 text-amber-600" />
                    <span className="font-mono text-xs text-slate-600">{item.code}</span>
                    <span>{item.name}</span>
                  </span>
                  <span className="text-xs text-slate-400">{item.aux_type}</span>
                </button>
              ))}
            </div>
          )}

          {matchedNav.length === 0 &&
            matchedBooks.length === 0 &&
            matchedAccounts.length === 0 &&
            matchedAux.length === 0 && (
              <div className="py-10 text-center text-xs text-slate-400">
                未找到匹配 “{query}” 的结果
              </div>
            )}
        </div>
      </div>
    </div>
  );
}
