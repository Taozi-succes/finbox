"use client";

import * as Menu from "@radix-ui/react-dropdown-menu";
import { forwardRef, type ComponentPropsWithoutRef, type ElementRef } from "react";
import { cn } from "@/lib/utils";

export const DropdownMenu = Menu.Root;
export const DropdownMenuTrigger = Menu.Trigger;

export const DropdownMenuContent = forwardRef<
  ElementRef<typeof Menu.Content>,
  ComponentPropsWithoutRef<typeof Menu.Content>
>(({ className, sideOffset = 8, ...props }, ref) => (
  <Menu.Portal>
    <Menu.Content
      ref={ref}
      sideOffset={sideOffset}
      className={cn(
        "animate-slide-up z-[85] min-w-[210px] overflow-hidden rounded-xl border border-[#e3e7f1] bg-white p-1.5 text-[#1e2433] shadow-[0_14px_38px_-12px_rgba(30,36,51,0.18)]",
        className,
      )}
      {...props}
    />
  </Menu.Portal>
));
DropdownMenuContent.displayName = "FinBoxMenuContent";

export const DropdownMenuItem = forwardRef<
  ElementRef<typeof Menu.Item>,
  ComponentPropsWithoutRef<typeof Menu.Item>
>(({ className, ...props }, ref) => (
  <Menu.Item
    ref={ref}
    className={cn(
      "flex cursor-pointer select-none items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs text-[#2f364d] outline-none transition-colors data-[disabled]:pointer-events-none data-[highlighted]:bg-[#f3f5fb] data-[highlighted]:text-[#1e2433] data-[disabled]:opacity-45",
      className,
    )}
    {...props}
  />
));
DropdownMenuItem.displayName = "FinBoxMenuItem";

export const DropdownMenuLabel = forwardRef<
  ElementRef<typeof Menu.Label>,
  ComponentPropsWithoutRef<typeof Menu.Label>
>(({ className, ...props }, ref) => (
  <Menu.Label
    ref={ref}
    className={cn("px-2.5 py-1 text-[10px] font-medium tracking-wide text-[#8a92a6]", className)}
    {...props}
  />
));
DropdownMenuLabel.displayName = "FinBoxMenuLabel";

export const DropdownMenuSeparator = forwardRef<
  ElementRef<typeof Menu.Separator>,
  ComponentPropsWithoutRef<typeof Menu.Separator>
>(({ className, ...props }, ref) => (
  <Menu.Separator ref={ref} className={cn("my-1 h-px bg-[#eceef4]", className)} {...props} />
));
DropdownMenuSeparator.displayName = "FinBoxMenuSeparator";
