import { useState } from 'react';
import { ChevronRight } from 'lucide-react';
import type { NetworkOverview, PostOfficeSummary } from '../../api/types';
import { contourScore, CONTOUR_TITLES, type Contour } from '../../lib/contour';
import { formatNumber } from '../../lib/format';
import { ScoreValue } from '../ui/Score';
import { EmptyState } from '../ui/States';

/** Сколько отделений показывать в рейтинге до раскрытия. */
const ROW_LIMIT = 10;

interface Row {
  key: string;
  name: string;
  offices?: number;
  score?: number;
  total?: number;
  completeness?: number;
  open: () => void;
}

interface RatingsPanelProps {
  overview: NetworkOverview;
  offices: PostOfficeSummary[];
  contour: Contour;
  onSelectOffice: (officeId: number) => void;
}

/** Рейтинг на четырёх уровнях: РФ → макрорегион → филиал УФПС → отделение. */
export function RatingsPanel({ overview, offices, contour, onSelectOffice }: RatingsPanelProps) {
  const [macro, setMacro] = useState<string | null>(null);
  const [ufps, setUfps] = useState<string | null>(null);
  const [worstFirst, setWorstFirst] = useState(true);
  const [expanded, setExpanded] = useState(false);

  const branch = overview.ufps_summary?.find((u) => u.name === ufps);
  let rows: Row[];
  let columnTitle: string;
  if (branch) {
    columnTitle = 'Отделение';
    rows = offices
      .filter((o) => branch.region_ids?.includes(o.region_id))
      .map((o) => ({
        key: String(o.id),
        name: o.name,
        score: contourScore(contour, o),
        total: o.efficiency_score,
        completeness: o.passport_completeness_pct,
        open: () => onSelectOffice(o.id),
      }));
  } else {
    columnTitle = macro ? 'Филиал УФПС' : 'Макрорегион';
    const source = macro
      ? (overview.ufps_summary ?? []).filter((u) => u.macroregion === macro)
      : (overview.macroregions_summary ?? []);
    rows = source.map((item) => ({
      key: item.name,
      name: item.name,
      offices: item.offices_count,
      score: contourScore(contour, item),
      total: item.efficiency_score,
      completeness: item.passport_completeness_pct,
      open: () => {
        setExpanded(false);
        if (macro) setUfps(item.name);
        else setMacro(item.name);
      },
    }));
  }
  rows.sort((a, b) => ((a.score ?? 100) - (b.score ?? 100)) * (worstFirst ? 1 : -1));
  const visible = expanded ? rows : rows.slice(0, ROW_LIMIT);

  const crumbs = [
    { label: 'РФ', open: () => { setMacro(null); setUfps(null); } },
    ...(macro ? [{ label: macro, open: () => setUfps(null) }] : []),
    ...(ufps ? [{ label: ufps, open: () => undefined }] : []),
  ];

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <nav aria-label="Уровень рейтинга" className="flex flex-wrap items-center gap-1 text-xs">
          {crumbs.map((crumb, index) => (
            <span key={crumb.label} className="inline-flex items-center gap-1">
              {index > 0 && <ChevronRight className="h-3 w-3 text-slate-400" aria-hidden="true" />}
              {index === crumbs.length - 1 ? (
                <b className="text-post-navy">{crumb.label}</b>
              ) : (
                <button type="button" onClick={crumb.open} className="font-semibold text-post-blue hover:underline">
                  {crumb.label}
                </button>
              )}
            </span>
          ))}
        </nav>
        <div className="flex gap-1.5">
          {[
            { worst: true, label: 'Сначала проблемные' },
            { worst: false, label: 'Сначала лучшие' },
          ].map((option) => (
            <button
              key={option.label}
              type="button"
              aria-pressed={worstFirst === option.worst}
              onClick={() => setWorstFirst(option.worst)}
              className={`rounded-lg px-2.5 py-1 text-xs font-medium ${
                worstFirst === option.worst
                  ? 'bg-post-blue text-white'
                  : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
              }`}
            >
              {option.label}
            </button>
          ))}
        </div>
      </div>

      <div className="mt-3 overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-200 text-slate-500">
            <tr>
              <th className="py-2 pr-2 font-medium">№</th>
              <th className="py-2 pr-3 font-medium">{columnTitle}</th>
              {!branch && <th className="py-2 pr-3 font-medium">ОПС</th>}
              <th className="py-2 pr-3 font-medium">{CONTOUR_TITLES[contour]}</th>
              <th className="py-2 pr-3 font-medium">Общий индекс</th>
              <th className="py-2 font-medium">Паспорта</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {visible.map((row, index) => (
              <tr key={row.key} className="hover:bg-post-light/50">
                <td className="py-2 pr-2 text-slate-400">{index + 1}</td>
                <td className="py-2 pr-3">
                  <button type="button" onClick={row.open} className="text-left font-semibold text-post-blue hover:underline">
                    {row.name}
                  </button>
                </td>
                {!branch && <td className="py-2 pr-3">{row.offices}</td>}
                <td className="py-2 pr-3">
                  <ScoreValue score={row.score} />
                </td>
                <td className="py-2 pr-3">
                  <ScoreValue score={row.total} />
                </td>
                <td className="py-2">
                  {row.completeness === undefined ? '—' : `${formatNumber(row.completeness, 0)}%`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length === 0 && <EmptyState title="Нет данных для рейтинга" />}
      {rows.length > ROW_LIMIT && (
        <button
          type="button"
          onClick={() => setExpanded((value) => !value)}
          className="mt-2 text-xs font-semibold text-post-blue hover:underline"
        >
          {expanded ? 'Свернуть' : `Показать все: ${rows.length}`}
        </button>
      )}
    </div>
  );
}
