import { useState, type ChangeEvent } from 'react';
import { Download, FileSpreadsheet } from 'lucide-react';
import type { ReadingsImportResult } from '../../api/types';
import { useImportReadings, useOffices } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { currentPeriod, nextPeriod } from '../../lib/periods';
import { useRole } from '../../lib/role';
import { Button } from '../ui/Button';
import { Card } from '../ui/Card';
import { useToast } from '../ui/Toast';

/** Колонки, которые понимает бэкенд (POST /readings/import). */
const TEMPLATE_COLUMNS = [
  'postal_code',
  'resource_code',
  'period',
  'reading_value',
  'night_share_pct',
  'outdoor_temp_c',
];

function downloadTemplate(postalCode: string) {
  const period = nextPeriod(currentPeriod());
  const rows = ['electricity', 'heat', 'cold_water'].map((resource) =>
    [postalCode, resource, period, '', resource === 'electricity' ? '20' : '', ''].join(';'),
  );
  // BOM, чтобы Excel открыл файл в UTF-8; разделитель «;» принят в русской локали
  const csv = `﻿${[TEMPLATE_COLUMNS.join(';'), ...rows].join('\r\n')}\r\n`;
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'shablon_pokazaniy.csv';
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

/** Пакетный импорт показаний с шаблоном и построчным отчётом об ошибках. */
export function ImportPanel() {
  const { can } = useRole();
  const toast = useToast();
  const offices = useOffices();
  const importer = useImportReadings();
  const [result, setResult] = useState<ReadingsImportResult | null>(null);
  const [fileName, setFileName] = useState('');
  const canImport = can('reading:import');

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
        <h2 className="text-base font-semibold">Пакетный импорт CSV / Excel</h2>
      </div>
      <p className="mt-1 text-xs text-slate-500">
        Стоимость считается по тарифам региона. Счётчик находится по индексу ОПС и ресурсу или по
        серийному номеру (колонка serial_number).
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        <label
          className={`inline-flex items-center gap-2 rounded-lg border border-post-blue bg-white px-4 py-2 text-xs font-semibold text-post-blue transition ${
            canImport ? 'cursor-pointer hover:bg-post-light' : 'cursor-not-allowed opacity-50'
          }`}
          title={canImport ? undefined : 'Недоступно для выбранной роли'}
        >
          {importer.isPending ? 'Загружаем…' : 'Выбрать CSV / XLSX'}
          <input
            type="file"
            accept=".csv,.xlsx"
            disabled={!canImport || importer.isPending}
            onChange={handleImport}
            className="hidden"
          />
        </label>
        <Button
          variant="ghost"
          size="sm"
          icon={<Download className="h-3.5 w-3.5" />}
          onClick={() => downloadTemplate(offices.data?.[0]?.postal_code ?? '101001')}
        >
          Скачать шаблон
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
