import { useState } from 'react';
import type { TargetDepartment } from '../api/types';
import { AnomalyCard } from '../components/analytics/AnomalyCard';
import { WhatIfPanel } from '../components/analytics/WhatIfPanel';
import { PageHeader } from '../components/layout/PageHeader';
import { Card } from '../components/ui/Card';
import { EmptyState, ErrorState, Skeleton } from '../components/ui/States';
import { useAnomalies } from '../hooks/queries';
import { errorMessage } from '../lib/errors';
import { DEPARTMENT_LABELS } from '../lib/labels';

const FILTERS: Array<TargetDepartment | 'all'> = ['all', 'maintenance', 'security', 'it', 'hr'];

export function AnomaliesPage() {
  const [deptFilter, setDeptFilter] = useState<TargetDepartment | 'all'>('all');
  const anomalies = useAnomalies({
    target_department: deptFilter === 'all' ? undefined : deptFilter,
  });
  const list = anomalies.data ?? [];

  return (
    <div className="space-y-6">
      <PageHeader onRefresh={() => void anomalies.refetch()} refreshing={anomalies.isFetching} />

      <WhatIfPanel />

      <Card>
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold">Реестр объяснимых аномалий и рекомендаций</h2>
          <div className="flex flex-wrap gap-1.5">
            {FILTERS.map((dep) => (
              <button
                key={dep}
                type="button"
                onClick={() => setDeptFilter(dep)}
                aria-pressed={deptFilter === dep}
                className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                  deptFilter === dep
                    ? 'bg-post-blue text-white'
                    : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                {dep === 'all' ? 'Все службы' : DEPARTMENT_LABELS[dep]}
              </button>
            ))}
          </div>
        </div>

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
            <EmptyState title="Аномалии по выбранному фильтру не найдены" />
          )}
        </div>
      </Card>
    </div>
  );
}
