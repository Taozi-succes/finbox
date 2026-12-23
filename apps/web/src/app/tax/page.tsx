"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  Download,
  FileCheck2,
  Lock,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  Undo2,
  Wand2,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Drawer } from "@/components/Drawer";
import { OwnerCompSimTab } from "@/components/OwnerCompSimTab";
import { TaxFilingGuideTab } from "@/components/TaxFilingGuideTab";
import { useToast } from "@/components/ToastProvider";
import { VoucherDetailDrawer } from "@/components/VoucherDetailDrawer";
import { NoBookEmptyState, PageHeader, StatStrip } from "@/components/UiPrimitives";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { PeriodInput } from "@/components/ui/period-input";
import { SegmentedControl } from "@/components/ui/segmented-control";
import {
  ApiError,
  apiFetchBlob,
  apiRequest,
  createIdempotencyKey,
  type BookTaxProfile,
  type CitAdjustmentItem,
  type StampDutyListResponse,
  type TaxAdapterStatus,
  type TaxCalendarResponse,
  type TaxFilingDetail,
  type TaxFilingSummary,
  type TaxHealthScanDetail,
  type TaxHealthScanSummary,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatCents, formatMoneyStr, formatRmb, toCents } from "@/lib/money";

const STATUS_BADGES: Record<string, { label: string; cls: string }> = {
  UNSTARTED: { label: "未启动", cls: "bg-slate-100 text-slate-500" },
  DRAFT: { label: "草稿待确认", cls: "bg-amber-50 text-amber-700 ring-1 ring-amber-600/20" },
  CONFIRMED: { label: "已确认待申报", cls: "bg-sky-50 text-sky-700 ring-1 ring-sky-600/20" },
  FILED: { label: "已完成申报", cls: "bg-[#edf7f1] text-[#16794d] ring-1 ring-[#168a5a]/20" },
  PAID: { label: "已发放/完税", cls: "bg-[#edf7f1] text-[#16794d] ring-1 ring-[#168a5a]/20" },
};

const ADJ_CAT_LABELS: Record<string, string> = {
  ADD_BACK: "纳税调增",
  DEDUCTION: "纳税调减",
  LOSS_CARRYFORWARD: "弥补亏损",
};

const STAMP_ITEMS = [
  { code: "SALES_PURCHASE", label: "买卖合同（0.03%）" },
  { code: "TECH_CONTRACT", label: "技术合同（0.03%）" },
  { code: "PROCESSING", label: "承揽合同（0.03%）" },
  { code: "LEASE_CONTRACT", label: "租赁合同（0.10%）" },
  { code: "LOAN_CONTRACT", label: "借款合同（0.005%）" },
  { code: "CAPITAL_BOOK", label: "营业账簿（0.025%）" },
];

const TAX_KIND_LABELS: Record<string, string> = {
  STAMP_DUTY: "印花税",
  PROPERTY_TAX: "房产税",
  LAND_USE_TAX: "城镇土地使用税",
  VEHICLE_VESSEL_TAX: "车船税",
};

const HEALTH_CHECK_PREVIEW = [
  "增值税税负率偏离检测",
  "开票入账差异与进销背离",
  "大额其他应收/应付款挂账预警",
  "发票作废与红冲比例检测",
  "发票连号与抬头税号核验",
  "小规模 12 个月 500 万强转红线",
  "小微企税 300 万临界点预警",
  "申报前未过账凭证与待生单发票",
];

function periodToQuarter(period: string): string {
  const [y, m] = period.split("-");
  const q = Math.floor((Number(m) - 1) / 3) + 1;
  return `${y}-Q${q}`;
}

