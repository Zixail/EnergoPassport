import { useState } from 'react';
import { AlertTriangle } from 'lucide-react';
import type { PostOfficeSummary, Region } from '../../api/types';
import { contourScore, CONTOUR_TITLES, type Contour } from '../../lib/contour';
import { formatNumber, formatRub, pluralRu } from '../../lib/format';
import { CLIMATE_DESCRIPTIONS, labelOf } from '../../lib/labels';
import { LIGHT_COLORS, scoreLight, type Light } from '../../lib/score';
import { Badge } from '../ui/Badges';
import { LightDot, LightLegend } from '../ui/Score';

/** Сколько отделений показывать в карточке региона до раскрытия списка. */
const TILE_LIMIT = 16;
const LIGHTS: Light[] = ['red', 'amber', 'green'];

interface RegionSummary {
  id: number;
  name: string;
  region?: Region;
  offices: PostOfficeSummary[];
  score: number;
  costPerSqm: number;
  latitude: number;
}

const average = (values: number[]) =>
  values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : 0;

/** Группирует отделения по регионам и располагает регионы с севера на юг. */
function summarize(
  offices: PostOfficeSummary[],
  regions: Region[],
  contour: Contour,
  flagged: Set<number>,
): RegionSummary[] {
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
      // Сначала отделения с активной аномалией контура, затем по возрастанию индекса
      offices: [...list].sort(
        (a, b) =>
          Number(flagged.has(b.id)) - Number(flagged.has(a.id)) ||
          (contourScore(contour, a) ?? 100) - (contourScore(contour, b) ?? 100) ||
          a.postal_code.localeCompare(b.postal_code),
      ),
      score: average(list.map((o) => contourScore(contour, o) ?? 100)),
      costPerSqm: area > 0 ? totalCost / area : 0,
      // Регионы без координат уходят в конец списка
      latitude: latitudes.length ? average(latitudes) : -Infinity,
    };
  }).sort((a, b) => b.latitude - a.latitude || a.name.localeCompare(b.name, 'ru'));
}

