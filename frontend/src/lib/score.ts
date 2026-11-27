/** Пороги «светофора» для индекса эффективности 0..100. */
export const SCORE_GOOD = 85;
export const SCORE_WARN = 70;

/** Ниже этой полноты паспорта расчёт нормы считается менее достоверным, %. */
export const COMPLETENESS_MIN = 90;

export type Light = 'green' | 'amber' | 'red';

export function scoreLight(score: number): Light {
  if (score >= SCORE_GOOD) return 'green';
  return score >= SCORE_WARN ? 'amber' : 'red';
}

export const LIGHT_COLORS: Record<Light, string> = {
  green: '#10b981',
  amber: '#f59e0b',
  red: '#ef4444',
};

export const LIGHT_LABELS: Record<Light, string> = {
  green: `в норме (от ${SCORE_GOOD})`,
  amber: `внимание (${SCORE_WARN}–${SCORE_GOOD - 1})`,
  red: `проблема (ниже ${SCORE_WARN})`,
};
