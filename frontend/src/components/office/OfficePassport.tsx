import { useState, type ReactNode } from 'react';
import { useBenchmark, useOffice } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { cleanDisplayText, formatDate, formatNumber } from '../../lib/format';
import {
  EQUIPMENT_CATEGORY_LABELS,
  EQUIPMENT_CONDITION_LABELS,
  HEATING_SOURCE_LABELS,
  OWNERSHIP_LABELS,
  WALL_MATERIAL_LABELS,
  WINDOW_TYPE_LABELS,
  labelOf,
} from '../../lib/labels';
import { Badge, EfficiencyBadge } from '../ui/Badges';
import { Card } from '../ui/Card';
import { ErrorState, Skeleton } from '../ui/States';
import { Bot, Pencil, Plus } from 'lucide-react';
import { useAskAi } from '../ai/AiContext';
import { FloorPlan } from './FloorPlan';
import { TwinAnalytics } from './TwinAnalytics';
import { useRole } from '../../lib/role';
import { EquipmentFormModal } from '../forms/EquipmentFormModal';
import { OfficeFormModal } from '../forms/OfficeFormModal';
import { Button } from '../ui/Button';
import { LightDot } from '../ui/Score';
import { COMPLETENESS_MIN } from '../../lib/score';
import { CustomFieldsView } from './CustomFieldsView';
import { EfficiencyLevels } from './EfficiencyLevels';
import { OfficeTasks } from './OfficeTasks';

type TabKey = 'building' | 'plan' | 'equipment' | 'meters' | 'twins' | 'maintenance' | 'custom';

const TABS: ReadonlyArray<readonly [TabKey, string]> = [
  ['building', 'Контур и ТСО'],
  ['plan', 'План зон'],
  ['equipment', 'Оборудование'],
  ['meters', 'Счётчики'],
  ['twins', 'Близнецы и ГСОП'],
  ['maintenance', 'Работы АХД'],
  ['custom', 'Доп. поля'],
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
  const { can, inScope } = useRole();
  const askAi = useAskAi();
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

  const editable = inScope(office);
  const completeness = office.passport_completeness_pct;
  const lowCompleteness = completeness !== undefined && completeness < COMPLETENESS_MIN;

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 pb-4">
        <div>
          <span className="text-xs font-semibold uppercase tracking-wide text-post-blue">
            Цифровой энергопаспорт объекта
          </span>
          <h2 className="text-lg font-bold text-slate-900">{office.name}</h2>
          <p className="text-xs text-slate-500">
            {office.ufps_name ?? office.region_name} • {cleanDisplayText(office.address)}
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {office.ownership_type && (
              <Badge tone="blue">{labelOf(OWNERSHIP_LABELS, office.ownership_type)}</Badge>
            )}
            {completeness !== undefined && (
              <Badge tone={lowCompleteness ? 'amber' : 'green'}>
                Паспорт заполнен на {formatNumber(completeness, 0)}%
              </Badge>
            )}
            {office.efficiency_score !== undefined && (
              <Badge className="gap-1.5">
                <LightDot score={office.efficiency_score} />
                Индекс {formatNumber(office.efficiency_score, 0)} из 100
              </Badge>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="ghost"
            size="sm"
            icon={<Bot className="h-3.5 w-3.5" />}
            onClick={() =>
              askAi(`Проанализируй ОПС ${office.postal_code}: где перерасход и какие меры нужны?`, office.id)
            }
          >
            Спросить ИИ
          </Button>
          {can('office:edit') && editable && (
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

      {lowCompleteness && (
        <p className="rounded-xl border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950">
          Паспорт заполнен меньше чем на {COMPLETENESS_MIN}%: норма расхода рассчитывается менее
          достоверно. Дозаполните карточку.
        </p>
      )}

      <div className="flex flex-wrap gap-1 border-b border-post-border pb-2">
        {TABS.map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className={`rounded-[10px] px-3 py-1.5 text-xs font-medium transition ${
              tab === key
                ? 'bg-post-light font-bold text-post-navy'
                : 'text-post-metal hover:bg-post-surface hover:text-post-black'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === 'building' && (
        <div className="space-y-4">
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
          <InfoTile label="Ответственный">
            {cleanDisplayText(office.responsible_name) || 'Не указан'}
          </InfoTile>
          <InfoTile label="Размещение">
            {labelOf(OWNERSHIP_LABELS, office.ownership_type, 'Не указано')}
          </InfoTile>
          <InfoTile label="Поставщик тепла (ТСО)">{office.tso_name || 'Не указан'}</InfoTile>
          <InfoTile label="Договор ТСО">{office.tso_contract_number || 'Не указан'}</InfoTile>
          <InfoTile label="График подачи / обратки">
            {office.tso_temp_schedule ? `${office.tso_temp_schedule} °C` : 'Не указан'}
          </InfoTile>
        </div>
        <EfficiencyLevels office={office} />
        </div>
      )}

      {tab === 'plan' && <FloorPlan office={office} />}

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
          {can('equipment:add') && editable && (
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
        <div className="rounded-xl border border-slate-200 p-3.5">
          {benchmark ? (
            <TwinAnalytics office={office} benchmark={benchmark} />
          ) : (
            <div className="py-4 text-center text-xs text-slate-400">
              {benchmarkQuery.isLoading
                ? 'Загрузка когортного сравнения…'
                : 'Данные когортного сравнения недоступны'}
            </div>
          )}
        </div>
      )}

      {tab === 'maintenance' && <OfficeTasks officeId={office.id} />}

      {tab === 'custom' && (
        <CustomFieldsView
          values={{
            ...(office.tso_name ? { uk_company_name: office.tso_name } : {}),
            ...(office.tso_contract_number ? { tso_contract_number: office.tso_contract_number } : {}),
            ...(office.custom_fields ?? {}),
          }}
        />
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
