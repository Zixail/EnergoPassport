import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, Save, ScanLine } from 'lucide-react';
import {
  DEMO_ROLES,
  type MeterReading,
  type OcrResult,
  type PostOfficeDetail,
  type ReadingSource,
} from '../../api/types';
import { useCreateReading, useOffice, useOffices, useReadings } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { formatNumber, formatPeriod, formatPeriodAccusative, formatRub } from '../../lib/format';
import { RESOURCE_LABELS, labelOf } from '../../lib/labels';
import { PERIOD_RE, currentPeriod, nextPeriod, parseNumber } from '../../lib/periods';
import { rolesFor } from '../../lib/permissions';
import { useRole } from '../../lib/role';
import { Badge } from '../ui/Badges';
import { Button } from '../ui/Button';
import { Card, CardTitle } from '../ui/Card';
import { CheckboxField, OptionSelect } from '../ui/Controls';
import { Field, Input } from '../ui/Field';
import { useToast } from '../ui/Toast';

function PreviewTile({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-lg bg-white/70 px-3 py-2">
      <div className="text-[11px] text-slate-500">{label}</div>
      <div className="text-sm font-bold text-post-navy">{value}</div>
      {hint && <div className="text-[11px] text-slate-400">{hint}</div>}
    </div>
  );
}

/**
 * Ввод показания счётчика: отделение → счётчик → период → значение.
 * Сразу показывает расход и ориентировочную стоимость, после сохранения — точный расчёт бэкенда.
 * Принимает результат распознавания фото (OCR) и подставляет его в поля.
 */
