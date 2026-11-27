import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from 'react';
import { Loader2 } from 'lucide-react';

type Variant = 'primary' | 'secondary' | 'ghost' | 'success' | 'danger';
type Size = 'sm' | 'md';

// Кнопки по токенам pochta.ru (ButtonWrapper: Golos 500, скругление 8px, мягкая лавандовая secondary без грубой рамки)
const VARIANTS: Record<Variant, string> = {
  primary:
    'bg-post-blue text-white hover:bg-post-navy active:bg-post-active focus-visible:ring-post-blue/35',
  secondary:
    'bg-post-surface text-post-black hover:bg-[#E4E6F5] active:bg-[#D6D8EB] focus-visible:ring-post-blue/25',
  ghost:
    'bg-transparent text-post-metal hover:bg-post-surface hover:text-post-black active:bg-[#E4E6F5] focus-visible:ring-post-blue/25',
  success:
    'bg-emerald-50 text-emerald-800 hover:bg-emerald-100 focus-visible:ring-emerald-400/40',
  danger:
    'bg-rose-600 text-white hover:bg-rose-700 focus-visible:ring-rose-400/40',
};

const SIZES: Record<Size, string> = {
  sm: 'gap-1.5 px-3 py-1.5 text-xs min-h-[32px]',
  md: 'gap-2 px-4 py-2 text-sm min-h-[40px]',
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
  loading?: boolean;
  icon?: ReactNode;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  {
    variant = 'primary',
    size = 'md',
    loading = false,
    icon,
    className = '',
    disabled,
    type = 'button',
    children,
    ...rest
  },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      disabled={disabled || loading}
      className={`inline-flex items-center justify-center rounded-[8px] font-medium transition focus:outline-none focus-visible:ring-2 disabled:cursor-not-allowed disabled:opacity-50 ${VARIANTS[variant]} ${SIZES[size]} ${className}`}
      {...rest}
    >
      {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : icon}
      {children}
    </button>
  );
});
