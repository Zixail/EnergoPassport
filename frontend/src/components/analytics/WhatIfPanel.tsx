import { useState } from 'react';
import type { WhatIfMeasureCode } from '../../api/types';
import { useRegions, useWhatIf } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { formatNumber, formatRub } from '../../lib/format';
import { isQuickWin, QUICK_WIN_MONTHS } from '../../lib/payback';
import { Button } from '../ui/Button';
import { Card } from '../ui/Card';
import { CheckboxField } from '../ui/Controls';
import { Select } from '../ui/Field';
import { ErrorState } from '../ui/States';

const WHAT_IF_MEASURES: Array<{ code: WhatIfMeasureCode; label: string }> = [
  { code: 'led_upgrade', label: 'Переход на LED-освещение и датчики зон' },
  { code: 'weather_automation', label: 'Погодозависимая автоматика отопления (ИТП)' },
  { code: 'thermal_curtain', label: 'Тепловая завеса тамбура / входной группы' },
  { code: 'window_replacement', label: 'Замена ветхих оконных блоков на ПВХ' },
  { code: 'night_power_policy', label: 'Регламент ночного энергосбережения ИТ/АХД' },
];

/** Калькулятор сценариев «Что если»: меры → капитальные вложения, экономия в ₽/год, окупаемость. */
export function WhatIfPanel() {
  const whatIf = useWhatIf();
  const [selectedMeasures, setSelectedMeasures] = useState<WhatIfMeasureCode[]>([
    'led_upgrade',
    'weather_automation',
  ]);
  const [scaleSize, setScaleSize] = useState<number | undefined>(undefined);
  const [regionId, setRegionId] = useState(0);
  const [quickOnly, setQuickOnly] = useState(false);
  const regions = useRegions();
  const result = whatIf.data;
  const breakdown = (result?.breakdown ?? []).filter(
    (row) => !quickOnly || isQuickWin(row.capex_rub, row.payback_months),
  );

  const toggle = (code: WhatIfMeasureCode) =>
    setSelectedMeasures((prev) =>
      prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code],
    );

  const run = () => {
    if (selectedMeasures.length === 0) {
      return;
    }
    whatIf.mutate({
      measure_codes: selectedMeasures,
      region_id: regionId || undefined,
      scale_to_network_size: scaleSize,
    });
  };

  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">
            Расчёт окупаемости энергосервисных мер («Что если»)
          </h2>
          <p className="text-xs text-slate-500">
            Бюджетная оценка CAPEX, срока окупаемости и годовой экономии по паспортным нормативам (строгий чек-лист предписаний для очного обследования без оценочных допущений доступен во вкладке «ML-диагностика сети»)
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Select
            aria-label="Какие отделения считать"
            value={regionId}
            onChange={(e) => setRegionId(Number(e.target.value))}
            className="!w-auto !py-1.5 text-xs font-medium"
          >
            <option value={0}>Все отделения стенда</option>
            {(regions.data ?? []).map((r) => (
              <option key={r.id} value={r.id}>
                {r.name}
              </option>
            ))}
          </Select>
          <Select
            aria-label="Масштаб пересчёта"
            value={scaleSize ?? 0}
            onChange={(e) => {
              const v = Number(e.target.value);
              setScaleSize(v === 0 ? undefined : v);
            }}
            className="!w-auto !py-1.5 text-xs font-medium"
          >
            <option value={0}>Только выбранные ОПС</option>
            <option value={1000}>Грубая оценка на 1 000 ОПС</option>
            <option value={30000}>Грубая оценка на 30 000 ОПС</option>
          </Select>
          <Button
            size="sm"
            onClick={run}
            loading={whatIf.isPending}
            disabled={selectedMeasures.length === 0}
          >
            Рассчитать эффект
          </Button>
        </div>
      </div>

      <div className="mt-3 flex flex-wrap gap-2">
        {WHAT_IF_MEASURES.map((m) => {
          const checked = selectedMeasures.includes(m.code);
          return (
            <button
              key={m.code}
              type="button"
              onClick={() => toggle(m.code)}
              aria-pressed={checked}
              className={`rounded-full border px-3 py-1.5 text-xs font-medium transition ${
                checked
                  ? 'border-post-blue bg-post-blue text-white'
                  : 'border-slate-300 bg-slate-50 text-slate-700 hover:border-post-blue'
              }`}
            >
              {m.label}
            </button>
          );
        })}
      </div>

      {whatIf.isError && (
        <div className="mt-4">
          <ErrorState title="Не удалось выполнить расчёт" message={errorMessage(whatIf.error)} onRetry={run} />
        </div>
      )}

      {result && (
        <div className="mt-4 grid grid-cols-1 gap-3 rounded-xl bg-post-warm p-4 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <div className="text-xs text-slate-500">Капитальные вложения</div>
            <div className="text-base font-bold tabular-nums">{formatRub(result.total_capex_rub)}</div>
          </div>
          <div>
            <div className="text-xs text-slate-500">
              Годовая экономия ({result.selected_offices_count}{'\u00A0'}ОПС)
            </div>
            <div className="text-base font-bold tabular-nums text-emerald-700">
              {formatRub(result.annual_saving_rub)}
            </div>
          </div>
          <div>
            <div className="text-xs text-slate-500">Срок окупаемости</div>
            <div className="text-base font-bold tabular-nums">{formatNumber(result.payback_months, 1)} мес.</div>
          </div>
          {scaleSize ? (
            <div>
              <div className="text-xs text-slate-500">
                Грубая оценка ({formatNumber(scaleSize)}{'\u00A0'}ОПС)
              </div>
              <div className="text-base font-bold tabular-nums text-post-blue">
                ≈{'\u00A0'}
                {formatRub(result.scaled_annual_saving_rub)}/год
              </div>
            </div>
          ) : (
            <div>
              <div className="text-xs text-slate-500">Экономия в среднем за месяц</div>
              <div className="text-base font-bold tabular-nums text-post-blue">
                {formatRub(result.annual_saving_rub / 12)}/мес
              </div>
            </div>
          )}
        </div>
      )}

      {result && scaleSize && (
        <p className="mt-2 text-[11px] text-post-metal">
          Оценка на {formatNumber(scaleSize)}{'\u00A0'}ОПС носит ориентировочный характер (пропорциональный пересчёт от выборки из{' '}
          {result.selected_offices_count}{'\u00A0'}отделений).
        </p>
      )}

      {!result && !whatIf.isError && (
        <p className="mt-4 rounded-xl border border-dashed border-slate-300 bg-post-surface px-4 py-3 text-xs text-slate-600">
          Отметьте энергосервисные мероприятия выше и нажмите <b>«Рассчитать эффект»</b>, чтобы увидеть капитальные вложения, годовую экономию и срок окупаемости по паспортам выбранных ОПС.
        </p>
      )}

      {result && (
        <div className="mt-3">
          <CheckboxField
            label={`Фильтр таблицы: только меры с окупаемостью ≤ ${QUICK_WIN_MONTHS} мес.`}
            checked={quickOnly}
            onChange={(e) => setQuickOnly(e.target.checked)}
          />
          <div className="mt-2 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 uppercase text-slate-500">
                <tr>
                  <th className="py-2 pr-3">Мера</th>
                  <th className="py-2 pr-3">Затраты</th>
                  <th className="py-2 pr-3">Экономия в год</th>
                  <th className="py-2">Окупаемость</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {breakdown.map((row) => {
                  const quick = isQuickWin(row.capex_rub, row.payback_months);
                  return (
                    <tr key={row.measure_code} className={quick ? 'bg-emerald-50' : ''}>
                      <td className="py-2 pr-3 font-medium">{row.measure_title}</td>
                      <td className="py-2 pr-3">{formatRub(row.capex_rub)}</td>
                      <td className="py-2 pr-3 font-semibold text-emerald-700">
                        {formatRub(row.annual_saving_rub)}
                      </td>
                      <td className="py-2">{formatNumber(row.payback_months, 1)} мес.</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {breakdown.length === 0 && (
            <p className="mt-2 text-xs text-slate-500">
              Среди выбранных мер нет окупающихся за {QUICK_WIN_MONTHS} месяцев на этой выборке.
            </p>
          )}
        </div>
      )}
    </Card>
  );
}
