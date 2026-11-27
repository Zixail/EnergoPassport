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
import { MessageSquareText, Pencil, Plus } from 'lucide-react';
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

function SpecRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-2.5 text-xs">
      <dt className="text-post-metal">{label}</dt>
      <dd className="text-right font-semibold text-post-black">{children}</dd>
    </div>
  );
}

/** Паспорт отделения: характеристики здания и ТСО, оборудование, счётчики, сравнение с «близнецами». */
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
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-post-border pb-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg font-bold tracking-[-0.02em] text-post-black">{office.name}</h2>
            <EfficiencyBadge value={office.efficiency_class} />
          </div>
          <p className="mt-0.5 text-xs text-post-metal">
            {office.ufps_name ?? office.region_name} · {cleanDisplayText(office.address)}
          </p>
          <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
            {office.ownership_type && (
              <Badge>{labelOf(OWNERSHIP_LABELS, office.ownership_type)}</Badge>
            )}
            {completeness !== undefined && (
              <Badge tone={lowCompleteness ? 'amber' : 'green'}>
                Полнота паспорта: {formatNumber(completeness, 0)}%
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
            variant="secondary"
            size="sm"
            icon={<MessageSquareText className="h-3.5 w-3.5" />}
            onClick={() =>
              askAi(`Проанализируй ОПС ${office.postal_code}: где перерасход и какие меры нужны?`, office.id)
            }
          >
            Разбор с помощником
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
        </div>
      </div>

      {lowCompleteness && (
        <p className="rounded-xl border border-amber-300/80 bg-amber-50/70 px-3.5 py-2.5 text-xs text-amber-950">
          Паспорт заполнен меньше чем на {COMPLETENESS_MIN}%: норма расхода рассчитывается со сниженной
          достоверностью. Дозаполните недостающие реквизиты ТСО и размещения.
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
                ? 'bg-post-light font-semibold text-post-navy'
                : 'text-post-metal hover:bg-post-surface hover:text-post-black'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === 'building' && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div className="rounded-2xl border border-post-border bg-post-surface/45 px-4 py-3">
              <h3 className="mb-1 text-xs font-bold text-post-black">Здание и режим эксплуатации</h3>
              <dl className="divide-y divide-post-border">
                <SpecRow label="Площадь и потолки">
                  {office.area_sqm} м² · {office.ceiling_height_m ?? 3} м
                </SpecRow>
                <SpecRow label="Стены и остекление">
                  {labelOf(WALL_MATERIAL_LABELS, office.wall_material)} ·{' '}
                  {labelOf(WINDOW_TYPE_LABELS, office.window_type)}
                </SpecRow>
                <SpecRow label="Форма размещения">
                  {labelOf(OWNERSHIP_LABELS, office.ownership_type, 'Не указана')}
                </SpecRow>
                <SpecRow label="Поток посетителей">
                  {formatNumber(office.monthly_visitors)} чел./мес
                </SpecRow>
                <SpecRow label="Ответственный">
                  {cleanDisplayText(office.responsible_name) || 'Не указан'}
                </SpecRow>
              </dl>
            </div>

            <div className="rounded-2xl border border-post-border bg-post-surface/45 px-4 py-3">
              <h3 className="mb-1 text-xs font-bold text-post-black">Теплоснабжение и договор ТСО</h3>
              <dl className="divide-y divide-post-border">
                <SpecRow label="Источник тепла">
                  {labelOf(HEATING_SOURCE_LABELS, office.heating_source)}
                </SpecRow>
                <SpecRow label="Погодоавтоматика (ПЗА)">
                  {office.has_weather_automation ? 'Установлена' : 'Нет'}
                </SpecRow>
                <SpecRow label="Поставщик тепла (ТСО)">
                  {office.tso_name || <span className="font-normal text-post-metal">Не указан</span>}
                </SpecRow>
                <SpecRow label="Номер договора ТСО">
                  {office.tso_contract_number || <span className="font-normal text-post-metal">Не указан</span>}
                </SpecRow>
                <SpecRow label="Температурный график">
                  {office.tso_temp_schedule ? (
                    `${office.tso_temp_schedule} °C`
                  ) : (
                    <span className="font-normal text-post-metal">Не указан</span>
                  )}
                </SpecRow>
              </dl>
            </div>
          </div>
          <EfficiencyLevels office={office} />
        </div>
      )}

      {tab === 'plan' && <FloorPlan office={office} />}

      {tab === 'equipment' && (
        <div className="rounded-2xl border border-post-border p-4">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-bold text-post-black">
              Перечень оборудования ({office.equipment?.length ?? 0})
            </span>
            <span className="font-medium text-post-metal">
              Внутренние теплопритоки: <b className="text-post-black">{office.internal_heat_gain_kw ?? 0} кВт</b>
            </span>
          </div>
          <ul className="divide-y divide-post-border text-xs">
            {(office.equipment ?? []).map((eq) => (
              <li key={eq.id} className="flex flex-wrap justify-between gap-x-3 py-2.5">
                <span>
                  <b className="text-post-black">{eq.name}</b>{' '}
                  <span className="text-post-metal">
                    ({labelOf(EQUIPMENT_CATEGORY_LABELS, eq.category)}) × {eq.quantity} шт.
                  </span>
                </span>
                <span className="tabular-nums text-post-metal">
                  {eq.power_kw} кВт · {labelOf(EQUIPMENT_CONDITION_LABELS, eq.condition_status ?? 'ok')}
                </span>
              </li>
            ))}
          </ul>
          {(office.equipment ?? []).length === 0 && (
            <p className="py-3 text-center text-post-metal">Оборудование в паспорте не указано</p>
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
        <div className="rounded-2xl border border-post-border p-4">
          <h3 className="text-xs font-bold text-post-black">
            Приборы учёта ({office.meters?.length ?? 0})
          </h3>
          <ul className="mt-2 divide-y divide-post-border text-xs">
            {(office.meters ?? []).map((m) => (
              <li key={m.id} className="flex flex-wrap justify-between gap-x-3 py-2.5">
                <span>
                  <b className="text-post-black">{m.resource_name}</b> · № {m.serial_number}
                </span>
                <span className="tabular-nums text-post-metal">
                  поверка до: {formatDate(m.next_verification_date)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {tab === 'twins' && (
        <div className="rounded-2xl border border-post-border p-4">
          {benchmark ? (
            <TwinAnalytics office={office} benchmark={benchmark} />
          ) : (
            <div className="py-4 text-center text-xs text-post-metal">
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
