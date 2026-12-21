"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Plus, Search } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Drawer } from "@/components/Drawer";
import { ApiError, apiRequest, type AccountItem, type AuxType } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const CATEGORIES = [
  { key: "", label: "全部" },
  { key: "ASSET", label: "资产" },
  { key: "LIABILITY", label: "负债" },
  { key: "EQUITY", label: "所有者权益" },
  { key: "COST", label: "成本" },
  { key: "PROFIT_LOSS", label: "损益" },
];

const AUX_OPTIONS: { value: AuxType; label: string }[] = [
  { value: "CUSTOMER", label: "客户" },
  { value: "SUPPLIER", label: "供应商" },
  { value: "DEPARTMENT", label: "部门" },
  { value: "PROJECT", label: "项目" },
  { value: "EMPLOYEE", label: "员工" },
];

export default function AccountsPage() {
  const { activeBook, role } = useAuth();
  const canEdit =
    role === "OWNER" ||
    role === "ADMIN" ||
    role === "CHIEF_ACCOUNTANT" ||
    role === "ACCOUNTANT";

  const [accounts, setAccounts] = useState<AccountItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [category, setCategory] = useState("");
  const [keyword, setKeyword] = useState("");
  const [leafOnly, setLeafOnly] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editing, setEditing] = useState<AccountItem | null>(null);
  const [parentAccount, setParentAccount] = useState<AccountItem | null>(null);
  const [formCode, setFormCode] = useState("");
  const [formName, setFormName] = useState("");
  const [formAux, setFormAux] = useState<AuxType[]>([]);
  const [formActive, setFormActive] = useState(true);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const handledActionRef = useRef(false);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const kw = params.get("keyword");
    if (kw) setKeyword(kw);
  }, []);

  const loadAccounts = useCallback(async () => {
    if (!activeBook) {
      setAccounts([]);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (category) params.set("category", category);
      if (keyword.trim()) params.set("keyword", keyword.trim());
      if (leafOnly) params.set("leaf_only", "true");
      const query = params.toString();
      const data = await apiRequest<AccountItem[]>(
        `/books/${activeBook.id}/accounts${query ? `?${query}` : ""}`,
      );
      setAccounts(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载科目表失败");
    } finally {
      setLoading(false);
    }
  }, [activeBook, category, keyword, leafOnly]);

  useEffect(() => {
    void loadAccounts();
  }, [loadAccounts]);

  const openCreateChild = useCallback((parent: AccountItem) => {
    setEditing(null);
    setParentAccount(parent);
    setFormCode(`${parent.code}01`);
    setFormName("");
    setFormAux(parent.aux_types);
    setFormActive(true);
    setFormError(null);
    setDrawerOpen(true);
  }, []);

  useEffect(() => {
    if (handledActionRef.current || !canEdit || accounts.length === 0) return;
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    if (params.get("action") === "new") {
      handledActionRef.current = true;
      const defaultParent = accounts.find((a) => a.code === "1002") ?? accounts[0];
      openCreateChild(defaultParent);
    }
  }, [canEdit, accounts, openCreateChild]);

  const openEdit = (acct: AccountItem) => {
    setEditing(acct);
    setParentAccount(null);
    setFormCode(acct.code);
    setFormName(acct.name);
    setFormAux(acct.aux_types);
    setFormActive(acct.is_active);
    setFormError(null);
    setDrawerOpen(true);
  };

  const toggleAux = (val: AuxType) => {
    setFormAux((prev) => (prev.includes(val) ? prev.filter((x) => x !== val) : [...prev, val]));
  };

  const handleSave = async () => {
    if (!activeBook) return;
    setSaving(true);
    setFormError(null);
    try {
      if (editing) {
        await apiRequest(`/books/${activeBook.id}/accounts/${editing.id}`, {
          method: "PATCH",
          body: { name: formName.trim(), is_active: formActive, aux_types: formAux },
        });
      } else if (parentAccount) {
        await apiRequest(`/books/${activeBook.id}/accounts`, {
          method: "POST",
          body: {
            code: formCode.trim(),
            name: formName.trim(),
            parent_id: parentAccount.id,
            aux_types: formAux,
          },
        });
      }
      setDrawerOpen(false);
      await loadAccounts();
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : "保存科目失败");
    } finally {
      setSaving(false);
    }
  };

  return (
    <AppShell>
      {!activeBook ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-12 text-center">
          <div className="text-sm font-medium text-slate-700">尚未创建企业账套</div>
          <p className="mt-1 text-xs text-slate-500">请先完成 3 步建账向导以导入标准会计科目表。</p>
          <Link
            href="/setup"
            className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-700"
          >
            <Plus className="h-3.5 w-3.5" />
            前往建账向导
          </Link>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
            <div>
              <h1 className="text-xl font-semibold text-slate-900">会计科目表</h1>
              <p className="mt-0.5 text-xs text-slate-500">
                {activeBook.accounting_standard === "SMALL_ENTERPRISE"
                  ? "《小企业会计准则》"
                  : "《企业会计准则》"}{" "}
                · 共 <span className="num font-medium">{accounts.length}</span> 个科目（点击行可编辑，或直接为科目增设下级明细）
              </p>
            </div>
          </div>

          {/* 筛选工具栏 */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3">
            <div className="flex flex-wrap items-center gap-1">
              {CATEGORIES.map((c) => (
                <button
                  key={c.key || "ALL"}
                  type="button"
                  onClick={() => setCategory(c.key)}
                  className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                    category === c.key
                      ? "bg-emerald-600 text-white"
                      : "text-slate-600 hover:bg-slate-100"
                  }`}
                >
                  {c.label}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-3">
              <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-slate-600">
                <input
                  type="checkbox"
                  checked={leafOnly}
                  onChange={(e) => setLeafOnly(e.target.checked)}
                />
                仅显示末级
              </label>
              <div className="relative">
                <Search className="absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
                <input
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                  placeholder="搜索编码或名称…"
                  className="w-48 rounded-lg border border-slate-200 bg-slate-50 py-1.5 pl-8 pr-3 text-xs focus:border-teal-600 focus:bg-white focus:outline-none"
                />
              </div>
            </div>
          </div>

          {error && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-700">
              {error}
            </div>
          )}

          {/* 高密度科目表格 */}
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[720px] border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                    <th className="px-4 py-2.5 font-medium">科目编码</th>
                    <th className="px-4 py-2.5 font-medium">科目名称</th>
                    <th className="px-4 py-2.5 font-medium">大类</th>
                    <th className="px-4 py-2.5 font-medium">方向</th>
                    <th className="px-4 py-2.5 font-medium">层级 / 末级</th>
                    <th className="px-4 py-2.5 font-medium">辅助核算</th>
                    <th className="px-4 py-2.5 font-medium">状态</th>
                    <th className="px-4 py-2.5 text-right font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {loading ? (
                    <tr>
                      <td colSpan={8} className="px-4 py-8 text-center text-slate-400">
                        正在加载科目表…
                      </td>
                    </tr>
                  ) : accounts.length === 0 ? (
                    <tr>
                      <td colSpan={8} className="px-4 py-8 text-center text-slate-400">
                        无匹配科目
                      </td>
                    </tr>
                  ) : (
                    accounts.map((a) => (
                      <tr
                        key={a.id}
                        className="transition hover:bg-slate-50/90"
                      >
                        <td className="num px-4 py-2 font-mono text-slate-700">{a.code}</td>
                        <td className="px-4 py-2 text-slate-900">
                          <span
                            style={{ paddingLeft: `${(a.level - 1) * 16}px` }}
                            className={!a.is_leaf ? "font-semibold" : ""}
                          >
                            {a.name}
                          </span>
                        </td>
                        <td className="px-4 py-2 text-slate-500">{a.category}</td>
                        <td className="px-4 py-2">
                          <span
                            className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                              a.normal_balance === "DEBIT"
                                ? "bg-sky-50 text-sky-700"
                                : "bg-amber-50 text-amber-700"
                            }`}
                          >
                            {a.normal_balance === "DEBIT" ? "借" : "贷"}
                          </span>
                        </td>
                        <td className="num px-4 py-2 text-slate-500">
                          {a.level} 级 · {a.is_leaf ? "末级" : "父级"}
                        </td>
                        <td className="px-4 py-2">
                          <div className="flex flex-wrap gap-1">
                            {a.aux_types.length === 0 ? (
                              <span className="text-slate-300">-</span>
                            ) : (
                              a.aux_types.map((t) => (
                                <span
                                  key={t}
                                  className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600"
                                >
                                  {AUX_OPTIONS.find((o) => o.value === t)?.label ?? t}
                                </span>
                              ))
                            )}
                          </div>
                        </td>
                        <td className="px-4 py-2">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                              a.is_active
                                ? "bg-emerald-50 text-emerald-700"
                                : "bg-slate-100 text-slate-500"
                            }`}
                          >
                            {a.is_active ? "启用" : "停用"}
                          </span>
                        </td>
                        <td className="px-4 py-2 text-right">
                          {canEdit && (
                            <div className="inline-flex items-center gap-2">
                              <button
                                type="button"
                                onClick={() => openCreateChild(a)}
                                className="text-teal-700 hover:underline"
                              >
                                新增子级
                              </button>
                              <button
                                type="button"
                                onClick={() => openEdit(a)}
                                className="text-slate-600 hover:underline"
                              >
                                编辑
                              </button>
                            </div>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      <Drawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        title={editing ? `编辑科目：${editing.code}` : `新增下级科目（上级：${parentAccount?.code ?? ""}）`}
        subtitle={
          editing
            ? "修改科目名称、辅助核算挂接或启停状态"
            : `继承上级大类 ${parentAccount?.category ?? ""}，创建后上级将自动切换为非末级`
        }
        footer={
          <>
            <button
              type="button"
              onClick={() => setDrawerOpen(false)}
              className="rounded-lg border border-slate-200 px-4 py-1.5 text-xs text-slate-700 hover:bg-slate-100"
            >
              取消
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={() => void handleSave()}
              className="rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-60"
            >
              {saving ? "保存中…" : "确认保存"}
            </button>
          </>
        }
      >
        <div className="space-y-4">
          {formError && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {formError}
            </div>
          )}
          {!editing && (
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">上级科目</label>
              <select
                value={parentAccount?.id ?? ""}
                onChange={(e) => {
                  const selected = accounts.find((item) => item.id === e.target.value) ?? null;
                  setParentAccount(selected);
                  if (selected) {
                    setFormCode(`${selected.code}01`);
                    setFormAux(selected.aux_types);
                  }
                }}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:outline-none"
              >
                {accounts.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.code} {item.name}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">科目编码</label>
            <input
              disabled={Boolean(editing)}
              value={formCode}
              onChange={(e) => setFormCode(e.target.value)}
              className="num w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm disabled:bg-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">科目名称</label>
            <input
              value={formName}
              onChange={(e) => setFormName(e.target.value)}
              placeholder="例如：招商银行基本户"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:outline-none"
            />
          </div>
          <div>
            <div className="mb-1.5 text-xs font-medium text-slate-700">挂接辅助核算</div>
            <div className="flex flex-wrap gap-2">
              {AUX_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => toggleAux(opt.value)}
                  className={`rounded-lg border px-2.5 py-1 text-xs transition ${
                    formAux.includes(opt.value)
                      ? "border-emerald-500 bg-emerald-50 text-emerald-700"
                      : "border-slate-200 text-slate-600 hover:bg-slate-50"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>
          {editing && (
            <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={formActive}
                onChange={(e) => setFormActive(e.target.checked)}
              />
              启用该科目
            </label>
          )}
        </div>
      </Drawer>
    </AppShell>
  );
}
