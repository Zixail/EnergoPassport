import { useState, type ReactNode } from 'react';
import { useBenchmark, useOffice } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { cleanDisplayText, formatDate, formatDecimal, formatNumber, formatRuProse } from '../../lib/format';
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
import { OfficeMlDiagnostics } from './OfficeMlDiagnostics';
import { OfficeTasks } from './OfficeTasks';

type TabKey = 'building' | 'plan' | 'equipment' | 'meters' | 'twins' | 'ml' | 'maintenance';

const TABS: ReadonlyArray<readonly [TabKey, string]> = [
  ['building', 'Контур и ТСО'],
  ['plan', 'План зон'],
  ['equipment', 'Оборудование'],
  ['meters', 'Счётчики'],
  ['twins', 'Близнецы и ГСОП'],
  ['ml', 'ML-диагностика'],
  ['maintenance', 'Работы АХД'],
];

function SpecRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-2.5 text-xs">
      <dt className="text-post-metal">{label}</dt>
      <dd className="text-right font-semibold text-post-black">{children}</dd>
    </div>
  );
}

/** Паспорт отделения: чистая таблично-секционная вёрстка без вложенных рамок-карточек. */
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
      <div className="space-y-4">
        <Skeleton className="h-14" />
        <Skeleton className="h-8" />
        <Skeleton className="h-40" />
      </div>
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
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-xl font-bold tracking-[-0.02em] text-post-black">{office.name}</h2>
            <EfficiencyBadge value={office.efficiency_class} />
          </div>
          <p className="mt-1 text-xs text-post-metal">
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
        <p className="border-l-2 border-amber-500 bg-amber-50/70 py-2 pl-3 pr-2 text-xs text-amber-950">
          Паспорт заполнен меньше чем на {COMPLETENESS_MIN}%: норма расхода рассчитывается со сниженной
          достоверностью. Дозаполните недостающие реквизиты ТСО и размещения.
        </p>
      )}

      <div role="tablist" aria-label="Разделы паспорта ОПС" className="relative z-10 flex flex-wrap gap-5 border-b border-post-border">
        {TABS.map(([key, label]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={tab === key}
            onClick={() => setTab(key)}
            className={`-mb-px cursor-pointer border-b-2 pt-1 pb-2.5 text-xs transition ${
              tab === key
                ? 'border-post-blue font-bold text-post-navy'
                : 'border-transparent font-medium text-post-metal hover:text-post-black'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      <div className="min-h-[480px]">
      {tab === 'building' && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-6 md:grid-cols-2 md:gap-0 md:divide-x md:divide-post-border">
            <div className="md:pr-6">
              <h3 className="mb-1 text-xs font-bold text-post-black">Здание и режим эксплуатации</h3>
              <dl className="divide-y divide-post-border">
                <SpecRow label="Площадь и потолки">
                  {formatDecimal(office.area_sqm, 1)} м² · {formatDecimal(office.ceiling_height_m ?? 3, 1)} м
                </SpecRow>
                <SpecRow label="Стены и остекление">
                  {labelOf(WALL_MATERIAL_LABELS, office.wall_material)} ·{' '}
                  {labelOf(WINDOW_TYPE_LABELS, office.window_type)}
                </SpecRow>
                <SpecRow label="Форма размещения">
                  {office.ownership_type ? (
                    labelOf(OWNERSHIP_LABELS, office.ownership_type)
                  ) : (
                    <span className="font-normal text-post-metal">Не заполнено</span>
                  )}
                </SpecRow>
                <SpecRow label="Поток посетителей">
                  {formatNumber(office.monthly_visitors)} чел./мес
                </SpecRow>
                <SpecRow label="Ответственный">
                  {cleanDisplayText(office.responsible_name) || (
                    <span className="font-normal text-post-metal">Не заполнено</span>
                  )}
                </SpecRow>
              </dl>
            </div>

            <div className="md:pl-6">
              <h3 className="mb-1 text-xs font-bold text-post-black">Теплоснабжение и договор ТСО</h3>
              <dl className="divide-y divide-post-border">
                <SpecRow label="Источник тепла">
                  {labelOf(HEATING_SOURCE_LABELS, office.heating_source)}
                </SpecRow>
                <SpecRow label="Погодоавтоматика (ПЗА)">
                  {office.has_weather_automation ? 'Установлена' : 'Нет'}
                </SpecRow>
                <SpecRow label="Поставщик тепла (ТСО)">
                  {cleanDisplayText(office.tso_name) || (
                    <span className="font-normal text-post-metal">Не заполнено</span>
                  )}
                </SpecRow>
                <SpecRow label="Номер договора ТСО">
                  {office.tso_contract_number || (
                    <span className="font-normal text-post-metal">Не заполнено</span>
                  )}
                </SpecRow>
                <SpecRow label="Температурный график">
                  {office.tso_temp_schedule ? (
                    `${office.tso_temp_schedule} °C`
                  ) : (
                    <span className="font-normal text-post-metal">Не заполнено</span>
                  )}
                </SpecRow>
              </dl>
            </div>
          </div>

          <CustomFieldsView
            values={office.custom_fields ?? {}}
            tsoName={office.tso_name}
          />

          <EfficiencyLevels office={office} />
        </div>
      )}

      {tab === 'plan' && <FloorPlan office={office} />}

      {tab === 'equipment' && (
        <div>
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-bold text-post-black">
              Перечень оборудования ({office.equipment?.length ?? 0})
            </span>
            <span className="font-medium text-post-metal">
              Внутренние теплопритоки:{' '}
              <b className="tabular-nums text-post-black">
                {formatDecimal(office.internal_heat_gain_kw ?? 0, 2)} кВт
              </b>
            </span>
          </div>
          <ul className="divide-y divide-post-border text-xs">
            {(office.equipment ?? []).map((eq) => (
              <li key={eq.id} className="flex flex-wrap justify-between gap-x-3 py-2.5">
                <span>
                  <b className="text-post-black">{formatRuProse(eq.name)}</b>{' '}
                  <span className="text-post-metal">
                    ({labelOf(EQUIPMENT_CATEGORY_LABELS, eq.category)}) × {eq.quantity} шт.
                  </span>
                </span>
                <span className="tabular-nums text-post-metal">
                  {formatDecimal(eq.power_kw, 3)} кВт ·{' '}
                  {labelOf(EQUIPMENT_CONDITION_LABELS, eq.condition_status ?? 'ok')}
                </span>
              </li>
            ))}
          </ul>
          {(office.equipment ?? []).length === 0 && (
            <p className="py-3 text-center text-post-metal">Оборудование в паспорте не указано</p>
          )}
          {can('equipment:add') && editable && (
            <div className="mt-4">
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
        <div>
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
        <div>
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

      {tab === 'ml' && <OfficeMlDiagnostics officeId={office.id} />}

      {tab === 'maintenance' && <OfficeTasks officeId={office.id} />}
      </div>

      {editOpen && <OfficeFormModal office={office} onClose={() => setEditOpen(false)} />}
      {equipmentOpen && (
        <EquipmentFormModal
          officeId={office.id}
          postalCode={office.postal_code}
          onClose={() => setEquipmentOpen(false)}
        />
      )}
    </div>
  );
}
