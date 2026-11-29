import { useMemo, useState, type ChangeEvent } from 'react';
import { Download, ScanLine, Search } from 'lucide-react';
import type { OcrResult } from '../api/types';
import { ExportPanel } from '../components/forms/ExportPanel';
import { ImportPanel } from '../components/forms/ImportPanel';
import { ReadingForm } from '../components/forms/ReadingForm';
import { PageHeader } from '../components/layout/PageHeader';
import { Badge } from '../components/ui/Badges';
import { Button } from '../components/ui/Button';
import { Card, CardTitle } from '../components/ui/Card';
import { OptionSelect, optionsFromMap } from '../components/ui/Controls';
import { Input } from '../components/ui/Field';
import { EmptyState, ErrorState, Skeleton } from '../components/ui/States';
import { useToast } from '../components/ui/Toast';
import { useOcr, useOffices, useReadings } from '../hooks/queries';
import { useDebounced } from '../hooks/useDebounced';
import { errorMessage } from '../lib/errors';
import { formatDecimal, formatNumber, formatPeriod, formatRub } from '../lib/format';
import { READING_SOURCE_LABELS, RESOURCE_LABELS, labelOf } from '../lib/labels';
import { useRole } from '../lib/role';

const FILE_BUTTON =
  'mt-3 inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-semibold transition';
const PAGE_SIZE = 25;

const OCR_SAMPLES: ReadonlyArray<{ label: string; filename: string; mime: string }> = [
  { label: 'Тепло 183038 (PNG)', filename: '01_teplo_183038_murmansk.png', mime: 'image/png' },
  { label: 'Электро 190013 (PNG)', filename: '02_elektro_190013_spb.png', mime: 'image/png' },
  { label: 'ХВС 354000 (PNG)', filename: '03_hvs_354000_sochi.png', mime: 'image/png' },
  { label: 'Табло счётчика (PNG)', filename: '04_tablo_schetchika_24680.png', mime: 'image/png' },
  { label: 'Пустой кадр (отказ)', filename: '06_pustoy_kadr_bez_pokazaniy.png', mime: 'image/png' },
];

