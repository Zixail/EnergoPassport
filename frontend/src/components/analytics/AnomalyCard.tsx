import { useState } from 'react';
import { ClipboardPlus } from 'lucide-react';
import { Link } from 'react-router-dom';
import type { AnomalyRecommendation, MaintenanceTaskType } from '../../api/types';
import { formatPeriod, formatRub } from '../../lib/format';
import {
  ANOMALY_CODE_LABELS,
  DEPARTMENT_LABELS,
  RESOURCE_LABELS,
  labelOf,
} from '../../lib/labels';
import { useRole } from '../../lib/role';
import { TaskFormModal } from '../forms/TaskFormModal';
import { AnomalyStatusBadge, SeverityBadge } from '../ui/Badges';
import { Button } from '../ui/Button';

/** Какой вид работы предлагать по аномалии: проверка узла учёта, ремонт или ТО. */
function suggestedTaskType(item: AnomalyRecommendation): MaintenanceTaskType {
  if (item.target_department === 'security') return 'maintenance';
  if (item.est_capex_rub && item.est_capex_rub > 0) return 'repair';
  return 'maintenance';
}

/** Карточка аномалии: что случилось, почему, что делать и сколько это стоит в рублях. */
export function AnomalyCard({ item }: { item: AnomalyRecommendation }) {
  const { can } = useRole();
  const [taskOpen, setTaskOpen] = useState(false);

  return (
    <div className="rounded-xl border border-slate-200 bg-post-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="font-semibold text-post-navy">
          <Link to={`/offices/${item.office_id}`} className="hover:underline">
            ОПС {item.postal_code} ({item.office_name})
          </Link>{' '}
          • +{item.overconsumption_pct}% по ресурсу{' '}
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

      <div className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
        <div className="rounded-lg bg-white px-2.5 py-1.5">
          <div className="text-[11px] text-slate-500">Факт</div>
          <div className="font-bold text-rose-700">{item.actual_value}</div>
        </div>
        <div className="rounded-lg bg-white px-2.5 py-1.5">
          <div className="text-[11px] text-slate-500">Эталон близнецов</div>
          <div className="font-bold text-emerald-700">{item.expected_twin_value}</div>
        </div>
        <div className="rounded-lg bg-white px-2.5 py-1.5">
          <div className="text-[11px] text-slate-500">Потери в месяц</div>
          <div className="font-bold">{formatRub(item.potential_saving_rub_month)}</div>
        </div>
        <div className="rounded-lg bg-white px-2.5 py-1.5">
          <div className="text-[11px] text-slate-500">Затраты / окупаемость</div>
          <div className="font-bold">
            {formatRub(item.est_capex_rub ?? 0)}
            {item.payback_months ? ` / ${item.payback_months} мес.` : ''}
          </div>
        </div>
      </div>

      <p className="mt-3 text-sm text-slate-700">{item.explanation_ru}</p>
      <p className="mt-1 text-xs font-medium text-post-blue">
        Рекомендация ({DEPARTMENT_LABELS[item.target_department]}): {item.recommended_action_ru}
      </p>

      {can('maintenance:create') && (
        <div className="mt-3">
          <Button
            variant="secondary"
            size="sm"
            icon={<ClipboardPlus className="h-3.5 w-3.5" />}
            onClick={() => setTaskOpen(true)}
          >
            Создать задачу в журнале
          </Button>
        </div>
      )}

      {taskOpen && (
        <TaskFormModal
          onClose={() => setTaskOpen(false)}
          defaults={{
            office_id: item.office_id,
            task_type: suggestedTaskType(item),
            title: `${labelOf(ANOMALY_CODE_LABELS, item.anomaly_code)}: ${item.recommended_action_ru}`.slice(0, 190),
            notes: item.explanation_ru,
            linked_anomaly_id: item.id,
          }}
        />
      )}
    </div>
  );
}