export default function TaxCenterPage() {
  const { activeBook, role, tenant } = useAuth();
  const toastApi = useToast();
  const bookId = activeBook?.id ?? null;
  const canEdit =
    role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT" || role === "ACCOUNTANT";
  const canChief = role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT";
  const hasHealthScan = Boolean(tenant?.features?.includes("TAX_HEALTH_SCAN"));

  const [tab, setTab] = useState<
    "vat" | "cit" | "stamp" | "health" | "calendar" | "guide" | "comp"
  >("vat");

  useEffect(() => {
    const raw = new URLSearchParams(window.location.search).get("tab");
    if (
      raw === "vat" ||
      raw === "cit" ||
      raw === "stamp" ||
      raw === "health" ||
      raw === "calendar" ||
      raw === "guide" ||
      raw === "comp"
    ) {
      setTab(raw);
    }
  }, []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // 基础配置
  const [profile, setProfile] = useState<BookTaxProfile | null>(null);
  const [profileForm, setProfileForm] = useState({
    city_tier: "URBAN" as "URBAN" | "COUNTY" | "OTHER",
    use_preferential_vat_rate: true,
    surtax_reduction_eligible: true,
    cit_rate_mode: "SMALL_LOW_PROFIT" as "SMALL_LOW_PROFIT" | "HIGH_TECH" | "STANDARD",
    cit_filing_frequency: "QUARTERLY" as "QUARTERLY" | "MONTHLY",
    employee_count_override: "",
    total_assets_override: "",
    industry_vat_burden_min: "0.01",
    industry_vat_burden_max: "0.08",
    large_balance_threshold: "500000.00",
    default_bank_account_code: "1002",
  });
  const [adapterStatus, setAdapterStatus] = useState<TaxAdapterStatus | null>(null);
  const [calendar, setCalendar] = useState<TaxCalendarResponse | null>(null);
  const [calYear, setCalYear] = useState<number>(2026);

  // 增值税
  const [vatPeriodKey, setVatPeriodKey] = useState("2026-Q4");
  const [vatOverrides, setVatOverrides] = useState({
    special_invoice_sales: "",
    normal_invoice_sales: "",
    uninvoiced_sales: "",
    output_vat: "",
    input_vat: "",
    input_tax_transfer_out: "",
    prior_credit_carryforward: "",
  });
  const [vatFilings, setVatFilings] = useState<TaxFilingSummary[]>([]);
  const [activeVat, setActiveVat] = useState<TaxFilingDetail | null>(null);
  const [vatAutoPost, setVatAutoPost] = useState(false);
  const [vatVoucherMode, setVatVoucherMode] = useState<"BOTH" | "ACCRUAL" | "PAYMENT">("BOTH");

  // 企业所得税
  const [citPeriodKey, setCitPeriodKey] = useState("2026-Q4");
  const [citOverrides, setCitOverrides] = useState({
    ytd_revenue: "",
    ytd_cost: "",
    ytd_book_profit: "",
    employee_count: "",
    total_assets: "",
  });
  const [citFilings, setCitFilings] = useState<TaxFilingSummary[]>([]);
  const [activeCit, setActiveCit] = useState<TaxFilingDetail | null>(null);
  const [citAutoPost, setCitAutoPost] = useState(false);
  const [citVoucherMode, setCitVoucherMode] = useState<"BOTH" | "ACCRUAL" | "PAYMENT">("ACCRUAL");
  const [adjs, setAdjs] = useState<CitAdjustmentItem[]>([]);
  const [adjDrawerOpen, setAdjDrawerOpen] = useState(false);
  const [adjForm, setAdjForm] = useState({
    tax_year: 2026,
    period_key: "2026-Q4",
    category: "ADD_BACK" as "ADD_BACK" | "DEDUCTION" | "LOSS_CARRYFORWARD",
    item_code: "ENTERTAIN",
    item_name: "业务招待费超标",
    book_amount: "0.00",
    tax_allowed_amount: "0.00",
    adjustment_amount: "",
    legal_basis: "",
    remark: "",
  });

  // 印花税
  const [stampPeriodFilter, setStampPeriodFilter] = useState("");
  const [stampData, setStampData] = useState<StampDutyListResponse | null>(null);
  const [selectedStampIds, setSelectedStampIds] = useState<Set<string>>(new Set());
  const [stampAutoPost, setStampAutoPost] = useState(false);
  const [stampDrawerOpen, setStampDrawerOpen] = useState(false);
  const [stampForm, setStampForm] = useState({
    tax_kind: "STAMP_DUTY" as
      | "STAMP_DUTY"
      | "PROPERTY_TAX"
      | "LAND_USE_TAX"
      | "VEHICLE_VESSEL_TAX",
    tax_item_code: "SALES_PURCHASE",
    tax_item_name: "",
    contract_no: "",
    counterparty_name: "",
    sign_date: "",
    taxable_amount: "",
    tax_rate: "",
    remark: "",
  });

  // 风控体检
  const [healthPeriod, setHealthPeriod] = useState("2026-12");
  const [scans, setScans] = useState<TaxHealthScanSummary[]>([]);
  const [activeScan, setActiveScan] = useState<TaxHealthScanDetail | null>(null);

  // 标记已申报弹窗
  const [fileTarget, setFileTarget] = useState<TaxFilingDetail | null>(null);
  const [receiptNo, setReceiptNo] = useState("");
  const [lockOnFile, setLockOnFile] = useState(false);

  // 凭证穿透抽屉
  const [voucherDrawerId, setVoucherDrawerId] = useState<string | null>(null);
  const activeVatIdRef = useRef<string | null>(null);
  const activeCitIdRef = useRef<string | null>(null);

  useEffect(() => {
    activeVatIdRef.current = activeVat?.id ?? null;
  }, [activeVat]);

  useEffect(() => {
    activeCitIdRef.current = activeCit?.id ?? null;
  }, [activeCit]);

  useEffect(() => {
    setProfile(null);
    setAdapterStatus(null);
    setCalendar(null);
    setVatFilings([]);
    setActiveVat(null);
    setVatAutoPost(false);
    setCitFilings([]);
    setActiveCit(null);
    setCitAutoPost(false);
    setAdjs([]);
    setAdjDrawerOpen(false);
    setStampData(null);
    setSelectedStampIds(new Set());
    setStampAutoPost(false);
    setStampDrawerOpen(false);
    setScans([]);
    setActiveScan(null);
    setFileTarget(null);
    setLockOnFile(false);
    setVoucherDrawerId(null);
    setError(null);
    if (activeBook) {
      const yr = Number(activeBook.current_period.slice(0, 4));
      const defKey =
        activeBook.vat_filing_frequency === "MONTHLY"
          ? activeBook.current_period
          : periodToQuarter(activeBook.current_period);
      setCalYear(yr);
      setVatPeriodKey(defKey);
      setCitPeriodKey(periodToQuarter(activeBook.current_period));
      setHealthPeriod(activeBook.current_period);
      setAdjForm((p) => ({
        ...p,
        tax_year: yr,
        period_key: periodToQuarter(activeBook.current_period),
      }));
      setStampForm((p) => ({ ...p, sign_date: `${activeBook.current_period}-15` }));
    }
  }, [bookId]); // eslint-disable-line react-hooks/exhaustive-deps

  const loadCore = useCallback(async () => {
    if (!bookId) return;
    try {
      const [prof, adapters, vatList, citList, adjList, calRes] = await Promise.all([
        apiRequest<BookTaxProfile>(`/books/${bookId}/tax/profile`),
        apiRequest<TaxAdapterStatus>(`/books/${bookId}/tax/adapters`),
        apiRequest<TaxFilingSummary[]>(`/books/${bookId}/tax/filings?tax_type=VAT_SURTAX`),
        apiRequest<TaxFilingSummary[]>(`/books/${bookId}/tax/filings?tax_type=CIT_PREPAY`),
        apiRequest<CitAdjustmentItem[]>(`/books/${bookId}/tax/cit/adjustments`),
        apiRequest<TaxCalendarResponse>(`/books/${bookId}/tax/calendar?year=${calYear}`),
      ]);
      setProfile(prof);
      setProfileForm({
        city_tier: prof.city_tier,
        use_preferential_vat_rate: prof.use_preferential_vat_rate,
        surtax_reduction_eligible: prof.surtax_reduction_eligible,
        cit_rate_mode: prof.cit_rate_mode,
        cit_filing_frequency: prof.cit_filing_frequency,
        employee_count_override:
          prof.employee_count_override !== null ? String(prof.employee_count_override) : "",
        total_assets_override: prof.total_assets_override ?? "",
        industry_vat_burden_min: prof.industry_vat_burden_min,
        industry_vat_burden_max: prof.industry_vat_burden_max,
        large_balance_threshold: prof.large_balance_threshold,
        default_bank_account_code: prof.default_bank_account_code,
      });
      setAdapterStatus(adapters);
      setVatFilings(vatList);
      setCitFilings(citList);
      setAdjs(adjList);
      setCalendar(calRes);

      if (vatList.length > 0) {
        const curVatId = activeVatIdRef.current;
        const target =
          (curVatId ? vatList.find((x) => x.id === curVatId) : undefined) ?? vatList[0];
        const det = await apiRequest<TaxFilingDetail>(`/books/${bookId}/tax/filings/${target.id}`);
        setActiveVat(det);
      } else {
        setActiveVat(null);
      }
      if (citList.length > 0) {
        const curCitId = activeCitIdRef.current;
        const target =
          (curCitId ? citList.find((x) => x.id === curCitId) : undefined) ?? citList[0];
        const det = await apiRequest<TaxFilingDetail>(`/books/${bookId}/tax/filings/${target.id}`);
        setActiveCit(det);
      } else {
        setActiveCit(null);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载税务中心数据失败");
    }
  }, [bookId, calYear]);

  const loadStampDuty = useCallback(
    async (periodOverride?: string) => {
      if (!bookId) return;
      const target = (periodOverride ?? stampPeriodFilter).trim();
      if (target !== "" && !/^\d{4}-(0[1-9]|1[0-2])$/.test(target)) return;
      try {
        const qs = target ? `?period=${encodeURIComponent(target)}` : "";
        const sdList = await apiRequest<StampDutyListResponse>(
          `/books/${bookId}/tax/stamp-duty${qs}`,
        );
        setStampData(sdList);
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "加载印花税及财产行为税台账失败");
      }
    },
    [bookId, stampPeriodFilter],
  );

  const loadHealthScans = useCallback(async () => {
    if (!bookId || !hasHealthScan) return;
    try {
      const list = await apiRequest<TaxHealthScanSummary[]>(`/books/${bookId}/tax/health-scans`);
      setScans(list);
      if (list.length > 0) {
        const det = await apiRequest<TaxHealthScanDetail>(
          `/books/${bookId}/tax/health-scans/${list[0].id}`,
        );
        setActiveScan(det);
      }
    } catch {
      // 忽略权限不足或暂无历史记录
    }
  }, [bookId, hasHealthScan]);

  useEffect(() => {
    void loadCore();
    void loadHealthScans();
  }, [bookId, calYear, loadCore, loadHealthScans]);

  useEffect(() => {
    void loadStampDuty();
  }, [bookId, stampPeriodFilter, loadStampDuty]);

  const refreshListsAfterFiling = async (kind: "VAT" | "CIT", updated: TaxFilingDetail) => {
    if (!bookId) return;
    if (kind === "VAT") setActiveVat(updated);
    else setActiveCit(updated);
    const [vatList, citList, calRes] = await Promise.all([
      apiRequest<TaxFilingSummary[]>(`/books/${bookId}/tax/filings?tax_type=VAT_SURTAX`),
      apiRequest<TaxFilingSummary[]>(`/books/${bookId}/tax/filings?tax_type=CIT_PREPAY`),
      apiRequest<TaxCalendarResponse>(`/books/${bookId}/tax/calendar?year=${calYear}`),
    ]);
    setVatFilings(vatList);
    setCitFilings(citList);
    setCalendar(calRes);
  };

  const handleCalcVat = async () => {
    if (!bookId) return;
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, string | null> = { period_key: vatPeriodKey };
      Object.entries(vatOverrides).forEach(([k, v]) => {
        if (v.trim() !== "") body[k] = v.trim();
      });
      const det = await apiRequest<TaxFilingDetail>(`/books/${bookId}/tax/vat/calculate`, {
        method: "POST",
        idempotencyKey: createIdempotencyKey(),
        body,
      });
      await refreshListsAfterFiling("VAT", det);
      toastApi.success(`${det.period_key} 增值税及附加底稿测算完成（合计应缴 ${formatRmb(det.total_tax_due)}）`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "增值税测算失败");
    } finally {
      setBusy(false);
    }
  };

  const handleCalcCit = async () => {
    if (!bookId) return;
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, string | number | null> = { period_key: citPeriodKey };
      Object.entries(citOverrides).forEach(([k, v]) => {
        if (v.trim() === "") return;
        body[k] = k === "employee_count" ? Number(v.trim()) : v.trim();
      });
      const det = await apiRequest<TaxFilingDetail>(`/books/${bookId}/tax/cit/calculate`, {
        method: "POST",
        idempotencyKey: createIdempotencyKey(),
        body,
      });
      await refreshListsAfterFiling("CIT", det);
      toastApi.success(`${det.period_key} 企业所得税预缴底稿测算完成（本期应补 ${formatRmb(det.total_tax_due)}）`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "企税预缴测算失败");
    } finally {
      setBusy(false);
    }
  };

  const handleFilingAction = async (
    kind: "VAT" | "CIT",
    filing: TaxFilingDetail,
    action: "confirm" | "reopen",
  ) => {
    if (!bookId) return;
    setBusy(true);
    setError(null);
    try {
      const det = await apiRequest<TaxFilingDetail>(
        `/books/${bookId}/tax/filings/${filing.id}/${action}`,
        { method: "POST" },
      );
      await refreshListsAfterFiling(kind, det);
      toastApi.success(action === "confirm" ? `${det.period_key} 申报底稿已确认` : `${det.period_key} 已退回草稿`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  };

  const handleGenerateFilingVouchers = async (kind: "VAT" | "CIT", filing: TaxFilingDetail) => {
    if (!bookId) return;
    setBusy(true);
    setError(null);
    try {
      const mode = kind === "VAT" ? vatVoucherMode : citVoucherMode;
      const autoPost = kind === "VAT" ? vatAutoPost : citAutoPost;
      const det = await apiRequest<TaxFilingDetail>(
        `/books/${bookId}/tax/filings/${filing.id}/generate-vouchers`,
        {
          method: "POST",
          idempotencyKey: createIdempotencyKey(),
          body: {
            mode,
            bank_account_code: profile?.default_bank_account_code || "1002",
            auto_post: canChief && autoPost,
          },
        },
      );
      await refreshListsAfterFiling(kind, det);
      toastApi.success(
        `${det.period_key} 税务凭证已生成${det.accrual_voucher_no ? ` · 计提 ${det.accrual_voucher_no}` : ""}${det.payment_voucher_no ? ` · 缴税 ${det.payment_voucher_no}` : ""}`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "生成税务凭证失败");
    } finally {
      setBusy(false);
    }
  };

  const handleMarkFiled = async () => {
    if (!bookId || !fileTarget) return;
    setBusy(true);
    setError(null);
    try {
      const det = await apiRequest<TaxFilingDetail>(
        `/books/${bookId}/tax/filings/${fileTarget.id}/mark-filed`,
        {
          method: "POST",
          body: { receipt_no: receiptNo.trim(), lock_tax_period: canChief && lockOnFile },
        },
      );
      await refreshListsAfterFiling(det.tax_type === "VAT_SURTAX" ? "VAT" : "CIT", det);
      setFileTarget(null);
      setReceiptNo("");
      setLockOnFile(false);
      toastApi.success(`${det.period_key} 已登记申报完成`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "登记已申报失败");
    } finally {
      setBusy(false);
    }
  };

  const handleExportFiling = async (filing: TaxFilingDetail) => {
    if (!bookId) return;
    try {
      const { blob } = await apiFetchBlob(`/books/${bookId}/tax/filings/${filing.id}/export/excel`);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download =
        filing.tax_type === "VAT_SURTAX"
          ? `电子税局_增值税及附加税费申报表_${filing.period_key}.xlsx`
          : `电子税局_企业所得税月季预缴A类_${filing.period_key}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导出电子税局申报包失败");
    }
  };

  const handleCreateAdj = async () => {
    if (!bookId) return;
    setError(null);
    try {
      const pk = adjForm.period_key.trim();
      const derivedYear = /^\d{4}/.test(pk) ? Number(pk.slice(0, 4)) : adjForm.tax_year;
      await apiRequest(`/books/${bookId}/tax/cit/adjustments`, {
        method: "POST",
        body: {
          ...adjForm,
          tax_year: derivedYear,
          period_key: pk,
          adjustment_amount: adjForm.adjustment_amount.trim() || null,
        },
      });
      setAdjDrawerOpen(false);
      const list = await apiRequest<CitAdjustmentItem[]>(`/books/${bookId}/tax/cit/adjustments`);
      setAdjs(list);
      toastApi.success("纳税调整记录已新增，请重新计算企税预缴底稿");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "新增纳税调整失败");
    }
  };

  const handleDeleteAdj = async (id: string) => {
    if (!bookId) return;
    try {
      await apiRequest(`/books/${bookId}/tax/cit/adjustments/${id}`, { method: "DELETE" });
      const list = await apiRequest<CitAdjustmentItem[]>(`/books/${bookId}/tax/cit/adjustments`);
      setAdjs(list);
      toastApi.success("纳税调整记录已删除");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "删除失败");
    }
  };

  const handleCreateStamp = async () => {
    if (!bookId) return;
    setError(null);
    try {
      await apiRequest(`/books/${bookId}/tax/stamp-duty`, {
        method: "POST",
        idempotencyKey: createIdempotencyKey(),
        body: {
          tax_kind: stampForm.tax_kind,
          tax_item_code: stampForm.tax_item_code,
          tax_item_name: stampForm.tax_item_name.trim() || null,
          contract_no: stampForm.contract_no,
          counterparty_name: stampForm.counterparty_name,
          sign_date: stampForm.sign_date,
          taxable_amount: stampForm.taxable_amount,
          tax_rate: stampForm.tax_rate.trim() || null,
          remark: stampForm.remark,
        },
      });
      setStampDrawerOpen(false);
      setStampForm((p) => ({
        ...p,
        contract_no: "",
        counterparty_name: "",
        taxable_amount: "",
        tax_rate: p.tax_kind === "STAMP_DUTY" ? "" : p.tax_rate,
        remark: "",
      }));
      await loadStampDuty();
      toastApi.success("税源明细已登记并自动测算六税两费减免");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "登记印花税失败");
    }
  };

  const handleDeleteStamp = async (id: string) => {
    if (!bookId) return;
    try {
      await apiRequest(`/books/${bookId}/tax/stamp-duty/${id}`, { method: "DELETE" });
      await loadStampDuty();
      setSelectedStampIds((prev) => {
        const n = new Set(prev);
        n.delete(id);
        return n;
      });
      toastApi.success("税源记录已删除");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "删除失败");
    }
  };

  const handleGenStampVoucher = async () => {
    if (!bookId || selectedStampIds.size === 0) return;
    setBusy(true);
    setError(null);
    try {
      await apiRequest<StampDutyListResponse>(
        `/books/${bookId}/tax/stamp-duty/generate-voucher`,
        {
          method: "POST",
          idempotencyKey: createIdempotencyKey(),
          body: {
            entry_ids: Array.from(selectedStampIds),
            auto_post: canChief && stampAutoPost,
          },
        },
      );
      await loadStampDuty();
      setSelectedStampIds(new Set());
      toastApi.success("印花税及财产行为税计提凭证已生成");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "生成计提凭证失败");
    } finally {
      setBusy(false);
    }
  };

  const handleExportStamp = async () => {
    if (!bookId) return;
    try {
      const qs = stampPeriodFilter ? `?period=${encodeURIComponent(stampPeriodFilter)}` : "";
      const { blob } = await apiFetchBlob(`/books/${bookId}/tax/stamp-duty/export/excel${qs}`);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `电子税局_财产和行为税税源明细_${stampPeriodFilter || "全部期间"}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导出 Excel 失败");
    }
  };

  const handleRunHealthScan = async () => {
    if (!bookId) return;
    setBusy(true);
    setError(null);
    try {
      const det = await apiRequest<TaxHealthScanDetail>(`/books/${bookId}/tax/health-scan`, {
        method: "POST",
        body: { period: healthPeriod },
      });
      setActiveScan(det);
      const list = await apiRequest<TaxHealthScanSummary[]>(`/books/${bookId}/tax/health-scans`);
      setScans(list);
      toastApi.success(`${det.period} 税务风控体检完成：得分 ${det.score}（${det.risk_level}）`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "执行风控体检失败");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveProfile = async () => {
    if (!bookId) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await apiRequest<BookTaxProfile>(`/books/${bookId}/tax/profile`, {
        method: "PUT",
        body: {
          city_tier: profileForm.city_tier,
          use_preferential_vat_rate: profileForm.use_preferential_vat_rate,
          surtax_reduction_eligible: profileForm.surtax_reduction_eligible,
          cit_rate_mode: profileForm.cit_rate_mode,
          cit_filing_frequency: profileForm.cit_filing_frequency,
          employee_count_override:
            profileForm.employee_count_override.trim() === ""
              ? null
              : Number(profileForm.employee_count_override),
          total_assets_override: profileForm.total_assets_override.trim() || null,
          industry_vat_burden_min: profileForm.industry_vat_burden_min.trim(),
          industry_vat_burden_max: profileForm.industry_vat_burden_max.trim(),
          large_balance_threshold: profileForm.large_balance_threshold.trim(),
          default_bank_account_code: profileForm.default_bank_account_code.trim(),
        },
      });
      setProfile(updated);
      toastApi.success("账套税务档案与风控阈值已保存");
      const calRes = await apiRequest<TaxCalendarResponse>(
        `/books/${bookId}/tax/calendar?year=${calYear}`,
      );
      setCalendar(calRes);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "保存税务档案失败");
    } finally {
      setBusy(false);
    }
  };

  const adjSummary = adjs.reduce(
    (acc, a) => {
      const cents = toCents(a.adjustment_amount);
      if (a.category === "ADD_BACK") acc.addBack += cents;
      else if (a.category === "DEDUCTION") acc.deduction += cents;
      else acc.loss += cents;
      return acc;
    },
    { addBack: BigInt(0), deduction: BigInt(0), loss: BigInt(0) },
  );

  const renderFilingActionBar = (kind: "VAT" | "CIT", filing: TaxFilingDetail) => {
    const autoPost = kind === "VAT" ? vatAutoPost : citAutoPost;
    const setAutoPost = kind === "VAT" ? setVatAutoPost : setCitAutoPost;
    const mode = kind === "VAT" ? vatVoucherMode : citVoucherMode;
    const setMode = kind === "VAT" ? setVatVoucherMode : setCitVoucherMode;
    const badge = STATUS_BADGES[filing.status] ?? { label: filing.status, cls: "" };
    return (
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#e3e7f1] bg-white px-4 py-3 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-medium ${badge.cls}`}>
            {badge.label}
          </span>
          <span className="num text-slate-500">截止日 {filing.due_date}</span>
          <span>
            计提凭证：
            {filing.accrual_voucher_id && filing.accrual_voucher_no ? (
              <button
                type="button"
                onClick={() => setVoucherDrawerId(filing.accrual_voucher_id)}
                className="num ml-1 font-mono font-semibold text-[#16794d] underline"
              >
                {filing.accrual_voucher_no}
              </button>
            ) : (
              <span className="ml-1 text-slate-400">未生成</span>
            )}
          </span>
          <span>
            缴税凭证：
            {filing.payment_voucher_id && filing.payment_voucher_no ? (
              <button
                type="button"
                onClick={() => setVoucherDrawerId(filing.payment_voucher_id)}
                className="num ml-1 font-mono font-semibold text-[#16794d] underline"
              >
                {filing.payment_voucher_no}
              </button>
            ) : (
              <span className="ml-1 text-slate-400">未生成</span>
            )}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void handleExportFiling(filing)}
            className="inline-flex items-center gap-1 rounded-lg border border-[#d5dced] bg-[#eef0f7] px-3 py-1.5 font-medium text-[#3c436b] hover:bg-[#e3e7f1]"
          >
            <Download className="h-3.5 w-3.5" />
            导出申报包 Excel
          </button>
          {canEdit && filing.status === "DRAFT" && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleFilingAction(kind, filing, "confirm")}
              className="inline-flex items-center gap-1 rounded-lg bg-sky-600 px-3 py-1.5 font-medium text-white hover:bg-sky-700"
            >
              <FileCheck2 className="h-3.5 w-3.5" />
              确认底稿
            </button>
          )}
          {canChief &&
            filing.status === "CONFIRMED" &&
            !filing.accrual_voucher_id &&
            !filing.payment_voucher_id && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleFilingAction(kind, filing, "reopen")}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-slate-700 hover:bg-slate-50"
              >
                <Undo2 className="h-3.5 w-3.5" />
                撤回重算
              </button>
            )}
          {canEdit &&
            filing.status !== "DRAFT" &&
            (!filing.accrual_voucher_id || !filing.payment_voucher_id) && (
              <>
                <select
                  aria-label="凭证生成模式"
                  value={mode}
                  onChange={(e) => setMode(e.target.value as "BOTH" | "ACCRUAL" | "PAYMENT")}
                  className="rounded border border-slate-200 px-2 py-1"
                >
                  <option value="BOTH">计提 + 缴税</option>
                  <option value="ACCRUAL">仅计提凭证</option>
                  <option value="PAYMENT">仅缴税凭证</option>
                </select>
                {canChief && (
                  <label className="inline-flex items-center gap-1 text-slate-600">
                    <input
                      type="checkbox"
                      checked={autoPost}
                      onChange={(e) => setAutoPost(e.target.checked)}
                    />
                    自动过账
                  </label>
                )}
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleGenerateFilingVouchers(kind, filing)}
                  className="inline-flex items-center gap-1 rounded-lg bg-[#168a5a] px-3 py-1.5 font-medium text-white hover:bg-[#12744b]"
                >
                  <Wand2 className="h-3.5 w-3.5" />
                  生成税务凭证
                </button>
              </>
            )}
          {canEdit && filing.status === "CONFIRMED" && (
            <button
              type="button"
              onClick={() => {
                setFileTarget(filing);
                setReceiptNo("");
                setLockOnFile(false);
              }}
              className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 font-medium text-indigo-800 hover:bg-indigo-100"
            >
              <Lock className="h-3.5 w-3.5" />
              标记已申报
            </button>
          )}
        </div>
      </div>
    );
  };

  return (
    <AppShell>
      {!activeBook ? (
        <NoBookEmptyState />
      ) : (
      <div className="space-y-5">
        <PageHeader
          title="税务申报"
          actions={
            <Button
              variant="outline"
              onClick={() => {
                void loadCore();
                void loadStampDuty();
                void loadHealthScans();
              }}
            >
              <RefreshCw className="h-3.5 w-3.5" />
              刷新
            </Button>
          }
        />

        {error && <Alert tone="danger">{error}</Alert>}

        {/* 页签切换 */}
        <SegmentedControl
          value={tab}
          options={[
            { value: "vat", label: "增值税及附加" },
            { value: "cit", label: "企业所得税预缴与调账" },
            { value: "stamp", label: "印花税与财产行为税" },
            { value: "health", label: "税务风控体检" },
            { value: "calendar", label: "征期日历与税规配置" },
            { value: "guide", label: "报税清单与填表" },
            { value: "comp", label: "发薪与分红测算" },
          ]}
          onChange={setTab}
        />

        {/* 页签 1：增值税及附加 */}
        {tab === "vat" && (
          <div className="space-y-4">
            <div className="rounded-xl border border-[#e3e7f1] bg-white p-4 text-xs space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-2.5">
                  <PeriodInput
                    mode="month-or-quarter"
                    value={vatPeriodKey}
                    onChange={setVatPeriodKey}
                    label="申报期"
                    ariaLabel="增值税申报期"
                  />
                  {canEdit && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleCalcVat()}
                      className="inline-flex items-center gap-1 rounded-lg bg-[#168a5a] px-3.5 py-1.5 font-medium text-white hover:bg-[#12744b] disabled:opacity-50"
                    >
                      <Sparkles className="h-3.5 w-3.5" />
                      计算增值税及附加
                    </button>
                  )}
                  {vatFilings.length > 0 && (
                    <select
                      aria-label="切换历史增值税底稿"
                      value={activeVat?.id ?? ""}
                      onChange={(e) => {
                        const found = vatFilings.find((x) => x.id === e.target.value);
                        if (found && bookId) {
                          void apiRequest<TaxFilingDetail>(
                            `/books/${bookId}/tax/filings/${found.id}`,
                          ).then((d) => setActiveVat(d));
                        }
                      }}
                      className="rounded border border-slate-200 px-2 py-1"
                    >
                      {vatFilings.map((f) => (
                        <option key={f.id} value={f.id}>
                          {f.period_key}（{formatMoneyStr(f.total_tax_due)} 元）
                        </option>
                      ))}
                    </select>
                  )}
                </div>
                <span className="text-[11px] text-slate-400">
                  留空自动取自发票台账与总账 2221 明细，填写则覆盖重算
                </span>
              </div>
              <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4 border-t border-slate-100 pt-3">
                <label className="space-y-1">
                  <span className="text-slate-500">普票不含税销售额（可选覆盖）</span>
                  <input
                    value={vatOverrides.normal_invoice_sales}
                    onChange={(e) =>
                      setVatOverrides((p) => ({ ...p, normal_invoice_sales: e.target.value }))
                    }
                    placeholder="自动取数"
                    className="num w-full rounded border border-slate-200 px-2.5 py-1 font-mono"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-slate-500">专票不含税销售额（可选覆盖）</span>
                  <input
                    value={vatOverrides.special_invoice_sales}
                    onChange={(e) =>
                      setVatOverrides((p) => ({ ...p, special_invoice_sales: e.target.value }))
                    }
                    placeholder="自动取数"
                    className="num w-full rounded border border-slate-200 px-2.5 py-1 font-mono"
                  />
                </label>
                {activeBook?.taxpayer_type === "GENERAL" ? (
                  <>
                    <label className="space-y-1">
                      <span className="text-slate-500">销项税额（可选覆盖）</span>
                      <input
                        value={vatOverrides.output_vat}
                        onChange={(e) =>
                          setVatOverrides((p) => ({ ...p, output_vat: e.target.value }))
                        }
                        placeholder="自动取数"
                        className="num w-full rounded border border-slate-200 px-2.5 py-1 font-mono"
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="text-slate-500">进项税额（可选覆盖）</span>
                      <input
                        value={vatOverrides.input_vat}
                        onChange={(e) =>
                          setVatOverrides((p) => ({ ...p, input_vat: e.target.value }))
                        }
                        placeholder="自动取数"
                        className="num w-full rounded border border-slate-200 px-2.5 py-1 font-mono"
                      />
                    </label>
                  </>
                ) : (
                  <label className="space-y-1">
                    <span className="text-slate-500">未开票不含税销售额（可选覆盖）</span>
                    <input
                      value={vatOverrides.uninvoiced_sales}
                      onChange={(e) =>
                        setVatOverrides((p) => ({ ...p, uninvoiced_sales: e.target.value }))
                      }
                      placeholder="自动取数"
                      className="num w-full rounded border border-slate-200 px-2.5 py-1 font-mono"
                    />
                  </label>
                )}
              </div>
            </div>

            {activeVat ? (
              <>
                <StatStrip
                  items={[
                    {
                      label: "不含税销售额合计",
                      value: formatRmb(activeVat.taxable_base),
                    },
                    {
                      label: "本期应补增值税",
                      value: formatRmb(activeVat.tax_payable),
                      tone: "indigo",
                    },
                    {
                      label: "城建及附加税费",
                      value: formatRmb(activeVat.surtax_payable),
                      tone: "warning",
                    },
                    {
                      label: "免税/六税两费减免",
                      value: formatRmb(activeVat.tax_reduction),
                      tone: "indigo",
                    },
                    {
                      label:
                        activeBook?.taxpayer_type === "GENERAL" &&
                        toCents(activeVat.credit_carryforward) > BigInt(0)
                          ? "期末留抵税额"
                          : "合计应缴税费",
                      value: formatRmb(
                        activeBook?.taxpayer_type === "GENERAL" &&
                          toCents(activeVat.credit_carryforward) > BigInt(0)
                          ? activeVat.credit_carryforward
                          : activeVat.total_tax_due,
                      ),
                      tone: "success",
                    },
                  ]}
                />

                {renderFilingActionBar("VAT", activeVat)}

                <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
                  <table className="fin-table">
                    <thead>
                      <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                        <th className="w-16 px-3 py-2 text-center font-medium">栏次</th>
                        <th className="px-3 py-2 text-left font-medium">电子税局申报项</th>
                        <th className="px-3 py-2 text-left font-medium">数据列</th>
                        <th className="px-3 py-2 text-right font-medium">申报金额（元）</th>
                        <th className="px-3 py-2 text-left font-medium">取数说明</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {(activeVat.calc_breakdown.declaration_rows ?? []).map((r) => (
                        <tr key={r.row_no} className="hover:bg-slate-50/60">
                          <td className="num px-3 py-2 text-center font-mono text-slate-400">
                            {r.row_no}
                          </td>
                          <td className="px-3 py-2 font-medium text-slate-800">{r.item}</td>
                          <td className="px-3 py-2 text-slate-500">{r.column_label}</td>
                          <td className="num px-3 py-2 text-right font-mono font-semibold text-slate-900">
                            {formatRmb(r.amount)}
                          </td>
                          <td className="px-3 py-2 text-slate-500">{r.hint}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            ) : (
              <div className="rounded-xl border border-dashed border-slate-300 bg-white py-12 text-center text-xs text-slate-500">
                暂未生成增值税申报底稿，点击上方「计算增值税及附加」自动取数并测算。
              </div>
            )}
          </div>
        )}

        {/* 页签 2：企业所得税预缴与调账 */}
        {tab === "cit" && (
          <div className="space-y-4">
            <div className="rounded-xl border border-[#e3e7f1] bg-white p-4 text-xs space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-2.5">
                  <PeriodInput
                    mode="month-or-quarter"
                    value={citPeriodKey}
                    onChange={setCitPeriodKey}
                    label="预缴期"
                    ariaLabel="企税预缴期"
                  />
                  {canEdit && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleCalcCit()}
                      className="inline-flex items-center gap-1 rounded-lg bg-[#168a5a] px-3.5 py-1.5 font-medium text-white hover:bg-[#12744b]"
                    >
                      <Sparkles className="h-3.5 w-3.5" />
                      计算企税预缴
                    </button>
                  )}
                  {citFilings.length > 0 && (
                    <select
                      aria-label="切换历史企税底稿"
                      value={activeCit?.id ?? ""}
                      onChange={(e) => {
                        const found = citFilings.find((x) => x.id === e.target.value);
                        if (found && bookId) {
                          void apiRequest<TaxFilingDetail>(
                            `/books/${bookId}/tax/filings/${found.id}`,
                          ).then((d) => setActiveCit(d));
                        }
                      }}
                      className="rounded border border-slate-200 px-2 py-1"
                    >
                      {citFilings.map((f) => (
                        <option key={f.id} value={f.id}>
                          {f.period_key}（{formatMoneyStr(f.total_tax_due)} 元）
                        </option>
                      ))}
                    </select>
                  )}
                </div>
                {canEdit && (
                  <button
                    type="button"
                    onClick={() => setAdjDrawerOpen(true)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    新增纳税调整
                  </button>
                )}
              </div>
              <div className="grid gap-2.5 sm:grid-cols-3 lg:grid-cols-5 border-t border-slate-100 pt-3">
                <label className="space-y-1">
                  <span className="text-slate-500">累计收入（覆盖）</span>
                  <input
                    value={citOverrides.ytd_revenue}
                    onChange={(e) =>
                      setCitOverrides((p) => ({ ...p, ytd_revenue: e.target.value }))
                    }
                    placeholder="利润表行1"
                    className="num w-full rounded border border-slate-200 px-2.5 py-1 font-mono"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-slate-500">累计成本（覆盖）</span>
                  <input
                    value={citOverrides.ytd_cost}
                    onChange={(e) => setCitOverrides((p) => ({ ...p, ytd_cost: e.target.value }))}
                    placeholder="利润表行2"
                    className="num w-full rounded border border-slate-200 px-2.5 py-1 font-mono"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-slate-500">账面利润总额（覆盖）</span>
                  <input
                    value={citOverrides.ytd_book_profit}
                    onChange={(e) =>
                      setCitOverrides((p) => ({ ...p, ytd_book_profit: e.target.value }))
                    }
                    placeholder="利润表行30"
                    className="num w-full rounded border border-slate-200 px-2.5 py-1 font-mono"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-slate-500">从业人数（覆盖）</span>
                  <input
                    value={citOverrides.employee_count}
                    onChange={(e) =>
                      setCitOverrides((p) => ({ ...p, employee_count: e.target.value }))
                    }
                    placeholder="花名册在职"
                    className="num w-full rounded border border-slate-200 px-2.5 py-1 font-mono"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-slate-500">资产总额（覆盖）</span>
                  <input
                    value={citOverrides.total_assets}
                    onChange={(e) =>
                      setCitOverrides((p) => ({ ...p, total_assets: e.target.value }))
                    }
                    placeholder="资产负债表"
                    className="num w-full rounded border border-slate-200 px-2.5 py-1 font-mono"
                  />
                </label>
              </div>
            </div>

            {activeCit && (
              <>
                <StatStrip
                  items={[
                    {
                      label: "应纳税所得额",
                      value: formatRmb(activeCit.taxable_base),
                    },
                    {
                      label: "小微/高新减免税额",
                      value: formatRmb(activeCit.tax_reduction),
                      tone: "indigo",
                    },
                    {
                      label: "本期应补所得税额",
                      value: formatRmb(activeCit.total_tax_due),
                      tone: "success",
                    },
                    {
                      label: "小微企业资格判定",
                      value: activeCit.calc_breakdown.small_low_profit_eligible ? (
                        <span className="text-sm font-medium text-[#16794d]">
                          符合（实际税率 5%）
                        </span>
                      ) : (
                        <span className="text-sm font-medium text-amber-700">
                          不适用（{activeCit.calc_breakdown.applied_mode}）
                        </span>
                      ),
                    },
                  ]}
                />
                {renderFilingActionBar("CIT", activeCit)}
                <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
                  <table className="fin-table">
                    <thead>
                      <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                        <th className="w-16 px-3 py-2 text-center font-medium">行次</th>
                        <th className="px-3 py-2 text-left font-medium">A 类预缴项目</th>
                        <th className="px-3 py-2 text-right font-medium">申报金额（元）</th>
                        <th className="px-3 py-2 text-left font-medium">口径说明</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {(activeCit.calc_breakdown.declaration_rows ?? []).map((r) => (
                        <tr key={r.row_no}>
                          <td className="num px-3 py-2 text-center font-mono text-slate-400">
                            {r.row_no}
                          </td>
                          <td className="px-3 py-2 font-medium text-slate-800">{r.item}</td>
                          <td className="num px-3 py-2 text-right font-mono font-semibold text-slate-900">
                            {formatRmb(r.amount)}
                          </td>
                          <td className="px-3 py-2 text-slate-500">{r.hint}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}

            {/* 纳税调整明细台账 */}
            <div className="overflow-hidden rounded-xl border border-[#e3e7f1] bg-white">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3 text-xs">
                <span className="font-semibold text-slate-800">纳税调整台账（{adjs.length} 条）</span>
                <span className="num font-mono text-slate-600">
                  调增 {formatCents(adjSummary.addBack, true)} · 调减{" "}
                  {formatCents(adjSummary.deduction, true)} · 补亏{" "}
                  {formatCents(adjSummary.loss, true)}
                </span>
              </div>
              <table className="fin-table">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                    <th className="px-3 py-2 text-left font-medium">期间</th>
                    <th className="px-3 py-2 text-left font-medium">类别</th>
                    <th className="px-3 py-2 text-left font-medium">调整项目</th>
                    <th className="px-3 py-2 text-right font-medium">调整额</th>
                    <th className="px-3 py-2 text-left font-medium">政策依据</th>
                    <th className="px-3 py-2 text-right font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {adjs.length === 0 && (
                    <tr>
                      <td colSpan={6} className="py-8 text-center text-slate-400">
                        暂无纳税调整记录
                      </td>
                    </tr>
                  )}
                  {adjs.map((a) => (
                    <tr key={a.id}>
                      <td className="num px-3 py-2 font-mono">{a.period_key}</td>
                      <td className="px-3 py-2">{ADJ_CAT_LABELS[a.category] ?? a.category}</td>
                      <td className="px-3 py-2 font-medium text-slate-800">{a.item_name}</td>
                      <td className="num px-3 py-2 text-right font-mono">
                        {formatRmb(a.adjustment_amount)}
                      </td>
                      <td className="px-3 py-2 text-slate-500">{a.legal_basis || "-"}</td>
                      <td className="px-3 py-2 text-right">
                        {canEdit && (
                          <button
                            type="button"
                            onClick={() => void handleDeleteAdj(a.id)}
                            className="rounded border border-rose-200 px-2 py-0.5 text-[11px] text-rose-700 hover:bg-rose-50"
                          >
                            <Trash2 className="mr-0.5 inline h-3 w-3" />
                            删除
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* 页签 3：印花税与财产行为税 */}
        {tab === "stamp" && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#e3e7f1] bg-white p-4 text-xs">
              <div className="flex flex-wrap items-center gap-2.5">
                <PeriodInput
                  value={stampPeriodFilter}
                  onChange={setStampPeriodFilter}
                  allowClear
                  showSteppers={false}
                  label=""
                  placeholder="全部期间"
                  ariaLabel="印花税筛选期间"
                />
                <button
                  type="button"
                  onClick={() => void handleExportStamp()}
                  className="inline-flex items-center gap-1 rounded-lg border border-[#d5dced] bg-[#eef0f7] px-3 py-1.5 font-medium text-[#3c436b] hover:bg-[#e3e7f1]"
                >
                  <Download className="h-3.5 w-3.5" />
                  导出税源 Excel
                </button>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {canEdit && selectedStampIds.size > 0 && (
                  <>
                    {canChief && (
                      <label className="inline-flex items-center gap-1 text-slate-600">
                        <input
                          type="checkbox"
                          checked={stampAutoPost}
                          onChange={(e) => setStampAutoPost(e.target.checked)}
                        />
                        自动过账
                      </label>
                    )}
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleGenStampVoucher()}
                      className="inline-flex items-center gap-1 rounded-lg bg-[#168a5a] px-3 py-1.5 font-medium text-white hover:bg-[#12744b]"
                    >
                      <Wand2 className="h-3.5 w-3.5" />
                      汇总生成计提凭证（{selectedStampIds.size}）
                    </button>
                  </>
                )}
                {canEdit && (
                  <button
                    type="button"
                    onClick={() => setStampDrawerOpen(true)}
                    className="inline-flex items-center gap-1 rounded-lg bg-[#3c436b] px-3 py-1.5 font-medium text-white hover:bg-[#2f3557]"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    登记合同/税源
                  </button>
                )}
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-xl border border-[#e3e7f1] bg-white p-3.5">
                <div className="text-[11px] text-slate-500">计税金额合计</div>
                <div className="num mt-1 font-mono text-base font-semibold text-slate-900">
                  {formatRmb(stampData?.total_taxable_amount ?? "0.00")}
                </div>
              </div>
              <div className="rounded-xl border border-[#e3e7f1] bg-white p-3.5">
                <div className="text-[11px] text-slate-500">减免前税额</div>
                <div className="num mt-1 font-mono text-base font-semibold text-slate-700">
                  {formatRmb(stampData?.total_gross_tax ?? "0.00")}
                </div>
              </div>
              <div className="rounded-xl border border-[#e3e7f1] bg-white p-3.5">
                <div className="text-[11px] text-slate-500">六税两费减免</div>
                <div className="num mt-1 font-mono text-base font-semibold text-[#3c436b]">
                  {formatRmb(stampData?.total_reduction_amount ?? "0.00")}
                </div>
              </div>
              <div className="rounded-xl border border-[#e3e7f1] bg-white p-3.5">
                <div className="text-[11px] text-slate-500">实纳合计</div>
                <div className="num mt-1 font-mono text-base font-semibold text-[#16794d]">
                  {formatRmb(stampData?.total_net_tax ?? "0.00")}
                </div>
              </div>
            </div>

            <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
              <table className="fin-table">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                    <th className="w-10 px-2 py-2 text-center">选</th>
                    <th className="px-3 py-2 text-left font-medium">税种 / 税目</th>
                    <th className="px-3 py-2 text-left font-medium">合同编号 / 对方</th>
                    <th className="px-3 py-2 text-left font-medium">日期</th>
                    <th className="px-3 py-2 text-right font-medium">计税金额</th>
                    <th className="px-3 py-2 text-right font-medium">应纳税额</th>
                    <th className="px-3 py-2 text-center font-medium">凭证</th>
                    <th className="px-3 py-2 text-right font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {(stampData?.items.length ?? 0) === 0 && (
                    <tr>
                      <td colSpan={8} className="py-10 text-center text-slate-400">
                        暂无印花税或财产行为税记录，点击「登记合同/税源」新增
                      </td>
                    </tr>
                  )}
                  {(stampData?.items ?? []).map((e) => (
                    <tr key={e.id}>
                      <td className="px-2 py-2 text-center">
                        <input
                          type="checkbox"
                          disabled={Boolean(e.voucher_id)}
                          checked={selectedStampIds.has(e.id)}
                          onChange={(ev) => {
                            setSelectedStampIds((prev) => {
                              const n = new Set(prev);
                              if (ev.target.checked) n.add(e.id);
                              else n.delete(e.id);
                              return n;
                            });
                          }}
                        />
                      </td>
                      <td className="px-3 py-2">
                        <div className="font-medium text-slate-900">{e.tax_item_name}</div>
                        <div className="text-[11px] text-slate-400">
                          {TAX_KIND_LABELS[e.tax_kind] ?? e.tax_kind}
                        </div>
                      </td>
                      <td className="px-3 py-2 text-slate-600">
                        <div>{e.contract_no || "-"}</div>
                        <div className="text-[11px] text-slate-400">{e.counterparty_name || "-"}</div>
                      </td>
                      <td className="num px-3 py-2 font-mono">{e.sign_date}</td>
                      <td className="num px-3 py-2 text-right font-mono">
                        {formatRmb(e.taxable_amount)}
                      </td>
                      <td className="num px-3 py-2 text-right font-mono font-semibold text-[#16794d]">
                        {formatRmb(e.net_tax)}
                      </td>
                      <td className="px-3 py-2 text-center">
                        {e.voucher_id && e.voucher_no ? (
                          <button
                            type="button"
                            onClick={() => setVoucherDrawerId(e.voucher_id)}
                            className="num font-mono text-[#16794d] underline"
                          >
                            {e.voucher_no}
                          </button>
                        ) : (
                          <span className="text-slate-400">未生成</span>
                        )}
                      </td>
                      <td className="px-3 py-2 text-right">
                        {canEdit && !e.voucher_id && (
                          <button
                            type="button"
                            onClick={() => void handleDeleteStamp(e.id)}
                            className="rounded border border-rose-200 px-2 py-0.5 text-[11px] text-rose-700"
                          >
                            删除
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* 页签 4：税务风控体检 */}
        {tab === "health" && (
          <div className="space-y-4">
            {!hasHealthScan ? (
              <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-6 space-y-4">
                <div className="flex items-start gap-3">
                  <ShieldAlert className="h-6 w-6 shrink-0 text-amber-600" />
                  <div>
                    <h2 className="text-sm font-semibold text-slate-900">
                      税务风控体检为 PRO 及以上套餐专属功能
                    </h2>
                    <p className="mt-1 text-xs text-slate-600">
                      当前套餐（{tenant?.plan ?? "STARTER"}）未开通 <code>TAX_HEALTH_SCAN</code> 能力，升级后可一键扫描以下 8 项定量税务风险指标：
                    </p>
                  </div>
                </div>
                <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4 text-xs">
                  {HEALTH_CHECK_PREVIEW.map((name) => (
                    <div
                      key={name}
                      className="rounded-lg border border-amber-200/80 bg-white px-3 py-2 text-slate-700"
                    >
                      {name}
                    </div>
                  ))}
                </div>
              </div>
            ) : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#e3e7f1] bg-white p-4 text-xs">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <PeriodInput
                      value={healthPeriod}
                      onChange={setHealthPeriod}
                      label="扫描期间"
                      ariaLabel="扫描期间"
                    />
                    {canEdit && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleRunHealthScan()}
                        className="inline-flex items-center gap-1 rounded-lg bg-[#168a5a] px-3.5 py-1.5 font-medium text-white hover:bg-[#12744b]"
                      >
                        <ShieldCheck className="h-3.5 w-3.5" />
                        执行 8 项风险扫描
                      </button>
                    )}
                    {scans.length > 0 && (
                      <select
                        value={activeScan?.id ?? ""}
                        onChange={(e) => {
                          if (e.target.value && bookId) {
                            void apiRequest<TaxHealthScanDetail>(
                              `/books/${bookId}/tax/health-scans/${e.target.value}`,
                            ).then((d) => setActiveScan(d));
                          }
                        }}
                        className="rounded border border-slate-200 px-2 py-1"
                      >
                        {scans.map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.period} · 得分 {s.score}（{s.risk_level}）
                          </option>
                        ))}
                      </select>
                    )}
                  </div>
                </div>

                {activeScan && (
                  <div className="space-y-4">
                    <div className="grid gap-3 sm:grid-cols-4">
                      <div className="rounded-xl border border-[#e3e7f1] bg-white p-4">
                        <div className="text-[11px] text-slate-500">综合健康得分</div>
                        <div className="num mt-1 font-mono text-2xl font-bold text-slate-900">
                          {activeScan.score}
                        </div>
                      </div>
                      <div className="rounded-xl border border-[#e3e7f1] bg-white p-4">
                        <div className="text-[11px] text-slate-500">风险等级</div>
                        <div className="mt-1 text-base font-semibold">
                          {activeScan.risk_level === "HIGH" ? (
                            <span className="text-rose-600">高风险</span>
                          ) : activeScan.risk_level === "MEDIUM" ? (
                            <span className="text-amber-600">中风险</span>
                          ) : (
                            <span className="text-[#168a5a]">低风险</span>
                          )}
                        </div>
                      </div>
                      <div className="rounded-xl border border-[#e3e7f1] bg-white p-4">
                        <div className="text-[11px] text-slate-500">通过 / 警示 / 高危</div>
                        <div className="num mt-1 font-mono text-base font-semibold">
                          <span className="text-[#16794d]">{activeScan.passed_count}</span> /{" "}
                          <span className="text-amber-700">{activeScan.warn_count}</span> /{" "}
                          <span className="text-rose-600">{activeScan.high_risk_count}</span>
                        </div>
                      </div>
                      <div className="rounded-xl border border-[#e3e7f1] bg-white p-4">
                        <div className="text-[11px] text-slate-500">扫描期间</div>
                        <div className="num mt-1 font-mono text-base font-semibold text-slate-700">
                          {activeScan.period}
                        </div>
                      </div>
                    </div>

                    <div className="divide-y divide-slate-100 rounded-xl border border-[#e3e7f1] bg-white">
                      {activeScan.findings.map((f) => (
                        <div key={f.check_code} className="p-4 text-xs">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="flex items-center gap-2 font-semibold text-slate-900">
                              {f.severity === "PASS" ? (
                                <CheckCircle2 className="h-4 w-4 text-[#168a5a]" />
                              ) : f.severity === "WARN" ? (
                                <AlertTriangle className="h-4 w-4 text-amber-500" />
                              ) : (
                                <ShieldAlert className="h-4 w-4 text-rose-600" />
                              )}
                              {f.title}
                            </span>
                            <span className="num font-mono text-slate-600">
                              当前：{f.current_value} · 阈值：{f.threshold}
                            </span>
                          </div>
                          <p className="mt-1.5 text-slate-600">{f.detail}</p>
                          <p className="mt-1 text-[11px] text-[#3c436b]">建议：{f.suggestion}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
        )}

        {/* 页签 5：征期日历与税规配置 */}
        {tab === "calendar" && (
          <div className="grid gap-5 lg:grid-cols-3">
            <div className="space-y-4 lg:col-span-2">
              <div className="flex items-center justify-between rounded-xl border border-[#e3e7f1] bg-white px-4 py-3 text-xs">
                <div className="flex items-center gap-2 font-semibold text-slate-800">
                  <CalendarClock className="h-4 w-4 text-teal-600" />
                  {calYear} 年度征期日历（临期 {calendar?.upcoming_count ?? 0} · 逾期{" "}
                  {calendar?.overdue_count ?? 0}）
                </div>
                <input
                  type="number"
                  value={calYear}
                  onChange={(e) => setCalYear(Number(e.target.value) || 2026)}
                  className="num w-20 rounded border border-slate-200 px-2 py-1 font-mono"
                />
              </div>
              <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
                <table className="fin-table">
                  <thead>
                    <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                      <th className="px-3 py-2 text-left font-medium">税种</th>
                      <th className="px-3 py-2 text-left font-medium">所属期</th>
                      <th className="px-3 py-2 text-left font-medium">截止日</th>
                      <th className="px-3 py-2 text-right font-medium">应缴金额</th>
                      <th className="px-3 py-2 text-center font-medium">状态</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {(calendar?.items ?? []).map((it) => {
                      const b = STATUS_BADGES[it.status] ?? { label: it.status, cls: "" };
                      return (
                        <tr key={`${it.tax_type}-${it.period_key}`}>
                          <td className="px-3 py-2 font-medium text-slate-800">{it.tax_label}</td>
                          <td className="num px-3 py-2 font-mono">{it.period_key}</td>
                          <td className="num px-3 py-2 font-mono text-slate-600">{it.due_date}</td>
                          <td className="num px-3 py-2 text-right font-mono">
                            {formatRmb(it.total_tax_due)}
                          </td>
                          <td className="px-3 py-2 text-center">
                            <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${b.cls}`}>
                              {b.label}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="space-y-4">
              <div className="rounded-xl border border-[#e3e7f1] bg-white p-4 text-xs space-y-3">
                <h2 className="font-semibold text-slate-900">账套税务档案与风控阈值</h2>
                <label className="block space-y-1">
                  <span className="text-slate-600">城建税地区档次</span>
                  <select
                    value={profileForm.city_tier}
                    onChange={(e) =>
                      setProfileForm((p) => ({
                        ...p,
                        city_tier: e.target.value as "URBAN" | "COUNTY" | "OTHER",
                      }))
                    }
                    className="w-full rounded border border-slate-200 px-2 py-1.5"
                  >
                    <option value="URBAN">市区（7%）</option>
                    <option value="COUNTY">县城/镇（5%）</option>
                    <option value="OTHER">其他地区（1%）</option>
                  </select>
                </label>
                <label className="block space-y-1">
                  <span className="text-slate-600">企业所得税计税模式</span>
                  <select
                    value={profileForm.cit_rate_mode}
                    onChange={(e) =>
                      setProfileForm((p) => ({
                        ...p,
                        cit_rate_mode: e.target.value as
                          | "SMALL_LOW_PROFIT"
                          | "HIGH_TECH"
                          | "STANDARD",
                      }))
                    }
                    className="w-full rounded border border-slate-200 px-2 py-1.5"
                  >
                    <option value="SMALL_LOW_PROFIT">小型微利企业（5%）</option>
                    <option value="HIGH_TECH">高新技术企业（15%）</option>
                    <option value="STANDARD">标准税率（25%）</option>
                  </select>
                </label>
                <label className="block space-y-1">
                  <span className="text-slate-600">企业所得税申报频率</span>
                  <select
                    value={profileForm.cit_filing_frequency}
                    onChange={(e) =>
                      setProfileForm((p) => ({
                        ...p,
                        cit_filing_frequency: e.target.value as "QUARTERLY" | "MONTHLY",
                      }))
                    }
                    className="w-full rounded border border-slate-200 px-2 py-1.5"
                  >
                    <option value="QUARTERLY">按季预缴（推荐）</option>
                    <option value="MONTHLY">按月预缴</option>
                  </select>
                </label>
                <label className="flex items-center gap-2 text-slate-700">
                  <input
                    type="checkbox"
                    checked={profileForm.use_preferential_vat_rate}
                    onChange={(e) =>
                      setProfileForm((p) => ({
                        ...p,
                        use_preferential_vat_rate: e.target.checked,
                      }))
                    }
                  />
                  小规模启用 1% 优惠征收率
                </label>
                <label className="flex items-center gap-2 text-slate-700">
                  <input
                    type="checkbox"
                    checked={profileForm.surtax_reduction_eligible}
                    onChange={(e) =>
                      setProfileForm((p) => ({
                        ...p,
                        surtax_reduction_eligible: e.target.checked,
                      }))
                    }
                  />
                  享受六税两费减半优惠
                </label>
                <div className="grid grid-cols-2 gap-2">
                  <label className="block space-y-1">
                    <span className="text-slate-600">行业税负率下限</span>
                    <input
                      value={profileForm.industry_vat_burden_min}
                      onChange={(e) =>
                        setProfileForm((p) => ({ ...p, industry_vat_burden_min: e.target.value }))
                      }
                      placeholder="0.01"
                      className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
                    />
                  </label>
                  <label className="block space-y-1">
                    <span className="text-slate-600">行业税负率上限</span>
                    <input
                      value={profileForm.industry_vat_burden_max}
                      onChange={(e) =>
                        setProfileForm((p) => ({ ...p, industry_vat_burden_max: e.target.value }))
                      }
                      placeholder="0.08"
                      className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
                    />
                  </label>
                </div>
                <label className="block space-y-1">
                  <span className="text-slate-600">默认缴税银行科目编码</span>
                  <input
                    value={profileForm.default_bank_account_code}
                    onChange={(e) =>
                      setProfileForm((p) => ({ ...p, default_bank_account_code: e.target.value }))
                    }
                    placeholder="1002"
                    className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="text-slate-600">大额往来挂账预警阈值（元）</span>
                  <input
                    value={profileForm.large_balance_threshold}
                    onChange={(e) =>
                      setProfileForm((p) => ({ ...p, large_balance_threshold: e.target.value }))
                    }
                    className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
                  />
                </label>
                {canEdit && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleSaveProfile()}
                    className="w-full rounded-lg bg-[#168a5a] px-3 py-2 font-medium text-white hover:bg-[#12744b]"
                  >
                    保存税务档案
                  </button>
                )}
              </div>

              {adapterStatus && (
                <div className="rounded-xl border border-[#e3e7f1] bg-white p-4 text-xs space-y-2">
                  <h2 className="font-semibold text-slate-900">电子税局直连适配器</h2>
                  <div className="rounded bg-slate-50 p-2.5 text-[11px] text-slate-600">
                    当前模式：<strong>{adapterStatus.direct_filing.mode}</strong>
                    <div className="mt-1">{adapterStatus.direct_filing.description}</div>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {/* 页签 6：报税清单与电子税局栏次照抄表 */}
        {tab === "guide" && bookId && (
          <TaxFilingGuideTab
            bookId={bookId}
            defaultPeriod={activeBook.current_period}
            canEdit={canEdit}
          />
        )}

        {/* 页签 7：老板发薪与分红税负模拟器 */}
        {tab === "comp" && bookId && <OwnerCompSimTab bookId={bookId} />}
      </div>
      )}

      {/* 新增纳税调整抽屉 */}
      <Drawer
        open={adjDrawerOpen}
        onClose={() => setAdjDrawerOpen(false)}
        title="新增企业所得税纳税调整"
        footer={
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setAdjDrawerOpen(false)}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs"
            >
              取消
            </button>
            <button
              type="button"
              onClick={() => void handleCreateAdj()}
              className="rounded-lg bg-[#168a5a] px-4 py-1.5 text-xs font-medium text-white"
            >
              保存调整
            </button>
          </div>
        }
      >
        <div className="space-y-3 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="text-slate-600">调整类别</span>
              <select
                value={adjForm.category}
                onChange={(e) =>
                  setAdjForm((p) => ({
                    ...p,
                    category: e.target.value as "ADD_BACK" | "DEDUCTION" | "LOSS_CARRYFORWARD",
                  }))
                }
                className="w-full rounded border border-slate-200 px-2 py-1.5"
              >
                <option value="ADD_BACK">纳税调增</option>
                <option value="DEDUCTION">纳税调减</option>
                <option value="LOSS_CARRYFORWARD">弥补以前年度亏损</option>
              </select>
            </label>
            <div className="space-y-1">
              <span className="block text-slate-600">所属期间</span>
              <PeriodInput
                mode="month-or-quarter"
                value={adjForm.period_key}
                onChange={(val) =>
                  setAdjForm((p) => ({
                    ...p,
                    period_key: val,
                    tax_year: /^\d{4}/.test(val) ? Number(val.slice(0, 4)) : p.tax_year,
                  }))
                }
                showSteppers={false}
                fullWidth
                label=""
                ariaLabel="所属期间"
              />
            </div>
          </div>
          <label className="block space-y-1">
            <span className="text-slate-600">项目名称</span>
            <input
              value={adjForm.item_name}
              onChange={(e) => setAdjForm((p) => ({ ...p, item_name: e.target.value }))}
              className="w-full rounded border border-slate-200 px-2.5 py-1.5"
            />
          </label>
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="text-slate-600">账面金额</span>
              <input
                value={adjForm.book_amount}
                onChange={(e) => setAdjForm((p) => ({ ...p, book_amount: e.target.value }))}
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">税法允许额</span>
              <input
                value={adjForm.tax_allowed_amount}
                onChange={(e) => setAdjForm((p) => ({ ...p, tax_allowed_amount: e.target.value }))}
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
          </div>
          <label className="block space-y-1">
            <span className="text-slate-600">直接指定调整额（可选）</span>
            <input
              value={adjForm.adjustment_amount}
              onChange={(e) => setAdjForm((p) => ({ ...p, adjustment_amount: e.target.value }))}
              className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-slate-600">政策依据</span>
            <input
              value={adjForm.legal_basis}
              onChange={(e) => setAdjForm((p) => ({ ...p, legal_basis: e.target.value }))}
              className="w-full rounded border border-slate-200 px-2.5 py-1.5"
            />
          </label>
        </div>
      </Drawer>

      {/* 新增印花税税源抽屉 */}
      <Drawer
        open={stampDrawerOpen}
        onClose={() => setStampDrawerOpen(false)}
        title="登记印花税 / 财产行为税税源"
        footer={
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setStampDrawerOpen(false)}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs"
            >
              取消
            </button>
            <button
              type="button"
              onClick={() => void handleCreateStamp()}
              className="rounded-lg bg-[#168a5a] px-4 py-1.5 text-xs font-medium text-white"
            >
              确认登记
            </button>
          </div>
        }
      >
        <div className="space-y-3 text-xs">
          <label className="block space-y-1">
            <span className="text-slate-600">税种</span>
            <select
              value={stampForm.tax_kind}
              onChange={(e) => {
                const kind = e.target.value as
                  | "STAMP_DUTY"
                  | "PROPERTY_TAX"
                  | "LAND_USE_TAX"
                  | "VEHICLE_VESSEL_TAX";
                const defaults: Record<
                  typeof kind,
                  { code: string; name: string; rate: string }
                > = {
                  STAMP_DUTY: { code: "SALES_PURCHASE", name: "", rate: "" },
                  PROPERTY_TAX: { code: "PROPERTY_VALUE", name: "房产税从价计征", rate: "0.012" },
                  LAND_USE_TAX: { code: "LAND_AREA", name: "城镇土地使用税", rate: "0.01" },
                  VEHICLE_VESSEL_TAX: { code: "VEHICLE_ANNUAL", name: "车船税年度计提", rate: "1" },
                };
                const def = defaults[kind];
                setStampForm((p) => ({
                  ...p,
                  tax_kind: kind,
                  tax_item_code: def.code,
                  tax_item_name: def.name,
                  tax_rate: def.rate,
                }));
              }}
              className="w-full rounded border border-slate-200 px-2 py-1.5"
            >
              <option value="STAMP_DUTY">印花税</option>
              <option value="PROPERTY_TAX">房产税</option>
              <option value="LAND_USE_TAX">城镇土地使用税</option>
              <option value="VEHICLE_VESSEL_TAX">车船税</option>
            </select>
          </label>
          {stampForm.tax_kind === "STAMP_DUTY" ? (
            <label className="block space-y-1">
              <span className="text-slate-600">税目（自动匹配现行税率与六税两费减半）</span>
              <select
                value={stampForm.tax_item_code}
                onChange={(e) => setStampForm((p) => ({ ...p, tax_item_code: e.target.value }))}
                className="w-full rounded border border-slate-200 px-2 py-1.5"
              >
                {STAMP_ITEMS.map((i) => (
                  <option key={i.code} value={i.code}>
                    {i.label}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <div className="grid grid-cols-2 gap-3">
              <label className="space-y-1">
                <span className="text-slate-600">税目名称</span>
                <input
                  value={stampForm.tax_item_name}
                  onChange={(e) => setStampForm((p) => ({ ...p, tax_item_name: e.target.value }))}
                  placeholder="例如 房产税从价计征"
                  className="w-full rounded border border-slate-200 px-2.5 py-1.5"
                />
              </label>
              <label className="space-y-1">
                <span className="text-slate-600">适用税率（小数）</span>
                <input
                  value={stampForm.tax_rate}
                  onChange={(e) => setStampForm((p) => ({ ...p, tax_rate: e.target.value }))}
                  placeholder="例如 0.012"
                  className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
                />
              </label>
            </div>
          )}
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1">
              <span className="block text-slate-600">签订日期</span>
              <DatePicker
                value={stampForm.sign_date}
                onChange={(next) => setStampForm((p) => ({ ...p, sign_date: next }))}
                ariaLabel="签订日期"
              />
            </div>
            <label className="space-y-1">
              <span className="text-slate-600">计税金额（元）</span>
              <input
                value={stampForm.taxable_amount}
                onChange={(e) => setStampForm((p) => ({ ...p, taxable_amount: e.target.value }))}
                placeholder="例如 500000.00"
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
          </div>
          <label className="block space-y-1">
            <span className="text-slate-600">合同编号</span>
            <input
              value={stampForm.contract_no}
              onChange={(e) => setStampForm((p) => ({ ...p, contract_no: e.target.value }))}
              className="w-full rounded border border-slate-200 px-2.5 py-1.5"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-slate-600">对方单位</span>
            <input
              value={stampForm.counterparty_name}
              onChange={(e) => setStampForm((p) => ({ ...p, counterparty_name: e.target.value }))}
              className="w-full rounded border border-slate-200 px-2.5 py-1.5"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-slate-600">备注（可选）</span>
            <input
              value={stampForm.remark}
              onChange={(e) => setStampForm((p) => ({ ...p, remark: e.target.value }))}
              placeholder="税源说明或计税依据备注"
              className="w-full rounded border border-slate-200 px-2.5 py-1.5"
            />
          </label>
        </div>
      </Drawer>

      {/* 标记已申报抽屉 */}
      <Drawer
        open={Boolean(fileTarget)}
        onClose={() => setFileTarget(null)}
        title={fileTarget ? `登记已申报：${fileTarget.period_key}` : "登记已申报"}
        footer={
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setFileTarget(null)}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs"
            >
              取消
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleMarkFiled()}
              className="rounded-lg bg-[#168a5a] px-4 py-1.5 text-xs font-medium text-white"
            >
              确认登记
            </button>
          </div>
        }
      >
        <div className="space-y-3 text-xs">
          <label className="block space-y-1">
            <span className="text-slate-600">电子税局申报回执号</span>
            <input
              value={receiptNo}
              onChange={(e) => setReceiptNo(e.target.value)}
              placeholder="例如 ETAX-2026Q4-0001"
              className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
            />
          </label>
          {canChief && (
            <label className="inline-flex items-center gap-2 text-slate-700">
              <input
                type="checkbox"
                checked={lockOnFile}
                onChange={(e) => setLockOnFile(e.target.checked)}
              />
              同步启用 TAX 税期自动锁账（防止已申报期间被修改）
            </label>
          )}
        </div>
      </Drawer>

      <VoucherDetailDrawer
        open={Boolean(voucherDrawerId)}
        voucherId={voucherDrawerId}
        onClose={() => setVoucherDrawerId(null)}
      />
    </AppShell>
  );
}
