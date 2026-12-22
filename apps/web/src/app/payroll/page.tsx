"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Calculator,
  CheckCircle2,
  Download,
  Edit3,
  FileSpreadsheet,
  Plus,
  RefreshCw,
  Undo2,
  UserMinus,
  Users,
  Wand2,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Drawer } from "@/components/Drawer";
import { useToast } from "@/components/ToastProvider";
import { VoucherDetailDrawer } from "@/components/VoucherDetailDrawer";
import { EmptyState, NoBookEmptyState, PageHeader, StatStrip } from "@/components/UiPrimitives";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FilterBar } from "@/components/ui/filter-bar";
import { Input } from "@/components/ui/input";
import { DatePicker } from "@/components/ui/date-picker";
import { PeriodInput } from "@/components/ui/period-input";
import { RowActionMenu } from "@/components/ui/row-action-menu";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { NativeSelect } from "@/components/ui/select";
import {
  ApiError,
  apiFetchBlob,
  apiRequest,
  createIdempotencyKey,
  type AccountItem,
  type AuxItem,
  type EmployeeItem,
  type EmployeeYtdLedger,
  type PayrollItemLine,
  type PayrollRunDetail,
  type PayrollRunSummary,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatCents, formatMoneyStr, formatRmb, toCents } from "@/lib/money";

const RUN_STATUS_BADGES: Record<string, { label: string; cls: string }> = {
  DRAFT: { label: "草稿待确认", cls: "bg-amber-50 text-amber-700 ring-1 ring-amber-600/20" },
  CONFIRMED: { label: "已确认待发放", cls: "bg-sky-50 text-sky-700 ring-1 ring-sky-600/20" },
  PAID: { label: "已生凭证/已发放", cls: "bg-[#edf7f1] text-[#16794d] ring-1 ring-[#168a5a]/20" },
};

