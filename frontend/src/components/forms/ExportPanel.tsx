import { useState } from 'react';
import { FileDown } from 'lucide-react';
import { downloadReadingsExport } from '../../api/client';
import { useRegions } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { useRole } from '../../lib/role';
import { Button } from '../ui/Button';
import { Card } from '../ui/Card';
import { OptionSelect } from '../ui/Controls';
import { Field, Input } from '../ui/Field';
import { useToast } from '../ui/Toast';

/** Выгрузка показаний для 1С: Excel из трёх листов или CSV, с отбором по региону и периоду. */
export function ExportPanel() {
  const { can } = useRole();
  const toast = useToast();
  const regions = useRegions();
  const [regionId, setRegionId] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const allowed = can('export:readings');
  const wrongRange = Boolean(from && to && from > to);

  const download = (format: 'xlsx' | 'csv') => {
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
        В Excel три листа: показания, сводка по регионам и аномалии с эффектом.
      </p>
      <div className="mt-3 grid grid-cols-2 gap-3">
        <div className="col-span-2">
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
          <Input type="month" value={from} onChange={(e) => setFrom(e.target.value)} />
        </Field>
        <Field label="Период по" error={wrongRange ? 'Раньше начала периода' : null}>
          <Input type="month" value={to} onChange={(e) => setTo(e.target.value)} />
        </Field>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" disabled={!allowed || wrongRange} onClick={() => download('xlsx')}>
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
