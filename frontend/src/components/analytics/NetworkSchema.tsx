import { useMemo, useState, type KeyboardEvent } from 'react';
import type { EfficiencyClass, PostOfficeSummary } from '../../api/types';
import { formatRub } from '../../lib/format';
import { EFFICIENCY_CLASSES } from '../../lib/labels';
import { EfficiencyBadge } from '../ui/Badges';
import { Button } from '../ui/Button';

export const CLASS_COLORS: Record<EfficiencyClass, string> = {
  A: '#10b981',
  B: '#84cc16',
  C: '#f59e0b',
  D: '#ef4444',
  E: '#be123c',
};

const WIDTH = 200;
const HEIGHT = 140;
const PADDING = 16;
const MIN_GAP = 19;

interface Dot {
  office: PostOfficeSummary;
  x: number;
  y: number;
}

interface RegionGroup {
  id: number;
  name: string;
  offices: PostOfficeSummary[];
  latitude: number;
}

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

/**
 * Расставляет отделения внутри блока региона по их координатам,
 * а совпавшие точки раздвигает, чтобы каждую можно было выбрать.
 */
function placeDots(offices: PostOfficeSummary[]): Dot[] {
  const lats = offices.map((o) => o.lat).filter((v): v is number => typeof v === 'number');
  const lons = offices.map((o) => o.lon).filter((v): v is number => typeof v === 'number');
  const scale = (value: number | undefined, values: number[], size: number) => {
    const min = Math.min(...values);
    const max = Math.max(...values);
    if (value === undefined || value === null || values.length === 0 || max - min < 1e-6) {
      return size / 2;
    }
    return PADDING + ((value - min) / (max - min)) * (size - 2 * PADDING);
  };

  const dots: Dot[] = offices.map((office, index) => ({
    office,
    // крошечный разнос по кругу, чтобы одинаковые координаты могли разойтись
    x: scale(office.lon, lons, WIDTH) + Math.cos(index * 2.4) * 0.8,
    y: HEIGHT - scale(office.lat, lats, HEIGHT) + Math.sin(index * 2.4) * 0.8,
  }));

  for (let step = 0; step < 200; step += 1) {
    let moved = false;
    for (let i = 0; i < dots.length; i += 1) {
      for (let j = i + 1; j < dots.length; j += 1) {
        const dx = dots[j].x - dots[i].x;
        const dy = dots[j].y - dots[i].y;
        const distance = Math.hypot(dx, dy) || 0.01;
        if (distance < MIN_GAP) {
          const push = (MIN_GAP - distance) / 2;
          const ux = dx / distance;
          const uy = dy / distance;
          dots[i].x = clamp(dots[i].x - ux * push, PADDING, WIDTH - PADDING);
          dots[i].y = clamp(dots[i].y - uy * push, PADDING, HEIGHT - PADDING);
          dots[j].x = clamp(dots[j].x + ux * push, PADDING, WIDTH - PADDING);
          dots[j].y = clamp(dots[j].y + uy * push, PADDING, HEIGHT - PADDING);
          moved = true;
        }
      }
    }
    if (!moved) {
      break;
    }
  }
  return dots;
}

function groupByRegion(offices: PostOfficeSummary[]): RegionGroup[] {
  const groups = new Map<number, RegionGroup>();
  for (const office of offices) {
    const group = groups.get(office.region_id) ?? {
      id: office.region_id,
      name: office.region_name,
      offices: [],
      latitude: 0,
    };
    group.offices.push(office);
    groups.set(office.region_id, group);
  }
  return [...groups.values()]
    .map((group) => {
      const lats = group.offices.map((o) => o.lat).filter((v): v is number => typeof v === 'number');
      return {
        ...group,
        latitude: lats.length ? lats.reduce((sum, v) => sum + v, 0) / lats.length : -90,
      };
    })
    .sort((a, b) => b.latitude - a.latitude); // с севера на юг
}

interface NetworkSchemaProps {
  offices: PostOfficeSummary[];
  onSelect: (officeId: number) => void;
}

