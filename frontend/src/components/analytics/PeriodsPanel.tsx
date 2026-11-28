import { useMemo, useState } from 'react';
import type { CompareMode } from '../../api/types';
import { usePeriodComparison, useReadings, useRegions } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { formatNumber, formatPeriod, formatPeriodAccusative, formatRub } from '../../lib/format';
import { Card, CardTitle } from '../ui/Card';
import { OptionSelect } from '../ui/Controls';
import { ErrorState, Skeleton } from '../ui/States';

const MODES: Array<{ key: CompareMode; label: string }> = [
  { key: 'mom', label: 'Месяц к месяцу' },
  { key: 'yoy', label: 'Год к году' },
];

const FALLBACK_PERIODS = [
  '2025-12',
  '2026-01',
  '2026-02',
  '2026-03',
  '2026-04',
  '2026-05',
  '2026-06',
  '2026-07',
  '2026-08',
  '2026-09',
  '2026-10',
  '2026-11',
];

/** Ниже этой доли от базовых затрат считаем, что за месяц внесены не все показания. */
const PARTIAL_SHARE = 0.5;

/** Тепло — главный контур, поэтому в таблице оно идёт первым. */
const ORDER = ['heat', 'gas', 'electricity', 'cold_water', 'hot_water'];

function Delta({ value }: { value?: number | null }) {
  if (value === undefined || value === null) {
    return <span className="text-post-metal">—</span>;
  }
  const tone = value > 5 ? 'text-rose-700' : value < -5 ? 'text-emerald-700' : 'text-post-metal';
  return (
    <span className={`font-semibold tabular-nums ${tone}`}>
      {value > 0 ? '+' : ''}
      {formatNumber(value, 1)}%
    </span>
  );
}

/** Расход и затраты за два периода с поправкой тепла на погоду. */
export function PeriodsPanel() {
  const [mode, setMode] = useState<CompareMode>('mom');
  const [regionId, setRegionId] = useState('');
  const [period, setPeriod] = useState('');
  const regions = useRegions();
  const readings = useReadings();
  const comparison = usePeriodComparison({
    compare_mode: mode,
    period: period || undefined,
    region_id: regionId ? Number(regionId) : undefined,
  });

  const periodOptions = useMemo(() => {
    const set = new Set<string>(FALLBACK_PERIODS);
    for (const r of readings.data ?? []) {
      if (r.period) set.add(r.period);
    }
    return [...set]
      .sort()
      .reverse()
      .map((p) => ({ value: p, label: formatPeriod(p) }));
  }, [readings.data]);

  const data = comparison.data;
  const noBaseline = data !== undefined && data.baseline_total_cost_rub === 0;
  const partial =
    data !== undefined &&
    !noBaseline &&
    data.current_total_cost_rub < data.baseline_total_cost_rub * PARTIAL_SHARE;
  const rows = [...(data?.by_resource ?? [])].sort(
    (a, b) => ORDER.indexOf(a.resource_code) - ORDER.indexOf(b.resource_code),
  );

  return (
    <Card>
      <CardTitle
        hint="Для тепла показано изменение с поправкой на погоду: так виден эффект мер, а не мороза"
        actions={
          <div className="flex flex-wrap items-center gap-1.5">
            {MODES.map((m) => (
              <button
                key={m.key}
                type="button"
                aria-pressed={mode === m.key}
                onClick={() => setMode(m.key)}
                className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                  mode === m.key
                    ? 'bg-post-black text-white'
                    : 'bg-post-surface text-post-metal hover:bg-[#E4E6F5] hover:text-post-black'
                }`}
              >
                {m.label}
              </button>
            ))}
            <div className="w-44">
              <OptionSelect
                aria-label="Месяц сравнения"
                placeholder="Последний месяц"
                value={period}
                options={periodOptions}
                onChange={(e) => setPeriod(e.target.value)}
                className="!py-1.5 text-xs"
              />
            </div>
            <div className="w-56">
              <OptionSelect
                aria-label="Регион сравнения периодов"
                placeholder="Вся сеть"
                value={regionId}
                options={(regions.data ?? []).map((r) => ({ value: String(r.id), label: r.name }))}
                onChange={(e) => setRegionId(e.target.value)}
                className="!py-1.5 text-xs"
              />
            </div>
          </div>
        }
      >
        Сводная динамика сети по периодам
      </CardTitle>

      {comparison.isLoading && <Skeleton className="h-40" />}
      {comparison.isError && (
        <ErrorState message={errorMessage(comparison.error)} onRetry={() => void comparison.refetch()} />
      )}

      {data && noBaseline && (
        <p className="rounded-xl bg-post-surface px-3.5 py-2.5 text-sm text-post-black">
          За {formatPeriodAccusative(data.baseline_period)} показаний нет, поэтому сравнивать{' '}
          {formatPeriodAccusative(data.current_period)} не с чем. Сравнение год к году появится, когда накопится
          история длиннее 12 месяцев.
        </p>
      )}

      {data && !noBaseline && (
        <>
          {partial && (
            <p role="status" className="mb-3 rounded-xl border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950">
              За {formatPeriodAccusative(data.current_period)} внесена только часть показаний, поэтому сравнение
              неполное. Выберите предыдущий месяц.
            </p>
          )}
          <p className="text-sm text-post-black">
            Затраты за {formatPeriodAccusative(data.current_period)}:{' '}
            <b>{formatRub(data.current_total_cost_rub)}</b> против{' '}
            {formatRub(data.baseline_total_cost_rub)} за {formatPeriodAccusative(data.baseline_period)}{' '}
            (<Delta value={data.cost_delta_pct} />), отделений: {data.offices_count}.
          </p>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-post-border text-post-metal">
                <tr>
                  <th className="py-2 pr-3 font-medium">Ресурс</th>
                  <th className="py-2 pr-3 font-medium">{formatPeriod(data.current_period)}</th>
                  <th className="py-2 pr-3 font-medium">{formatPeriod(data.baseline_period)}</th>
                  <th className="py-2 pr-3 font-medium">Расход</th>
                  <th className="py-2 pr-3 font-medium">С учётом погоды</th>
                  <th className="py-2 font-medium">Затраты</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-post-border">
                {rows.map((row) => (
                  <tr key={row.resource_code}>
                    <td className="py-2 pr-3 font-medium text-post-black">{row.resource_name}</td>
                    <td className="py-2 pr-3 tabular-nums">
                      {formatNumber(row.current_consumption, 1)} {row.unit}
                    </td>
                    <td className="py-2 pr-3 tabular-nums">
                      {formatNumber(row.baseline_consumption, 1)} {row.unit}
                    </td>
                    <td className="py-2 pr-3">
                      <Delta value={row.consumption_delta_pct} />
                    </td>
                    <td className="py-2 pr-3">
                      <Delta value={row.weather_normalized_delta_pct} />
                    </td>
                    <td className="py-2">
                      <Delta value={row.cost_delta_pct} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Card>
  );
}
