// 全整数分（BigInt）财务金额工具，严禁使用 JS 浮点数计算金额

export function toCents(raw: string): bigint {
  const s = raw.trim().replace(/,/g, "");
  if (!s) return BigInt(0);
  const neg = s.startsWith("-");
  const unsigned = neg ? s.slice(1) : s;
  if (!/^\d+(\.\d{0,2})?$/.test(unsigned)) return BigInt(0);
  const [intPart, fracPart = ""] = unsigned.split(".");
  const cents = BigInt(intPart) * BigInt(100) + BigInt(fracPart.padEnd(2, "0"));
  return neg ? -cents : cents;
}

export function formatCents(cents: bigint, withSymbol = true): string {
  const neg = cents < BigInt(0);
  const abs = neg ? -cents : cents;
  const intStr = (abs / BigInt(100)).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const fracStr = (abs % BigInt(100)).toString().padStart(2, "0");
  return `${neg ? "-" : ""}${withSymbol ? "¥" : ""}${intStr}.${fracStr}`;
}

export function centsToInput(cents: bigint): string {
  if (cents === BigInt(0)) return "";
  const abs = cents < BigInt(0) ? -cents : cents;
  const intPart = abs / BigInt(100);
  const fracPart = (abs % BigInt(100)).toString().padStart(2, "0");
  return `${intPart}.${fracPart}`;
}

export function formatMoneyStr(raw: string, blankIfZero = false): string {
  const cents = toCents(raw);
  if (blankIfZero && cents === BigInt(0)) return "";
  return formatCents(cents, false);
}

/** 将金额字符串格式化为带人民币符号的展示值（负号前置为 -¥10,000.00） */
export function formatRmb(raw: string): string {
  return formatCents(toCents(raw), true);
}

const CN_DIGITS = ["零", "壹", "贰", "叁", "肆", "伍", "陆", "柒", "捌", "玖"];
const CN_INT_UNITS = ["", "拾", "佰", "仟"];
const CN_SECTION_UNITS = ["", "万", "亿", "兆"];

function sectionToCn(section: number): string {
  const chars: string[] = [];
  let zeroPending = false;
  for (let pos = 3; pos >= 0; pos -= 1) {
    const divisor = 10 ** pos;
    const digit = Math.floor(section / divisor) % 10;
    if (digit === 0) {
      if (chars.length > 0) zeroPending = true;
    } else {
      if (zeroPending) {
        chars.push("零");
        zeroPending = false;
      }
      chars.push(CN_DIGITS[digit] + CN_INT_UNITS[pos]);
    }
  }
  return chars.join("");
}

export function centsToChineseUpper(cents: bigint): string {
  if (cents === BigInt(0)) return "零元整";
  const negative = cents < BigInt(0);
  const abs = negative ? -cents : cents;
  let yuan = abs / BigInt(100);
  const jiao = Number((abs % BigInt(100)) / BigInt(10));
  const fen = Number(abs % BigInt(10));

  const parts: string[] = [];
  if (yuan > BigInt(0)) {
    const sections: number[] = [];
    while (yuan > BigInt(0)) {
      sections.push(Number(yuan % BigInt(10000)));
      yuan /= BigInt(10000);
    }
    if (sections.length > CN_SECTION_UNITS.length) {
      return negative ? `-${formatCents(abs)}` : formatCents(abs);
    }
    const intParts: string[] = [];
    let needZeroBetween = false;
    for (let idx = sections.length - 1; idx >= 0; idx -= 1) {
      const sec = sections[idx];
      if (sec === 0) {
        if (intParts.length > 0) needZeroBetween = true;
        continue;
      }
      if (intParts.length > 0 && (needZeroBetween || sec < 1000)) {
        intParts.push("零");
      }
      intParts.push(sectionToCn(sec) + CN_SECTION_UNITS[idx]);
      needZeroBetween = false;
    }
    parts.push(`${intParts.join("")}元`);
  }

  if (jiao === 0 && fen === 0) {
    parts.push("整");
  } else if (jiao > 0 && fen === 0) {
    parts.push(`${CN_DIGITS[jiao]}角整`);
  } else if (jiao === 0 && fen > 0) {
    if (parts.length > 0) parts.push("零");
    parts.push(`${CN_DIGITS[fen]}分`);
  } else {
    parts.push(`${CN_DIGITS[jiao]}角${CN_DIGITS[fen]}分`);
  }

  return (negative ? "负" : "") + parts.join("");
}

export function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}
