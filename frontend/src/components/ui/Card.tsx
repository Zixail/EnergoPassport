import type { HTMLAttributes, ReactNode } from 'react';

export type CardTone = 'default' | 'blue' | 'green' | 'red' | 'amber';

const CARD_TONES: Record<CardTone, string> = {
  default: 'border-post-border/90 bg-white',
  blue: 'border-blue-100 bg-post-light',
  green: 'border-emerald-200/70 bg-emerald-50/60',
  red: 'border-rose-200/70 bg-rose-50/50',
  amber: 'border-amber-200/70 bg-amber-50/50',
};

const LABEL_TONES: Record<CardTone, string> = {
  default: 'text-post-metal',
  blue: 'text-post-navy',
  green: 'text-emerald-800',
  red: 'text-rose-800',
  amber: 'text-amber-900',
};

const VALUE_TONES: Record<CardTone, string> = {
  default: 'text-post-black',
  blue: 'text-post-navy',
  green: 'text-emerald-700',
  red: 'text-rose-700',
  amber: 'text-amber-700',
};

interface CardProps extends HTMLAttributes<HTMLDivElement> {
  tone?: CardTone;
  padding?: 'none' | 'sm' | 'md';
}

const PADDINGS = { none: '', sm: 'p-4', md: 'p-5 sm:p-6' } as const;

export function Card({ tone = 'default', padding = 'md', className = '', children, ...rest }: CardProps) {
  return (
    <div
      className={`rounded-[20px] border shadow-card ${CARD_TONES[tone]} ${PADDINGS[padding]} ${className}`}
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
    <div className="mb-3.5 flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 className="text-[17px] font-bold tracking-[-0.015em] text-post-black">{children}</h2>
        {hint && <p className="mt-0.5 text-xs text-post-metal">{hint}</p>}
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

/** Плитка КПЭ в духе pochta.ru/business: воздух, крупная цифра Golos Bold и спокойная подпись. */
export function StatCard({ label, value, hint, tone = 'default' }: StatCardProps) {
  return (
    <Card tone={tone} padding="sm" className="flex flex-col justify-between">
      <div className={`text-xs font-medium ${LABEL_TONES[tone]}`}>{label}</div>
      <div className={`mt-1.5 text-[26px] font-bold leading-tight tracking-[-0.025em] tabular-nums ${VALUE_TONES[tone]}`}>
        {value}
      </div>
      {hint && <div className="mt-1.5 text-xs text-post-metal">{hint}</div>}
    </Card>
  );
}
