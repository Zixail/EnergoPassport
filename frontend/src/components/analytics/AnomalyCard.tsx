import type { AnomalyRecommendation } from '../../api/types';
import { formatPeriod, formatRub } from '../../lib/format';
import {
  ANOMALY_CODE_LABELS,
  DEPARTMENT_LABELS,
  RESOURCE_LABELS,
  labelOf,
} from '../../lib/labels';
import { AnomalyStatusBadge, SeverityBadge } from '../ui/Badges';

/** Карточка аномалии: что случилось, почему, что делать и сколько это стоит в рублях. */
export function AnomalyCard({ item }: { item: AnomalyRecommendation }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-post-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="font-semibold text-post-navy">
          ОПС {item.postal_code} ({item.office_name}) • +{item.overconsumption_pct}% по ресурсу{' '}
          {labelOf(RESOURCE_LABELS, item.resource_code).toLowerCase()}
        </div>
        <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-bold text-emerald-800">
          Эффект: {formatRub(item.potential_saving_rub_year)} / год
        </span>
      </div>

      <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
        <SeverityBadge value={item.severity} />
        <AnomalyStatusBadge value={item.status} />
        <span className="text-slate-500">{labelOf(ANOMALY_CODE_LABELS, item.anomaly_code)}</span>
        <span className="text-slate-400">• {formatPeriod(item.period)}</span>
      </div>

      <p className="mt-2 text-sm text-slate-700">{item.explanation_ru}</p>
      <p className="mt-1 text-xs font-medium text-post-blue">
        Рекомендация ({DEPARTMENT_LABELS[item.target_department]}): {item.recommended_action_ru}
      </p>

      {(item.est_capex_rub !== undefined || item.payback_months !== undefined) && (
        <p className="mt-1.5 text-xs text-slate-500">
          {item.est_capex_rub !== undefined && <>Затраты на устранение: {formatRub(item.est_capex_rub)}</>}
          {item.est_capex_rub !== undefined && item.payback_months !== undefined && ' • '}
          {item.payback_months !== undefined && <>окупаемость: {item.payback_months} мес.</>}
        </p>
      )}
    </div>
  );
}