export function ReadingsPage() {
  const { can } = useRole();
  const toast = useToast();
  const offices = useOffices();
  const postalById = useMemo(
    () => new Map((offices.data ?? []).map((o) => [o.id, o.postal_code])),
    [offices.data],
  );
  const ocr = useOcr();
  const [ocrResult, setOcrResult] = useState<OcrResult | null>(null);
  const [prefill, setPrefill] = useState<OcrResult | null>(null);
  const [postalQuery, setPostalQuery] = useState('');
  const [resourceFilter, setResourceFilter] = useState('');
  const [sourceFilter, setSourceFilter] = useState('');
  const [page, setPage] = useState(1);

  const debouncedPostal = useDebounced(postalQuery.trim(), 250);
  const readings = useReadings({
    postal_code: debouncedPostal || undefined,
    resource_code: resourceFilter || undefined,
    limit: 500,
  });

  const canOcr = can('reading:ocr');
  const canCreate = can('reading:create');

  const handleOcrUpload = (event: ChangeEvent<HTMLInputElement>) => {
    const input = event.target;
    const file = input.files?.[0];
    if (!file) {
      return;
    }
    ocr.mutate(file, {
      onSuccess: (result) => setOcrResult(result),
      onError: (err) => toast.error(errorMessage(err, 'Ошибка OCR-распознавания')),
      onSettled: () => {
        input.value = '';
      },
    });
  };

  const handleSampleOcr = async (sample: { filename: string; mime: string }) => {
    try {
      const resp = await fetch(`/sample-receipts/${sample.filename}`);
      if (!resp.ok) {
        throw new Error('Образец не найден');
      }
      const blob = await resp.blob();
      const file = new File([blob], sample.filename, { type: sample.mime });
      ocr.mutate(file, {
        onSuccess: (result) => setOcrResult(result),
        onError: (err) => toast.error(errorMessage(err, 'Ошибка OCR-распознавания')),
      });
    } catch (err) {
      toast.error(errorMessage(err, 'Не удалось загрузить демонстрационный образец'));
    }
  };

  // Свежие показания сверху + фильтрация по индексу ОПС, ресурсу и источнику/аномалиям
  const filteredRows = useMemo(() => {
    const q = postalQuery.trim().toLowerCase();
    return [...(readings.data ?? [])]
      .filter((r) => {
        if (q) {
          const postal = (postalById.get(r.office_id) ?? `#${r.office_id}`).toLowerCase();
          if (!postal.includes(q)) return false;
        }
        if (resourceFilter && r.resource_code !== resourceFilter) return false;
        if (sourceFilter === 'anomaly') return Boolean(r.anomaly_detected);
        if (sourceFilter && r.source !== sourceFilter) return false;
        return true;
      })
      .sort((a, b) => b.period.localeCompare(a.period) || b.id - a.id);
  }, [readings.data, postalById, postalQuery, resourceFilter, sourceFilter]);

  const totalPages = Math.max(1, Math.ceil(filteredRows.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const pageStart = (safePage - 1) * PAGE_SIZE;
  const pageRows = filteredRows.slice(pageStart, pageStart + PAGE_SIZE);

  return (
    <div className="space-y-6">
      <PageHeader onRefresh={() => void readings.refetch()} refreshing={readings.isFetching} />

      {readings.isError && (
        <ErrorState message={errorMessage(readings.error)} onRetry={() => void readings.refetch()} />
      )}

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-5">
        <div className="xl:col-span-3">
          <ReadingForm prefill={prefill} />
        </div>

        <div className="space-y-4 xl:col-span-2">
          <Card>
            <div className="flex items-center gap-2.5">
              <ScanLine className="h-5 w-5 text-post-blue" />
              <h2 className="text-base font-semibold">Фото счётчика или квитанции ЖКХ</h2>
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Загрузите фото: реквизиты распознаются, а вы проверяете их перед сохранением.
            </p>
            <label
              className={`${FILE_BUTTON} bg-post-blue text-white ${
                canOcr ? 'cursor-pointer hover:bg-post-navy' : 'cursor-not-allowed opacity-50'
              }`}
              title={canOcr ? undefined : 'Недоступно для выбранной роли'}
            >
              {ocr.isPending ? 'Распознаём…' : 'Загрузить фото / скан'}
              <input
                type="file"
                accept="image/*,.pdf,.txt"
                capture="environment"
                disabled={!canOcr || ocr.isPending}
                onChange={handleOcrUpload}
                className="hidden"
              />
            </label>

            <div className="mt-3 rounded-xl border border-slate-200/80 bg-post-surface/60 p-2.5">
              <div className="text-[11px] font-medium text-slate-600">
                Тестовые образцы квитанций и счётчиков (проверить в 1 клик или скачать файл):
              </div>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {OCR_SAMPLES.map((s) => (
                  <span
                    key={s.filename}
                    className="inline-flex items-center overflow-hidden rounded-lg border border-slate-200 bg-white text-[11px]"
                  >
                    <button
                      type="button"
                      disabled={!canOcr || ocr.isPending}
                      onClick={() => void handleSampleOcr(s)}
                      className="px-2 py-1 font-medium text-post-black transition hover:bg-post-light disabled:opacity-50"
                    >
                      {s.label}
                    </button>
                    <a
                      href={`/sample-receipts/${s.filename}`}
                      download={s.filename}
                      title={`Скачать ${s.filename}`}
                      className="border-l border-slate-200 px-1.5 py-1 text-slate-500 transition hover:bg-slate-100 hover:text-post-blue"
                    >
                      <Download className="h-3 w-3" />
                    </a>
                  </span>
                ))}
              </div>
            </div>
            {ocrResult && (
              ocrResult.recognized ? (
                <div className="mt-3 rounded-xl bg-post-light p-3 text-xs text-post-navy">
                  <div>
                    Ресурс: <b>{labelOf(RESOURCE_LABELS, ocrResult.resource_code)}</b> · Показание:{' '}
                    <b>{formatDecimal(ocrResult.reading_value, 2)}</b> (уверенность:{' '}
                    {Math.round(ocrResult.confidence * 100)}%)
                  </div>
                  {ocrResult.serial_number && <div>Серийный №: {ocrResult.serial_number}</div>}
                  {ocrResult.period && <div>Период: {formatPeriod(ocrResult.period)}</div>}
                  {canCreate && (
                    <Button
                      size="sm"
                      className="mt-2.5"
                      onClick={() => setPrefill({ ...ocrResult })}
                    >
                      Подставить в форму ввода
                    </Button>
                  )}
                </div>
              ) : (
                <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">
                  <div className="font-semibold">Показание на снимке не распознано</div>
                  <div className="mt-0.5 text-amber-900">
                    {ocrResult.raw_text || 'Не удалось выделить читаемые цифры счётчика.'}{' '}
                    Проверьте чёткость изображения или введите показание вручную.
                  </div>
                </div>
              )
            )}
          </Card>

          <ImportPanel />
          <ExportPanel />
        </div>
      </div>

      <section className="border-t border-post-border pt-6">
        <CardTitle
          hint={
            filteredRows.length > 0
              ? `Всего в выборке: ${formatNumber(filteredRows.length)}`
              : undefined
          }
          actions={
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative w-40">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-post-metal" />
                <Input
                  type="search"
                  value={postalQuery}
                  onChange={(e) => {
                    setPostalQuery(e.target.value);
                    setPage(1);
                  }}
                  placeholder="Индекс ОПС..."
                  className="!py-1.5 pl-8 text-xs"
                />
              </div>
              <div className="w-44">
                <OptionSelect
                  aria-label="Фильтр по ресурсу"
                  placeholder="Все ресурсы"
                  value={resourceFilter}
                  options={optionsFromMap(RESOURCE_LABELS)}
                  onChange={(e) => {
                    setResourceFilter(e.target.value);
                    setPage(1);
                  }}
                  className="!py-1.5 text-xs"
                />
              </div>
              <div className="w-44">
                <OptionSelect
                  aria-label="Фильтр по источнику"
                  placeholder="Все записи"
                  value={sourceFilter}
                  options={[
                    { value: 'anomaly', label: 'Только с аномалиями' },
                    ...optionsFromMap(READING_SOURCE_LABELS),
                  ]}
                  onChange={(e) => {
                    setSourceFilter(e.target.value);
                    setPage(1);
                  }}
                  className="!py-1.5 text-xs"
                />
              </div>
            </div>
          }
        >
          Журнал показаний приборов учёта
        </CardTitle>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
              <tr>
                <th className="py-2 pr-3">ОПС</th>
                <th className="py-2 pr-3">Ресурс</th>
                <th className="py-2 pr-3">Период</th>
                <th className="py-2 pr-3">Показание</th>
                <th className="py-2 pr-3">Расход</th>
                <th className="py-2 pr-3">Стоимость</th>
                <th className="py-2">Источник</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {pageRows.map((r) => (
                <tr key={r.id}>
                  <td className="py-2 pr-3 font-mono text-xs">{postalById.get(r.office_id) ?? `#${r.office_id}`}</td>
                  <td className="py-2 pr-3 font-medium">{labelOf(RESOURCE_LABELS, r.resource_code)}</td>
                  <td className="py-2 pr-3">{formatPeriod(r.period)}</td>
                  <td className="py-2 pr-3 tabular-nums">{formatNumber(r.reading_value, 1)}</td>
                  <td className="py-2 pr-3 tabular-nums">
                    {formatNumber(r.consumption, 1)} {r.unit ?? ''}
                  </td>
                  <td className="py-2 pr-3 font-semibold tabular-nums">{formatRub(r.cost_rub)}</td>
                  <td className="py-2 text-xs">
                    <Badge>{labelOf(READING_SOURCE_LABELS, r.source)}</Badge>
                    {r.anomaly_detected && (
                      <Badge tone="rose" className="ml-1.5">
                        Аномалия
                      </Badge>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {readings.isLoading && (
            <div className="space-y-2 py-3">
              {Array.from({ length: 5 }, (_, i) => (
                <Skeleton key={i} className="h-8" />
              ))}
            </div>
          )}
          {!readings.isLoading && filteredRows.length === 0 && (
            <EmptyState title="Показания по выбранному фильтру не найдены" />
          )}
          {filteredRows.length > PAGE_SIZE && (
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-post-border pt-3 text-xs text-post-metal">
              <span>
                Показаны {pageStart + 1}–{Math.min(pageStart + PAGE_SIZE, filteredRows.length)} из{' '}
                {formatNumber(filteredRows.length)} записей
              </span>
              <div className="flex items-center gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={safePage <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                >
                  Назад
                </Button>
                <span className="tabular-nums text-post-black">
                  Стр. {safePage} из {totalPages}
                </span>
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={safePage >= totalPages}
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                >
                  Вперёд
                </Button>
              </div>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
