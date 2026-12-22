"use client";

import { useState } from "react";
import { Calendar, ChevronLeft, ChevronRight, X } from "lucide-react";
import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui/popover";
import { cn } from "@/lib/utils";

const MONTH_NUMS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12] as const;
const QUARTERS = ["Q1", "Q2", "Q3", "Q4"] as const;

function parsePeriodYear(value: string): number {
  const m = /^(\d{4})/.exec(value.trim());
  if (m) {
    const y = Number(m[1]);
    if (y >= 2000 && y <= 2100) return y;
  }
  return new Date().getFullYear();
}

function shiftPeriod(period: string, delta: number, allowQuarter: boolean): string | null {
  const trimmed = period.trim();
  const ym = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(trimmed);
  if (ym) {
    const year = Number(ym[1]);
    const monthIdx = Number(ym[2]) - 1 + delta;
    const nextYear = year + Math.floor(monthIdx / 12);
    const nextMonth = (((monthIdx % 12) + 12) % 12) + 1;
    if (nextYear < 2000 || nextYear > 2100) return null;
    return `${nextYear}-${String(nextMonth).padStart(2, "0")}`;
  }
  if (allowQuarter) {
    const yq = /^(\d{4})-Q([1-4])$/.exec(trimmed);
    if (yq) {
      const year = Number(yq[1]);
      const qIdx = Number(yq[2]) - 1 + delta;
      const nextYear = year + Math.floor(qIdx / 4);
      const nextQ = (((qIdx % 4) + 4) % 4) + 1;
      if (nextYear < 2000 || nextYear > 2100) return null;
      return `${nextYear}-Q${nextQ}`;
    }
  }
  return null;
}

