import { useState } from 'react';
import { RotateCcw, X } from 'lucide-react';
import { useDemoReset } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { formatNumber } from '../../lib/format';
import { Button } from '../ui/Button';
import { Card, CardTitle } from '../ui/Card';
import { useToast } from '../ui/Toast';

interface PresetOption {
  id: string;
  label: string;
  description: string;
  office_count: number;
  months: number;
}

const PRESETS: PresetOption[] = [
  {
    id: 'standard_60_18',
    label: 'Расширенная сеть: 60 ОПС × 18 мес. (рекомендуется)',
    description: '~4 140 показаний по 4 макрорегионам и филиалам УФПС, полуторагодовая динамика для сравнения YoY',
    office_count: 60,
    months: 18,
  },
  {
    id: 'compact_30_12',
    label: 'Компактный эталон: 30 ОПС × 12 мес.',
    description: '1 380 показаний, быстрый базовый набор со всеми 7 демонстрационными кейсами аномалий',
    office_count: 30,
    months: 12,
  },
  {
    id: 'large_100_24',
    label: 'Крупная выборка: 100 ОПС × 24 мес.',
    description: '~9 200 показаний за 2 полных года для нагрузочной проверки аналитики и когорт',
    office_count: 100,
    months: 24,
  },
];

function DemoResetBody({ onDone }: { onDone?: () => void }) {
  const toast = useToast();
  const demoReset = useDemoReset();
  const [presetId, setPresetId] = useState<string>('standard_60_18');

  const selected = PRESETS.find((p) => p.id === presetId) ?? PRESETS[0];

  const handleReset = () => {
    demoReset.mutate(
      { office_count: selected.office_count, months: selected.months },
      {
        onSuccess: (res) => {
          toast.success(
            `Демо-данные обновлены: ${formatNumber(res.offices_count)} ОПС, ${formatNumber(res.readings_count)} показаний (${res.months} мес.), активных аномалий — ${res.anomalies_count}.`,
          );
          onDone?.();
        },
        onError: (err) => {
          toast.error(errorMessage(err, 'Не удалось пересоздать демо-данные'));
        },
      },
    );
  };

  return (
    <div className="space-y-3">
      <p className="text-xs text-slate-600">
        Очищает пользовательские правки на стенде и заново генерирует синтетический набор паспортов,
        приборов учёта, тарифов, показаний и эталонных инцидентов (`data/generate_seed.py`).
      </p>

      <div className="space-y-2">
        {PRESETS.map((preset) => {
          const active = preset.id === presetId;
          return (
            <label
              key={preset.id}
              className={`flex cursor-pointer items-start gap-2.5 rounded-xl border p-3 text-xs transition ${
                active
                  ? 'border-post-blue bg-post-light/60 text-post-black'
                  : 'border-slate-200 bg-white text-slate-700 hover:bg-post-surface'
              }`}
            >
              <input
                type="radio"
                name="demo_seed_preset"
                checked={active}
                onChange={() => setPresetId(preset.id)}
                disabled={demoReset.isPending}
                className="mt-0.5 accent-post-blue"
              />
              <div>
                <div className="font-semibold">{preset.label}</div>
                <div className="mt-0.5 text-[11px] text-slate-500">{preset.description}</div>
              </div>
            </label>
          );
        })}
      </div>

      <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
        {onDone && (
          <Button variant="secondary" size="sm" onClick={onDone} disabled={demoReset.isPending}>
            Отмена
          </Button>
        )}
        <Button size="sm" onClick={handleReset} disabled={demoReset.isPending}>
          <RotateCcw className={`h-3.5 w-3.5 ${demoReset.isPending ? 'animate-spin' : ''}`} />
          {demoReset.isPending ? 'Генерируем данные…' : 'Сбросить и заполнить стенд'}
        </Button>
      </div>
    </div>
  );
}

export function DemoResetPanel() {
  return (
    <Card className="mb-6">
      <CardTitle hint="Доступно только при DEMO_MODE=true">
        Сброс и генератор синтетических данных стенда
      </CardTitle>
      <div className="mt-2">
        <DemoResetBody />
      </div>
    </Card>
  );
}

export function DemoResetModal({ onClose }: { onClose: () => void }) {
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-5 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-3 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <RotateCcw className="h-4 w-4 text-post-blue" />
            <h2 className="text-base font-semibold text-post-black">
              Сброс и выбор объёма демо-данных
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
            aria-label="Закрыть"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <DemoResetBody onDone={onClose} />
      </div>
    </div>
  );
}
