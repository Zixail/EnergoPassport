import type { InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from 'react';
import { Select } from './Field';

export interface Option {
  value: string;
  label: string;
}

type OptionSelectProps = Omit<SelectHTMLAttributes<HTMLSelectElement>, 'children'> & {
  options: Option[];
  placeholder?: string;
};

/**
 * Выпадающий список по массиву вариантов.
 * Если текущего значения нет среди вариантов (например, его удалили из справочника),
 * оно всё равно показывается, чтобы форма редактирования ничего не теряла.
 */
export function OptionSelect({ options, placeholder, value, ...rest }: OptionSelectProps) {
  const known =
    value === undefined || value === '' || options.some((o) => String(o.value) === String(value));
  return (
    <Select value={value} {...rest}>
      {placeholder !== undefined && <option value="">{placeholder}</option>}
      {!known && <option value={String(value)}>{String(value)}</option>}
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </Select>
  );
}

type CheckboxFieldProps = Omit<InputHTMLAttributes<HTMLInputElement>, 'type'> & {
  label: string;
  hint?: ReactNode;
};

export function CheckboxField({ label, hint, className = '', ...rest }: CheckboxFieldProps) {
  return (
    <label
      className={`flex cursor-pointer items-start gap-2.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm ${className}`}
    >
      <input
        type="checkbox"
        className="mt-0.5 h-4 w-4 rounded border-slate-300 accent-post-blue"
        {...rest}
      />
      <span>
        <span className="font-medium text-slate-800">{label}</span>
        {hint && <span className="block text-[11px] text-slate-500">{hint}</span>}
      </span>
    </label>
  );
}

export function optionsFromMap(map: Record<string, string>): Option[] {
  return Object.entries(map).map(([value, label]) => ({ value, label }));
}
