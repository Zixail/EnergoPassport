import { useState } from 'react';
import { Plus, Search } from 'lucide-react';
import { useNavigate, useParams } from 'react-router-dom';
import { OfficeFormModal } from '../components/forms/OfficeFormModal';
import { Button } from '../components/ui/Button';
import { useRole } from '../lib/role';
import { OfficePassport } from '../components/office/OfficePassport';
import { PageHeader } from '../components/layout/PageHeader';
import { Badge, EfficiencyBadge } from '../components/ui/Badges';
import { ScoreValue } from '../components/ui/Score';
import { Input } from '../components/ui/Field';
import { EmptyState, ErrorState, Skeleton } from '../components/ui/States';
import { useDebounced } from '../hooks/useDebounced';
import { useOffices } from '../hooks/queries';
import { errorMessage } from '../lib/errors';
import { cleanDisplayText, formatNumber, formatRub } from '../lib/format';
import { COMPLETENESS_MIN } from '../lib/score';

export function RegistryPage() {
  const navigate = useNavigate();
  const { officeId } = useParams();
  const { can } = useRole();
  const [createOpen, setCreateOpen] = useState(false);
  const [search, setSearch] = useState('');
  const debouncedSearch = useDebounced(search.trim(), 300);
  const offices = useOffices({ search: debouncedSearch || undefined });
  const list = offices.data ?? [];

  const routeId = officeId ? Number(officeId) : undefined;
  const selectedId =
    routeId !== undefined && !Number.isNaN(routeId) ? routeId : list[0]?.id;

  return (
    <div>
      <PageHeader
        onRefresh={() => void offices.refetch()}
        refreshing={offices.isFetching}
        actions={
          can('office:create') && (
            <Button size="sm" icon={<Plus className="h-4 w-4" />} onClick={() => setCreateOpen(true)}>
              Новое отделение
            </Button>
          )
        }
      />

      {createOpen && (
        <OfficeFormModal
          onClose={() => setCreateOpen(false)}
          onSaved={(created) => navigate(`/offices/${created.id}`)}
        />
      )}

      {offices.isError && (
        <div className="mb-5">
          <ErrorState message={errorMessage(offices.error)} onRetry={() => void offices.refetch()} />
        </div>
      )}

      {/* Единое двухпанельное рабочее поле с разделителем — без «карточек в карточках» */}
      <div className="grid grid-cols-1 gap-6 border-t border-post-border pt-5 xl:grid-cols-12 xl:gap-0">
        <div className="xl:relative xl:col-span-5 xl:min-h-[640px] xl:border-r xl:border-post-border">
          <div className="flex max-h-[500px] flex-col xl:absolute xl:inset-y-0 xl:left-0 xl:right-6 xl:max-h-none">
            <div className="relative mb-3 shrink-0">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-post-metal" />
              <Input
                type="search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Индекс ОПС или адрес..."
                className="pl-9"
              />
            </div>

            <div className="min-h-0 flex-1 divide-y divide-post-border overflow-y-auto pr-1">
              {offices.isLoading &&
                Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="my-2 h-16" />)}

              {list.map((office) => {
                const active = selectedId === office.id;
                const lowCompleteness =
                  office.passport_completeness_pct !== undefined &&
                  office.passport_completeness_pct < COMPLETENESS_MIN;

                return (
                  <button
                    key={office.id}
                    type="button"
                    onClick={() => navigate(`/offices/${office.id}`)}
                    className={`w-full border-l-2 px-3 py-3 text-left transition ${
                      active
                        ? 'border-l-post-blue bg-post-light/70'
                        : 'border-l-transparent hover:bg-post-surface/60'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span
                        className={`text-sm leading-snug ${
                          active ? 'font-bold text-post-navy' : 'font-semibold text-post-black'
                        }`}
                      >
                        {office.name}
                      </span>
                      <EfficiencyBadge value={office.efficiency_class} />
                    </div>

                    <p className="mt-0.5 truncate text-xs text-post-metal">
                      {cleanDisplayText(office.address)}
                    </p>

                    <div className="mt-1.5 flex flex-wrap items-center justify-between gap-x-2 gap-y-1 text-xs text-post-metal">
                      <span className="inline-flex items-center gap-2 tabular-nums">
                        <ScoreValue score={office.efficiency_score} />
                        <span>· {office.area_sqm} м²</span>
                        <span>· {formatNumber(office.specific_kwh_per_sqm, 1)} кВт·ч/м²</span>
                      </span>
                      <span className="inline-flex items-center gap-1.5">
                        {lowCompleteness && (
                          <Badge tone="amber">
                            Паспорт {formatNumber(office.passport_completeness_pct, 0)}%
                          </Badge>
                        )}
                        <span className="font-semibold tabular-nums text-post-black">
                          {formatRub(office.total_cost_month_rub)}/мес
                        </span>
                      </span>
                    </div>
                  </button>
                );
              })}

              {!offices.isLoading && list.length === 0 && (
                <EmptyState title="Отделения не найдены" description="Измените запрос поиска." />
              )}
            </div>
          </div>
        </div>

        <div className="xl:col-span-7 xl:pl-8">
          {selectedId !== undefined ? (
            <OfficePassport officeId={selectedId} />
          ) : (
            <EmptyState title="Выберите отделение слева для просмотра паспорта" />
          )}
        </div>
      </div>
    </div>
  );
}
