"use client";

import { useMemo, useState } from "react";
import { Calendar, ChevronLeft, ChevronRight, X } from "lucide-react";
import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui/popover";
import { cn } from "@/lib/utils";

const WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"] as const;

function parseIsoDate(value: string): { year: number; month: number } {
  const m = /^(\d{4})-(0[1-9]|1[0-2])(?:-\d{2})?$/.exec(value.trim());
  if (m) {
    return { year: Number(m[1]), month: Number(m[2]) };
  }
  const now = new Date();
  return { year: now.getFullYear(), month: now.getMonth() + 1 };
}

function formatIsoDate(year: number, month: number, day: number): string {
  return `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

function todayIso(): string {
  const now = new Date();
  return formatIsoDate(now.getFullYear(), now.getMonth() + 1, now.getDate());
}

export function DatePicker({
  value,
  onChange,
  placeholder = "选择日期",
  ariaLabel,
  allowClear = false,
  disabled = false,
  required = false,
  className,
}: {
  value: string;
  onChange: (next: string) => void;
  placeholder?: string;
  ariaLabel?: string;
  allowClear?: boolean;
  disabled?: boolean;
  required?: boolean;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const initial = parseIsoDate(value);
  const [viewYear, setViewYear] = useState(initial.year);
  const [viewMonth, setViewMonth] = useState(initial.month);

  const handleOpenChange = (next: boolean) => {
    if (disabled) return;
    if (next) {
      const parsed = parseIsoDate(value);
      setViewYear(parsed.year);
      setViewMonth(parsed.month);
    }
    setOpen(next);
  };

  const shiftMonth = (delta: number) => {
    const idx = viewMonth - 1 + delta;
    const nextYear = viewYear + Math.floor(idx / 12);
    const nextMonth = (((idx % 12) + 12) % 12) + 1;
    if (nextYear < 2000 || nextYear > 2100) return;
    setViewYear(nextYear);
    setViewMonth(nextMonth);
  };

  const cells = useMemo(() => {
    const firstDay = new Date(viewYear, viewMonth - 1, 1);
    const offset = (firstDay.getDay() + 6) % 7; // Monday first
    const daysInMonth = new Date(viewYear, viewMonth, 0).getDate();
    const list: Array<{ day: number | null; iso: string | null }> = [];
    for (let i = 0; i < offset; i++) list.push({ day: null, iso: null });
    for (let d = 1; d <= daysInMonth; d++) {
      list.push({ day: d, iso: formatIsoDate(viewYear, viewMonth, d) });
    }
    return list;
  }, [viewYear, viewMonth]);

  const today = todayIso();

  const pick = (iso: string) => {
    onChange(iso);
    setOpen(false);
  };

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverAnchor asChild>
        <div
          className={cn(
            "inline-flex h-8 w-full items-center rounded-lg border border-[#dfe4ee] bg-white px-2 text-xs text-[#525b73] transition focus-within:border-[#168a5a] focus-within:ring-2 focus-within:ring-[#168a5a]/15",
            disabled && "cursor-not-allowed bg-[#f6f7fb] opacity-60",
            className,
          )}
        >
          <input
            aria-label={ariaLabel}
            value={value}
            disabled={disabled}
            required={required}
            onClick={() => {
              if (!open && !disabled) {
                const parsed = parseIsoDate(value);
                setViewYear(parsed.year);
                setViewMonth(parsed.month);
                setOpen(true);
              }
            }}
            onChange={(e) => onChange(e.target.value)}
            placeholder={placeholder}
            className="num h-full min-w-0 flex-1 bg-transparent font-mono text-xs leading-none text-[#1e2433] placeholder:font-sans placeholder:text-[#a0a7b8] focus:outline-none"
          />
          {allowClear && value && !disabled && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onChange("");
              }}
              aria-label="清空日期"
              className="flex h-5 w-5 shrink-0 items-center justify-center rounded text-[#a0a7b8] transition hover:bg-[#f2f4fa] hover:text-[#1e2433]"
            >
              <X className="h-3 w-3" />
            </button>
          )}
          <button
            type="button"
            disabled={disabled}
            onClick={() => handleOpenChange(!open)}
            aria-label="打开日历"
            className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-[#8a92a6] transition hover:bg-[#f2f4fa] hover:text-[#1e2433]"
          >
            <Calendar className="h-3.5 w-3.5" />
          </button>
        </div>
      </PopoverAnchor>

      <PopoverContent
        align="start"
        sideOffset={6}
        onOpenAutoFocus={(e) => e.preventDefault()}
        className="w-[260px] p-3 text-xs"
      >
        <div className="mb-2 flex items-center justify-between">
          <button
            type="button"
            onClick={() => shiftMonth(-1)}
            aria-label="上一月"
            className="flex h-7 w-7 items-center justify-center rounded-md text-[#525b73] transition hover:bg-[#f2f4fa] hover:text-[#1e2433]"
          >
            <ChevronLeft className="h-3.5 w-3.5" />
          </button>
          <span className="num font-semibold text-[#1e2433]">
            {viewYear} 年 {viewMonth} 月
          </span>
          <button
            type="button"
            onClick={() => shiftMonth(1)}
            aria-label="下一月"
            className="flex h-7 w-7 items-center justify-center rounded-md text-[#525b73] transition hover:bg-[#f2f4fa] hover:text-[#1e2433]"
          >
            <ChevronRight className="h-3.5 w-3.5" />
          </button>
        </div>

        <div className="mb-1 grid grid-cols-7 text-center text-[10px] font-medium text-[#8a92a6]">
          {WEEKDAYS.map((w) => (
            <span key={w} className="py-1">
              {w}
            </span>
          ))}
        </div>

        <div className="grid grid-cols-7 gap-0.5 text-center">
          {cells.map((cell, idx) =>
            cell.day === null || !cell.iso ? (
              <span key={`empty-${idx}`} className="h-7" />
            ) : (
              <button
                key={cell.iso}
                type="button"
                onClick={() => pick(cell.iso!)}
                className={cn(
                  "num flex h-7 items-center justify-center rounded-md text-xs transition",
                  value.trim() === cell.iso
                    ? "bg-[#168a5a] font-semibold text-white"
                    : cell.iso === today
                      ? "font-semibold text-[#16794d] ring-1 ring-[#168a5a]/30 hover:bg-[#edf7f1]"
                      : "text-[#2f364d] hover:bg-[#f2f4fa]",
                )}
              >
                {cell.day}
              </button>
            ),
          )}
        </div>

        <div className="mt-2 flex items-center justify-between border-t border-[#eceef4] pt-2">
          <button
            type="button"
            onClick={() => pick(today)}
            className="rounded px-2 py-1 text-[11px] font-medium text-[#454a78] transition hover:bg-[#eef0f7]"
          >
            今天
          </button>
          {allowClear && (
            <button
              type="button"
              onClick={() => pick("")}
              className="rounded px-2 py-1 text-[11px] text-[#8a92a6] transition hover:bg-[#f2f4fa] hover:text-[#1e2433]"
            >
              清空
            </button>
          )}
        </div>
      </PopoverContent>
    </Popover>
  );
}
