"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Database,
  FileText,
  HardDrive,
  ListTree,
  Lock,
  Plus,
  RefreshCw,
  Scale,
  Server,
  Sparkles,
  Tags,
  XCircle,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import {
  fetchReadyz,
  fetchStandardsMeta,
  type ReadyzData,
  type StandardsMeta,
} from "@/lib/api";
import { useAuth } from "@/lib/auth";

interface RoadmapPhase {
  phase: string;
  title: string;
  status: "done" | "planned";
  summary: string;
}

const ROADMAP: RoadmapPhase[] = [
  {
    phase: "Phase 1",
    title: "工程底座、基础设施、核心数据模型与双准则种子数据",
    status: "done",
    summary: "PostgreSQL 17 / Redis 7 / SeaweedFS、双准则科目表、6 项税规种子与 12 张核心表。",
  },
  {
    phase: "Phase 2",
    title: "多租户鉴权、RBAC、全局隔离、幂等底座、一键建账与期初试算平衡",
    status: "done",
    summary: "Argon2id+JWT 轮换、ORM 自动隔离、Idempotency-Key、3 步向导、科目/辅助核算与期初平衡。",
  },
  {
    phase: "Phase 3",
    title: "不可变复式记账引擎、键盘流凭证工作台与期末结转向导",
    status: "done",
    summary: "凭证状态机、Redis+PG 分布式锁结账与税期锁账、批量审核过账、附件与 PDF 套打。",
  },
  {
    phase: "Phase 4",
    title: "六大账簿穿透查询与公式驱动三大财务报表",
    status: "done",
    summary: "报表 → 余额 → 明细 → 凭证抽屉穿透与电子税局同口径 Excel/PDF 导出。",
  },
  {
    phase: "Phase 5",
    title: "数电票（XML/PDF/OFD）解析、银行流水 5 步状态机与智能生凭证",
    status: "done",
    summary: "文件指纹防重、规则归类、智能匹配、内部互转排除与银行余额调节表。",
  },
  {
    phase: "Phase 6",
    title: "固定资产折旧与薪酬个税中心",
    status: "done",
    summary: "固定资产卡片/处置/自动计提折旧、累计预扣七级算税与自然人扣缴端导出。",
  },
  {
    phase: "Phase 7",
    title: "中国全税种核算、风控体检与电子税局申报辅助导出",
    status: "done",
    summary: "小规模/一般纳税人增值税、六税两费、小微企税、印花税、风控体检与电子税局导出包。",
  },
  {
    phase: "Phase 8",
    title: "老板经营驾驶舱、订阅配额/私有化 License 与生产一键交付包",
    status: "planned",
    summary: "经营看板、离线 License 签名校验与数据库/对象存储自动加密备份。",
  },
];

function StatusPill({ status }: { status: "up" | "down" | "degraded" | "loading" }) {
  if (status === "up") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 ring-1 ring-emerald-600/20">
        <CheckCircle2 className="h-3 w-3" />
        在线
      </span>
    );
  }
  if (status === "degraded") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-700 ring-1 ring-amber-600/20">
        <Activity className="h-3 w-3" />
        降级
      </span>
    );
  }
  if (status === "down") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-700 ring-1 ring-rose-600/20">
        <XCircle className="h-3 w-3" />
        未连接
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-700 ring-1 ring-amber-600/20">
      <Activity className="h-3 w-3 animate-pulse" />
      探测中
    </span>
  );
}

