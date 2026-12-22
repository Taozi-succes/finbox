"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  BarChart3,
  BookOpen,
  Building2,
  Calculator,
  CalendarClock,
  ChevronDown,
  FileSpreadsheet,
  FileText,
  Keyboard,
  Landmark,
  Layers,
  LayoutDashboard,
  ListTree,
  Lock,
  LogOut,
  Plus,
  Scale,
  Search,
  Settings,
  ShieldCheck,
  Star,
  Tags,
  Users,
} from "lucide-react";
import { useAuth } from "@/lib/auth";
import { ShortcutHelpModal } from "@/components/ShortcutHelpModal";
import { UniversalSearch } from "@/components/UniversalSearch";

interface NavItem {
  href?: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  phase?: string;
}

const NAV_ITEMS: NavItem[] = [
  { href: "/", label: "经营总览", icon: LayoutDashboard },
  { href: "/accounts", label: "会计科目", icon: ListTree },
  { href: "/aux-items", label: "辅助核算", icon: Tags },
  { href: "/opening-balances", label: "期初余额", icon: Scale },
  { href: "/vouchers", label: "凭证工作台", icon: FileText },
  { href: "/closing", label: "期末结转", icon: Lock },
  { href: "/ledgers", label: "账簿查询", icon: BookOpen },
  { href: "/reports", label: "财务报表", icon: BarChart3 },
  { href: "/invoices", label: "数电票中心", icon: FileSpreadsheet },
  { href: "/banking", label: "银行流水", icon: Landmark },
  { href: "/assets", label: "固定资产", icon: Layers },
  { href: "/payroll", label: "薪酬个税", icon: Users },
  { href: "/tax", label: "税务申报", icon: Calculator },
  { href: "/settings", label: "租户与设置", icon: Settings },
];

const FAVORITE_LABELS: Record<string, string> = {
  "/": "总览",
  "/accounts": "会计科目",
  "/aux-items": "辅助核算",
  "/opening-balances": "期初余额",
  "/vouchers": "凭证工作台",
  "/vouchers/new": "录入凭证",
  "/closing": "期末结转",
  "/ledgers": "账簿查询",
  "/reports": "财务报表",
  "/invoices": "数电票中心",
  "/banking": "银行流水",
  "/assets": "固定资产",
  "/payroll": "薪酬个税",
  "/tax": "税务申报",
  "/settings": "租户设置",
  "/setup": "新建账套",
};

