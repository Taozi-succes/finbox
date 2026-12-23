"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import {
  Activity,
  BarChart3,
  BookOpen,
  Building2,
  Calculator,
  CalendarClock,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronsUpDown,
  FileCheck2,
  FileSpreadsheet,
  FileText,
  Keyboard,
  Landmark,
  Layers,
  LayoutDashboard,
  ListTree,
  Lock,
  LogOut,
  Menu,
  Plus,
  Scale,
  Search,
  Settings,
  ShieldCheck,
  Star,
  Tags,
  UserCog,
  Users,
  Wallet,
  X,
} from "lucide-react";
import { useAuth } from "@/lib/auth";
import { ShortcutHelpModal } from "@/components/ShortcutHelpModal";
import { UniversalSearch } from "@/components/UniversalSearch";
import { useToast } from "@/components/ToastProvider";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";

interface NavItem {
  href: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}

interface NavGroup {
  title?: string;
  items: NavItem[];
}

const NAV_GROUPS: NavGroup[] = [
  {
    items: [{ href: "/", label: "经营总览", icon: LayoutDashboard }],
  },
  {
    title: "票据与资金",
    items: [
      { href: "/invoices", label: "数电票", icon: FileSpreadsheet },
      { href: "/contracts", label: "业务合同", icon: FileCheck2 },
      { href: "/banking", label: "银行流水", icon: Landmark },
      { href: "/owner", label: "股东往来", icon: Wallet },
    ],
  },
  {
    title: "账务与报表",
    items: [
      { href: "/vouchers", label: "凭证", icon: FileText },
      { href: "/closing", label: "期末结转", icon: Lock },
      { href: "/ledgers", label: "账簿", icon: BookOpen },
      { href: "/reports", label: "财务报表", icon: BarChart3 },
    ],
  },
  {
    title: "资产薪酬税务",
    items: [
      { href: "/assets", label: "固定资产", icon: Layers },
      { href: "/payroll", label: "薪酬个税", icon: Users },
      { href: "/tax", label: "税务申报", icon: Calculator },
    ],
  },
  {
    title: "基础与系统",
    items: [
      { href: "/accounts", label: "会计科目", icon: ListTree },
      { href: "/aux-items", label: "辅助核算", icon: Tags },
      { href: "/opening-balances", label: "期初余额", icon: Scale },
      { href: "/settings", label: "设置", icon: Settings },
    ],
  },
];

const PLAN_LABELS: Record<string, string> = {
  STARTER: "基础版",
  PRO: "专业版",
  ENTERPRISE: "企业版",
  ON_PREMISE: "私有版",
};

