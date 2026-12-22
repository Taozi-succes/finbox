import type { ReactNode } from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const alertVariants = cva(
  "flex flex-wrap items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-xs",
  {
    variants: {
      tone: {
        info: "border-[#dce2ef] bg-[#f7f9fc] text-[#2f364d]",
        success: "border-[#cce6d8] bg-[#f3f9f6] text-[#16794d]",
        warning: "border-amber-200 bg-amber-50/80 text-amber-800",
        danger: "border-rose-200 bg-rose-50/90 text-rose-700",
      },
    },
    defaultVariants: {
      tone: "info",
    },
  },
);

export interface AlertProps extends VariantProps<typeof alertVariants> {
  icon?: ReactNode;
  action?: ReactNode;
  className?: string;
  children: ReactNode;
}

export function Alert({ tone, icon, action, className, children }: AlertProps) {
  return (
    <div role={tone === "danger" ? "alert" : "status"} className={cn(alertVariants({ tone }), className)}>
      <div className="flex min-w-0 items-center gap-2">
        {icon && <span className="shrink-0">{icon}</span>}
        <div className="min-w-0">{children}</div>
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}
