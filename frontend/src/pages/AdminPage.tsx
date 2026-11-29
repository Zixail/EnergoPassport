import { AuditLogPanel } from '../components/admin/AuditLogPanel';
import { CustomFieldForm } from '../components/admin/CustomFieldForm';
import { DemoResetPanel } from '../components/admin/DemoResetModal';
import { DictionaryItemForm } from '../components/admin/DictionaryItemForm';
import { TariffsPanel } from '../components/admin/TariffsPanel';
import { PageHeader } from '../components/layout/PageHeader';
import { Badge } from '../components/ui/Badges';
import { ErrorState, Skeleton } from '../components/ui/States';
import { useAuditLogs, useDictionaries, useHealth, useTariffs } from '../hooks/queries';
import { errorMessage } from '../lib/errors';
import { CUSTOM_FIELD_ENTITY_LABELS, CUSTOM_FIELD_TYPE_LABELS, labelOf } from '../lib/labels';
import { useRole } from '../lib/role';

const DICT_GROUP_LABELS: Record<string, string> = {
  office_type: 'Типы отделений',
  wall_material: 'Материалы стен',
  equipment_category: 'Категории оборудования',
  work_type: 'Виды работ',
};

export function AdminPage() {
  const { can, user } = useRole();
  const health = useHealth();
  const dictionaries = useDictionaries();
  const audit = useAuditLogs(can('audit:read'));
  const tariffs = useTariffs(can('tariff:read'));
  const dicts = dictionaries.data;
  const canManage = can('dictionary:manage');

  const refresh = () => {
    void dictionaries.refetch();
    if (can('audit:read')) {
      void audit.refetch();
    }
    if (can('tariff:read')) {
      void tariffs.refetch();
    }
  };

  const itemsByGroup = new Map<string, string[]>();
  for (const item of dicts?.items ?? []) {
    if (!item.dict_group) continue;
    const list = itemsByGroup.get(item.dict_group) ?? [];
    list.push(item.label ?? item.code ?? '');
    itemsByGroup.set(item.dict_group, list);
  }

  return (
    <div>
      <PageHeader onRefresh={refresh} refreshing={dictionaries.isFetching || audit.isFetching} />

      {dictionaries.isError && (
        <div className="mb-5">
          <ErrorState
            message={errorMessage(dictionaries.error)}
            onRetry={() => void dictionaries.refetch()}
          />
        </div>
      )}

      {health.data?.demo_mode && (!user || user.role === 'admin') && <DemoResetPanel />}

      <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-2">
        <TariffsPanel />
        <AuditLogPanel />
      </div>

      {/* Конструкторы нужны редко, поэтому свёрнуты и не отвлекают от тарифов и журнала */}
      <details className="mt-6 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <summary className="cursor-pointer text-sm font-semibold text-post-navy">
          Дополнительно: справочники и реквизиты карточек
        </summary>
        <div className="mt-4">
          <h2 className="text-base font-semibold">Справочники и дополнительные поля</h2>
          <p className="mt-1 text-xs text-slate-500">
            Виды ресурсов ({dicts?.resource_types.length ?? 0}), элементы справочников (
            {dicts?.items.length ?? 0}) и дополнительные реквизиты ({dicts?.custom_fields.length ?? 0})
          </p>

          {canManage ? (
            <div className="mt-4 space-y-4">
              <DictionaryItemForm />
              <CustomFieldForm />
            </div>
          ) : (
            <p className="mt-3 rounded-lg bg-post-light px-3 py-2 text-xs text-post-navy">
              Редактировать справочники и поля может только администратор. Переключите роль в шапке.
            </p>
          )}

          {dictionaries.isLoading && <Skeleton className="mt-4 h-32" />}

          <div className="mt-5 space-y-2">
            <div className="text-xs font-semibold uppercase text-slate-500">Виды учитываемых ресурсов</div>
            <div className="flex flex-wrap gap-2">
              {(dicts?.resource_types ?? []).map((rt) => (
                <span
                  key={rt.code}
                  className={`rounded-lg border px-2.5 py-1 text-xs font-medium ${
                    rt.is_custom
                      ? 'border-blue-200 bg-post-light text-post-navy'
                      : 'border-slate-200 bg-post-surface'
                  }`}
                >
                  {rt.name} ({rt.unit})
                </span>
              ))}
            </div>
          </div>

          {[...itemsByGroup.entries()].map(([group, labels]) => (
            <div key={group} className="mt-4 space-y-2">
              <div className="text-xs font-semibold uppercase text-slate-500">
                {DICT_GROUP_LABELS[group] ?? group}
              </div>
              <div className="flex flex-wrap gap-1.5">
                {labels.map((text) => (
                  <span
                    key={text}
                    className="rounded-md border border-slate-200 bg-white px-2 py-0.5 text-xs text-slate-700"
                  >
                    {text}
                  </span>
                ))}
              </div>
            </div>
          ))}

          <div className="mt-5 space-y-2">
            <div className="text-xs font-semibold uppercase text-slate-500">
              Дополнительные поля карточек
            </div>
            {(dicts?.custom_fields ?? []).map((cf) => (
              <div
                key={cf.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2 text-xs"
              >
                <span>
                  <b>{cf.field_label}</b>
                  {cf.is_required && <span className="ml-1.5 text-rose-600">(обязательное)</span>}
                </span>
                <Badge tone="blue">
                  {labelOf(CUSTOM_FIELD_ENTITY_LABELS, cf.entity_type)} ·{' '}
                  {labelOf(CUSTOM_FIELD_TYPE_LABELS, cf.field_type)}
                </Badge>
              </div>
            ))}
          </div>
        </div>
      </details>
    </div>
  );
}
