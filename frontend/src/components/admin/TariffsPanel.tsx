import { useMemo, useState, type FormEvent } from 'react';
import { Pencil, Plus, Wallet } from 'lucide-react';
import type { Tariff } from '../../api/types';
import {
  useCreateTariff,
  useDictionaries,
  useRegions,
  useTariffs,
  useUpdateTariff,
} from '../../hooks/queries';
import { todayIso } from '../../lib/dates';
import { errorMessage } from '../../lib/errors';
import { formatDate, formatNumber } from '../../lib/format';
import { useRole } from '../../lib/role';
import { Badge } from '../ui/Badges';
import { Button } from '../ui/Button';
import { Card } from '../ui/Card';
import { OptionSelect } from '../ui/Controls';
import { Field, Input } from '../ui/Field';
import { Modal } from '../ui/Modal';
import { EmptyState, ErrorState, Skeleton } from '../ui/States';
import { useToast } from '../ui/Toast';

function parsePrice(text: string): number | undefined {
  const value = Number(text.trim().replace(',', '.'));
  return text.trim() === '' || Number.isNaN(value) ? undefined : value;
}

/** Окно добавления нового тарифа или правки существующего. */
function TariffModal({
  tariff,
  defaultRegionId,
  onClose,
}: {
  tariff?: Tariff;
  defaultRegionId?: number;
  onClose: () => void;
}) {
  const toast = useToast();
  const regions = useRegions();
  const dictionaries = useDictionaries();
  const create = useCreateTariff();
  const update = useUpdateTariff();

  const [regionId, setRegionId] = useState(String(tariff?.region_id ?? defaultRegionId ?? ''));
  const [resourceId, setResourceId] = useState(String(tariff?.resource_type_id ?? ''));
  const [price, setPrice] = useState(tariff ? String(tariff.price_per_unit_rub) : '');
  const [night, setNight] = useState(tariff?.night_price_rub != null ? String(tariff.night_price_rub) : '');
  const [validFrom, setValidFrom] = useState(tariff?.valid_from ?? todayIso());
  const [showErrors, setShowErrors] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const priceValue = parsePrice(price);
  const nightValue = parsePrice(night);
  const errors = {
    region: regionId ? undefined : 'Выберите регион',
    resource: resourceId ? undefined : 'Выберите ресурс',
    price: priceValue !== undefined && priceValue > 0 ? undefined : 'Цена больше 0',
    night: night.trim() === '' || (nightValue !== undefined && nightValue >= 0) ? undefined : 'Не меньше 0',
    date: /^\d{4}-\d{2}-\d{2}$/.test(validFrom) ? undefined : 'Укажите дату',
  };
  const err = (key: keyof typeof errors) => (showErrors ? errors[key] : undefined);
  const pending = create.isPending || update.isPending;

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    setSubmitError(null);
    if (Object.values(errors).some(Boolean)) {
      setShowErrors(true);
      return;
    }
    const values = {
      price_per_unit_rub: priceValue as number,
      night_price_rub: nightValue ?? null,
      valid_from: validFrom,
    };
    const options = {
      onSuccess: () => {
        toast.success(tariff ? 'Тариф изменён' : 'Тариф добавлен');
        onClose();
      },
      onError: (e: unknown) => setSubmitError(errorMessage(e, 'Не удалось сохранить тариф')),
    };
    if (tariff) {
      update.mutate({ tariffId: tariff.id, payload: values }, options);
    } else {
      create.mutate(
        { ...values, region_id: Number(regionId), resource_type_id: Number(resourceId) },
        options,
      );
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      title={tariff ? 'Изменить тариф' : 'Новый тариф'}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Отмена
          </Button>
          <Button type="submit" form="tariff-form" loading={pending}>
            Сохранить
          </Button>
        </>
      }
    >
      <form id="tariff-form" onSubmit={handleSubmit} className="space-y-4" noValidate>
        {submitError && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
            {submitError}
          </div>
        )}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Регион" required error={err('region')}>
            <OptionSelect
              disabled={Boolean(tariff)}
              placeholder="Выберите регион"
              value={regionId}
              options={(regions.data ?? []).map((r) => ({ value: String(r.id), label: r.name }))}
              onChange={(e) => setRegionId(e.target.value)}
            />
          </Field>
          <Field label="Ресурс" required error={err('resource')}>
            <OptionSelect
              disabled={Boolean(tariff)}
              placeholder="Выберите ресурс"
              value={resourceId}
              options={(dictionaries.data?.resource_types ?? [])
                .filter((rt) => rt.id !== undefined)
                .map((rt) => ({ value: String(rt.id), label: `${rt.name} (${rt.unit})` }))}
              onChange={(e) => setResourceId(e.target.value)}
            />
          </Field>
          <Field label="Цена за единицу, ₽" required error={err('price')}>
            <Input inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} />
          </Field>
          <Field label="Ночная цена, ₽" hint="Пусто, если ночного тарифа нет" error={err('night')}>
            <Input inputMode="decimal" value={night} onChange={(e) => setNight(e.target.value)} />
          </Field>
          <Field label="Действует с" required error={err('date')}>
            <Input type="date" value={validFrom} onChange={(e) => setValidFrom(e.target.value)} />
          </Field>
        </div>
      </form>
    </Modal>
  );
}

