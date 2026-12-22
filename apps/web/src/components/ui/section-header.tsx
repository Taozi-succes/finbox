import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/** 区块标题条：仅容纳标题、可选客观数据元信息及右侧操作 */
export function SectionHeader({
  title,
  meta,
  action,
  className,
}: {
  title: string;
  meta?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex min-h-[38px] flex-wrap items-center justify-between gap-2 border-b border-[#eceef4] pb-2.5",
        className,
      )}
    >
      <div className="flex min-w-0 flex-wrap items-baseline gap-2.5">
        <h2 className="text-[15px] font-medium text-[#1e2433]">{title}</h2>
        {meta && <span className="text-[11px] font-normal text-[#8a92a6]">{meta}</span>}
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}
