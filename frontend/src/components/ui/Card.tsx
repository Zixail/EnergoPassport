import type { HTMLAttributes, ReactNode } from 'react';

export type CardTone = 'default' | 'blue' | 'green' | 'red' | 'amber';

const CARD_TONES: Record<CardTone, string> = {
  default: 'border-slate-200 bg-white',
  blue: 'border-blue-200 bg-post-light/60',
  green: 'border-emerald-200 bg-emerald-50/60',
  red: 'border-rose-200 bg-rose-50/50',
  amber: 'border-amber-200 bg-post-warm',
};

const LABEL_TONES: Record<CardTone, string> = {
  default: 'text-slate-500',
  blue: 'text-post-blue',
  green: 'text-emerald-800',
  red: 'text-rose-800',
  amber: 'text-slate-700',
};

const VALUE_TONES: Record<CardTone, string> = {
  default: 'text-post-navy',
  blue: 'text-post-blue',
  green: 'text-emerald-700',
  red: 'text-rose-700',
  amber: 'text-amber-700',
};

interface CardProps extends HTMLAttributes<HTMLDivElement> {
  tone?: CardTone;
  padding?: 'none' | 'sm' | 'md';
}

const PADDINGS = { none: '', sm: 'p-4', md: 'p-5' } as const;

export function Card({ tone = 'default', padding = 'md', className = '', children, ...rest }: CardProps) {
  return (
    <div
      className={`rounded-2xl border shadow-sm ${CARD_TONES[tone]} ${PADDINGS[padding]} ${className}`}
      {...rest}
    >
      {children}
    </div>
  );
}

export function CardTitle({
  children,
  hint,
  actions,
}: {
  children: ReactNode;
  hint?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 className="text-base font-semibold text-slate-900">{children}</h2>
        {hint && <p className="mt-0.5 text-xs text-slate-500">{hint}</p>}
      </div>
      {actions}
    </div>
  );
}

interface StatCardProps {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  tone?: CardTone;
}

/** Плитка показателя: подпись, крупное значение и пояснение. */
export function StatCard({ label, value, hint, tone = 'default' }: StatCardProps) {
  return (
    <Card tone={tone} padding="sm">
      <div className={`text-xs font-medium ${LABEL_TONES[tone]}`}>{label}</div>
      <div className={`mt-1 text-2xl font-bold ${VALUE_TONES[tone]}`}>{value}</div>
      {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
    </Card>
  );
}