function shortTariffResource(name: string): string {
  return name
    .replace('Холодное водоснабжение (ХВС)', 'Холодная вода (ХВС)')
    .replace('Горячее водоснабжение (ГВС)', 'Горячая вода (ГВС)')
    .replace('Тепловая энергия (отопление)', 'Тепловая энергия');
}
export function TariffsPanel() {
  const { can } = useRole();
  const canRead = can('tariff:read');
  const canManage = can('tariff:manage');
  const tariffs = useTariffs(canRead);
  const [regionId, setRegionId] = useState('');
  const [editing, setEditing] = useState<Tariff | 'new' | null>(null);

  const all = useMemo(() => tariffs.data ?? [], [tariffs.data]);
  const regionOptions = useMemo(
    () =>
      [...new Map(all.map((t) => [t.region_id, t.region_name])).entries()].map(([id, name]) => ({
        value: String(id),
        label: name,
      })),
    [all],
  );
  const selectedRegion = regionId || regionOptions[0]?.value || '';
  const rows = all
    .filter((t) => String(t.region_id) === selectedRegion)
    .sort((a, b) => a.resource_type_id - b.resource_type_id || b.valid_from.localeCompare(a.valid_from));

  // Действующий тариф ресурса — самый поздний из уже вступивших в силу
  const today = todayIso();
  const currentIds = new Set<number>();
  const seen = new Set<number>();
  for (const t of rows) {
    if (t.valid_from <= today && !seen.has(t.resource_type_id)) {
      seen.add(t.resource_type_id);
      currentIds.add(t.id);
    }
  }

  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Wallet className="h-5 w-5 text-post-blue" />
          <h2 className="text-base font-semibold">Тарифы регионов</h2>
        </div>
        {canManage && (
          <Button size="sm" icon={<Plus className="h-4 w-4" />} onClick={() => setEditing('new')}>
            Добавить тариф
          </Button>
        )}
      </div>
      <p className="mt-1 text-xs text-slate-500">
        По ним считается стоимость показаний. История сохраняется, изменения видны в журнале аудита.
      </p>

      {!canRead && (
        <p className="mt-3 rounded-lg bg-post-light px-3 py-2 text-xs text-post-navy">
          Тарифы доступны ролям «Администратор», «Служба эксплуатации / СБ / ИТ» и «Региональный
          менеджер». Переключите роль в шапке.
        </p>
      )}

      {tariffs.isError && (
        <div className="mt-3">
          <ErrorState message={errorMessage(tariffs.error)} onRetry={() => void tariffs.refetch()} />
        </div>
      )}
      {tariffs.isLoading && <Skeleton className="mt-3 h-40" />}

      {canRead && tariffs.isSuccess && (
        <>
          <div className="mt-3 sm:w-72">
            <OptionSelect
              aria-label="Регион тарифов"
              value={selectedRegion}
              options={regionOptions}
              onChange={(e) => setRegionId(e.target.value)}
              className="!py-1.5 text-xs"
            />
          </div>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 uppercase text-slate-500">
                <tr>
                  <th className="py-2 pr-3">Ресурс</th>
                  <th className="py-2 pr-3">Цена</th>
                  <th className="py-2 pr-3">Ночь</th>
                  <th className="py-2 pr-2">Действует с</th>
                  {canManage && <th className="w-10 py-2 text-right">Изм.</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rows.map((t) => (
                  <tr key={t.id}>
                    <td className="whitespace-nowrap py-2.5 pr-3 font-medium">{shortTariffResource(t.resource_name)}</td>
                    <td className="whitespace-nowrap py-2.5 pr-3 font-semibold tabular-nums">
                      {formatNumber(t.price_per_unit_rub, 2)}{'\u00A0'}₽/{t.unit}
                    </td>
                    <td className="whitespace-nowrap py-2.5 pr-3 tabular-nums">
                      {t.night_price_rub == null ? '—' : `${formatNumber(t.night_price_rub, 2)}\u00A0₽/${t.unit}`}
                    </td>
                    <td className="whitespace-nowrap py-2.5 pr-2 tabular-nums">
                      {formatDate(t.valid_from)}
                      {currentIds.has(t.id) && (
                        <Badge tone="green" className="ml-1.5">
                          действует
                        </Badge>
                      )}
                    </td>
                    {canManage && (
                      <td className="py-1 text-right">
                        <Button
                          variant="ghost"
                          size="sm"
                          aria-label={`Изменить тариф: ${t.resource_name}`}
                          icon={<Pencil className="h-3.5 w-3.5" />}
                          onClick={() => setEditing(t)}
                        />
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {rows.length === 0 && <EmptyState title="Тарифы для региона не заданы" />}
        </>
      )}

      {editing && (
        <TariffModal
          tariff={editing === 'new' ? undefined : editing}
          defaultRegionId={selectedRegion ? Number(selectedRegion) : undefined}
          onClose={() => setEditing(null)}
        />
      )}
    </Card>
  );
}
