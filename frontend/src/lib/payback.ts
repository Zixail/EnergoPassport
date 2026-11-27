/** Срок окупаемости, до которого мера считается быстрой победой, месяцев. */
export const QUICK_WIN_MONTHS = 12;

/** Мера без капитальных затрат или окупающаяся за год. */
export function isQuickWin(capexRub?: number, paybackMonths?: number): boolean {
  if (!capexRub) {
    return true;
  }
  return paybackMonths !== undefined && paybackMonths > 0 && paybackMonths <= QUICK_WIN_MONTHS;
}
