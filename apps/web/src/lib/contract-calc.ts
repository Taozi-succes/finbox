import type { ContractStampDutyItemCode } from "@/lib/api";
import { centsToInput, toCents } from "@/lib/money";

export type MilestonePresetKey = "FULL" | "50_50" | "30_70" | "30_50_20" | "QUARTERLY" | "MONTHLY";

export interface MilestoneDraftRow {
  name: string;
  ratio_pct: string;
  planned_amount: string;
  due_date: string;
}

const STAMP_RATE_PPM: Record<ContractStampDutyItemCode, bigint> = {
  SALES_PURCHASE: BigInt(300),
  TECH_CONTRACT: BigInt(300),
  PROCESSING: BigInt(300),
  LEASE_CONTRACT: BigInt(1000),
  LOAN_CONTRACT: BigInt(50),
  NONE: BigInt(0),
};

const MILLION = BigInt(1000000);
const TEN_THOUSAND = BigInt(10000);

export function divRoundHalfUp(num: bigint, den: bigint): bigint {
  if (den <= BigInt(0) || num <= BigInt(0)) return BigInt(0);
  return (num * BigInt(2) + den) / (den * BigInt(2));
}

function parseRateToPpm(rateStr: string): bigint {
  const s = rateStr.trim();
  if (!s) return BigInt(0);
  if (!/^\d+(\.\d{0,6})?$/.test(s)) return BigInt(0);
  const [intPart, fracPart = ""] = s.split(".");
  return BigInt(intPart) * MILLION + BigInt(fracPart.padEnd(6, "0"));
}

export function splitTaxFromTotal(
  totalCents: bigint,
  rateStr: string,
): { exclCents: bigint; taxCents: bigint } {
  if (totalCents <= BigInt(0)) {
    return { exclCents: BigInt(0), taxCents: BigInt(0) };
  }
  const ratePpm = parseRateToPpm(rateStr);
  if (ratePpm <= BigInt(0)) {
    return { exclCents: totalCents, taxCents: BigInt(0) };
  }
  const exclCents = divRoundHalfUp(totalCents * MILLION, MILLION + ratePpm);
  return { exclCents, taxCents: totalCents - exclCents };
}

export function estimateStampDutyCents(
  baseCents: bigint,
  itemCode: ContractStampDutyItemCode,
  reductionEligible: boolean,
): { grossCents: bigint; netCents: bigint } {
  if (baseCents <= BigInt(0)) {
    return { grossCents: BigInt(0), netCents: BigInt(0) };
  }
  const ratePpm = STAMP_RATE_PPM[itemCode] ?? BigInt(0);
  if (ratePpm <= BigInt(0)) {
    return { grossCents: BigInt(0), netCents: BigInt(0) };
  }
  const grossCents = divRoundHalfUp(baseCents * ratePpm, MILLION);
  const redCents = reductionEligible ? divRoundHalfUp(grossCents, BigInt(2)) : BigInt(0);
  return { grossCents, netCents: grossCents - redCents };
}

export function inferStampDutyCode(title: string): ContractStampDutyItemCode | null {
  const s = title.trim();
  if (!s) return null;
  if (/技术|开发|软件|系统|使用权|许可|专利|研发|算法|数据/.test(s)) return "TECH_CONTRACT";
  if (/承揽|定制|加工|设计|装修|拍摄|制作/.test(s)) return "PROCESSING";
  if (/租赁|租房|租车|场地|工位|办公/.test(s)) return "LEASE_CONTRACT";
  if (/借款|贷款|融资/.test(s)) return "LOAN_CONTRACT";
  if (/买卖|采购|购销|供货|设备|硬件|商品|销售/.test(s)) return "SALES_PURCHASE";
  if (/咨询|顾问|代理|培训|推广|营销|物业|代账|运维/.test(s)) return "NONE";
  return null;
}

function parseIsoDate(iso: string): { y: number; m: number; d: number } | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso.trim());
  if (!m) return null;
  const y = Number(m[1]);
  const mo = Number(m[2]);
  const d = Number(m[3]);
  if (mo < 1 || mo > 12 || d < 1 || d > 31) return null;
  return { y, m: mo, d };
}

function daysInMonth(year: number, month1Based: number): number {
  return new Date(Date.UTC(year, month1Based, 0)).getUTCDate();
}

