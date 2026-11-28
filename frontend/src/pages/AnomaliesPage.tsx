import { useState } from 'react';
import type { AnomalyRecommendation, TargetDepartment } from '../api/types';
import { AnomalyCard } from '../components/analytics/AnomalyCard';
import { NetworkMlPanel } from '../components/analytics/NetworkMlPanel';
import { WhatIfPanel } from '../components/analytics/WhatIfPanel';
import { PageHeader } from '../components/layout/PageHeader';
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
    selected
      ? 'bg-post-black text-white'
      : 'bg-post-surface text-post-metal hover:bg-[#E4E6F5] hover:text-post-black'
  }`;
}

export function AnomaliesPage() {
  const [pageTab, setPageTab] = useState<'incidents' | 'whatif' | 'ml'>('incidents');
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
    <div className="space-y-6">
      <PageHeader onRefresh={() => void anomalies.refetch()} refreshing={anomalies.isFetching} />

      <div className="inline-flex flex-wrap gap-1 rounded-2xl bg-post-surface p-1.5">
        <button
          type="button"
          onClick={() => setPageTab('incidents')}
          aria-pressed={pageTab === 'incidents'}
          className={`rounded-xl px-4 py-2 text-xs font-bold transition ${
            pageTab === 'incidents'
              ? 'bg-white text-post-navy shadow-sm'
              : 'text-post-metal hover:text-post-black'
          }`}
        >
          Инциденты и Акты ({list.length})
        </button>
        <button
          type="button"
          onClick={() => setPageTab('whatif')}
          aria-pressed={pageTab === 'whatif'}
          className={`rounded-xl px-4 py-2 text-xs font-bold transition ${
            pageTab === 'whatif'
              ? 'bg-white text-post-navy shadow-sm'
              : 'text-post-metal hover:text-post-black'
          }`}
        >
          Симулятор окупаемости («Что если»)
        </button>
        <button
          type="button"
          onClick={() => setPageTab('ml')}
          aria-pressed={pageTab === 'ml'}
          className={`rounded-xl px-4 py-2 text-xs font-bold transition ${
            pageTab === 'ml'
              ? 'bg-white text-post-navy shadow-sm'
              : 'text-post-metal hover:text-post-black'
          }`}
        >
          ML-диагностика сети
        </button>
      </div>

      {pageTab === 'incidents' ? (
        <section>
          <div className="border-b border-post-border pb-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs text-post-metal">
                <span>Найдено инцидентов: </span>
                <b className="text-post-black">{list.length}</b>
                <span> · Потенциал экономии: </span>
                <b className="text-emerald-700">{`${formatRub(effect)}/год`}</b>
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

            <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-1.5">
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
                label={`Окупаемость ≤ ${QUICK_WIN_MONTHS} мес.`}
                checked={quickOnly}
                onChange={(e) => setQuickOnly(e.target.checked)}
              />
            </div>
          </div>

          {anomalies.isError && (
            <div className="mt-4">
              <ErrorState message={errorMessage(anomalies.error)} onRetry={() => void anomalies.refetch()} />
            </div>
          )}

          <div className="divide-y divide-post-border">
            {anomalies.isLoading &&
              Array.from({ length: 3 }, (_, i) => <Skeleton key={i} className="my-4 h-28" />)}
            {list.map((item) => (
              <AnomalyCard key={item.id} item={item} />
            ))}
            {!anomalies.isLoading && !anomalies.isError && list.length === 0 && (
              <div className="py-8">
                <EmptyState title="Аномалии по выбранным условиям не найдены" />
              </div>
            )}
          </div>
        </section>
      ) : pageTab === 'whatif' ? (
        <WhatIfPanel />
      ) : (
        <NetworkMlPanel />
      )}
    </div>
  );
}
