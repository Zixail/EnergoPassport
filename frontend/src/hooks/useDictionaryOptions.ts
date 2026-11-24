import { useMemo } from 'react';
import { optionsFromMap, type Option } from '../components/ui/Controls';
import { useDictionaries } from './queries';

/**
 * Варианты для выпадающего списка из настраиваемого справочника (No-Code).
 * Пока справочник не загрузился или пуст, берутся встроенные подписи.
 */
export function useDictionaryOptions(group: string, fallback: Record<string, string>): Option[] {
  const { data } = useDictionaries();

  return useMemo(() => {
    const items = (data?.items ?? []).filter((item) => item.dict_group === group && item.code);
    if (items.length === 0) {
      return optionsFromMap(fallback);
    }
    return items.map((item) => ({
      value: item.code as string,
      label: item.label ?? (item.code as string),
    }));
  }, [data, group, fallback]);
}
