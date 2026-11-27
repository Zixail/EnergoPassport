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
import { OWNERSHIP_LABELS, labelOf } from '../lib/labels';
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
        <Card padding="sm" className="xl:col-span-5">
          <div className="relative mb-3">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <Input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Поиск по индексу ОПС или адресу..."
              className="pl-9"
            />
          </div>

          <div className="max-h-[580px] space-y-2.5 overflow-y-auto pr-1">
            {offices.isLoading &&
              Array.from({ length: 5 }, (_, i) => <Skeleton key={i} className="h-24" />)}

            {list.map((office) => (
              <button
                key={office.id}
                type="button"
                onClick={() => navigate(`/offices/${office.id}`)}
                className={`w-full rounded-xl border p-3.5 text-left transition ${
                  selectedId === office.id
                    ? 'border-post-blue bg-post-light/60'
                    : 'border-slate-200 bg-white hover:border-blue-300'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="font-bold leading-snug text-post-navy">{office.name}</span>
                  <EfficiencyBadge value={office.efficiency_class} />
                </div>
                <p className="mt-1 text-xs text-slate-500">{cleanDisplayText(office.address)}</p>
                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                  {office.ownership_type && (
                    <Badge>{labelOf(OWNERSHIP_LABELS, office.ownership_type)}</Badge>
                  )}
                  {office.passport_completeness_pct !== undefined &&
                    office.passport_completeness_pct < COMPLETENESS_MIN && (
                      <Badge tone="amber">
                        Паспорт {formatNumber(office.passport_completeness_pct, 0)}%
                      </Badge>
                    )}
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-slate-700">
                  <span className="inline-flex items-center gap-1">
                    Индекс <ScoreValue score={office.efficiency_score} />
                  </span>
                  <span>Площадь: {office.area_sqm} м²</span>
                  <span>{formatNumber(office.specific_kwh_per_sqm, 1)} кВт·ч/м²</span>
                  <span>{formatNumber(office.cost_per_visitor_rub, 1)} ₽/посет.</span>
                  <span className="font-semibold text-post-blue">
                    {formatRub(office.total_cost_month_rub)}/мес
                  </span>
                </div>
              </button>
            ))}

            {!offices.isLoading && list.length === 0 && (
              <EmptyState title="Карточки отделений не найдены" description="Измените запрос поиска." />
            )}
          </div>
        </Card>

        <div className="xl:col-span-7">
          {selectedId !== undefined ? (
            <OfficePassport officeId={selectedId} />
          ) : (
            <Card>
              <EmptyState title="Выберите отделение слева для просмотра Цифрового паспорта" />
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