function formatIso(year: number, month1Based: number, day: number): string {
  return `${String(year).padStart(4, "0")}-${String(month1Based).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

export function addCalendarMonths(startIso: string, months: number): string {
  const p = parseIsoDate(startIso);
  if (!p) return "";
  const totalMonths = p.y * 12 + (p.m - 1) + months;
  const ny = Math.floor(totalMonths / 12);
  const nm = (totalMonths % 12) + 1;
  const nd = Math.min(p.d, daysInMonth(ny, nm));
  return formatIso(ny, nm, nd);
}

export function addCalendarMonthsEnd(startIso: string, months: number): string {
  const nextStart = addCalendarMonths(startIso, months);
  const np = parseIsoDate(nextStart);
  if (!np) return "";
  const dt = new Date(Date.UTC(np.y, np.m - 1, np.d - 1));
  return formatIso(dt.getUTCFullYear(), dt.getUTCMonth() + 1, dt.getUTCDate());
}

export function monthsBetweenInclusive(startIso: string, endIso: string): number {
  const a = parseIsoDate(startIso);
  const b = parseIsoDate(endIso);
  if (!a || !b) return 12;
  const diff = (b.y - a.y) * 12 + (b.m - a.m) + (b.d >= a.d - 1 ? 1 : 0);
  return Math.max(2, Math.min(12, diff || 12));
}

export function ratioToPlannedCents(totalCents: bigint, ratioStr: string): bigint {
  if (totalCents <= BigInt(0)) return BigInt(0);
  const bp = toCents(ratioStr);
  if (bp <= BigInt(0)) return BigInt(0);
  return divRoundHalfUp(totalCents * bp, TEN_THOUSAND);
}

export function plannedCentsToRatioStr(plannedCents: bigint, totalCents: bigint): string {
  if (totalCents <= BigInt(0) || plannedCents <= BigInt(0)) return "";
  const bp = divRoundHalfUp(plannedCents * TEN_THOUSAND, totalCents);
  return centsToInput(bp);
}

export function recalcMilestonesForTotal(
  rows: MilestoneDraftRow[],
  totalCents: bigint,
): MilestoneDraftRow[] {
  if (totalCents <= BigInt(0) || rows.length === 0) return rows;
  const ratioBps = rows.map((r) => toCents(r.ratio_pct));
  if (ratioBps.some((bp) => bp <= BigInt(0))) {
    return rows.map((r, i) => {
      const bp = ratioBps[i];
      if (bp <= BigInt(0)) return r;
      return { ...r, planned_amount: centsToInput(divRoundHalfUp(totalCents * bp, TEN_THOUSAND)) };
    });
  }
  const sumBp = ratioBps.reduce((a, b) => a + b, BigInt(0));
  let allocated = BigInt(0);
  return rows.map((r, idx) => {
    const isLast = idx === rows.length - 1;
    const amt =
      isLast && sumBp === TEN_THOUSAND
        ? totalCents - allocated
        : divRoundHalfUp(totalCents * ratioBps[idx], TEN_THOUSAND);
    allocated += amt;
    return { ...r, planned_amount: centsToInput(amt) };
  });
}

export function buildPresetMilestones(
  preset: MilestonePresetKey,
  totalCents: bigint,
  startIso: string,
  endIso: string,
): MilestoneDraftRow[] {
  let specs: Array<{ name: string; bp: bigint; due: string }> = [];
  if (preset === "FULL") {
    specs = [{ name: "全款", bp: TEN_THOUSAND, due: startIso }];
  } else if (preset === "50_50") {
    specs = [
      { name: "首付款", bp: BigInt(5000), due: startIso },
      { name: "尾款", bp: BigInt(5000), due: endIso },
    ];
  } else if (preset === "30_70") {
    specs = [
      { name: "首付款", bp: BigInt(3000), due: startIso },
      { name: "尾款", bp: BigInt(7000), due: endIso },
    ];
  } else if (preset === "30_50_20") {
    const mid = startIso && endIso ? addCalendarMonths(startIso, Math.max(1, Math.floor(monthsBetweenInclusive(startIso, endIso) / 2))) : "";
    specs = [
      { name: "首付款", bp: BigInt(3000), due: startIso },
      { name: "验收款", bp: BigInt(5000), due: mid },
      { name: "尾款", bp: BigInt(2000), due: endIso },
    ];
  } else {
    const count = preset === "QUARTERLY" ? 4 : monthsBetweenInclusive(startIso, endIso);
    const stepMonths = preset === "QUARTERLY" ? 3 : 1;
    const baseBp = TEN_THOUSAND / BigInt(count);
    let bpAcc = BigInt(0);
    for (let i = 0; i < count; i += 1) {
      const isLast = i === count - 1;
      const bp = isLast ? TEN_THOUSAND - bpAcc : baseBp;
      bpAcc += bp;
      const due = startIso ? addCalendarMonths(startIso, i * stepMonths) : "";
      specs.push({
        name: preset === "QUARTERLY" ? `第${i + 1}期（季付）` : `第${i + 1}期`,
        bp,
        due,
      });
    }
  }

  let allocated = BigInt(0);
  return specs.map((spec, idx) => {
    const isLast = idx === specs.length - 1;
    let planned = "";
    if (totalCents > BigInt(0)) {
      const amt = isLast
        ? totalCents - allocated
        : divRoundHalfUp(totalCents * spec.bp, TEN_THOUSAND);
      allocated += amt;
      planned = centsToInput(amt);
    }
    return {
      name: spec.name,
      ratio_pct: centsToInput(spec.bp),
      planned_amount: planned,
      due_date: spec.due,
    };
  });
}
