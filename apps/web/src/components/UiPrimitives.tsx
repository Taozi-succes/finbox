"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { Building2, Star } from "lucide-react";
import { buttonVariants } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/utils";

const FAVORITABLE_ROUTES = new Set<string>([
  "/",
  "/accounts",
  "/aux-items",
  "/opening-balances",
  "/vouchers",
  "/vouchers/new",
  "/closing",
  "/ledgers",
  "/reports",
  "/invoices",
  "/banking",
  "/owner",
  "/assets",
  "/payroll",
  "/tax",
  "/settings",
  "/setup",
]);

export function PageHeader({
  title,
  subtitle,
  leading,
  badges,
  actions,
  showFavorite = true,
}: {
  title: string;
  subtitle?: string;
  leading?: ReactNode;
  badges?: ReactNode;
  actions?: ReactNode;
  showFavorite?: boolean;
}) {
  const pathname = usePathname();
  const { favorites, toggleFavorite } = useAuth();
  const canFavorite = showFavorite && FAVORITABLE_ROUTES.has(pathname);
  const isFav = canFavorite && favorites.includes(pathname);

  return (
    <div className="flex flex-wrap items-end justify-between gap-4 pb-1">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2.5">
          {leading}
          <h1 className="text-xl leading-snug font-semibold tracking-tight text-[#1e2433]">
            {title}
          </h1>
          {canFavorite && (
            <button
              type="button"
              onClick={() => toggleFavorite(pathname)}
              aria-label={isFav ? "取消收藏当前页" : "收藏到常用栏"}
              title={isFav ? "取消收藏当前页" : "收藏到常用栏"}
              className={cn(
                "inline-flex h-6 w-6 items-center justify-center rounded-full transition hover:bg-[#f2f4fa] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#168a5a]/25",
                isFav ? "text-amber-500" : "text-[#c3cadb] hover:text-[#55588b]",
              )}
            >
              <Star className={cn("h-3.5 w-3.5", isFav && "fill-amber-400")} />
            </button>
          )}
          {badges}
        </div>
        {subtitle && <p className="mt-1 text-xs text-[#8a92a6]">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function EmptyState({
  icon,
  title,
  description,
  action,
}: {
  icon: ReactNode;
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-[#d8dfec] bg-[#fafbfe] px-6 py-14 text-center">
      <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-white text-[#8a92a6] ring-1 ring-[#e3e7f1]">
        {icon}
      </div>
      <div className="mt-3.5 text-sm font-medium text-[#1e2433]">{title}</div>
      {description && (
        <p className="mt-1.5 max-w-sm text-xs leading-relaxed text-[#8a92a6]">{description}</p>
      )}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function NoBookEmptyState({ icon }: { icon?: ReactNode }) {
  return (
    <EmptyState
      icon={icon ?? <Building2 className="h-6 w-6 text-[#8a92a6]" />}
      title="尚未创建企业账套"
      action={
        <Link href="/setup" className={buttonVariants({ variant: "primary", size: "md" })}>
          前往建账向导
        </Link>
      }
    />
  );
}

export interface StatStripItem {
  label: string;
  value: ReactNode;
  tone?: "default" | "success" | "indigo" | "warning" | "danger";
  meta?: ReactNode;
  testId?: string;
}

const STAT_TONES: Record<NonNullable<StatStripItem["tone"]>, string> = {
  default: "text-[#1e2433]",
  success: "text-[#16794d]",
  indigo: "text-[#454a78]",
  warning: "text-amber-700",
  danger: "text-rose-600",
};

/** 无框横排细线指标条（替代厚重 KPI 卡片堆砌） */
export function StatStrip({ items, className }: { items: StatStripItem[]; className?: string }) {
  const colsCls =
    items.length <= 2
      ? "sm:grid-cols-2"
      : items.length === 3
        ? "sm:grid-cols-3"
        : items.length === 4
          ? "sm:grid-cols-2 lg:grid-cols-4"
          : "sm:grid-cols-2 lg:grid-cols-5";

  return (
    <section
      className={cn(
        "grid gap-5 border-y border-[#eceef4] py-4",
        colsCls,
        className,
      )}
    >
      {items.map((item, idx) => (
        <div
          key={item.label}
          className={cn(idx > 0 && "lg:border-l lg:border-[#eceef4] lg:pl-5")}
        >
          <div className="text-[11px] text-[#8a92a6]">{item.label}</div>
          <div
            data-testid={item.testId}
            className={cn(
              "num mt-1 font-mono text-xl font-light tracking-tight",
              STAT_TONES[item.tone ?? "default"],
            )}
          >
            {item.value}
          </div>
          {item.meta && <div className="num mt-0.5 text-[11px] text-[#8a92a6]">{item.meta}</div>}
        </div>
      ))}
    </section>
  );
}

export function CardSkeleton({ className = "h-24" }: { className?: string }) {
  return <div className={`skeleton-shimmer rounded-xl ${className}`} />;
}

export function TableSkeleton({ rows = 5, cols = 5 }: { rows?: number; cols?: number }) {
  return (
    <div className="overflow-hidden border-y border-[#eceef4] bg-white py-4">
      <div className="space-y-3">
        {Array.from({ length: rows }).map((_, rIdx) => (
          <div
            key={rIdx}
            className="grid gap-3"
            style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}
          >
            {Array.from({ length: cols }).map((__, cIdx) => (
              <div key={cIdx} className="skeleton-shimmer h-4 rounded" />
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}
