import type { PostOfficeSummary } from '../api/types';

/** Главный контур — тепло (с газом для собственных котельных), остальное — дополнительные. */
export type Contour = 'heat' | 'other';

export const CONTOUR_RESOURCES: Record<Contour, string[]> = {
  heat: ['heat', 'gas'],
  other: ['electricity', 'cold_water', 'hot_water'],
};

export const CONTOUR_TITLES: Record<Contour, string> = {
  heat: 'Теплоснабжение',
  other: 'Электроэнергия и вода',
};

/** Индекс 0..100 нужного контура у отделения, филиала или макрорегиона. */
export function contourScore(
  contour: Contour,
  item: Pick<PostOfficeSummary, 'heat_efficiency_score' | 'other_resources_efficiency_score'>,
): number | undefined {
  return contour === 'heat' ? item.heat_efficiency_score : item.other_resources_efficiency_score;
}
