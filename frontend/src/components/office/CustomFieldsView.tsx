import { useDictionaries } from '../../hooks/queries';
import { cleanDisplayText, formatDate } from '../../lib/format';
import { KNOWN_CUSTOM_FIELD_LABELS } from '../../lib/labels';

/** Значения пользовательских полей отделения с понятными названиями. */
export function CustomFieldsView({ values }: { values: Record<string, unknown> }) {
  const dictionaries = useDictionaries();
  const definitions = (dictionaries.data?.custom_fields ?? []).filter(
    (def) => def.entity_type === 'post_office',
  );
  const keys = [...new Set([...definitions.map((d) => d.field_key), ...Object.keys(values)])];

  const render = (key: string) => {
    const value = values[key];
    if (value === undefined || value === null || value === '') {
      return <span className="text-slate-400">не заполнено</span>;
    }
    if (typeof value === 'boolean') {
      return value ? 'Да' : 'Нет';
    }
    const isDate = definitions.find((d) => d.field_key === key)?.field_type === 'date';
    return isDate ? formatDate(String(value)) : cleanDisplayText(String(value));
  };

  if (keys.length === 0) {
    return null;
  }

  return (
    <div className="rounded-2xl border border-post-border bg-post-surface/45 px-4 py-3 text-xs">
      <h3 className="mb-1 text-xs font-bold text-post-black">Дополнительные реквизиты объекта</h3>
      <dl className="divide-y divide-post-border">
        {keys.map((key) => (
          <div key={key} className="flex flex-wrap justify-between gap-x-4 gap-y-0.5 py-2">
            <dt className="text-post-metal">
              {definitions.find((d) => d.field_key === key)?.field_label ??
                KNOWN_CUSTOM_FIELD_LABELS[key] ??
                key}
            </dt>
            <dd className="font-semibold text-post-black">{render(key)}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
