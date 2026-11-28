import { useState, type ChangeEvent, type FormEvent } from 'react';
import { Camera, CheckCircle2 } from 'lucide-react';
import type { Meter, MeterReading } from '../../api/types';
import { useCreateReading, useOcr } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { formatNumber, formatPeriod, formatPeriodAccusative, formatRub } from '../../lib/format';
import { currentPeriod, nextPeriod, parseNumber } from '../../lib/periods';
import { useRole } from '../../lib/role';
import { Badge } from '../ui/Badges';
import { Button } from '../ui/Button';
import { Card } from '../ui/Card';
import { useToast } from '../ui/Toast';

interface MeterRoundCardProps {
  meter: Meter;
  /** Последнее показание этого счётчика, если оно есть. */
  latest?: MeterReading;
}

/** Крупная карточка счётчика для обхода с телефоном: фото или ввод, расход, сохранить. */
export function MeterRoundCard({ meter, latest }: MeterRoundCardProps) {
  const { can } = useRole();
  const toast = useToast();
  const createReading = useCreateReading();
  const ocr = useOcr();
  const [value, setValue] = useState('');
  const [fromPhoto, setFromPhoto] = useState(false);
  const [photoNote, setPhotoNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showNextForm, setShowNextForm] = useState(false);

  const month = currentPeriod();
  const monthDone = latest !== undefined && latest.period >= month;
  const period = latest && monthDone ? nextPeriod(latest.period) : month;
  const valueNum = parseNumber(value);
  const consumption =
    valueNum !== undefined && latest ? valueNum - latest.reading_value : undefined;
  const tooLow = consumption !== undefined && consumption < 0;
  const canCreate = can('reading:create');

  const handlePhoto = (event: ChangeEvent<HTMLInputElement>) => {
    const input = event.target;
    const file = input.files?.[0];
    if (!file) return;
    setError(null);
    ocr.mutate(file, {
      onSuccess: (result) => {
        setValue(String(result.reading_value));
        setFromPhoto(true);
        setPhotoNote(
          result.serial_number && result.serial_number !== meter.serial_number
            ? `На фото номер ${result.serial_number}, а у этого счётчика ${meter.serial_number}. Проверьте.`
            : `Распознано с уверенностью ${Math.round(result.confidence * 100)}%. Проверьте значение.`,
        );
      },
      onError: (err) => setError(errorMessage(err, 'Не удалось распознать фото')),
      onSettled: () => {
        input.value = '';
      },
    });
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (valueNum === undefined || tooLow) return;
    setError(null);
    createReading.mutate(
      {
        meter_id: meter.id,
        period,
        reading_value: valueNum,
        source: fromPhoto ? 'ocr' : 'manual',
      },
      {
        onSuccess: (reading) => {
          setValue('');
          setFromPhoto(false);
          setPhotoNote(null);
          toast.success(
            `Сохранено: расход ${formatNumber(reading.consumption, 1)} ${meter.unit}, ${formatRub(reading.cost_rub)}${
              reading.anomaly_detected ? '. Обнаружен аномальный расход!' : ''
            }`,
          );
        },
        onError: (err) => setError(errorMessage(err, 'Не удалось сохранить показание')),
      },
    );
  };

  return (
    <Card padding="sm">
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="text-sm font-bold text-post-navy">{meter.resource_name}</div>
          <div className="text-xs text-slate-500">№ {meter.serial_number}</div>
        </div>
        {monthDone ? (
          <Badge tone="green" className="shrink-0 whitespace-nowrap">
            <CheckCircle2 className="mr-1 h-3 w-3 shrink-0" />
            {formatPeriod(month)} внесён
          </Badge>
        ) : (
          <Badge tone="amber" className="shrink-0 whitespace-nowrap">
            нужно показание
          </Badge>
        )}
      </div>

      <div className="mt-2 text-xs text-slate-600">
        {latest ? (
          <>
            Текущее показание: <b>{formatNumber(latest.reading_value, 1)}</b> {meter.unit} (за{' '}
            {formatPeriodAccusative(latest.period)})
          </>
        ) : (
          'Это первое показание счётчика'
        )}
      </div>

      {canCreate ? (
        monthDone && !showNextForm ? (
          <div className="mt-3">
            <Button variant="secondary" size="sm" onClick={() => setShowNextForm(true)}>
              Внести показание за {formatPeriodAccusative(period)}
            </Button>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="mt-3 space-y-2">
            <label className="block text-xs font-semibold text-slate-700">
              Показание за {formatPeriodAccusative(period)}
              <input
                type="number"
                inputMode="decimal"
                step="any"
                min={0}
                value={value}
                onChange={(e) => {
                  setValue(e.target.value);
                  setFromPhoto(false);
                  setPhotoNote(null);
                }}
                placeholder="Введите показание счётчика"
                className="mt-1 w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-lg font-semibold text-slate-900 placeholder:text-sm placeholder:font-normal focus:border-post-blue focus:outline-none focus:ring-2 focus:ring-post-blue/20"
              />
            </label>

            {consumption !== undefined && !tooLow && (
              <div className="text-xs text-post-navy">
                Расход: <b>{formatNumber(consumption, 1)}</b> {meter.unit}
              </div>
            )}
            {tooLow && (
              <div className="text-xs font-medium text-rose-700">
                Меньше прошлого показания. Если счётчик заменили, внесите показание в разделе «Показания и 1С».
              </div>
            )}
            {photoNote && <div className="text-xs text-amber-800">{photoNote}</div>}
            {error && <div className="text-xs font-medium text-rose-700">{error}</div>}

            <div className="grid grid-cols-2 gap-2">
              <label
                className={`inline-flex cursor-pointer items-center justify-center gap-2 rounded-lg border border-post-blue py-2.5 text-sm font-semibold text-post-blue ${
                  ocr.isPending ? 'opacity-60' : 'hover:bg-post-light'
                }`}
              >
                <Camera className="h-4 w-4" />
                {ocr.isPending ? 'Читаем…' : 'Фото'}
                <input
                  type="file"
                  accept="image/*"
                  capture="environment"
                  disabled={ocr.isPending}
                  onChange={handlePhoto}
                  className="hidden"
                />
              </label>
              <Button
                type="submit"
                className="!py-2.5"
                disabled={valueNum === undefined || tooLow}
                loading={createReading.isPending}
              >
                Сохранить
              </Button>
            </div>
          </form>
        )
      ) : (
        <p className="mt-2 text-xs text-slate-500">Ввод показаний недоступен для выбранной роли.</p>
      )}
    </Card>
  );
}
