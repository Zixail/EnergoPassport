import { useState, type ChangeEvent } from 'react';
import { Download, FileSpreadsheet } from 'lucide-react';
import { downloadImportTemplate } from '../../api/client';
import type { ReadingsImportResult } from '../../api/types';
import { useImportReadings } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { useRole } from '../../lib/role';
import { Button } from '../ui/Button';
import { Card } from '../ui/Card';
import { useToast } from '../ui/Toast';

/** Пакетный импорт показаний с шаблоном и построчным отчётом об ошибках. */
export function ImportPanel() {
  const { can } = useRole();
  const toast = useToast();
  const importer = useImportReadings();
  const [result, setResult] = useState<ReadingsImportResult | null>(null);
  const [fileName, setFileName] = useState('');
  const canImport = can('reading:import');

  const getTemplate = (format: 'xlsx' | 'csv') => {
    downloadImportTemplate(format).catch((err: unknown) =>
      toast.error(errorMessage(err, 'Не удалось скачать шаблон')),
    );
  };

  const handleImport = (event: ChangeEvent<HTMLInputElement>) => {
    const input = event.target;
    const file = input.files?.[0];
    if (!file) return;
    setResult(null);
    setFileName(file.name);
    importer.mutate(file, {
      onSuccess: (data) => {
        setResult(data);
        if (data.imported_rows > 0) {
          toast.success(`Загружено строк: ${data.imported_rows}`);
        } else {
          toast.error('Ни одна строка не загружена — смотрите отчёт');
        }
      },
      onError: (err) => toast.error(errorMessage(err, 'Ошибка импорта файла')),
      onSettled: () => {
        input.value = '';
      },
    });
  };

  return (
    <Card>
      <div className="flex items-center gap-2.5">
        <FileSpreadsheet className="h-5 w-5 text-emerald-700" />
        <h2 className="text-base font-semibold">Импорт из 1С / Excel / CSV</h2>
      </div>
      <p className="mt-1 text-xs text-slate-500">
        Поддерживаются пакеты XML (1С EnterpriseData), CSV (UTF-8 / Windows-1251) и Excel (.xlsx) с русскими или системными заголовками.
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <label
          className={`inline-flex items-center gap-2 whitespace-nowrap rounded-lg border border-post-blue bg-white px-4 py-2 text-xs font-semibold text-post-blue transition ${
            canImport ? 'cursor-pointer hover:bg-post-light' : 'cursor-not-allowed opacity-50'
          }`}
          title={canImport ? undefined : 'Недоступно для выбранной роли'}
        >
          {importer.isPending ? 'Загружаем…' : 'Выбрать XML / CSV / XLSX'}
          <input
            type="file"
            accept=".csv,.xlsx,.xml"
            disabled={!canImport || importer.isPending}
            onChange={handleImport}
            className="hidden"
          />
        </label>
        <Button
          variant="ghost"
          size="sm"
          className="whitespace-nowrap"
          disabled={!canImport}
          icon={<Download className="h-3.5 w-3.5" />}
          onClick={() => getTemplate('xlsx')}
        >
          Шаблон .xlsx
        </Button>
        <Button
          variant="ghost"
          size="sm"
          className="whitespace-nowrap"
          disabled={!canImport}
          onClick={() => getTemplate('csv')}
        >
          Шаблон .csv
        </Button>
      </div>

      {result && (
        <div className="mt-3 rounded-xl border border-slate-200 bg-post-surface p-3 text-xs">
          <div className="font-semibold text-slate-800">Отчёт по файлу «{fileName}»</div>
          <div className="mt-1 flex flex-wrap gap-3">
            <span className="font-semibold text-emerald-700">Загружено: {result.imported_rows}</span>
            <span className={result.skipped_rows ? 'font-semibold text-rose-700' : 'text-slate-500'}>
              Пропущено: {result.skipped_rows}
            </span>
          </div>
          {result.errors.length > 0 && (
            <ul className="mt-2 max-h-40 list-disc space-y-1 overflow-y-auto pl-4 text-rose-800">
              {result.errors.map((message, index) => (
                <li key={index} className="break-words">
                  {message}
                </li>
              ))}
            </ul>
          )}
          {result.skipped_rows > result.errors.length && (
            <p className="mt-1 text-slate-500">Показаны первые {result.errors.length} ошибок.</p>
          )}
        </div>
      )}
    </Card>
  );
}
