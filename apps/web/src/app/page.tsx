"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  BarChart3,
  BookOpen,
  Building2,
  Calculator,
  CalendarClock,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Database,
  FileSpreadsheet,
  FileText,
  HardDrive,
  Landmark,
  Layers,
  LayoutDashboard,
  RefreshCw,
  Server,
  Settings,
  ShieldCheck,
  Users,
  XCircle,
} from "lucide-react";
import {
  API_BASE_URL,
  fetchReadyz,
  fetchStandardsMeta,
  type ReadyzData,
  type StandardsMeta,
} from "@/lib/api";

interface NavItem {
  id: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  phase?: string;
  active?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { id: "overview", label: "经营总览", icon: LayoutDashboard, active: true },
  { id: "voucher", label: "凭证录入", icon: FileText, phase: "P3" },
  { id: "books", label: "账簿查询", icon: BookOpen, phase: "P4" },
  { id: "reports", label: "财务报表", icon: BarChart3, phase: "P4" },
  { id: "invoices", label: "数电票中心", icon: FileSpreadsheet, phase: "P5" },
  { id: "banking", label: "银行流水", icon: Landmark, phase: "P5" },
  { id: "assets", label: "固定资产", icon: Layers, phase: "P6" },
  { id: "payroll", label: "薪酬个税", icon: Users, phase: "P6" },
  { id: "tax", label: "税务申报", icon: Calculator, phase: "P7" },
  { id: "settings", label: "账套设置", icon: Settings, phase: "P2" },
];

interface RoadmapPhase {
  phase: string;
  title: string;
  status: "done" | "planned";
  summary: string;
  deliverables: string[];
}

const ROADMAP: RoadmapPhase[] = [
  {
    phase: "Phase 1",
    title: "工程底座、基础设施、核心数据模型与双准则种子数据",
    status: "done",
    summary: "已完成 Monorepo、双准则科目表、税收政策种子、12 张核心表与工作台壳层。",
    deliverables: [
      "PostgreSQL 17 / Redis 7 / SeaweedFS (S3) 基础设施与独立测试库 finbox_test",
      "《小企业会计准则》与《企业会计准则》多级科目 JSON",
      "版本化中国税收政策参数（增值税/附加税/企税/个税/印花税）",
      "数据库级借贷必平、单边发生额与租户账套强隔离约束",
    ],
  },
  {
    phase: "Phase 2",
    title: "多租户商业化鉴权、RBAC、账套初始化与期初建账",
    status: "planned",
    summary: "Argon2id + JWT、六类财税角色权限、一键建账导入科目与期初试算平衡。",
    deliverables: [
      "注册/登录/令牌刷新与租户上下文拦截",
      "企业账套新建（小规模/一般纳税人 + 双准则切换）",
      "科目维护、五维辅助核算与期初余额试算平衡",
    ],
  },
  {
    phase: "Phase 3",
    title: "不可变复式记账引擎、键盘流凭证工作台与期末结转向导",
    status: "planned",
    summary: "全快捷键录凭证、审核过账原子事务、红字冲销留痕与损益自动结转。",
    deliverables: [
      "凭证草稿 -> 审核 -> 过账 -> 红冲状态机",
      "分布式锁保护的结账/反结账向导",
      "标准凭证套打与 PDF 导出",
    ],
  },
  {
    phase: "Phase 4",
    title: "六大账簿穿透查询与公式驱动三大财务报表",
    status: "planned",
    summary: "序时账/总账/明细账/多栏账/余额表逐级穿透与双准则三大报表。",
    deliverables: [
      "报表 -> 余额表 -> 明细账 -> 凭证联查",
      "资产负债表、利润表与现金流量表公式引擎",
      "电子税局同口径 Excel / PDF 规范导出",
    ],
  },
  {
    phase: "Phase 5",
    title: "数电票（XML/PDF/OFD）解析、银行流水与智能生凭证",
    status: "planned",
    summary: "票据文件指纹双重防重、进销项台账、银行对账与规则模板批量生凭证。",
    deliverables: [
      "数电票批量解析与税号抬头校验",
      "银行流水模板化导入与日记账",
      "预留 OCR 与 AI 科目推荐适配器接口",
    ],
  },
  {
    phase: "Phase 6",
    title: "固定资产折旧与薪酬个税中心",
    status: "planned",
    summary: "自动计提折旧、五险一金拆算、个税累计预扣七级算税与扣缴端导出。",
    deliverables: [
      "固定资产卡片管理与月度自动折旧",
      "累计预扣法跨月跳档精准测算",
      "自然人电子税务局（扣缴端）标准 Excel 导入包",
    ],
  },
  {
    phase: "Phase 7",
    title: "中国全税种核算、风控体检与电子税局申报辅助导出",
    status: "planned",
    summary: "覆盖增值税/附加税/六税两费/小微企税/印花税与税负风控预警。",
    deliverables: [
      "小规模免征额判定与一般纳税人留抵结转",
      "征期日历与税务风控体检中心",
      "电子税局同口径申报表与填报指引包导出",
    ],
  },
  {
    phase: "Phase 8",
    title: "老板经营驾驶舱、订阅配额/私有化 License 与生产交付包",
    status: "planned",
    summary: "经营分析看板、商业化配额控制、离线 License 与自动备份恢复脚本。",
    deliverables: [
      "现金流、利润趋势、账龄与税负总览看板",
      "SaaS 订阅配额与 Docker 一键私有化交付包",
      "数据库/对象存储自动加密备份与恢复演练",
    ],
  },
];

