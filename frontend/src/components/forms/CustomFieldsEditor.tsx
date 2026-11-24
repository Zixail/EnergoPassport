import type { CustomFieldEntityType } from '../../api/types';
import { useDictionaries } from '../../hooks/queries';
import { CheckboxField } from '../ui/Controls';
import { Field, Input } from '../ui/Field';

interface CustomFieldsEditorProps {
  entityType: CustomFieldEntityType;
  value: Record<string, unknown>;
  onChange: (next: Record<string, unknown>) => void;
}

/**
 * Поля, которые администратор добавил без программиста (справочник custom_field_defs).
 * Форма строится по определениям: текст, число, дата или «да/нет» — новое поле
 * появляется здесь сразу после создания в разделе «Справочники».
 */
export function CustomFieldsEditor({ entityType, value, onChange }: CustomFieldsEditorProps) {
  const { data } = useDictionaries();
  const defs = (data?.custom_fields ?? []).filter((def) => def.entity_type === entityType);

  if (defs.length === 0) {
    return null;
  }

  const setValue = (key: string, next: unknown) => {
    const copy = { ...value };
    if (next === undefined || next === '') {
      delete copy[key];
    } else {
      copy[key] = next;
    }
    onChange(copy);
  };

  return (
    <fieldset className="rounded-xl border border-dashed border-slate-300 p-3">
      <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
        Дополнительные поля
      </legend>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {defs.map((def) => {
          const current = value[def.field_key];

          if (def.field_type === 'boolean') {
            return (
              <CheckboxField
                key={def.id}
                label={def.field_label}
                checked={current === true}
                onChange={(e) => setValue(def.field_key, e.target.checked)}
              />
            );
          }

          return (
            <Field key={def.id} label={def.field_label} required={def.is_required}>
              {def.field_type === 'number' ? (
                <Input
                  type="number"
                  step="any"
                  required={def.is_required}
                  value={current === undefined || current === null ? '' : String(current)}
                  onChange={(e) =>
                    setValue(def.field_key, e.target.value === '' ? undefined : Number(e.target.value))
                  }
                />
              ) : (
                <Input
                  type={def.field_type === 'date' ? 'date' : 'text'}
                  required={def.is_required}
                  value={current === undefined || current === null ? '' : String(current)}
                  onChange={(e) => setValue(def.field_key, e.target.value)}
                />
              )}
            </Field>
          );
        })}
      </div>
    </fieldset>
  );
}
