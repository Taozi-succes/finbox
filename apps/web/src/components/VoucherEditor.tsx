"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Download,
  Paperclip,
  Plus,
  Save,
  Trash2,
  Upload,
} from "lucide-react";
import {
  ApiError,
  apiFetchBlob,
  apiRequest,
  apiUploadFile,
  createIdempotencyKey,
  type AccountItem,
  type AuxItem,
  type AuxType,
  type SummarySuggestion,
  type VoucherAttachmentItem,
  type VoucherDetail,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import {
  centsToChineseUpper,
  centsToInput,
  formatCents,
  formatFileSize,
  toCents,
} from "@/lib/money";
import { buildAccountIndex, searchIndexedAccounts } from "@/lib/pinyin";

const VOUCHER_WORDS = ["记", "收", "付", "转"];
const RECENT_SUMMARIES_KEY = "finbox.recent_summaries";
const AUX_LABELS: Record<AuxType, string> = {
  CUSTOMER: "客户",
  SUPPLIER: "供应商",
  DEPARTMENT: "部门",
  PROJECT: "项目",
  EMPLOYEE: "员工",
};

interface DraftLine {
  key: string;
  summary: string;
  accountId: string;
  accountQuery: string;
  debit: string;
  credit: string;
  auxItems: Record<string, string>;
}

function makeEmptyLine(idx: number): DraftLine {
  return {
    key: `line-${Date.now()}-${idx}-${Math.random().toString(36).slice(2, 6)}`,
    summary: "",
    accountId: "",
    accountQuery: "",
    debit: "",
    credit: "",
    auxItems: {},
  };
}

function defaultDateForPeriod(period: string): string {
  const now = new Date();
  const curPeriod = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  if (curPeriod === period) {
    return `${period}-${String(now.getDate()).padStart(2, "0")}`;
  }
  const [y, m] = period.split("-").map(Number);
  const lastDay = new Date(y, m, 0).getDate();
  return `${period}-${String(lastDay).padStart(2, "0")}`;
}

interface VoucherEditorProps {
  mode: "create" | "edit";
  voucherId?: string;
}

export function VoucherEditor({ mode, voucherId }: VoucherEditorProps) {
  const router = useRouter();
  const { activeBook, role } = useAuth();
  const canWrite = Boolean(role && role !== "VIEWER");

  const [accounts, setAccounts] = useState<AccountItem[]>([]);
  const [auxItems, setAuxItems] = useState<AuxItem[]>([]);
  const [suggestions, setSuggestions] = useState<SummarySuggestion[]>([]);
  const [localSummaries, setLocalSummaries] = useState<string[]>([]);
  const [attachments, setAttachments] = useState<VoucherAttachmentItem[]>([]);

  const [voucherWord, setVoucherWord] = useState("记");
  const [voucherNoDisplay, setVoucherNoDisplay] = useState<string | null>(null);
  const [voucherDate, setVoucherDate] = useState("");
  const [attachmentCount, setAttachmentCount] = useState("0");
  const [lines, setLines] = useState<DraftLine[]>([
    makeEmptyLine(0),
    makeEmptyLine(1),
    makeEmptyLine(2),
    makeEmptyLine(3),
  ]);

  const [activeSummaryRow, setActiveSummaryRow] = useState<number | null>(null);
  const [activeAccountRow, setActiveAccountRow] = useState<number | null>(null);
  const [accountCursor, setAccountCursor] = useState(0);

  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [readOnlyReason, setReadOnlyReason] = useState<string | null>(null);
  const [message, setMessage] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  const [quickAuxModal, setQuickAuxModal] = useState<{
    rowIdx: number;
    auxType: AuxType;
  } | null>(null);
  const [quickAuxCode, setQuickAuxCode] = useState("");
  const [quickAuxName, setQuickAuxName] = useState("");
  const [quickAuxSaving, setQuickAuxSaving] = useState(false);

  const cellRefs = useRef<Map<string, HTMLElement>>(new Map());
  const setCellRef = (id: string, el: HTMLElement | null) => {
    if (el) cellRefs.current.set(id, el);
    else cellRefs.current.delete(id);
  };
  const focusCell = (id: string) => {
    requestAnimationFrame(() => {
      const el = cellRefs.current.get(id);
      if (el && "focus" in el) {
        (el as HTMLInputElement).focus();
        if (el instanceof HTMLInputElement && el.type === "text") {
          el.select();
        }
      }
    });
  };

  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      const raw = window.localStorage.getItem(RECENT_SUMMARIES_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) {
          setLocalSummaries(parsed.filter((s): s is string => typeof s === "string"));
        }
      }
    } catch {
      // 忽略损坏缓存
    }
  }, []);

  const loadContext = useCallback(async () => {
    if (!activeBook) return;
    setLoading(true);
    setMessage(null);
    setReadOnlyReason(null);
    try {
      const [acctList, auxList, sumList] = await Promise.all([
        apiRequest<AccountItem[]>(`/books/${activeBook.id}/accounts`),
        apiRequest<AuxItem[]>(`/books/${activeBook.id}/aux-items?active_only=true`),
        apiRequest<SummarySuggestion[]>(`/books/${activeBook.id}/vouchers/summaries?limit=30`),
      ]);
      setAccounts(acctList);
      setAuxItems(auxList);
      setSuggestions(sumList);

      if (mode === "create") {
        setVoucherDate(defaultDateForPeriod(activeBook.current_period));
        setVoucherWord("记");
        setVoucherNoDisplay(null);
        setAttachmentCount("0");
        setAttachments([]);
        setLines([makeEmptyLine(0), makeEmptyLine(1), makeEmptyLine(2), makeEmptyLine(3)]);
      } else if (voucherId) {
        const detail = await apiRequest<VoucherDetail>(
          `/books/${activeBook.id}/vouchers/${voucherId}`,
        );
        setVoucherWord(detail.voucher_word);
        setVoucherNoDisplay(detail.voucher_no_display);
        setVoucherDate(detail.voucher_date);
        setAttachmentCount(String(detail.attachment_count));
        setAttachments(detail.attachments);
        if (detail.status === "POSTED") {
          setReadOnlyReason("该凭证已过账（不可变），严禁直接修改，如需更正请返回列表使用「红字冲销」。");
        } else if (detail.status === "APPROVED") {
          setReadOnlyReason("该凭证已审核，如需修改请先在凭证列表中执行「反审核」。");
        }
        const loadedLines: DraftLine[] = detail.lines.map((l, idx) => ({
          key: `edit-${l.id}-${idx}`,
          summary: l.summary,
          accountId: l.account_id,
          accountQuery: `${l.account_code} ${l.account_name}`,
          debit: l.debit_amount === "0.00" ? "" : l.debit_amount,
          credit: l.credit_amount === "0.00" ? "" : l.credit_amount,
          auxItems: { ...l.aux_items },
        }));
        while (loadedLines.length < 4) {
          loadedLines.push(makeEmptyLine(loadedLines.length));
        }
        setLines(loadedLines);
      }
    } catch (err) {
      setMessage({
        type: "err",
        text: err instanceof ApiError ? err.message : "加载凭证编辑器数据失败",
      });
    } finally {
      setLoading(false);
    }
  }, [activeBook, mode, voucherId]);

  useEffect(() => {
    void loadContext();
  }, [loadContext]);

  const accountMap = useMemo(() => {
    const map = new Map<string, AccountItem>();
    for (const a of accounts) map.set(a.id, a);
    return map;
  }, [accounts]);

  const accountIndex = useMemo(() => buildAccountIndex(accounts), [accounts]);

  const auxByType = useMemo(() => {
    const grouped: Record<string, AuxItem[]> = {
      CUSTOMER: [],
      SUPPLIER: [],
      DEPARTMENT: [],
      PROJECT: [],
      EMPLOYEE: [],
    };
    for (const item of auxItems) {
      if (!grouped[item.aux_type]) grouped[item.aux_type] = [];
      grouped[item.aux_type].push(item);
    }
    return grouped;
  }, [auxItems]);

  const combinedSummaries = useMemo(() => {
    const seen = new Set<string>();
    const list: string[] = [];
    for (const s of localSummaries) {
      const cleaned = s.trim();
      if (cleaned && !seen.has(cleaned)) {
        seen.add(cleaned);
        list.push(cleaned);
      }
    }
    for (const s of suggestions) {
      const cleaned = s.text.trim();
      if (cleaned && !seen.has(cleaned)) {
        seen.add(cleaned);
        list.push(cleaned);
      }
    }
    return list;
  }, [localSummaries, suggestions]);

  const totals = useMemo(() => {
    let dr = BigInt(0);
    let cr = BigInt(0);
    for (const l of lines) {
      dr += toCents(l.debit);
      cr += toCents(l.credit);
    }
    const diff = dr - cr;
    return {
      debit: dr,
      credit: cr,
      diff,
      balanced: dr > BigInt(0) && diff === BigInt(0),
    };
  }, [lines]);

  const isDisabled = !canWrite || Boolean(readOnlyReason);
  const derivedPeriod = voucherDate ? voucherDate.slice(0, 7) : activeBook?.current_period ?? "";

  const updateLine = (idx: number, patch: Partial<DraftLine>) => {
    setLines((prev) => prev.map((row, i) => (i === idx ? { ...row, ...patch } : row)));
  };

  const handleSummaryChange = (idx: number, value: string) => {
    if (value === ".." && idx > 0) {
      updateLine(idx, { summary: lines[idx - 1].summary });
      return;
    }
    if (value === "//" && idx > 0) {
      updateLine(idx, { summary: lines[0].summary });
      return;
    }
    updateLine(idx, { summary: value });
  };

  const selectAccount = (idx: number, acct: AccountItem) => {
    setLines((prev) =>
      prev.map((row, i) => {
        if (i !== idx) return row;
        const allowed = new Set(acct.aux_types);
        const keptAux: Record<string, string> = {};
        for (const [k, v] of Object.entries(row.auxItems)) {
          if (allowed.has(k as AuxType)) keptAux[k] = v;
        }
        return {
          ...row,
          accountId: acct.id,
          accountQuery: `${acct.code} ${acct.name}`,
          auxItems: keptAux,
        };
      }),
    );
    setActiveAccountRow(null);
    setAccountCursor(0);
    const targetSide = acct.normal_balance === "CREDIT" ? "credit" : "debit";
    focusCell(`${idx}:${targetSide}`);
  };

  const handleAmountChange = (idx: number, side: "debit" | "credit", value: string) => {
    if (value && !/^\d*(\.\d{0,2})?$/.test(value)) return;
    if (side === "debit") {
      updateLine(idx, { debit: value, credit: value ? "" : lines[idx].credit });
    } else {
      updateLine(idx, { credit: value, debit: value ? "" : lines[idx].debit });
    }
  };

  const autoBalanceRow = (idx: number) => {
    let otherDr = BigInt(0);
    let otherCr = BigInt(0);
    lines.forEach((l, i) => {
      if (i === idx) return;
      otherDr += toCents(l.debit);
      otherCr += toCents(l.credit);
    });
    const diff = otherDr - otherCr;
    if (diff > BigInt(0)) {
      updateLine(idx, { debit: "", credit: centsToInput(diff) });
      focusCell(`${idx}:credit`);
    } else if (diff < BigInt(0)) {
      updateLine(idx, { debit: centsToInput(-diff), credit: "" });
      focusCell(`${idx}:debit`);
    }
  };

  const handleAmountKeyDown = (
    e: KeyboardEvent<HTMLInputElement>,
    idx: number,
    side: "debit" | "credit",
  ) => {
    if (e.key === "=" || e.key === " ") {
      e.preventDefault();
      autoBalanceRow(idx);
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      if (side === "debit" && !lines[idx].debit && !lines[idx].credit) {
        focusCell(`${idx}:credit`);
        return;
      }
      if (idx === lines.length - 1) {
        setLines((prev) => [...prev, makeEmptyLine(prev.length)]);
      }
      focusCell(`${idx + 1}:summary`);
    }
  };

  const addLine = useCallback(() => {
    setLines((prev) => [...prev, makeEmptyLine(prev.length)]);
  }, []);

  const removeLine = (idx: number) => {
    setLines((prev) => {
      if (prev.length <= 2) return prev;
      return prev.filter((_, i) => i !== idx);
    });
  };

  const rememberSummaries = (texts: string[]) => {
    if (typeof window === "undefined") return;
    const merged = [...texts.map((t) => t.trim()).filter(Boolean), ...localSummaries];
    const dedup = Array.from(new Set(merged)).slice(0, 30);
    setLocalSummaries(dedup);
    window.localStorage.setItem(RECENT_SUMMARIES_KEY, JSON.stringify(dedup));
  };

  const handleSave = useCallback(
    async (saveAndNew: boolean) => {
      if (!activeBook || isDisabled) return;
      setMessage(null);

      const nonEmpty = lines.filter(
        (l) => l.accountId || l.debit.trim() || l.credit.trim() || l.summary.trim(),
      );
      if (nonEmpty.length < 2) {
        setMessage({ type: "err", text: "凭证至少需要两条有效分录" });
        return;
      }

      const payloadLines = [];
      for (let i = 0; i < nonEmpty.length; i += 1) {
        const l = nonEmpty[i];
        if (!l.accountId) {
          setMessage({ type: "err", text: `第 ${i + 1} 行尚未选择末级会计科目` });
          return;
        }
        const dr = toCents(l.debit);
        const cr = toCents(l.credit);
        if (dr === BigInt(0) && cr === BigInt(0)) {
          setMessage({ type: "err", text: `第 ${i + 1} 行借贷金额不能同时为 0` });
          return;
        }
        const acct = accountMap.get(l.accountId);
        const filteredAux: Record<string, string> = {};
        for (const [k, v] of Object.entries(l.auxItems)) {
          if (v) filteredAux[k] = v;
        }
        if (acct && acct.aux_types.length > 0 && Object.keys(filteredAux).length === 0) {
          setMessage({
            type: "err",
            text: `第 ${i + 1} 行科目 ${acct.code} ${acct.name} 需至少选择一项辅助核算`,
          });
          return;
        }
        payloadLines.push({
          account_id: l.accountId,
          summary: l.summary.trim() || nonEmpty[0].summary.trim(),
          debit_amount: dr > BigInt(0) ? centsToInput(dr) : "0.00",
          credit_amount: cr > BigInt(0) ? centsToInput(cr) : "0.00",
          aux_items: filteredAux,
        });
      }

      if (!totals.balanced) {
        setMessage({
          type: "err",
          text: `借贷不平衡，当前差额 ${formatCents(totals.diff)}（可按 = 或 Space 一键找平）`,
        });
        return;
      }

      setSaving(true);
      try {
        const body = {
          voucher_date: voucherDate,
          period: derivedPeriod,
          voucher_word: voucherWord,
          summary: payloadLines[0].summary,
          attachment_count: Math.max(0, Number.parseInt(attachmentCount || "0", 10) || 0),
          lines: payloadLines,
        };

        if (mode === "create") {
          const created = await apiRequest<VoucherDetail>(`/books/${activeBook.id}/vouchers`, {
            method: "POST",
            idempotencyKey: createIdempotencyKey(),
            body,
          });
          rememberSummaries(payloadLines.map((l) => l.summary));
          if (saveAndNew) {
            setLines([makeEmptyLine(0), makeEmptyLine(1), makeEmptyLine(2), makeEmptyLine(3)]);
            setAttachmentCount("0");
            setMessage({
              type: "ok",
              text: `凭证 ${created.voucher_no_display} 已保存为草稿，请继续录入下一张！`,
            });
            focusCell("0:summary");
          } else {
            router.push(`/vouchers?period=${encodeURIComponent(created.period)}`);
          }
        } else if (voucherId) {
          const updated = await apiRequest<VoucherDetail>(
            `/books/${activeBook.id}/vouchers/${voucherId}`,
            { method: "PUT", body },
          );
          rememberSummaries(payloadLines.map((l) => l.summary));
          setVoucherNoDisplay(updated.voucher_no_display);
          setMessage({
            type: "ok",
            text: `凭证 ${updated.voucher_no_display} 已更新保存`,
          });
        }
      } catch (err) {
        setMessage({
          type: "err",
          text: err instanceof ApiError ? err.message : "保存凭证失败",
        });
      } finally {
        setSaving(false);
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [
      activeBook,
      isDisabled,
      lines,
      accountMap,
      totals,
      voucherDate,
      derivedPeriod,
      voucherWord,
      attachmentCount,
      mode,
      voucherId,
      router,
    ],
  );

  useEffect(() => {
    const onGlobalKey = (e: globalThis.KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        void handleSave(false);
      } else if (e.altKey && e.key.toLowerCase() === "n") {
        e.preventDefault();
        addLine();
      }
    };
    window.addEventListener("keydown", onGlobalKey);
    return () => window.removeEventListener("keydown", onGlobalKey);
  }, [handleSave, addLine]);

  const handleUploadAttachment = async (file: File | undefined) => {
    if (!file || !activeBook || !voucherId) return;
    setUploading(true);
    setMessage(null);
    try {
      const formData = new FormData();
      formData.append("file", file);
      const att = await apiUploadFile<VoucherAttachmentItem>(
        `/books/${activeBook.id}/vouchers/${voucherId}/attachments`,
        formData,
      );
      setAttachments((prev) => [...prev, att]);
      setAttachmentCount((prev) => String((Number.parseInt(prev || "0", 10) || 0) + 1));
      setMessage({ type: "ok", text: `附件 ${att.file_name} 上传成功` });
    } catch (err) {
      setMessage({
        type: "err",
        text: err instanceof ApiError ? err.message : "上传附件失败",
      });
    } finally {
      setUploading(false);
    }
  };

  const handleDownloadAttachment = async (att: VoucherAttachmentItem) => {
    if (!activeBook || !voucherId) return;
    try {
      const { blob } = await apiFetchBlob(
        `/books/${activeBook.id}/vouchers/${voucherId}/attachments/${att.id}/download`,
      );
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = att.file_name;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setMessage({
        type: "err",
        text: err instanceof ApiError ? err.message : "下载附件失败",
      });
    }
  };

  const handleDeleteAttachment = async (att: VoucherAttachmentItem) => {
    if (!activeBook || !voucherId) return;
    try {
      await apiRequest(`/books/${activeBook.id}/vouchers/${voucherId}/attachments/${att.id}`, {
        method: "DELETE",
      });
      setAttachments((prev) => prev.filter((item) => item.id !== att.id));
      setAttachmentCount((prev) =>
        String(Math.max(0, (Number.parseInt(prev || "0", 10) || 0) - 1)),
      );
      setMessage({ type: "ok", text: `附件 ${att.file_name} 已删除` });
    } catch (err) {
      setMessage({
        type: "err",
        text: err instanceof ApiError ? err.message : "删除附件失败",
      });
    }
  };

  const handleQuickCreateAux = async () => {
    if (!activeBook || !quickAuxModal || !quickAuxCode.trim() || !quickAuxName.trim()) return;
    setQuickAuxSaving(true);
    try {
      const created = await apiRequest<AuxItem>(`/books/${activeBook.id}/aux-items`, {
        method: "POST",
        body: {
          aux_type: quickAuxModal.auxType,
          code: quickAuxCode.trim(),
          name: quickAuxName.trim(),
        },
      });
      setAuxItems((prev) => [...prev, created]);
      setLines((prev) =>
        prev.map((row, idx) =>
          idx === quickAuxModal.rowIdx
            ? {
                ...row,
                auxItems: { ...row.auxItems, [quickAuxModal.auxType]: created.id },
              }
            : row,
        ),
      );
      setQuickAuxModal(null);
      setQuickAuxCode("");
      setQuickAuxName("");
    } catch (err) {
      setMessage({
        type: "err",
        text: err instanceof ApiError ? err.message : "快速新建辅助核算失败",
      });
    } finally {
      setQuickAuxSaving(false);
    }
  };

  if (!activeBook) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 bg-white p-12 text-center">
        <div className="text-sm font-medium text-slate-700">请先创建或选择企业账套</div>
        <Link
          href="/setup"
          className="mt-4 inline-flex items-center rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-700"
        >
          前往建账向导
        </Link>
      </div>
    );
  }

  return (
    <div className="space-y-4 pb-24">
      {/* 顶部标题与操作栏 */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Link
            href="/vouchers"
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-600 hover:bg-slate-50"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            返回列表
          </Link>
          <div>
            <h1 className="text-lg font-semibold text-slate-900">
              {mode === "create"
                ? "录入记账凭证"
                : `编辑凭证 ${voucherNoDisplay ?? ""}`}
            </h1>
            <p className="text-[11px] text-slate-500">
              键盘流快捷键：拼音/编码搜索科目 · 摘要输 <kbd className="rounded border bg-slate-100 px-1 font-mono">..</kbd> 复制上行 / <kbd className="rounded border bg-slate-100 px-1 font-mono">//</kbd> 复制首行 · 金额按 <kbd className="rounded border bg-slate-100 px-1 font-mono">=</kbd> 或 <kbd className="rounded border bg-slate-100 px-1 font-mono">Space</kbd> 自动找平 · <kbd className="rounded border bg-slate-100 px-1 font-mono">Ctrl+S</kbd> 保存
            </p>
          </div>
        </div>
        {!isDisabled && (
          <button
            type="button"
            onClick={addLine}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <Plus className="h-3.5 w-3.5" />
            增行 (Alt+N)
          </button>
        )}
      </div>

      {readOnlyReason && (
        <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-800">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{readOnlyReason}</span>
        </div>
      )}

      {message && (
        <div
          className={`flex items-center gap-2 rounded-lg border px-4 py-2.5 text-xs ${
            message.type === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-800"
              : "border-rose-200 bg-rose-50 text-rose-700"
          }`}
        >
          {message.type === "ok" ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <AlertCircle className="h-4 w-4 shrink-0" />
          )}
          <span>{message.text}</span>
        </div>
      )}

      {/* 凭证头 + 分录网格 */}
      <div className="rounded-xl border border-slate-200 bg-white">
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 bg-slate-50/70 px-5 py-3">
          <div className="flex flex-wrap items-center gap-4 text-xs">
            <label className="flex items-center gap-1.5">
              <span className="text-slate-500">凭证字</span>
              <select
                disabled={isDisabled}
                value={voucherWord}
                onChange={(e) => setVoucherWord(e.target.value)}
                className="rounded border border-slate-300 bg-white px-2 py-1 text-xs font-medium disabled:bg-slate-100"
              >
                {VOUCHER_WORDS.map((w) => (
                  <option key={w} value={w}>
                    {w}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex items-center gap-1.5">
              <span className="text-slate-500">记账日期</span>
              <input
                type="date"
                disabled={isDisabled}
                value={voucherDate}
                onChange={(e) => setVoucherDate(e.target.value)}
                className="num rounded border border-slate-300 bg-white px-2.5 py-1 text-xs disabled:bg-slate-100"
              />
            </label>
            <span className="rounded bg-slate-200/70 px-2 py-0.5 text-[11px] font-medium text-slate-700">
              期间 <span className="num font-mono">{derivedPeriod}</span>
            </span>
          </div>
          <label className="flex items-center gap-1.5 text-xs">
            <span className="text-slate-500">附单据</span>
            <input
              type="number"
              min={0}
              disabled={isDisabled}
              value={attachmentCount}
              onChange={(e) => setAttachmentCount(e.target.value)}
              className="num w-16 rounded border border-slate-300 bg-white px-2 py-1 text-right text-xs disabled:bg-slate-100"
            />
            <span className="text-slate-500">张</span>
          </label>
        </div>

        <div className="overflow-visible">
          <table className="w-full border-collapse text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                <th className="w-10 px-2 py-2.5 text-center font-medium">#</th>
                <th className="w-[26%] px-3 py-2.5 text-left font-medium">摘要</th>
                <th className="px-3 py-2.5 text-left font-medium">会计科目（支持拼音/编码）</th>
                <th className="w-40 px-3 py-2.5 text-right font-medium">借方金额（元）</th>
                <th className="w-40 px-3 py-2.5 text-right font-medium">贷方金额（元）</th>
                <th className="w-12 px-2 py-2.5 text-center font-medium">删</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr>
                  <td colSpan={6} className="px-4 py-12 text-center text-slate-400">
                    正在加载科目与辅助核算档案…
                  </td>
                </tr>
              ) : (
                lines.map((row, idx) => {
                  const selectedAcct = row.accountId ? accountMap.get(row.accountId) : undefined;
                  const summaryMatches =
                    activeSummaryRow === idx
                      ? combinedSummaries
                          .filter(
                            (s) =>
                              !row.summary.trim() ||
                              s.toLowerCase().includes(row.summary.trim().toLowerCase()),
                          )
                          .slice(0, 8)
                      : [];
                  const accountMatches =
                    activeAccountRow === idx
                      ? searchIndexedAccounts(accountIndex, row.accountQuery, 12)
                      : [];

                  return (
                    <tr key={row.key} className="align-top hover:bg-slate-50/60">
                      <td className="num px-2 py-2.5 text-center text-slate-400">{idx + 1}</td>

                      {/* 摘要格 */}
                      <td className="relative px-2 py-1.5">
                        <input
                          ref={(el) => setCellRef(`${idx}:summary`, el)}
                          type="text"
                          disabled={isDisabled}
                          data-testid={`voucher-line-${idx}-summary`}
                          value={row.summary}
                          onFocus={() => setActiveSummaryRow(idx)}
                          onBlur={() => setTimeout(() => setActiveSummaryRow(null), 150)}
                          onChange={(e) => handleSummaryChange(idx, e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault();
                              setActiveSummaryRow(null);
                              focusCell(`${idx}:account`);
                            }
                          }}
                          placeholder={idx === 0 ? "输入摘要或选常用词" : ".. 复制上行 / // 首行"}
                          className="w-full rounded border border-slate-200 bg-white px-2.5 py-1.5 text-xs focus:border-teal-600 focus:outline-none disabled:bg-slate-100"
                        />
                        {summaryMatches.length > 0 && !isDisabled && (
                          <div className="absolute left-2 right-2 top-full z-30 mt-0.5 max-h-48 overflow-y-auto rounded-lg border border-slate-200 bg-white p-1 shadow-lg">
                            {summaryMatches.map((textVal) => (
                              <button
                                key={textVal}
                                type="button"
                                onMouseDown={(e) => {
                                  e.preventDefault();
                                  updateLine(idx, { summary: textVal });
                                  setActiveSummaryRow(null);
                                  focusCell(`${idx}:account`);
                                }}
                                className="block w-full rounded px-2.5 py-1.5 text-left text-xs text-slate-700 hover:bg-emerald-50 hover:text-emerald-900"
                              >
                                {textVal}
                              </button>
                            ))}
                          </div>
                        )}
                      </td>

                      {/* 会计科目 + 辅助核算内联选择 */}
                      <td className="relative px-2 py-1.5">
                        <input
                          ref={(el) => setCellRef(`${idx}:account`, el)}
                          type="text"
                          disabled={isDisabled}
                          data-testid={`voucher-line-${idx}-account`}
                          value={row.accountQuery}
                          onFocus={() => {
                            setActiveAccountRow(idx);
                            setAccountCursor(0);
                          }}
                          onBlur={() => setTimeout(() => setActiveAccountRow(null), 160)}
                          onChange={(e) => {
                            updateLine(idx, { accountQuery: e.target.value, accountId: "" });
                            setActiveAccountRow(idx);
                            setAccountCursor(0);
                          }}
                          onKeyDown={(e) => {
                            if (e.key === "ArrowDown") {
                              e.preventDefault();
                              setActiveAccountRow(idx);
                              setAccountCursor((c) =>
                                Math.min(c + 1, Math.max(0, accountMatches.length - 1)),
                              );
                            } else if (e.key === "ArrowUp") {
                              e.preventDefault();
                              setAccountCursor((c) => Math.max(0, c - 1));
                            } else if (e.key === "Enter") {
                              e.preventDefault();
                              if (accountMatches.length > 0) {
                                selectAccount(idx, accountMatches[accountCursor] ?? accountMatches[0]);
                              } else {
                                focusCell(`${idx}:debit`);
                              }
                            } else if (e.key === "Escape") {
                              setActiveAccountRow(null);
                            }
                          }}
                          placeholder="输入编码/名称/拼音首字母（如 zyywsr）"
                          className={`w-full rounded border px-2.5 py-1.5 text-xs focus:outline-none disabled:bg-slate-100 ${
                            row.accountId
                              ? "border-emerald-300 bg-emerald-50/30 font-medium text-slate-900 focus:border-teal-600"
                              : "border-slate-200 bg-white focus:border-teal-600"
                          }`}
                        />

                        {activeAccountRow === idx && !isDisabled && (
                          <div className="absolute left-2 right-2 top-[34px] z-30 mt-0.5 max-h-60 overflow-y-auto rounded-lg border border-slate-200 bg-white p-1 shadow-xl">
                            {accountMatches.length === 0 ? (
                              <div className="px-3 py-2 text-center text-[11px] text-slate-400">
                                无匹配的启用末级科目
                              </div>
                            ) : (
                              accountMatches.map((acct, mIdx) => (
                                <button
                                  key={acct.id}
                                  type="button"
                                  data-testid={`account-option-${acct.code}`}
                                  onMouseDown={(e) => {
                                    e.preventDefault();
                                    selectAccount(idx, acct);
                                  }}
                                  className={`flex w-full items-center justify-between rounded px-2.5 py-1.5 text-left text-xs ${
                                    mIdx === accountCursor
                                      ? "bg-emerald-100 text-emerald-950"
                                      : "text-slate-700 hover:bg-slate-50"
                                  }`}
                                >
                                  <span>
                                    <span className="num mr-2 font-mono text-slate-500">
                                      {acct.code}
                                    </span>
                                    <span className="font-medium">{acct.name}</span>
                                  </span>
                                  <span className="text-[10px] text-slate-400">
                                    {acct.normal_balance === "DEBIT" ? "借" : "贷"}
                                    {acct.aux_types.length > 0
                                      ? ` · ${acct.aux_types.map((t) => AUX_LABELS[t]).join("/")}`
                                      : ""}
                                  </span>
                                </button>
                              ))
                            )}
                          </div>
                        )}

                        {selectedAcct && selectedAcct.aux_types.length > 0 && (
                          <div className="mt-1.5 flex flex-wrap items-center gap-2">
                            {selectedAcct.aux_types.map((auxType) => {
                              const opts = auxByType[auxType] ?? [];
                              return (
                                <div key={auxType} className="flex items-center gap-1">
                                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">
                                    {AUX_LABELS[auxType]}
                                  </span>
                                  <select
                                    disabled={isDisabled}
                                    data-testid={`voucher-line-${idx}-aux-${auxType}`}
                                    value={row.auxItems[auxType] ?? ""}
                                    onChange={(e) =>
                                      updateLine(idx, {
                                        auxItems: {
                                          ...row.auxItems,
                                          [auxType]: e.target.value,
                                        },
                                      })
                                    }
                                    className="max-w-[140px] rounded border border-slate-200 bg-white px-1.5 py-0.5 text-[11px] disabled:bg-slate-100"
                                  >
                                    <option value="">请选择</option>
                                    {opts.map((item) => (
                                      <option key={item.id} value={item.id}>
                                        {item.code} {item.name}
                                      </option>
                                    ))}
                                  </select>
                                  {!isDisabled && (
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setQuickAuxModal({ rowIdx: idx, auxType });
                                        setQuickAuxCode("");
                                        setQuickAuxName("");
                                      }}
                                      className="rounded px-1 text-[10px] text-teal-700 hover:bg-teal-50"
                                      title={`快速新建${AUX_LABELS[auxType]}`}
                                    >
                                      +新建
                                    </button>
                                  )}
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </td>

                      {/* 借方金额 */}
                      <td className="px-2 py-1.5">
                        <input
                          ref={(el) => setCellRef(`${idx}:debit`, el)}
                          type="text"
                          inputMode="decimal"
                          disabled={isDisabled}
                          data-testid={`voucher-line-${idx}-debit`}
                          value={row.debit}
                          onChange={(e) => handleAmountChange(idx, "debit", e.target.value)}
                          onKeyDown={(e) => handleAmountKeyDown(e, idx, "debit")}
                          placeholder="0.00"
                          className="num w-full rounded border border-slate-200 bg-white px-2.5 py-1.5 text-right font-mono text-xs focus:border-teal-600 focus:outline-none disabled:bg-slate-100"
                        />
                      </td>

                      {/* 贷方金额 */}
                      <td className="px-2 py-1.5">
                        <input
                          ref={(el) => setCellRef(`${idx}:credit`, el)}
                          type="text"
                          inputMode="decimal"
                          disabled={isDisabled}
                          data-testid={`voucher-line-${idx}-credit`}
                          value={row.credit}
                          onChange={(e) => handleAmountChange(idx, "credit", e.target.value)}
                          onKeyDown={(e) => handleAmountKeyDown(e, idx, "credit")}
                          placeholder="0.00"
                          className="num w-full rounded border border-slate-200 bg-white px-2.5 py-1.5 text-right font-mono text-xs focus:border-teal-600 focus:outline-none disabled:bg-slate-100"
                        />
                      </td>

                      <td className="px-2 py-2.5 text-center">
                        {!isDisabled && (
                          <button
                            type="button"
                            onClick={() => removeLine(idx)}
                            disabled={lines.length <= 2}
                            className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-30"
                            title="删除此行"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* 编辑草稿时的附件区 */}
      {mode === "edit" && voucherId && (
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-xs font-semibold text-slate-800">
              <Paperclip className="h-4 w-4 text-teal-600" />
              <span>凭证附件（{attachments.length}）</span>
            </div>
            {!isDisabled && (
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100">
                <Upload className="h-3.5 w-3.5" />
                {uploading ? "上传中…" : "上传原件"}
                <input
                  type="file"
                  className="hidden"
                  disabled={uploading}
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    void handleUploadAttachment(f);
                    e.target.value = "";
                  }}
                />
              </label>
            )}
          </div>
          {attachments.length === 0 ? (
            <div className="mt-2 text-xs text-slate-400">暂无附件（支持 PDF / 图片 / XML / OFD / Excel）</div>
          ) : (
            <div className="mt-2 divide-y divide-slate-100">
              {attachments.map((att) => (
                <div key={att.id} className="flex items-center justify-between py-2 text-xs">
                  <div className="min-w-0 truncate text-slate-700">
                    {att.file_name}{" "}
                    <span className="num text-slate-400">({formatFileSize(att.file_size)})</span>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void handleDownloadAttachment(att)}
                      className="inline-flex items-center gap-1 text-teal-700 hover:underline"
                    >
                      <Download className="h-3.5 w-3.5" />
                      下载
                    </button>
                    {!isDisabled && (
                      <button
                        type="button"
                        onClick={() => void handleDeleteAttachment(att)}
                        className="text-rose-600 hover:underline"
                      >
                        删除
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* 吸底 TotalLines 合计与保存操作条 */}
      <div className="sticky bottom-3 z-20 flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white/95 px-5 py-3 shadow-lg backdrop-blur">
        <div className="flex flex-wrap items-center gap-5 text-xs">
          <div>
            <div className="text-[10px] text-slate-400">人民币大写</div>
            <div className="max-w-[260px] truncate text-xs font-semibold text-slate-800">
              {totals.balanced
                ? centsToChineseUpper(totals.debit)
                : totals.debit > BigInt(0) || totals.credit > BigInt(0)
                  ? "借贷未平衡"
                  : "零元整"}
            </div>
          </div>
          <div>
            <div className="text-[10px] text-slate-400">借方合计</div>
            <div className="num text-base font-semibold text-slate-900">
              {formatCents(totals.debit)}
            </div>
          </div>
          <div>
            <div className="text-[10px] text-slate-400">贷方合计</div>
            <div className="num text-base font-semibold text-slate-900">
              {formatCents(totals.credit)}
            </div>
          </div>
          <div>
            <div className="text-[10px] text-slate-400">差额</div>
            <div
              className={`num text-base font-semibold ${
                totals.balanced ? "text-emerald-700" : "text-rose-600"
              }`}
            >
              {formatCents(totals.diff)}
            </div>
          </div>
          {totals.balanced ? (
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700 ring-1 ring-emerald-600/20">
              <CheckCircle2 className="h-3 w-3" />
              借贷已平衡
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2.5 py-0.5 text-[11px] font-medium text-rose-700 ring-1 ring-rose-600/20">
              <AlertCircle className="h-3 w-3" />
              待找平
            </span>
          )}
        </div>

        {!isDisabled && (
          <div className="flex items-center gap-2">
            {mode === "create" && (
              <button
                type="button"
                disabled={saving}
                onClick={() => void handleSave(true)}
                className="rounded-lg border border-emerald-600 px-3.5 py-2 text-xs font-medium text-emerald-700 hover:bg-emerald-50 disabled:opacity-60"
              >
                保存并新增
              </button>
            )}
            <button
              type="button"
              disabled={saving}
              onClick={() => void handleSave(false)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-60"
            >
              <Save className="h-3.5 w-3.5" />
              {saving ? "保存中…" : "保存草稿"}
            </button>
          </div>
        )}
      </div>

      {/* 快速新建辅助核算浮层 */}
      {quickAuxModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div
            className="fixed inset-0 bg-slate-900/40"
            onClick={() => setQuickAuxModal(null)}
            aria-hidden="true"
          />
          <div className="relative z-10 w-full max-w-sm rounded-xl border border-slate-200 bg-white p-5 shadow-2xl">
            <h3 className="text-sm font-semibold text-slate-900">
              快速新建{AUX_LABELS[quickAuxModal.auxType]}档案
            </h3>
            <div className="mt-3 space-y-3 text-xs">
              <div>
                <label className="mb-1 block text-slate-600">编码</label>
                <input
                  autoFocus
                  value={quickAuxCode}
                  onChange={(e) => setQuickAuxCode(e.target.value)}
                  placeholder="例如：C002"
                  className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono"
                />
              </div>
              <div>
                <label className="mb-1 block text-slate-600">名称</label>
                <input
                  value={quickAuxName}
                  onChange={(e) => setQuickAuxName(e.target.value)}
                  placeholder={`输入${AUX_LABELS[quickAuxModal.auxType]}名称`}
                  className="w-full rounded border border-slate-300 px-2.5 py-1.5"
                />
              </div>
            </div>
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setQuickAuxModal(null)}
                className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-50"
              >
                取消
              </button>
              <button
                type="button"
                disabled={quickAuxSaving}
                onClick={() => void handleQuickCreateAux()}
                className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-60"
              >
                创建并选中
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
