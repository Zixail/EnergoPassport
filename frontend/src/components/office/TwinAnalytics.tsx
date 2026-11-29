import { useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { PostOfficeDetail, TwinBenchmarkResponse } from '../../api/types';
import { formatDecimal, formatNumber, formatPeriodShort, formatRub } from '../../lib/format';
import { RESOURCE_LABELS, labelOf, humanizeCodes } from '../../lib/labels';
import { Badge, EfficiencyBadge } from '../ui/Badges';
import { ScoreValue } from '../ui/Score';

const RESOURCE_UNITS: Record<string, string> = {
  electricity: 'кВт·ч/м²',
  heat: 'Гкал/м² (норм.)',
  cold_water: 'м³/м²',
  hot_water: 'м³/м²',
  gas: 'м³/м²',
};

function diffTone(diff: number): 'red' | 'green' | 'slate' {
  if (diff > 10) return 'red';
  if (diff < -10) return 'green';
  return 'slate';
}

interface TwinAnalyticsProps {
  office: PostOfficeDetail;
  benchmark: TwinBenchmarkResponse;
}

/**
 * Сравнение отделения с «близнецами» и погодная нормализация (ГСОП):
 * показывает, лишний ли расход — это перерасход или просто мороз.
 */
export function TwinAnalytics({ office, benchmark }: TwinAnalyticsProps) {
  const navigate = useNavigate();

  // Бэкенд строит тренд по теплу (если по нему есть показания), иначе — по электроэнергии
  const hasHeat = benchmark.metrics_comparison.some((m) => m.resource_code === 'heat');
  const trendUnit = hasHeat ? 'Гкал' : 'кВт·ч';
  const trendTitle = hasHeat ? 'теплу' : 'электроэнергии';
  const hasOffSeasonZeros =
    hasHeat && benchmark.weather_normalized_trend.some((p) => (p.raw_consumption ?? 0) === 0);
  const isElectricHeating = !hasHeat && office.heating_source === 'electric_heating';

  const data = useMemo(
    () =>
      benchmark.weather_normalized_trend.map((p) => ({
        label: formatPeriodShort(p.period),
        outdoor: p.outdoor_temp_c ?? null,
        fact: p.raw_consumption ?? null,
        normalized: p.weather_normalized_consumption ?? null,
        expected: p.cohort_expected ?? null,
      })),
    [benchmark.weather_normalized_trend],
  );

  // Итог за месяцы, когда ресурс реально потреблялся
  const summary = useMemo(() => {
    const active = benchmark.weather_normalized_trend.filter((p) => (p.raw_consumption ?? 0) > 0);
    const fact = active.reduce((sum, p) => sum + (p.raw_consumption ?? 0), 0);
    const expected = active.reduce((sum, p) => sum + (p.cohort_expected ?? 0), 0);
    if (expected <= 0) {
      return null;
    }
    return { diffPct: ((fact - expected) / expected) * 100, fact, expected, months: active.length };
  }, [benchmark.weather_normalized_trend]);

  return (
    <div className="space-y-5 text-xs">
      <div className="font-semibold text-post-navy">{humanizeCodes(benchmark.cohort_description)}</div>

      <div className="grid grid-cols-1 gap-4 border-y border-post-border py-3.5 sm:grid-cols-3 sm:gap-0 sm:divide-x sm:divide-post-border">
        {benchmark.metrics_comparison.map((metric, idx) => {
          const diff = metric.diff_pct ?? 0;
          const pad = idx === 0 ? 'sm:pr-4' : idx === 1 ? 'sm:px-4' : 'sm:pl-4';
          return (
            <div key={metric.resource_code} className={`min-w-0 ${pad}`}>
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <span className="text-[11px] font-medium text-post-metal">
                  {labelOf(RESOURCE_LABELS, metric.resource_code)}
                </span>
                <Badge tone={diffTone(diff)} className="shrink-0 whitespace-nowrap">
                  {diff > 0 ? '+' : ''}
                  {formatNumber(diff, 1)}%
                </Badge>
              </div>
              <div className="mt-1 text-base font-bold tabular-nums text-post-black">
                {formatNumber(metric.actual_per_sqm, 3)}
              </div>
              <div className="text-[11px] text-post-metal">
                медиана близнецов {formatNumber(metric.cohort_median_per_sqm, 3)}{' '}
                {RESOURCE_UNITS[metric.resource_code ?? ''] ?? ''}
              </div>
            </div>
          );
        })}
      </div>

      <div>
        <div className="mb-0.5 text-sm font-semibold text-post-black">
          Расход по {trendTitle}: факт, погодная норма и близнецы ({trendUnit})
        </div>
        {hasOffSeasonZeros && (
          <p className="mb-2 text-[11px] text-post-metal">
            Нулевой расход в тёплые месяцы (май — сентябрь) соответствует межотопительному сезону, когда подача тепла от ТСО отключена.
          </p>
        )}
        {isElectricHeating && (
          <p className="mb-2 text-[11px] text-post-metal">
            Отделение на электроотоплении (без узла ТСО) — сезонный профиль и норма близнецов рассчитаны по электроэнергии с учётом ГСОП.
          </p>
        )}
        <div className="h-72">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis
                dataKey="label"
                tick={{ fontSize: 11 }}
                padding={{ left: 6, right: 10 }}
                minTickGap={14}
              />
              <YAxis
                yAxisId="left"
                domain={[0, 'auto']}
                tick={{ fontSize: 11 }}
                tickFormatter={(val: number) => formatDecimal(val, 2)}
                width={48}
              />
              <YAxis
                yAxisId="right"
                orientation="right"
                tick={{ fontSize: 11 }}
                tickFormatter={(val: number) => `${formatDecimal(val, 1)}°`}
                width={40}
              />
              <Tooltip
                formatter={(value: number, name: string) => [
                  name.startsWith('Температура') ? `${formatNumber(value, 1)} °C` : `${formatNumber(value, 2)} ${trendUnit}`,
                  name,
                ]}
              />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              <Bar
                yAxisId="right"
                dataKey="outdoor"
                name="Температура на улице"
                fill="#cbd5e1"
                barSize={14}
              />
              <Line
                yAxisId="left"
                type="linear"
                dataKey="fact"
                name="Факт"
                stroke="#1937FF"
                strokeWidth={2.5}
                dot={{ r: 3 }}
              />
              <Line
                yAxisId="left"
                type="linear"
                dataKey="expected"
                name="Медиана близнецов"
                stroke="#10b981"
                strokeWidth={2}
                dot={false}
              />
              <Line
                yAxisId="left"
                type="linear"
                dataKey="normalized"
                name="Факт при стандартной погоде (ГСОП 600)"
                stroke="#2B2D34"
                strokeWidth={1.5}
                strokeDasharray="5 4"
                dot={false}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>

        {summary && (
          <div
            className={`mt-2 rounded-xl px-3 py-2.5 text-[13px] ${
              summary.diffPct > 10
                ? 'bg-rose-50 text-rose-900'
                : summary.diffPct < -10
                  ? 'bg-emerald-50 text-emerald-900'
                  : 'bg-post-light text-post-navy'
            }`}
          >
            За {summary.months} мес. с расходом отделение потратило{' '}
            <b>
              {formatNumber(summary.fact, 1)} {trendUnit}
            </b>{' '}
            против <b>{formatNumber(summary.expected, 1)}</b> у близнецов при той же погоде:{' '}
            <b>
              {summary.diffPct > 0 ? '+' : ''}
              {formatNumber(summary.diffPct, 0)}%
            </b>
            . Штриховая линия показывает расход, приведённый к стандартному месяцу: если она ровная, а факт
            «гуляет» с морозами, лишний расход объясняется погодой, а не отделением.
          </div>
        )}
      </div>

      <div>
        <div className="mb-1.5 text-sm font-semibold text-slate-900">Отделения-близнецы</div>
        <div className="overflow-x-auto">
          <table className="w-full text-left">
            <thead className="border-b border-slate-200 text-[11px] uppercase text-slate-500">
              <tr>
                <th className="py-1.5 pr-3">ОПС</th>
                <th className="py-1.5 pr-3">Класс · индекс</th>
                <th className="py-1.5 pr-3">Тепло, Мкал/(м²·ГСОП)</th>
                <th className="py-1.5 pr-3">ЭЭ, кВт·ч/м²</th>
                <th className="py-1.5">Затраты/мес</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {benchmark.peers.map((peer) => (
                <tr
                  key={peer.id}
                  onClick={() => navigate(`/offices/${peer.id}`)}
                  className="cursor-pointer transition hover:bg-post-light/50"
                >
                  <td className="py-2 pr-3 font-medium text-post-navy">
                    {peer.postal_code} • {peer.name.replace(/^ОПС №\s*\d+\s*/, '')}
                  </td>
                  <td className="py-2 pr-3">
                    <span className="inline-flex items-center gap-2">
                      <EfficiencyBadge value={peer.efficiency_class} prefix="" />
                      <ScoreValue score={peer.efficiency_score} />
                    </span>
                  </td>
                  <td className="py-2 pr-3 font-semibold tabular-nums text-post-black">
                    {peer.specific_gcal_per_sqm_hdd > 0
                      ? formatNumber(peer.specific_gcal_per_sqm_hdd, 3)
                      : '—'}
                  </td>
                  <td className="py-2 pr-3 tabular-nums">{formatNumber(peer.specific_kwh_per_sqm, 1)}</td>
                  <td className="py-2 font-semibold tabular-nums">{formatRub(peer.total_cost_month_rub)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
