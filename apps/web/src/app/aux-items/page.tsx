"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Plus } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Drawer } from "@/components/Drawer";
import { NoBookEmptyState, PageHeader } from "@/components/UiPrimitives";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { ApiError, apiRequest, type AuxItem, type AuxType } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const AUX_TABS = [
  { value: "CUSTOMER", label: "客户" },
  { value: "SUPPLIER", label: "供应商" },
  { value: "DEPARTMENT", label: "部门" },
  { value: "PROJECT", label: "项目" },
  { value: "EMPLOYEE", label: "员工" },
] as const;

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
    if (t && AUX_TABS.some((tab) => tab.value === t)) setAuxType(t);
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

  const currentLabel = AUX_TABS.find((t) => t.value === auxType)?.label ?? "";

  return (
    <AppShell>
      {!activeBook ? (
        <NoBookEmptyState />
      ) : (
        <div className="space-y-4">
          <PageHeader
            title="辅助核算"
            actions={
              canEdit ? (
                <Button variant="primary" onClick={openCreate}>
                  <Plus className="h-3.5 w-3.5" />
                  新增{currentLabel}
                </Button>
              ) : undefined
            }
          />

          <div className="border-y border-[#eceef4] py-2.5">
            <SegmentedControl value={auxType} options={AUX_TABS} onChange={setAuxType} />
          </div>

          {error && <Alert tone="danger">{error}</Alert>}

          <div className="overflow-x-auto rounded-xl border border-[#e3e7f1] bg-white">
            <table className="fin-table text-left">
              <thead>
                <tr>
                  <th>编码</th>
                  <th>名称</th>
                  <th>税号 / 标识</th>
                  <th>状态</th>
                  <th className="text-right">操作</th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr>
                    <td colSpan={5} className="py-10 text-center text-[#8a92a6]">
                      加载中…
                    </td>
                  </tr>
                ) : items.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="py-10 text-center text-[#8a92a6]">
                      暂无{currentLabel}档案
                    </td>
                  </tr>
                ) : (
                  items.map((item) => (
                    <tr key={item.id}>
                      <td className="num font-mono text-[#525b73]">{item.code}</td>
                      <td className="font-medium text-[#1e2433]">{item.name}</td>
                      <td className="num font-mono text-[#8a92a6]">{item.tax_no ?? "-"}</td>
                      <td>
                        <Badge tone={item.is_active ? "success" : "neutral"}>
                          {item.is_active ? "启用" : "停用"}
                        </Badge>
                      </td>
                      <td className="text-right">
                        {canEdit && (
                          <button
                            type="button"
                            onClick={() => openEdit(item)}
                            className="text-[#454a78] hover:text-[#1e2433] hover:underline"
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
          <div>
            <label className="mb-1 block text-xs font-medium text-[#525b73]">编码</label>
            <Input
              disabled={Boolean(editing)}
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="例如：C001"
              className="num font-mono"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-[#525b73]">名称</label>
            <Input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={`输入${currentLabel}名称`}
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-[#525b73]">
              税号 / 识别码（选填）
            </label>
            <Input
              value={taxNo}
              onChange={(e) => setTaxNo(e.target.value.toUpperCase())}
              placeholder="纳税人识别号"
              className="num font-mono uppercase"
            />
          </div>
          {editing && (
            <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-[#2f364d]">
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
