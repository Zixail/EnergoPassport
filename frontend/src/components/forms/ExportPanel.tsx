import { useMemo, useState } from 'react';
import { FileDown } from 'lucide-react';
import { downloadReadingsExport } from '../../api/client';
import { useReadings, useRegions } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { formatPeriod } from '../../lib/format';
import { useRole } from '../../lib/role';
import { Button } from '../ui/Button';
import { Card } from '../ui/Card';
import { OptionSelect } from '../ui/Controls';
import { Field } from '../ui/Field';
import { useToast } from '../ui/Toast';

const FALLBACK_PERIODS = [
  '2025-12',
  '2026-01',
  '2026-02',
  '2026-03',
  '2026-04',
  '2026-05',
  '2026-06',
  '2026-07',
  '2026-08',
  '2026-09',
  '2026-10',
  '2026-11',
];

/** Выгрузка показаний для 1С: Excel из трёх листов или CSV, с отбором по региону и периоду. */
export function ExportPanel() {
  const { can } = useRole();
  const toast = useToast();
  const regions = useRegions();
  const readings = useReadings();
  const [regionId, setRegionId] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const allowed = can('export:readings');
  const wrongRange = Boolean(from && to && from > to);

  const periodOptions = useMemo(() => {
    const set = new Set<string>(FALLBACK_PERIODS);
    for (const r of readings.data ?? []) {
      if (r.period) set.add(r.period);
    }
    return [...set]
      .sort()
      .map((p) => ({ value: p, label: formatPeriod(p) }));
  }, [readings.data]);

  const download = (format: 'xlsx' | 'csv' | 'xml') => {
    downloadReadingsExport({
      format,
      region_id: regionId ? Number(regionId) : undefined,
      period_from: from || undefined,
      period_to: to || undefined,
    }).catch((err: unknown) => toast.error(errorMessage(err, 'Не удалось выгрузить файл')));
  };

  return (
    <Card>
      <div className="flex items-center gap-2.5">
        <FileDown className="h-5 w-5 text-post-blue" />
        <h2 className="text-base font-semibold">Выгрузка для 1С</h2>
      </div>
      <p className="mt-1 text-xs text-slate-500">
        Пакет XML (EnterpriseData 1.16), Excel из трёх листов или CSV с кодами ОКЕИ, тарифами и договорами РСО/ТСО.
      </p>
      <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <Field label="Регион">
            <OptionSelect
              placeholder="Все регионы"
              value={regionId}
              options={(regions.data ?? []).map((r) => ({ value: String(r.id), label: r.name }))}
              onChange={(e) => setRegionId(e.target.value)}
            />
          </Field>
        </div>
        <Field label="Период с">
          <OptionSelect
            placeholder="С начала"
            value={from}
            options={periodOptions}
            onChange={(e) => setFrom(e.target.value)}
          />
        </Field>
        <Field label="Период по" error={wrongRange ? 'Раньше начала периода' : null}>
          <OptionSelect
            placeholder="По текущий"
            value={to}
            options={periodOptions}
            onChange={(e) => setTo(e.target.value)}
          />
        </Field>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" disabled={!allowed || wrongRange} onClick={() => download('xml')}>
          XML (1С EnterpriseData)
        </Button>
        <Button variant="secondary" size="sm" disabled={!allowed || wrongRange} onClick={() => download('xlsx')}>
          Скачать Excel
        </Button>
        <Button variant="secondary" size="sm" disabled={!allowed || wrongRange} onClick={() => download('csv')}>
          Скачать CSV
        </Button>
      </div>
      {!allowed && <p className="mt-2 text-xs text-slate-500">Выгрузка недоступна для выбранной роли.</p>}
    </Card>
  );
}
