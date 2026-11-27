import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { TargetDepartment } from '../api/types';
import { CompletenessPanel } from '../components/analytics/CompletenessPanel';
import { RatingsPanel } from '../components/analytics/RatingsPanel';
import { RegionsPanel } from '../components/analytics/RegionsPanel';
import { PageHeader } from '../components/layout/PageHeader';
import { Card, CardTitle, StatCard } from '../components/ui/Card';
import { LightDot } from '../components/ui/Score';
import { EmptyState, ErrorState, Skeleton } from '../components/ui/States';
import { useAnomalies, useOffices, useOverview, useRegions } from '../hooks/queries';
import { isAntifraud } from '../lib/antifraud';
import { contourScore, CONTOUR_RESOURCES, CONTOUR_TITLES, type Contour } from '../lib/contour';
import { errorMessage } from '../lib/errors';
import { formatNumber, formatRub } from '../lib/format';
import { ANOMALY_CODE_LABELS, DEPARTMENT_LABELS, RESOURCE_LABELS, labelOf } from '../lib/labels';

const DEPARTMENTS: TargetDepartment[] = ['maintenance', 'security', 'it', 'hr'];

const CONTOUR_TABS: Array<{ key: Contour; label: string; hint: string }> = [
  { key: 'heat', label: 'Теплоснабжение', hint: 'главный контур' },
  { key: 'other', label: 'Электроэнергия и вода', hint: 'дополнительные контуры' },
];

