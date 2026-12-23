"use client";

import { useCallback, useEffect, useState } from "react";
import { Calculator } from "lucide-react";
import { StatStrip } from "@/components/UiPrimitives";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  ApiError,
  apiRequest,
  type OwnerCompensationSimResponse,
} from "@/lib/api";
import { formatRmb } from "@/lib/money";

export function OwnerCompSimTab({ bookId }: { bookId: string }) {
  const [form, setForm] = useState({
    pre_tax_profit_before_salary: "300000.00",
    annual_social_security_personal: "0.00",
    annual_social_security_company: "0.00",
    annual_special_additional_deduction: "0.00",
    cit_small_low_profit_eligible: true,
    custom_monthly_salary: "",
    custom_annual_bonus: "",
  });
  const [result, setResult] = useState<OwnerCompensationSimResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const runSim = useCallback(async () => {
    if (!form.pre_tax_profit_before_salary.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const res = await apiRequest<OwnerCompensationSimResponse>(
        `/books/${bookId}/tax/owner-compensation-sim`,
        {
          method: "POST",
          body: {
            pre_tax_profit_before_salary: form.pre_tax_profit_before_salary.trim(),
            annual_social_security_personal: form.annual_social_security_personal.trim() || "0.00",
            annual_social_security_company: form.annual_social_security_company.trim() || "0.00",
            annual_special_additional_deduction:
              form.annual_special_additional_deduction.trim() || "0.00",
            cit_small_low_profit_eligible: form.cit_small_low_profit_eligible,
            custom_monthly_salary: form.custom_monthly_salary.trim() || null,
            custom_annual_bonus: form.custom_annual_bonus.trim() || null,
          },
        },
      );
      setResult(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "测算失败");
    } finally {
      setBusy(false);
    }
  }, [bookId, form]);

  useEffect(() => {
    void runSim();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bookId]);

  const rec = result?.plans.find((p) => p.is_recommended) ?? null;

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-[#e3e7f1] bg-white p-4">
        <div className="grid gap-3 md:grid-cols-4">
          <div>
            <label className="mb-1 block text-xs font-medium text-[#525b73]">
              预计年税前利润（元）
            </label>
            <Input
              value={form.pre_tax_profit_before_salary}
              onChange={(e) =>
                setForm((p) => ({ ...p, pre_tax_profit_before_salary: e.target.value }))
              }
              placeholder="300000.00"
              aria-label="预计年税前利润"
              className="num font-mono"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-[#525b73]">
              个人社保公积金（年）
            </label>
            <Input
              value={form.annual_social_security_personal}
              onChange={(e) =>
                setForm((p) => ({ ...p, annual_social_security_personal: e.target.value }))
              }
              placeholder="0.00"
              className="num font-mono"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-[#525b73]">
              公司社保公积金（年）
            </label>
            <Input
              value={form.annual_social_security_company}
              onChange={(e) =>
                setForm((p) => ({ ...p, annual_social_security_company: e.target.value }))
              }
              placeholder="0.00"
              className="num font-mono"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-[#525b73]">
              专项附加扣除（年）
            </label>
            <Input
              value={form.annual_special_additional_deduction}
              onChange={(e) =>
                setForm((p) => ({ ...p, annual_special_additional_deduction: e.target.value }))
              }
              placeholder="0.00"
              className="num font-mono"
            />
          </div>
        </div>
        <div className="mt-3 flex flex-wrap items-end gap-3">
          <div className="w-40">
            <label className="mb-1 block text-xs font-medium text-[#525b73]">自定义月薪（选填）</label>
            <Input
              value={form.custom_monthly_salary}
              onChange={(e) => setForm((p) => ({ ...p, custom_monthly_salary: e.target.value }))}
              placeholder="10000.00"
              className="num font-mono"
            />
          </div>
          <div className="w-44">
            <label className="mb-1 block text-xs font-medium text-[#525b73]">
              自定义年终奖（选填）
            </label>
            <Input
              value={form.custom_annual_bonus}
              onChange={(e) => setForm((p) => ({ ...p, custom_annual_bonus: e.target.value }))}
              placeholder="36000.00"
              className="num font-mono"
            />
          </div>
          <label className="inline-flex h-9 cursor-pointer items-center gap-2 text-xs text-[#525b73]">
            <input
              type="checkbox"
              checked={form.cit_small_low_profit_eligible}
              onChange={(e) =>
                setForm((p) => ({ ...p, cit_small_low_profit_eligible: e.target.checked }))
              }
            />
            适用小微企税 5%
          </label>
          <Button variant="primary" disabled={busy} onClick={() => void runSim()}>
            <Calculator className="h-3.5 w-3.5" />
            {busy ? "测算中…" : "开始测算"}
          </Button>
        </div>
      </div>

      {error && <Alert tone="danger">{error}</Alert>}

      {result && rec && (
        <>
          <StatStrip
            items={[
              {
                label: "推荐月薪",
                value: formatRmb(rec.monthly_salary),
                meta: `年薪 ${formatRmb(rec.annual_salary)}`,
                tone: "indigo",
              },
              {
                label: "推荐年终奖",
                value: formatRmb(rec.annual_bonus),
                meta: `年终奖个税 ${formatRmb(rec.bonus_iit)}`,
                tone: "default",
              },
              {
                label: "综合税负率",
                value: `${rec.effective_tax_rate_pct}%`,
                meta: `税费合计 ${formatRmb(rec.total_tax)}`,
                tone: "success",
              },
              {
                label: "较全部分红省税",
                value: formatRmb(rec.saved_vs_all_dividend),
                meta: `老板实得 ${formatRmb(rec.net_to_owner)}`,
                tone: "success",
              },
            ]}
          />

          <div className="overflow-x-auto border-y border-[#eceef4] bg-white">
            <table className="fin-table min-w-[920px]">
              <thead>
                <tr>
                  <th className="text-left">方案</th>
                  <th className="text-right">月薪</th>
                  <th className="text-right">年终奖</th>
                  <th className="text-right">企业所得税</th>
                  <th className="text-right">工资个税</th>
                  <th className="text-right">年终奖个税</th>
                  <th className="text-right">分红个税</th>
                  <th className="text-right">综合税负</th>
                  <th className="text-right">老板实得</th>
                </tr>
              </thead>
              <tbody>
                {result.plans.map((p) => (
                  <tr key={p.plan_code} className={p.is_recommended ? "bg-[#f4fbf7]" : undefined}>
                    <td>
                      <div className="flex items-center gap-2">
                        <span className="font-medium text-[#1e2433]">{p.plan_label}</span>
                        {p.is_recommended && <Badge tone="success">最优方案</Badge>}
                      </div>
                      <div className="num text-[11px] text-[#8a92a6]">
                        综合税率 {p.effective_tax_rate_pct}%
                      </div>
                    </td>
                    <td className="num text-right font-mono">{formatRmb(p.monthly_salary)}</td>
                    <td className="num text-right font-mono">{formatRmb(p.annual_bonus)}</td>
                    <td className="num text-right font-mono">{formatRmb(p.cit_tax)}</td>
                    <td className="num text-right font-mono">{formatRmb(p.salary_iit)}</td>
                    <td className="num text-right font-mono">{formatRmb(p.bonus_iit)}</td>
                    <td className="num text-right font-mono">{formatRmb(p.dividend_iit)}</td>
                    <td className="num text-right font-mono font-semibold text-[#1e2433]">
                      {formatRmb(p.total_tax)}
                    </td>
                    <td className="num text-right font-mono font-semibold text-[#16794d]">
                      {formatRmb(p.net_to_owner)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
