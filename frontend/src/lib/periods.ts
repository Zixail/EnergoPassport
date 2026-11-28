/** Расчётные периоды показаний в формате `YYYY-MM` и разбор числового ввода. */

export const PERIOD_RE = /^\d{4}-(0[1-9]|1[0-2])$/;

export function currentPeriod(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
}

/** `2026-11` → `2026-12` */
export function nextPeriod(period: string): string {
  const [year, month] = period.split('-').map(Number);
  if (!year || !month) {
    return currentPeriod();
  }
  const next = new Date(Date.UTC(year, month, 1));
  return `${next.getUTCFullYear()}-${String(next.getUTCMonth() + 1).padStart(2, '0')}`;
}

/** Число из поля ввода; запятая считается десятичным разделителем. */
export function parseNumber(text: string): number | undefined {
  if (text.trim() === '') {
    return undefined;
  }
  const parsed = Number(text.replace(',', '.'));
  return Number.isNaN(parsed) ? undefined : parsed;
}
