"use client";

import { useEffect } from "react";
import { Keyboard, X } from "lucide-react";

const SHORTCUTS = [
  { keys: "Ctrl / Cmd + K", desc: "打开全局万能搜索（功能 / 账套 / 科目 / 辅助核算）" },
  { keys: "?", desc: "打开或关闭快捷键速查浮层" },
  { keys: "Esc", desc: "关闭当前右侧抽屉、搜索窗或浮层" },
  { keys: "= / Space", desc: "凭证金额格自动补平借贷差额（支持精确整数分）" },
  { keys: ".. / //", desc: "摘要格输入 .. 复制上一行，输入 // 复制首行摘要" },
  { keys: "Ctrl / Cmd + S", desc: "凭证录入页快捷保存草稿" },
  { keys: "Alt + N", desc: "凭证录入页快速新增一行分录" },
  { keys: "Tab / Enter", desc: "在凭证网格与期初余额输入框中高速跳转" },
];

export function ShortcutHelpModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="fixed inset-0 bg-slate-900/40" onClick={onClose} aria-hidden="true" />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="快捷键速查"
        className="relative z-10 w-full max-w-md rounded-xl border border-slate-200 bg-white p-5 shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <Keyboard className="h-4 w-4 text-teal-600" />
            <span>快捷键速查</span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="mt-3 space-y-2.5">
          {SHORTCUTS.map((s) => (
            <div key={s.keys} className="flex items-start justify-between gap-4 text-xs">
              <kbd className="shrink-0 rounded border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[11px] font-medium text-slate-700">
                {s.keys}
              </kbd>
              <span className="text-right text-slate-600">{s.desc}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
