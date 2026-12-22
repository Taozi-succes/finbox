"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";

type ToastKind = "success" | "error" | "info";

interface ToastItem {
  id: number;
  kind: ToastKind;
  message: string;
}

interface ToastApi {
  success: (message: string) => void;
  error: (message: string) => void;
  info: (message: string) => void;
}

const ToastContext = createContext<ToastApi | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const idRef = useRef(0);
  const timerRef = useRef<number | null>(null);

  const dismiss = useCallback((id: number) => {
    setItems((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const push = useCallback(
    (kind: ToastKind, message: string) => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
      const id = ++idRef.current;
      setItems([{ id, kind, message }]);
      timerRef.current = window.setTimeout(() => {
        dismiss(id);
        timerRef.current = null;
      }, 4500);
    },
    [dismiss],
  );

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  const api = useMemo<ToastApi>(
    () => ({
      success: (message) => push("success", message),
      error: (message) => push("error", message),
      info: (message) => push("info", message),
    }),
    [push],
  );

  return (
    <ToastContext.Provider value={api}>
      {children}
      {items.length > 0 && (
        <div
          aria-live="polite"
          className="pointer-events-none fixed right-4 top-4 z-[95] flex w-full max-w-sm flex-col gap-2"
        >
          {items.map((item) => {
            const cls =
              item.kind === "success"
                ? "border-[#cce6d8] bg-white text-[#16794d] shadow-[0_12px_28px_-10px_rgba(22,138,90,0.18)]"
                : item.kind === "error"
                  ? "border-rose-200 bg-white text-rose-800 shadow-[0_12px_28px_-10px_rgba(225,29,72,0.18)]"
                  : "border-[#e3e7f1] bg-white text-[#1e2433] shadow-[0_12px_28px_-10px_rgba(30,36,51,0.14)]";
            return (
              <div
                key={item.id}
                role="status"
                className={`animate-slide-up pointer-events-auto flex items-start gap-2.5 rounded-xl border px-3.5 py-2.5 text-xs ${cls}`}
              >
                {item.kind === "success" ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#168a5a]" />
                ) : item.kind === "error" ? (
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                ) : (
                  <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#55588b]" />
                )}
                <span className="min-w-0 flex-1 leading-relaxed font-medium">{item.message}</span>
                <button
                  type="button"
                  onClick={() => dismiss(item.id)}
                  className="rounded p-0.5 text-[#8a92a6] transition hover:bg-[#f2f4fa] hover:text-[#1e2433]"
                  aria-label="关闭通知"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            );
          })}
        </div>
      )}
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    throw new Error("useToast 必须在 ToastProvider 内部使用");
  }
  return ctx;
}
