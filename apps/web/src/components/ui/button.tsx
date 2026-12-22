import { forwardRef, type ButtonHTMLAttributes } from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

export const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#168a5a]/30 disabled:pointer-events-none disabled:opacity-50",
  {
    variants: {
      variant: {
        primary: "bg-[#168a5a] text-white hover:bg-[#12744b] shadow-xs",
        default: "bg-[#1e2433] text-white hover:bg-[#2b3347] shadow-xs",
        secondary: "bg-[#f2f4fa] text-[#2f364d] hover:bg-[#e7ebf6]",
        outline:
          "border border-[#dfe4ee] bg-white text-[#2f364d] hover:border-[#cfd6e6] hover:bg-[#f8f9fc]",
        ghost: "text-[#525b73] hover:bg-[#f2f4fa] hover:text-[#1e2433]",
        destructive: "bg-rose-600 text-white hover:bg-rose-700 shadow-xs",
      },
      size: {
        sm: "h-7 rounded-md px-2.5 text-[11px]",
        md: "h-8 px-3 text-xs",
        lg: "h-9 px-4 text-sm",
        icon: "h-8 w-8 p-0",
      },
    },
    defaultVariants: {
      variant: "outline",
      size: "md",
    },
  },
);

export interface ButtonProps
  extends ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, type = "button", ...props }, ref) => (
    <button
      ref={ref}
      type={type}
      className={cn(buttonVariants({ variant, size }), className)}
      {...props}
    />
  ),
);
Button.displayName = "Button";
