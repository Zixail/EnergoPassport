import { useMemo, useState } from 'react';
import { useQueries } from '@tanstack/react-query';
import { X } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { getReadings } from '../api/client';
import type { PostOfficeSummary } from '../api/types';
import { PeriodsPanel } from '../components/analytics/PeriodsPanel';
import { PageHeader } from '../components/layout/PageHeader';
import { EfficiencyBadge } from '../components/ui/Badges';
import { Card, CardTitle } from '../components/ui/Card';
import { OptionSelect } from '../components/ui/Controls';
import { EmptyState, ErrorState, Skeleton } from '../components/ui/States';
import { queryKeys, useOffices } from '../hooks/queries';
import { errorMessage } from '../lib/errors';
import {
  formatDecimal,
  formatNumber,
  formatPeriod,
  formatPeriodDative,
  formatPeriodShort,
  formatRub,
} from '../lib/format';
import { RESOURCE_LABELS, labelOf } from '../lib/labels';

const MAX_OFFICES = 4;
const SERIES_COLORS = ['#1937FF', '#10b981', '#f59e0b', '#be123c'];
const RESOURCES = ['heat', 'electricity', 'cold_water', 'hot_water', 'gas'];

/** `ОПС № 101001 Москва (Чистые пруды)` → `101001 Чистые пруды` */
function shortName(office: PostOfficeSummary): string {
  const rest = office.name.replace(/^(ОПС|МСП)\s*№\s*\d+\s*/, '').trim();
  const inBrackets = rest.match(/\((.+)\)/)?.[1];
  return `${office.postal_code} ${inBrackets ?? rest}`.trim();
}

/**
 * По умолчанию сравниваем контрастные климаты: самое слабое по теплу отделение
 * самого северного региона и отделения самого южного.
 */
function contrastingOffices(offices: PostOfficeSummary[]): number[] {
  // Отделения без тепловых показаний для сравнения по теплу не подходят
  const located = offices.filter((o) => typeof o.lat === 'number' && o.specific_gcal_per_sqm_hdd > 0);
  if (located.length < 2) {
    return offices.slice(0, 3).map((o) => o.id);
  }
  const byLatitude = [...located].sort((a, b) => (b.lat as number) - (a.lat as number));
  const weakest = (regionId: number) =>
    located
      .filter((o) => o.region_id === regionId)
      .sort((a, b) => (a.heat_efficiency_score ?? 100) - (b.heat_efficiency_score ?? 100))[0];
  const north = weakest(byLatitude[0].region_id);
  const south = weakest(byLatitude[byLatitude.length - 1].region_id);
  return [...new Set([north.id, south.id])];
}

/** Тот же месяц на год раньше: `2026-11` → `2025-11`. */
function yearAgo(period: string): string {
  const [year, month] = period.split('-');
  return `${Number(year) - 1}-${month}`;
}

