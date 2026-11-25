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
import { Link, useNavigate } from 'react-router-dom';
import { Cell } from 'recharts';
import { RegionsPanel } from '../components/analytics/RegionsPanel';
import { useAnomalies, useOffices, useOverview, useRegions } from '../hooks/queries';
import { isAntifraud } from '../lib/antifraud';
import { errorMessage } from '../lib/errors';
import { formatRub } from '../lib/format';
import {
  ANOMALY_CODE_LABELS,
  CLASS_COLORS,
  CLIMATE_ZONE_LABELS,
  DEPARTMENT_LABELS,
  EFFICIENCY_CLASSES,
  labelOf,
} from '../lib/labels';

const DEPARTMENTS: TargetDepartment[] = ['maintenance', 'security', 'it', 'hr'];

export function OverviewPage() {
  const overview = useOverview();
  const regions = useRegions();
  const offices = useOffices();
  const anomalies = useAnomalies();
  const navigate = useNavigate();
  const data = overview.data;

  const classCounts = EFFICIENCY_CLASSES.map((cls) => ({
    cls,
    count: (offices.data ?? []).filter((o) => o.efficiency_class === cls).length,
  }));
  // Нарушения порядка работы (антифрод) — не потери ресурсов, в топ экономии не включаем
  const topAnomalies = (anomalies.data ?? [])
    .filter((a) => (a.status === 'open' || a.status === 'in_progress') && !isAntifraud(a.anomaly_code))
    .slice(0, 5);

  const refresh = () => {
    void overview.refetch();
    void regions.refetch();
    void offices.refetch();
    void anomalies.refetch();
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

      <Card>
        <CardTitle hint="Регионы идут с севера на юг. Нажмите на отделение, чтобы открыть его паспорт">
          Сеть по регионам
        </CardTitle>
        {offices.isLoading ? (
          <Skeleton className="h-[380px]" />
        ) : offices.isError ? (
          <ErrorState message={errorMessage(offices.error)} onRetry={() => void offices.refetch()} />
        ) : offices.data?.length ? (
          <RegionsPanel
            offices={offices.data}
            regions={regions.data ?? []}
            onSelect={(id) => navigate(`/offices/${id}`)}
          />
        ) : (
          <EmptyState title="Отделений пока нет" description="Запустите заполнение базы на бэкенде." />
        )}
      </Card>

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

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardTitle hint="Сколько отделений в каждом классе A–E">Классы энергоэффективности сети</CardTitle>
          <div className="mt-2 h-52">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={classCounts} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                <XAxis dataKey="cls" tick={{ fontSize: 13, fontWeight: 600 }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                <Tooltip formatter={(val: number) => [`${val} ОПС`, 'Отделений']} />
                <Bar dataKey="count" radius={[6, 6, 0, 0]}>
                  {classCounts.map((entry) => (
                    <Cell key={entry.cls} fill={CLASS_COLORS[entry.cls]} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card>
          <CardTitle
            hint="Открытые аномалии с наибольшим эффектом в год"
            actions={
              <Link to="/anomalies" className="text-xs font-semibold text-post-blue hover:underline">
                Все аномалии
              </Link>
            }
          >
            Где теряем больше всего
          </CardTitle>
          <ul className="divide-y divide-slate-100">
            {topAnomalies.map((a) => (
              <li key={a.id} className="flex items-center justify-between gap-3 py-2 text-xs">
                <Link to={`/offices/${a.office_id}`} className="min-w-0 hover:underline">
                  <span className="font-semibold text-post-navy">ОПС {a.postal_code}</span>
                  <span className="ml-1.5 text-slate-500">
                    {labelOf(ANOMALY_CODE_LABELS, a.anomaly_code)}
                  </span>
                </Link>
                <span className="shrink-0 font-bold text-emerald-700">
                  {formatRub(a.potential_saving_rub_year)}/год
                </span>
              </li>
            ))}
          </ul>
          {!anomalies.isLoading && topAnomalies.length === 0 && (
            <EmptyState title="Открытых аномалий нет" />
          )}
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
