/**
 * Русские подписи для кодов из API и справочников.
 * Неизвестный код (например, добавленный администратором) показывается как есть.
 */
import type { EfficiencyClass, TargetDepartment } from '../api/types';

export function labelOf(
  map: Record<string, string>,
  code?: string | null,
  fallback = '—',
): string {
  if (!code) {
    return fallback;
  }
  return map[code] ?? code;
}

export const OFFICE_TYPE_LABELS: Record<string, string> = {
  urban_standard: 'Городское стандартное',
  mkd_builtin: 'Встроенное в МКД',
  standalone: 'Отдельно стоящее здание',
  rural: 'Сельское',
  sorting_hub: 'Узел сортировки / МСЦ',
};

export const WALL_MATERIAL_LABELS: Record<string, string> = {
  brick: 'Кирпич',
  panel: 'Ж/б панель',
  monolith: 'Монолит / газобетон',
  wood: 'Деревянный брус',
};

export const WINDOW_TYPE_LABELS: Record<string, string> = {
  wood_old: 'Старые деревянные рамы',
  pvc_single: 'ПВХ, однокамерные',
  pvc_energy: 'Энергосберегающий ПВХ',
};

export const HEATING_SOURCE_LABELS: Record<string, string> = {
  central_tso: 'Центральное (ТСО)',
  own_gas_boiler: 'Собственная газовая котельная',
  electric_heating: 'Электрическое отопление',
};

export const RESOURCE_LABELS: Record<string, string> = {
  electricity: 'Электроэнергия',
  heat: 'Тепло',
  cold_water: 'Холодная вода',
  hot_water: 'Горячая вода',
  gas: 'Газ',
};

export const EQUIPMENT_CATEGORY_LABELS: Record<string, string> = {
  lighting: 'Освещение',
  it_server: 'ИТ-оборудование',
  cash_desk: 'Кассы и терминалы',
  hvac: 'Кондиционирование / вентиляция',
  thermal_curtain: 'Тепловая завеса',
  heater: 'Электрообогреватель',
};

export const EQUIPMENT_CONDITION_LABELS: Record<string, string> = {
  ok: 'исправно',
  wear: 'износ',
  needs_replacement: 'требует замены',
};

export const CLIMATE_ZONE_LABELS: Record<string, string> = {
  north: 'Север',
  temperate: 'Умеренная',
  continental: 'Континентальная',
  south: 'Юг',
};

export const TASK_TYPE_LABELS: Record<string, string> = {
  cleaning: 'Уборка',
  maintenance: 'Плановое ТО',
  verification: 'Поверка счётчика',
  repair: 'Ремонт',
};

export const TASK_STATUS_LABELS: Record<string, string> = {
  planned: 'Запланировано',
  overdue: 'Просрочено',
  done: 'Выполнено',
};

export const SEVERITY_LABELS: Record<string, string> = {
  low: 'Низкая',
  medium: 'Средняя',
  high: 'Высокая',
  critical: 'Критическая',
};

export const ANOMALY_STATUS_LABELS: Record<string, string> = {
  open: 'Открыта',
  in_progress: 'В работе',
  resolved: 'Устранена',
  false_positive: 'Ложное срабатывание',
};

export const ANOMALY_CODE_LABELS: Record<string, string> = {
  illegal_tap_mining: 'Несанкционированное подключение',
  overheat_open_windows: 'Перетоп',
  envelope_heat_loss: 'Теплопотери здания',
  water_leak: 'Утечка воды',
  it_no_sleep: 'ИТ без ночного режима',
  staff_microclimate_risk: 'Риск микроклимата',
  warm_winter_trap: 'Скрытый перерасход в тёплую зиму',
  overconsumption_spike: 'Скачок расхода',
  overconsumption: 'Перерасход',
};

export const READING_SOURCE_LABELS: Record<string, string> = {
  manual: 'Вручную',
  excel_import: 'Импорт файла',
  ocr: 'Фото (OCR)',
};

export const DEPARTMENT_LABELS: Record<TargetDepartment, string> = {
  maintenance: 'Эксплуатация (АХД)',
  security: 'Безопасность (СБ/ИБ)',
  it: 'ИТ-служба',
  hr: 'HR и охрана труда',
};

export const CUSTOM_FIELD_ENTITY_LABELS: Record<string, string> = {
  post_office: 'Отделение',
  equipment: 'Оборудование',
  maintenance_task: 'Работа в журнале',
  resource_type: 'Вид ресурса',
};

export const CUSTOM_FIELD_TYPE_LABELS: Record<string, string> = {
  text: 'текст',
  number: 'число',
  date: 'дата',
  boolean: 'да/нет',
};

export const EFFICIENCY_CLASSES: EfficiencyClass[] = ['A', 'B', 'C', 'D', 'E'];
