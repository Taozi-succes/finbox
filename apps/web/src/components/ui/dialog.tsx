"use client";

import * as Modal from "@radix-ui/react-dialog";
import { forwardRef, type ComponentPropsWithoutRef, type ElementRef, type HTMLAttributes } from "react";
import { cn } from "@/lib/utils";

export const Dialog = Modal.Root;
export const DialogPortal = Modal.Portal;

export const DialogOverlay = forwardRef<
  ElementRef<typeof Modal.Overlay>,
  ComponentPropsWithoutRef<typeof Modal.Overlay>
>(({ className, ...props }, ref) => (
  <Modal.Overlay
    ref={ref}
    className={cn("animate-fade-in fixed inset-0 z-[70] bg-[#1e2433]/35 backdrop-blur-[1px]", className)}
    {...props}
  />
));
DialogOverlay.displayName = "FinBoxDialogOverlay";

export const DialogContent = forwardRef<
  ElementRef<typeof Modal.Content>,
  ComponentPropsWithoutRef<typeof Modal.Content>
>(({ className, children, ...props }, ref) => (
  <DialogPortal>
    <DialogOverlay />
    <div className="fixed inset-0 z-[75] flex items-center justify-center p-4 pointer-events-none">
      <Modal.Content
        ref={ref}
        className={cn(
          "animate-slide-up pointer-events-auto relative w-full max-w-md overflow-hidden rounded-2xl border border-[#e3e7f1] bg-white shadow-[0_24px_60px_-16px_rgba(30,36,51,0.24)] focus:outline-none",
          className,
        )}
        {...props}
      >
        {children}
      </Modal.Content>
    </div>
  </DialogPortal>
));
DialogContent.displayName = "FinBoxDialogContent";

export function DialogHeader({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("flex items-start justify-between gap-3 px-6 pt-5 pb-3", className)} {...props} />;
}

export const DialogTitle = forwardRef<
  ElementRef<typeof Modal.Title>,
  ComponentPropsWithoutRef<typeof Modal.Title>
>(({ className, ...props }, ref) => (
  <Modal.Title ref={ref} className={cn("text-base font-semibold text-[#1e2433]", className)} {...props} />
));
DialogTitle.displayName = "FinBoxDialogTitle";

export const DialogDescription = forwardRef<
  ElementRef<typeof Modal.Description>,
  ComponentPropsWithoutRef<typeof Modal.Description>
>(({ className, ...props }, ref) => (
  <Modal.Description
    ref={ref}
    className={cn("mt-1 text-xs leading-relaxed text-[#525b73]", className)}
    {...props}
  />
));
DialogDescription.displayName = "FinBoxDialogDescription";
