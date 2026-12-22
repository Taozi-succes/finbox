"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input, PasswordInput } from "@/components/ui/input";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const AUTH_MODES = [
  { value: "login", label: "账号登录" },
  { value: "register", label: "注册企业工作区" },
] as const;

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
        const userBooks = await login(email, password);
        router.replace(userBooks.length === 0 ? "/setup" : "/");
      } else {
        const userBooks = await register({
          email,
          password,
          full_name: fullName,
          tenant_name: tenantName,
          phone: phone || undefined,
        });
        router.replace(userBooks.length === 0 ? "/setup" : "/");
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "操作失败，请检查网络与输入");
    } finally {
      setSubmitting(false);
    }
  };

  if (!initialized || user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-white text-sm text-[#8a92a6]">
        {user ? "正在进入工作台…" : ""}
      </div>
    );
  }

  return (
    <div className="grid min-h-screen bg-white lg:grid-cols-[1.08fr_1fr]">
      {/* 左侧浅薰衣草冷灰品牌展示栏 */}
      <section className="hidden flex-col border-r border-[#e5eaf4] bg-gradient-to-br from-[#f6f8fd] via-[#eef1fa] to-[#e7ecf7] p-12 text-[#1e2433] lg:flex">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-full bg-[#168a5a] text-sm font-bold text-white shadow-xs">
            FB
          </div>
          <div className="text-lg font-semibold tracking-tight text-[#1e2433]">FinBox</div>
        </div>

        <div className="my-auto max-w-md space-y-8">
          <h1 className="text-3xl font-light leading-snug tracking-tight text-[#1e2433]">
            让每家小微企业
            <br />
            <span className="font-medium text-[#16794d]">轻松管账、安心报税</span>
          </h1>

          {/* 轻量经营概览示意卡 */}
          <div className="rounded-2xl border border-[#dde3f0] bg-white/90 p-5 shadow-[0_16px_40px_-24px_rgba(30,36,51,0.2)]">
            <div className="text-[11px] text-[#8a92a6]">经营概览</div>
            <div className="mt-3 grid grid-cols-3 gap-4 border-b border-[#eceef4] pb-3.5">
              <div>
                <div className="text-[10px] text-[#8a92a6]">货币资金</div>
                <div className="num mt-0.5 font-mono text-sm font-semibold text-[#1e2433]">
                  ¥152,800
                </div>
              </div>
              <div>
                <div className="text-[10px] text-[#8a92a6]">季度营收</div>
                <div className="num mt-0.5 font-mono text-sm font-semibold text-[#16794d]">
                  ¥86,400
                </div>
              </div>
              <div>
                <div className="text-[10px] text-[#8a92a6]">预计税负</div>
                <div className="num mt-0.5 font-mono text-sm font-semibold text-[#454a78]">
                  ¥0.00
                </div>
              </div>
            </div>
            <div className="mt-3 flex h-8 items-end gap-1.5">
              {[36, 52, 44, 68, 58, 86, 74, 92].map((h, i) => (
                <div
                  key={i}
                  className="flex-1 rounded-t-sm bg-[#74b466]/75"
                  style={{ height: `${h}%` }}
                />
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* 右侧纯白表单区 */}
      <section className="flex items-center justify-center bg-white p-6 sm:p-10">
        <div className="w-full max-w-sm">
          <div className="mb-6 flex items-center gap-2.5 lg:hidden">
            <div className="flex h-9 w-9 items-center justify-center rounded-full bg-[#168a5a] text-xs font-bold text-white">
              FB
            </div>
            <div className="text-base font-semibold text-[#1e2433]">FinBox</div>
          </div>

          <SegmentedControl
            fullWidth
            value={mode}
            options={AUTH_MODES}
            onChange={(next) => {
              setMode(next);
              setError(null);
            }}
            className="mb-6 p-1"
          />

          <h2 className="text-2xl font-light tracking-tight text-[#1e2433]">
            {mode === "login" ? "欢迎回到 FinBox" : "创建您的财税工作区"}
          </h2>

          {error && (
            <Alert tone="danger" className="mt-4">
              {error}
            </Alert>
          )}

          <form onSubmit={(e) => void handleSubmit(e)} className="mt-6 space-y-4">
            {mode === "register" && (
              <>
                <div>
                  <label className="mb-1 block text-xs font-medium text-[#525b73]">
                    企业 / 代账团队名称
                  </label>
                  <Input
                    required
                    minLength={2}
                    autoComplete="organization"
                    value={tenantName}
                    onChange={(e) => setTenantName(e.target.value)}
                    placeholder="例如：星辰财税咨询有限公司"
                  />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="mb-1 block text-xs font-medium text-[#525b73]">姓名</label>
                    <Input
                      required
                      autoComplete="name"
                      value={fullName}
                      onChange={(e) => setFullName(e.target.value)}
                      placeholder="张三"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-[#525b73]">
                      手机号（选填）
                    </label>
                    <Input
                      autoComplete="tel"
                      value={phone}
                      onChange={(e) => setPhone(e.target.value)}
                      placeholder="13800138000"
                      className="num"
                    />
                  </div>
                </div>
              </>
            )}

            <div>
              <label className="mb-1 block text-xs font-medium text-[#525b73]">邮箱</label>
              <Input
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@company.com"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-[#525b73]">密码</label>
              <PasswordInput
                required
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                minLength={mode === "register" ? 8 : 1}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={mode === "register" ? "至少 8 位密码" : "请输入密码"}
              />
            </div>

            <Button type="submit" variant="primary" size="lg" disabled={submitting} className="w-full h-10">
              {submitting
                ? "处理中…"
                : mode === "login"
                  ? "立即登录"
                  : "创建工作区并开始建账"}
            </Button>
          </form>
        </div>
      </section>
    </div>
  );
}
