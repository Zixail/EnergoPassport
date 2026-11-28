import type { NetworkOverview } from '../../api/types';
import { formatNumber } from '../../lib/format';
import { COMPLETENESS_MIN } from '../../lib/score';

/** Полнота паспортов по филиалам УФПС: от неё зависит достоверность норм. */
export function CompletenessPanel({ overview }: { overview: NetworkOverview }) {
  const total = overview.passport_completeness_pct;
  const low = overview.low_completeness_offices_count ?? 0;
  const branches = [...(overview.ufps_summary ?? [])].sort(
    (a, b) => a.passport_completeness_pct - b.passport_completeness_pct,
  );

  return (
    <div>
      <div className="flex flex-wrap items-baseline gap-x-2">
        <span
          className={`text-2xl font-bold ${
            total !== undefined && total < COMPLETENESS_MIN ? 'text-amber-700' : 'text-emerald-700'
          }`}
        >
          {total === undefined ? '—' : `${formatNumber(total, 0)}%`}
        </span>
        <span className="text-xs text-slate-500">
          по сети · отделений ниже {COMPLETENESS_MIN}%: {low}
        </span>
      </div>
      <ul className="mt-3 space-y-2.5">
        {branches.map((branch) => {
          const warn = branch.passport_completeness_pct < COMPLETENESS_MIN;
          return (
            <li key={branch.name} className="text-xs">
              <div className="flex items-baseline justify-between gap-3">
                <span className="min-w-0 leading-snug text-slate-700">{branch.name}</span>
                <b className={`shrink-0 tabular-nums ${warn ? 'text-amber-700' : 'text-slate-800'}`}>
                  {formatNumber(branch.passport_completeness_pct, 0)}%
                </b>
              </div>
              <div className="relative mt-1 h-2 rounded-full bg-slate-200/80" aria-hidden="true">
                <div
                  className={`h-full rounded-full ${warn ? 'bg-amber-500' : 'bg-emerald-500'}`}
                  style={{ width: `${Math.min(100, branch.passport_completeness_pct)}%` }}
                />
                {/* Порог достоверности 90% */}
                <div
                  className="absolute -top-1 h-4 w-0.5 rounded bg-slate-700"
                  style={{ left: `${COMPLETENESS_MIN}%` }}
                />
              </div>
            </li>
          );
        })}
      </ul>
      <p className="mt-3 text-[11px] text-slate-500">
        Отметка на полосе — порог {COMPLETENESS_MIN}%: ниже него норма расхода менее достоверна.
      </p>
    </div>
  );
}
