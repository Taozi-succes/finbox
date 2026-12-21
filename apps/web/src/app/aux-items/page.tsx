"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Plus } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Drawer } from "@/components/Drawer";
import { ApiError, apiRequest, type AuxItem, type AuxType } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const AUX_TABS: { type: AuxType; label: string }[] = [
  { type: "CUSTOMER", label: "客户" },
  { type: "SUPPLIER", label: "供应商" },
  { type: "DEPARTMENT", label: "部门" },
  { type: "PROJECT", label: "项目" },
  { type: "EMPLOYEE", label: "员工" },
];

export default function AuxItemsPage() {
  const { activeBook, role } = useAuth();
  const canEdit = role !== "VIEWER";

  const [auxType, setAuxType] = useState<AuxType>("CUSTOMER");
  const [items, setItems] = useState<AuxItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editing, setEditing] = useState<AuxItem | null>(null);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [taxNo, setTaxNo] = useState("");
  const [isActive, setIsActive] = useState(true);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const handledActionRef = useRef(false);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const t = params.get("type") as AuxType | null;
    if (t && AUX_TABS.some((tab) => tab.type === t)) setAuxType(t);
  }, []);

  useEffect(() => {
    if (handledActionRef.current || !canEdit) return;
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    if (params.get("action") === "new") {
      handledActionRef.current = true;
      setEditing(null);
      setCode("");
      setName("");
      setTaxNo("");
      setIsActive(true);
      setFormError(null);
      setDrawerOpen(true);
    }
  }, [canEdit]);

  const loadItems = useCallback(async () => {
    if (!activeBook) {
      setItems([]);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const data = await apiRequest<AuxItem[]>(
        `/books/${activeBook.id}/aux-items?aux_type=${auxType}`,
      );
      setItems(data);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载辅助核算失败");
    } finally {
      setLoading(false);
    }
  }, [activeBook, auxType]);

  useEffect(() => {
    void loadItems();
  }, [loadItems]);

  const openCreate = () => {
    setEditing(null);
    setCode("");
    setName("");
    setTaxNo("");
    setIsActive(true);
    setFormError(null);
    setDrawerOpen(true);
  };

  const openEdit = (item: AuxItem) => {
    setEditing(item);
    setCode(item.code);
    setName(item.name);
    setTaxNo(item.tax_no ?? "");
    setIsActive(item.is_active);
    setFormError(null);
    setDrawerOpen(true);
  };

  const handleSave = async () => {
    if (!activeBook) return;
    setSaving(true);
    setFormError(null);
    try {
      if (editing) {
        await apiRequest(`/books/${activeBook.id}/aux-items/${editing.id}`, {
          method: "PATCH",
          body: { name: name.trim(), tax_no: taxNo.trim() || null, is_active: isActive },
        });
      } else {
        await apiRequest(`/books/${activeBook.id}/aux-items`, {
          method: "POST",
          body: {
            aux_type: auxType,
            code: code.trim(),
            name: name.trim(),
            tax_no: taxNo.trim() || null,
          },
        });
      }
      setDrawerOpen(false);
      await loadItems();
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : "保存失败");
    } finally {
      setSaving(false);
    }
  };

  const currentLabel = AUX_TABS.find((t) => t.type === auxType)?.label ?? "";

  return (
    <AppShell>
      {!activeBook ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-12 text-center">
          <div className="text-sm font-medium text-slate-700">请先创建或选择企业账套</div>
          <Link
            href="/setup"
            className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-700"
          >
            前往建账向导
          </Link>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h1 className="text-xl font-semibold text-slate-900">五维辅助核算档案</h1>
              <p className="mt-0.5 text-xs text-slate-500">
                为应收应付、费用归集与薪酬核算提供标准往来/部门/项目/员工维度。
              </p>
            </div>
            {canEdit && (
              <button
                type="button"
                onClick={openCreate}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-emerald-700"
              >
                <Plus className="h-3.5 w-3.5" />
                新增{currentLabel}
              </button>
            )}
          </div>

          <div className="flex items-center gap-1 rounded-xl border border-slate-200 bg-white p-1.5">
            {AUX_TABS.map((tab) => (
              <button
                key={tab.type}
                type="button"
                onClick={() => setAuxType(tab.type)}
                className={`rounded-lg px-4 py-1.5 text-xs font-medium transition ${
                  auxType === tab.type
                    ? "bg-emerald-600 text-white"
                    : "text-slate-600 hover:bg-slate-100"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          {error && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-700">
              {error}
            </div>
          )}

          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-slate-500">
                  <th className="px-4 py-2.5 font-medium">编码</th>
                  <th className="px-4 py-2.5 font-medium">名称</th>
                  <th className="px-4 py-2.5 font-medium">税号 / 标识</th>
                  <th className="px-4 py-2.5 font-medium">状态</th>
                  <th className="px-4 py-2.5 text-right font-medium">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {loading ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-8 text-center text-slate-400">
                      正在加载…
                    </td>
                  </tr>
                ) : items.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-10 text-center text-slate-400">
                      暂无{currentLabel}档案，点击右上角「新增{currentLabel}」快速建立
                    </td>
                  </tr>
                ) : (
                  items.map((item) => (
                    <tr key={item.id} className="hover:bg-slate-50">
                      <td className="num px-4 py-2.5 font-mono text-slate-700">{item.code}</td>
                      <td className="px-4 py-2.5 font-medium text-slate-900">{item.name}</td>
                      <td className="num px-4 py-2.5 font-mono text-slate-500">
                        {item.tax_no ?? "-"}
                      </td>
                      <td className="px-4 py-2.5">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                            item.is_active
                              ? "bg-emerald-50 text-emerald-700"
                              : "bg-slate-100 text-slate-500"
                          }`}
                        >
                          {item.is_active ? "启用" : "停用"}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        {canEdit && (
                          <button
                            type="button"
                            onClick={() => openEdit(item)}
                            className="text-teal-700 hover:underline"
                          >
                            编辑
                          </button>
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
        title={editing ? `编辑${currentLabel}` : `新增${currentLabel}`}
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
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">编码</label>
            <input
              disabled={Boolean(editing)}
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="例如：C001"
              className="num w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm disabled:bg-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">名称</label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={`输入${currentLabel}名称`}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">
              税号 / 识别码（选填）
            </label>
            <input
              value={taxNo}
              onChange={(e) => setTaxNo(e.target.value.toUpperCase())}
              placeholder="用于数电票抬头自动核验"
              className="num w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-sm uppercase focus:border-teal-600 focus:outline-none"
            />
          </div>
          {editing && (
            <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={isActive}
                onChange={(e) => setIsActive(e.target.checked)}
              />
              启用状态
            </label>
          )}
        </div>
      </Drawer>
    </AppShell>
  );
}
