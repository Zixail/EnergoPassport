import { ShieldCheck } from 'lucide-react';
import { CustomFieldForm } from '../components/admin/CustomFieldForm';
import { DictionaryItemForm } from '../components/admin/DictionaryItemForm';
import { PageHeader } from '../components/layout/PageHeader';
import { Badge } from '../components/ui/Badges';
import { Card } from '../components/ui/Card';
import { EmptyState, ErrorState, Skeleton } from '../components/ui/States';
import { useAuditLogs, useDictionaries } from '../hooks/queries';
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
  const { can } = useRole();
  const dictionaries = useDictionaries();
  const audit = useAuditLogs();
  const dicts = dictionaries.data;
  const canManage = can('dictionary:manage');

  const refresh = () => {
    void dictionaries.refetch();
    void audit.refetch();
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

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <h2 className="text-base font-semibold">
            Конструктор справочников и No-Code полей (без программиста)
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            Виды ресурсов ({dicts?.resource_types.length ?? 0}), элементы справочников (
            {dicts?.items.length ?? 0}) и кастомные атрибуты ({dicts?.custom_fields.length ?? 0})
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
              Пользовательские параметры сущностей
            </div>
            {(dicts?.custom_fields ?? []).map((cf) => (
              <div
                key={cf.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2 text-xs"
              >
                <span>
                  <b>{cf.field_label}</b> (<code>{cf.field_key}</code>)
                  {cf.is_required && <span className="ml-1 text-rose-600">обязательное</span>}
                </span>
                <Badge tone="blue">
                  {labelOf(CUSTOM_FIELD_ENTITY_LABELS, cf.entity_type)} •{' '}
                  {labelOf(CUSTOM_FIELD_TYPE_LABELS, cf.field_type)}
                </Badge>
              </div>
            ))}
          </div>
        </Card>

        <Card>
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-5 w-5 text-post-blue" />
            <h2 className="text-base font-semibold">Журнал аудита ИБ</h2>
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Неизменяемый след действий операторов, правок паспортов и справочников
          </p>

          {audit.isError && (
            <div className="mt-3 rounded-xl border border-blue-200 bg-post-light p-3 text-xs text-post-navy">
              {errorMessage(
                audit.error,
                'Журнал аудита доступен ролям «Администратор» и «Служба эксплуатации / СБ / ИТ».',
              )}{' '}
              Переключите роль в шапке, чтобы увидеть журнал.
            </div>
          )}

          {audit.isLoading && <Skeleton className="mt-3 h-32" />}

          <div className="mt-3 max-h-[560px] space-y-2 overflow-y-auto">
            {(audit.data ?? []).map((log) => (
              <div key={log.id} className="rounded-lg border border-slate-200 bg-post-surface p-2.5 text-xs">
                <div className="flex justify-between gap-2 font-medium">
                  <span>
                    {log.action} → {log.entity_type} {log.entity_id ? `#${log.entity_id}` : ''}
                  </span>
                  <span className="text-slate-500">{log.user_role}</span>
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">
                  {new Date(log.timestamp).toLocaleString('ru-RU')} • {log.username}
                </div>
              </div>
            ))}
            {audit.isSuccess && (audit.data ?? []).length === 0 && (
              <EmptyState title="Записей в журнале аудита пока нет" />
            )}
          </div>
        </Card>
      </div>
    </div>
  );
}