export default function PayrollPage() {
  const { activeBook, role } = useAuth();
  const toastApi = useToast();
  const bookId = activeBook?.id ?? null;
  const canEdit =
    role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT" || role === "ACCOUNTANT";
  const canAutoPost = role === "OWNER" || role === "ADMIN" || role === "CHIEF_ACCOUNTANT";

  const [tab, setTab] = useState<"runs" | "employees">("runs");
  const [period, setPeriod] = useState("");
  const [runs, setRuns] = useState<PayrollRunSummary[]>([]);
  const [activeRun, setActiveRun] = useState<PayrollRunDetail | null>(null);
  const [employees, setEmployees] = useState<EmployeeItem[]>([]);
  const [depts, setDepts] = useState<AuxItem[]>([]);
  const [leafAccounts, setLeafAccounts] = useState<AccountItem[]>([]);
  const [autoPost, setAutoPost] = useState(false);
  const [voucherMode, setVoucherMode] = useState<"BOTH" | "ACCRUAL" | "PAYMENT">("BOTH");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [empModalOpen, setEmpModalOpen] = useState(false);
  const [editingEmp, setEditingEmp] = useState<EmployeeItem | null>(null);
  const [empForm, setEmpForm] = useState({
    name: "",
    id_number: "",
    phone: "",
    department_aux_id: "",
    expense_account_code: "",
    hire_date: "",
    base_salary: "10000.00",
    post_allowance: "0.00",
    social_security_base: "10000.00",
    housing_fund_base: "10000.00",
    ded_child_edu: "0.00",
    ded_continuing_edu: "0.00",
    ded_housing_loan: "0.00",
    ded_housing_rent: "0.00",
    ded_elderly_care: "0.00",
    ded_infant_care: "0.00",
    ded_other: "0.00",
  });

  const [editItem, setEditItem] = useState<PayrollItemLine | null>(null);
  const [itemForm, setItemForm] = useState({
    bonus: "0.00",
    overtime_pay: "0.00",
    other_allowance: "0.00",
    absence_deduction: "0.00",
    ded_child_edu: "0.00",
    ded_continuing_edu: "0.00",
    ded_housing_loan: "0.00",
    ded_housing_rent: "0.00",
    ded_elderly_care: "0.00",
    ded_infant_care: "0.00",
    remark: "",
  });

  const [resignEmp, setResignEmp] = useState<EmployeeItem | null>(null);
  const [leaveDate, setLeaveDate] = useState("");

  const [ytdOpen, setYtdOpen] = useState(false);
  const [ytdData, setYtdData] = useState<EmployeeYtdLedger | null>(null);

  const [voucherDrawerId, setVoucherDrawerId] = useState<string | null>(null);

  useEffect(() => {
    setRuns([]);
    setActiveRun(null);
    setEmployees([]);
    setDepts([]);
    setLeafAccounts([]);
    setEditItem(null);
    setResignEmp(null);
    setYtdOpen(false);
    setYtdData(null);
    setVoucherDrawerId(null);
    setError(null);
    if (activeBook) {
      const defExp = activeBook.accounting_standard === "ENTERPRISE" ? "660201" : "560201";
      setPeriod(activeBook.current_period);
      setEmpForm((p) => ({
        ...p,
        hire_date: `${activeBook.current_period}-01`,
        expense_account_code: defExp,
      }));
      setLeaveDate(`${activeBook.current_period}-20`);
    }
  }, [bookId]); // eslint-disable-line react-hooks/exhaustive-deps

  const loadAll = useCallback(async () => {
    if (!bookId) return;
    try {
      const [runList, empList, auxList, acctList] = await Promise.all([
        apiRequest<PayrollRunSummary[]>(`/books/${bookId}/payroll/runs`),
        apiRequest<EmployeeItem[]>(`/books/${bookId}/payroll/employees`),
        apiRequest<AuxItem[]>(`/books/${bookId}/aux-items?aux_type=DEPARTMENT`),
        apiRequest<AccountItem[]>(`/books/${bookId}/accounts`),
      ]);
      setRuns(runList);
      setEmployees(empList);
      setDepts(auxList.filter((d) => d.is_active));
      setLeafAccounts(acctList.filter((a) => a.is_leaf && a.is_active));
      if (runList.length > 0) {
        const target =
          (activeRun ? runList.find((r) => r.id === activeRun.id) : undefined) ??
          runList.find((r) => r.period === period) ??
          runList[0];
        const det = await apiRequest<PayrollRunDetail>(`/books/${bookId}/payroll/runs/${target.id}`);
        setActiveRun(det);
      } else {
        setActiveRun(null);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载薪酬数据失败");
    }
  }, [bookId, period, activeRun]);

  useEffect(() => {
    void loadAll();
  }, [bookId]); // eslint-disable-line react-hooks/exhaustive-deps

  const openRun = async (runId: string) => {
    if (!bookId) return;
    try {
      const det = await apiRequest<PayrollRunDetail>(`/books/${bookId}/payroll/runs/${runId}`);
      setActiveRun(det);
      setPeriod(det.period);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载工资表明细失败");
    }
  };

  const handleGenerateRun = async () => {
    if (!bookId || !period) return;
    setBusy(true);
    setError(null);
    try {
      const det = await apiRequest<PayrollRunDetail>(`/books/${bookId}/payroll/runs/generate`, {
        method: "POST",
        idempotencyKey: createIdempotencyKey(),
        body: { period },
      });
      setActiveRun(det);
      toastApi.success(`${det.period} 工资表已生成（共 ${det.employee_count} 人）`);
      const runList = await apiRequest<PayrollRunSummary[]>(`/books/${bookId}/payroll/runs`);
      setRuns(runList);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "生成工资表失败");
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmRun = async () => {
    if (!bookId || !activeRun) return;
    setBusy(true);
    setError(null);
    try {
      const det = await apiRequest<PayrollRunDetail>(
        `/books/${bookId}/payroll/runs/${activeRun.id}/confirm`,
        { method: "POST" },
      );
      setActiveRun(det);
      toastApi.success(`${det.period} 工资表已确认，可生成凭证或导出扣缴端 Excel`);
      const runList = await apiRequest<PayrollRunSummary[]>(`/books/${bookId}/payroll/runs`);
      setRuns(runList);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "确认工资表失败");
    } finally {
      setBusy(false);
    }
  };

  const handleReopenRun = async () => {
    if (!bookId || !activeRun) return;
    setBusy(true);
    setError(null);
    try {
      const det = await apiRequest<PayrollRunDetail>(
        `/books/${bookId}/payroll/runs/${activeRun.id}/reopen`,
        { method: "POST" },
      );
      setActiveRun(det);
      toastApi.success(`${det.period} 工资表已退回草稿`);
      const runList = await apiRequest<PayrollRunSummary[]>(`/books/${bookId}/payroll/runs`);
      setRuns(runList);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "撤回确认失败");
    } finally {
      setBusy(false);
    }
  };

  const handleGenerateVouchers = async () => {
    if (!bookId || !activeRun) return;
    setBusy(true);
    setError(null);
    try {
      const det = await apiRequest<PayrollRunDetail>(
        `/books/${bookId}/payroll/runs/${activeRun.id}/generate-vouchers`,
        {
          method: "POST",
          idempotencyKey: createIdempotencyKey(),
          body: {
            mode: voucherMode,
            bank_account_code: "1002",
            auto_post: canAutoPost && autoPost,
          },
        },
      );
      setActiveRun(det);
      toastApi.success(
        `${det.period} 薪酬凭证已生成${det.accrual_voucher_no ? `：计提 ${det.accrual_voucher_no}` : ""}${det.payment_voucher_no ? ` · 发放 ${det.payment_voucher_no}` : ""}`,
      );
      const runList = await apiRequest<PayrollRunSummary[]>(`/books/${bookId}/payroll/runs`);
      setRuns(runList);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "生成薪酬凭证失败");
    } finally {
      setBusy(false);
    }
  };

  const handleExportExcel = async () => {
    if (!bookId || !activeRun) return;
    try {
      const { blob } = await apiFetchBlob(
        `/books/${bookId}/payroll/runs/${activeRun.id}/export/iit-excel`,
      );
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `自然人电子税务局_正常工资薪金所得_${activeRun.period}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导出扣缴端 Excel 失败");
    }
  };

  const handleSaveEmployee = async () => {
    if (!bookId) return;
    setError(null);
    try {
      if (editingEmp) {
        await apiRequest(`/books/${bookId}/payroll/employees/${editingEmp.id}`, {
          method: "PUT",
          body: {
            name: empForm.name,
            phone: empForm.phone,
            department_aux_id: empForm.department_aux_id || null,
            expense_account_code: empForm.expense_account_code || null,
            base_salary: empForm.base_salary,
            post_allowance: empForm.post_allowance,
            social_security_base: empForm.social_security_base,
            housing_fund_base: empForm.housing_fund_base,
            ded_child_edu: empForm.ded_child_edu,
            ded_continuing_edu: empForm.ded_continuing_edu,
            ded_housing_loan: empForm.ded_housing_loan,
            ded_housing_rent: empForm.ded_housing_rent,
            ded_elderly_care: empForm.ded_elderly_care,
            ded_infant_care: empForm.ded_infant_care,
            ded_other: empForm.ded_other,
          },
        });
        toastApi.success(`员工 ${empForm.name} 档案已更新`);
      } else {
        const created = await apiRequest<EmployeeItem>(`/books/${bookId}/payroll/employees`, {
          method: "POST",
          idempotencyKey: createIdempotencyKey(),
          body: {
            ...empForm,
            department_aux_id: empForm.department_aux_id || null,
            expense_account_code: empForm.expense_account_code || null,
          },
        });
        toastApi.success(`员工 ${created.emp_code} ${created.name} 已建档`);
      }
      setEmpModalOpen(false);
      setEditingEmp(null);
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "保存员工档案失败");
    }
  };

  const handleSaveItem = async () => {
    if (!bookId || !activeRun || !editItem) return;
    setError(null);
    try {
      const det = await apiRequest<PayrollRunDetail>(
        `/books/${bookId}/payroll/runs/${activeRun.id}/items/${editItem.id}`,
        { method: "PUT", body: itemForm },
      );
      setActiveRun(det);
      setEditItem(null);
      toastApi.success(`${editItem.employee_name} 当月薪资已更新并自动重算个税`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "更新工资明细失败");
    }
  };

  const handleResign = async () => {
    if (!bookId || !resignEmp) return;
    setError(null);
    try {
      await apiRequest(`/books/${bookId}/payroll/employees/${resignEmp.id}/resign`, {
        method: "POST",
        body: { leave_date: leaveDate },
      });
      toastApi.success(`员工 ${resignEmp.name} 已办理离职并级联重算草稿工资表`);
      setResignEmp(null);
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "办理离职失败");
    }
  };

  const openYtd = async (empId: string, year?: number) => {
    if (!bookId) return;
    const targetYear = year ?? Number((period || activeBook?.current_period || "2026-12").slice(0, 4));
    setYtdOpen(true);
    setYtdData(null);
    try {
      const res = await apiRequest<EmployeeYtdLedger>(
        `/books/${bookId}/payroll/employees/${empId}/ytd?year=${targetYear}`,
      );
      setYtdData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载年度累计个税台账失败");
    }
  };

  const runBadge = activeRun
    ? RUN_STATUS_BADGES[activeRun.status] ?? { label: activeRun.status, cls: "" }
    : null;

  return (
    <AppShell>
      {!activeBook ? (
        <NoBookEmptyState />
      ) : (
      <div className="space-y-5">
        <PageHeader
          title="薪酬个税"
          actions={
            <>
              <Button variant="outline" onClick={() => void loadAll()}>
                <RefreshCw className="h-3.5 w-3.5" />
                刷新
              </Button>
              {canEdit && (
                <Button
                  variant="primary"
                  onClick={() => {
                    setEditingEmp(null);
                    setEmpForm((p) => ({
                      ...p,
                      name: "",
                      id_number: "",
                      phone: "",
                    }));
                    setEmpModalOpen(true);
                  }}
                >
                  <Plus className="h-3.5 w-3.5" />
                  新增员工
                </Button>
              )}
            </>
          }
        />

        {error && <Alert tone="danger">{error}</Alert>}

        <SegmentedControl
          value={tab}
          options={[
            { value: "runs", label: "月度工资与个税" },
            { value: "employees", label: `员工档案与社保扣除（${employees.length}）` },
          ]}
          onChange={setTab}
        />

        {tab === "runs" && (
          <div className="space-y-4">
            {/* 期间工具栏 */}
            <FilterBar
              right={
                activeRun ? (
                  <>
                    <Button
                      variant="secondary"
                      onClick={() => void handleExportExcel()}
                      className="text-[#3c436b]"
                    >
                      <Download className="h-3.5 w-3.5" />
                      导出扣缴端 Excel
                    </Button>
                    {canEdit && activeRun.status === "DRAFT" && (
                      <Button
                        variant="outline"
                        disabled={busy}
                        onClick={() => void handleConfirmRun()}
                        className="border-sky-600 bg-sky-600 text-white hover:bg-sky-700"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        确认工资表
                      </Button>
                    )}
                    {canAutoPost &&
                      activeRun.status === "CONFIRMED" &&
                      !activeRun.accrual_voucher_id &&
                      !activeRun.payment_voucher_id && (
                        <Button
                          variant="outline"
                          disabled={busy}
                          onClick={() => void handleReopenRun()}
                        >
                          <Undo2 className="h-3.5 w-3.5" />
                          撤回修改
                        </Button>
                      )}
                  </>
                ) : undefined
              }
            >
              <PeriodInput
                value={period}
                onChange={setPeriod}
                label="所属期"
                ariaLabel="工资所属期"
              />
              {canEdit && (
                <Button
                  variant="primary"
                  disabled={busy}
                  onClick={() => void handleGenerateRun()}
                >
                  <Calculator className="h-3.5 w-3.5" />
                  生成 / 重算工资表
                </Button>
              )}
              {runs.length > 0 && (
                <NativeSelect
                  value={activeRun?.id ?? ""}
                  onChange={(e) => {
                    if (e.target.value) void openRun(e.target.value);
                  }}
                >
                  {runs.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.period}（{r.employee_count}人）
                    </option>
                  ))}
                </NativeSelect>
              )}
              {runBadge && (
                <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-medium ${runBadge.cls}`}>
                  {runBadge.label}
                </span>
              )}
            </FilterBar>

            {activeRun && (
              <>
                <StatStrip
                  items={[
                    {
                      label: `应发合计（${activeRun.employee_count}人）`,
                      value: formatRmb(activeRun.total_gross_pay),
                    },
                    {
                      label: "个人五险一金",
                      value: formatCents(
                        toCents(activeRun.total_personal_social_security) +
                          toCents(activeRun.total_personal_housing_fund),
                        true,
                      ),
                    },
                    {
                      label: "单位五险一金",
                      value: formatCents(
                        toCents(activeRun.total_company_social_security) +
                          toCents(activeRun.total_company_housing_fund),
                        true,
                      ),
                      tone: "warning",
                    },
                    {
                      label: "本期代扣个税",
                      value: formatRmb(activeRun.total_iit),
                      tone: "danger",
                    },
                    {
                      label: "实发工资合计",
                      value: formatRmb(activeRun.total_net_pay),
                      tone: "success",
                    },
                  ]}
                />

                {/* 凭证生成与穿透条 */}
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#eceef4] bg-[#fafbfe] px-4 py-2.5 text-xs">
                  <div className="flex flex-wrap items-center gap-3">
                    <span className="font-medium text-[#525b73]">关联凭证：</span>
                    <span>
                      计提凭证：
                      {activeRun.accrual_voucher_id && activeRun.accrual_voucher_no ? (
                        <button
                          type="button"
                          onClick={() => setVoucherDrawerId(activeRun.accrual_voucher_id)}
                          className="num ml-1 font-mono font-semibold text-[#3c436b] underline decoration-[#c3cbe0]"
                        >
                          {activeRun.accrual_voucher_no}
                        </button>
                      ) : (
                        <span className="ml-1 text-[#8a92a6]">未生成</span>
                      )}
                    </span>
                    <span>
                      发放凭证：
                      {activeRun.payment_voucher_id && activeRun.payment_voucher_no ? (
                        <button
                          type="button"
                          onClick={() => setVoucherDrawerId(activeRun.payment_voucher_id)}
                          className="num ml-1 font-mono font-semibold text-[#3c436b] underline decoration-[#c3cbe0]"
                        >
                          {activeRun.payment_voucher_no}
                        </button>
                      ) : (
                        <span className="ml-1 text-[#8a92a6]">未生成</span>
                      )}
                    </span>
                  </div>

                  {canEdit &&
                    activeRun.status !== "DRAFT" &&
                    (!activeRun.accrual_voucher_id || !activeRun.payment_voucher_id) && (
                      <div className="flex flex-wrap items-center gap-2">
                        <NativeSelect
                          value={voucherMode}
                          onChange={(e) =>
                            setVoucherMode(e.target.value as "BOTH" | "ACCRUAL" | "PAYMENT")
                          }
                        >
                          <option value="BOTH">计提 + 发放双凭证</option>
                          <option value="ACCRUAL">仅计提凭证</option>
                          <option value="PAYMENT">仅发放凭证</option>
                        </NativeSelect>
                        {canAutoPost && (
                          <label className="inline-flex items-center gap-1 text-[#525b73]">
                            <input
                              type="checkbox"
                              checked={autoPost}
                              onChange={(e) => setAutoPost(e.target.checked)}
                            />
                            自动过账
                          </label>
                        )}
                        <Button
                          variant="primary"
                          disabled={busy}
                          onClick={() => void handleGenerateVouchers()}
                        >
                          <Wand2 className="h-3.5 w-3.5" />
                          生成工资凭证
                        </Button>
                      </div>
                    )}
                </div>

                <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
                  <table className="fin-table">
                    <thead>
                      <tr className="text-[#525b73]">
                        <th className="px-3 py-2 text-left font-medium">工号 / 姓名</th>
                        <th className="px-3 py-2 text-right font-medium">应发合计</th>
                        <th className="px-3 py-2 text-right font-medium">个人五险一金</th>
                        <th className="px-3 py-2 text-right font-medium">专项附加扣除</th>
                        <th className="px-3 py-2 text-right font-medium">累计应税所得</th>
                        <th className="px-3 py-2 text-center font-medium">税率档</th>
                        <th className="px-3 py-2 text-right font-medium">本期个税</th>
                        <th className="px-3 py-2 text-right font-medium">实发工资</th>
                        <th className="w-12 px-3 py-2 text-right font-medium" />
                      </tr>
                    </thead>
                    <tbody>
                      {activeRun.items.map((it) => {
                        const ratePct = (Number(it.tax_rate) * 100).toFixed(0);
                        const perDed = formatCents(
                          toCents(it.personal_social_security) +
                            toCents(it.personal_housing_fund),
                          false,
                        );
                        return (
                          <tr key={it.id}>
                            <td className="px-3 py-2.5">
                              <button
                                type="button"
                                onClick={() => void openYtd(it.employee_id, it.tax_year)}
                                className="text-left hover:underline"
                              >
                                <div className="num font-mono text-[11px] text-[#8a92a6]">
                                  {it.emp_code}
                                </div>
                                <div className="font-medium text-[#3c436b]">{it.employee_name}</div>
                              </button>
                            </td>
                            <td className="num px-3 py-2.5 text-right font-mono">
                              {formatMoneyStr(it.gross_pay)}
                            </td>
                            <td className="num px-3 py-2.5 text-right font-mono text-[#525b73]">
                              {formatMoneyStr(perDed)}
                            </td>
                            <td className="num px-3 py-2.5 text-right font-mono text-[#525b73]">
                              {formatMoneyStr(it.special_additional_deduction)}
                            </td>
                            <td className="num px-3 py-2.5 text-right font-mono text-[#525b73]">
                              {formatMoneyStr(it.ytd_taxable_income)}
                            </td>
                            <td className="px-3 py-2.5 text-center">
                              <span className="num rounded bg-[#f3f5fa] px-1.5 py-0.5 font-mono text-[10px] text-[#525b73]">
                                {ratePct}%
                              </span>
                            </td>
                            <td className="num px-3 py-2.5 text-right font-mono font-semibold text-rose-600">
                              {formatMoneyStr(it.current_iit)}
                            </td>
                            <td className="num px-3 py-2.5 text-right font-mono font-semibold text-[#16794d]">
                              {formatMoneyStr(it.net_pay)}
                            </td>
                            <td className="px-3 py-2.5 text-right">
                              {canEdit && activeRun.status === "DRAFT" && (
                                <Button
                                  variant="outline"
                                  size="sm"
                                  onClick={() => {
                                    setEditItem(it);
                                    setItemForm({
                                      bonus: it.bonus,
                                      overtime_pay: it.overtime_pay,
                                      other_allowance: it.other_allowance,
                                      absence_deduction: it.absence_deduction,
                                      ded_child_edu: it.ded_child_edu,
                                      ded_continuing_edu: it.ded_continuing_edu,
                                      ded_housing_loan: it.ded_housing_loan,
                                      ded_housing_rent: it.ded_housing_rent,
                                      ded_elderly_care: it.ded_elderly_care,
                                      ded_infant_care: it.ded_infant_care,
                                      remark: it.remark,
                                    });
                                  }}
                                >
                                  <Edit3 className="h-3 w-3" />
                                  调整
                                </Button>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </>
            )}

            {!activeRun && (
              <EmptyState
                icon={<Users className="h-6 w-6 text-[#8a92a6]" />}
                title="暂无月度工资表"
              />
            )}
          </div>
        )}

        {tab === "employees" && (
          employees.length === 0 ? (
            <EmptyState
              icon={<Users className="h-6 w-6 text-[#8a92a6]" />}
              title="暂无员工档案"
              action={
                canEdit ? (
                  <Button variant="primary" onClick={() => setEmpModalOpen(true)}>
                    <Plus className="h-3.5 w-3.5" />
                    新增员工
                  </Button>
                ) : undefined
              }
            />
          ) : (
            <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
              <table className="fin-table">
                <thead>
                  <tr className="text-[#525b73]">
                    <th className="px-3 py-2 text-left font-medium">工号 / 姓名</th>
                    <th className="px-3 py-2 text-left font-medium">证照号码</th>
                    <th className="px-3 py-2 text-left font-medium">部门 / 费用科目</th>
                    <th className="px-3 py-2 text-left font-medium">入职日期</th>
                    <th className="px-3 py-2 text-right font-medium">基本工资</th>
                    <th className="px-3 py-2 text-right font-medium">社保/公积金基数</th>
                    <th className="px-3 py-2 text-right font-medium">专项附加/月</th>
                    <th className="px-3 py-2 text-center font-medium">状态</th>
                    <th className="w-12 px-3 py-2 text-right font-medium" />
                  </tr>
                </thead>
                <tbody>
                  {employees.map((e) => (
                    <tr key={e.id}>
                      <td className="px-3 py-2.5">
                        <div className="num font-mono text-[11px] text-[#8a92a6]">{e.emp_code}</div>
                        <div className="font-medium text-[#1e2433]">{e.name}</div>
                      </td>
                      <td className="num px-3 py-2.5 font-mono text-[#525b73]">{e.id_number}</td>
                      <td className="px-3 py-2.5 text-[#525b73]">
                        {e.department_name ?? "默认部门"} ·{" "}
                        <span className="num font-mono">{e.expense_account_code}</span>
                      </td>
                      <td className="num px-3 py-2.5 text-[#525b73]">{e.hire_date}</td>
                      <td className="num px-3 py-2.5 text-right font-mono">
                        {formatMoneyStr(e.base_salary)}
                      </td>
                      <td className="num px-3 py-2.5 text-right font-mono text-[#525b73]">
                        {formatMoneyStr(e.social_security_base)} /{" "}
                        {formatMoneyStr(e.housing_fund_base)}
                      </td>
                      <td className="num px-3 py-2.5 text-right font-mono text-[#525b73]">
                        {formatMoneyStr(e.monthly_special_additional_total)}
                      </td>
                      <td className="px-3 py-2.5 text-center">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                            e.status === "ACTIVE"
                              ? "bg-[#edf7f1] text-[#16794d]"
                              : "bg-[#f3f5fa] text-[#8a92a6]"
                          }`}
                        >
                          {e.status === "ACTIVE" ? "在职" : `离职(${e.leave_date ?? ""})`}
                        </span>
                      </td>
                      <td className="px-3 py-2.5 text-right">
                        <RowActionMenu
                          items={[
                            {
                              label: "个税台账",
                              icon: <FileSpreadsheet className="h-3.5 w-3.5 text-[#3c436b]" />,
                              onSelect: () => void openYtd(e.id),
                            },
                            {
                              label: "编辑",
                              icon: <Edit3 className="h-3.5 w-3.5 text-[#8a92a6]" />,
                              hidden: !canEdit,
                              onSelect: () => {
                                setEditingEmp(e);
                                setEmpForm({
                                  name: e.name,
                                  id_number: e.id_number,
                                  phone: e.phone,
                                  department_aux_id: e.department_aux_id ?? "",
                                  expense_account_code: e.expense_account_code,
                                  hire_date: e.hire_date,
                                  base_salary: e.base_salary,
                                  post_allowance: e.post_allowance,
                                  social_security_base: e.social_security_base,
                                  housing_fund_base: e.housing_fund_base,
                                  ded_child_edu: e.ded_child_edu,
                                  ded_continuing_edu: e.ded_continuing_edu,
                                  ded_housing_loan: e.ded_housing_loan,
                                  ded_housing_rent: e.ded_housing_rent,
                                  ded_elderly_care: e.ded_elderly_care,
                                  ded_infant_care: e.ded_infant_care,
                                  ded_other: e.ded_other,
                                });
                                setEmpModalOpen(true);
                              },
                            },
                            {
                              label: "离职",
                              icon: <UserMinus className="h-3.5 w-3.5" />,
                              danger: true,
                              hidden: !canEdit || e.status !== "ACTIVE",
                              onSelect: () => setResignEmp(e),
                            },
                          ]}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        )}
      </div>
      )}

      {/* 新增/编辑员工抽屉 */}
      <Drawer
        open={empModalOpen}
        onClose={() => setEmpModalOpen(false)}
        title={editingEmp ? `编辑员工：${editingEmp.name}` : "新增员工档案"}
        widthClass="max-w-xl"
        footer={
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setEmpModalOpen(false)}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs"
            >
              取消
            </button>
            <button
              type="button"
              onClick={() => void handleSaveEmployee()}
              className="rounded-lg bg-[#168a5a] px-4 py-1.5 text-xs font-medium text-white hover:bg-[#12744b]"
            >
              保存员工
            </button>
          </div>
        }
      >
        <div className="space-y-3 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="text-slate-600">姓名 *</span>
              <input
                value={empForm.name}
                onChange={(e) => setEmpForm((p) => ({ ...p, name: e.target.value }))}
                placeholder="例如：李明"
                className="w-full rounded border border-slate-200 px-2.5 py-1.5"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">身份证号码 *</span>
              <input
                disabled={Boolean(editingEmp)}
                value={empForm.id_number}
                onChange={(e) => setEmpForm((p) => ({ ...p, id_number: e.target.value }))}
                placeholder="18 位身份证号"
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono disabled:bg-slate-50"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">入职日期 *</span>
              <DatePicker
                disabled={Boolean(editingEmp)}
                value={empForm.hire_date}
                onChange={(next) => setEmpForm((p) => ({ ...p, hire_date: next }))}
                ariaLabel="入职日期"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">所属部门</span>
              <select
                value={empForm.department_aux_id}
                onChange={(e) => setEmpForm((p) => ({ ...p, department_aux_id: e.target.value }))}
                className="w-full rounded border border-slate-200 px-2 py-1.5"
              >
                <option value="">自动匹配默认部门</option>
                {depts.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.code} {d.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">基本工资</span>
              <input
                value={empForm.base_salary}
                onChange={(e) => setEmpForm((p) => ({ ...p, base_salary: e.target.value }))}
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">岗位津贴</span>
              <input
                value={empForm.post_allowance}
                onChange={(e) => setEmpForm((p) => ({ ...p, post_allowance: e.target.value }))}
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">社保缴费基数</span>
              <input
                value={empForm.social_security_base}
                onChange={(e) =>
                  setEmpForm((p) => ({ ...p, social_security_base: e.target.value }))
                }
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-600">公积金缴费基数</span>
              <input
                value={empForm.housing_fund_base}
                onChange={(e) => setEmpForm((p) => ({ ...p, housing_fund_base: e.target.value }))}
                className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
              />
            </label>
          </div>
          <label className="block space-y-1">
            <span className="text-slate-600">薪酬归属费用科目</span>
            <select
              value={empForm.expense_account_code}
              onChange={(e) =>
                setEmpForm((p) => ({ ...p, expense_account_code: e.target.value }))
              }
              className="w-full rounded border border-slate-200 px-2 py-1.5"
            >
              {leafAccounts.map((a) => (
                <option key={a.id} value={a.code}>
                  {a.code} {a.name}
                </option>
              ))}
            </select>
          </label>
          <div className="border-t border-slate-100 pt-2">
            <div className="mb-2 font-medium text-slate-700">专项附加扣除月度标准（元）</div>
            <div className="grid grid-cols-3 gap-2">
              <label className="space-y-1">
                <span className="text-slate-500">子女教育</span>
                <input
                  value={empForm.ded_child_edu}
                  onChange={(e) => setEmpForm((p) => ({ ...p, ded_child_edu: e.target.value }))}
                  className="num w-full rounded border border-slate-200 px-2 py-1 font-mono"
                />
              </label>
              <label className="space-y-1">
                <span className="text-slate-500">住房租金</span>
                <input
                  value={empForm.ded_housing_rent}
                  onChange={(e) => setEmpForm((p) => ({ ...p, ded_housing_rent: e.target.value }))}
                  className="num w-full rounded border border-slate-200 px-2 py-1 font-mono"
                />
              </label>
              <label className="space-y-1">
                <span className="text-slate-500">住房贷款利息</span>
                <input
                  value={empForm.ded_housing_loan}
                  onChange={(e) => setEmpForm((p) => ({ ...p, ded_housing_loan: e.target.value }))}
                  className="num w-full rounded border border-slate-200 px-2 py-1 font-mono"
                />
              </label>
              <label className="space-y-1">
                <span className="text-slate-500">赡养老人</span>
                <input
                  value={empForm.ded_elderly_care}
                  onChange={(e) => setEmpForm((p) => ({ ...p, ded_elderly_care: e.target.value }))}
                  className="num w-full rounded border border-slate-200 px-2 py-1 font-mono"
                />
              </label>
              <label className="space-y-1">
                <span className="text-slate-500">继续教育</span>
                <input
                  value={empForm.ded_continuing_edu}
                  onChange={(e) =>
                    setEmpForm((p) => ({ ...p, ded_continuing_edu: e.target.value }))
                  }
                  className="num w-full rounded border border-slate-200 px-2 py-1 font-mono"
                />
              </label>
              <label className="space-y-1">
                <span className="text-slate-500">婴幼儿照护</span>
                <input
                  value={empForm.ded_infant_care}
                  onChange={(e) => setEmpForm((p) => ({ ...p, ded_infant_care: e.target.value }))}
                  className="num w-full rounded border border-slate-200 px-2 py-1 font-mono"
                />
              </label>
            </div>
          </div>
        </div>
      </Drawer>

      {/* 调整单月工资抽屉 */}
      <Drawer
        open={Boolean(editItem)}
        onClose={() => setEditItem(null)}
        title={editItem ? `调整工资：${editItem.employee_name}（${editItem.period}）` : "调整工资"}
        footer={
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setEditItem(null)}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs"
            >
              取消
            </button>
            <button
              type="button"
              onClick={() => void handleSaveItem()}
              className="rounded-lg bg-[#168a5a] px-4 py-1.5 text-xs font-medium text-white"
            >
              保存并重算
            </button>
          </div>
        }
      >
        <div className="grid grid-cols-2 gap-3 text-xs">
          <label className="space-y-1">
            <span className="text-slate-600">绩效奖金</span>
            <input
              value={itemForm.bonus}
              onChange={(e) => setItemForm((p) => ({ ...p, bonus: e.target.value }))}
              className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-600">加班费</span>
            <input
              value={itemForm.overtime_pay}
              onChange={(e) => setItemForm((p) => ({ ...p, overtime_pay: e.target.value }))}
              className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-600">其他津贴</span>
            <input
              value={itemForm.other_allowance}
              onChange={(e) => setItemForm((p) => ({ ...p, other_allowance: e.target.value }))}
              className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-600">缺勤扣款</span>
            <input
              value={itemForm.absence_deduction}
              onChange={(e) => setItemForm((p) => ({ ...p, absence_deduction: e.target.value }))}
              className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-600">子女教育扣除</span>
            <input
              value={itemForm.ded_child_edu}
              onChange={(e) => setItemForm((p) => ({ ...p, ded_child_edu: e.target.value }))}
              className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-600">继续教育扣除</span>
            <input
              value={itemForm.ded_continuing_edu}
              onChange={(e) => setItemForm((p) => ({ ...p, ded_continuing_edu: e.target.value }))}
              className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-600">住房贷款利息扣除</span>
            <input
              value={itemForm.ded_housing_loan}
              onChange={(e) => setItemForm((p) => ({ ...p, ded_housing_loan: e.target.value }))}
              className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-600">住房租金扣除</span>
            <input
              value={itemForm.ded_housing_rent}
              onChange={(e) => setItemForm((p) => ({ ...p, ded_housing_rent: e.target.value }))}
              className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-600">赡养老人扣除</span>
            <input
              value={itemForm.ded_elderly_care}
              onChange={(e) => setItemForm((p) => ({ ...p, ded_elderly_care: e.target.value }))}
              className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-600">婴幼儿照护扣除</span>
            <input
              value={itemForm.ded_infant_care}
              onChange={(e) => setItemForm((p) => ({ ...p, ded_infant_care: e.target.value }))}
              className="num w-full rounded border border-slate-200 px-2.5 py-1.5 font-mono"
            />
          </label>
          <label className="col-span-2 space-y-1">
            <span className="text-slate-600">备注</span>
            <input
              value={itemForm.remark}
              onChange={(e) => setItemForm((p) => ({ ...p, remark: e.target.value }))}
              className="w-full rounded border border-slate-200 px-2.5 py-1.5"
            />
          </label>
        </div>
      </Drawer>

      {/* 离职抽屉 */}
      <Drawer
        open={Boolean(resignEmp)}
        onClose={() => setResignEmp(null)}
        title={resignEmp ? `办理离职：${resignEmp.name}` : "办理离职"}
        footer={
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setResignEmp(null)}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs"
            >
              取消
            </button>
            <button
              type="button"
              onClick={() => void handleResign()}
              className="rounded-lg bg-rose-600 px-4 py-1.5 text-xs font-medium text-white"
            >
              确认离职
            </button>
          </div>
        }
      >
        <div className="space-y-3 text-xs">
          <div className="space-y-1">
            <span className="block text-slate-600">离职日期</span>
            <DatePicker
              value={leaveDate}
              onChange={setLeaveDate}
              ariaLabel="离职日期"
            />
          </div>
          <p className="text-[11px] text-slate-500">
            离职后将自动停止次月发薪，并级联重算离职月及后续草稿工资表的累计预扣个税。
          </p>
        </div>
      </Drawer>

      {/* 年度累计预扣个税台账抽屉 */}
      <Drawer
        open={ytdOpen}
        onClose={() => setYtdOpen(false)}
        title={ytdData ? `${ytdData.name} ${ytdData.tax_year} 年度累计预扣个税台账` : "个税台账"}
        widthClass="max-w-3xl"
      >
        {!ytdData ? (
          <div className="py-10 text-center text-xs text-slate-400">正在加载…</div>
        ) : (
          <table className="fin-table">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                <th className="px-2 py-2 text-left">期间</th>
                <th className="px-2 py-2 text-right">本期应发</th>
                <th className="px-2 py-2 text-center">累计月</th>
                <th className="px-2 py-2 text-right">累计减除</th>
                <th className="px-2 py-2 text-right">累计应税所得</th>
                <th className="px-2 py-2 text-center">税率</th>
                <th className="px-2 py-2 text-right">累计应纳</th>
                <th className="px-2 py-2 text-right">前期已扣</th>
                <th className="px-2 py-2 text-right">本期个税</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {ytdData.months.map((m) => (
                <tr key={m.period}>
                  <td className="num px-2 py-2 font-mono">{m.period}</td>
                  <td className="num px-2 py-2 text-right font-mono">
                    {formatMoneyStr(m.gross_pay)}
                  </td>
                  <td className="num px-2 py-2 text-center">{m.ytd_months}</td>
                  <td className="num px-2 py-2 text-right font-mono">
                    {formatMoneyStr(m.ytd_basic_deduction)}
                  </td>
                  <td className="num px-2 py-2 text-right font-mono">
                    {formatMoneyStr(m.ytd_taxable_income)}
                  </td>
                  <td className="num px-2 py-2 text-center font-mono">
                    {(Number(m.tax_rate) * 100).toFixed(0)}%
                  </td>
                  <td className="num px-2 py-2 text-right font-mono">
                    {formatMoneyStr(m.ytd_tax_payable)}
                  </td>
                  <td className="num px-2 py-2 text-right font-mono">
                    {formatMoneyStr(m.ytd_tax_already_withheld)}
                  </td>
                  <td className="num px-2 py-2 text-right font-mono font-semibold text-rose-600">
                    {formatMoneyStr(m.current_iit)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Drawer>

      <VoucherDetailDrawer
        open={Boolean(voucherDrawerId)}
        voucherId={voucherDrawerId}
        onClose={() => setVoucherDrawerId(null)}
      />
    </AppShell>
  );
}
