"use client";

import { AppShell } from "@/components/AppShell";
import { VoucherEditor } from "@/components/VoucherEditor";

export default function NewVoucherPage() {
  return (
    <AppShell>
      <VoucherEditor mode="create" />
    </AppShell>
  );
}
