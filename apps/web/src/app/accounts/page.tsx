"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { Drawer } from "@/components/Drawer";
import { NoBookEmptyState, PageHeader } from "@/components/UiPrimitives";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { SearchInput } from "@/components/ui/filter-bar";
import { Input } from "@/components/ui/input";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { NativeSelect } from "@/components/ui/select";
import { ApiError, apiRequest, type AccountItem, type AuxType } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const CATEGORY_OPTIONS = [
  { value: "", label: "全部" },
  { value: "ASSET", label: "资产" },
  { value: "LIABILITY", label: "负债" },
  { value: "EQUITY", label: "所有者权益" },
  { value: "COST", label: "成本" },
  { value: "PROFIT_LOSS", label: "损益" },
] as const;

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
        <NoBookEmptyState />
      ) : (
        <div className="space-y-4">
          <PageHeader
            title="会计科目"
            subtitle={`${
              activeBook.accounting_standard === "SMALL_ENTERPRISE"
                ? "《小企业会计准则》"
                : "《企业会计准则》"
            } · ${accounts.length} 个科目`}
          />

          {/* 单行紧凑工具栏 */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-y border-[#eceef4] py-2.5">
            <SegmentedControl
              size="sm"
              value={category}
              options={CATEGORY_OPTIONS}
              onChange={setCategory}
            />
            <div className="flex items-center gap-3">
              <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-[#525b73]">
                <input
                  type="checkbox"
                  checked={leafOnly}
                  onChange={(e) => setLeafOnly(e.target.checked)}
                />
                仅显示末级
              </label>
              <SearchInput
                value={keyword}
                onChange={setKeyword}
                placeholder="搜索编码或名称…"
              />
            </div>
          </div>

          {error && <Alert tone="danger">{error}</Alert>}

          <div className="overflow-x-auto rounded-xl border border-[#e3e7f1] bg-white">
            <table className="fin-table min-w-[720px] text-left">
              <thead>
                <tr>
                  <th>科目编码</th>
                  <th>科目名称</th>
                  <th>大类</th>
                  <th>方向</th>
                  <th>层级 / 末级</th>
                  <th>辅助核算</th>
                  <th>状态</th>
                  <th className="text-right">操作</th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr>
                    <td colSpan={8} className="py-10 text-center text-[#8a92a6]">
                      加载中…
                    </td>
                  </tr>
                ) : accounts.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="py-10 text-center text-[#8a92a6]">
                      暂无匹配科目
                    </td>
                  </tr>
                ) : (
                  accounts.map((a) => (
                    <tr key={a.id}>
                      <td className="num font-mono text-[#525b73]">{a.code}</td>
                      <td className="text-[#1e2433]">
                        <span
                          style={{ paddingLeft: `${(a.level - 1) * 16}px` }}
                          className={!a.is_leaf ? "font-semibold" : ""}
                        >
                          {a.name}
                        </span>
                      </td>
                      <td className="text-[#8a92a6]">{a.category}</td>
                      <td>
                        <Badge tone={a.normal_balance === "DEBIT" ? "indigo" : "warning"}>
                          {a.normal_balance === "DEBIT" ? "借" : "贷"}
                        </Badge>
                      </td>
                      <td className="num text-[#8a92a6]">
                        {a.level} 级 · {a.is_leaf ? "末级" : "父级"}
                      </td>
                      <td>
                        <div className="flex flex-wrap gap-1">
                          {a.aux_types.length === 0 ? (
                            <span className="text-[#c5cbd9]">-</span>
                          ) : (
                            a.aux_types.map((t) => (
                              <Badge key={t} tone="neutral">
                                {AUX_OPTIONS.find((o) => o.value === t)?.label ?? t}
                              </Badge>
                            ))
                          )}
                        </div>
                      </td>
                      <td>
                        <Badge tone={a.is_active ? "success" : "neutral"}>
                          {a.is_active ? "启用" : "停用"}
                        </Badge>
                      </td>
                      <td className="text-right whitespace-nowrap">
                        {canEdit && (
                          <div className="inline-flex items-center gap-2.5">
                            <button
                              type="button"
                              onClick={() => openCreateChild(a)}
                              className="text-[#16794d] hover:underline"
                            >
                              新增子级
                            </button>
                            <button
                              type="button"
                              onClick={() => openEdit(a)}
                              className="text-[#525b73] hover:text-[#1e2433] hover:underline"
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
      )}

      <Drawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        title={
          editing ? `编辑科目：${editing.code}` : `新增下级科目（上级：${parentAccount?.code ?? ""}）`
        }
        footer={
          <>
            <Button variant="outline" onClick={() => setDrawerOpen(false)}>
              取消
            </Button>
            <Button variant="primary" disabled={saving} onClick={() => void handleSave()}>
              {saving ? "保存中…" : "确认保存"}
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          {formError && <Alert tone="danger">{formError}</Alert>}
          {!editing && (
            <div>
              <label className="mb-1 block text-xs font-medium text-[#525b73]">上级科目</label>
              <NativeSelect
                value={parentAccount?.id ?? ""}
                onChange={(e) => {
                  const selected = accounts.find((item) => item.id === e.target.value) ?? null;
                  setParentAccount(selected);
                  if (selected) {
                    setFormCode(`${selected.code}01`);
                    setFormAux(selected.aux_types);
                  }
                }}
                className="h-9 w-full text-sm"
              >
                {accounts.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.code} {item.name}
                  </option>
                ))}
              </NativeSelect>
            </div>
          )}
          <div>
            <label className="mb-1 block text-xs font-medium text-[#525b73]">科目编码</label>
            <Input
              disabled={Boolean(editing)}
              value={formCode}
              onChange={(e) => setFormCode(e.target.value)}
              className="num font-mono"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-[#525b73]">科目名称</label>
            <Input
              value={formName}
              onChange={(e) => setFormName(e.target.value)}
              placeholder="例如：招商银行基本户"
            />
          </div>
          <div>
            <div className="mb-1.5 text-xs font-medium text-[#525b73]">挂接辅助核算</div>
            <div className="flex flex-wrap gap-2">
              {AUX_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => toggleAux(opt.value)}
                  className={`rounded-lg border px-2.5 py-1 text-xs transition ${
                    formAux.includes(opt.value)
                      ? "border-[#168a5a] bg-[#f3f9f6] text-[#16794d]"
                      : "border-[#dfe4ee] text-[#525b73] hover:bg-[#f6f7fb]"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>
          {editing && (
            <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-[#2f364d]">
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
