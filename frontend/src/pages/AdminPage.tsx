import { ShieldCheck } from 'lucide-react';
import { PageHeader } from '../components/layout/PageHeader';
import { Badge } from '../components/ui/Badges';
import { Card } from '../components/ui/Card';
import { EmptyState, ErrorState, Skeleton } from '../components/ui/States';
import { useAuditLogs, useDictionaries } from '../hooks/queries';
import { errorMessage } from '../lib/errors';
import { CUSTOM_FIELD_ENTITY_LABELS, CUSTOM_FIELD_TYPE_LABELS, labelOf } from '../lib/labels';

export function AdminPage() {
  const dictionaries = useDictionaries();
  const audit = useAuditLogs();
  const dicts = dictionaries.data;

  const refresh = () => {
    void dictionaries.refetch();
    void audit.refetch();
  };

  return (
    <div>
      <PageHeader
        onRefresh={refresh}
        refreshing={dictionaries.isFetching || audit.isFetching}
      />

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

          {dictionaries.isLoading && <Skeleton className="mt-4 h-32" />}

          <div className="mt-4 space-y-2">
            <div className="text-xs font-semibold uppercase text-slate-500">Виды учитываемых ресурсов</div>
            <div className="flex flex-wrap gap-2">
              {(dicts?.resource_types ?? []).map((rt) => (
                <span
                  key={rt.code}
                  className="rounded-lg border border-slate-200 bg-post-surface px-2.5 py-1 text-xs font-medium"
                >
                  {rt.name} ({rt.unit})
                </span>
              ))}
            </div>
          </div>

          <div className="mt-4 space-y-2">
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
              {errorMessage(audit.error, 'Журнал аудита доступен ролям «Администратор» и «Служба эксплуатации / СБ / ИТ».')}{' '}
              Переключите роль в шапке, чтобы увидеть журнал.
            </div>
          )}

          {audit.isLoading && <Skeleton className="mt-3 h-32" />}

          <div className="mt-3 max-h-96 space-y-2 overflow-y-auto">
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
