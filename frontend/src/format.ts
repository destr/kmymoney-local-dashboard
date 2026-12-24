const DASH = "—";

function normalizeSpaces(text: string): string {
  return text
    .replace(/[\u00A0\u202F]/g, " ")
    .replace(/\u2212/g, "-");
}

function toNumber(value: string | number | null | undefined): number | null {
  if (value === null || value === undefined || value === "") {
    return null;
  }
  const numeric = typeof value === "number" ? value : Number(value);
  return Number.isFinite(numeric) ? numeric : null;
}

export function formatMoney(
  value: string | number | null | undefined,
  currency = "RUB",
): string {
  const numeric = toNumber(value);
  if (numeric === null) {
    return DASH;
  }
  const normalized = numeric === 0 ? 0 : numeric;
  const formatted = new Intl.NumberFormat("ru-RU", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(normalized);
  const symbol = currency === "RUB" ? "₽" : currency;
  return normalizeSpaces(`${formatted} ${symbol}`);
}

export function formatSignedMoney(
  value: string | number | null | undefined,
  currency = "RUB",
): string {
  const numeric = toNumber(value);
  if (numeric === null) {
    return DASH;
  }
  const formatted = formatMoney(numeric, currency);
  return numeric > 0 ? `+${formatted}` : formatted;
}

export function formatPercent(
  value: string | number | null | undefined,
  digits = 2,
): string {
  const numeric = toNumber(value);
  if (numeric === null) {
    return DASH;
  }
  const formatted = new Intl.NumberFormat("ru-RU", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(numeric * 100);
  return normalizeSpaces(`${formatted} %`);
}

export function formatNumber(
  value: string | number | null | undefined,
  digits = 0,
): string {
  const numeric = toNumber(value);
  if (numeric === null) {
    return DASH;
  }
  const formatted = new Intl.NumberFormat("ru-RU", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(numeric);
  return normalizeSpaces(formatted);
}

export function formatQuantity(
  value: string | number | null | undefined,
): string {
  const numeric = toNumber(value);
  if (numeric === null) {
    return DASH;
  }
  const formatted = new Intl.NumberFormat("ru-RU", {
    maximumFractionDigits: 8,
  }).format(numeric);
  return normalizeSpaces(formatted);
}

export function formatDate(value: string | null | undefined): string {
  if (!value) {
    return DASH;
  }
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  if (!match) {
    return value;
  }
  return `${match[3]}.${match[2]}.${match[1]}`;
}

export { DASH };
