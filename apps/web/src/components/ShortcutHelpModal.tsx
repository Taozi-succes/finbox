"use client";

import { Keyboard, X } from "lucide-react";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";

const SHORTCUTS = [
  { keys: "Ctrl / Cmd + K", desc: "万能搜索" },
  { keys: "?", desc: "快捷键速查" },
  { keys: "Esc", desc: "关闭当前抽屉或弹窗" },
  { keys: "= / Space", desc: "凭证金额自动补平" },
  { keys: ".. / //", desc: "复制上一行 / 首行摘要" },
  { keys: "Ctrl / Cmd + S", desc: "保存凭证草稿" },
  { keys: "Alt + N", desc: "新增凭证分录" },
  { keys: "Tab / Enter", desc: "网格内快速切格" },
];

export function ShortcutHelpModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
    >
      <DialogContent aria-label="快捷键速查" className="w-[92vw] max-w-md p-5">
        <div className="flex items-center justify-between border-b border-[#eceef4] pb-3">
          <DialogTitle className="flex items-center gap-2 text-sm font-semibold text-[#1e2433]">
            <Keyboard className="h-4 w-4 text-[#168a5a]" />
            <span>快捷键速查</span>
          </DialogTitle>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭弹窗"
            className="rounded-md p-1 text-[#8a92a6] transition hover:bg-[#f2f4fa] hover:text-[#1e2433]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="mt-3 divide-y divide-[#f2f4fa]">
          {SHORTCUTS.map((s) => (
            <div key={s.keys} className="flex items-center justify-between gap-4 py-2 text-xs">
              <kbd className="shrink-0 rounded border border-[#dfe4ee] bg-[#f8f9fc] px-2 py-0.5 font-mono text-[11px] font-medium text-[#2f364d]">
                {s.keys}
              </kbd>
              <span className="text-right text-[#525b73]">{s.desc}</span>
            </div>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  );
}
