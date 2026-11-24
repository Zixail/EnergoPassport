import { useMemo, useState, type ChangeEvent } from 'react';
import { FileSpreadsheet, ScanLine } from 'lucide-react';
import type { OcrResult } from '../api/types';
import { ReadingForm } from '../components/forms/ReadingForm';
import { PageHeader } from '../components/layout/PageHeader';
import { Badge } from '../components/ui/Badges';
import { Button } from '../components/ui/Button';
import { Card, CardTitle } from '../components/ui/Card';
import { EmptyState, ErrorState, Skeleton } from '../components/ui/States';
import { useToast } from '../components/ui/Toast';
import { useImportReadings, useOcr, useReadings } from '../hooks/queries';
import { errorMessage } from '../lib/errors';
import { formatNumber, formatPeriod, formatRub } from '../lib/format';
import { READING_SOURCE_LABELS, RESOURCE_LABELS, labelOf } from '../lib/labels';
import { useRole } from '../lib/role';

const FILE_BUTTON =
  'mt-3 inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-semibold transition';

export function ReadingsPage() {
  const { can } = useRole();
  const toast = useToast();
  const readings = useReadings();
  const ocr = useOcr();
  const importer = useImportReadings();
  const [ocrResult, setOcrResult] = useState<OcrResult | null>(null);
  const [prefill, setPrefill] = useState<OcrResult | null>(null);
  const [importStatus, setImportStatus] = useState<string | null>(null);

  const canOcr = can('reading:ocr');
  const canImport = can('reading:import');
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

  const handleImport = (event: ChangeEvent<HTMLInputElement>) => {
    const input = event.target;
    const file = input.files?.[0];
    if (!file) {
      return;
    }
    importer.mutate(file, {
      onSuccess: (result) => {
        setImportStatus(
          `Импортировано строк: ${result.imported_rows}, пропущено: ${result.skipped_rows}`,
        );
        toast.success('Файл обработан, показания обновлены');
      },
      onError: (err) => toast.error(errorMessage(err, 'Ошибка импорта файла')),
      onSettled: () => {
        input.value = '';
      },
    });
  };

  // Свежие показания сверху: только что сохранённая запись сразу видна в журнале
  const rows = useMemo(
    () =>
      [...(readings.data ?? [])].sort(
        (a, b) => b.period.localeCompare(a.period) || b.id - a.id,
      ),
    [readings.data],
  );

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
                accept="image/*,.pdf"
                capture="environment"
                disabled={!canOcr || ocr.isPending}
                onChange={handleOcrUpload}
                className="hidden"
              />
            </label>
            {ocrResult && (
              <div className="mt-3 rounded-xl bg-post-light p-3 text-xs text-post-navy">
                <div>
                  Ресурс: <b>{labelOf(RESOURCE_LABELS, ocrResult.resource_code)}</b> • Показание:{' '}
                  <b>{ocrResult.reading_value}</b> (уверенность:{' '}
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
            )}
          </Card>

          <Card>
            <div className="flex items-center gap-2.5">
              <FileSpreadsheet className="h-5 w-5 text-emerald-700" />
              <h2 className="text-base font-semibold">Пакетный импорт CSV / Excel</h2>
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Стоимость рассчитывается автоматически по тарифам региона.
            </p>
            <label
              className={`${FILE_BUTTON} border border-post-blue bg-white text-post-blue ${
                canImport ? 'cursor-pointer hover:bg-post-light' : 'cursor-not-allowed opacity-50'
              }`}
              title={canImport ? undefined : 'Недоступно для выбранной роли'}
            >
              {importer.isPending ? 'Загружаем…' : 'Выбрать CSV / XLSX'}
              <input
                type="file"
                accept=".csv,.xlsx,.xls"
                disabled={!canImport || importer.isPending}
                onChange={handleImport}
                className="hidden"
              />
            </label>
            {importStatus && (
              <div className="mt-3 rounded-xl bg-emerald-50 p-3 text-xs text-emerald-800">
                {importStatus}
              </div>
            )}
          </Card>
        </div>
      </div>

      <Card>
        <CardTitle>Журнал показаний приборов учёта</CardTitle>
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
              {rows.slice(0, 25).map((r) => (
                <tr key={r.id}>
                  <td className="py-2 pr-3 font-mono text-xs">#{r.office_id}</td>
                  <td className="py-2 pr-3 font-medium">{labelOf(RESOURCE_LABELS, r.resource_code)}</td>
                  <td className="py-2 pr-3">{formatPeriod(r.period)}</td>
                  <td className="py-2 pr-3">{formatNumber(r.reading_value, 1)}</td>
                  <td className="py-2 pr-3">
                    {formatNumber(r.consumption, 1)} {r.unit ?? ''}
                  </td>
                  <td className="py-2 pr-3 font-semibold">{formatRub(r.cost_rub)}</td>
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
          {!readings.isLoading && rows.length === 0 && <EmptyState title="Показания пока отсутствуют" />}
          {rows.length > 25 && (
            <p className="pt-3 text-xs text-slate-400">Показаны последние 25 из {rows.length} записей.</p>
          )}
        </div>
      </Card>
    </div>
  );
}
