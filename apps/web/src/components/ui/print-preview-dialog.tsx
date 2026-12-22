"use client";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";

export function PrintPreviewDialog({
  open,
  title,
  html,
  onClose,
}: {
  open: boolean;
  title: string;
  html: string | null;
  onClose: () => void;
}) {
  return (
    <Dialog
      open={open && Boolean(html)}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
    >
      <DialogContent
        aria-label={title}
        className="flex h-[85vh] w-[92vw] max-w-6xl flex-col gap-0 p-0"
      >
        <div className="flex shrink-0 items-center justify-between border-b border-[#eceef4] bg-[#f8f9fc] px-4 py-2.5">
          <DialogTitle className="text-xs font-semibold text-[#1e2433]">{title}</DialogTitle>
          <Button variant="outline" size="sm" onClick={onClose}>
            关闭
          </Button>
        </div>
        <iframe title={title} srcDoc={html ?? ""} className="flex-1 bg-white" />
      </DialogContent>
    </Dialog>
  );
}
