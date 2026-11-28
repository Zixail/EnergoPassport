import { useDictionaries } from '../../hooks/queries';
import { cleanDisplayText, formatDate, formatDecimal } from '../../lib/format';
import { KNOWN_CUSTOM_FIELD_LABELS } from '../../lib/labels';

/** Поля ТСО уже выведены в основном блоке «Теплоснабжение и договор ТСО», поэтому не дублируются ниже. */
const DEDICATED_TSO_KEYS = new Set(['tso_contract_number']);

/** Значения пользовательских полей отделения плоской секцией без дублирования основных реквизитов. */
export function CustomFieldsView({
  values,
  tsoName,
}: {
  values: Record<string, unknown>;
  tsoName?: string | null;
}) {
  const dictionaries = useDictionaries();
  const definitions = (dictionaries.data?.custom_fields ?? []).filter(
    (def) => def.entity_type === 'post_office',
  );
  const cleanTso = cleanDisplayText(tsoName);

  const keys = [...new Set([...definitions.map((d) => d.field_key), ...Object.keys(values)])].filter(
    (key) => {
      if (DEDICATED_TSO_KEYS.has(key)) {
        return false;
      }
      // Не дублируем «Управляющая компания / ТСО», если значение совпадает с основным поставщиком тепла или пусто при заполненной ТСО
      if (key === 'uk_company_name') {
        const ukVal = cleanDisplayText(values[key] != null ? String(values[key]) : '');
        if (!ukVal || (cleanTso && ukVal === cleanTso)) {
          return false;
        }
      }
      return true;
    },
  );

  if (keys.length === 0) {
    return null;
  }

  const render = (key: string) => {
    const value = values[key];
    if (value === undefined || value === null || value === '') {
      return <span className="font-normal text-post-metal">Не заполнено</span>;
    }
    if (typeof value === 'boolean') {
      return value ? 'Да' : 'Нет';
    }
    if (typeof value === 'number') {
      return formatDecimal(value, 2);
    }
    const isDate = definitions.find((d) => d.field_key === key)?.field_type === 'date';
    return isDate ? formatDate(String(value)) : cleanDisplayText(String(value));
  };

  return (
    <div className="border-t border-post-border pt-4 text-xs">
      <h3 className="mb-1 text-xs font-bold text-post-black">Дополнительные реквизиты объекта</h3>
      <dl className="divide-y divide-post-border">
        {keys.map((key) => (
          <div key={key} className="flex flex-wrap justify-between gap-x-4 gap-y-0.5 py-2">
            <dt className="text-post-metal">
              {definitions.find((d) => d.field_key === key)?.field_label ??
                KNOWN_CUSTOM_FIELD_LABELS[key] ??
                'Дополнительный параметр'}
            </dt>
            <dd className="font-semibold text-post-black">{render(key)}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
