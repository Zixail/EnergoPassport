import { useState } from 'react';
import type { CompareMode } from '../../api/types';
import { usePeriodComparison, useRegions } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { formatNumber, formatPeriod, formatRub } from '../../lib/format';
import { Card, CardTitle } from '../ui/Card';
import { OptionSelect } from '../ui/Controls';
import { Input } from '../ui/Field';
import { ErrorState, Skeleton } from '../ui/States';

const MODES: Array<{ key: CompareMode; label: string }> = [
  { key: 'mom', label: 'Месяц к месяцу' },
  { key: 'yoy', label: 'Год к году' },
];

/** Ниже этой доли от базовых затрат считаем, что за месяц внесены не все показания. */
const PARTIAL_SHARE = 0.5;

/** Тепло — главный контур, поэтому в таблице оно идёт первым. */
const ORDER = ['heat', 'gas', 'electricity', 'cold_water', 'hot_water'];

function Delta({ value }: { value?: number | null }) {
  if (value === undefined || value === null) {
    return <span className="text-slate-400">—</span>;
  }
  const tone = value > 5 ? 'text-rose-700' : value < -5 ? 'text-emerald-700' : 'text-slate-600';
  return (
    <span className={`font-semibold ${tone}`}>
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
  const comparison = usePeriodComparison({
    compare_mode: mode,
    period: period || undefined,
    region_id: regionId ? Number(regionId) : undefined,
  });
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
                className={`rounded-lg px-2.5 py-1.5 text-xs font-medium ${
                  mode === m.key ? 'bg-post-blue text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                {m.label}
              </button>
            ))}
            <Input
              type="month"
              aria-label="Месяц сравнения"
              value={period || data?.current_period || ''}
              onChange={(e) => setPeriod(e.target.value)}
              className="!w-44 !py-1.5 text-xs"
            />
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
        Периоды: расход и затраты
      </CardTitle>

      {comparison.isLoading && <Skeleton className="h-40" />}
      {comparison.isError && (
        <ErrorState message={errorMessage(comparison.error)} onRetry={() => void comparison.refetch()} />
      )}

      {data && noBaseline && (
        <p className="rounded-lg bg-post-warm px-3 py-2 text-sm text-slate-700">
          За {formatPeriod(data.baseline_period)} показаний нет, поэтому сравнивать{' '}
          {formatPeriod(data.current_period)} не с чем. Сравнение год к году появится, когда накопится
          история длиннее 12 месяцев.
        </p>
      )}

      {data && !noBaseline && (
        <>
          {partial && (
            <p role="status" className="mb-3 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950">
              За {formatPeriod(data.current_period)} внесена только часть показаний, поэтому сравнение
              неполное. Выберите предыдущий месяц.
            </p>
          )}
          <p className="text-sm text-slate-700">
            Затраты за {formatPeriod(data.current_period)}: <b>{formatRub(data.current_total_cost_rub)}</b>{' '}
            против {formatRub(data.baseline_total_cost_rub)} за {formatPeriod(data.baseline_period)}{' '}
            (<Delta value={data.cost_delta_pct} />), отделений: {data.offices_count}.
          </p>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 uppercase text-slate-500">
                <tr>
                  <th className="py-2 pr-3">Ресурс</th>
                  <th className="py-2 pr-3">{formatPeriod(data.current_period)}</th>
                  <th className="py-2 pr-3">{formatPeriod(data.baseline_period)}</th>
                  <th className="py-2 pr-3">Расход</th>
                  <th className="py-2 pr-3">С учётом погоды</th>
                  <th className="py-2">Затраты</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rows.map((row) => (
                  <tr key={row.resource_code}>
                    <td className="py-2 pr-3 font-medium">{row.resource_name}</td>
                    <td className="py-2 pr-3">
                      {formatNumber(row.current_consumption, 1)} {row.unit}
                    </td>
                    <td className="py-2 pr-3">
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
