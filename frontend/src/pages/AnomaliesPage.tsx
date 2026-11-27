import { useState } from 'react';
import type { AnomalyRecommendation, TargetDepartment } from '../api/types';
import { AnomalyCard } from '../components/analytics/AnomalyCard';
import { WhatIfPanel } from '../components/analytics/WhatIfPanel';
import { PageHeader } from '../components/layout/PageHeader';
import { Card } from '../components/ui/Card';
import { CheckboxField } from '../components/ui/Controls';
import { EmptyState, ErrorState, Skeleton } from '../components/ui/States';
import { useAnomalies } from '../hooks/queries';
import { isAntifraud } from '../lib/antifraud';
import { errorMessage } from '../lib/errors';
import { formatRub } from '../lib/format';
import { DEPARTMENT_LABELS } from '../lib/labels';
import { isQuickWin, QUICK_WIN_MONTHS } from '../lib/payback';

const DEPARTMENTS: Array<TargetDepartment | 'all'> = ['all', 'maintenance', 'security', 'it', 'hr'];

type StatusFilter = 'active' | 'resolved' | 'false_positive' | 'all';

const STATUSES: Array<{ key: StatusFilter; label: string }> = [
  { key: 'active', label: 'Активные' },
  { key: 'resolved', label: 'Устранённые' },
  { key: 'false_positive', label: 'Ложные' },
  { key: 'all', label: 'Все' },
];

function matchesStatus(item: AnomalyRecommendation, filter: StatusFilter): boolean {
  if (filter === 'all') return true;
  if (filter === 'active') return item.status === 'open' || item.status === 'in_progress';
  return item.status === filter;
}

function chip(selected: boolean): string {
  return `rounded-lg px-2.5 py-1 text-xs font-medium transition ${
    selected ? 'bg-post-blue text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
  }`;
}

export function AnomaliesPage() {
  const [pageTab, setPageTab] = useState<'incidents' | 'whatif'>('incidents');
  const [deptFilter, setDeptFilter] = useState<TargetDepartment | 'all'>('all');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('active');
  const [quickOnly, setQuickOnly] = useState(false);
  const anomalies = useAnomalies({
    target_department: deptFilter === 'all' ? undefined : deptFilter,
  });
  const list = (anomalies.data ?? []).filter(
    (item) =>
      matchesStatus(item, statusFilter) &&
      (!quickOnly || (!isAntifraud(item.anomaly_code) && isQuickWin(item.est_capex_rub, item.payback_months))),
  );
  const effect = list
    .filter((item) => !isAntifraud(item.anomaly_code))
    .reduce((sum, item) => sum + item.potential_saving_rub_year, 0);

  return (
    <div className="space-y-5">
      <PageHeader onRefresh={() => void anomalies.refetch()} refreshing={anomalies.isFetching} />

      <div className="inline-flex flex-wrap gap-1 rounded-xl border border-slate-200 bg-white p-1 shadow-sm">
        <button
          type="button"
          onClick={() => setPageTab('incidents')}
          aria-pressed={pageTab === 'incidents'}
          className={`rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
            pageTab === 'incidents'
              ? 'bg-post-blue text-white shadow-sm'
              : 'text-slate-600 hover:bg-post-surface hover:text-post-navy'
          }`}
        >
          Инциденты и Акты ({list.length})
        </button>
        <button
          type="button"
          onClick={() => setPageTab('whatif')}
          aria-pressed={pageTab === 'whatif'}
          className={`rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
            pageTab === 'whatif'
              ? 'bg-post-blue text-white shadow-sm'
              : 'text-slate-600 hover:bg-post-surface hover:text-post-navy'
          }`}
        >
          Симулятор окупаемости («Что если»)
        </button>
      </div>

      {pageTab === 'incidents' ? (
        <Card>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold">Инциденты перерасхода и рекомендации</h2>
              <p className="text-xs text-slate-500">
                Показано: {list.length}, потенциал экономии {formatRub(effect)} в год
              </p>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {STATUSES.map((s) => (
                <button
                  key={s.key}
                  type="button"
                  onClick={() => setStatusFilter(s.key)}
                  aria-pressed={statusFilter === s.key}
                  className={chip(statusFilter === s.key)}
                >
                  {s.label}
                </button>
              ))}
            </div>
          </div>

          <div className="mb-3 flex flex-wrap items-center gap-1.5">
            {DEPARTMENTS.map((dep) => (
              <button
                key={dep}
                type="button"
                onClick={() => setDeptFilter(dep)}
                aria-pressed={deptFilter === dep}
                className={chip(deptFilter === dep)}
              >
                {dep === 'all' ? 'Все службы' : DEPARTMENT_LABELS[dep]}
              </button>
            ))}
          </div>

          <CheckboxField
            className="mb-4"
            label="Только быстрые победы"
            hint={`Без капитальных затрат или с окупаемостью не дольше ${QUICK_WIN_MONTHS} месяцев`}
            checked={quickOnly}
            onChange={(e) => setQuickOnly(e.target.checked)}
          />

          {anomalies.isError && (
            <ErrorState message={errorMessage(anomalies.error)} onRetry={() => void anomalies.refetch()} />
          )}

          <div className="space-y-3">
            {anomalies.isLoading &&
              Array.from({ length: 3 }, (_, i) => <Skeleton key={i} className="h-28" />)}
            {list.map((item) => (
              <AnomalyCard key={item.id} item={item} />
            ))}
            {!anomalies.isLoading && !anomalies.isError && list.length === 0 && (
              <EmptyState title="Аномалии по выбранным условиям не найдены" />
            )}
          </div>
        </Card>
      ) : (
        <WhatIfPanel />
      )}
    </div>
  );
}
