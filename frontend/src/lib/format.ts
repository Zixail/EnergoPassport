/** Форматирование чисел, денег и дат для интерфейса (локаль ru-RU). */

function isEmpty(value: number | null | undefined): value is null | undefined {
  return value === undefined || value === null || Number.isNaN(value);
}

export function formatRub(value?: number | null): string {
  if (isEmpty(value)) {
    return '—';
  }
  return `${Math.round(value).toLocaleString('ru-RU')} ₽`;
}

export function formatNumber(value?: number | null, fractionDigits = 0): string {
  if (isEmpty(value)) {
    return '—';
  }
  return value.toLocaleString('ru-RU', {
    minimumFractionDigits: fractionDigits,
    maximumFractionDigits: fractionDigits,
  });
}

/** `pluralRu(2, ['день', 'дня', 'дней'])` → `дня` */
export function pluralRu(count: number, forms: [string, string, string]): string {
  const lastTwo = Math.abs(count) % 100;
  const last = lastTwo % 10;
  if (lastTwo >= 11 && lastTwo <= 14) {
    return forms[2];
  }
  if (last === 1) {
    return forms[0];
  }
  return last >= 2 && last <= 4 ? forms[1] : forms[2];
}

const MONTHS_SHORT = [
  'янв',
  'фев',
  'мар',
  'апр',
  'май',
  'июн',
  'июл',
  'авг',
  'сен',
  'окт',
  'ноя',
  'дек',
];

/** `2026-11` → `ноя 2026` */
export function formatPeriod(period?: string | null): string {
  if (!period) {
    return '—';
  }
  const [year, month] = period.split('-');
  const idx = Number(month) - 1;
  if (!year || Number.isNaN(idx) || idx < 0 || idx > 11) {
    return period;
  }
  return `${MONTHS_SHORT[idx]} ${year}`;
}

/** `2026-11` → `ноя 26` — компактная подпись для осей графиков. */
export function formatPeriodShort(period?: string | null): string {
  if (!period) {
    return '—';
  }
  const [year, month] = period.split('-');
  const idx = Number(month) - 1;
  if (!year || Number.isNaN(idx) || idx < 0 || idx > 11) {
    return period;
  }
  return `${MONTHS_SHORT[idx]} ${year.slice(2)}`;
}

/** `2026-11-24` → `24.11.2026` */
export function formatDate(iso?: string | null): string {
  if (!iso) {
    return '—';
  }
  const [year, month, day] = iso.slice(0, 10).split('-');
  return year && month && day ? `${day}.${month}.${year}` : iso;
}
