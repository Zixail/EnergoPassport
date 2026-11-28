/**
 * Антифрод-правила бэкенда (AF-1 — правки показаний, AF-2 — слишком быстрое закрытие работ).
 * Источник: backend/app/routers/readings.py и maintenance.py.
 */

export const ANTIFRAUD_REASON_LABELS: Record<string, string> = {
  backdated_period_edit: 'правка прошлого периода',
  backdated_period_insert: 'ввод показания задним числом',
  reading_value_rollback: 'уменьшение показания счётчика',
  consumption_drop_over_30pct: 'падение расхода более чем на 30%',
  consumption_below_median_threshold: 'расход намного ниже обычного',
};

export function isAntifraud(code?: string | null): boolean {
  return Boolean(code?.startsWith('antifraud_'));
}

/** Заменяет служебные коды причин в тексте бэкенда на понятные формулировки. */
export function humanizeReasons(text: string): string {
  return Object.entries(ANTIFRAUD_REASON_LABELS).reduce(
    (result, [code, label]) => result.split(code).join(label),
    text,
  );
}

/** Минимальное время выполнения ремонта по умолчанию (ANTIFRAUD_MIN_REPAIR_MINUTES). */
export const MIN_REPAIR_MINUTES = 15;
