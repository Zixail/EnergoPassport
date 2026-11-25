import { useState } from 'react';
import { AlertTriangle } from 'lucide-react';
import type { PostOfficeSummary, Region } from '../../api/types';
import { formatRub, pluralRu } from '../../lib/format';
import { CLASS_COLORS, CLIMATE_DESCRIPTIONS, EFFICIENCY_CLASSES, labelOf } from '../../lib/labels';
import { Badge } from '../ui/Badges';

/** Сколько отделений показывать в карточке региона до раскрытия списка. */
const TILE_LIMIT = 16;

interface RegionSummary {
  id: number;
  name: string;
  region?: Region;
  offices: PostOfficeSummary[];
  totalCost: number;
  costPerSqm: number;
  anomalies: number;
  latitude: number;
}

/** Сначала отделения с аномалиями, затем с худшим классом, дальше по индексу. */
function byAttention(a: PostOfficeSummary, b: PostOfficeSummary): number {
  return (
    b.active_anomalies_count - a.active_anomalies_count ||
    b.efficiency_class.localeCompare(a.efficiency_class) ||
    a.postal_code.localeCompare(b.postal_code)
  );
}

/** Группирует отделения по регионам и располагает регионы с севера на юг. */
function summarize(offices: PostOfficeSummary[], regions: Region[]): RegionSummary[] {
  const groups = new Map<number, PostOfficeSummary[]>();
  for (const office of offices) {
    groups.set(office.region_id, [...(groups.get(office.region_id) ?? []), office]);
  }

  return Array.from(groups, ([id, list]) => {
    const region = regions.find((r) => r.id === id);
    const totalCost = list.reduce((sum, o) => sum + o.total_cost_month_rub, 0);
    const area = list.reduce((sum, o) => sum + o.area_sqm, 0);
    const latitudes = list.flatMap((o) => (typeof o.lat === 'number' ? [o.lat] : []));
    return {
      id,
      region,
      name: region?.name ?? list[0].region_name,
      offices: [...list].sort(byAttention),
      totalCost,
      costPerSqm: area > 0 ? totalCost / area : 0,
      anomalies: list.reduce((sum, o) => sum + o.active_anomalies_count, 0),
      // Регионы без координат уходят в конец списка
      latitude: latitudes.length
        ? latitudes.reduce((sum, value) => sum + value, 0) / latitudes.length
        : -Infinity,
    };
  }).sort((a, b) => b.latitude - a.latitude || a.name.localeCompare(b.name, 'ru'));
}

function ClassDot({ value }: { value: PostOfficeSummary['efficiency_class'] }) {
  return (
    <span
      className="h-2.5 w-2.5 shrink-0 rounded-full"
      style={{ backgroundColor: CLASS_COLORS[value] }}
      aria-hidden="true"
    />
  );
}

function OfficeTile({
  office,
  onSelect,
}: {
  office: PostOfficeSummary;
  onSelect: (officeId: number) => void;
}) {
  const hasAnomaly = office.active_anomalies_count > 0;
  return (
    <button
      type="button"
      onClick={() => onSelect(office.id)}
      title={`${office.name} · ${formatRub(office.total_cost_month_rub)}/мес · аномалий: ${office.active_anomalies_count}`}
      aria-label={`ОПС ${office.postal_code}, класс ${office.efficiency_class}, активных аномалий: ${office.active_anomalies_count}. Открыть паспорт`}
      className={`inline-flex items-center gap-1.5 rounded-lg border px-2 py-1.5 text-xs transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-post-blue ${
        hasAnomaly
          ? 'border-rose-300 bg-rose-50 text-rose-800 hover:border-rose-500'
          : 'border-slate-200 bg-white text-slate-700 hover:border-post-blue hover:bg-post-light'
      }`}
    >
      <ClassDot value={office.efficiency_class} />
      <span className="font-semibold tabular-nums">{office.postal_code}</span>
      <span className={hasAnomaly ? 'text-rose-700' : 'text-slate-500'}>
        {office.efficiency_class}
      </span>
      {hasAnomaly && <AlertTriangle className="h-3 w-3" aria-hidden="true" />}
    </button>
  );
}

