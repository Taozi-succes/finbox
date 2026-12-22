import { forwardRef, type SelectHTMLAttributes } from "react";
import { cn } from "@/lib/utils";

export const NativeSelect = forwardRef<
  HTMLSelectElement,
  SelectHTMLAttributes<HTMLSelectElement>
>(({ className, ...props }, ref) => (
  <select
    ref={ref}
    className={cn(
      "h-8 rounded-lg border border-[#dfe4ee] bg-white px-2.5 text-xs text-[#1e2433] transition focus:border-[#168a5a] focus:outline-none focus:ring-2 focus:ring-[#168a5a]/15 disabled:cursor-not-allowed disabled:bg-[#f6f7fb] disabled:opacity-60",
      className,
    )}
    {...props}
  />
));
NativeSelect.displayName = "NativeSelect";
