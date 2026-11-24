import { useState } from 'react';
import type { WhatIfMeasureCode } from '../../api/types';
import { useWhatIf } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { formatRub } from '../../lib/format';
import { Button } from '../ui/Button';
import { Card } from '../ui/Card';
import { Select } from '../ui/Field';
import { ErrorState } from '../ui/States';

const WHAT_IF_MEASURES: Array<{ code: WhatIfMeasureCode; label: string }> = [
  { code: 'led_upgrade', label: 'Переход на LED-освещение и датчики зон' },
  { code: 'weather_automation', label: 'Погодозависимая автоматика отопления (ИТП)' },
  { code: 'thermal_curtain', label: 'Тепловая завеса тамбура / входной группы' },
  { code: 'window_replacement', label: 'Замена ветхих оконных блоков на ПВХ' },
  { code: 'night_power_policy', label: 'Регламент ночного энергосбережения ИТ/АХД' },
];

/** Калькулятор сценариев «Что если»: меры → CAPEX, экономия в ₽/год, окупаемость, масштаб сети. */
export function WhatIfPanel() {
  const whatIf = useWhatIf();
  const [selectedMeasures, setSelectedMeasures] = useState<WhatIfMeasureCode[]>([
    'led_upgrade',
    'weather_automation',
  ]);
  const [scaleSize, setScaleSize] = useState<number | undefined>(30000);
  const result = whatIf.data;

  const toggle = (code: WhatIfMeasureCode) =>
    setSelectedMeasures((prev) =>
      prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code],
    );

  const run = () => {
    if (selectedMeasures.length === 0) {
      return;
    }
    whatIf.mutate({ measure_codes: selectedMeasures, scale_to_network_size: scaleSize });
  };

  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">
            Калькулятор сценариев «Что если» (1 ОПС → Регион → 30 000 ОПС)
          </h2>
          <p className="text-xs text-slate-500">
            Расчёт CAPEX, срока окупаемости и годовой экономии в рублях
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Select
            value={scaleSize ?? 0}
            onChange={(e) => {
              const v = Number(e.target.value);
              setScaleSize(v === 0 ? undefined : v);
            }}
            className="!w-auto !py-1.5 text-xs font-medium"
          >
            <option value={0}>Текущая выборка стенда</option>
            <option value={1000}>Макрорегион (1 000 ОПС)</option>
            <option value={30000}>Вся сеть Почты России (30 000 ОПС)</option>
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
        <div className="mt-4 grid grid-cols-1 gap-3 rounded-xl bg-post-warm p-4 sm:grid-cols-4">
          <div>
            <div className="text-xs text-slate-500">CAPEX выборки</div>
            <div className="text-base font-bold">{formatRub(result.total_capex_rub)}</div>
          </div>
          <div>
            <div className="text-xs text-slate-500">Годовая экономия</div>
            <div className="text-base font-bold text-emerald-700">{formatRub(result.annual_saving_rub)}</div>
          </div>
          <div>
            <div className="text-xs text-slate-500">Окупаемость</div>
            <div className="text-base font-bold">{result.payback_months.toFixed(1)} мес.</div>
          </div>
          <div>
            <div className="text-xs text-slate-500">
              Экстраполяция ({result.scaled_network_size ?? 'сеть'} ОПС)
            </div>
            <div className="text-base font-bold text-post-blue">
              {formatRub(result.scaled_annual_saving_rub)}/год
            </div>
          </div>
        </div>
      )}
    </Card>
  );
}
