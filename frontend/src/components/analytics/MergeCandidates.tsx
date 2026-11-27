import { Link } from 'react-router-dom';
import type { PostOfficeSummary } from '../../api/types';
import { useOffices } from '../../hooks/queries';
import { formatNumber, formatRub } from '../../lib/format';

/** Критерии отбора: маленькое отделение с низким индексом или дорогим обслуживанием посетителя. */
const SMALL_AREA_SQM = 70;
const LOW_SCORE = 80;

function distanceKm(a: PostOfficeSummary, b: PostOfficeSummary): number | undefined {
  if (a.lat == null || a.lon == null || b.lat == null || b.lon == null) {
    return undefined;
  }
  const rad = Math.PI / 180;
  const h =
    Math.sin(((b.lat - a.lat) * rad) / 2) ** 2 +
    Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(((b.lon - a.lon) * rad) / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}

function candidates(offices: PostOfficeSummary[]) {
  const costs = offices.map((o) => o.cost_per_visitor_rub).sort((a, b) => a - b);
  const topQuarter = costs[Math.floor(costs.length * 0.75)] ?? Infinity;
  return offices
    .filter(
      (o) =>
        o.area_sqm <= SMALL_AREA_SQM &&
        ((o.efficiency_score ?? 100) < LOW_SCORE || o.cost_per_visitor_rub >= topQuarter),
    )
    .map((office) => {
      const nearest = offices
        .filter((o) => o.id !== office.id && o.region_id === office.region_id)
        .map((o) => ({ office: o, km: distanceKm(office, o) }))
        .filter((x): x is { office: PostOfficeSummary; km: number } => x.km !== undefined)
        .sort((a, b) => a.km - b.km)[0];
      return { office, nearest };
    });
}

/** Гипотеза объединения мелких затратных отделений с соседними — для проверки, не решение. */
export function MergeCandidates() {
  const offices = useOffices();
  const rows = candidates(offices.data ?? []);

  return (
    <details className="mt-4 rounded-xl border border-slate-200 bg-post-surface p-3">
      <summary className="cursor-pointer text-sm font-semibold text-post-navy">
        Гипотеза: объединить мелкие затратные отделения ({rows.length})
      </summary>
      <p className="mt-2 text-xs text-slate-600">
        Отбор: площадь до {SMALL_AREA_SQM} м² и индекс ниже {LOW_SCORE} либо затраты на посетителя в
        верхней четверти сети. Это повод для проверки: эффект не рассчитан, доступность услуг для
        жителей нужно оценить отдельно.
      </p>
      <ul className="mt-2 divide-y divide-slate-200 text-xs">
        {rows.map(({ office, nearest }) => (
          <li key={office.id} className="flex flex-wrap justify-between gap-x-4 gap-y-1 py-2">
            <span>
              <Link to={`/offices/${office.id}`} className="font-semibold text-post-blue hover:underline">
                ОПС {office.postal_code}
              </Link>{' '}
              · {office.area_sqm} м² · индекс {formatNumber(office.efficiency_score, 0)} ·{' '}
              {formatRub(office.total_cost_month_rub)}/мес ·{' '}
              {formatNumber(office.cost_per_visitor_rub, 1)} ₽ на посетителя
            </span>
            <span className="text-slate-500">
              {nearest
                ? `Ближайшее в регионе: ${nearest.office.postal_code}, ${formatNumber(nearest.km, 1)} км`
                : 'Расстояние до соседних неизвестно'}
            </span>
          </li>
        ))}
      </ul>
      {rows.length === 0 && <p className="mt-2 text-xs text-slate-500">Подходящих отделений нет.</p>}
    </details>
  );
}