const ROLE_LABELS: Record<string, string> = {
  OWNER: "拥有者",
  ADMIN: "管理员",
  CHIEF_ACCOUNTANT: "主管会计",
  ACCOUNTANT: "会计",
  CASHIER: "出纳",
  VIEWER: "只读",
};

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const {
    initialized,
    user,
    tenant,
    role,
    books,
    activeBook,
    favorites,
    setActiveBook,
    toggleFavorite,
    logout,
  } = useAuth();

  const [bookMenuOpen, setBookMenuOpen] = useState(false);
  const [quickNewOpen, setQuickNewOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [shortcutOpen, setShortcutOpen] = useState(false);
  const [bookFilter, setBookFilter] = useState("");
  const bookRef = useRef<HTMLDivElement>(null);
  const quickRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (initialized && !user) {
      router.replace("/login");
    }
  }, [initialized, user, router]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen((prev) => !prev);
        return;
      }
      const tag = (e.target as HTMLElement | null)?.tagName;
      const isTyping = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
      if (!isTyping && e.key === "?") {
        e.preventDefault();
        setShortcutOpen((prev) => !prev);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    const onClickOutside = (e: MouseEvent) => {
      if (bookRef.current && !bookRef.current.contains(e.target as Node)) {
        setBookMenuOpen(false);
      }
      if (quickRef.current && !quickRef.current.contains(e.target as Node)) {
        setQuickNewOpen(false);
      }
    };
    document.addEventListener("mousedown", onClickOutside);
    return () => document.removeEventListener("mousedown", onClickOutside);
  }, []);

  if (!initialized || !user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#f4f6f9] text-sm text-slate-500">
        正在校验登录会话…
      </div>
    );
  }

  const filteredBooks = books.filter(
    (b) =>
      !bookFilter.trim() ||
      b.name.toLowerCase().includes(bookFilter.trim().toLowerCase()) ||
      b.credit_code.toLowerCase().includes(bookFilter.trim().toLowerCase()),
  );
  const canFavorite = pathname in FAVORITE_LABELS;
  const isFav = favorites.includes(pathname);
  const canCreateBook = role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT";
  const canEditAccount = canCreateBook || role === "ACCOUNTANT";
  const canEditAux = Boolean(role && role !== "VIEWER");

  return (
    <div className="flex min-h-screen bg-[#f4f6f9] text-slate-900">
      {/* 左侧导航栏 */}
      <aside className="flex w-60 shrink-0 flex-col bg-[#0f172a] text-slate-200">
        <Link href="/" className="flex h-16 items-center gap-3 border-b border-slate-800 px-5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-500 font-bold text-slate-950 shadow-sm">
            FB
          </div>
          <div className="min-w-0">
            <div className="text-base font-semibold tracking-tight text-white">FinBox</div>
            <div className="truncate text-[11px] text-slate-400">{tenant?.name ?? "企业财税"}</div>
          </div>
        </Link>

        <nav className="flex-1 space-y-0.5 overflow-y-auto px-3 py-3">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = item.href ? pathname === item.href : false;
            if (item.href) {
              return (
                <Link
                  key={item.label}
                  href={item.href}
                  className={
                    active
                      ? "flex items-center justify-between rounded-lg bg-emerald-500/15 px-3 py-2 text-sm font-medium text-emerald-300 ring-1 ring-emerald-500/25"
                      : "flex items-center justify-between rounded-lg px-3 py-2 text-sm text-slate-300 transition hover:bg-slate-800/80 hover:text-white"
                  }
                >
                  <span className="flex items-center gap-2.5">
                    <Icon className="h-4 w-4 shrink-0" />
                    <span>{item.label}</span>
                  </span>
                </Link>
              );
            }
            return (
              <div
                key={item.label}
                className="flex cursor-default items-center justify-between rounded-lg px-3 py-2 text-sm text-slate-500"
                title={`计划于 ${item.phase} 开放`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4 shrink-0" />
                  <span>{item.label}</span>
                </span>
                <span className="rounded bg-slate-800/80 px-1.5 py-0.5 text-[10px] font-medium text-slate-400">
                  {item.phase}
                </span>
              </div>
            );
          })}
        </nav>

        <div className="border-t border-slate-800 px-4 py-3 text-[11px] text-slate-400">
          <div className="flex items-center gap-1.5 text-slate-300">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
            <span>全局隔离 · 幂等保护</span>
          </div>
          <div className="mt-1 flex items-center justify-between text-slate-500">
            <span>套餐：{tenant?.plan ?? "STARTER"}</span>
            <button
              type="button"
              onClick={() => setShortcutOpen(true)}
              className="inline-flex items-center gap-1 text-slate-400 hover:text-slate-200"
              title="快捷键速查 (?)"
            >
              <Keyboard className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </aside>

      {/* 右侧主区域 */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* 顶栏 */}
        <header className="flex h-16 shrink-0 items-center justify-between gap-4 border-b border-slate-200 bg-white px-6">
          <div className="flex min-w-0 items-center gap-3">
            {/* 多账套切换器 */}
            <div ref={bookRef} className="relative">
              <button
                type="button"
                onClick={() => setBookMenuOpen((prev) => !prev)}
                className="flex max-w-xs items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-left text-sm transition hover:border-teal-400 hover:bg-white"
              >
                <Building2 className="h-4 w-4 shrink-0 text-teal-600" />
                <span className="truncate font-medium text-slate-800">
                  {activeBook ? activeBook.name : "尚未创建账套"}
                </span>
                {activeBook && (
                  <span className="hidden shrink-0 rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700 ring-1 ring-emerald-600/20 sm:inline">
                    {activeBook.taxpayer_type === "SMALL_SCALE" ? "小规模" : "一般"}
                  </span>
                )}
                <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />
              </button>

              {bookMenuOpen && (
                <div className="absolute left-0 top-full z-40 mt-2 w-80 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl">
                  <div className="border-b border-slate-100 p-2">
                    <input
                      value={bookFilter}
                      onChange={(e) => setBookFilter(e.target.value)}
                      placeholder="搜索账套名称或信用代码…"
                      className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs focus:border-teal-500 focus:bg-white focus:outline-none"
                    />
                  </div>
                  <div className="max-h-60 overflow-y-auto p-1.5">
                    {filteredBooks.length === 0 ? (
                      <div className="px-3 py-4 text-center text-xs text-slate-400">
                        暂无匹配账套
                      </div>
                    ) : (
                      filteredBooks.map((b) => {
                        const selected = activeBook?.id === b.id;
                        return (
                          <button
                            key={b.id}
                            type="button"
                            onClick={() => {
                              setActiveBook(b);
                              setBookMenuOpen(false);
                            }}
                            className={`flex w-full flex-col rounded-lg px-3 py-2 text-left transition ${
                              selected ? "bg-emerald-50" : "hover:bg-slate-50"
                            }`}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="truncate text-xs font-semibold text-slate-900">
                                {b.name}
                              </span>
                              <span className="shrink-0 text-[10px] text-teal-700">
                                {b.opening_balanced ? "已平衡" : "待录入期初"}
                              </span>
                            </div>
                            <div className="mt-1 flex items-center gap-1.5 text-[10px] text-slate-500">
                              <span>
                                {b.taxpayer_type === "SMALL_SCALE" ? "小规模纳税人" : "一般纳税人"}
                              </span>
                              <span>·</span>
                              <span>
                                {b.accounting_standard === "SMALL_ENTERPRISE"
                                  ? "小企业准则"
                                  : "企业准则"}
                              </span>
                              <span>·</span>
                              <span className="num">{b.current_period}</span>
                            </div>
                          </button>
                        );
                      })
                    )}
                  </div>
                  <div className="border-t border-slate-100 bg-slate-50 p-1.5">
                    <Link
                      href="/setup"
                      onClick={() => setBookMenuOpen(false)}
                      className="flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium text-teal-700 transition hover:bg-teal-50"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      新建企业账套（3 步向导）
                    </Link>
                  </div>
                </div>
              )}
            </div>

            {activeBook && (
              <div className="hidden items-center gap-1.5 text-xs text-slate-500 lg:flex">
                <CalendarClock className="h-4 w-4 text-slate-400" />
                <span className="num">期间 {activeBook.current_period}</span>
              </div>
            )}

            {/* 万能搜索触发按钮 */}
            <button
              type="button"
              onClick={() => setSearchOpen(true)}
              className="hidden items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-500 transition hover:border-slate-300 hover:bg-white md:flex"
            >
              <Search className="h-3.5 w-3.5" />
              <span>万能搜索…</span>
              <kbd className="rounded border border-slate-200 bg-white px-1 py-0.5 font-mono text-[10px] text-slate-400">
                Ctrl K
              </kbd>
            </button>
          </div>

          <div className="flex shrink-0 items-center gap-2.5">
            {canFavorite && (
              <button
                type="button"
                onClick={() => toggleFavorite(pathname)}
                title={isFav ? "取消收藏当前页" : "收藏到常用栏"}
                className={`rounded-lg border p-1.5 transition ${
                  isFav
                    ? "border-amber-200 bg-amber-50 text-amber-600"
                    : "border-slate-200 bg-white text-slate-400 hover:text-slate-700"
                }`}
              >
                <Star className={`h-4 w-4 ${isFav ? "fill-amber-400" : ""}`} />
              </button>
            )}

            {/* + 快捷新建 */}
            {(canCreateBook || canEditAccount || canEditAux) && (
              <div ref={quickRef} className="relative">
                <button
                  type="button"
                  onClick={() => setQuickNewOpen((prev) => !prev)}
                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white shadow-xs transition hover:bg-emerald-700"
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span>快捷新建</span>
                </button>
                {quickNewOpen && (
                  <div className="absolute right-0 top-full z-40 mt-2 w-48 rounded-xl border border-slate-200 bg-white p-1.5 shadow-xl">
                    {canEditAux && (
                      <Link
                        href="/vouchers/new"
                        onClick={() => setQuickNewOpen(false)}
                        className="block rounded-lg px-3 py-2 text-xs font-medium text-emerald-700 hover:bg-emerald-50"
                      >
                        录入记账凭证
                      </Link>
                    )}
                    {canEditAux && (
                      <Link
                        href="/invoices"
                        onClick={() => setQuickNewOpen(false)}
                        className="block rounded-lg px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        上传解析数电票
                      </Link>
                    )}
                    {canEditAux && (
                      <Link
                        href="/banking"
                        onClick={() => setQuickNewOpen(false)}
                        className="block rounded-lg px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        导入银行流水对账
                      </Link>
                    )}
                    {canEditAux && (
                      <Link
                        href="/assets"
                        onClick={() => setQuickNewOpen(false)}
                        className="block rounded-lg px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        登记固定资产与折旧
                      </Link>
                    )}
                    {canEditAux && (
                      <Link
                        href="/payroll"
                        onClick={() => setQuickNewOpen(false)}
                        className="block rounded-lg px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        生成月度工资与个税
                      </Link>
                    )}
                    {canEditAux && (
                      <Link
                        href="/tax"
                        onClick={() => setQuickNewOpen(false)}
                        className="block rounded-lg px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        税务算税与申报
                      </Link>
                    )}
                    {canCreateBook && (
                      <Link
                        href="/closing"
                        onClick={() => setQuickNewOpen(false)}
                        className="block rounded-lg px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        期末结转与锁账
                      </Link>
                    )}
                    {canCreateBook && (
                      <Link
                        href="/setup"
                        onClick={() => setQuickNewOpen(false)}
                        className="block rounded-lg px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        新建企业账套
                      </Link>
                    )}
                    {canEditAccount && (
                      <Link
                        href="/accounts?action=new"
                        onClick={() => setQuickNewOpen(false)}
                        className="block rounded-lg px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        新增会计子科目
                      </Link>
                    )}
                    {canEditAux && (
                      <Link
                        href="/aux-items?action=new"
                        onClick={() => setQuickNewOpen(false)}
                        className="block rounded-lg px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        新增辅助核算档案
                      </Link>
                    )}
                    {canEditAccount && (
                      <Link
                        href="/opening-balances"
                        onClick={() => setQuickNewOpen(false)}
                        className="block rounded-lg px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        录入期初余额
                      </Link>
                    )}
                  </div>
                )}
              </div>
            )}

            <div className="hidden items-center gap-2 border-l border-slate-200 pl-3 sm:flex">
              <div className="text-right leading-tight">
                <div className="text-xs font-medium text-slate-800">{user.full_name}</div>
                <div className="text-[10px] text-slate-500">
                  {role ? ROLE_LABELS[role] ?? role : ""}
                </div>
              </div>
              <button
                type="button"
                onClick={() => {
                  void logout().then(() => router.replace("/login"));
                }}
                className="rounded-lg border border-slate-200 p-1.5 text-slate-500 transition hover:bg-rose-50 hover:text-rose-600"
                title="退出登录"
              >
                <LogOut className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </header>

        {/* 常用页面收藏条 */}
        {favorites.length > 0 && (
          <div className="flex h-9 shrink-0 items-center gap-2 border-b border-slate-200/80 bg-white/70 px-6 text-xs">
            <span className="text-[11px] text-slate-400">常用：</span>
            {favorites
              .filter((p) => p in FAVORITE_LABELS)
              .map((favPath) => (
                <Link
                  key={favPath}
                  href={favPath}
                  className={`rounded-md px-2 py-0.5 transition ${
                    pathname === favPath
                      ? "bg-teal-50 font-medium text-teal-700 ring-1 ring-teal-600/20"
                      : "text-slate-600 hover:bg-slate-100"
                  }`}
                >
                  {FAVORITE_LABELS[favPath]}
                </Link>
              ))}
          </div>
        )}

        <main className="mx-auto w-full max-w-7xl flex-1 p-6">{children}</main>
      </div>

      <UniversalSearch open={searchOpen} onClose={() => setSearchOpen(false)} />
      <ShortcutHelpModal open={shortcutOpen} onClose={() => setShortcutOpen(false)} />
    </div>
  );
}