export function ReadingForm({ prefill }: { prefill?: OcrResult | null }) {
  const { can, inScope } = useRole();
  const toast = useToast();
  const offices = useOffices();
  const createReading = useCreateReading();

  const [officeId, setOfficeId] = useState<number | undefined>();
  const [meterId, setMeterId] = useState<number | undefined>();
  const [period, setPeriod] = useState('');
  const [value, setValue] = useState('');
  const [nightShare, setNightShare] = useState('20');
  const [outdoorTemp, setOutdoorTemp] = useState('');
  const [indoorTemp, setIndoorTemp] = useState('');
  const [supplyTemp, setSupplyTemp] = useState('');
  const [returnTemp, setReturnTemp] = useState('');
  const [replacement, setReplacement] = useState(false);
  const [source, setSource] = useState<ReadingSource>('manual');
  const [saved, setSaved] = useState<MeterReading | null>(null);
  const [savedPast, setSavedPast] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const pendingOcr = useRef<OcrResult | null>(null);

  const office = useOffice(officeId);
  const history = useReadings(officeId !== undefined ? { office_id: officeId } : undefined, officeId !== undefined);

  const meters = office.data?.meters ?? [];
  const meter = meters.find((m) => m.id === meterId);
  const isElectricity = meter?.resource_code === 'electricity';
  const isHeat = meter?.resource_code === 'heat';

  const meterHistory = useMemo(
    () => (history.data ?? []).filter((r) => r.meter_id === meterId),
    [history.data, meterId],
  );
  const latest = useMemo(
    () => [...meterHistory].sort((a, b) => b.period.localeCompare(a.period))[0],
    [meterHistory],
  );
  const effectivePeriod = period || (latest ? nextPeriod(latest.period) : currentPeriod());
  const prev = useMemo(
    () =>
      [...meterHistory]
        .filter((r) => r.period < effectivePeriod)
        .sort((a, b) => b.period.localeCompare(a.period))[0],
    [meterHistory, effectivePeriod],
  );

  const valueNum = parseNumber(value);
  const consumption =
    valueNum === undefined ? undefined : replacement || !prev ? valueNum : valueNum - prev.reading_value;
  const tariff = prev && prev.consumption > 0 ? prev.cost_rub / prev.consumption : undefined;
  const estimatedCost =
    consumption !== undefined && consumption >= 0 && tariff !== undefined
      ? consumption * tariff
      : undefined;
  const valueError =
    valueNum !== undefined && !replacement && prev && valueNum < prev.reading_value
      ? `Показание меньше предыдущего (${formatNumber(prev.reading_value, 1)} за ${formatPeriodAccusative(prev.period)}). Если счётчик заменили, отметьте «Замена счётчика».`
      : null;
  // Правки и ввод задним числом бэкенд проверяет антифродом (AF-1)
  const isPastPeriod = latest !== undefined && effectivePeriod <= latest.period;
  const canSubmit =
    meterId !== undefined &&
    valueNum !== undefined &&
    valueNum >= 0 &&
    !valueError &&
    PERIOD_RE.test(effectivePeriod);

  const resetEntry = () => {
    setPeriod('');
    setValue('');
    setReplacement(false);
    setSource('manual');
    setSubmitError(null);
  };

  const handleOfficeChange = (text: string) => {
    setOfficeId(text === '' ? undefined : Number(text));
    setMeterId(undefined);
    setSaved(null);
    resetEntry();
  };

  const handleMeterChange = (text: string) => {
    setMeterId(text === '' ? undefined : Number(text));
    setSaved(null);
    resetEntry();
  };

  /* ---------- Подстановка результата OCR ---------- */

  const applyOcr = (ocr: OcrResult, detail: PostOfficeDetail) => {
    const detailMeters = detail.meters ?? [];
    const found =
      detailMeters.find((m) => m.serial_number === ocr.serial_number) ??
      detailMeters.find((m) => m.resource_code === ocr.resource_code);
    if (found) {
      setMeterId(found.id);
    }
    setPeriod(ocr.period ?? '');
    setValue(String(ocr.reading_value));
    setSource('ocr');
    setSaved(null);
    setSubmitError(null);
  };

  useEffect(() => {
    if (!prefill) {
      return;
    }
    const postal = prefill.serial_number?.match(/\d{6}/)?.[0];
    const found = postal ? (offices.data ?? []).find((o) => o.postal_code === postal) : undefined;

    if (found && found.id === officeId && office.data) {
      applyOcr(prefill, office.data);
      return;
    }
    if (found) {
      pendingOcr.current = prefill;
      setOfficeId(found.id);
      setMeterId(undefined);
      return;
    }
    setValue(String(prefill.reading_value));
    setPeriod(prefill.period ?? '');
    setSource('ocr');
    toast.info('Отделение по фото не определено: выберите отделение и счётчик вручную.');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefill]);

  useEffect(() => {
    const pending = pendingOcr.current;
    if (!pending || !office.data || office.data.id !== officeId) {
      return;
    }
    pendingOcr.current = null;
    applyOcr(pending, office.data);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [office.data, officeId]);

  /* ---------- Отправка ---------- */

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!canSubmit || meterId === undefined || valueNum === undefined) {
      return;
    }
    setSubmitError(null);
    setSavedPast(isPastPeriod);
    createReading.mutate(
      {
        meter_id: meterId,
        period: effectivePeriod,
        reading_value: valueNum,
        ...(isElectricity ? { night_share_pct: parseNumber(nightShare) ?? 20 } : {}),
        outdoor_temp_c: parseNumber(outdoorTemp),
        indoor_temp_c: parseNumber(indoorTemp),
        ...(isHeat
          ? { supply_temp_c: parseNumber(supplyTemp), return_temp_c: parseNumber(returnTemp) }
          : {}),
        source,
        is_meter_replacement: replacement,
      },
      {
        onSuccess: (reading) => {
          setSaved(reading);
          resetEntry();
          toast.success(`Показание за ${formatPeriod(reading.period)} сохранено`);
        },
        onError: (err) => setSubmitError(errorMessage(err, 'Не удалось сохранить показание')),
      },
    );
  };

  if (!can('reading:create')) {
    const allowed = rolesFor('reading:create')
      .map((code) => DEMO_ROLES.find((r) => r.code === code)?.label ?? code)
      .join(', ');
    return (
      <Card>
        <CardTitle>Внести показание счётчика</CardTitle>
        <p className="text-sm text-slate-500">
          Ввод показаний доступен ролям: {allowed}. Выберите подходящую роль в шапке.
        </p>
      </Card>
    );
  }

  const officeOptions = (offices.data ?? []).filter(inScope).map((o) => ({
    value: String(o.id),
    label: `${o.postal_code} — ${o.name}`,
  }));
  const meterOptions = meters.map((m) => ({
    value: String(m.id),
    label: `${m.resource_name} • № ${m.serial_number}`,
  }));
  const unit = meter?.unit ?? '';

  return (
    <Card>
      <CardTitle hint="Расход и стоимость считаются автоматически по тарифу региона.">
        Внести показание счётчика
      </CardTitle>

      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Отделение" required>
            <OptionSelect
              required
              placeholder="Выберите отделение"
              value={officeId === undefined ? '' : String(officeId)}
              options={officeOptions}
              onChange={(e) => handleOfficeChange(e.target.value)}
            />
          </Field>
          <Field label="Счётчик" required hint={officeId !== undefined && meters.length === 0 && !office.isLoading ? 'У отделения нет приборов учёта' : undefined}>
            <OptionSelect
              required
              disabled={officeId === undefined || office.isLoading}
              placeholder={officeId === undefined ? 'Сначала выберите отделение' : 'Выберите счётчик'}
              value={meterId === undefined ? '' : String(meterId)}
              options={meterOptions}
              onChange={(e) => handleMeterChange(e.target.value)}
            />
          </Field>
          <Field label="Период" required hint="Отчётный месяц показаний">
            <Input
              type="month"
              required
              value={effectivePeriod}
              onChange={(e) => setPeriod(e.target.value)}
            />
          </Field>
          <Field
            label={`Показание счётчика${unit ? `, ${unit}` : ''}`}
            required
            error={valueError}
          >
            <Input
              type="number"
              inputMode="decimal"
              step="any"
              min={0}
              required
              placeholder={prev ? `больше ${formatNumber(prev.reading_value, 1)}` : 'Например, 14820,5'}
              value={value}
              onChange={(e) => {
                setValue(e.target.value);
                setSource((s) => (s === 'ocr' ? 'manual' : s));
              }}
            />
          </Field>
          {isElectricity && (
            <Field label="Доля ночного расхода, %" hint="Нужна для поиска нецелевых подключений">
              <Input
                type="number"
                step="any"
                min={0}
                max={100}
                value={nightShare}
                onChange={(e) => setNightShare(e.target.value)}
              />
            </Field>
          )}
          <Field label="Температура на улице, °C" hint="Средняя за месяц, необязательно">
            <Input
              type="number"
              step="any"
              value={outdoorTemp}
              onChange={(e) => setOutdoorTemp(e.target.value)}
            />
          </Field>
          {isHeat && (
            <>
              <Field label="Температура в зале, °C" hint="Для выявления перетопа и недотопа">
                <Input
                  type="number"
                  step="any"
                  value={indoorTemp}
                  onChange={(e) => setIndoorTemp(e.target.value)}
                />
              </Field>
              <Field
                label="Подача, °C"
                hint={
                  office.data?.tso_temp_schedule
                    ? `По договору ТСО: ${office.data.tso_temp_schedule} °C`
                    : 'Температура воды на вводе, необязательно'
                }
              >
                <Input type="number" step="any" value={supplyTemp} onChange={(e) => setSupplyTemp(e.target.value)} />
              </Field>
              <Field label="Обратка, °C" hint="Необязательно">
                <Input type="number" step="any" value={returnTemp} onChange={(e) => setReturnTemp(e.target.value)} />
              </Field>
            </>
          )}
        </div>

        {meterId !== undefined && (
          <CheckboxField
            label="Замена счётчика"
            hint="Разрешает показание меньше предыдущего: расход считается от нуля."
            checked={replacement}
            onChange={(e) => setReplacement(e.target.checked)}
          />
        )}

        {meterId !== undefined && (
          <div className="rounded-xl bg-post-light/70 p-3">
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <span className="text-xs font-semibold uppercase tracking-wide text-post-navy">
                Предварительный расчёт
              </span>
              {source === 'ocr' && (
                <Badge tone="blue">
                  <ScanLine className="mr-1 h-3 w-3" />
                  Подставлено из фото
                </Badge>
              )}
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              <PreviewTile
                label="Предыдущее показание"
                value={prev ? formatNumber(prev.reading_value, 1) : 'нет'}
                hint={prev ? formatPeriod(prev.period) : 'первое показание счётчика'}
              />
              <PreviewTile
                label="Расход за период"
                value={
                  consumption === undefined || consumption < 0
                    ? '—'
                    : `${formatNumber(consumption, 1)} ${unit}`
                }
              />
              <PreviewTile
                label="Стоимость, ориентировочно"
                value={estimatedCost === undefined ? '—' : `≈ ${formatRub(estimatedCost)}`}
                hint={tariff !== undefined ? 'по тарифу прошлого периода' : undefined}
              />
            </div>
          </div>
        )}

        {meterId !== undefined && isPastPeriod && (
          <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950">
            <b>Это прошлый период</b> (последнее показание — {formatPeriod(latest?.period)}). Правка
            записывается в журнал аудита, а при расхождении с прежними данными система создаст инцидент
            для службы безопасности.
          </div>
        )}

        {submitError && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
            {submitError}
          </div>
        )}

        <div className="flex flex-wrap items-center gap-3">
          <Button
            type="submit"
            disabled={!canSubmit}
            loading={createReading.isPending}
            icon={<Save className="h-4 w-4" />}
          >
            Сохранить показание
          </Button>
          <span className="text-xs text-slate-500">
            Изменение записывается в журнал аудита.
          </span>
        </div>
      </form>

      {saved && (
        <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 text-sm">
          <div className="flex items-center gap-2 font-semibold text-emerald-800">
            <CheckCircle2 className="h-4 w-4" />
            Показание сохранено: {labelOf(RESOURCE_LABELS, saved.resource_code)},{' '}
            {formatPeriod(saved.period)}
          </div>
          <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-3">
            <PreviewTile
              label="Расход"
              value={`${formatNumber(saved.consumption, 1)} ${saved.unit ?? ''}`}
            />
            <PreviewTile label="Стоимость по тарифу" value={formatRub(saved.cost_rub)} />
            <PreviewTile
              label="Тариф"
              value={
                saved.consumption > 0
                  ? `${formatNumber(saved.cost_rub / saved.consumption, 2)} ₽ за ${saved.unit ?? 'ед.'}`
                  : '—'
              }
            />
          </div>
          {savedPast && (
            <p className="mt-2 text-xs font-medium text-amber-800">
              Изменён прошлый период: если сработали правила антифрода, инцидент появится в разделе{' '}
              <Link to="/anomalies" className="underline">
                «Аномалии»
              </Link>
              .
            </p>
          )}
          {saved.anomaly_detected && (
            <p className="mt-2 text-xs font-semibold text-rose-700">
              Выявлен аномальный расход.{' '}
              <Link to="/anomalies" className="underline">
                Открыть раздел «Аномалии»
              </Link>
            </p>
          )}
        </div>
      )}
    </Card>
  );
}
