import {
  forwardRef,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from 'react';

// Поля ввода по образцу Inputstyles на pochta.ru (скругление 10px, мягкий контур #D6D8EB, синий фокус #1A34E8)
const CONTROL =
  'w-full rounded-[10px] border-[1.5px] border-post-inputBorder bg-white px-3 py-2 text-sm text-post-black placeholder:text-[#7E808F] transition hover:border-[#AFB1C0] focus:border-post-navy focus:outline-none focus:ring-2 focus:ring-post-blue/15 disabled:bg-post-surface disabled:text-post-metal';

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(
  function Input({ className = '', ...rest }, ref) {
    return <input ref={ref} className={`${CONTROL} ${className}`} {...rest} />;
  },
);

export const Select = forwardRef<HTMLSelectElement, SelectHTMLAttributes<HTMLSelectElement>>(
  function Select({ className = '', children, ...rest }, ref) {
    return (
      <select ref={ref} className={`${CONTROL} ${className}`} {...rest}>
        {children}
      </select>
    );
  },
);

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement>>(
  function Textarea({ className = '', ...rest }, ref) {
    return <textarea ref={ref} className={`${CONTROL} ${className}`} {...rest} />;
  },
);

interface FieldProps {
  label: string;
  required?: boolean;
  hint?: ReactNode;
  error?: string | null;
  children: ReactNode;
}

/** Подпись, поле ввода, подсказка и сообщение об ошибке — единый вид всех форм. */
export function Field({ label, required = false, hint, error, children }: FieldProps) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs font-medium text-post-black">
        {label}
        {required && <span className="text-rose-600"> *</span>}
      </span>
      {children}
      {hint && !error && <span className="mt-1 block text-[11px] text-post-metal">{hint}</span>}
      {error && <span className="mt-1 block text-[11px] font-medium text-rose-600">{error}</span>}
    </label>
  );
}
