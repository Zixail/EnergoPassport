import { useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { useBenchmark, useOffice } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { formatDate, formatNumber } from '../../lib/format';
import {
  EQUIPMENT_CATEGORY_LABELS,
  EQUIPMENT_CONDITION_LABELS,
  HEATING_SOURCE_LABELS,
  RESOURCE_LABELS,
  WALL_MATERIAL_LABELS,
  WINDOW_TYPE_LABELS,
  labelOf,
} from '../../lib/labels';
import { EfficiencyBadge } from '../ui/Badges';
import { Card } from '../ui/Card';
import { ErrorState, Skeleton } from '../ui/States';
import { Pencil, Plus } from 'lucide-react';
import { useRole } from '../../lib/role';
import { EquipmentFormModal } from '../forms/EquipmentFormModal';
import { OfficeFormModal } from '../forms/OfficeFormModal';
import { Button } from '../ui/Button';

type TabKey = 'building' | 'equipment' | 'meters' | 'twins' | 'maintenance' | 'custom';

const TABS: ReadonlyArray<readonly [TabKey, string]> = [
  ['building', 'Здание и теплоконтур'],
  ['equipment', 'Оборудование и теплоотдача'],
  ['meters', 'Счётчики и показания'],
  ['twins', 'Сравнение с «близнецами»'],
  ['maintenance', 'Журнал ТО и уборок'],
  ['custom', 'Кастомные поля'],
];

function InfoTile({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="rounded-xl bg-post-warm p-3">
      <div className="text-[11px] text-slate-500">{label}</div>
      <div className="mt-0.5 text-sm font-semibold">{children}</div>
    </div>
  );
}

/** Цифровой паспорт отделения: здание, оборудование, счётчики, сравнение с «близнецами». */
export function OfficePassport({ officeId }: { officeId: number }) {
  const [tab, setTab] = useState<TabKey>('building');
  const officeQuery = useOffice(officeId);
  const benchmarkQuery = useBenchmark(officeId);
  const { can } = useRole();
  const [editOpen, setEditOpen] = useState(false);
  const [equipmentOpen, setEquipmentOpen] = useState(false);
  const office = officeQuery.data;
  const benchmark = benchmarkQuery.data;

  if (officeQuery.isLoading) {
    return (
      <Card className="space-y-4">
        <Skeleton className="h-14" />
        <Skeleton className="h-8" />
        <Skeleton className="h-40" />
      </Card>
    );
  }

  if (officeQuery.isError || !office) {
    return (
      <ErrorState
        title="Не удалось загрузить паспорт отделения"
        message={errorMessage(officeQuery.error)}
        onRetry={() => void officeQuery.refetch()}
      />
    );
  }

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 pb-4">
        <div>
          <span className="text-xs font-semibold uppercase tracking-wide text-post-blue">
            Цифровой энергопаспорт объекта
          </span>
          <h2 className="text-lg font-bold text-slate-900">
            ОПС {office.postal_code} • {office.name}
          </h2>
          <p className="text-xs text-slate-500">
            {office.region_name} • {office.address}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {can('office:edit') && (
            <Button
              variant="secondary"
              size="sm"
              icon={<Pencil className="h-3.5 w-3.5" />}
              onClick={() => setEditOpen(true)}
            >
              Редактировать
            </Button>
          )}
          <EfficiencyBadge value={office.efficiency_class} prefix="Энергокласс" large />
        </div>
      </div>

      <div className="flex flex-wrap gap-1.5 border-b border-slate-200 pb-3">
        {TABS.map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className={`rounded-lg px-2.5 py-1.5 text-xs font-semibold transition ${
              tab === key
                ? 'bg-post-blue text-white'
                : 'bg-post-surface text-slate-600 hover:bg-post-light hover:text-post-navy'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === 'building' && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          <InfoTile label="Стены и окна">
            {labelOf(WALL_MATERIAL_LABELS, office.wall_material)} •{' '}
            {labelOf(WINDOW_TYPE_LABELS, office.window_type)}
          </InfoTile>
          <InfoTile label="Площадь / потолки">
            {office.area_sqm} м² • {office.ceiling_height_m ?? 3} м
          </InfoTile>
          <InfoTile label="Источник тепла">
            {labelOf(HEATING_SOURCE_LABELS, office.heating_source)}
          </InfoTile>
          <InfoTile label="Погодоавтоматика">
            {office.has_weather_automation ? 'Установлена' : 'Нет'}
          </InfoTile>
          <InfoTile label="Посетителей / мес">{formatNumber(office.monthly_visitors)}</InfoTile>
          <InfoTile label="Ответственный">{office.responsible_name ?? 'Не указан'}</InfoTile>
        </div>
      )}

      {tab === 'equipment' && (
        <div className="rounded-xl border border-slate-200 p-3.5">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-semibold uppercase text-slate-500">
              Оборудование ({office.equipment?.length ?? 0})
            </span>
            <span className="font-semibold text-post-blue">
              Суммарная теплоотдача: {office.internal_heat_gain_kw ?? 0} кВт
            </span>
          </div>
          <ul className="divide-y divide-slate-100 text-xs">
            {(office.equipment ?? []).map((eq) => (
              <li key={eq.id} className="flex flex-wrap justify-between gap-x-3 py-2">
                <span>
                  <b>{eq.name}</b> ({labelOf(EQUIPMENT_CATEGORY_LABELS, eq.category)}) ×{' '}
                  {eq.quantity} шт.
                </span>
                <span className="font-mono text-slate-600">
                  {eq.power_kw} кВт • {labelOf(EQUIPMENT_CONDITION_LABELS, eq.condition_status ?? 'ok')}
                </span>
              </li>
            ))}
          </ul>
          {(office.equipment ?? []).length === 0 && (
            <p className="py-3 text-center text-slate-400">Оборудование в паспорте не указано</p>
          )}
          {can('equipment:add') && (
            <div className="mt-3">
              <Button
                variant="secondary"
                size="sm"
                icon={<Plus className="h-3.5 w-3.5" />}
                onClick={() => setEquipmentOpen(true)}
              >
                Добавить оборудование
              </Button>
            </div>
          )}
        </div>
      )}

      {tab === 'meters' && (
        <div className="rounded-xl border border-slate-200 p-3.5">
          <h3 className="text-xs font-semibold uppercase text-slate-500">
            Приборы учёта ({office.meters?.length ?? 0})
          </h3>
          <ul className="mt-2 divide-y divide-slate-100 text-xs">
            {(office.meters ?? []).map((m) => (
              <li key={m.id} className="flex flex-wrap justify-between gap-x-3 py-2">
                <span>
                  <b>{m.resource_name}</b> • № {m.serial_number}
                </span>
                <span className="text-slate-600">
                  поверка до: {formatDate(m.next_verification_date)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {tab === 'twins' && (
        <div className="rounded-xl border border-slate-200 p-3.5 text-xs">
          {benchmark ? (
            <div className="space-y-2.5">
              <div className="font-semibold text-post-navy">Когорта: {benchmark.cohort_description}</div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {benchmark.metrics_comparison.map((mc, idx) => (
                  <div key={idx} className="rounded-lg bg-post-surface p-2.5">
                    <div className="font-semibold uppercase text-slate-600">
                      {labelOf(RESOURCE_LABELS, mc.resource_code)}
                    </div>
                    <div className="mt-1">
                      Факт: <b>{mc.actual_per_sqm}</b> vs медиана: <b>{mc.cohort_median_per_sqm}</b> (
                      {mc.diff_pct}%)
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <div className="py-4 text-center text-slate-400">
              {benchmarkQuery.isLoading
                ? 'Загрузка когортного сравнения…'
                : 'Данные когортного сравнения недоступны'}
            </div>
          )}
        </div>
      )}

      {tab === 'maintenance' && (
        <div className="rounded-xl border border-slate-200 p-3.5 text-xs text-slate-600">
          Работы, уборки и поверки отделения ведутся в разделе{' '}
          <Link to="/maintenance" className="font-semibold text-post-blue hover:underline">
            «5. Календарь ТО, уборок и поверок»
          </Link>
          .
        </div>
      )}

      {tab === 'custom' && (
        <div className="rounded-xl border border-slate-200 p-3.5 text-xs">
          <div className="font-semibold uppercase text-slate-500">
            Пользовательские поля (JSONB / No-Code)
          </div>
          <pre className="mt-2 overflow-x-auto rounded-lg bg-slate-50 p-2.5 text-[11px] text-slate-700">
            {JSON.stringify(office.custom_fields ?? {}, null, 2)}
          </pre>
        </div>
      )}

      {editOpen && <OfficeFormModal office={office} onClose={() => setEditOpen(false)} />}
      {equipmentOpen && (
        <EquipmentFormModal
          officeId={office.id}
          postalCode={office.postal_code}
          onClose={() => setEquipmentOpen(false)}
        />
      )}
    </Card>
  );
}
