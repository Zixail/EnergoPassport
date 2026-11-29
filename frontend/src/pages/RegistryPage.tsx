import { useEffect, useMemo, useRef, useState } from 'react';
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
import { useOffices, useRegions } from '../hooks/queries';
import { errorMessage } from '../lib/errors';
import { cleanDisplayText, formatDecimal, formatNumber, formatRub } from '../lib/format';
import { COMPLETENESS_MIN } from '../lib/score';

function shortRegionLabel(name: string): string {
  if (name.includes('Санкт-Петербург')) return 'СПб и ЛО';
  if (name.includes('Москва')) return 'Москва и МО';
  if (name.includes('Мурманск')) return 'Мурманск';
  if (name.includes('Краснодар') || name.includes('Сочи')) return 'Юг';
  return name;
}

type SortMode = 'score_asc' | 'postal' | 'cost_desc';

export function RegistryPage() {
  const navigate = useNavigate();
  const { officeId } = useParams();
  const { can } = useRole();
  const [createOpen, setCreateOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [regionFilter, setRegionFilter] = useState<number>(0);
  const [sortMode, setSortMode] = useState<SortMode>('postal');

  const listRef = useRef<HTMLDivElement | null>(null);
  const activeBtnRef = useRef<HTMLButtonElement | null>(null);
  const passportAnchorRef = useRef<HTMLDivElement | null>(null);

  const debouncedSearch = useDebounced(search.trim(), 300);
  const regions = useRegions();
  const offices = useOffices({ search: debouncedSearch || undefined });

  const filtered = useMemo(() => {
    const all = offices.data ?? [];
    const byReg = regionFilter ? all.filter((o) => o.region_id === regionFilter) : all;
    return [...byReg].sort((a, b) => {
      if (sortMode === 'score_asc') {
        return (a.efficiency_score ?? 100) - (b.efficiency_score ?? 100) || a.postal_code.localeCompare(b.postal_code);
      }
      if (sortMode === 'cost_desc') {
        return b.total_cost_month_rub - a.total_cost_month_rub || a.postal_code.localeCompare(b.postal_code);
      }
      return a.postal_code.localeCompare(b.postal_code);
    });
  }, [offices.data, regionFilter, sortMode]);

  const routeId = officeId ? Number(officeId) : undefined;
  const selectedId =
    routeId !== undefined && !Number.isNaN(routeId) ? routeId : filtered[0]?.id ?? offices.data?.[0]?.id;

  // Держим выбранное отделение в зоне видимости левого списка, не трогая прокрутку окна страницы
  useEffect(() => {
    const container = listRef.current;
    const item = activeBtnRef.current;
    if (!container || !item) return;
    const itemTop = item.offsetTop - container.offsetTop;
    const itemBottom = itemTop + item.offsetHeight;
    if (itemTop < container.scrollTop) {
      container.scrollTop = Math.max(0, itemTop - 8);
    } else if (itemBottom > container.scrollTop + container.clientHeight) {
      container.scrollTop = itemBottom - container.clientHeight + 8;
    }
  }, [selectedId, filtered.length]);

  const handleSelectOffice = (id: number) => {
    navigate(`/offices/${id}`);
    if (typeof window !== 'undefined') {
      if (window.innerWidth >= 1280) {
        if (window.scrollY > 180) {
          window.scrollTo({ top: 0, behavior: 'smooth' });
        }
      } else {
        passportAnchorRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    }
  };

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

      {/* Слева — закреплённый список с собственной прокруткой, справа — свободная прокрутка паспорта и графиков */}
      <div className="grid grid-cols-1 items-start gap-6 border-t border-post-border pt-5 xl:grid-cols-12 xl:gap-0">
        <div className="overflow-hidden xl:sticky xl:top-[84px] xl:col-span-5 xl:flex xl:h-[calc(100vh-272px)] xl:min-h-[400px] xl:flex-col xl:border-r xl:border-post-border xl:pr-5">
          <div className="shrink-0">
            <div className="mb-2.5 flex gap-2">
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-post-metal" />
                <Input
                  type="search"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Индекс ОПС или адрес..."
                  className="pl-9"
                />
              </div>
              <select
                aria-label="Сортировка отделений"
                value={sortMode}
                onChange={(e) => setSortMode(e.target.value as SortMode)}
                className="rounded-[10px] border-[1.5px] border-post-inputBorder bg-white px-2.5 py-2 text-xs font-medium text-post-black focus:border-post-navy focus:outline-none"
              >
                <option value="postal">По индексу</option>
                <option value="score_asc">Сначала проблемные</option>
                <option value="cost_desc">По затратам/мес</option>
              </select>
            </div>

            {(regions.data?.length ?? 0) > 1 && (
              <div className="mb-3 flex flex-wrap gap-1.5">
                <button
                  type="button"
                  onClick={() => setRegionFilter(0)}
                  className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                    regionFilter === 0
                      ? 'bg-post-black text-white'
                      : 'bg-post-surface text-post-metal hover:bg-[#E4E6F5] hover:text-post-black'
                  }`}
                >
                  Все ({offices.data?.length ?? 0})
                </button>
                {(regions.data ?? []).map((reg) => (
                  <button
                    key={reg.id}
                    type="button"
                    onClick={() => setRegionFilter(reg.id)}
                    className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                      regionFilter === reg.id
                        ? 'bg-post-black text-white'
                        : 'bg-post-surface text-post-metal hover:bg-[#E4E6F5] hover:text-post-black'
                    }`}
                  >
                    {shortRegionLabel(reg.name)}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div
            ref={listRef}
            className="max-h-[360px] divide-y divide-post-border overflow-y-auto overscroll-contain pr-1 [scrollbar-gutter:stable] xl:min-h-0 xl:max-h-none xl:flex-1"
          >
            {offices.isLoading &&
              Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="my-2 h-16" />)}

            {filtered.map((office) => {
              const active = selectedId === office.id;
              const lowCompleteness =
                office.passport_completeness_pct !== undefined &&
                office.passport_completeness_pct < COMPLETENESS_MIN;

              return (
                <button
                  key={office.id}
                  ref={active ? activeBtnRef : undefined}
                  type="button"
                  onClick={() => handleSelectOffice(office.id)}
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
                      <span>· {formatDecimal(office.area_sqm, 1)} м²</span>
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

            {!offices.isLoading && filtered.length === 0 && (
              <EmptyState title="Отделения не найдены" description="Измените запрос поиска или регион." />
            )}
          </div>
        </div>

        <div ref={passportAnchorRef} className="min-w-0 xl:col-span-7 xl:min-h-[calc(100vh-268px)] xl:pl-8">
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