function StatusPill({ status }: { status: "up" | "down" | "degraded" | "loading" }) {
  if (status === "up") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700 ring-1 ring-emerald-600/20">
        <CheckCircle2 className="h-3.5 w-3.5" />
        在线
      </span>
    );
  }
  if (status === "degraded") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-700 ring-1 ring-amber-600/20">
        <Activity className="h-3.5 w-3.5" />
        降级
      </span>
    );
  }
  if (status === "down") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2.5 py-0.5 text-xs font-medium text-rose-700 ring-1 ring-rose-600/20">
        <XCircle className="h-3.5 w-3.5" />
        未连接
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-700 ring-1 ring-amber-600/20">
      <Activity className="h-3.5 w-3.5 animate-pulse" />
      探测中
    </span>
  );
}

export default function HomePage() {
  const [loading, setLoading] = useState(true);
  const [readyz, setReadyz] = useState<ReadyzData | null>(null);
  const [readyzReachable, setReadyzReachable] = useState(false);
  const [readyzError, setReadyzError] = useState<string | undefined>();
  const [meta, setMeta] = useState<StandardsMeta | null>(null);
  const [metaError, setMetaError] = useState<string | undefined>();
  const [expandedPhase, setExpandedPhase] = useState<string>("Phase 1");
  const [lastChecked, setLastChecked] = useState<string>("--:--:--");

  const loadStatus = useCallback(async () => {
    setLoading(true);
    const [readyRes, metaRes] = await Promise.all([fetchReadyz(), fetchStandardsMeta()]);
    setReadyz(readyRes.data);
    setReadyzReachable(readyRes.reachable);
    setReadyzError(readyRes.ok ? undefined : readyRes.error ?? "服务未就绪");
    setMeta(metaRes.data);
    setMetaError(metaRes.ok ? undefined : metaRes.error ?? "元数据加载失败");
    setLastChecked(
      new Date().toLocaleTimeString("zh-CN", {
        hour12: false,
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      }),
    );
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
  const deploymentMode =
    readyz?.deployment_mode ??
    (process.env.NEXT_PUBLIC_DEPLOYMENT_MODE as "SAAS" | "ON_PREMISE" | undefined) ??
    "SAAS";

  return (
    <div className="flex min-h-screen bg-[#f4f6f9] text-slate-900">
      {/* 左侧固定导航栏 */}
      <aside className="flex w-60 shrink-0 flex-col bg-[#0f172a] text-slate-200">
        <div className="flex h-16 items-center gap-3 border-b border-slate-800 px-5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-500 font-bold text-slate-950 shadow-sm">
            FB
          </div>
          <div>
            <div className="text-base font-semibold tracking-tight text-white">FinBox</div>
            <div className="text-[11px] text-slate-400">中国企业财税平台</div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 px-3 py-4">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            return (
              <div
                key={item.id}
                className={
                  item.active
                    ? "flex items-center justify-between rounded-lg bg-emerald-500/15 px-3 py-2.5 text-sm font-medium text-emerald-300 ring-1 ring-emerald-500/25"
                    : "flex cursor-default items-center justify-between rounded-lg px-3 py-2.5 text-sm text-slate-400"
                }
                title={item.phase ? `计划于 ${item.phase} 开放` : "当前视图"}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4 shrink-0" />
                  <span>{item.label}</span>
                </span>
                {item.phase && (
                  <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-medium text-slate-400">
                    {item.phase}
                  </span>
                )}
              </div>
            );
          })}
        </nav>

        <div className="border-t border-slate-800 px-4 py-3 text-[11px] text-slate-400">
          <div className="flex items-center gap-1.5 text-slate-300">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
            <span>零浮点 · 不可变总账底座</span>
          </div>
          <div className="mt-1 text-slate-500">双准则 · 小规模/一般纳税人</div>
        </div>
      </aside>

      {/* 右侧主体工作区 */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* 顶部企业栏 */}
        <header className="flex h-16 shrink-0 items-center justify-between border-b border-slate-200 bg-white px-6">
          <div className="flex items-center gap-4">
            <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-sm text-slate-700">
              <Building2 className="h-4 w-4 text-teal-600" />
              <span className="font-medium">工作区底座预览</span>
              <span className="text-xs text-slate-400">（Phase 2 解锁账套切换）</span>
            </div>
            <div className="hidden items-center gap-1.5 text-xs text-slate-500 sm:flex">
              <CalendarClock className="h-4 w-4 text-slate-400" />
              <span className="num">会计期间 2026-12</span>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-teal-50 px-3 py-1 text-xs font-medium text-teal-700 ring-1 ring-teal-600/20">
              {deploymentMode === "SAAS" ? "SaaS 云端多租户" : "Docker 私有化部署"}
            </span>
            <button
              type="button"
              onClick={() => void loadStatus()}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-60"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              刷新探针
            </button>
          </div>
        </header>

        {/* 主内容 */}
        <main className="mx-auto w-full max-w-7xl flex-1 space-y-6 p-6">
          {/* Phase 1 概览横幅 */}
          <section className="flex flex-col justify-between gap-4 rounded-xl border border-slate-200 bg-white p-6 shadow-xs md:flex-row md:items-center">
            <div>
              <div className="inline-flex items-center gap-2 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700 ring-1 ring-emerald-600/20">
                <span>Phase 1 / 8</span>
                <span>·</span>
                <span>工程底座与财务核心模型</span>
              </div>
              <h1 className="mt-2.5 text-2xl font-semibold tracking-tight text-slate-900">
                FinBox 企业记账报税平台基础设施控制台
              </h1>
              <p className="mt-1 text-sm text-slate-600">
                实时检测后端 API、PostgreSQL 核算库、Redis 锁服务、SeaweedFS (S3) 与双会计准则种子状态。
              </p>
            </div>
            <div className="shrink-0 text-left md:text-right">
              <div className="text-xs text-slate-400">API 端点</div>
              <div className="num mt-0.5 font-mono text-xs text-slate-700">{API_BASE_URL}</div>
              <div className="num mt-2 text-xs text-slate-400">最近探测：{lastChecked}</div>
            </div>
          </section>

          {/* 4 项基础设施实时探针卡片 */}
          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2 text-sm font-medium text-slate-700">
                  <Server className="h-4 w-4 text-teal-600" />
                  FastAPI 核心服务
                </span>
                <StatusPill status={apiStatus} />
              </div>
              <div className="num mt-3 text-2xl font-semibold text-slate-900">
                v{readyz?.version ?? "0.1.0"}
              </div>
              <div className="num mt-1 text-xs text-slate-500">
                端口 8100 ·{" "}
                {readyzError
                  ? readyzReachable
                    ? `依赖降级（${readyzError}）`
                    : `错误：${readyzError}`
                  : "响应结构正常"}
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2 text-sm font-medium text-slate-700">
                  <Database className="h-4 w-4 text-emerald-600" />
                  PostgreSQL 17
                </span>
                <StatusPill status={pgStatus} />
              </div>
              <div className="num mt-3 text-2xl font-semibold text-slate-900">
                {readyz?.components.postgres.latency_ms !== undefined
                  ? `${readyz.components.postgres.latency_ms} ms`
                  : "--"}
              </div>
              <div className="num mt-1 text-xs text-slate-500">
                端口 15432 · 12 张核心财务表
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2 text-sm font-medium text-slate-700">
                  <Activity className="h-4 w-4 text-sky-600" />
                  Redis 7 缓存与锁
                </span>
                <StatusPill status={redisStatus} />
              </div>
              <div className="num mt-3 text-2xl font-semibold text-slate-900">
                {readyz?.components.redis.latency_ms !== undefined
                  ? `${readyz.components.redis.latency_ms} ms`
                  : "--"}
              </div>
              <div className="num mt-1 text-xs text-slate-500">
                端口 16379 · 结账互斥与任务队列
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-2 text-sm font-medium text-slate-700">
                  <HardDrive className="h-4 w-4 text-slate-600" />
                  S3 附件对象存储
                </span>
                <StatusPill status={storageStatus} />
              </div>
              <div className="num mt-3 text-2xl font-semibold text-slate-900">
                {readyz?.components.storage.latency_ms !== undefined
                  ? `${readyz.components.storage.latency_ms} ms`
                  : "--"}
              </div>
              <div className="num mt-1 text-xs text-slate-500">
                端口 19000 · SeaweedFS (S3 兼容)
              </div>
            </div>
          </section>

          {/* 双准则与版本化税规元数据 */}
          <section className="grid gap-6 lg:grid-cols-5">
            <div className="space-y-4 lg:col-span-2">
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
                <h2 className="text-base font-semibold text-slate-900">双会计准则科目体系</h2>
                <p className="mt-1 text-xs text-slate-500">
                  来自 <code className="rounded bg-slate-100 px-1">packages/tax-rules</code> 实时校验加载
                </p>

                {metaError && (
                  <div className="mt-3 rounded-lg bg-rose-50 p-3 text-xs text-rose-700">
                    未能读取准则元数据：{metaError}
                  </div>
                )}

                <div className="mt-4 space-y-3">
                  {(meta?.accounting_standards ?? []).map((std) => (
                    <div
                      key={std.code}
                      className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-4"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="text-sm font-semibold text-slate-900">{std.name}</div>
                          <div className="mt-0.5 font-mono text-[11px] text-slate-500">
                            {std.code} · v{std.version}
                          </div>
                        </div>
                        <span className="rounded bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 ring-1 ring-emerald-600/20">
                          {std.max_level} 级树
                        </span>
                      </div>
                      <div className="mt-3 grid grid-cols-2 gap-3 border-t border-slate-200/70 pt-3">
                        <div>
                          <div className="text-[11px] text-slate-500">标准科目总数</div>
                          <div className="num text-lg font-semibold text-slate-900">
                            {std.total_accounts}
                          </div>
                        </div>
                        <div>
                          <div className="text-[11px] text-slate-500">末级可记账科目</div>
                          <div className="num text-lg font-semibold text-teal-700">
                            {std.leaf_accounts}
                          </div>
                        </div>
                      </div>
                    </div>
                  ))}
                  {!meta && !metaError && (
                    <div className="rounded-lg border border-dashed border-slate-200 p-6 text-center text-xs text-slate-400">
                      正在加载双准则科目统计…
                    </div>
                  )}
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
                <h2 className="text-base font-semibold text-slate-900">预置报表公式模板</h2>
                <div className="mt-3 space-y-2">
                  {(meta?.report_templates ?? []).map((tmpl) => (
                    <div
                      key={`${tmpl.standard}-${tmpl.report_type}`}
                      className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 text-xs"
                    >
                      <span className="font-medium text-slate-800">{tmpl.name}</span>
                      <span className="num text-slate-500">{tmpl.line_count} 行公式</span>
                    </div>
                  ))}
                  {!meta && !metaError && (
                    <div className="text-xs text-slate-400">正在加载报表模板…</div>
                  )}
                </div>
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs lg:col-span-3">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-base font-semibold text-slate-900">
                    版本化中国税收政策参数库
                  </h2>
                  <p className="mt-1 text-xs text-slate-500">
                    全部税率与起征点采用 Decimal 字符串版本化管理，杜绝浮点误差与历史口径覆盖。
                  </p>
                </div>
                <span className="num rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700">
                  {meta?.tax_policies.length ?? 0} 项政策
                </span>
              </div>

              <div className="mt-4 overflow-x-auto">
                <table className="w-full min-w-[520px] border-collapse text-left text-sm">
                  <thead>
                    <tr className="border-b border-slate-200 text-xs text-slate-500">
                      <th className="py-2.5 pr-3 font-medium">政策编码</th>
                      <th className="py-2.5 pr-3 font-medium">政策名称</th>
                      <th className="py-2.5 pr-3 font-medium">版本</th>
                      <th className="py-2.5 pr-3 font-medium">生效日期</th>
                      <th className="py-2.5 font-medium">状态</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {(meta?.tax_policies ?? []).map((p) => (
                      <tr key={`${p.policy_code}-v${p.version}`} className="hover:bg-slate-50/70">
                        <td className="py-3 pr-3 font-mono text-xs text-slate-700">
                          {p.policy_code}
                        </td>
                        <td className="py-3 pr-3 text-xs font-medium text-slate-900">{p.name}</td>
                        <td className="num py-3 pr-3 text-xs text-slate-600">v{p.version}</td>
                        <td className="num py-3 pr-3 text-xs text-slate-600">{p.effective_from}</td>
                        <td className="py-3">
                          <span className="inline-flex rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 ring-1 ring-emerald-600/20">
                            {p.is_active ? "生效中" : "已停用"}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {!meta && !metaError && (
                  <div className="py-8 text-center text-xs text-slate-400">正在加载政策库…</div>
                )}
              </div>
            </div>
          </section>

          {/* 8 阶段实施路线图 */}
          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h2 className="text-base font-semibold text-slate-900">8 阶段商业化工程路线图</h2>
                <p className="mt-1 text-xs text-slate-500">
                  点击任意阶段查看具体交付物清单，每阶段均通过自动化测试验证后推进。
                </p>
              </div>
            </div>
            <div className="divide-y divide-slate-100 rounded-lg border border-slate-200/80">
              {ROADMAP.map((item) => {
                const isOpen = expandedPhase === item.phase;
                return (
                  <div key={item.phase}>
                    <button
                      type="button"
                      onClick={() => setExpandedPhase(isOpen ? "" : item.phase)}
                      className="flex w-full items-center justify-between gap-4 px-4 py-3 text-left transition hover:bg-slate-50"
                    >
                      <div className="flex min-w-0 items-center gap-3">
                        {isOpen ? (
                          <ChevronDown className="h-4 w-4 shrink-0 text-slate-400" />
                        ) : (
                          <ChevronRight className="h-4 w-4 shrink-0 text-slate-400" />
                        )}
                        <span
                          className={
                            item.status === "done"
                              ? "shrink-0 rounded bg-emerald-600 px-2 py-0.5 text-[11px] font-medium text-white"
                              : "shrink-0 rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600"
                          }
                        >
                          {item.phase}
                        </span>
                        <span className="truncate text-sm font-medium text-slate-900">
                          {item.title}
                        </span>
                      </div>
                      <span
                        className={
                          item.status === "done"
                            ? "shrink-0 text-xs font-medium text-emerald-700"
                            : "shrink-0 text-xs text-slate-400"
                        }
                      >
                        {item.status === "done" ? "基础已就绪" : "待开发"}
                      </span>
                    </button>
                    {isOpen && (
                      <div className="border-t border-slate-100 bg-slate-50/70 px-11 py-3">
                        <p className="text-xs text-slate-600">{item.summary}</p>
                        <ul className="mt-2 space-y-1">
                          {item.deliverables.map((d) => (
                            <li
                              key={d}
                              className="flex items-center gap-2 text-xs text-slate-700"
                            >
                              <span
                                className={`h-1.5 w-1.5 rounded-full ${
                                  item.status === "done" ? "bg-emerald-500" : "bg-slate-400"
                                }`}
                              />
                              {d}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </section>
        </main>
      </div>
    </div>
  );
}
