"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { CheckCircle2, ShieldCheck } from "lucide-react";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function LoginPage() {
  const router = useRouter();
  const { initialized, user, books, login, register } = useAuth();

  useEffect(() => {
    if (initialized && user) {
      router.replace(books.length === 0 ? "/setup" : "/");
    }
  }, [initialized, user, books.length, router]);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [tenantName, setTenantName] = useState("");
  const [phone, setPhone] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      if (mode === "login") {
        const books = await login(email, password);
        router.replace(books.length === 0 ? "/setup" : "/");
      } else {
        const books = await register({
          email,
          password,
          full_name: fullName,
          tenant_name: tenantName,
          phone: phone || undefined,
        });
        router.replace(books.length === 0 ? "/setup" : "/");
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "操作失败，请检查网络与输入");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      {/* 左侧品牌价值栏 */}
      <section className="hidden flex-col justify-between bg-[#0f172a] p-12 text-slate-100 lg:flex">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-500 font-bold text-slate-950">
            FB
          </div>
          <div>
            <div className="text-lg font-semibold tracking-tight text-white">FinBox</div>
            <div className="text-xs text-slate-400">中国企业智能记账报税平台</div>
          </div>
        </div>

        <div className="max-w-md space-y-6">
          <h1 className="text-3xl font-semibold leading-snug text-white">
            行业一流的中国财税工作台
            <br />
            一套代码，SaaS 与私有化双形态交付
          </h1>
          <ul className="space-y-3 text-sm text-slate-300">
            {[
              "内置《小企业会计准则》（115 科目）与《企业会计准则》（131 科目）",
              "全链路 Decimal 零浮点精度 + 数据库级借贷必平铁律",
              "全局 ORM 租户/账套自动隔离 + 写操作 Idempotency-Key 防重",
              "小规模纳税人 / 一般纳税人双口径与版本化税收政策引擎",
            ].map((item) => (
              <li key={item} className="flex items-start gap-2.5">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>

        <div className="flex items-center gap-2 text-xs text-slate-400">
          <ShieldCheck className="h-4 w-4 text-emerald-400" />
          <span>Argon2id 密码保护 · JWT 令牌轮换 · 全操作不可变审计留痕</span>
        </div>
      </section>

      {/* 右侧表单栏 */}
      <section className="flex items-center justify-center bg-[#f4f6f9] p-6">
        <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
          <div className="mb-6 flex items-center gap-2 rounded-lg bg-slate-100 p-1 text-sm font-medium">
            <button
              type="button"
              onClick={() => {
                setMode("login");
                setError(null);
              }}
              className={`flex-1 rounded-md py-2 transition ${
                mode === "login"
                  ? "bg-white text-slate-900 shadow-xs"
                  : "text-slate-500 hover:text-slate-700"
              }`}
            >
              账号登录
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("register");
                setError(null);
              }}
              className={`flex-1 rounded-md py-2 transition ${
                mode === "register"
                  ? "bg-white text-slate-900 shadow-xs"
                  : "text-slate-500 hover:text-slate-700"
              }`}
            >
              注册企业工作区
            </button>
          </div>

          <h2 className="text-xl font-semibold text-slate-900">
            {mode === "login" ? "欢迎回到 FinBox" : "创建您的财税工作区"}
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            {mode === "login"
              ? "输入企业账号邮箱与密码进入账套工作台"
              : "注册后自动成为租户拥有者（OWNER），默认开通 Starter 套餐（可建 5 套账）"}
          </p>

          {error && (
            <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {error}
            </div>
          )}

          <form onSubmit={(e) => void handleSubmit(e)} className="mt-5 space-y-4">
            {mode === "register" && (
              <>
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    企业 / 代账团队名称
                  </label>
                  <input
                    required
                    minLength={2}
                    value={tenantName}
                    onChange={(e) => setTenantName(e.target.value)}
                    placeholder="例如：星辰财税咨询有限公司"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-500/20"
                  />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-700">姓名</label>
                    <input
                      required
                      value={fullName}
                      onChange={(e) => setFullName(e.target.value)}
                      placeholder="张三"
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-500/20"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-700">
                      手机号（选填）
                    </label>
                    <input
                      value={phone}
                      onChange={(e) => setPhone(e.target.value)}
                      placeholder="13800138000"
                      className="num w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-500/20"
                    />
                  </div>
                </div>
              </>
            )}

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">邮箱</label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@company.com"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-500/20"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">密码</label>
              <input
                type="password"
                required
                minLength={mode === "register" ? 8 : 1}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={mode === "register" ? "至少 8 位密码" : "请输入密码"}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-500/20"
              />
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-lg bg-emerald-600 py-2.5 text-sm font-medium text-white shadow-xs transition hover:bg-emerald-700 disabled:opacity-60"
            >
              {submitting
                ? "处理中…"
                : mode === "login"
                  ? "立即登录"
                  : "创建工作区并开始建账"}
            </button>
          </form>
        </div>
      </section>
    </div>
  );
}
