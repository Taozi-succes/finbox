"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, ArrowRight, CheckCircle2, Sparkles } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { PageHeader, StatStrip } from "@/components/UiPrimitives";
import { Alert } from "@/components/ui/alert";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { PeriodInput } from "@/components/ui/period-input";
import {
  ApiError,
  apiRequest,
  createIdempotencyKey,
  type AccountingStandard,
  type BookCreatedResponse,
  type TaxpayerType,
  type VatFrequency,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function SetupWizardPage() {
  const router = useRouter();
  const { refreshBooks } = useAuth();

  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [name, setName] = useState("");
  const [creditCode, setCreditCode] = useState("");
  const [startPeriod, setStartPeriod] = useState("2026-01");
  const [regionCode, setRegionCode] = useState("310000");

  const [standard, setStandard] = useState<AccountingStandard>("SMALL_ENTERPRISE");
  const [taxpayerType, setTaxpayerType] = useState<TaxpayerType>("SMALL_SCALE");
  const [vatFrequency, setVatFrequency] = useState<VatFrequency>("QUARTERLY");

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<BookCreatedResponse | null>(null);

  const handleStep1Next = (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const cleanedCode = creditCode.trim().toUpperCase();
    if (name.trim().length < 2) {
      setError("企业名称至少 2 个字符");
      return;
    }
    if (!/^[0-9A-Z]{18}$/.test(cleanedCode)) {
      setError("统一社会信用代码须为 18 位大写字母或数字");
      return;
    }
    if (!/^[0-9]{4}-(0[1-9]|1[0-2])$/.test(startPeriod.trim())) {
      setError("启用会计期间格式须为 YYYY-MM（例如 2026-01）");
      return;
    }
    setCreditCode(cleanedCode);
    setStep(2);
  };

  const handleCreate = async () => {
    setError(null);
    setSubmitting(true);
    try {
      const data = await apiRequest<BookCreatedResponse>("/books", {
        method: "POST",
        idempotencyKey: createIdempotencyKey(),
        body: {
          name: name.trim(),
          credit_code: creditCode.trim().toUpperCase(),
          accounting_standard: standard,
          taxpayer_type: taxpayerType,
          vat_filing_frequency: vatFrequency,
          start_period: startPeriod.trim(),
          region_code: regionCode.trim() || "310000",
        },
      });
      await refreshBooks(data.id);
      setCreated(data);
      setStep(3);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "建账失败，请稍后重试");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <AppShell>
      <div className="mx-auto max-w-3xl space-y-6">
        <PageHeader title="新建账套" />

        {/* 步骤指示条 */}
        <div className="grid grid-cols-3 gap-3 border-b border-[#eceef4] pb-5">
          {[
            { num: 1, label: "企业主体信息" },
            { num: 2, label: "准则与纳税身份" },
            { num: 3, label: "初始化完成" },
          ].map((s) => {
            const active = step === s.num;
            const done = step > s.num;
            return (
              <div
                key={s.num}
                className={`flex items-center gap-2.5 rounded-xl border px-4 py-2.5 text-xs font-medium transition ${
                  active
                    ? "border-[#168a5a]/40 bg-[#f3f9f6] text-[#16794d]"
                    : done
                      ? "border-[#d3e8dc] bg-[#f7fbf9] text-[#16794d]"
                      : "border-[#eceef4] bg-[#fafbfe] text-[#8a92a6]"
                }`}
              >
                <span
                  className={`num flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold ${
                    active || done
                      ? "bg-[#168a5a] text-white"
                      : "bg-[#e9edf7] text-[#8a92a6]"
                  }`}
                >
                  {done ? "✓" : s.num}
                </span>
                <span className="truncate">{s.label}</span>
              </div>
            );
          })}
        </div>

        {error && <Alert tone="danger">{error}</Alert>}

        <div className="rounded-xl border border-[#e3e7f1] bg-white p-6">
          {step === 1 && (
            <form onSubmit={handleStep1Next} className="space-y-4">
              <div>
                <label className="mb-1 block text-xs font-medium text-[#525b73]">
                  企业全称 <span className="text-rose-500">*</span>
                </label>
                <Input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="例如：上海星辰信息技术有限公司"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-[#525b73]">
                  统一社会信用代码（18 位）<span className="text-rose-500">*</span>
                </label>
                <Input
                  required
                  maxLength={18}
                  value={creditCode}
                  onChange={(e) => setCreditCode(e.target.value.toUpperCase())}
                  placeholder="91310000MA1K88888X"
                  className="font-mono uppercase"
                />
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-medium text-[#525b73]">
                    启用会计期间
                  </label>
                  <PeriodInput
                    required
                    value={startPeriod}
                    onChange={setStartPeriod}
                    showSteppers={false}
                    fullWidth
                    label=""
                    placeholder="2026-01"
                    ariaLabel="启用会计期间"
                    className="h-[38px] text-sm"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-[#525b73]">
                    主管税务地区编码
                  </label>
                  <Input
                    value={regionCode}
                    onChange={(e) => setRegionCode(e.target.value)}
                    placeholder="310000"
                    className="num font-mono"
                  />
                </div>
              </div>

              <div className="flex justify-end pt-3">
                <Button type="submit" variant="primary" size="lg">
                  下一步：选择准则与税种
                  <ArrowRight className="h-4 w-4" />
                </Button>
              </div>
            </form>
          )}

          {step === 2 && (
            <div className="space-y-6">
              <div>
                <div className="mb-2 text-xs font-medium text-[#525b73]">会计准则</div>
                <div className="grid gap-3 sm:grid-cols-2">
                  {[
                    {
                      code: "SMALL_ENTERPRISE" as const,
                      title: "《小企业会计准则》",
                      meta: "115 个标准科目 · 财会〔2011〕17号",
                    },
                    {
                      code: "ENTERPRISE" as const,
                      title: "《企业会计准则》",
                      meta: "131 个标准科目",
                    },
                  ].map((opt) => (
                    <button
                      key={opt.code}
                      type="button"
                      onClick={() => setStandard(opt.code)}
                      className={`rounded-xl border p-4 text-left transition ${
                        standard === opt.code
                          ? "border-[#168a5a] bg-[#f3f9f6] ring-1 ring-[#168a5a]/25"
                          : "border-[#dfe4ee] hover:border-[#b7c0d8]"
                      }`}
                    >
                      <div className="text-sm font-semibold text-[#1e2433]">{opt.title}</div>
                      <div className="mt-1 font-mono text-[11px] text-[#16794d]">{opt.meta}</div>
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <div className="mb-2 text-xs font-medium text-[#525b73]">增值税纳税人身份</div>
                <div className="grid gap-3 sm:grid-cols-2">
                  {[
                    {
                      code: "SMALL_SCALE" as const,
                      title: "小规模纳税人",
                      meta: "默认按季申报",
                      defaultFreq: "QUARTERLY" as VatFrequency,
                    },
                    {
                      code: "GENERAL" as const,
                      title: "一般纳税人",
                      meta: "默认按月申报",
                      defaultFreq: "MONTHLY" as VatFrequency,
                    },
                  ].map((opt) => (
                    <button
                      key={opt.code}
                      type="button"
                      onClick={() => {
                        setTaxpayerType(opt.code);
                        setVatFrequency(opt.defaultFreq);
                      }}
                      className={`rounded-xl border p-4 text-left transition ${
                        taxpayerType === opt.code
                          ? "border-[#168a5a] bg-[#f3f9f6] ring-1 ring-[#168a5a]/25"
                          : "border-[#dfe4ee] hover:border-[#b7c0d8]"
                      }`}
                    >
                      <div className="text-sm font-semibold text-[#1e2433]">{opt.title}</div>
                      <div className="mt-1 text-[11px] text-[#8a92a6]">{opt.meta}</div>
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex items-center gap-4 text-xs text-[#525b73]">
                <span className="font-medium">申报频次</span>
                {(["QUARTERLY", "MONTHLY"] as const).map((freq) => (
                  <label key={freq} className="inline-flex cursor-pointer items-center gap-1.5">
                    <input
                      type="radio"
                      checked={vatFrequency === freq}
                      onChange={() => setVatFrequency(freq)}
                    />
                    <span>{freq === "QUARTERLY" ? "按季申报" : "按月申报"}</span>
                  </label>
                ))}
              </div>

              <div className="flex items-center justify-between border-t border-[#eceef4] pt-4">
                <Button variant="outline" size="lg" onClick={() => setStep(1)}>
                  <ArrowLeft className="h-4 w-4" />
                  上一步
                </Button>
                <Button
                  variant="primary"
                  size="lg"
                  disabled={submitting}
                  onClick={() => void handleCreate()}
                >
                  <Sparkles className="h-4 w-4" />
                  {submitting ? "正在初始化…" : "一键创建账套"}
                </Button>
              </div>
            </div>
          )}

          {step === 3 && created && (
            <div className="space-y-6 text-center">
              <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-[#edf7f1] text-[#168a5a]">
                <CheckCircle2 className="h-6 w-6" />
              </div>
              <h2 className="text-lg font-medium text-[#1e2433]">
                账套「{created.name}」初始化完成
              </h2>
              <StatStrip
                className="text-left"
                items={[
                  { label: "导入科目总数", value: created.seeded_accounts_count },
                  {
                    label: "末级可记账科目",
                    value: created.seeded_leaf_accounts_count,
                    tone: "success",
                  },
                  { label: "预置税收政策", value: created.seeded_tax_policies_count },
                ]}
              />
              <div className="flex flex-wrap items-center justify-center gap-3 pt-1">
                <Link
                  href="/opening-balances"
                  className={buttonVariants({ variant: "primary", size: "lg" })}
                >
                  立即录入期初余额
                </Link>
                <Button variant="outline" size="lg" onClick={() => router.push("/accounts")}>
                  查看会计科目表
                </Button>
              </div>
            </div>
          )}
        </div>
      </div>
    </AppShell>
  );
}
