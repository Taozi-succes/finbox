"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, ShieldAlert, X } from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input, PasswordInput } from "@/components/ui/input";

export interface ConfirmDialogPayload {
  keyword: string;
  password: string;
  checked: boolean;
}

interface ConfirmDialogProps {
  open: boolean;
  title: string;
  description: string;
  tone?: "default" | "danger";
  confirmLabel?: string;
  cancelLabel?: string;
  busy?: boolean;
  error?: string | null;
  confirmKeyword?: string;
  confirmKeywordLabel?: string;
  confirmKeywordPlaceholder?: string;
  requirePassword?: boolean;
  passwordLabel?: string;
  checkboxLabel?: string;
  checkboxChecked?: boolean;
  onCheckboxChange?: (checked: boolean) => void;
  onCancel: () => void;
  onConfirm: (payload: ConfirmDialogPayload) => void | Promise<void>;
}

export function ConfirmDialog({
  open,
  title,
  description,
  tone = "default",
  confirmLabel = "确认执行",
  cancelLabel = "取消",
  busy = false,
  error = null,
  confirmKeyword,
  confirmKeywordLabel,
  confirmKeywordPlaceholder,
  requirePassword = false,
  passwordLabel = "当前登录密码",
  checkboxLabel,
  checkboxChecked,
  onCheckboxChange,
  onCancel,
  onConfirm,
}: ConfirmDialogProps) {
  const [keyword, setKeyword] = useState("");
  const [password, setPassword] = useState("");
  const [localChecked, setLocalChecked] = useState(false);

  const isControlledCheck = checkboxChecked !== undefined && onCheckboxChange !== undefined;
  const checked = isControlledCheck ? checkboxChecked : localChecked;

  useEffect(() => {
    if (!open) return;
    setKeyword("");
    setPassword("");
    if (!isControlledCheck) setLocalChecked(false);
  }, [open, isControlledCheck]);

  const keywordOk = !confirmKeyword || keyword.trim() === confirmKeyword.trim();
  const passwordOk = !requirePassword || password.length > 0;
  const canConfirm = keywordOk && passwordOk && !busy;

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen && !busy) {
          onCancel();
        }
      }}
    >
      <DialogContent
        aria-label={title}
        onEscapeKeyDown={(e) => {
          if (busy) e.preventDefault();
        }}
        onPointerDownOutside={(e) => {
          if (busy) e.preventDefault();
        }}
      >
        <DialogHeader>
          <div className="flex items-start gap-3">
            <div
              className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${
                tone === "danger"
                  ? "bg-rose-50 text-rose-600 ring-1 ring-rose-600/15"
                  : "bg-amber-50 text-amber-600 ring-1 ring-amber-600/15"
              }`}
            >
              {tone === "danger" ? (
                <ShieldAlert className="h-5 w-5" />
              ) : (
                <AlertTriangle className="h-5 w-5" />
              )}
            </div>
            <div>
              <DialogTitle>{title}</DialogTitle>
              <DialogDescription>{description}</DialogDescription>
            </div>
          </div>
          <button
            type="button"
            disabled={busy}
            onClick={onCancel}
            className="rounded-lg p-1 text-[#8a92a6] transition hover:bg-[#f2f4fa] hover:text-[#1e2433] disabled:opacity-50"
            aria-label="关闭弹窗"
          >
            <X className="h-4 w-4" />
          </button>
        </DialogHeader>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!canConfirm) return;
            void onConfirm({ keyword: keyword.trim(), password, checked });
          }}
          className="space-y-3.5 px-6 pb-5 pt-2"
        >
          {error && <Alert tone="danger">{error}</Alert>}

          {confirmKeyword && (
            <div>
              <label className="mb-1 block text-xs font-medium text-[#2f364d]">
                {confirmKeywordLabel ?? (
                  <>
                    请输入 <span className="font-mono font-semibold text-rose-700">{confirmKeyword}</span>{" "}
                    以确认
                  </>
                )}
              </label>
              <Input
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                placeholder={confirmKeywordPlaceholder ?? confirmKeyword}
                autoFocus
                className="focus:border-rose-500 focus:ring-rose-500/15"
              />
            </div>
          )}

          {requirePassword && (
            <div>
              <label className="mb-1 block text-xs font-medium text-[#2f364d]">
                {passwordLabel}
              </label>
              <PasswordInput
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="请输入登录密码"
                autoFocus={!confirmKeyword}
                className="focus:border-rose-500 focus:ring-rose-500/15"
              />
            </div>
          )}

          {checkboxLabel && (
            <label className="flex cursor-pointer items-start gap-2 rounded-lg border border-rose-200/70 bg-rose-50/50 px-3 py-2.5 text-xs text-rose-900">
              <input
                type="checkbox"
                checked={checked}
                onChange={(e) => {
                  if (isControlledCheck) {
                    onCheckboxChange(e.target.checked);
                  } else {
                    setLocalChecked(e.target.checked);
                  }
                }}
                className="mt-0.5 rounded border-rose-300 text-rose-600 focus:ring-rose-500"
              />
              <span className="leading-relaxed">{checkboxLabel}</span>
            </label>
          )}

          <div className="flex items-center justify-end gap-2.5 pt-2">
            <Button variant="outline" disabled={busy} onClick={onCancel}>
              {cancelLabel}
            </Button>
            <Button
              type="submit"
              variant={tone === "danger" ? "destructive" : "primary"}
              disabled={!canConfirm}
            >
              {busy ? "处理中…" : confirmLabel}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
