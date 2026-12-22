import type { HTMLAttributes } from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

export const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ring-1 ring-inset",
  {
    variants: {
      tone: {
        neutral: "bg-[#f4f6fa] text-[#525b73] ring-[#dfe4ee]",
        success: "bg-[#edf7f1] text-[#16794d] ring-[#168a5a]/20",
        warning: "bg-amber-50 text-amber-800 ring-amber-500/25",
        danger: "bg-rose-50 text-rose-700 ring-rose-500/20",
        indigo: "bg-[#eef0f8] text-[#454a78] ring-[#55588b]/20",
      },
    },
    defaultVariants: {
      tone: "neutral",
    },
  },
);

export interface BadgeProps
  extends HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, tone, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ tone }), className)} {...props} />;
}
