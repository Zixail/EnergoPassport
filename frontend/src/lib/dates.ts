/** Работа с датами в формате `YYYY-MM-DD` без сдвигов часовых поясов. */

export function toIsoDate(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${date.getFullYear()}-${month}-${day}`;
}

export function todayIso(): string {
  return toIsoDate(new Date());
}

/** Разница в сутках между двумя датами `YYYY-MM-DD` (положительная, если `to` позже `from`). */
export function daysBetween(fromIso: string, toIsoValue: string): number {
  const from = Date.parse(`${fromIso}T00:00:00Z`);
  const to = Date.parse(`${toIsoValue}T00:00:00Z`);
  return Math.round((to - from) / 86_400_000);
}

const MONTHS = [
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

export function monthTitle(date: Date): string {
  return `${MONTHS[date.getMonth()]} ${date.getFullYear()}`;
}

/** «через 3 дня», «просрочено на 2 дня», «сегодня» */
export function relativeDays(days: number): string {
  const abs = Math.abs(days);
  const mod10 = abs % 10;
  const mod100 = abs % 100;
  const word =
    mod10 === 1 && mod100 !== 11
      ? 'день'
      : mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)
        ? 'дня'
        : 'дней';
  if (days === 0) {
    return 'сегодня';
  }
  return days > 0 ? `через ${abs} ${word}` : `просрочено на ${abs} ${word}`;
}
