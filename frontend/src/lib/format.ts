/** Форматирование чисел, денег и дат для интерфейса (локаль ru-RU). */

function isEmpty(value: number | null | undefined): value is null | undefined {
  return value === undefined || value === null || Number.isNaN(value);
}

export function formatRub(value?: number | null): string {
  if (isEmpty(value)) {
    return '—';
  }
  return `${Math.round(value).toLocaleString('ru-RU')}\u00A0₽`;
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

/** Дробное число в русской локали без лишних нулей на конце (`3.1` → `3,1`, `3.0` → `3`). */
export function formatDecimal(value?: number | null, maxFractionDigits = 2): string {
  if (isEmpty(value)) {
    return '—';
  }
  return value.toLocaleString('ru-RU', {
    minimumFractionDigits: 0,
    maximumFractionDigits: maxFractionDigits,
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
  'янв.',
  'февр.',
  'март',
  'апр.',
  'май',
  'июнь',
  'июль',
  'авг.',
  'сент.',
  'окт.',
  'нояб.',
  'дек.',
];

const MONTHS_TITLE = [
  'Январь',
  'Февраль',
  'Март',
  'Апрель',
  'Май',
  'Июнь',
  'Июль',
  'Август',
  'Сентябрь',
  'Октябрь',
  'Ноябрь',
  'Декабрь',
];

const MONTHS_ACCUSATIVE = [
  'январь',
  'февраль',
  'март',
  'апрель',
  'май',
  'июнь',
  'июль',
  'август',
  'сентябрь',
  'октябрь',
  'ноябрь',
  'декабрь',
];

const MONTHS_DATIVE = [
  'январю',
  'февралю',
  'марту',
  'апрелю',
  'маю',
  'июню',
  'июлю',
  'августу',
  'сентябрю',
  'октябрю',
  'ноябрю',
  'декабрю',
];

function parsePeriodParts(period?: string | null): { year: string; idx: number } | null {
  if (!period) {
    return null;
  }
  const [year, month] = period.split('-');
  const idx = Number(month) - 1;
  if (!year || Number.isNaN(idx) || idx < 0 || idx > 11) {
    return null;
  }
  return { year, idx };
}

/** `2026-11` → `Ноябрь 2026` (именительный падеж для шапок и селектов). */
export function formatPeriod(period?: string | null): string {
  if (!period) {
    return '—';
  }
  const parsed = parsePeriodParts(period);
  return parsed ? `${MONTHS_TITLE[parsed.idx]} ${parsed.year}` : period;
}

/** `2026-11` → `ноябрь 2026` (винительный падеж внутри фразы: «за ноябрь 2026»). */
export function formatPeriodAccusative(period?: string | null): string {
  if (!period) {
    return '—';
  }
  const parsed = parsePeriodParts(period);
  return parsed ? `${MONTHS_ACCUSATIVE[parsed.idx]} ${parsed.year}` : period;
}

/** `2026-11` → `ноябрю 2026` (дательный падеж для сравнения: «к ноябрю 2026»). */
export function formatPeriodDative(period?: string | null): string {
  if (!period) {
    return '—';
  }
  const parsed = parsePeriodParts(period);
  return parsed ? `${MONTHS_DATIVE[parsed.idx]} ${parsed.year}` : period;
}

/** `2026-11` → `нояб. 26` — компактная подпись для осей графиков. */
export function formatPeriodShort(period?: string | null): string {
  if (!period) {
    return '—';
  }
  const parsed = parsePeriodParts(period);
  return parsed ? `${MONTHS_SHORT[parsed.idx]} ${parsed.year.slice(2)}` : period;
}

/** `2026-11-24` → `24.11.2026` */
export function formatDate(iso?: string | null): string {
  if (!iso) {
    return '—';
  }
  const [year, month, day] = iso.slice(0, 10).split('-');
  return year && month && day ? `${day}.${month}.${year}` : iso;
}

/** Убирает служебные пометки сида («учебный адрес», «синтетические данные»), сохраняя переносы строк. */
export function cleanDisplayText(text?: string | null): string {
  if (!text) {
    return '';
  }
  return text
    .replace(/[ \t]*\((?:учебный адрес|синтетические данные|тестовые данные|синтетика|тест)\)/gi, '')
    .replace(/(?<=\S)[ \t]{2,}/g, ' ')
    .trim();
}

/** Убирает повтор индекса ОПС в названии задачи, когда индекс уже выведен рядом в плашке. */
export function cleanTaskTitle(title?: string | null, postalCode?: string | null): string {
  const cleaned = formatRuProse(cleanDisplayText(title));
  if (!postalCode) {
    return cleaned;
  }
  const escaped = postalCode.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return cleaned
    .replace(new RegExp(`\\s*(?:в\\s+)?ОПС\\s*(?:№\\s*)?${escaped}\\b`, 'gi'), '')
    .replace(/[ \t]{2,}/g, ' ')
    .trim();
}

/** Приводит одиночные десятичные точки (`2.1 раза`, `109.5%`) к запятым, не ломая даты и коды СанПиН/ГОСТ, и унифицирует знак ₽. */
export function formatRuProse(text?: string | null): string {
  if (!text) {
    return '';
  }
  return text
    .replace(/[ \t]*\(Z=[-+]?\d+(?:[.,]\d+)?\)/gi, '')
    .replace(/(?<![\d.,])(\d+)\.(\d+)(?![\d.,])/g, '$1,$2')
    .replace(/(\d)\s*руб(?:лей|ля|ль)\b/gi, '$1\u00A0₽')
    .replace(/(\d)\s*руб\.(?=[ \t]*(?:[А-ЯЁA-Z]|\d+[.)]\s))/g, '$1\u00A0₽.')
    .replace(/(\d)\s*руб\.?/gi, '$1\u00A0₽')
    .replace(/\bВЫРОС\b/g, 'вырос')
    .replace(/\bбез CAPEX\b/gi, 'без вложений')
    .replace(/\bпри CAPEX\b/gi, 'при вложениях')
    .replace(/\bCAPEX\b/g, 'вложения')
    .replace(/[ \t]+\./g, '.')
    .trim();
}