/**
 * Нейтральная схема сети: блок на каждый регион, точки отделений внутри.
 * Без географической подложки и внешних картографических сервисов, работает без интернета.
 */
export function NetworkSchema({ offices, onSelect }: NetworkSchemaProps) {
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const regions = useMemo(
    () => groupByRegion(offices).map((region) => ({ ...region, dots: placeDots(region.offices) })),
    [offices],
  );
  const selected = offices.find((o) => o.id === selectedId);

  const handleKey = (event: KeyboardEvent, id: number) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      setSelectedId(id);
    }
  };

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {regions.map((region) => {
          const anomalies = region.offices.reduce((sum, o) => sum + o.active_anomalies_count, 0);
          return (
            <div key={region.id} className="rounded-xl border border-slate-200 bg-post-surface p-3">
              <div className="text-sm font-semibold leading-snug text-post-navy">{region.name}</div>
              <div className="mt-0.5 text-[11px] text-slate-500">
                {region.offices.length} ОПС ·{' '}
                <span className={anomalies > 0 ? 'font-semibold text-rose-700' : ''}>
                  аномалий: {anomalies}
                </span>
              </div>

              <div className="mt-2 flex h-1.5 overflow-hidden rounded-full bg-slate-200">
                {EFFICIENCY_CLASSES.map((cls) => {
                  const count = region.offices.filter((o) => o.efficiency_class === cls).length;
                  return count ? (
                    <span
                      key={cls}
                      title={`Класс ${cls}: ${count}`}
                      style={{ flexGrow: count, backgroundColor: CLASS_COLORS[cls] }}
                    />
                  ) : null;
                })}
              </div>

              <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} className="mt-2 w-full rounded-lg bg-white">
                {region.dots.map(({ office, x, y }) => {
                  const hasAnomaly = office.active_anomalies_count > 0;
                  const isSelected = office.id === selectedId;
                  const label = `ОПС ${office.postal_code}, класс ${office.efficiency_class}${
                    hasAnomaly ? ', есть аномалии' : ''
                  }`;
                  return (
                    <g
                      key={office.id}
                      role="button"
                      tabIndex={0}
                      aria-label={label}
                      onClick={() => setSelectedId(office.id)}
                      onKeyDown={(event) => handleKey(event, office.id)}
                      className="cursor-pointer outline-none"
                    >
                      <title>{label}</title>
                      {isSelected && (
                        <circle cx={x} cy={y} r={11.5} fill="none" stroke="#19376D" strokeWidth={2} />
                      )}
                      <circle
                        cx={x}
                        cy={y}
                        r={hasAnomaly ? 7 : 6.5}
                        fill={CLASS_COLORS[office.efficiency_class]}
                        stroke={hasAnomaly ? '#be123c' : '#ffffff'}
                        strokeWidth={hasAnomaly ? 2.5 : 1.5}
                      />
                    </g>
                  );
                })}
              </svg>
            </div>
          );
        })}
      </div>

      <div className="flex min-h-[52px] flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs">
        {selected ? (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <EfficiencyBadge value={selected.efficiency_class} />
              <span className="font-semibold text-post-navy">{selected.name}</span>
              <span className="text-slate-500">
                {formatRub(selected.total_cost_month_rub)}/мес · аномалий:{' '}
                {selected.active_anomalies_count}
              </span>
            </div>
            <Button size="sm" onClick={() => onSelect(selected.id)}>
              Открыть паспорт
            </Button>
          </>
        ) : (
          <span className="text-slate-500">Нажмите на точку, чтобы увидеть отделение.</span>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-600">
        {EFFICIENCY_CLASSES.map((cls) => (
          <span key={cls} className="inline-flex items-center gap-1">
            <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: CLASS_COLORS[cls] }} />
            класс {cls}
          </span>
        ))}
        <span className="inline-flex items-center gap-1">
          <span className="h-2.5 w-2.5 rounded-full border-2 border-rose-700 bg-white" />
          есть аномалии
        </span>
        <span className="text-slate-400">Регионы расположены с севера на юг.</span>
      </div>
    </div>
  );
}
