"use client";

import type { ReactNode } from "react";
import { MoreHorizontal } from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { cn } from "@/lib/utils";

export interface RowActionItem {
  label: string;
  icon?: ReactNode;
  onSelect: () => void;
  danger?: boolean;
  disabled?: boolean;
  hidden?: boolean;
}

/** 表格行尾「…」操作菜单（基于 Radix DropdownMenu） */
export function RowActionMenu({
  items,
  ariaLabel = "更多操作",
  align = "end",
}: {
  items: RowActionItem[];
  ariaLabel?: string;
  align?: "start" | "center" | "end";
}) {
  const visibleItems = items.filter((item) => !item.hidden);
  if (visibleItems.length === 0) return null;

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label={ariaLabel}
          onClick={(e) => e.stopPropagation()}
          className="inline-flex h-7 w-7 items-center justify-center rounded-md text-[#8a92a6] transition hover:bg-[#f2f4fa] hover:text-[#1e2433] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#168a5a]/25"
        >
          <MoreHorizontal className="h-4 w-4" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align={align}
        sideOffset={4}
        className="min-w-[132px]"
        onClick={(e) => e.stopPropagation()}
      >
        {visibleItems.map((item) => (
          <DropdownMenuItem
            key={item.label}
            disabled={item.disabled}
            onSelect={(e) => {
              e.stopPropagation();
              item.onSelect();
            }}
            className={cn(
              item.danger &&
                "text-rose-600 data-[highlighted]:bg-rose-50 data-[highlighted]:text-rose-700",
            )}
          >
            {item.icon}
            <span>{item.label}</span>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
