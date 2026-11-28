import { formatNumber } from '../../lib/format';
import { LIGHT_COLORS, LIGHT_LABELS, scoreLight } from '../../lib/score';

export function LightDot({ score, className = 'h-2.5 w-2.5' }: { score: number; className?: string }) {
  const light = scoreLight(score);
  return (
    <span
      className={`inline-block shrink-0 rounded-full ${className}`}
      style={{ backgroundColor: LIGHT_COLORS[light] }}
      title={LIGHT_LABELS[light]}
      aria-hidden="true"
    />
  );
}

/** Индекс 0..100 с цветом «светофора»; пусто, если сервер его не прислал. */
export function ScoreValue({ score }: { score?: number }) {
  if (score === undefined) {
    return <span className="text-slate-400">—</span>;
  }
  return (
    <span className="inline-flex items-center gap-1.5 font-semibold tabular-nums">
      <LightDot score={score} />
      {formatNumber(score, 0)}
      <span className="sr-only">: {LIGHT_LABELS[scoreLight(score)]}</span>
    </span>
  );
}

export function LightLegend() {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-600">
      {(['green', 'amber', 'red'] as const).map((light) => (
        <span key={light} className="inline-flex items-center gap-1">
          <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: LIGHT_COLORS[light] }} />
          {LIGHT_LABELS[light]}
        </span>
      ))}
    </div>
  );
}