export function OverviewPage() {
  const overview = useOverview();
  const regions = useRegions();
  const offices = useOffices();
  const anomalies = useAnomalies();
  const navigate = useNavigate();
  const [contour, setContour] = useState<Contour>('heat');
  const data = overview.data;
  const resources = CONTOUR_RESOURCES[contour];
  const openOffice = (id: number) => navigate(`/offices/${id}`);

  // Нарушения порядка работы (антифрод) — не потери ресурсов, в эффект не включаем
  const contourAnomalies = (anomalies.data ?? [])
    .filter(
      (a) =>
        (a.status === 'open' || a.status === 'in_progress') &&
        !isAntifraud(a.anomaly_code) &&
        resources.includes(a.resource_code),
    )
    .sort((a, b) => b.potential_saving_rub_year - a.potential_saving_rub_year);
  const flagged = new Set(contourAnomalies.map((a) => a.office_id));
  const saving = contourAnomalies.reduce((sum, a) => sum + a.potential_saving_rub_year, 0);
  const costRows = (data?.cost_by_resource ?? [])
    .filter((row) => resources.includes(row.resource_code ?? ''))
    .map((row) => ({ ...row, label: labelOf(RESOURCE_LABELS, row.resource_code) }));
  const contourCost = costRows.reduce((sum, row) => sum + (row.cost_rub ?? 0), 0);
  const score = data ? contourScore(contour, data) : undefined;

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

      <div className="flex flex-wrap gap-2" role="group" aria-label="Контур ресурсов">
        {CONTOUR_TABS.map((tab) => (
          <button
            key={tab.key}
            type="button"
            aria-pressed={contour === tab.key}
            onClick={() => setContour(tab.key)}
            className={`rounded-xl border px-4 py-2 text-left transition ${
              contour === tab.key
                ? 'border-post-blue bg-post-blue text-white shadow-sm'
                : 'border-slate-200 bg-white text-slate-700 hover:border-post-blue'
            }`}
          >
            <span className="block text-sm font-semibold">{tab.label}</span>
            <span className={`block text-[11px] ${contour === tab.key ? 'text-blue-100' : 'text-slate-500'}`}>
              {tab.hint}
            </span>
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {overview.isLoading ? (
          Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-28" />)
        ) : (
          <>
            <StatCard
              tone="blue"
              label={`Индекс сети: ${CONTOUR_TITLES[contour].toLowerCase()}`}
              value={
                score === undefined ? '—' : (
                  <span className="inline-flex items-center gap-2">
                    <LightDot score={score} className="h-4 w-4" />
                    {formatNumber(score, 0)}
                    <span className="text-sm font-medium text-slate-500">из 100</span>
                  </span>
                )
              }
              hint={`Отделений: ${data?.offices_count ?? '—'} · общий индекс ${formatNumber(data?.efficiency_score, 0)}`}
            />
            <StatCard
              label="Затраты контура в месяц"
              value={formatRub(contourCost)}
              hint={`Все ресурсы: ${formatRub(data?.total_cost_month_rub)}`}
            />
            <StatCard
              tone="green"
              label="Потенциал экономии контура в год"
              value={formatRub(saving)}
              hint={`Вся сеть: ${formatRub(data?.potential_saving_year_rub)} · на 30 000 ОПС: ${formatRub(data?.scaled_30k_saving_year_rub)}`}
            />
            <StatCard
              tone="red"
              label="Активные аномалии контура"
              value={anomalies.isLoading ? '—' : contourAnomalies.length}
              hint={`Всего по сети: ${data?.active_anomalies_count ?? '—'} · просрочено работ: ${data?.overdue_tasks_count ?? '—'}`}
            />
          </>
        )}
      </div>

      <Card>
        <CardTitle hint="Регионы идут с севера на юг. Нажмите на отделение, чтобы открыть его паспорт">
          «Светофор» сети
        </CardTitle>
        {offices.isLoading ? (
          <Skeleton className="h-[380px]" />
        ) : offices.isError ? (
          <ErrorState message={errorMessage(offices.error)} onRetry={() => void offices.refetch()} />
        ) : offices.data?.length ? (
          <RegionsPanel
            offices={offices.data}
            regions={regions.data ?? []}
            contour={contour}
            flagged={flagged}
            onSelect={openOffice}
          />
        ) : (
          <EmptyState title="Отделений пока нет" description="Запустите заполнение базы на бэкенде." />
        )}
      </Card>

      <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardTitle hint="Погода и площадь уже учтены: регионы можно сравнивать между собой">
            Рейтинг: РФ → макрорегион → УФПС → отделение
          </CardTitle>
          {data && offices.data ? (
            <RatingsPanel overview={data} offices={offices.data} contour={contour} onSelectOffice={openOffice} />
          ) : (
            <Skeleton className="h-48" />
          )}
        </Card>
        <Card>
          <CardTitle>Полнота паспортов</CardTitle>
          {data ? <CompletenessPanel overview={data} /> : <Skeleton className="h-48" />}
        </Card>
      </div>

      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-2">
        <Card>
          <CardTitle
            hint={`Контур «${CONTOUR_TITLES[contour]}», эффект в год`}
            actions={
              <Link to="/anomalies" className="text-xs font-semibold text-post-blue hover:underline">
                Все аномалии
              </Link>
            }
          >
            Где теряем больше всего
          </CardTitle>
          <ul className="divide-y divide-slate-100">
            {contourAnomalies.slice(0, 5).map((a) => (
              <li key={a.id} className="flex items-center justify-between gap-3 py-2 text-xs">
                <Link to={`/offices/${a.office_id}`} className="min-w-0 hover:underline">
                  <span className="font-semibold text-post-navy">ОПС {a.postal_code}</span>
                  <span className="ml-1.5 text-slate-500">{labelOf(ANOMALY_CODE_LABELS, a.anomaly_code)}</span>
                </Link>
                <span className="shrink-0 font-bold text-emerald-700">
                  {formatRub(a.potential_saving_rub_year)}/год
                </span>
              </li>
            ))}
          </ul>
          {!anomalies.isLoading && contourAnomalies.length === 0 && (
            <EmptyState title="Открытых аномалий этого контура нет" />
          )}
          <div className="mt-4 border-t border-slate-100 pt-3">
            <div className="mb-2 text-xs font-semibold text-slate-600">Инциденты сети по службам</div>
            <div className="grid grid-cols-2 gap-2">
              {DEPARTMENTS.map((dept) => (
                <div key={dept} className="flex items-center justify-between gap-2 rounded-lg bg-post-surface px-3 py-1.5 text-xs">
                  <span className="text-slate-700">{DEPARTMENT_LABELS[dept]}</span>
                  <b className="text-post-blue">{data?.alerts_by_department?.[dept] ?? 0}</b>
                </div>
              ))}
            </div>
          </div>
        </Card>

        <Card>
          <CardTitle>Затраты контура по ресурсам, ₽ в месяц</CardTitle>
          <div className="mt-4 h-64">
            {costRows.length ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={costRows}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                  <XAxis dataKey="label" interval={0} tick={{ fontSize: 12 }} />
                  <YAxis tick={{ fontSize: 12 }} tickFormatter={(v: number) => formatNumber(v)} width={72} />
                  <Tooltip formatter={(val: number) => [formatRub(val), 'Затраты']} />
                  <Bar dataKey="cost_rub" radius={[6, 6, 0, 0]} maxBarSize={96}>
                    {costRows.map((row) => (
                      <Cell key={row.resource_code} fill="#1928DC" />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <div className="flex h-full items-center justify-center rounded-xl bg-slate-50 text-sm text-slate-400">
                {overview.isLoading ? 'Загрузка данных…' : 'Нет данных о затратах'}
              </div>
            )}
          </div>
        </Card>
      </div>
    </div>
  );
}
