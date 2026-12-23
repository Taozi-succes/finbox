"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, ChevronDown, ChevronUp, Plus, Trash2, Upload } from "lucide-react";
import { Drawer } from "@/components/Drawer";
import { useToast } from "@/components/ToastProvider";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/select";
import {
  ApiError,
  apiRequest,
  apiUploadFile,
  createIdempotencyKey,
  type AuxItem,
  type BookTaxProfile,
  type ContractDetailResponse,
  type ContractDirection,
  type ContractExtractResponse,
  type ContractStampDutyItemCode,
} from "@/lib/api";
import {
  addCalendarMonthsEnd,
  buildPresetMilestones,
  estimateStampDutyCents,
  inferStampDutyCode,
  plannedCentsToRatioStr,
  ratioToPlannedCents,
  recalcMilestonesForTotal,
  splitTaxFromTotal,
  type MilestoneDraftRow,
  type MilestonePresetKey,
} from "@/lib/contract-calc";
import { centsToInput, formatCents, toCents } from "@/lib/money";

const STAMP_ITEM_OPTIONS: Array<{ code: ContractStampDutyItemCode; label: string }> = [
  { code: "NONE", label: "非应税合同 / 暂不计税" },
  { code: "TECH_CONTRACT", label: "技术合同（0.03%）" },
  { code: "PROCESSING", label: "承揽合同（0.03%）" },
  { code: "SALES_PURCHASE", label: "买卖合同（0.03%）" },
  { code: "LEASE_CONTRACT", label: "租赁合同（0.10%）" },
  { code: "LOAN_CONTRACT", label: "借款合同（0.005%）" },
];

const TERM_SHORTCUTS: Array<{ label: string; months: number }> = [
  { label: "1月", months: 1 },
  { label: "1季", months: 3 },
  { label: "半年", months: 6 },
  { label: "1年", months: 12 },
];

const PRESET_SHORTCUTS: Array<{ key: MilestonePresetKey; label: string }> = [
  { key: "FULL", label: "全款" },
  { key: "50_50", label: "50-50" },
  { key: "30_70", label: "30-70" },
  { key: "30_50_20", label: "30-50-20" },
  { key: "QUARTERLY", label: "按季" },
  { key: "MONTHLY", label: "按月" },
];

