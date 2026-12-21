import { pinyin } from "pinyin-pro";
import type { AccountItem } from "@/lib/api";

export interface IndexedAccount {
  account: AccountItem;
  codeLower: string;
  nameLower: string;
  pinyinFull: string;
  pinyinInitials: string;
}

export function buildAccountIndex(accounts: AccountItem[]): IndexedAccount[] {
  return accounts
    .filter((a) => a.is_leaf && a.is_active)
    .map((account) => {
      const full = pinyin(account.name, { toneType: "none", type: "array" })
        .join("")
        .toLowerCase()
        .replace(/[^a-z0-9]/g, "");
      const initials = pinyin(account.name, {
        pattern: "first",
        toneType: "none",
        type: "array",
      })
        .join("")
        .toLowerCase()
        .replace(/[^a-z0-9]/g, "");
      return {
        account,
        codeLower: account.code.toLowerCase(),
        nameLower: account.name.toLowerCase(),
        pinyinFull: full,
        pinyinInitials: initials,
      };
    });
}

export function searchIndexedAccounts(
  index: IndexedAccount[],
  query: string,
  limit = 16,
): AccountItem[] {
  const kw = query.trim().toLowerCase();
  if (!kw) return index.slice(0, limit).map((i) => i.account);

  const scored: { score: number; account: AccountItem }[] = [];
  for (const item of index) {
    let score = 0;
    if (item.codeLower === kw) {
      score = 100;
    } else if (item.codeLower.startsWith(kw)) {
      score = 90;
    } else if (item.pinyinInitials === kw) {
      score = 85;
    } else if (item.pinyinInitials.startsWith(kw)) {
      score = 80;
    } else if (item.nameLower.startsWith(kw)) {
      score = 75;
    } else if (item.pinyinFull.startsWith(kw)) {
      score = 70;
    } else if (item.codeLower.includes(kw)) {
      score = 60;
    } else if (item.nameLower.includes(kw)) {
      score = 55;
    } else if (item.pinyinInitials.includes(kw)) {
      score = 50;
    } else if (item.pinyinFull.includes(kw)) {
      score = 45;
    }
    if (score > 0) {
      scored.push({ score, account: item.account });
    }
  }
  scored.sort(
    (a, b) => b.score - a.score || a.account.code.localeCompare(b.account.code),
  );
  return scored.slice(0, limit).map((s) => s.account);
}
