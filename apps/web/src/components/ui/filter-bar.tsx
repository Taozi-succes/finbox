"use client";

import type { InputHTMLAttributes, ReactNode } from "react";
import { Search, X } from "lucide-react";
import { cn } from "@/lib/utils";

/** 单行极简细线筛选栏（对齐 Akaunting v3 无盒边框过滤条） */
export function FilterBar({
  children,
  right,
  className,
}: {
  children: ReactNode;
  right?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex flex-wrap items-center justify-between gap-2.5 border-y border-[#eceef4] py-2.5 text-xs",
        className,
      )}
    >
      <div className="flex flex-wrap items-center gap-2">{children}</div>
      {right && <div className="flex flex-wrap items-center gap-2">{right}</div>}
    </div>
  );
}

export interface SearchInputProps
  extends Omit<InputHTMLAttributes<HTMLInputElement>, "onChange" | "value"> {
  value: string;
  onChange: (value: string) => void;
  wrapperClassName?: string;
}

/** 统一搜索输入框：左侧放大镜、非空右侧一键清空按钮 */
export function SearchInput({
  value,
  onChange,
  placeholder = "搜索…",
  className,
  wrapperClassName,
  ...props
}: SearchInputProps) {
  return (
    <div className={cn("relative", wrapperClassName)}>
      <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#8a92a6]" />
      <input
        type="text"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        className={cn(
          "h-8 w-48 rounded-lg border border-[#dfe4ee] bg-white pl-8 pr-7 text-xs text-[#1e2433] placeholder:text-[#a0a7b8] transition focus:border-[#168a5a] focus:outline-none focus:ring-2 focus:ring-[#168a5a]/15 disabled:cursor-not-allowed disabled:bg-[#f6f7fb] disabled:opacity-60",
          className,
        )}
        {...props}
      />
      {value && (
        <button
          type="button"
          onClick={() => onChange("")}
          aria-label="清空搜索"
          className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-0.5 text-[#a0a7b8] transition hover:bg-[#f2f4fa] hover:text-[#1e2433]"
        >
          <X className="h-3 w-3" />
        </button>
      )}
    </div>
  );
}