export default function HomePage() {
  const { activeBook, books, tenant } = useAuth();
  const [loading, setLoading] = useState(true);
  const [readyz, setReadyz] = useState<ReadyzData | null>(null);
  const [readyzReachable, setReadyzReachable] = useState(false);
  const [readyzError, setReadyzError] = useState<string | undefined>();
  const [meta, setMeta] = useState<StandardsMeta | null>(null);
  const [expandedPhase, setExpandedPhase] = useState<string>("Phase 7");

  const loadStatus = useCallback(async () => {
    setLoading(true);
    const [readyRes, metaRes] = await Promise.all([fetchReadyz(), fetchStandardsMeta()]);
    setReadyz(readyRes.data);
    setReadyzReachable(readyRes.reachable);
    setReadyzError(readyRes.ok ? undefined : readyRes.error ?? "服务未就绪");
    setMeta(metaRes.data);
    setLoading(false);
  }, []);

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  const pgStatus = loading ? "loading" : readyz?.components.postgres.status ?? "down";
  const redisStatus = loading ? "loading" : readyz?.components.redis.status ?? "down";
  const storageStatus = loading ? "loading" : readyz?.components.storage.status ?? "down";
  const apiStatus = loading
    ? "loading"
    : readyz && !readyzError
      ? "up"
      : readyzReachable
        ? "degraded"
        : "down";

  return (
    <AppShell>
      <div className="space-y-6">
        {/* 可操作空状态引导 / 当前账套工作台卡片 */}
        {books.length === 0 ? (
          <section className="flex flex-col items-start justify-between gap-4 rounded-xl border border-emerald-200 bg-gradient-to-r from-emerald-50 to-teal-50/60 p-6 md:flex-row md:items-center">
            <div>
              <div className="inline-flex items-center gap-1.5 rounded-full bg-white px-2.5 py-0.5 text-xs font-medium text-emerald-700 ring-1 ring-emerald-600/20">
                <Sparkles className="h-3.5 w-3.5" />
                冷启动引导
              </div>
              <h1 className="mt-2 text-xl font-semibold text-slate-900">
                欢迎使用 {tenant?.name ?? "FinBox"}，先创建您的第一个企业账套
              </h1>
              <p className="mt-1 text-xs text-slate-600">
                3 步完成建账：自动导入《小企业会计准则》或《企业会计准则》科目树与默认税收政策，随后录入期初余额并试算平衡。
              </p>
            </div>
            <Link
              href="/setup"
              className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-emerald-600 px-5 py-2.5 text-sm font-medium text-white shadow-xs hover:bg-emerald-700"
            >
              <Plus className="h-4 w-4" />
              开始 3 步建账
            </Link>
          </section>
        ) : (
          activeBook && (
            <section className="rounded-xl border border-slate-200 bg-white p-5">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h1 className="text-lg font-semibold text-slate-900">{activeBook.name}</h1>
                    <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700 ring-1 ring-emerald-600/20">
                      {activeBook.taxpayer_type === "SMALL_SCALE" ? "小规模纳税人" : "一般纳税人"}
                    </span>
                    <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
                      {activeBook.accounting_standard === "SMALL_ENTERPRISE"
                        ? "小企业会计准则"
                        : "企业会计准则"}
                    </span>
                  </div>
                  <p className="num mt-1 font-mono text-xs text-slate-500">
                    信用代码 {activeBook.credit_code} · 启用期间 {activeBook.start_period} · 当前期间{" "}
                    {activeBook.current_period}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <span
                    className={`rounded-full px-3 py-1 text-xs font-medium ring-1 ${
                      activeBook.opening_balanced
                        ? "bg-emerald-50 text-emerald-700 ring-emerald-600/20"
                        : "bg-amber-50 text-amber-700 ring-amber-600/20"
                    }`}
                  >
                    期初余额：{activeBook.opening_balanced ? "已试算平衡" : "待录入 / 待平衡"}
                  </span>
                </div>
              </div>

              <div className="mt-4 grid gap-3 border-t border-slate-100 pt-4 sm:grid-cols-2 lg:grid-cols-3">
                <Link
                  href="/vouchers/new"
                  className="flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50/50 px-4 py-3 text-xs transition hover:border-emerald-400 hover:bg-emerald-50"
                >
                  <span className="flex items-center gap-2 font-medium text-emerald-900">
                    <FileText className="h-4 w-4 text-emerald-600" />
                    录入记账凭证（键盘流）
                  </span>
                  <ArrowRight className="h-3.5 w-3.5 text-emerald-500" />
                </Link>
                <Link
                  href="/vouchers"
                  className="flex items-center justify-between rounded-lg border border-slate-200 px-4 py-3 text-xs transition hover:border-teal-400 hover:bg-slate-50"
                >
                  <span className="flex items-center gap-2 font-medium text-slate-800">
                    <FileText className="h-4 w-4 text-teal-600" />
                    凭证工作台（审过/冲销/套打）
                  </span>
                  <ArrowRight className="h-3.5 w-3.5 text-slate-400" />
                </Link>
                <Link
                  href="/closing"
                  className="flex items-center justify-between rounded-lg border border-slate-200 px-4 py-3 text-xs transition hover:border-teal-400 hover:bg-slate-50"
                >
                  <span className="flex items-center gap-2 font-medium text-slate-800">
                    <Lock className="h-4 w-4 text-amber-600" />
                    期末结转与税期锁账
                  </span>
                  <ArrowRight className="h-3.5 w-3.5 text-slate-400" />
                </Link>
                <Link
                  href="/accounts"
                  className="flex items-center justify-between rounded-lg border border-slate-200 px-4 py-3 text-xs transition hover:border-teal-400 hover:bg-slate-50"
                >
                  <span className="flex items-center gap-2 font-medium text-slate-800">
                    <ListTree className="h-4 w-4 text-teal-600" />
                    会计科目表管理
                  </span>
                  <ArrowRight className="h-3.5 w-3.5 text-slate-400" />
                </Link>
                <Link
                  href="/aux-items"
                  className="flex items-center justify-between rounded-lg border border-slate-200 px-4 py-3 text-xs transition hover:border-teal-400 hover:bg-slate-50"
                >
                  <span className="flex items-center gap-2 font-medium text-slate-800">
                    <Tags className="h-4 w-4 text-sky-600" />
                    五维辅助核算档案
                  </span>
                  <ArrowRight className="h-3.5 w-3.5 text-slate-400" />
                </Link>
                <Link
                  href="/reports"
                  className="flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50/50 px-4 py-3 text-xs transition hover:border-emerald-400 hover:bg-emerald-50"
                >
                  <span className="flex items-center gap-2 font-medium text-emerald-900">
                    <Scale className="h-4 w-4 text-emerald-600" />
                    三大财务报表与勾稽穿透
                  </span>
                  <ArrowRight className="h-3.5 w-3.5 text-emerald-500" />
                </Link>
                <Link
                  href="/ledgers"
                  className="flex items-center justify-between rounded-lg border border-slate-200 px-4 py-3 text-xs transition hover:border-teal-400 hover:bg-slate-50"
                >
                  <span className="flex items-center gap-2 font-medium text-slate-800">
                    <FileText className="h-4 w-4 text-teal-600" />
                    六大账簿穿透查询
                  </span>
                  <ArrowRight className="h-3.5 w-3.5 text-slate-400" />
                </Link>
                <Link
                  href="/invoices"
                  className="flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50/50 px-4 py-3 text-xs transition hover:border-emerald-400 hover:bg-emerald-50"
                >
                  <span className="flex items-center gap-2 font-medium text-emerald-900">
                    <FileText className="h-4 w-4 text-emerald-600" />
                    数电票中心（解析/防重/生凭证）
                  </span>
                  <ArrowRight className="h-3.5 w-3.5 text-emerald-500" />
                </Link>
                <Link
                  href="/banking"
                  className="flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50/50 px-4 py-3 text-xs transition hover:border-emerald-400 hover:bg-emerald-50"
                >
                  <span className="flex items-center gap-2 font-medium text-emerald-900">
                    <Scale className="h-4 w-4 text-emerald-600" />
                    银行流水（5 步状态机/调节表）
                  </span>
                  <ArrowRight className="h-3.5 w-3.5 text-emerald-500" />
                </Link>
                <Link
                  href="/assets"
                  className="flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50/50 px-4 py-3 text-xs transition hover:border-emerald-400 hover:bg-emerald-50"
                >
                  <span className="flex items-center gap-2 font-medium text-emerald-900">
                    <FileText className="h-4 w-4 text-emerald-600" />
                    固定资产（卡片/折旧/清理）
                  </span>
                  <ArrowRight className="h-3.5 w-3.5 text-emerald-500" />
                </Link>
                <Link
                  href="/payroll"
                  className="flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50/50 px-4 py-3 text-xs transition hover:border-emerald-400 hover:bg-emerald-50"
                >
                  <span className="flex items-center gap-2 font-medium text-emerald-900">
                    <Scale className="h-4 w-4 text-emerald-600" />
                    薪酬个税（社保/累计预扣/导出）
                  </span>
                  <ArrowRight className="h-3.5 w-3.5 text-emerald-500" />
                </Link>
                <Link
                  href="/tax"
                  className="flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50/50 px-4 py-3 text-xs transition hover:border-emerald-400 hover:bg-emerald-50"
                >
                  <span className="flex items-center gap-2 font-medium text-emerald-900">
                    <Sparkles className="h-4 w-4 text-emerald-600" />
                    税务申报（全税种/风控体检/导出）
                  </span>
                  <ArrowRight className="h-3.5 w-3.5 text-emerald-500" />
                </Link>
                <Link
                  href="/opening-balances"
                  className="flex items-center justify-between rounded-lg border border-slate-200 px-4 py-3 text-xs transition hover:border-teal-400 hover:bg-slate-50"
                >
                  <span className="flex items-center gap-2 font-medium text-slate-800">
                    <Scale className="h-4 w-4 text-emerald-600" />
                    期初余额与试算平衡
                  </span>
                  <ArrowRight className="h-3.5 w-3.5 text-slate-400" />
                </Link>
              </div>
            </section>
          )
        )}

        {/* 基础设施实时探针 */}
        <section>
          <div className="mb-2.5 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900">基础设施就绪状态</h2>
            <button
              type="button"
              onClick={() => void loadStatus()}
              disabled={loading}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-50 disabled:opacity-60"
            >
              <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
              刷新
            </button>
          </div>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2 text-xs font-medium text-slate-700">
                  <Server className="h-4 w-4 text-teal-600" />
                  FastAPI 服务
                </span>
                <StatusPill status={apiStatus} />
              </div>
              <div className="num mt-2 text-xl font-semibold text-slate-900">
                v{readyz?.version ?? "0.1.0"}
              </div>
              <div className="num mt-0.5 text-[11px] text-slate-500">
                端口 8100 ·{" "}
                {readyzError
                  ? readyzReachable
                    ? `依赖降级（${readyzError}）`
                    : `错误：${readyzError}`
                  : "并发探测正常"}
              </div>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2 text-xs font-medium text-slate-700">
                  <Database className="h-4 w-4 text-emerald-600" />
                  PostgreSQL 17
                </span>
                <StatusPill status={pgStatus} />
              </div>
              <div className="num mt-2 text-xl font-semibold text-slate-900">
                {readyz?.components.postgres.latency_ms !== undefined
                  ? `${readyz.components.postgres.latency_ms} ms`
                  : "--"}
              </div>
              <div className="num mt-0.5 text-[11px] text-slate-500">
                端口 15432 · 32 张核心财务与安全表
              </div>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2 text-xs font-medium text-slate-700">
                  <Activity className="h-4 w-4 text-sky-600" />
                  Redis 7
                </span>
                <StatusPill status={redisStatus} />
              </div>
              <div className="num mt-2 text-xl font-semibold text-slate-900">
                {readyz?.components.redis.latency_ms !== undefined
                  ? `${readyz.components.redis.latency_ms} ms`
                  : "--"}
              </div>
              <div className="num mt-0.5 text-[11px] text-slate-500">
                端口 16379 · 结账互斥与任务队列
              </div>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2 text-xs font-medium text-slate-700">
                  <HardDrive className="h-4 w-4 text-slate-600" />
                  SeaweedFS (S3)
                </span>
                <StatusPill status={storageStatus} />
              </div>
              <div className="num mt-2 text-xl font-semibold text-slate-900">
                {readyz?.components.storage.latency_ms !== undefined
                  ? `${readyz.components.storage.latency_ms} ms`
                  : "--"}
              </div>
              <div className="num mt-0.5 text-[11px] text-slate-500">
                端口 19000 · Apache-2.0 兼容对象存储
              </div>
            </div>
          </div>
        </section>

        {/* 双准则与 8 阶段路线图 */}
        <section className="grid gap-6 lg:grid-cols-5">
          <div className="rounded-xl border border-slate-200 bg-white p-5 lg:col-span-2">
            <h2 className="text-sm font-semibold text-slate-900">已加载财税标准</h2>
            <div className="mt-3 space-y-2.5">
              {(meta?.accounting_standards ?? []).map((std) => (
                <div
                  key={std.code}
                  className="rounded-lg border border-slate-200/80 bg-slate-50 p-3 text-xs"
                >
                  <div className="font-semibold text-slate-900">{std.name}</div>
                  <div className="num mt-1 flex items-center gap-3 text-slate-600">
                    <span>总数 {std.total_accounts}</span>
                    <span>末级 {std.leaf_accounts}</span>
                    <span>{std.max_level} 级树</span>
                  </div>
                </div>
              ))}
              {meta && (
                <div className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 text-xs text-slate-600">
                  预置 <span className="num font-semibold">{meta.tax_policies.length}</span>{" "}
                  项版本化中国税收政策 ·{" "}
                  <span className="num font-semibold">{meta.report_templates.length}</span>{" "}
                  套报表公式模板
                </div>
              )}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 lg:col-span-3">
            <h2 className="mb-3 text-sm font-semibold text-slate-900">8 阶段商业化工程路线图</h2>
            <div className="divide-y divide-slate-100 rounded-lg border border-slate-200/80">
              {ROADMAP.map((item) => {
                const isOpen = expandedPhase === item.phase;
                return (
                  <div key={item.phase}>
                    <button
                      type="button"
                      onClick={() => setExpandedPhase(isOpen ? "" : item.phase)}
                      className="flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left hover:bg-slate-50"
                    >
                      <span className="flex min-w-0 items-center gap-2.5">
                        {isOpen ? (
                          <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                        ) : (
                          <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                        )}
                        <span
                          className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium ${
                            item.status === "done"
                              ? "bg-emerald-600 text-white"
                              : "bg-slate-100 text-slate-600"
                          }`}
                        >
                          {item.phase}
                        </span>
                        <span className="truncate text-xs font-medium text-slate-900">
                          {item.title}
                        </span>
                      </span>
                      <span
                        className={`shrink-0 text-[11px] ${
                          item.status === "done" ? "font-medium text-emerald-700" : "text-slate-400"
                        }`}
                      >
                        {item.status === "done" ? "已完成" : "待开发"}
                      </span>
                    </button>
                    {isOpen && (
                      <div className="border-t border-slate-100 bg-slate-50/70 px-10 py-2 text-xs text-slate-600">
                        {item.summary}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </section>
      </div>
    </AppShell>
  );
}