function MetricBars({
  title,
  data,
  suffix,
  digits = 2,
}: {
  title: string;
  data: Array<{ name: string; value: number; color: string }>;
  suffix: string;
  digits?: number;
}) {
  return (
    <div>
      <div className="mb-1 text-xs font-semibold text-slate-700">{title}</div>
      <div className="h-44">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} layout="vertical" margin={{ top: 0, right: 56, left: 0, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" horizontal={false} />
            <XAxis
              type="number"
              domain={[0, 'auto']}
              tick={{ fontSize: 11 }}
              tickFormatter={(val: number) => formatDecimal(val, digits)}
            />
            <YAxis type="category" dataKey="name" tick={{ fontSize: 11 }} width={56} />
            <Tooltip formatter={(val: number) => [`${formatNumber(val, digits)} ${suffix}`, title]} />
            <Bar dataKey="value" radius={[0, 6, 6, 0]} barSize={18}>
              {data.map((entry) => (
                <Cell key={entry.name} fill={entry.color} />
              ))}
              <LabelList
                dataKey="value"
                position="right"
                formatter={(val: number) => formatNumber(val, digits)}
                style={{ fontSize: 11, fontWeight: 600, fill: '#334155' }}
              />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function ComparePage() {
  const officesQuery = useOffices();
  const offices = useMemo(() => officesQuery.data ?? [], [officesQuery.data]);
  const [compareTab, setCompareTab] = useState<'offices' | 'periods'>('offices');
  const [picked, setPicked] = useState<number[] | null>(null);
  const [resource, setResource] = useState('heat');

  // Пока пользователь ничего не выбрал, показываем контрастную пару север — юг
  const selectedIds = picked ?? contrastingOffices(offices);
  const selected = selectedIds
    .map((id) => offices.find((o) => o.id === id))
    .filter((o): o is PostOfficeSummary => o !== undefined);
  const colorOf = (id: number) => SERIES_COLORS[selectedIds.indexOf(id) % SERIES_COLORS.length];

  const readingQueries = useQueries({
    queries: selectedIds.map((id) => ({
      queryKey: [...queryKeys.readings, { office_id: id, resource_code: resource }],
      queryFn: () => getReadings({ office_id: id, resource_code: resource }),
    })),
  });
  const readingsLoading = readingQueries.some((q) => q.isLoading);

  const addOffice = (text: string) => {
    const id = Number(text);
    if (id && !selectedIds.includes(id) && selectedIds.length < MAX_OFFICES) {
      setPicked([...selectedIds, id]);
    }
  };
  const removeOffice = (id: number) => setPicked(selectedIds.filter((x) => x !== id));

  /* ---------- Динамика: для тепла — Мкал/(м²·ГСОП), для прочих ресурсов — расход на м² ---------- */
  const isHeat = resource === 'heat';
  const { rows, unit, specificUnitLabel, periods, deltas } = useMemo(() => {
    const rawByOffice = new Map<number, Map<string, number>>();
    const specificByOffice = new Map<number, Map<string, number>>();
    let unitText = '';
    const periodSet = new Set<string>();
    selected.forEach((office, index) => {
      const rawMap = new Map<string, number>();
      const specMap = new Map<string, number>();
      const area = Math.max(1, office.area_sqm);
      for (const r of readingQueries[index]?.data ?? []) {
        rawMap.set(r.period, r.consumption);
        if (resource === 'heat') {
          if (r.consumption <= 0) {
            specMap.set(r.period, 0);
          } else {
            const hdd = Math.max(1, (20 - (r.outdoor_temp_c ?? 2)) * 30);
            specMap.set(r.period, Number(((r.consumption * 1000) / (area * hdd)).toFixed(4)));
          }
        } else {
          specMap.set(r.period, Number((r.consumption / area).toFixed(4)));
        }
        periodSet.add(r.period);
        unitText = r.unit ?? unitText;
      }
      rawByOffice.set(office.id, rawMap);
      specificByOffice.set(office.id, specMap);
    });
    const sorted = [...periodSet].sort();
    const chartRows = sorted.map((period) => {
      const row: Record<string, string | number | null> = { label: formatPeriodShort(period) };
      for (const office of selected) {
        const value = specificByOffice.get(office.id)?.get(period);
        row[`o${office.id}`] = value === undefined ? null : value;
      }
      return row;
    });
    const last = sorted[sorted.length - 1];
    const prevPeriod = sorted[sorted.length - 2];
    const deltaRows = selected.map((office) => {
      const rawMap = rawByOffice.get(office.id);
      const specMap = specificByOffice.get(office.id);
      const current = last ? rawMap?.get(last) : undefined;
      const perSqm = last ? specMap?.get(last) : undefined;
      const prevSpec = prevPeriod ? specMap?.get(prevPeriod) : undefined;
      const lastYearSpec = last ? specMap?.get(yearAgo(last)) : undefined;
      const pct = (a?: number, b?: number) =>
        a !== undefined && b !== undefined && b > 0 ? ((a - b) / b) * 100 : undefined;
      return {
        office,
        current,
        perSqm,
        monthDelta: pct(perSqm, prevSpec),
        yearDelta: pct(perSqm, lastYearSpec),
      };
    });
    const specLabel = resource === 'heat' ? 'Мкал/(м²·ГСОП)' : unitText ? `${unitText}/м²` : 'на м²';
    return {
      rows: chartRows,
      unit: unitText,
      specificUnitLabel: specLabel,
      periods: { last, prevPeriod },
      deltas: deltaRows,
    };
  }, [selected, readingQueries, resource]);

  const bars = (pick: (o: PostOfficeSummary) => number) =>
    selected.map((o) => ({ name: o.postal_code, value: pick(o), color: colorOf(o.id) }));

  const availableOptions = offices
    .filter((o) => !selectedIds.includes(o.id))
    .map((o) => ({ value: String(o.id), label: `${o.postal_code} — ${o.name}` }));

  return (
    <div className="space-y-5">
      <PageHeader
        onRefresh={() => void officesQuery.refetch()}
        refreshing={officesQuery.isFetching}
      />

      {officesQuery.isError && (
        <ErrorState message={errorMessage(officesQuery.error)} onRetry={() => void officesQuery.refetch()} />
      )}

      <div className="inline-flex flex-wrap gap-1 rounded-2xl bg-post-surface p-1.5">
        <button
          type="button"
          onClick={() => setCompareTab('offices')}
          aria-pressed={compareTab === 'offices'}
          className={`rounded-xl px-4 py-2 text-xs font-bold transition ${
            compareTab === 'offices'
              ? 'bg-white text-post-navy shadow-sm'
              : 'text-post-metal hover:text-post-black'
          }`}
        >
          Сравнение отделений ({selected.length})
        </button>
        <button
          type="button"
          onClick={() => setCompareTab('periods')}
          aria-pressed={compareTab === 'periods'}
          className={`rounded-xl px-4 py-2 text-xs font-bold transition ${
            compareTab === 'periods'
              ? 'bg-white text-post-navy shadow-sm'
              : 'text-post-metal hover:text-post-black'
          }`}
        >
          Динамика сети по периодам
        </button>
      </div>

      {compareTab === 'periods' ? (
        <PeriodsPanel />
      ) : (
        <>
      <Card>
        <CardTitle hint={`До ${MAX_OFFICES} отделений: сравнение по удельным показателям и динамике`}>
          Что сравниваем
        </CardTitle>
        <div className="flex flex-wrap items-center gap-2">
          {selected.map((office) => (
            <span
              key={office.id}
              className="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold"
              style={{ borderColor: colorOf(office.id), color: colorOf(office.id) }}
            >
              <span className="h-2 w-2 rounded-full" style={{ backgroundColor: colorOf(office.id) }} />
              {shortName(office)}
              <button
                type="button"
                aria-label={`Убрать ${office.postal_code}`}
                onClick={() => removeOffice(office.id)}
                className="rounded-full p-0.5 hover:bg-slate-100"
              >
                <X className="h-3 w-3" />
              </button>
            </span>
          ))}
          {selected.length < MAX_OFFICES && (
            <div className="w-full sm:w-72">
              <OptionSelect
                aria-label="Добавить отделение"
                placeholder="+ Добавить отделение"
                value=""
                options={availableOptions}
                onChange={(e) => addOffice(e.target.value)}
                className="!py-1.5 text-xs"
              />
            </div>
          )}
        </div>
      </Card>

      {officesQuery.isLoading && <Skeleton className="h-64" />}

      {selected.length === 0 && !officesQuery.isLoading && (
        <Card>
          <EmptyState title="Выберите хотя бы одно отделение" />
        </Card>
      )}

      {selected.length > 0 && (
        <>
          <section className="border-t border-post-border pt-6">
            <CardTitle hint="Сравнение удельных показателей за последний месяц с данными">
              Сопоставление удельных показателей
            </CardTitle>
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
              <MetricBars
                title="Индекс по теплу, 0–100 (больше — лучше)"
                suffix="из 100"
                digits={0}
                data={bars((o) => o.heat_efficiency_score ?? 0)}
              />
              <MetricBars
                title="Тепло, Мкал на м²·ГСОП (10⁻³ Гкал)"
                suffix="Мкал/(м²·ГСОП)"
                digits={3}
                data={bars((o) => o.specific_gcal_per_sqm_hdd)}
              />
              <MetricBars
                title="Электроэнергия, кВт·ч на м²"
                suffix="кВт·ч/м²"
                digits={1}
                data={bars((o) => o.specific_kwh_per_sqm)}
              />
              <MetricBars
                title="Затраты на одного посетителя, ₽"
                suffix="₽"
                digits={1}
                data={bars((o) => o.cost_per_visitor_rub)}
              />
            </div>

            <div className="mt-5 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 uppercase text-slate-500">
                  <tr>
                    <th className="py-2 pr-3">ОПС</th>
                    <th className="py-2 pr-3">Класс</th>
                    <th className="py-2 pr-3">Площадь</th>
                    <th className="py-2 pr-3">Посетителей</th>
                    <th className="py-2 pr-3">Затраты/мес</th>
                    <th className="py-2">Аномалий</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {selected.map((o) => (
                    <tr key={o.id}>
                      <td className="py-2 pr-3 font-semibold" style={{ color: colorOf(o.id) }}>
                        {shortName(o)}
                      </td>
                      <td className="py-2 pr-3">
                        <EfficiencyBadge value={o.efficiency_class} prefix="" />
                      </td>
                      <td className="py-2 pr-3 tabular-nums">{formatDecimal(o.area_sqm, 1)} м²</td>
                      <td className="py-2 pr-3 tabular-nums">{formatNumber(o.monthly_visitors)}</td>
                      <td className="py-2 pr-3 font-semibold tabular-nums">{formatRub(o.total_cost_month_rub)}</td>
                      <td className="py-2 tabular-nums">{o.active_anomalies_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="border-t border-post-border pt-6">
            <CardTitle
              hint={
                isHeat
                  ? 'Для тепла график и динамика нормированы на площадь и ГСОП месяца — корректное сравнение разных климатов'
                  : `На графике показан удельный расход (${specificUnitLabel}), в таблице — удельный и суммарный за месяц`
              }
              actions={
                <div className="w-44">
                  <OptionSelect
                    aria-label="Ресурс"
                    value={resource}
                    options={RESOURCES.map((code) => ({
                      value: code,
                      label: labelOf(RESOURCE_LABELS, code),
                    }))}
                    onChange={(e) => setResource(e.target.value)}
                    className="!py-1.5 text-xs"
                  />
                </div>
              }
            >
              Динамика и сравнение с прошлыми периодами
            </CardTitle>

            {readingsLoading ? (
              <Skeleton className="h-64" />
            ) : rows.length === 0 ? (
              <EmptyState title="По выбранному ресурсу показаний нет" />
            ) : (
              <div className="h-72">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={rows} margin={{ top: 8, right: 20, left: 0, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis
                      dataKey="label"
                      tick={{ fontSize: 11 }}
                      padding={{ left: 8, right: 12 }}
                      minTickGap={14}
                    />
                    <YAxis
                      domain={[0, 'auto']}
                      tick={{ fontSize: 11 }}
                      tickFormatter={(val: number) => formatDecimal(val, 3)}
                      width={56}
                    />
                    <Tooltip
                      formatter={(val: number, name: string) => [`${formatNumber(val, 3)} ${specificUnitLabel}`, name]}
                    />
                    <Legend wrapperStyle={{ fontSize: 11 }} />
                    {selected.map((o) => (
                      <Line
                        key={o.id}
                        type="linear"
                        dataKey={`o${o.id}`}
                        name={shortName(o)}
                        stroke={colorOf(o.id)}
                        strokeWidth={2.5}
                        dot={{ r: 3 }}
                        connectNulls
                      />
                    ))}
                  </LineChart>
                </ResponsiveContainer>
              </div>
            )}

            {!readingsLoading && periods.last && (
              <div className="mt-4 overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 uppercase text-slate-500">
                    <tr>
                      <th className="py-2 pr-3">ОПС</th>
                      <th className="py-2 pr-3">Удельно ({specificUnitLabel})</th>
                      <th className="py-2 pr-3">Всего ({formatPeriod(periods.last)})</th>
                      <th className="py-2 pr-3">
                        К {periods.prevPeriod ? formatPeriodDative(periods.prevPeriod) : 'прошлому месяцу'}
                      </th>
                      {deltas.some((d) => d.yearDelta !== undefined) && (
                        <th className="py-2">К {formatPeriodDative(yearAgo(periods.last))}</th>
                      )}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {deltas.map(({ office, current, perSqm, monthDelta, yearDelta }) => (
                      <tr key={office.id}>
                        <td className="py-2 pr-3 font-semibold" style={{ color: colorOf(office.id) }}>
                          {shortName(office)}
                        </td>
                        <td className="py-2 pr-3 font-semibold tabular-nums">
                          {perSqm === undefined ? '—' : `${formatNumber(perSqm, 3)} ${specificUnitLabel}`}
                        </td>
                        <td className="py-2 pr-3 tabular-nums text-slate-600">
                          {current === undefined ? '—' : `${formatNumber(current, 1)} ${unit}`}
                        </td>
                        <td className="py-2 pr-3">
                          <DeltaCell value={monthDelta} />
                        </td>
                        {deltas.some((d) => d.yearDelta !== undefined) && (
                          <td className="py-2">
                            <DeltaCell value={yearDelta} />
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
                {deltas.every((d) => d.yearDelta === undefined) && (
                  <p className="mt-2 text-[11px] text-post-metal">
                    Сравнение к {formatPeriodDative(yearAgo(periods.last))} появится после загрузки архива показаний глубиной от 12 месяцев.
                  </p>
                )}
              </div>
            )}
          </section>
        </>
      )}
        </>
      )}
    </div>
  );
}

function DeltaCell({ value, emptyHint = '—' }: { value?: number; emptyHint?: string }) {
  if (value === undefined) {
    return <span className="text-slate-400">{emptyHint}</span>;
  }
  const tone = value > 10 ? 'text-rose-700' : value < -10 ? 'text-emerald-700' : 'text-slate-600';
  return (
    <span className={`font-semibold ${tone}`}>
      {value > 0 ? '+' : ''}
      {formatNumber(value, 1)}%
    </span>
  );
}
