import type { FloorPlanZone, PostOfficeDetail } from '../../api/types';
import { formatDecimal, formatNumber } from '../../lib/format';

const ZONE_STYLES: Record<string, { fill: string; stroke: string }> = {
  client_hall: { fill: '#dbeafe', stroke: '#3b82f6' },
  parcel_storage: { fill: '#fef3c7', stroke: '#f59e0b' },
  tech_it: { fill: '#ede9fe', stroke: '#8b5cf6' },
  entry_vestibule: { fill: '#cffafe', stroke: '#06b6d4' },
};
const DEFAULT_STYLE = { fill: '#e2e8f0', stroke: '#64748b' };

interface Placed extends FloorPlanZone {
  px: number;
  py: number;
  pw: number;
  ph: number;
}

const PLAN_W = 100;
const PLAN_H = 54;

/** Раскладка зон: берём x/y/w/h из данных, а если их нет — делим площадь пропорционально. */
function layout(zones: FloorPlanZone[]): Placed[] {
  if (zones.every((z) => z.x !== undefined && z.y !== undefined && z.w !== undefined && z.h !== undefined)) {
    return zones.map((z) => ({
      ...z,
      px: ((z.x ?? 0) / 100) * PLAN_W,
      py: ((z.y ?? 0) / 100) * PLAN_H,
      pw: ((z.w ?? 0) / 100) * PLAN_W,
      ph: ((z.h ?? 0) / 100) * PLAN_H,
    }));
  }

  const sorted = [...zones].sort((a, b) => b.area_sqm - a.area_sqm);
  const total = sorted.reduce((sum, z) => sum + z.area_sqm, 0) || 1;
  if (sorted.length === 1) {
    return [{ ...sorted[0], px: 0, py: 0, pw: PLAN_W, ph: PLAN_H }];
  }
  const [main, ...rest] = sorted;
  const mainWidth = Math.min(70, Math.max(40, (main.area_sqm / total) * PLAN_W));
  const restTotal = rest.reduce((sum, z) => sum + z.area_sqm, 0) || 1;
  const placed: Placed[] = [{ ...main, px: 0, py: 0, pw: mainWidth, ph: PLAN_H }];
  let y = 0;
  for (const zone of rest) {
    const h = (zone.area_sqm / restTotal) * PLAN_H;
    placed.push({ ...zone, px: mainWidth, py: y, pw: PLAN_W - mainWidth, ph: h });
    y += h;
  }
  return placed;
}

/** Схема помещения по зонам из паспорта (`floor_plan_json`): площади видны наглядно. */
export function FloorPlan({ office }: { office: PostOfficeDetail }) {
  const zones = office.floor_plan_json?.zones ?? [];

  if (zones.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 bg-post-surface/50 p-6 text-center text-xs text-slate-600">
        <div className="font-semibold text-post-black">Поэтажная экспликация зон ещё не загружена</div>
        <p className="mt-1 text-post-metal">
          В карточке из 1С указана только общая площадь ({formatDecimal(office.area_sqm, 1)} м², потолки{' '}
          {formatDecimal(office.ceiling_height_m ?? 3, 1)} м). Разбивка на клиентский зал и подсобные зоны поступает при инвентаризации БТИ/АХД.
        </p>
      </div>
    );
  }

  const placed = layout(zones);
  const total = zones.reduce((sum, z) => sum + z.area_sqm, 0);
  const hasCurtain = (office.equipment ?? []).some((eq) => eq.category === 'thermal_curtain');
  const vestibuleH = office.has_cold_extension ? 7 : 0;

  return (
    <div className="space-y-3">
      <svg
        viewBox={`-1 -1 ${PLAN_W + 2} ${PLAN_H + vestibuleH + 2}`}
        className="w-full rounded-xl bg-slate-50"
        role="img"
        aria-label="Схема зон помещения"
      >
        {placed.map((zone) => {
          const style = ZONE_STYLES[zone.code] ?? DEFAULT_STYLE;
          const share = (zone.area_sqm / total) * 100;
          return (
            <g key={zone.code}>
              <rect
                x={zone.px}
                y={zone.py}
                width={zone.pw}
                height={zone.ph}
                fill={style.fill}
                stroke={style.stroke}
                strokeWidth={0.6}
              />
              <text x={zone.px + 2} y={zone.py + 5} fontSize={3.4} fontWeight={700} fill="#0f172a">
                {zone.title}
              </text>
              <text x={zone.px + 2} y={zone.py + 9.5} fontSize={3} fill="#475569">
                {formatNumber(zone.area_sqm, 1)} м² · {formatNumber(share, 0)}%
              </text>
            </g>
          );
        })}

        {office.has_cold_extension && (
          <g>
            <rect
              x={4}
              y={PLAN_H}
              width={36}
              height={vestibuleH}
              fill="#e0f2fe"
              stroke="#0284c7"
              strokeWidth={0.5}
              strokeDasharray="1.5 1"
            />
            <text x={6} y={PLAN_H + 4.4} fontSize={2.8} fill="#075985" fontWeight={600}>
              Холодный тамбур{hasCurtain ? ' + тепловая завеса' : ''}
            </text>
          </g>
        )}
      </svg>

      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-500">
        <span>Всего по паспорту: {formatNumber(total, 1)} м²</span>
        <span>Высота потолков: {formatDecimal(office.ceiling_height_m ?? 3, 1)} м</span>
        {office.has_cold_extension && !hasCurtain && (
          <span className="font-medium text-amber-700">
            Тамбур без тепловой завесы: возможные теплопотери
          </span>
        )}
      </div>
    </div>
  );
}
