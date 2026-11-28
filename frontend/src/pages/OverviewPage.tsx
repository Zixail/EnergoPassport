import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Bar, BarChart, CartesianGrid, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { TargetDepartment } from '../api/types';
import { CompletenessPanel } from '../components/analytics/CompletenessPanel';
import { RatingsPanel } from '../components/analytics/RatingsPanel';
import { RegionsPanel } from '../components/analytics/RegionsPanel';
import { PageHeader } from '../components/layout/PageHeader';
import { CardTitle, StatCard } from '../components/ui/Card';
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
    <div className="space-y-8">
      <PageHeader onRefresh={refresh} refreshing={overview.isFetching || regions.isFetching} />

      {overview.isError && (
        <ErrorState message={errorMessage(overview.error)} onRetry={() => void overview.refetch()} />
      )}

      <div className="inline-flex flex-wrap gap-1 rounded-2xl bg-post-surface p-1.5" role="group" aria-label="Контур ресурсов">
        {CONTOUR_TABS.map((tab) => (
          <button
            key={tab.key}
            type="button"
            aria-pressed={contour === tab.key}
            onClick={() => setContour(tab.key)}
            className={`rounded-xl px-4 py-2 text-left transition ${
              contour === tab.key
                ? 'bg-white text-post-navy shadow-sm'
                : 'text-post-metal hover:text-post-black'
            }`}
          >
            <span className="block text-sm font-bold">{tab.label}</span>
            <span className="block text-[11px] text-post-metal">{tab.hint}</span>
          </button>
        ))}
      </div>

      {/* Открытая полоса ключевых показателей без рамок-карточек — как блок цифр на pochta.ru/business */}
      <section className="border-y border-post-border py-5">
        {overview.isLoading ? (
          <div className="grid grid-cols-2 gap-6 xl:grid-cols-4">
            {Array.from({ length: 4 }, (_, i) => (
              <Skeleton key={i} className="h-20" />
            ))}
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4 xl:gap-0 xl:divide-x xl:divide-post-border">
            <div className="xl:pr-6">
              <StatCard
                tone="blue"
                label={`Индекс сети: ${CONTOUR_TITLES[contour].toLowerCase()}`}
                value={
                  score === undefined ? (
                    '—'
                  ) : (
                    <span className="inline-flex items-center gap-2">
                      <LightDot score={score} className="h-4 w-4" />
                      {formatNumber(score, 0)}
                      <span className="text-sm font-medium text-post-metal">из 100</span>
                    </span>
                  )
                }
                hint={`Отделений: ${data?.offices_count ?? '—'} · общий индекс ${formatNumber(data?.efficiency_score, 0)}`}
              />
            </div>
            <div className="xl:px-6">
              <StatCard
                label="Затраты контура в месяц"
                value={formatRub(contourCost)}
                hint={`Все ресурсы: ${formatRub(data?.total_cost_month_rub)}`}
              />
            </div>
            <div className="xl:px-6">
              <StatCard
                tone="green"
                label="Потенциал экономии контура в год"
                value={formatRub(saving)}
                hint={`Все контуры (${data?.offices_count ?? '—'} ОПС): ${formatRub(data?.potential_saving_year_rub)}`}
              />
            </div>
            <div className="xl:pl-6">
              <StatCard
                tone="red"
                label="Активные аномалии контура"
                value={anomalies.isLoading ? '—' : contourAnomalies.length}
                hint={`Всего по сети: ${data?.active_anomalies_count ?? '—'} · просрочено работ: ${data?.overdue_tasks_count ?? '—'}`}
              />
            </div>
          </div>
        )}
      </section>

      <section>
        <CardTitle hint="Регионы расположены с севера на юг. Нажмите на индекс отделения, чтобы открыть его паспорт">
          Состояние сети по макрорегионам и УФПС
        </CardTitle>
        {offices.isLoading ? (
          <Skeleton className="h-[340px]" />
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
      </section>

      <section className="grid grid-cols-1 items-start gap-8 border-t border-post-border pt-7 xl:grid-cols-3 xl:gap-0 xl:divide-x xl:divide-post-border">
        <div className="xl:col-span-2 xl:pr-8">
          <CardTitle hint="Погода и площадь учтены: филиалы из разных климатических зон сравниваются честно">
            Рейтинг: РФ → макрорегион → УФПС → отделение
          </CardTitle>
          {data && offices.data ? (
            <RatingsPanel overview={data} offices={offices.data} contour={contour} onSelectOffice={openOffice} />
          ) : (
            <Skeleton className="h-48" />
          )}
        </div>
        <div className="xl:pl-8">
          <CardTitle hint="Контроль дозаполнения карточек после импорта из 1С">Полнота паспортов</CardTitle>
          {data ? <CompletenessPanel overview={data} /> : <Skeleton className="h-48" />}
        </div>
      </section>

      <section className="grid grid-cols-1 items-start gap-8 border-t border-post-border pt-7 lg:grid-cols-2 lg:gap-0 lg:divide-x lg:divide-post-border">
        <div className="lg:pr-8">
          <CardTitle
            hint={`Контур «${CONTOUR_TITLES[contour]}», потенциал экономии в год`}
            actions={
              <Link to="/anomalies" className="text-xs font-semibold text-post-navy hover:underline">
                Все аномалии →
              </Link>
            }
          >
            Наибольший потенциал экономии
          </CardTitle>
          <ul className="divide-y divide-post-border">
            {contourAnomalies.slice(0, 5).map((a) => (
              <li key={a.id} className="flex items-center justify-between gap-3 py-2.5 text-xs">
                <Link to={`/offices/${a.office_id}`} className="min-w-0 hover:underline">
                  <span className="font-semibold text-post-black">ОПС {a.postal_code}</span>
                  <span className="ml-2 text-post-metal">{labelOf(ANOMALY_CODE_LABELS, a.anomaly_code)}</span>
                </Link>
                <span className="shrink-0 font-bold tabular-nums text-emerald-700">
                  {formatRub(a.potential_saving_rub_year)}/год
                </span>
              </li>
            ))}
          </ul>
          {!anomalies.isLoading && contourAnomalies.length === 0 && (
            <EmptyState title="Открытых аномалий этого контура нет" />
          )}

          <div className="mt-5 border-t border-post-border pt-4">
            <div className="mb-2 text-xs font-medium text-post-metal">Распределение активных инцидентов по службам</div>
            <div className="flex flex-wrap gap-x-6 gap-y-1.5 text-xs">
              {DEPARTMENTS.map((dept) => (
                <span key={dept} className="text-post-metal">
                  {DEPARTMENT_LABELS[dept]}:{' '}
                  <b className="tabular-nums text-post-black">{data?.alerts_by_department?.[dept] ?? 0}</b>
                </span>
              ))}
            </div>
          </div>
        </div>

        <div className="lg:pl-8">
          <CardTitle>Затраты контура по ресурсам за месяц</CardTitle>
          <div className="mt-4 h-64">
            {costRows.length ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={costRows} margin={{ top: 22, right: 12, left: 0, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#EBECF5" vertical={false} />
                  <XAxis dataKey="label" interval={0} tick={{ fontSize: 12 }} />
                  <YAxis
                    tick={{ fontSize: 11 }}
                    tickFormatter={(v: number) => `${formatNumber(v)}\u00A0₽`}
                    width={84}
                  />
                  <Tooltip formatter={(val: number) => [formatRub(val), 'Затраты']} />
                  <Bar dataKey="cost_rub" radius={[6, 6, 0, 0]} maxBarSize={88} minPointSize={4}>
                    {costRows.map((row) => (
                      <Cell key={row.resource_code} fill="#1937FF" />
                    ))}
                    <LabelList
                      dataKey="cost_rub"
                      position="top"
                      formatter={(val: number) => formatRub(val)}
                      style={{ fontSize: 11, fontWeight: 600, fill: '#252630' }}
                    />
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <div className="flex h-full items-center justify-center rounded-2xl bg-post-surface/60 text-sm text-post-metal">
                {overview.isLoading ? 'Загрузка данных…' : 'Нет данных о затратах'}
              </div>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
