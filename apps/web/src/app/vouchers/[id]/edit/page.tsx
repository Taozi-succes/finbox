"use client";

import { useParams } from "next/navigation";
import { AppShell } from "@/components/AppShell";
import { VoucherEditor } from "@/components/VoucherEditor";

export default function EditVoucherPage() {
  const params = useParams<{ id: string }>();
  const voucherId = typeof params?.id === "string" ? params.id : "";
  return (
    <AppShell>
      <VoucherEditor mode="edit" voucherId={voucherId} />
    </AppShell>
  );
}