function RegionCard({
  summary,
  maxCostPerSqm,
  onSelect,
}: {
  summary: RegionSummary;
  maxCostPerSqm: number;
  onSelect: (officeId: number) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const { region, offices, anomalies } = summary;
  const classes = EFFICIENCY_CLASSES.map((cls) => ({
    cls,
    count: offices.filter((o) => o.efficiency_class === cls).length,
  })).filter((item) => item.count > 0);
  const visible = expanded ? offices : offices.slice(0, TILE_LIMIT);
  const costShare = maxCostPerSqm > 0 ? (summary.costPerSqm / maxCostPerSqm) * 100 : 0;

  const facts = [
    `${offices.length} ОПС`,
    region && labelOf(CLIMATE_DESCRIPTIONS, region.climate_zone),
    region &&
      `отопление ${region.heating_season_days} ${pluralRu(region.heating_season_days, ['день', 'дня', 'дней'])}`,
  ].filter(Boolean);

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4" aria-label={summary.name}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-post-navy">{summary.name}</h3>
          <p className="mt-0.5 text-xs text-slate-500">{facts.join(' · ')}</p>
        </div>
        <Badge tone={anomalies > 0 ? 'red' : 'green'} className="shrink-0">
          {anomalies > 0
            ? `${anomalies} ${pluralRu(anomalies, ['аномалия', 'аномалии', 'аномалий'])}`
            : 'без аномалий'}
        </Badge>
      </div>

      <div className="mt-3 flex flex-wrap items-baseline gap-x-2">
        <span className="text-2xl font-bold text-post-navy">{formatRub(summary.costPerSqm)}</span>
        <span className="text-xs text-slate-500">
          за м² в месяц · всего {formatRub(summary.totalCost)}
        </span>
      </div>
      {/* Длина полосы — расходы на м² относительно самого дорогого региона */}
      <div className="mt-1.5 h-1.5 rounded-full bg-slate-100" aria-hidden="true">
        <div className="h-full rounded-full bg-post-blue" style={{ width: `${costShare}%` }} />
      </div>

      <div className="mt-3 text-xs text-slate-500">
        Классы: {classes.map((item) => `${item.cls} — ${item.count}`).join(', ')}
      </div>
      <div className="mt-1 flex h-2 gap-0.5 overflow-hidden rounded-full" aria-hidden="true">
        {classes.map((item) => (
          <div
            key={item.cls}
            style={{ flexGrow: item.count, flexBasis: 0, backgroundColor: CLASS_COLORS[item.cls] }}
          />
        ))}
      </div>

      <div className="mt-3 flex flex-wrap gap-1.5">
        {visible.map((office) => (
          <OfficeTile key={office.id} office={office} onSelect={onSelect} />
        ))}
      </div>
      {offices.length > TILE_LIMIT && (
        <button
          type="button"
          onClick={() => setExpanded((value) => !value)}
          aria-expanded={expanded}
          className="mt-2 text-xs font-semibold text-post-blue hover:underline"
        >
          {expanded ? 'Свернуть список' : `Показать все отделения: ${offices.length}`}
        </button>
      )}
    </section>
  );
}

interface RegionsPanelProps {
  offices: PostOfficeSummary[];
  regions: Region[];
  onSelect: (officeId: number) => void;
}

/** Сеть по регионам: расходы на м², классы A–E и отделения, проблемные впереди. */
export function RegionsPanel({ offices, regions, onSelect }: RegionsPanelProps) {
  const summaries = summarize(offices, regions);
  const maxCostPerSqm = Math.max(0, ...summaries.map((s) => s.costPerSqm));

  return (
    <div>
      <div className="grid grid-cols-1 items-start gap-4 md:grid-cols-2">
        {summaries.map((summary) => (
          <RegionCard
            key={summary.id}
            summary={summary}
            maxCostPerSqm={maxCostPerSqm}
            onSelect={onSelect}
          />
        ))}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-600">
        {EFFICIENCY_CLASSES.map((cls) => (
          <span key={cls} className="inline-flex items-center gap-1">
            <ClassDot value={cls} />
            класс {cls}
          </span>
        ))}
        <span className="inline-flex items-center gap-1">
          <AlertTriangle className="h-3 w-3 text-rose-700" aria-hidden="true" />
          красная плитка — есть активные аномалии
        </span>
      </div>
    </div>
  );
}
