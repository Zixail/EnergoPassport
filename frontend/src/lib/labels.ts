/**
 * Русские подписи для кодов из API и справочников.
 * Неизвестный код (например, добавленный администратором) показывается как есть.
 */
import type { TargetDepartment } from '../api/types';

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

export const RESOURCE_UNITS_SHORT: Record<string, string> = {
  electricity: 'кВт·ч',
  heat: 'Гкал',
  cold_water: 'м³',
  hot_water: 'м³',
  gas: 'м³',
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

export const CLIMATE_DESCRIPTIONS: Record<string, string> = {
  north: 'северный климат',
  temperate: 'умеренный климат',
  continental: 'континентальный климат',
  south: 'южный климат',
};

export const TASK_TYPE_LABELS: Record<string, string> = {
  repair: 'Ремонт',
  maintenance: 'Плановое ТО',
  verification: 'Поверка счётчика',
  cleaning: 'Хозяйственные работы',
};

/** Профильные виды работ энергохозяйства АХД (без бытового клининга). */
export const ENERGY_TASK_TYPE_LABELS: Record<string, string> = {
  repair: 'Ремонт',
  maintenance: 'Плановое ТО',
  verification: 'Поверка счётчика',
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
  tso_underheating: 'Недогрев от ТСО',
  tso_return_temp_violation: 'Нарушение графика обратки ТСО',
  overconsumption_spike: 'Скачок расхода',
  overconsumption: 'Перерасход',
  antifraud_reading_tampering: 'Антифрод: подозрительная правка показаний',
  antifraud_fast_closure: 'Антифрод: слишком быстрое закрытие работы',
};

export const AUDIT_ACTION_LABELS: Record<string, string> = {
  office_created: 'Создано отделение',
  office_updated: 'Изменён паспорт отделения',
  equipment_added: 'Добавлено оборудование',
  reading_created: 'Внесено показание',
  reading_updated: 'Исправлено показание',
  readings_batch_import: 'Импорт показаний из файла',
  maintenance_task_created: 'Запланирована работа',
  maintenance_task_updated: 'Изменена работа',
  dictionary_item_added: 'Добавлено значение справочника',
  resource_type_added: 'Добавлен вид ресурса',
  custom_field_added: 'Добавлено пользовательское поле',
  auth_login_success: 'Вход в систему',
  auth_login_failed: 'Неудачная попытка входа',
  seed_initialized: 'Загружены демонстрационные данные',
  demo_stand_reset: 'Сброс и перегенерация демо-стенда',
  antifraud_reading_tampering: 'Антифрод: подозрительная правка показаний',
  antifraud_fast_closure: 'Антифрод: слишком быстрое закрытие работы',
  anomaly_status_updated: 'Изменён статус аномалии',
  anomaly_act_exported: 'Выгружен Акт по аномалии',
  tariff_created: 'Добавлен тариф',
  tariff_changed: 'Изменён тариф',
  verification_reminder_created: 'Создано напоминание о поверке',
  verification_reminder_overdue: 'Поверка просрочена',
};

export const AUDIT_ENTITY_LABELS: Record<string, string> = {
  post_office: 'отделение',
  equipment: 'оборудование',
  meter_reading: 'показание',
  maintenance_task: 'работа',
  dictionary: 'справочник',
  resource_type: 'вид ресурса',
  custom_field_def: 'поле',
  anomaly: 'аномалия',
  tariff: 'тариф',
  user: 'пользователь',
};

export const AUDIT_USER_LABELS: Record<string, string> = {
  sys_admin: 'Администратор системы',
  sysadmin_postcode: 'Администратор системы',
  'sysadmin_postcode (демо)': 'Администратор системы (демо)',
  system_bootstrap: 'Система (автозагрузка)',
  seed_loader: 'Система (импорт 1С)',
  system_seed: 'Система (импорт 1С)',
  eng_service: 'Инженер АХД / СБ / ИТ',
  'eng_security_service (демо)': 'Служба эксплуатации / СБ / ИТ (демо)',
  reg_director_nw: 'Директор макрорегиона',
  'macroregion_dir (демо)': 'Региональный менеджер (демо)',
  head_190013: 'Руководитель ОПС 190013',
  'head_ops (демо)': 'Руководитель АХО/АХД (демо)',
  operator_190013: 'Оператор ОПС 190013',
  'operator_ops (демо)': 'Сотрудник ОПС (демо)',
  unknown_account: 'Неизвестная учётная запись',
  anonymous: 'Неизвестная учётная запись',
};

export const OWNERSHIP_LABELS: Record<string, string> = {
  own_building: 'Собственное здание',
  rented_mkd: 'Аренда / жилой МКД',
};

/** Пользовательские поля из демо-данных, для которых может не быть определения в справочнике. */
export const KNOWN_CUSTOM_FIELD_LABELS: Record<string, string> = {
  has_accessible_ramp: 'Пандус для маломобильных посетителей',
  tso_contract_number: 'Номер договора с ТСО',
  uk_company_name: 'Управляющая компания / ТСО',
  has_night_security_alarm: 'Постановка на ночную пультовую охрану',
  inventory_number: 'Инвентарный номер ОС',
  act_date: 'Дата акта выполненных работ',
  install_year: 'Год ввода в эксплуатацию',
  warranty_until: 'Гарантия на работы до',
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


/** Подпись внутри предложения: с маленькой буквы, но сокращения вроде «ПВХ» не меняются. */
function inSentence(label: string): string {
  return /^[А-ЯЁA-Z][а-яёa-z ]/.test(label) ? label[0].toLowerCase() + label.slice(1) : label;
}

/** Коды, которые бэкенд вставляет в готовые тексты (когорта близнецов, ответы ИИ). */
const CODES_IN_TEXT: Record<string, string> = Object.fromEntries(
  Object.entries({
    ...OFFICE_TYPE_LABELS,
    ...WALL_MATERIAL_LABELS,
    ...WINDOW_TYPE_LABELS,
    ...HEATING_SOURCE_LABELS,
    ...RESOURCE_LABELS,
    ...OWNERSHIP_LABELS,
    ...ANOMALY_CODE_LABELS,
  }).map(([code, label]) => [code, inSentence(label)]),
);

const CODE_PATTERN = new RegExp(`\\b(${Object.keys(CODES_IN_TEXT).join('|')})\\b`, 'g');

/** `urban_standard (стены: brick)` → `городское стандартное (стены: кирпич)` */
export function humanizeCodes(text: string): string {
  return text.replace(CODE_PATTERN, (code) => CODES_IN_TEXT[code] ?? code);
}
