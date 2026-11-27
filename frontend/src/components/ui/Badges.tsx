import type { ReactNode } from 'react';
import type { AnomalySeverity, EfficiencyClass, MaintenanceTaskStatus } from '../../api/types';
import {
  ANOMALY_STATUS_LABELS,
  SEVERITY_LABELS,
  TASK_STATUS_LABELS,
  labelOf,
} from '../../lib/labels';

export type BadgeTone = 'slate' | 'blue' | 'green' | 'amber' | 'red' | 'rose';

const BADGE_TONES: Record<BadgeTone, string> = {
  slate: 'border-slate-200 bg-slate-100 text-slate-700',
  blue: 'border-blue-200 bg-post-light text-post-blue',
  green: 'border-emerald-200 bg-emerald-100 text-emerald-800',
  amber: 'border-amber-200 bg-amber-100 text-amber-800',
  red: 'border-red-200 bg-red-100 text-red-800',
  rose: 'border-rose-200 bg-rose-100 text-rose-900',
};

export function Badge({
  tone = 'slate',
  className = '',
  children,
}: {
  tone?: BadgeTone;
  className?: string;
  children: ReactNode;
}) {
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-semibold ${BADGE_TONES[tone]} ${className}`}
    >
      {children}
    </span>
  );
}

const EFFICIENCY_TONES: Record<EfficiencyClass, string> = {
  A: 'border-emerald-300 bg-emerald-100 text-emerald-800',
  B: 'border-green-300 bg-green-100 text-green-800',
  C: 'border-amber-300 bg-amber-100 text-amber-800',
  D: 'border-red-300 bg-red-100 text-red-800',
  E: 'border-rose-300 bg-rose-100 text-rose-900',
};

export function EfficiencyBadge({
  value,
  prefix = 'Класс',
  large = false,
}: {
  value: EfficiencyClass;
  prefix?: string;
  large?: boolean;
}) {
  return (
    <span
      className={`inline-flex shrink-0 items-center whitespace-nowrap rounded-md border font-bold ${
        large ? 'rounded-lg px-3 py-1 text-sm' : 'px-2 py-0.5 text-xs'
      } ${EFFICIENCY_TONES[value]}`}
    >
      {prefix ? `${prefix}\u00A0${value}` : value}
    </span>
  );
}

const SEVERITY_TONES: Record<AnomalySeverity, BadgeTone> = {
  low: 'slate',
  medium: 'amber',
  high: 'red',
  critical: 'rose',
};

export function SeverityBadge({ value }: { value: AnomalySeverity }) {
  return <Badge tone={SEVERITY_TONES[value]}>{labelOf(SEVERITY_LABELS, value)}</Badge>;
}

const TASK_STATUS_TONES: Record<MaintenanceTaskStatus, BadgeTone> = {
  planned: 'amber',
  overdue: 'red',
  done: 'green',
};

export function TaskStatusBadge({ value }: { value: MaintenanceTaskStatus }) {
  return <Badge tone={TASK_STATUS_TONES[value]}>{labelOf(TASK_STATUS_LABELS, value)}</Badge>;
}

const ANOMALY_STATUS_TONES: Record<string, BadgeTone> = {
  open: 'rose',
  in_progress: 'amber',
  resolved: 'green',
  false_positive: 'slate',
};

export function AnomalyStatusBadge({ value }: { value: string }) {
  return (
    <Badge tone={ANOMALY_STATUS_TONES[value] ?? 'slate'}>
      {labelOf(ANOMALY_STATUS_LABELS, value)}
    </Badge>
  );
}
