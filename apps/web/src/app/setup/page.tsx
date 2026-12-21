"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, ArrowRight, CheckCircle2, Sparkles } from "lucide-react";
import { AppShell } from "@/components/AppShell";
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
      <div className="mx-auto max-w-3xl">
        <div className="mb-6">
          <h1 className="text-xl font-semibold text-slate-900">新建企业账套（3 步冷启动向导）</h1>
          <p className="mt-1 text-xs text-slate-500">
            自动导入完整标准会计科目树、启用会计期间与 6 项版本化中国税收政策参数。
          </p>
        </div>

        {/* 步骤指示条 */}
        <div className="mb-6 grid grid-cols-3 gap-3">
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
                className={`flex items-center gap-2.5 rounded-xl border px-4 py-3 text-xs font-medium ${
                  active
                    ? "border-emerald-500 bg-emerald-50 text-emerald-800"
                    : done
                      ? "border-teal-200 bg-teal-50/60 text-teal-700"
                      : "border-slate-200 bg-white text-slate-400"
                }`}
              >
                <span
                  className={`num flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
                    active || done ? "bg-emerald-600 text-white" : "bg-slate-200 text-slate-500"
                  }`}
                >
                  {done ? "✓" : s.num}
                </span>
                <span>{s.label}</span>
              </div>
            );
          })}
        </div>

        {error && (
          <div className="mb-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">
            {error}
          </div>
        )}

        <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-xs">
          {step === 1 && (
            <form onSubmit={handleStep1Next} className="space-y-4">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  企业全称 <span className="text-rose-500">*</span>
                </label>
                <input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="例如：上海星辰信息技术有限公司"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-500/20"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  统一社会信用代码（18 位）<span className="text-rose-500">*</span>
                </label>
                <input
                  required
                  maxLength={18}
                  value={creditCode}
                  onChange={(e) => setCreditCode(e.target.value.toUpperCase())}
                  placeholder="91310000MA1K88888X"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm uppercase focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-500/20"
                />
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    启用会计期间
                  </label>
                  <input
                    required
                    value={startPeriod}
                    onChange={(e) => setStartPeriod(e.target.value)}
                    placeholder="2026-01"
                    className="num w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-500/20"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    主管税务地区编码
                  </label>
                  <input
                    value={regionCode}
                    onChange={(e) => setRegionCode(e.target.value)}
                    placeholder="310000"
                    className="num w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-500/20"
                  />
                </div>
              </div>

              <div className="flex justify-end pt-3">
                <button
                  type="submit"
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-5 py-2 text-sm font-medium text-white hover:bg-emerald-700"
                >
                  下一步：选择准则与税种
                  <ArrowRight className="h-4 w-4" />
                </button>
              </div>
            </form>
          )}

          {step === 2 && (
            <div className="space-y-6">
              <div>
                <div className="mb-2 text-xs font-semibold text-slate-700">选择会计准则</div>
                <div className="grid gap-3 sm:grid-cols-2">
                  {[
                    {
                      code: "SMALL_ENTERPRISE" as const,
                      title: "《小企业会计准则》",
                      meta: "115 个标准科目 · 财会〔2011〕17号",
                      desc: "绝大多数中小微企业及代账客户首选，1xxx~5xxx 号段简洁易用。",
                    },
                    {
                      code: "ENTERPRISE" as const,
                      title: "《企业会计准则》",
                      meta: "131 个标准科目 · 新收入/新租赁",
                      desc: "适用于大中型、融资/审计企业，含坏账准备、合同负债与递延所得税。",
                    },
                  ].map((opt) => (
                    <button
                      key={opt.code}
                      type="button"
                      onClick={() => setStandard(opt.code)}
                      className={`rounded-xl border p-4 text-left transition ${
                        standard === opt.code
                          ? "border-emerald-500 bg-emerald-50/70 ring-1 ring-emerald-500/30"
                          : "border-slate-200 hover:border-slate-300"
                      }`}
                    >
                      <div className="text-sm font-semibold text-slate-900">{opt.title}</div>
                      <div className="mt-1 font-mono text-[11px] text-teal-700">{opt.meta}</div>
                      <p className="mt-1.5 text-xs text-slate-500">{opt.desc}</p>
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <div className="mb-2 text-xs font-semibold text-slate-700">增值税纳税人身份</div>
                <div className="grid gap-3 sm:grid-cols-2">
                  {[
                    {
                      code: "SMALL_SCALE" as const,
                      title: "小规模纳税人",
                      desc: "默认按季申报，享受月 10 万 / 季 30 万免征额与征收率优惠。",
                      defaultFreq: "QUARTERLY" as VatFrequency,
                    },
                    {
                      code: "GENERAL" as const,
                      title: "一般纳税人",
                      desc: "默认按月申报，支持销项 / 进项 / 进项转出与留抵税额结转。",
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
                          ? "border-emerald-500 bg-emerald-50/70 ring-1 ring-emerald-500/30"
                          : "border-slate-200 hover:border-slate-300"
                      }`}
                    >
                      <div className="text-sm font-semibold text-slate-900">{opt.title}</div>
                      <p className="mt-1 text-xs text-slate-500">{opt.desc}</p>
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex items-center gap-4 text-xs">
                <span className="font-medium text-slate-700">申报频次：</span>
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

              <div className="flex items-center justify-between border-t border-slate-100 pt-4">
                <button
                  type="button"
                  onClick={() => setStep(1)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-4 py-2 text-sm text-slate-700 hover:bg-slate-50"
                >
                  <ArrowLeft className="h-4 w-4" />
                  上一步
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => void handleCreate()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-5 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-60"
                >
                  <Sparkles className="h-4 w-4" />
                  {submitting ? "正在初始化科目树…" : "一键创建账套"}
                </button>
              </div>
            </div>
          )}

          {step === 3 && created && (
            <div className="space-y-5 text-center">
              <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-emerald-100 text-emerald-600">
                <CheckCircle2 className="h-7 w-7" />
              </div>
              <div>
                <h2 className="text-lg font-semibold text-slate-900">
                  账套「{created.name}」初始化完成
                </h2>
                <p className="mt-1 text-xs text-slate-500">
                  已幂等写入完整会计科目树、启用会计期间及中国默认税收政策版本。
                </p>
              </div>
              <div className="grid grid-cols-3 gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
                <div>
                  <div className="text-[11px] text-slate-500">导入科目总数</div>
                  <div className="num text-xl font-semibold text-slate-900">
                    {created.seeded_accounts_count}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-slate-500">末级可记账科目</div>
                  <div className="num text-xl font-semibold text-teal-700">
                    {created.seeded_leaf_accounts_count}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-slate-500">预置税收政策</div>
                  <div className="num text-xl font-semibold text-slate-900">
                    {created.seeded_tax_policies_count}
                  </div>
                </div>
              </div>
              <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
                <Link
                  href="/opening-balances"
                  className="rounded-lg bg-emerald-600 px-5 py-2 text-sm font-medium text-white hover:bg-emerald-700"
                >
                  立即录入期初余额
                </Link>
                <button
                  type="button"
                  onClick={() => router.push("/accounts")}
                  className="rounded-lg border border-slate-200 px-4 py-2 text-sm text-slate-700 hover:bg-slate-50"
                >
                  查看会计科目表
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </AppShell>
  );
}
