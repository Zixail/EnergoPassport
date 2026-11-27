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
import { Card } from '../components/ui/Card';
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

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        {/* На xl-экране карточка списка растягивается строго вровень с высотой паспорта справа без пустого хвоста */}
        <Card padding="none" className="xl:relative xl:col-span-5 xl:min-h-[640px]">
          <div className="flex max-h-[520px] flex-col p-4 xl:absolute xl:inset-0 xl:max-h-none">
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

            <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-1">
              {offices.isLoading &&
                Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-20" />)}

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
                    className={`w-full rounded-xl border p-3 text-left transition ${
                      active
                        ? 'border-post-blue/40 bg-post-light/80'
                        : 'border-post-border bg-white hover:bg-post-surface/60'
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

                    <div className="mt-2 flex flex-wrap items-center justify-between gap-x-2 gap-y-1 text-xs text-post-metal">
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
                <EmptyState title="Карточки отделений не найдены" description="Измените запрос поиска." />
              )}
            </div>
          </div>
        </Card>

        <div className="xl:col-span-7">
          {selectedId !== undefined ? (
            <OfficePassport officeId={selectedId} />
          ) : (
            <Card>
              <EmptyState title="Выберите отделение слева для просмотра паспорта" />
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
