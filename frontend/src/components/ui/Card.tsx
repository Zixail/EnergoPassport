import type { HTMLAttributes, ReactNode } from 'react';

export type CardTone = 'default' | 'blue' | 'green' | 'red' | 'amber';

// Мягкие плоские подложки в духе pochta.ru — без тяжёлых теней и лишних рамок
const CARD_TONES: Record<CardTone, string> = {
  default: 'bg-post-surface/65',
  blue: 'bg-post-light',
  green: 'bg-emerald-50/70',
  red: 'bg-rose-50/60',
  amber: 'bg-amber-50/60',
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
      className={`rounded-2xl ${CARD_TONES[tone]} ${PADDINGS[padding]} ${className}`}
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
    <div className="mb-4 flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 className="text-[18px] font-bold tracking-[-0.02em] text-post-black">{children}</h2>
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

/** Открытый типографический блок показателя без рамочной «коробки» — как блок цифр на pochta.ru/business. */
export function StatCard({ label, value, hint, tone = 'default' }: StatCardProps) {
  return (
    <div className="flex flex-col justify-between">
      <div className="text-xs font-medium text-post-metal">{label}</div>
      <div className={`mt-1.5 text-[28px] font-bold leading-tight tracking-[-0.03em] tabular-nums ${VALUE_TONES[tone]}`}>
        {value}
      </div>
      {hint && <div className="mt-1 text-xs text-post-metal">{hint}</div>}
    </div>
  );
}