function OfficeTile({
  office,
  contour,
  flagged,
  onSelect,
}: {
  office: PostOfficeSummary;
  contour: Contour;
  flagged: boolean;
  onSelect: (officeId: number) => void;
}) {
  const score = contourScore(contour, office) ?? 100;
  const dotColor = flagged ? LIGHT_COLORS.red : LIGHT_COLORS[scoreLight(score)];
  const label = `ОПС ${office.postal_code}, индекс ${formatNumber(score, 0)} из 100${
    flagged ? ', есть активные аномалии' : ''
  }`;
  return (
    <button
      type="button"
      onClick={() => onSelect(office.id)}
      title={`${office.name} · ${formatRub(office.total_cost_month_rub)}/мес`}
      aria-label={`${label}. Открыть паспорт`}
      className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-post-blue ${
        flagged
          ? 'border-rose-300 bg-rose-100 text-rose-950 hover:bg-rose-200/80'
          : 'border-transparent bg-white text-post-black hover:bg-post-light hover:text-post-navy'
      }`}
    >
      <span
        className="inline-block h-2 w-2 shrink-0 rounded-full"
        style={{ backgroundColor: dotColor }}
        aria-hidden="true"
      />
      <span className="font-semibold tabular-nums">{office.postal_code}</span>
      <span className={`tabular-nums ${flagged ? 'font-semibold text-rose-800' : 'text-slate-500'}`}>
        {formatNumber(score, 0)}
      </span>
      {flagged && <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-rose-700" aria-hidden="true" />}
    </button>
  );
}

function RegionCard({
  summary,
  contour,
  flagged,
  onSelect,
}: {
  summary: RegionSummary;
  contour: Contour;
  flagged: Set<number>;
  onSelect: (officeId: number) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const { region, offices, score } = summary;
  const tileLight = (o: PostOfficeSummary): Light =>
    flagged.has(o.id) ? 'red' : scoreLight(contourScore(contour, o) ?? 100);
  const lights = LIGHTS.map((light) => ({
    light,
    count: offices.filter((o) => tileLight(o) === light).length,
  }));
  const visible = expanded ? offices : offices.slice(0, TILE_LIMIT);
  const problems = offices.filter((o) => flagged.has(o.id)).length;

  const facts = [
    `${offices.length} ОПС`,
    region && labelOf(CLIMATE_DESCRIPTIONS, region.climate_zone),
    region &&
      `отопление ${region.heating_season_days} ${pluralRu(region.heating_season_days, ['день', 'дня', 'дней'])}`,
  ].filter(Boolean);

  return (
    <section className="rounded-2xl bg-post-surface/80 p-4" aria-label={summary.name}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h4 className="text-sm font-bold text-post-black">{summary.name}</h4>
          <p className="mt-0.5 text-xs text-post-metal">{facts.join(' · ')}</p>
        </div>
        <Badge tone={problems > 0 ? 'red' : 'green'} className="shrink-0">
          {problems > 0 ? `с аномалиями: ${problems}` : 'без аномалий'}
        </Badge>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1">
        <LightDot score={score} className="h-4 w-4" />
        <span className="text-2xl font-bold tabular-nums text-post-navy">{formatNumber(score, 0)}</span>
        <span className="text-xs text-slate-500">
          из 100 · все ресурсы: {formatRub(summary.costPerSqm)} за м² в месяц
        </span>
      </div>
      {/* Доли отделений по цветам «светофора» */}
      <div className="mt-2 flex h-2 gap-0.5 overflow-hidden rounded-full" aria-hidden="true">
        {lights
          .filter((item) => item.count > 0)
          .map((item) => (
            <div
              key={item.light}
              style={{ flexGrow: item.count, flexBasis: 0, backgroundColor: LIGHT_COLORS[item.light] }}
            />
          ))}
      </div>

      <div className="mt-3 flex flex-wrap gap-1.5">
        {visible.map((office) => (
          <OfficeTile
            key={office.id}
            office={office}
            contour={contour}
            flagged={flagged.has(office.id)}
            onSelect={onSelect}
          />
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
  contour: Contour;
  /** Отделения с активными аномалиями выбранного контура. */
  flagged: Set<number>;
  onSelect: (officeId: number) => void;
}

/** «Светофор» сети: макрорегионы и регионы с севера на юг, отделения цветом по индексу. */
export function RegionsPanel({ offices, regions, contour, flagged, onSelect }: RegionsPanelProps) {
  const summaries = summarize(offices, regions, contour, flagged);
  const macroregions = new Map<string, RegionSummary[]>();
  for (const summary of summaries) {
    const name = summary.region?.macroregion ?? 'Без макрорегиона';
    macroregions.set(name, [...(macroregions.get(name) ?? []), summary]);
  }

  return (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
      {[...macroregions.entries()].map(([name, list]) => (
        // Макрорегион из одного региона занимает половину строки, остальные — всю
        <div key={name} className={list.length > 1 ? 'md:col-span-2' : undefined}>
          <h3 className="mb-2 flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
            <LightDot score={average(list.flatMap((s) => s.offices.map((o) => contourScore(contour, o) ?? 100)))} />
            {name}
          </h3>
          <div className={`grid grid-cols-1 items-start gap-3 ${list.length > 1 ? 'md:grid-cols-2' : ''}`}>
            {list.map((summary) => (
              <RegionCard
                key={summary.id}
                summary={summary}
                contour={contour}
                flagged={flagged}
                onSelect={onSelect}
              />
            ))}
          </div>
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 md:col-span-2">
        <span className="text-[11px] font-medium text-slate-600">
          Индекс «{CONTOUR_TITLES[contour]}»:
        </span>
        <LightLegend />
        <span className="inline-flex items-center gap-1 text-[11px] text-slate-600">
          <AlertTriangle className="h-3 w-3 text-rose-700" aria-hidden="true" />
          красная плитка — активная аномалия этого контура
        </span>
      </div>
    </div>
  );
}