const FAVORITE_LABELS: Record<string, string> = {
  "/": "经营总览",
  "/accounts": "会计科目",
  "/aux-items": "辅助核算",
  "/opening-balances": "期初余额",
  "/vouchers": "凭证",
  "/vouchers/new": "录入凭证",
  "/closing": "期末结转",
  "/ledgers": "账簿",
  "/reports": "财务报表",
  "/invoices": "数电票",
  "/contracts": "业务合同",
  "/banking": "银行流水",
  "/owner": "股东往来",
  "/assets": "固定资产",
  "/payroll": "薪酬个税",
  "/tax": "税务申报",
  "/settings": "设置",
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

const SIDEBAR_KEY = "finbox.sidebar_collapsed";
const NAV_GROUPS_KEY = "finbox.nav_collapsed_groups";

function getInitials(name: string): string {
  const trimmed = name.trim();
  if (!trimmed) return "FB";
  return trimmed.slice(0, 2).toUpperCase();
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const toast = useToast();
  const {
    initialized,
    user,
    tenant,
    role,
    memberships,
    books,
    activeBook,
    favorites,
    setActiveBook,
    toggleFavorite,
    switchTenant,
    logout,
  } = useAuth();

  const [collapsed, setCollapsed] = useState(false);
  const [collapsedGroups, setCollapsedGroups] = useState<string[]>([]);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [bookMenuOpen, setBookMenuOpen] = useState(false);
  const [mobileBookMenuOpen, setMobileBookMenuOpen] = useState(false);
  const [switchingTenantId, setSwitchingTenantId] = useState<string | null>(null);
  const [searchOpen, setSearchOpen] = useState(false);
  const [shortcutOpen, setShortcutOpen] = useState(false);
  const [bookFilter, setBookFilter] = useState("");

  useEffect(() => {
    if (typeof window === "undefined") return;
    setCollapsed(window.localStorage.getItem(SIDEBAR_KEY) === "1");
    try {
      const saved = window.localStorage.getItem(NAV_GROUPS_KEY);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (Array.isArray(parsed)) {
          setCollapsedGroups(parsed.filter((item): item is string => typeof item === "string"));
        }
      }
    } catch {
      // ignore invalid storage
    }
  }, []);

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

  const toggleCollapse = () => {
    setCollapsed((prev) => {
      const next = !prev;
      if (typeof window !== "undefined") {
        window.localStorage.setItem(SIDEBAR_KEY, next ? "1" : "0");
      }
      return next;
    });
  };

  const toggleGroup = (title: string) => {
    setCollapsedGroups((prev) => {
      const next = prev.includes(title) ? prev.filter((g) => g !== title) : [...prev, title];
      if (typeof window !== "undefined") {
        window.localStorage.setItem(NAV_GROUPS_KEY, JSON.stringify(next));
      }
      return next;
    });
  };

  const handleSwitchTenant = async (tenantId: string, tenantName: string) => {
    if (tenant?.id === tenantId) return;
    setSwitchingTenantId(tenantId);
    try {
      await switchTenant(tenantId);
      toast.success(`已切换至工作区「${tenantName}」`);
      router.push("/");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "切换工作区失败");
    } finally {
      setSwitchingTenantId(null);
    }
  };

  if (!initialized || !user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-white text-sm text-[#8a92a6]">
        正在校验登录会话…
      </div>
    );
  }

  const kw = bookFilter.trim().toLowerCase();
  const filteredBooks = books
    .filter(
      (b) =>
        !kw || b.name.toLowerCase().includes(kw) || b.credit_code.toLowerCase().includes(kw),
    )
    .sort((a, b) => {
      if (a.status === b.status) return 0;
      return a.status === "ACTIVE" ? -1 : 1;
    });

  const canCreateBook = role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT";
  const canEditAccount = canCreateBook || role === "ACCOUNTANT";
  const canEditAux = Boolean(role && role !== "VIEWER");
  const canQuickNew = canCreateBook || canEditAccount || canEditAux;
  const visibleFavorites = favorites.filter((p) => p in FAVORITE_LABELS).slice(0, 6);

  const renderQuickNewMenuItems = () => (
    <>
      <DropdownMenuLabel>日常记账</DropdownMenuLabel>
      {canEditAux && (
        <DropdownMenuItem
          onSelect={() => router.push("/vouchers/new")}
          className="font-medium text-[#16794d]"
        >
          <FileText className="h-3.5 w-3.5 text-[#168a5a]" />
          录入记账凭证
        </DropdownMenuItem>
      )}
      {canEditAux && (
        <DropdownMenuItem onSelect={() => router.push("/invoices")}>
          <FileSpreadsheet className="h-3.5 w-3.5 text-[#8a92a6]" />
          上传解析数电票
        </DropdownMenuItem>
      )}
      {canEditAux && (
        <DropdownMenuItem onSelect={() => router.push("/banking")}>
          <Landmark className="h-3.5 w-3.5 text-[#8a92a6]" />
          导入银行流水对账
        </DropdownMenuItem>
      )}
      <DropdownMenuSeparator />
      <DropdownMenuLabel>专项与报税</DropdownMenuLabel>
      {canEditAux && (
        <DropdownMenuItem onSelect={() => router.push("/assets")}>
          <Layers className="h-3.5 w-3.5 text-[#8a92a6]" />
          登记固定资产与折旧
        </DropdownMenuItem>
      )}
      {canEditAux && (
        <DropdownMenuItem onSelect={() => router.push("/payroll")}>
          <Users className="h-3.5 w-3.5 text-[#8a92a6]" />
          生成月度工资与个税
        </DropdownMenuItem>
      )}
      {canEditAux && (
        <DropdownMenuItem onSelect={() => router.push("/tax")}>
          <Calculator className="h-3.5 w-3.5 text-[#8a92a6]" />
          税务算税与申报
        </DropdownMenuItem>
      )}
      {canCreateBook && (
        <DropdownMenuItem onSelect={() => router.push("/closing")}>
          <Lock className="h-3.5 w-3.5 text-[#8a92a6]" />
          期末结转与锁账
        </DropdownMenuItem>
      )}
      <DropdownMenuSeparator />
      <DropdownMenuLabel>基础档案</DropdownMenuLabel>
      {canCreateBook && (
        <DropdownMenuItem onSelect={() => router.push("/setup")}>
          <Building2 className="h-3.5 w-3.5 text-[#8a92a6]" />
          新建企业账套
        </DropdownMenuItem>
      )}
      {canEditAccount && (
        <DropdownMenuItem onSelect={() => router.push("/accounts?action=new")}>
          <ListTree className="h-3.5 w-3.5 text-[#8a92a6]" />
          新增会计子科目
        </DropdownMenuItem>
      )}
      {canEditAux && (
        <DropdownMenuItem onSelect={() => router.push("/aux-items?action=new")}>
          <Tags className="h-3.5 w-3.5 text-[#8a92a6]" />
          新增辅助核算档案
        </DropdownMenuItem>
      )}
      {canEditAccount && (
        <DropdownMenuItem onSelect={() => router.push("/opening-balances")}>
          <Scale className="h-3.5 w-3.5 text-[#8a92a6]" />
          录入期初余额
        </DropdownMenuItem>
      )}
    </>
  );

  const renderUserMenuContent = () => (
    <>
      <div className="border-b border-[#eceef4] bg-[#f8f9fc] px-3.5 py-3">
        <div className="truncate text-xs font-semibold text-[#1e2433]">{user.full_name}</div>
        <div className="truncate text-[11px] text-[#8a92a6]">{user.email}</div>
        <div className="mt-1.5 flex items-center gap-1.5">
          <span className="rounded-full bg-[#eef0f8] px-2 py-0.5 text-[10px] font-medium text-[#454a78]">
            {role ? ROLE_LABELS[role] ?? role : ""}
          </span>
          <span className="truncate text-[10px] text-[#8a92a6]">{tenant?.name}</span>
        </div>
      </div>

      {memberships.length > 1 && (
        <div className="border-b border-[#eceef4] p-1.5">
          <DropdownMenuLabel>切换工作区</DropdownMenuLabel>
          {memberships.map((m) => {
            const isCurrent = m.tenant_id === tenant?.id;
            return (
              <DropdownMenuItem
                key={m.tenant_id}
                disabled={switchingTenantId === m.tenant_id}
                onSelect={() => void handleSwitchTenant(m.tenant_id, m.tenant_name)}
                className="justify-between"
              >
                <span className="min-w-0 truncate">{m.tenant_name}</span>
                {isCurrent && <Check className="h-3.5 w-3.5 shrink-0 text-[#168a5a]" />}
              </DropdownMenuItem>
            );
          })}
        </div>
      )}

      <div className="p-1.5">
        <DropdownMenuItem onSelect={() => router.push("/settings?tab=account")}>
          <UserCog className="h-3.5 w-3.5 text-[#8a92a6]" />
          账号与安全
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => router.push("/settings?tab=books")}>
          <Building2 className="h-3.5 w-3.5 text-[#8a92a6]" />
          企业账套管理
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => router.push("/settings?tab=plan")}>
          <ShieldCheck className="h-3.5 w-3.5 text-[#8a92a6]" />
          套餐与授权
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => router.push("/settings?tab=system")}>
          <Activity className="h-3.5 w-3.5 text-[#8a92a6]" />
          系统运行状态
        </DropdownMenuItem>
      </div>

      <DropdownMenuSeparator className="my-0" />
      <div className="p-1.5">
        <DropdownMenuItem
          title="退出登录"
          onSelect={() => {
            void logout().then(() => router.replace("/login"));
          }}
          className="font-medium text-rose-600 data-[highlighted]:bg-rose-50 data-[highlighted]:text-rose-700"
        >
          <LogOut className="h-3.5 w-3.5" />
          退出登录
        </DropdownMenuItem>
      </div>
    </>
  );

  const renderBookSwitcher = (isMobile: boolean) => {
    const open = isMobile ? mobileBookMenuOpen : bookMenuOpen;
    const setOpen = isMobile ? setMobileBookMenuOpen : setBookMenuOpen;

    return (
      <Popover
        open={open}
        onOpenChange={(next) => {
          setOpen(next);
          if (!next) setBookFilter("");
        }}
      >
        <PopoverTrigger asChild>
          <button
            type="button"
            aria-label="切换企业账套"
            className="group flex min-w-0 flex-1 items-center justify-between gap-2 rounded-xl px-2 py-1.5 text-left transition hover:bg-[#ebeff8] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#168a5a]/25"
          >
            <div className="flex min-w-0 items-center gap-2.5">
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#168a5a] text-[11px] font-bold tracking-tight text-white shadow-xs">
                FB
              </div>
              <div className="min-w-0">
                <div className="truncate text-[13px] font-semibold text-[#1e2433]">
                  {activeBook ? activeBook.name : tenant?.name ?? "FinBox"}
                </div>
                <div className="truncate text-[10px] text-[#8a92a6]">
                  {activeBook
                    ? activeBook.status === "ARCHIVED"
                      ? "已归档账套"
                      : activeBook.taxpayer_type === "SMALL_SCALE"
                        ? "小规模纳税人"
                        : "一般纳税人"
                    : "尚未创建账套"}
                </div>
              </div>
            </div>
            <ChevronsUpDown className="h-3.5 w-3.5 shrink-0 text-[#8a92a6] transition group-hover:text-[#525b73]" />
          </button>
        </PopoverTrigger>
        <PopoverContent align="start" sideOffset={8} className="w-72 p-0">
          <div className="border-b border-[#eceef4] p-2">
            <input
              value={bookFilter}
              onChange={(e) => setBookFilter(e.target.value)}
              placeholder="搜索账套名称或信用代码…"
              className="w-full rounded-lg border border-[#dfe4ee] bg-[#f8f9fc] px-2.5 py-1.5 text-xs text-[#1e2433] placeholder:text-[#a0a7b8] focus:border-[#168a5a] focus:bg-white focus:outline-none"
            />
          </div>
          <div className="max-h-60 overflow-y-auto p-1.5">
            {filteredBooks.length === 0 ? (
              <div className="px-3 py-4 text-center text-xs text-[#8a92a6]">暂无匹配账套</div>
            ) : (
              filteredBooks.map((b) => {
                const selected = activeBook?.id === b.id;
                const archived = b.status === "ARCHIVED";
                return (
                  <button
                    key={b.id}
                    type="button"
                    onClick={() => {
                      setActiveBook(b);
                      setOpen(false);
                      if (isMobile) setMobileNavOpen(false);
                    }}
                    className={`flex w-full flex-col rounded-lg px-3 py-2 text-left transition ${
                      selected ? "bg-[#eef6f2]" : "hover:bg-[#f6f7fb]"
                    } ${archived ? "opacity-65" : ""}`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-xs font-semibold text-[#1e2433]">
                        {b.name}
                      </span>
                      <span
                        className={`shrink-0 text-[10px] ${
                          archived ? "text-[#8a92a6]" : "text-[#16794d]"
                        }`}
                      >
                        {archived ? "已归档" : b.opening_balanced ? "已平衡" : "待录期初"}
                      </span>
                    </div>
                    <div className="mt-1 flex items-center gap-1.5 text-[10px] text-[#8a92a6]">
                      <span>
                        {b.taxpayer_type === "SMALL_SCALE" ? "小规模纳税人" : "一般纳税人"}
                      </span>
                      <span>·</span>
                      <span>
                        {b.accounting_standard === "SMALL_ENTERPRISE" ? "小企业准则" : "企业准则"}
                      </span>
                      <span>·</span>
                      <span className="num">{b.current_period}</span>
                    </div>
                  </button>
                );
              })
            )}
          </div>
          <div className="flex items-center gap-1 border-t border-[#eceef4] bg-[#f8f9fc] p-1.5">
            <Link
              href="/setup"
              onClick={() => {
                setOpen(false);
                if (isMobile) setMobileNavOpen(false);
              }}
              className="flex flex-1 items-center justify-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-medium text-[#16794d] transition hover:bg-[#e7f4ed]"
            >
              <Plus className="h-3.5 w-3.5" />
              新建企业账套
            </Link>
            <Link
              href="/settings?tab=books"
              onClick={() => {
                setOpen(false);
                if (isMobile) setMobileNavOpen(false);
              }}
              className="rounded-lg px-2.5 py-1.5 text-xs text-[#525b73] transition hover:bg-[#e9edf7]"
            >
              管理
            </Link>
          </div>
        </PopoverContent>
      </Popover>
    );
  };

  const renderInnerMenu = (isMobile = false) => (
    <div className="flex h-full flex-col">
      {/* 顶部公司账套切换区（Portal 弹出，避免侧栏裁切） */}
      <div className="px-3 pt-4 pb-2.5">
        <div className="flex items-center gap-1">
          {renderBookSwitcher(isMobile)}
          {isMobile && (
            <button
              type="button"
              onClick={() => setMobileNavOpen(false)}
              className="shrink-0 rounded-md p-1.5 text-[#8a92a6] hover:bg-[#e9edf7] hover:text-[#1e2433]"
              aria-label="关闭导航菜单"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>
        {activeBook && (
          <div className="mt-1.5 flex items-center gap-1.5 px-2 text-[10px] text-[#8a92a6]">
            <CalendarClock className="h-3 w-3 shrink-0 text-[#a0a7b8]" />
            <span className="num font-mono">期间 {activeBook.current_period}</span>
            <span className="text-[#cfd6e6]">·</span>
            <span className="truncate">
              {activeBook.accounting_standard === "SMALL_ENTERPRISE" ? "小企业准则" : "企业准则"}
            </span>
          </div>
        )}
      </div>

      {/* 分组业务导航（经营总览置顶、常用收藏紧随其后、支持手风琴折叠） */}
      <nav className="flex-1 space-y-2.5 overflow-y-auto px-3 py-2">
        {NAV_GROUPS.slice(0, 1).map((group, gIdx) => (
          <div key={group.title ?? `g-top-${gIdx}`} className="space-y-0.5">
            {group.items.map((item) => {
              const Icon = item.icon;
              const active =
                item.href === "/"
                  ? pathname === "/"
                  : pathname === item.href || pathname.startsWith(`${item.href}/`);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={() => {
                    if (isMobile) setMobileNavOpen(false);
                  }}
                  className={
                    active
                      ? "flex items-center gap-2.5 rounded-lg bg-[#e8ecf7] px-2.5 py-1.5 text-[13px] font-semibold text-[#3c436b] transition"
                      : "flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-[13px] text-[#525b73] transition hover:bg-[#eceff8] hover:text-[#1e2433]"
                  }
                >
                  <Icon
                    className={`h-4 w-4 shrink-0 ${active ? "text-[#4a5182]" : "text-[#8a92a6]"}`}
                  />
                  <span className="truncate">{item.label}</span>
                </Link>
              );
            })}
          </div>
        ))}

        {visibleFavorites.length > 0 && (
          <div className="border-y border-[#e8ecf4] py-2.5">
            <div className="mb-1.5 flex items-center gap-1 px-1 text-[10px] font-medium tracking-wider text-[#9aa1b3]">
              <Star className="h-3 w-3 fill-amber-400 text-amber-400" />
              常用收藏
            </div>
            <div className="grid grid-cols-2 gap-1">
              {visibleFavorites.map((favPath) => (
                <Link
                  key={favPath}
                  href={favPath}
                  onClick={() => {
                    if (isMobile) setMobileNavOpen(false);
                  }}
                  className={
                    pathname === favPath
                      ? "truncate rounded-md bg-[#edf7f1] px-2 py-1 text-[11px] font-medium text-[#16794d]"
                      : "truncate rounded-md bg-white/80 px-2 py-1 text-[11px] text-[#525b73] ring-1 ring-[#e3e7f1] transition hover:bg-white hover:text-[#1e2433]"
                  }
                >
                  {FAVORITE_LABELS[favPath]}
                </Link>
              ))}
            </div>
          </div>
        )}

        {NAV_GROUPS.slice(1).map((group, gIdx) => {
          const isGroupActive = group.items.some((item) =>
            item.href === "/"
              ? pathname === "/"
              : pathname === item.href || pathname.startsWith(`${item.href}/`),
          );
          const isGroupCollapsed = Boolean(
            group.title && !isGroupActive && collapsedGroups.includes(group.title),
          );
          return (
            <div key={group.title ?? `g-${gIdx}`} className="space-y-0.5">
              {group.title && (
                <button
                  type="button"
                  onClick={() => toggleGroup(group.title!)}
                  aria-expanded={!isGroupCollapsed}
                  className="flex w-full items-center justify-between rounded-md px-2.5 py-1 text-[10px] font-medium tracking-wider text-[#9aa1b3] transition hover:bg-[#eceff8]/70 hover:text-[#525b73]"
                >
                  <span>{group.title}</span>
                  {isGroupCollapsed ? (
                    <ChevronRight className="h-3 w-3 shrink-0" />
                  ) : (
                    <ChevronDown className="h-3 w-3 shrink-0" />
                  )}
                </button>
              )}
              {!isGroupCollapsed &&
                group.items.map((item) => {
                  const Icon = item.icon;
                  const active =
                    item.href === "/"
                      ? pathname === "/"
                      : pathname === item.href || pathname.startsWith(`${item.href}/`);
                  return (
                    <Link
                      key={item.href}
                      href={item.href}
                      onClick={() => {
                        if (isMobile) setMobileNavOpen(false);
                      }}
                      className={
                        active
                          ? "flex items-center gap-2.5 rounded-lg bg-[#e8ecf7] px-2.5 py-1.5 text-[13px] font-semibold text-[#3c436b] transition"
                          : "flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-[13px] text-[#525b73] transition hover:bg-[#eceff8] hover:text-[#1e2433]"
                      }
                    >
                      <Icon
                        className={`h-4 w-4 shrink-0 ${active ? "text-[#4a5182]" : "text-[#8a92a6]"}`}
                      />
                      <span className="truncate">{item.label}</span>
                    </Link>
                  );
                })}
            </div>
          );
        })}
      </nav>

      {/* 菜单栏底部版本入口 */}
      <div className="border-t border-[#e8ecf4] px-4 py-3">
        <Link
          href="/settings?tab=plan"
          onClick={() => {
            if (isMobile) setMobileNavOpen(false);
          }}
          className="inline-flex w-full items-center justify-between gap-2 rounded-lg bg-white/80 px-2.5 py-1.5 text-[11px] font-medium text-[#525b73] ring-1 ring-[#e3e7f1] transition hover:bg-white hover:text-[#1e2433]"
        >
          <span className="inline-flex min-w-0 items-center gap-1.5">
            <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-[#168a5a]" />
            <span className="truncate">
              当前版本：{PLAN_LABELS[tenant?.plan ?? "STARTER"] ?? tenant?.plan ?? "基础版"}
            </span>
          </span>
          <ChevronRight className="h-3 w-3 shrink-0 text-[#a0a7b8]" />
        </Link>
      </div>
    </div>
  );

  return (
    <TooltipProvider delayDuration={180}>
      <div className="flex min-h-screen bg-white text-[#1e2433]">
        {/* 桌面端最左侧窄图标工具条 */}
        <aside className="sticky top-0 z-30 hidden h-screen w-[56px] shrink-0 flex-col items-center justify-between border-r border-[#dde2ef] bg-[#e9edf7] py-4 lg:flex">
          <div className="flex flex-col items-center gap-2.5">
            <DropdownMenu>
              <Tooltip>
                <TooltipTrigger asChild>
                  <DropdownMenuTrigger asChild>
                    <button
                      type="button"
                      aria-label="个人账号菜单"
                      className="flex h-9 w-9 items-center justify-center rounded-full bg-[#55588b] text-xs font-semibold text-white shadow-xs transition hover:bg-[#46497a] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#55588b]/40"
                    >
                      {getInitials(user.full_name)}
                    </button>
                  </DropdownMenuTrigger>
                </TooltipTrigger>
                <TooltipContent side="right">
                  {user.full_name} · {role ? ROLE_LABELS[role] ?? role : ""}
                </TooltipContent>
              </Tooltip>

              <DropdownMenuContent side="right" align="start" sideOffset={12} className="w-64 p-0">
                {renderUserMenuContent()}
              </DropdownMenuContent>
            </DropdownMenu>

            <div className="my-1 h-px w-6 bg-[#d2d8ea]" />

            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  onClick={() => setSearchOpen(true)}
                  aria-label="万能搜索"
                  className="flex h-9 w-9 items-center justify-center rounded-lg text-[#525b73] transition hover:bg-white/75 hover:text-[#1e2433]"
                >
                  <Search className="h-[18px] w-[18px]" />
                </button>
              </TooltipTrigger>
              <TooltipContent side="right">万能搜索 (Ctrl+K)</TooltipContent>
            </Tooltip>

            {canQuickNew && (
              <DropdownMenu>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <DropdownMenuTrigger asChild>
                      <button
                        type="button"
                        aria-label="快捷新建"
                        className="flex h-9 w-9 items-center justify-center rounded-lg text-[#525b73] transition hover:bg-white/75 hover:text-[#168a5a]"
                      >
                        <Plus className="h-[19px] w-[19px]" />
                      </button>
                    </DropdownMenuTrigger>
                  </TooltipTrigger>
                  <TooltipContent side="right">快捷新建</TooltipContent>
                </Tooltip>
                <DropdownMenuContent side="right" align="start" sideOffset={12} className="w-56">
                  {renderQuickNewMenuItems()}
                </DropdownMenuContent>
              </DropdownMenu>
            )}
          </div>

          <div className="flex flex-col items-center gap-2">
            <Tooltip>
              <TooltipTrigger asChild>
                <Link
                  href="/settings"
                  aria-label="设置"
                  className={`flex h-9 w-9 items-center justify-center rounded-lg transition ${
                    pathname.startsWith("/settings")
                      ? "bg-white text-[#454a78] shadow-xs"
                      : "text-[#525b73] hover:bg-white/75 hover:text-[#1e2433]"
                  }`}
                >
                  <Settings className="h-[18px] w-[18px]" />
                </Link>
              </TooltipTrigger>
              <TooltipContent side="right">设置</TooltipContent>
            </Tooltip>

            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  onClick={() => setShortcutOpen(true)}
                  aria-label="快捷键速查"
                  className="flex h-9 w-9 items-center justify-center rounded-lg text-[#525b73] transition hover:bg-white/75 hover:text-[#1e2433]"
                >
                  <Keyboard className="h-[18px] w-[18px]" />
                </button>
              </TooltipTrigger>
              <TooltipContent side="right">快捷键速查 (?)</TooltipContent>
            </Tooltip>
          </div>
        </aside>

        {/* 桌面端内层浅色菜单栏（折叠/展开按钮浮动于侧栏边缘） */}
        <div className="sticky top-0 z-40 hidden h-screen shrink-0 lg:flex">
          <aside
            className={`h-full overflow-hidden border-r border-[#eaedf5] bg-[#f6f7fb] transition-[width] duration-200 ${
              collapsed ? "w-0 border-r-0" : "w-[212px]"
            }`}
          >
            <div className="h-full w-[212px]">{renderInnerMenu(false)}</div>
          </aside>

          <button
            type="button"
            onClick={toggleCollapse}
            title={collapsed ? "展开导航栏" : "收起导航栏"}
            aria-label={collapsed ? "展开导航栏" : "收起导航栏"}
            className={
              collapsed
                ? "absolute -right-5 top-5 flex h-8 w-5 items-center justify-center rounded-r-lg border border-l-0 border-[#dde2ef] bg-[#f6f7fb] text-[#525b73] shadow-xs transition-all hover:-right-6 hover:w-6 hover:bg-white hover:text-[#1e2433]"
                : "absolute -right-3 top-6 flex h-6 w-6 items-center justify-center rounded-full border border-[#dfe4ee] bg-white text-[#525b73] shadow-xs transition hover:border-[#b7c0d8] hover:text-[#1e2433]"
            }
          >
            {collapsed ? (
              <ChevronRight className="h-3.5 w-3.5" />
            ) : (
              <ChevronLeft className="h-3.5 w-3.5" />
            )}
          </button>
        </div>

        {/* 移动端浅色滑出菜单 */}
        {mobileNavOpen && (
          <div className="fixed inset-0 z-50 flex lg:hidden">
            <div
              className="animate-fade-in fixed inset-0 bg-[#1e2433]/30 backdrop-blur-[1px]"
              onClick={() => setMobileNavOpen(false)}
              aria-hidden="true"
            />
            <aside className="relative z-10 flex h-full w-64 flex-col border-r border-[#e3e7f1] bg-[#f6f7fb] shadow-2xl">
              {renderInnerMenu(true)}
            </aside>
          </div>
        )}

        {/* 右侧纯白主画布（桌面端对齐 Akaunting v3 无全局顶栏） */}
        <div className="flex min-w-0 flex-1 flex-col bg-white">
          <header className="sticky top-0 z-20 flex h-12 shrink-0 items-center justify-between gap-3 border-b border-[#f0f2f7] bg-white/95 px-4 backdrop-blur-xs lg:hidden">
            <div className="flex min-w-0 items-center gap-2.5">
              <button
                type="button"
                onClick={() => setMobileNavOpen(true)}
                className="rounded-lg border border-[#dfe4ee] p-1.5 text-[#525b73] hover:bg-[#f6f7fb]"
                aria-label="打开导航菜单"
              >
                <Menu className="h-4 w-4" />
              </button>

              {activeBook && (
                <div className="hidden items-center gap-1.5 text-[11px] text-[#8a92a6] sm:flex">
                  <CalendarClock className="h-3.5 w-3.5 text-[#a0a7b8]" />
                  <span className="num font-mono">期间 {activeBook.current_period}</span>
                </div>
              )}
            </div>

            <div className="flex shrink-0 items-center gap-2">
              <button
                type="button"
                onClick={() => setSearchOpen(true)}
                className="flex items-center gap-2 rounded-lg border border-[#e3e7f1] bg-[#f8f9fc] px-2.5 py-1 text-[11px] text-[#8a92a6] transition hover:border-[#cfd6e6] hover:bg-white"
              >
                <Search className="h-3 w-3" />
                <span className="hidden sm:inline">万能搜索…</span>
              </button>

              {canQuickNew && (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <button
                      type="button"
                      aria-label="快捷新建"
                      className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-[#168a5a] text-white shadow-xs transition hover:bg-[#12744b]"
                    >
                      <Plus className="h-4 w-4" />
                    </button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end" sideOffset={8} className="w-56">
                    {renderQuickNewMenuItems()}
                  </DropdownMenuContent>
                </DropdownMenu>
              )}

              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button
                    type="button"
                    aria-label="个人账号菜单"
                    className="flex h-7 w-7 items-center justify-center rounded-full bg-[#55588b] text-[10px] font-semibold text-white shadow-xs transition hover:bg-[#46497a]"
                  >
                    {getInitials(user.full_name)}
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" sideOffset={8} className="w-64 p-0">
                  {renderUserMenuContent()}
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          </header>

          <main className="mx-auto w-full max-w-[1440px] flex-1 px-5 py-6 lg:px-10 lg:py-7">
            {children}
          </main>
        </div>

        <UniversalSearch open={searchOpen} onClose={() => setSearchOpen(false)} />
        <ShortcutHelpModal open={shortcutOpen} onClose={() => setShortcutOpen(false)} />
      </div>
    </TooltipProvider>
  );
}
