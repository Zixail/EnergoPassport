import { useEffect, useRef } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import type { EfficiencyClass, PostOfficeSummary } from '../../api/types';
import { EFFICIENCY_CLASSES } from '../../lib/labels';
import { formatRub } from '../../lib/format';

export const CLASS_COLORS: Record<EfficiencyClass, string> = {
  A: '#10b981',
  B: '#84cc16',
  C: '#f59e0b',
  D: '#ef4444',
  E: '#be123c',
};

interface NetworkMapProps {
  offices: PostOfficeSummary[];
  onSelect: (officeId: number) => void;
  heightClass?: string;
}

/** Карта сети: цвет точки — класс A–E, красная обводка — есть активные аномалии. */
export function NetworkMap({ offices, onSelect, heightClass = 'h-[380px]' }: NetworkMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const layerRef = useRef<L.LayerGroup | null>(null);
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;

  // Создаём карту один раз
  useEffect(() => {
    if (!containerRef.current || mapRef.current) {
      return;
    }
    const map = L.map(containerRef.current, { zoomControl: true, scrollWheelZoom: false }).setView(
      [57, 40],
      4,
    );
    // Без префикса библиотеки (в нём значок флага); обязательная ссылка на OpenStreetMap остаётся
    map.attributionControl.setPrefix(false);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 18,
      attribution: '© OpenStreetMap',
    }).addTo(map);
    layerRef.current = L.layerGroup().addTo(map);
    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
      layerRef.current = null;
    };
  }, []);

  // Перерисовываем точки при смене данных
  useEffect(() => {
    const map = mapRef.current;
    const layer = layerRef.current;
    if (!map || !layer) {
      return;
    }
    layer.clearLayers();
    const points: L.LatLngTuple[] = [];

    for (const office of offices) {
      if (office.lat === undefined || office.lat === null || office.lon === undefined || office.lon === null) {
        continue;
      }
      const hasAnomaly = office.active_anomalies_count > 0;
      const marker = L.circleMarker([office.lat, office.lon], {
        radius: hasAnomaly ? 10 : 8,
        color: hasAnomaly ? '#be123c' : '#ffffff',
        weight: hasAnomaly ? 3 : 2,
        fillColor: CLASS_COLORS[office.efficiency_class],
        fillOpacity: 0.95,
      });

      // Содержимое окна собираем через DOM, без innerHTML
      const box = document.createElement('div');
      box.style.minWidth = '190px';
      const title = document.createElement('div');
      title.style.fontWeight = '700';
      title.textContent = `ОПС ${office.postal_code} · класс ${office.efficiency_class}`;
      const name = document.createElement('div');
      name.style.fontSize = '12px';
      name.textContent = office.name;
      const meta = document.createElement('div');
      meta.style.cssText = 'font-size:12px;color:#475569;margin:4px 0 6px';
      meta.textContent = `${formatRub(office.total_cost_month_rub)}/мес · аномалий: ${office.active_anomalies_count}`;
      const open = document.createElement('button');
      open.type = 'button';
      open.textContent = 'Открыть паспорт';
      open.style.cssText =
        'background:#0055A5;color:#fff;border:0;border-radius:6px;padding:4px 10px;font-size:12px;font-weight:600;cursor:pointer';
      open.addEventListener('click', () => onSelectRef.current(office.id));
      box.append(title, name, meta, open);

      marker.bindPopup(box);
      marker.bindTooltip(`${office.postal_code}`, { direction: 'top' });
      marker.addTo(layer);
      points.push([office.lat, office.lon]);
    }

    if (points.length > 0) {
      map.fitBounds(L.latLngBounds(points), { padding: [30, 30], maxZoom: 9 });
    }
  }, [offices]);

  return (
    <div>
      <div
        ref={containerRef}
        // isolate + z-0: слои карты (z-index до 1000) не выходят поверх шапки и окон
        className={`${heightClass} relative isolate z-0 w-full overflow-hidden rounded-xl border border-slate-200 bg-slate-100`}
      />
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-600">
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
      </div>
    </div>
  );
}