function formatCurrentMonth(offsetMonths = 0): string {
  const now = new Date();
  const d = new Date(now.getFullYear(), now.getMonth() + offsetMonths, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function formatCurrentQuarter(): string {
  const now = new Date();
  const q = Math.floor(now.getMonth() / 3) + 1;
  return `${now.getFullYear()}-Q${q}`;
}

export function PeriodInput({
  value,
  onChange,
  mode = "month",
  ariaLabel = "统计期间",
  label = "期间",
  placeholder,
  allowClear = false,
  showSteppers = true,
  fullWidth = false,
  disabled = false,
  required = false,
  className,
}: {
  value: string;
  onChange: (next: string) => void;
  mode?: "month" | "month-or-quarter";
  ariaLabel?: string;
  label?: string;
  placeholder?: string;
  allowClear?: boolean;
  showSteppers?: boolean;
  fullWidth?: boolean;
  disabled?: boolean;
  required?: boolean;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const [viewYear, setViewYear] = useState(() => parsePeriodYear(value));

  const allowQuarter = mode === "month-or-quarter";
  const resolvedPlaceholder =
    placeholder ?? (allowQuarter ? "YYYY-Q4 或 YYYY-MM" : "YYYY-MM");

  const handleOpenChange = (next: boolean) => {
    if (disabled) return;
    if (next) {
      setViewYear(parsePeriodYear(value));
    }
    setOpen(next);
  };

  const pick = (next: string) => {
    onChange(next);
    setOpen(false);
  };

  const step = (delta: number) => {
    if (disabled) return;
    const next = shiftPeriod(value, delta, allowQuarter);
    if (next) {
      onChange(next);
      setViewYear(parsePeriodYear(next));
    } else if (!value.trim()) {
      const fallback = formatCurrentMonth(0);
      onChange(fallback);
      setViewYear(parsePeriodYear(fallback));
    }
  };

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverAnchor asChild>
        <div
          className={cn(
            "inline-flex h-8 items-center rounded-lg border border-[#dfe4ee] bg-white px-1 text-xs text-[#525b73] transition focus-within:border-[#168a5a] focus-within:ring-2 focus-within:ring-[#168a5a]/15",
            fullWidth && "flex w-full",
            disabled && "cursor-not-allowed bg-[#f6f7fb] opacity-60",
            className,
          )}
        >
          {showSteppers && (
            <button
              type="button"
              disabled={disabled}
              onClick={() => step(-1)}
              aria-label="上一期间"
              className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-[#8a92a6] transition hover:bg-[#f2f4fa] hover:text-[#1e2433]"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
          )}
          {label && (
            <span className="shrink-0 pl-1.5 pr-1 text-[11px] text-[#8a92a6]">{label}</span>
          )}
          <input
            aria-label={ariaLabel}
            value={value}
            disabled={disabled}
            required={required}
            onClick={() => {
              if (!open && !disabled) {
                setViewYear(parsePeriodYear(value));
                setOpen(true);
              }
            }}
            onChange={(e) => onChange(e.target.value)}
            placeholder={resolvedPlaceholder}
            className={cn(
              "num h-full min-w-0 bg-transparent font-mono text-xs font-medium leading-none text-[#1e2433] placeholder:font-sans placeholder:font-normal placeholder:text-[#a0a7b8] focus:outline-none",
              fullWidth
                ? "flex-1 px-2 text-left"
                : allowQuarter
                  ? "w-[78px] text-center"
                  : "w-[70px] text-center",
            )}
          />
          {allowClear && value && !disabled && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onChange("");
              }}
              aria-label="清空期间"
              className="flex h-5 w-5 shrink-0 items-center justify-center rounded text-[#a0a7b8] transition hover:bg-[#f2f4fa] hover:text-[#1e2433]"
            >
              <X className="h-3 w-3" />
            </button>
          )}
          <button
            type="button"
            disabled={disabled}
            onClick={() => handleOpenChange(!open)}
            aria-label="选择期间"
            className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-[#8a92a6] transition hover:bg-[#f2f4fa] hover:text-[#1e2433]"
          >
            <Calendar className="h-3.5 w-3.5" />
          </button>
          {showSteppers && (
            <button
              type="button"
              disabled={disabled}
              onClick={() => step(1)}
              aria-label="下一期间"
              className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-[#8a92a6] transition hover:bg-[#f2f4fa] hover:text-[#1e2433]"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </PopoverAnchor>

      <PopoverContent
        align="start"
        sideOffset={6}
        onOpenAutoFocus={(e) => e.preventDefault()}
        className="w-[244px] p-3 text-xs"
      >
        <div className="mb-2.5 flex items-center justify-between">
          <button
            type="button"
            onClick={() => setViewYear((y) => Math.max(2000, y - 1))}
            aria-label="上一年"
            className="flex h-7 w-7 items-center justify-center rounded-md text-[#525b73] transition hover:bg-[#f2f4fa] hover:text-[#1e2433]"
          >
            <ChevronLeft className="h-3.5 w-3.5" />
          </button>
          <span className="num font-semibold text-[#1e2433]">{viewYear} 年</span>
          <button
            type="button"
            onClick={() => setViewYear((y) => Math.min(2100, y + 1))}
            aria-label="下一年"
            className="flex h-7 w-7 items-center justify-center rounded-md text-[#525b73] transition hover:bg-[#f2f4fa] hover:text-[#1e2433]"
          >
            <ChevronRight className="h-3.5 w-3.5" />
          </button>
        </div>

        {allowQuarter && (
          <div className="mb-2.5 space-y-1.5 border-b border-[#eceef4] pb-2.5">
            <div className="text-[10px] font-medium text-[#8a92a6]">按季度</div>
            <div className="grid grid-cols-4 gap-1.5">
              {QUARTERS.map((q) => {
                const key = `${viewYear}-${q}`;
                const selected = value.trim() === key;
                return (
                  <button
                    key={key}
                    type="button"
                    onClick={() => pick(key)}
                    className={cn(
                      "num rounded-md py-1.5 text-center text-xs font-medium transition",
                      selected
                        ? "bg-[#168a5a] text-white"
                        : "bg-[#f4f6fa] text-[#2f364d] hover:bg-[#e8ecf7]",
                    )}
                  >
                    {q}
                  </button>
                );
              })}
            </div>
          </div>
        )}

        <div className="space-y-1.5">
          {allowQuarter && <div className="text-[10px] font-medium text-[#8a92a6]">按月份</div>}
          <div className="grid grid-cols-4 gap-1.5">
            {MONTH_NUMS.map((m) => {
              const key = `${viewYear}-${String(m).padStart(2, "0")}`;
              const selected = value.trim() === key;
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => pick(key)}
                  className={cn(
                    "num rounded-md py-1.5 text-center text-xs font-medium transition",
                    selected
                      ? "bg-[#168a5a] text-white"
                      : "text-[#2f364d] hover:bg-[#f2f4fa]",
                  )}
                >
                  {m}月
                </button>
              );
            })}
          </div>
        </div>

        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-1.5 border-t border-[#eceef4] pt-2">
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => pick(formatCurrentMonth(0))}
              className="rounded px-2 py-1 text-[11px] font-medium text-[#454a78] transition hover:bg-[#eef0f7]"
            >
              本月
            </button>
            <button
              type="button"
              onClick={() => pick(formatCurrentMonth(-1))}
              className="rounded px-2 py-1 text-[11px] text-[#525b73] transition hover:bg-[#f2f4fa]"
            >
              上月
            </button>
            {allowQuarter && (
              <button
                type="button"
                onClick={() => pick(formatCurrentQuarter())}
                className="rounded px-2 py-1 text-[11px] text-[#525b73] transition hover:bg-[#f2f4fa]"
              >
                本季
              </button>
            )}
          </div>
          {allowClear && (
            <button
              type="button"
              onClick={() => pick("")}
              className="rounded px-2 py-1 text-[11px] text-[#8a92a6] transition hover:bg-[#f2f4fa] hover:text-[#1e2433]"
            >
              全部期间
            </button>
          )}
        </div>
      </PopoverContent>
    </Popover>
  );
}