export function ContractCreateDrawer({
  open,
  bookId,
  defaultPeriod,
  taxpayerType,
  canVoucher,
  autoTriggerUpload,
  onClose,
  onCreated,
}: {
  open: boolean;
  bookId: string;
  defaultPeriod: string;
  taxpayerType?: string;
  canVoucher: boolean;
  autoTriggerUpload?: boolean;
  onClose: () => void;
  onCreated: (detail: ContractDetailResponse) => void;
}) {
  const toastApi = useToast();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [busy, setBusy] = useState(false);
  const [extracting, setExtracting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploadedFile, setUploadedFile] = useState<File | null>(null);
  const [extractInfo, setExtractInfo] = useState<ContractExtractResponse | null>(null);
  const [riskExpanded, setRiskExpanded] = useState(true);

  const [auxItems, setAuxItems] = useState<AuxItem[]>([]);
  const [reductionEligible, setReductionEligible] = useState(taxpayerType === "SMALL_SCALE");
  const [partyOpen, setPartyOpen] = useState(false);

  const [exclManual, setExclManual] = useState(false);
  const [stampManual, setStampManual] = useState(false);
  const [startManual, setStartManual] = useState(false);

  const [form, setForm] = useState({
    title: "",
    contract_no: "",
    direction: "SALES" as ContractDirection,
    counterparty_name: "",
    counterparty_tax_no: "",
    sign_date: `${defaultPeriod}-15`,
    start_date: `${defaultPeriod}-15`,
    end_date: "",
    total_amount: "",
    tax_rate: "",
    amount_excl_tax: "",
    stamp_duty_item_code: "TECH_CONTRACT" as ContractStampDutyItemCode,
    record_stamp_duty: canVoucher,
    remark: "",
  });
  const [milestones, setMilestones] = useState<MilestoneDraftRow[]>([]);

  useEffect(() => {
    if (!open) return;
    const defaultDate = `${defaultPeriod}-15`;
    setError(null);
    setUploadedFile(null);
    setExtractInfo(null);
    setExclManual(false);
    setStampManual(false);
    setStartManual(false);
    setPartyOpen(false);
    setReductionEligible(taxpayerType === "SMALL_SCALE");
    setForm({
      title: "",
      contract_no: "",
      direction: "SALES",
      counterparty_name: "",
      counterparty_tax_no: "",
      sign_date: defaultDate,
      start_date: defaultDate,
      end_date: "",
      total_amount: "",
      tax_rate: "",
      amount_excl_tax: "",
      stamp_duty_item_code: "TECH_CONTRACT",
      record_stamp_duty: canVoucher,
      remark: "",
    });
    setMilestones([]);

    let cancelled = false;
    void Promise.all([
      apiRequest<AuxItem[]>(`/books/${bookId}/aux-items`).catch(() => [] as AuxItem[]),
      apiRequest<BookTaxProfile>(`/books/${bookId}/tax/profile`).catch(() => null),
    ]).then(([aux, profile]) => {
      if (cancelled) return;
      setAuxItems(aux);
      if (profile) {
        setReductionEligible(profile.surtax_reduction_eligible);
      }
    });

    if (autoTriggerUpload) {
      setTimeout(() => fileInputRef.current?.click(), 80);
    }
    return () => {
      cancelled = true;
    };
  }, [open, bookId, defaultPeriod, taxpayerType, canVoucher, autoTriggerUpload]);

  const totalCents = toCents(form.total_amount);
  const exclCents = useMemo(() => {
    if (totalCents <= BigInt(0)) return BigInt(0);
    if (exclManual && form.amount_excl_tax.trim()) {
      const manual = toCents(form.amount_excl_tax);
      return manual <= totalCents ? manual : totalCents;
    }
    return splitTaxFromTotal(totalCents, form.tax_rate).exclCents;
  }, [totalCents, exclManual, form.amount_excl_tax, form.tax_rate]);

  const taxCents = totalCents > exclCents ? totalCents - exclCents : BigInt(0);

  const stampPreview = useMemo(
    () => estimateStampDutyCents(exclCents, form.stamp_duty_item_code, reductionEligible),
    [exclCents, form.stamp_duty_item_code, reductionEligible],
  );

  const partyCandidates = useMemo(() => {
    const wantType = form.direction === "SALES" ? "CUSTOMER" : "SUPPLIER";
    const kw = form.counterparty_name.trim().toLowerCase();
    return auxItems
      .filter((a) => a.is_active && a.aux_type === wantType)
      .filter((a) => !kw || a.name.toLowerCase().includes(kw))
      .slice(0, 6);
  }, [auxItems, form.direction, form.counterparty_name]);

  const allocatedCents = useMemo(
    () => milestones.reduce((acc, m) => acc + toCents(m.planned_amount), BigInt(0)),
    [milestones],
  );
  const remainingCents = totalCents - allocatedCents;

  const applyTotalChange = (nextTotal: string) => {
    const nextTotalCents = toCents(nextTotal);
    setForm((prev) => {
      let nextExcl = prev.amount_excl_tax;
      if (!exclManual) {
        nextExcl =
          nextTotalCents > BigInt(0) && prev.tax_rate
            ? centsToInput(splitTaxFromTotal(nextTotalCents, prev.tax_rate).exclCents)
            : nextTotalCents > BigInt(0)
              ? centsToInput(nextTotalCents)
              : "";
      }
      return { ...prev, total_amount: nextTotal, amount_excl_tax: nextExcl };
    });
    if (nextTotalCents > BigInt(0)) {
      setMilestones((prev) => recalcMilestonesForTotal(prev, nextTotalCents));
    }
  };

  const applyTaxRateChange = (nextRate: string) => {
    setExclManual(false);
    setForm((prev) => {
      const tc = toCents(prev.total_amount);
      const nextExcl =
        tc > BigInt(0)
          ? centsToInput(splitTaxFromTotal(tc, nextRate).exclCents)
          : "";
      return { ...prev, tax_rate: nextRate, amount_excl_tax: nextExcl };
    });
  };

  const applyExclChange = (nextExcl: string) => {
    const trimmed = nextExcl.trim();
    if (!trimmed) {
      setExclManual(false);
      setForm((prev) => {
        const tc = toCents(prev.total_amount);
        const autoExcl =
          tc > BigInt(0) ? centsToInput(splitTaxFromTotal(tc, prev.tax_rate).exclCents) : "";
        return { ...prev, amount_excl_tax: autoExcl };
      });
      return;
    }
    setExclManual(true);
    setForm((prev) => ({ ...prev, amount_excl_tax: nextExcl }));
  };

  const handleTitleChange = (nextTitle: string) => {
    const inferred = !stampManual ? inferStampDutyCode(nextTitle) : null;
    setForm((prev) => {
      if (!inferred) return { ...prev, title: nextTitle };
      return {
        ...prev,
        title: nextTitle,
        stamp_duty_item_code: inferred,
        record_stamp_duty: canVoucher && inferred !== "NONE",
      };
    });
  };

  const handlePartyChange = (nextName: string) => {
    const wantType = form.direction === "SALES" ? "CUSTOMER" : "SUPPLIER";
    const exact = auxItems.find(
      (a) => a.is_active && a.aux_type === wantType && a.name === nextName.trim(),
    );
    setForm((prev) => ({
      ...prev,
      counterparty_name: nextName,
      counterparty_tax_no:
        exact && !prev.counterparty_tax_no.trim() && exact.tax_no
          ? exact.tax_no
          : prev.counterparty_tax_no,
    }));
  };

  const applyTermMonths = (months: number) => {
    const base = form.start_date || form.sign_date;
    if (!base) return;
    const endIso = addCalendarMonthsEnd(base, months);
    if (!endIso) return;
    setStartManual(true);
    setForm((prev) => ({ ...prev, start_date: base, end_date: endIso }));
  };

  const applyMilestonePreset = (preset: MilestonePresetKey) => {
    const baseStart = form.start_date || form.sign_date;
    setMilestones(buildPresetMilestones(preset, totalCents, baseStart, form.end_date));
  };

  const handleMilestoneRatioChange = (idx: number, nextRatio: string) => {
    setMilestones((prev) =>
      prev.map((row, i) => {
        if (i !== idx) return row;
        const planned =
          totalCents > BigInt(0) && nextRatio.trim()
            ? centsToInput(ratioToPlannedCents(totalCents, nextRatio))
            : row.planned_amount;
        return { ...row, ratio_pct: nextRatio, planned_amount: planned };
      }),
    );
  };

  const handleMilestoneAmountChange = (idx: number, nextAmt: string) => {
    setMilestones((prev) =>
      prev.map((row, i) => {
        if (i !== idx) return row;
        const amtCents = toCents(nextAmt);
        const ratio =
          totalCents > BigInt(0) && amtCents > BigInt(0)
            ? plannedCentsToRatioStr(amtCents, totalCents)
            : "";
        return { ...row, planned_amount: nextAmt, ratio_pct: ratio };
      }),
    );
  };

  const handleFillRemainder = () => {
    if (remainingCents <= BigInt(0)) return;
    const ratio = totalCents > BigInt(0) ? plannedCentsToRatioStr(remainingCents, totalCents) : "";
    setMilestones((prev) => [
      ...prev,
      {
        name: prev.length === 0 ? "全款" : "尾款",
        ratio_pct: ratio,
        planned_amount: centsToInput(remainingCents),
        due_date: form.end_date || "",
      },
    ]);
  };

  const handleExtractFile = async (file: File) => {
    setUploadedFile(file);
    setExtracting(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await apiUploadFile<ContractExtractResponse>(
        `/books/${bookId}/contracts/extract`,
        fd,
      );
      setExtractInfo(res);
      setRiskExpanded(true);
      setStampManual(true);
      setStartManual(Boolean(res.start_date));
      setExclManual(Boolean(res.amount_excl_tax));
      setForm((prev) => ({
        ...prev,
        title: res.title || prev.title,
        contract_no: res.contract_no || prev.contract_no,
        direction: res.direction || prev.direction,
        counterparty_name: res.counterparty_name || prev.counterparty_name,
        counterparty_tax_no: res.counterparty_tax_no || prev.counterparty_tax_no,
        sign_date: res.sign_date || prev.sign_date,
        start_date: res.start_date || res.sign_date || prev.start_date,
        end_date: res.end_date || prev.end_date,
        total_amount: res.total_amount ?? prev.total_amount,
        tax_rate: res.tax_rate ?? prev.tax_rate,
        amount_excl_tax: res.amount_excl_tax ?? prev.amount_excl_tax,
        stamp_duty_item_code: res.stamp_duty_item_code || prev.stamp_duty_item_code,
        record_stamp_duty: canVoucher && res.stamp_duty_item_code !== "NONE",
      }));
      if (res.milestones.length > 0) {
        setMilestones(
          res.milestones.map((m) => ({
            name: m.name,
            ratio_pct: m.ratio_pct ?? "",
            planned_amount: m.planned_amount,
            due_date: m.due_date ?? "",
          })),
        );
      }
      if (res.warning_message) {
        toastApi.info(res.warning_message);
      } else {
        toastApi.success(res.engine === "LLM" ? "已完成 AI 条款提取" : "已完成条款预提取");
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "合同条款提取失败");
    } finally {
      setExtracting(false);
    }
  };

  const handleSave = async () => {
    if (!form.title.trim() || !form.counterparty_name.trim() || !form.total_amount.trim()) {
      setError("请填写合同名称、对方单位与含税总额");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const created = await apiRequest<ContractDetailResponse>(`/books/${bookId}/contracts`, {
        method: "POST",
        idempotencyKey: createIdempotencyKey(),
        body: {
          title: form.title.trim(),
          contract_no: form.contract_no.trim(),
          direction: form.direction,
          status: "ACTIVE",
          counterparty_name: form.counterparty_name.trim(),
          counterparty_tax_no: form.counterparty_tax_no.trim(),
          sign_date: form.sign_date,
          start_date: form.start_date || null,
          end_date: form.end_date || null,
          total_amount: form.total_amount.trim(),
          tax_rate: form.tax_rate.trim() || null,
          amount_excl_tax: form.amount_excl_tax.trim() || null,
          stamp_duty_item_code: form.stamp_duty_item_code,
          record_stamp_duty:
            canVoucher && form.record_stamp_duty && form.stamp_duty_item_code !== "NONE",
          remark: form.remark.trim(),
          milestones: milestones
            .filter((m) => m.name.trim() && m.planned_amount.trim())
            .map((m, i) => ({
              stage_no: i + 1,
              name: m.name.trim(),
              ratio_pct: m.ratio_pct.trim() || null,
              planned_amount: m.planned_amount.trim(),
              due_date: m.due_date || null,
            })),
          ai_extracted_summary: extractInfo
            ? {
                engine: extractInfo.engine,
                risk_notes: extractInfo.risk_notes,
                excerpt: extractInfo.excerpt,
              }
            : {},
        },
      });

      let finalDetail = created;
      if (uploadedFile) {
        try {
          const fd = new FormData();
          fd.append("file", uploadedFile);
          finalDetail = await apiUploadFile<ContractDetailResponse>(
            `/books/${bookId}/contracts/${created.id}/file`,
            fd,
          );
        } catch {
          toastApi.info("合同已建档，原件归档上传失败，请在详情页补传");
        }
      }
      toastApi.success("合同已保存");
      onCreated(finalDetail);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "保存合同失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title="新建合同"
      widthClass="max-w-2xl"
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            取消
          </Button>
          <Button variant="primary" disabled={busy || extracting} onClick={() => void handleSave()}>
            {busy ? "保存中…" : "保存合同"}
          </Button>
        </>
      }
    >
      <div className="space-y-4 text-xs">
        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            const f = e.dataTransfer.files?.[0];
            if (f) void handleExtractFile(f);
          }}
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-dashed border-[#c7d7cd] bg-[#f4fbf7] px-4 py-3"
        >
          <div className="flex min-w-0 items-center gap-2 text-[#1e2433]">
            <Upload className="h-4 w-4 shrink-0 text-[#168a5a]" />
            <span className="truncate font-medium">
              {uploadedFile
                ? uploadedFile.name
                : "上传 .pdf / .docx / .txt 自动提取条款并归档"}
            </span>
            {extractInfo && (
              <Badge tone={extractInfo.engine === "LLM" ? "success" : "indigo"}>
                {extractInfo.engine === "LLM"
                  ? "AI 提取"
                  : extractInfo.engine === "RULES"
                    ? "规则提取"
                    : "无文字层"}
              </Badge>
            )}
          </div>
          <input
            ref={fileInputRef}
            type="file"
            accept=".pdf,.docx,.txt,.md"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void handleExtractFile(f);
              e.target.value = "";
            }}
          />
          <Button
            size="sm"
            variant="outline"
            disabled={extracting}
            onClick={() => fileInputRef.current?.click()}
          >
            {extracting ? "提取中…" : "选择文件"}
          </Button>
        </div>

        {extractInfo?.warning_message && (
          <Alert tone="warning">{extractInfo.warning_message}</Alert>
        )}

        {extractInfo && extractInfo.risk_notes.length > 0 && (
          <div className="rounded-lg border border-amber-200 bg-amber-50/50 px-3 py-2">
            <button
              type="button"
              onClick={() => setRiskExpanded((v) => !v)}
              className="flex w-full items-center justify-between text-left font-medium text-amber-800"
            >
              <span className="inline-flex items-center gap-1.5">
                <AlertTriangle className="h-3.5 w-3.5" />
                提取风险提示（{extractInfo.risk_notes.length}）
              </span>
              {riskExpanded ? (
                <ChevronUp className="h-3.5 w-3.5" />
              ) : (
                <ChevronDown className="h-3.5 w-3.5" />
              )}
            </button>
            {riskExpanded && (
              <ul className="mt-1.5 list-disc space-y-1 pl-5 text-[11px] text-amber-900">
                {extractInfo.risk_notes.map((n, i) => (
                  <li key={i}>{n}</li>
                ))}
              </ul>
            )}
          </div>
        )}

        {error && <Alert tone="danger">{error}</Alert>}

        <div className="grid grid-cols-3 gap-3">
          <div>
            <label className="mb-1 block font-medium text-[#525b73]">合同类型</label>
            <NativeSelect
              value={form.direction}
              onChange={(e) =>
                setForm((p) => ({ ...p, direction: e.target.value as ContractDirection }))
              }
              className="h-[38px] w-full text-sm"
            >
              <option value="SALES">销售合同（收款）</option>
              <option value="PURCHASE">采购合同（付款）</option>
            </NativeSelect>
          </div>
          <div className="col-span-2">
            <label className="mb-1 block font-medium text-[#525b73]">合同名称</label>
            <Input
              value={form.title}
              onChange={(e) => handleTitleChange(e.target.value)}
              placeholder="例如：小程序开发技术合同"
              aria-label="合同名称"
            />
          </div>
        </div>

        <div className="grid grid-cols-3 gap-3">
          <div>
            <label className="mb-1 block font-medium text-[#525b73]">合同编号</label>
            <Input
              value={form.contract_no}
              onChange={(e) => setForm((p) => ({ ...p, contract_no: e.target.value }))}
              placeholder="留空自动生成"
              className="font-mono text-xs"
            />
          </div>
          <div className="relative">
            <label className="mb-1 block font-medium text-[#525b73]">对方单位</label>
            <Input
              value={form.counterparty_name}
              onFocus={() => setPartyOpen(true)}
              onBlur={() => setTimeout(() => setPartyOpen(false), 120)}
              onChange={(e) => {
                handlePartyChange(e.target.value);
                setPartyOpen(true);
              }}
              placeholder="客户或供应商全称"
              aria-label="对方单位"
            />
            {partyOpen && partyCandidates.length > 0 && (
              <div className="absolute left-0 right-0 top-full z-20 mt-1 max-h-48 overflow-y-auto rounded-lg border border-[#e3e7f1] bg-white py-1 shadow-lg">
                {partyCandidates.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onMouseDown={(e) => {
                      e.preventDefault();
                      setForm((prev) => ({
                        ...prev,
                        counterparty_name: item.name,
                        counterparty_tax_no: item.tax_no ?? prev.counterparty_tax_no,
                      }));
                      setPartyOpen(false);
                    }}
                    className="flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-xs hover:bg-[#f4fbf7]"
                  >
                    <span className="truncate font-medium text-[#1e2433]">{item.name}</span>
                    {item.tax_no && (
                      <span className="shrink-0 font-mono text-[10px] text-[#8a92a6]">
                        {item.tax_no}
                      </span>
                    )}
                  </button>
                ))}
              </div>
            )}
          </div>
          <div>
            <label className="mb-1 block font-medium text-[#525b73]">对方税号（选填）</label>
            <Input
              value={form.counterparty_tax_no}
              onChange={(e) => setForm((p) => ({ ...p, counterparty_tax_no: e.target.value }))}
              placeholder="18 位信用代码"
              className="font-mono text-xs"
            />
          </div>
        </div>

        <div className="grid grid-cols-3 gap-3">
          <div className="space-y-1">
            <span className="block font-medium text-[#525b73]">签约日期</span>
            <DatePicker
              value={form.sign_date}
              onChange={(next) =>
                setForm((p) => ({
                  ...p,
                  sign_date: next,
                  start_date: !startManual ? next : p.start_date,
                }))
              }
              ariaLabel="签约日期"
              className="h-[38px] text-sm"
            />
          </div>
          <div className="space-y-1">
            <span className="block font-medium text-[#525b73]">生效日期（选填）</span>
            <DatePicker
              value={form.start_date}
              onChange={(next) => {
                setStartManual(true);
                setForm((p) => ({ ...p, start_date: next }));
              }}
              ariaLabel="生效日期"
              className="h-[38px] text-sm"
            />
          </div>
          <div className="space-y-1">
            <div className="flex items-center justify-between gap-1">
              <span className="font-medium text-[#525b73]">到期日期</span>
              <div className="flex items-center gap-1">
                {TERM_SHORTCUTS.map((s) => (
                  <button
                    key={s.label}
                    type="button"
                    onClick={() => applyTermMonths(s.months)}
                    className="rounded border border-[#e3e7f1] bg-white px-1.5 py-0.5 text-[10px] font-medium text-[#454a78] hover:border-[#168a5a] hover:text-[#168a5a]"
                  >
                    {s.label}
                  </button>
                ))}
              </div>
            </div>
            <DatePicker
              value={form.end_date}
              onChange={(next) => setForm((p) => ({ ...p, end_date: next }))}
              ariaLabel="到期日期"
              className="h-[38px] text-sm"
            />
          </div>
        </div>

        <div className="grid grid-cols-3 gap-3">
          <div>
            <label className="mb-1 block font-medium text-[#525b73]">含税总额（元）</label>
            <Input
              value={form.total_amount}
              onChange={(e) => applyTotalChange(e.target.value)}
              placeholder="100000.00"
              aria-label="含税总额"
              className="num font-mono"
            />
          </div>
          <div>
            <label className="mb-1 block font-medium text-[#525b73]">税率（选填）</label>
            <NativeSelect
              value={form.tax_rate}
              onChange={(e) => applyTaxRateChange(e.target.value)}
              aria-label="税率"
              className="h-[38px] w-full text-sm"
            >
              <option value="">未列明 / 按全额</option>
              <option value="0.010000">1%</option>
              <option value="0.030000">3%</option>
              <option value="0.060000">6%</option>
              <option value="0.090000">9%</option>
              <option value="0.130000">13%</option>
            </NativeSelect>
          </div>
          <div>
            <div className="mb-1 flex items-center justify-between">
              <label className="font-medium text-[#525b73]">不含税额（选填）</label>
              {totalCents > BigInt(0) && (
                <span className="num font-mono text-[10px] text-[#6d768d]">
                  税额 {formatCents(taxCents)}
                </span>
              )}
            </div>
            <Input
              value={form.amount_excl_tax}
              onChange={(e) => applyExclChange(e.target.value)}
              placeholder="留空自动计算"
              aria-label="不含税额"
              className="num font-mono"
            />
          </div>
        </div>

        <div className="grid grid-cols-2 items-end gap-3">
          <div>
            <label className="mb-1 block font-medium text-[#525b73]">印花税税目</label>
            <NativeSelect
              value={form.stamp_duty_item_code}
              onChange={(e) => {
                setStampManual(true);
                const code = e.target.value as ContractStampDutyItemCode;
                setForm((p) => ({
                  ...p,
                  stamp_duty_item_code: code,
                  record_stamp_duty: code === "NONE" ? false : p.record_stamp_duty,
                }));
              }}
              aria-label="印花税税目"
              className="h-[38px] w-full text-sm"
            >
              {STAMP_ITEM_OPTIONS.map((o) => (
                <option key={o.code} value={o.code}>
                  {o.label}
                </option>
              ))}
            </NativeSelect>
          </div>
          {canVoucher && form.stamp_duty_item_code !== "NONE" && (
            <div className="flex h-[38px] flex-wrap items-center gap-2">
              <label className="inline-flex cursor-pointer items-center gap-2 text-[#525b73]">
                <input
                  type="checkbox"
                  checked={form.record_stamp_duty}
                  onChange={(e) =>
                    setForm((p) => ({ ...p, record_stamp_duty: e.target.checked }))
                  }
                />
                联动登记印花税台账
              </label>
              {exclCents > BigInt(0) && (
                <Badge tone="success">
                  预计 {formatCents(stampPreview.netCents)}
                  {reductionEligible ? "（减半）" : ""}
                </Badge>
              )}
            </div>
          )}
        </div>

        <div className="space-y-2 rounded-lg border border-[#e3e7f1] bg-[#fafbfe] p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="mr-1 font-medium text-[#1e2433]">分期收付款计划</span>
              {PRESET_SHORTCUTS.map((p) => (
                <button
                  key={p.key}
                  type="button"
                  onClick={() => applyMilestonePreset(p.key)}
                  className="rounded border border-[#dde2ee] bg-white px-2 py-0.5 text-[11px] font-medium text-[#454a78] hover:border-[#168a5a] hover:bg-[#f4fbf7] hover:text-[#168a5a]"
                >
                  {p.label}
                </button>
              ))}
            </div>
            <Button
              size="sm"
              variant="outline"
              onClick={() =>
                setMilestones((prev) => [
                  ...prev,
                  { name: `第${prev.length + 1}期`, ratio_pct: "", planned_amount: "", due_date: "" },
                ])
              }
            >
              <Plus className="h-3 w-3" />
              添加节点
            </Button>
          </div>
          {milestones.length === 0 ? (
            <div className="text-[11px] text-[#8a92a6]">暂无分期计划</div>
          ) : (
            <div className="space-y-2">
              {milestones.map((m, idx) => (
                <div key={idx} className="grid grid-cols-12 items-center gap-2">
                  <Input
                    value={m.name}
                    onChange={(e) =>
                      setMilestones((prev) =>
                        prev.map((x, i) => (i === idx ? { ...x, name: e.target.value } : x)),
                      )
                    }
                    placeholder="首付款"
                    className="col-span-4 h-8 text-xs"
                  />
                  <Input
                    value={m.ratio_pct}
                    onChange={(e) => handleMilestoneRatioChange(idx, e.target.value)}
                    placeholder="比例%"
                    aria-label={`节点${idx + 1}比例`}
                    className="num col-span-2 h-8 font-mono text-xs"
                  />
                  <Input
                    value={m.planned_amount}
                    onChange={(e) => handleMilestoneAmountChange(idx, e.target.value)}
                    placeholder="计划金额"
                    aria-label={`节点${idx + 1}金额`}
                    className="num col-span-3 h-8 font-mono text-xs"
                  />
                  <div className="col-span-2">
                    <DatePicker
                      value={m.due_date}
                      onChange={(next) =>
                        setMilestones((prev) =>
                          prev.map((x, i) => (i === idx ? { ...x, due_date: next } : x)),
                        )
                      }
                      ariaLabel={`节点${idx + 1}到期日`}
                      className="h-8 text-[11px]"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => setMilestones((prev) => prev.filter((_, i) => i !== idx))}
                    className="col-span-1 inline-flex justify-center text-rose-500 hover:text-rose-700"
                    aria-label="删除节点"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}
          {totalCents > BigInt(0) && milestones.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#e3e7f1] pt-2 text-[11px]">
              <span
                className={`num font-mono ${
                  remainingCents < BigInt(0)
                    ? "text-rose-600"
                    : remainingCents === BigInt(0)
                      ? "text-[#16794d]"
                      : "text-[#6d768d]"
                }`}
              >
                已分配 {formatCents(allocatedCents)} ·{" "}
                {remainingCents < BigInt(0)
                  ? `超出总额 ${formatCents(-remainingCents)}`
                  : `剩余 ${formatCents(remainingCents)}`}
              </span>
              {remainingCents > BigInt(0) && (
                <button
                  type="button"
                  onClick={handleFillRemainder}
                  className="font-medium text-[#168a5a] hover:underline"
                >
                  + 补齐尾款
                </button>
              )}
            </div>
          )}
        </div>

        <div>
          <label className="mb-1 block font-medium text-[#525b73]">备注（选填）</label>
          <Input
            value={form.remark}
            onChange={(e) => setForm((p) => ({ ...p, remark: e.target.value }))}
            placeholder="开票要求或关键约定"
          />
        </div>
      </div>
    </Drawer>
  );
}
