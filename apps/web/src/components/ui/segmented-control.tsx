"use client";

import { cn } from "@/lib/utils";

export interface SegmentedOption<T extends string> {
  value: T;
  label: string;
}

export function SegmentedControl<T extends string>({
  value,
  onChange,
  options,
  size = "md",
  fullWidth = false,
  className,
}: {
  value: T;
  onChange: (next: T) => void;
  options: readonly SegmentedOption<T>[];
  size?: "sm" | "md";
  fullWidth?: boolean;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "inline-flex items-center gap-0.5 rounded-lg bg-[#f3f5fa] p-0.5 ring-1 ring-inset ring-[#e8ecf4]",
        fullWidth && "flex w-full",
        className,
      )}
    >
      {options.map((opt) => {
        const active = value === opt.value;
        return (
          <button
            key={opt.value}
            type="button"
            onClick={() => onChange(opt.value)}
            className={cn(
              "rounded-md font-medium whitespace-nowrap transition",
              fullWidth && "flex-1",
              size === "sm" ? "px-2.5 py-1 text-[11px]" : "px-3.5 py-1.5 text-xs",
              active
                ? "bg-white text-[#1e2433] shadow-xs ring-1 ring-[#e3e7f1]"
                : "text-[#8a92a6] hover:text-[#1e2433]",
            )}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}
