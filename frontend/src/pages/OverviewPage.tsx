import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { TargetDepartment } from '../api/types';
import { PageHeader } from '../components/layout/PageHeader';
import { Card, CardTitle, StatCard } from '../components/ui/Card';
import { EmptyState, ErrorState, Skeleton } from '../components/ui/States';
import { useOverview, useRegions } from '../hooks/queries';
import { errorMessage } from '../lib/errors';
import { formatRub } from '../lib/format';
import { CLIMATE_ZONE_LABELS, DEPARTMENT_LABELS, labelOf } from '../lib/labels';

const DEPARTMENTS: TargetDepartment[] = ['maintenance', 'security', 'it', 'hr'];

export function OverviewPage() {
  const overview = useOverview();
  const regions = useRegions();
  const data = overview.data;

  const refresh = () => {
    void overview.refetch();
    void regions.refetch();
  };

  return (
    <div className="space-y-6">
      <PageHeader onRefresh={refresh} refreshing={overview.isFetching || regions.isFetching} />

      {overview.isError && (
        <ErrorState message={errorMessage(overview.error)} onRetry={() => void overview.refetch()} />
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {overview.isLoading ? (
          Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-28" />)
        ) : (
          <>
            <StatCard
              label="Отделений в контуре"
              value={data?.offices_count ?? '—'}
              hint={`Затраты/мес: ${formatRub(data?.total_cost_month_rub)}`}
            />
            <StatCard
              tone="green"
              label="Потенциал экономии в год"
              value={formatRub(data?.potential_saving_year_rub)}
              hint={`Масштаб 30 000 ОПС: ${formatRub(data?.scaled_30k_saving_year_rub)}`}
            />
            <StatCard
              tone="red"
              label="Активные аномалии"
              value={data?.active_anomalies_count ?? '—'}
              hint="Требуют реакции АХД / СБ / ИТ / HR"
            />
            <StatCard
              tone="amber"
              label="Просроченные ТО и поверки"
              value={data?.overdue_tasks_count ?? '—'}
              hint="Контроль приборов учёта и подрядчиков"
            />
          </>
        )}
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardTitle>Структура затрат сети по видам ресурсов (₽/мес)</CardTitle>
          <div className="mt-4 h-64">
            {data?.cost_by_resource?.length ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={data.cost_by_resource}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="resource_name" tick={{ fontSize: 12 }} />
                  <YAxis tick={{ fontSize: 12 }} />
                  <Tooltip formatter={(val: number) => [formatRub(val), 'Затраты']} />
                  <Bar dataKey="cost_rub" fill="#0055A5" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <div className="flex h-full items-center justify-center rounded-xl bg-slate-50 text-sm text-slate-400">
                {overview.isLoading ? 'Загрузка данных…' : 'Нет данных о затратах'}
              </div>
            )}
          </div>
        </Card>

        <Card>
          <CardTitle>Срез инцидентов по 4 службам</CardTitle>
          <div className="mt-4 space-y-3">
            {DEPARTMENTS.map((dept) => (
              <div
                key={dept}
                className="flex items-center justify-between rounded-xl border border-slate-200/80 bg-post-surface px-3.5 py-2.5"
              >
                <span className="text-sm font-medium text-slate-700">{DEPARTMENT_LABELS[dept]}</span>
                <span className="rounded-full bg-post-light px-2.5 py-0.5 text-sm font-bold text-post-blue">
                  {data?.alerts_by_department?.[dept] ?? 0}
                </span>
              </div>
            ))}
          </div>
        </Card>
      </div>

      <Card>
        <CardTitle>Климатические регионы и отопительный сезон (ГСОП)</CardTitle>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
              <tr>
                <th className="py-2 pr-4">Код</th>
                <th className="py-2 pr-4">Филиал / Регион</th>
                <th className="py-2 pr-4">Климатическая зона</th>
                <th className="py-2 pr-4">Норма t° внутри</th>
                <th className="py-2">Отопительный сезон (сут.)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(regions.data ?? []).map((reg) => (
                <tr key={reg.id}>
                  <td className="py-2.5 pr-4 font-mono text-xs text-post-blue">{reg.code}</td>
                  <td className="py-2.5 pr-4 font-medium">{reg.name}</td>
                  <td className="py-2.5 pr-4 text-slate-600">
                    {labelOf(CLIMATE_ZONE_LABELS, reg.climate_zone)}
                  </td>
                  <td className="py-2.5 pr-4">{reg.base_indoor_temp_c ?? 20} °C</td>
                  <td className="py-2.5 font-semibold">{reg.heating_season_days} дн.</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!regions.isLoading && (regions.data ?? []).length === 0 && (
            <EmptyState title="Список регионов пока пуст" description="Запустите заполнение базы на бэкенде." />
          )}
        </div>
      </Card>
    </div>
  );
}
