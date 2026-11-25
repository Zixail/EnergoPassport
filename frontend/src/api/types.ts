/**
 * Строго типизированные контракты API по `docs/openapi.yaml` (v1.0.0)
 * Проект: Почта.ЭнергоПаспорт (PostCode Challenge 2.0 — Трек 3)
 */

export type RoleCode =
  | 'office_staff'
  | 'office_manager'
  | 'maintenance_service'
  | 'regional_manager'
  | 'admin';

export type EfficiencyClass = 'A' | 'B' | 'C' | 'D' | 'E';

export type ReadingSource = 'manual' | 'excel_import' | 'ocr';

export type TargetDepartment = 'maintenance' | 'security' | 'it' | 'hr';

export type AnomalySeverity = 'low' | 'medium' | 'high' | 'critical';

export type WhatIfMeasureCode =
  | 'led_upgrade'
  | 'weather_automation'
  | 'window_replacement'
  | 'thermal_curtain'
  | 'night_power_policy';

export type MaintenanceTaskType = 'cleaning' | 'maintenance' | 'verification' | 'repair';

export type MaintenanceTaskStatus = 'planned' | 'overdue' | 'done';

export type CustomFieldEntityType =
  | 'post_office'
  | 'equipment'
  | 'maintenance_task'
  | 'resource_type';

export type CustomFieldValueType = 'text' | 'number' | 'date' | 'boolean';

export interface HealthResponse {
  status: string;
  db: string;
  llm_provider: string;
  demo_mode: boolean;
}

export interface RoleOption {
  code: RoleCode;
  label: string;
  permissions: string[];
}

export interface AuthRolesResponse {
  current_role: RoleCode;
  available_roles: RoleOption[];
}

export interface UserProfile {
  id: number;
  username: string;
  full_name: string;
  role: RoleCode;
  region_id?: number | null;
  office_id?: number | null;
  auth_mode: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: 'bearer';
  expires_in: number;
  user: UserProfile;
}

export interface Region {
  id: number;
  code: string;
  name: string;
  climate_zone: string;
  base_indoor_temp_c?: number;
  heating_season_days: number;
}

export interface PostOfficeSummary {
  id: number;
  postal_code: string;
  name: string;
  region_id: number;
  region_name: string;
  office_type: string;
  address: string;
  lat?: number;
  lon?: number;
  area_sqm: number;
  monthly_visitors: number;
  efficiency_class: EfficiencyClass;
  specific_kwh_per_sqm: number;
  specific_gcal_per_sqm_hdd: number;
  cost_per_visitor_rub: number;
  total_cost_month_rub: number;
  active_anomalies_count: number;
}

export interface PostOfficeCreate {
  postal_code: string;
  name: string;
  region_id: number;
  office_type: string;
  address: string;
  lat?: number;
  lon?: number;
  area_sqm: number;
  ceiling_height_m?: number;
  floors_total?: number;
  floor_num?: number;
  wall_material?: string;
  window_type?: string;
  has_cold_extension?: boolean;
  heating_source?: string;
  has_weather_automation?: boolean;
  work_hours_per_week?: number;
  staff_count?: number;
  monthly_visitors?: number;
  responsible_name?: string;
  responsible_phone?: string;
  custom_fields?: Record<string, unknown>;
}

export type PostOfficeUpdate = Partial<PostOfficeCreate> & Record<string, unknown>;

export interface EquipmentCreate {
  category: string;
  name: string;
  quantity: number;
  power_kw: number;
  avg_hours_per_day?: number;
  heat_emission_ratio?: number;
  condition_status?: string;
  custom_fields?: Record<string, unknown>;
}

export interface Equipment extends EquipmentCreate {
  id: number;
  office_id: number;
}

export interface Meter {
  id: number;
  office_id: number;
  resource_code: string;
  resource_name: string;
  unit: string;
  serial_number: string;
  install_location?: string;
  next_verification_date: string;
  last_reading_value?: number;
}

export interface FloorPlanZone {
  code: string;
  title: string;
  area_sqm: number;
  /** Необязательная раскладка зоны на плане (в процентах от площади плана). */
  x?: number;
  y?: number;
  w?: number;
  h?: number;
}

export interface FloorPlan {
  zones: FloorPlanZone[];
}

export interface PostOfficeDetail extends PostOfficeSummary {
  floor_plan_json?: FloorPlan | null;
  ceiling_height_m?: number;
  floors_total?: number;
  floor_num?: number;
  wall_material?: string;
  window_type?: string;
  has_cold_extension?: boolean;
  heating_source?: string;
  has_weather_automation?: boolean;
  work_hours_per_week?: number;
  staff_count?: number;
  responsible_name?: string;
  responsible_phone?: string;
  photo_url?: string;
  internal_heat_gain_kw?: number;
  custom_fields?: Record<string, unknown>;
  equipment?: Equipment[];
  meters?: Meter[];
}

export interface MeterReadingCreate {
  meter_id: number;
  period: string;
  reading_value: number;
  night_share_pct?: number;
  outdoor_temp_c?: number;
  indoor_temp_c?: number;
  source?: ReadingSource;
  /** Замена счётчика: разрешает показание меньше предыдущего. */
  is_meter_replacement?: boolean;
}

export interface MeterReading {
  id: number;
  meter_id: number;
  office_id: number;
  resource_code: string;
  unit?: string;
  period: string;
  reading_value: number;
  consumption: number;
  night_share_pct?: number;
  outdoor_temp_c?: number;
  indoor_temp_c?: number;
  cost_rub: number;
  source: ReadingSource | string;
  anomaly_detected?: boolean;
}

export interface ReadingsImportResult {
  imported_rows: number;
  skipped_rows: number;
  errors: string[];
}

export interface OcrResult {
  recognized: boolean;
  confidence: number;
  resource_code: string;
  serial_number?: string;
  period?: string;
  reading_value: number;
  total_cost_rub?: number;
  raw_text?: string;
}

export interface ResourceCostItem {
  resource_code?: string;
  resource_name?: string;
  cost_rub?: number;
}

export interface DepartmentAlertsSummary {
  maintenance?: number;
  security?: number;
  it?: number;
  hr?: number;
}

export interface NetworkOverview {
  offices_count: number;
  total_cost_month_rub: number;
  potential_saving_year_rub: number;
  scaled_30k_saving_year_rub?: number;
  active_anomalies_count: number;
  overdue_tasks_count: number;
  cost_by_resource: ResourceCostItem[];
  alerts_by_department: DepartmentAlertsSummary;
}

export interface BenchmarkMetricItem {
  resource_code?: string;
  actual_per_sqm?: number;
  cohort_median_per_sqm?: number;
  diff_pct?: number;
}

export interface WeatherNormalizedTrendPoint {
  period?: string;
  outdoor_temp_c?: number;
  raw_consumption?: number;
  weather_normalized_consumption?: number;
  cohort_expected?: number;
}

export interface TwinBenchmarkResponse {
  office_id: number;
  cohort_description: string;
  metrics_comparison: BenchmarkMetricItem[];
  peers: PostOfficeSummary[];
  weather_normalized_trend: WeatherNormalizedTrendPoint[];
}

export interface AnomalyRecommendation {
  id: number;
  office_id: number;
  postal_code: string;
  office_name: string;
  resource_code: string;
  period: string;
  severity: AnomalySeverity;
  target_department: TargetDepartment;
  anomaly_code: string;
  actual_value: number;
  expected_twin_value: number;
  overconsumption_pct: number;
  potential_saving_rub_month: number;
  potential_saving_rub_year: number;
  explanation_ru: string;
  recommended_action_ru: string;
  est_capex_rub?: number;
  payback_months?: number;
  status: string;
}

export interface WhatIfRequest {
  office_ids?: number[];
  region_id?: number;
  measure_codes: WhatIfMeasureCode[];
  scale_to_network_size?: number;
}

export interface WhatIfMeasureBreakdown {
  measure_code?: string;
  measure_title?: string;
  capex_rub?: number;
  annual_saving_rub?: number;
  payback_months?: number;
}

export interface WhatIfResponse {
  selected_offices_count: number;
  total_capex_rub: number;
  annual_saving_rub: number;
  payback_months: number;
  scaled_network_size?: number;
  scaled_annual_saving_rub?: number;
  breakdown: WhatIfMeasureBreakdown[];
}

export interface MaintenanceTaskCreate {
  office_id: number;
  task_type: MaintenanceTaskType;
  title: string;
  contractor_name?: string;
  scheduled_date: string;
  cost_rub?: number;
  linked_anomaly_id?: number;
  notes?: string;
  custom_fields?: Record<string, unknown>;
}

export interface MaintenanceTask extends MaintenanceTaskCreate {
  id: number;
  postal_code: string;
  completed_date?: string;
  status: MaintenanceTaskStatus;
}

export interface MaintenanceTaskUpdate {
  status?: MaintenanceTaskStatus;
  completed_date?: string;
  notes?: string;
}

export interface ResourceTypeItem {
  id?: number;
  code?: string;
  name?: string;
  unit?: string;
  is_custom?: boolean;
}

export interface DictionaryItem {
  id?: number;
  dict_group?: string;
  code?: string;
  label?: string;
}

export interface DictionaryItemCreate {
  dict_group: string;
  code: string;
  label: string;
  unit?: string;
}

export interface CustomFieldDefCreate {
  entity_type: CustomFieldEntityType;
  field_key: string;
  field_label: string;
  field_type: CustomFieldValueType;
  is_required?: boolean;
}

export interface CustomFieldDef extends CustomFieldDefCreate {
  id: number;
}

export interface DictionariesBundle {
  resource_types: ResourceTypeItem[];
  items: DictionaryItem[];
  custom_fields: CustomFieldDef[];
}

export interface AiChatRequest {
  message: string;
  office_id?: number;
  region_id?: number;
}

export interface AiChatResponse {
  reply: string;
  provider: string;
  suggested_questions: string[];
}

export interface AuditLogEntry {
  id: number;
  timestamp: string;
  user_role: string;
  username: string;
  action: string;
  entity_type: string;
  entity_id?: number;
  diff_json?: Record<string, unknown>;
}

/* Параметры фильтрации GET-запросов */

export interface OfficesFilterParams {
  region_id?: number;
  office_type?: string;
  efficiency_class?: EfficiencyClass | string;
  has_anomalies?: boolean;
  search?: string;
}

export interface ReadingsFilterParams {
  office_id?: number;
  resource_code?: string;
  period_from?: string;
  period_to?: string;
}

export interface ExportReadingsParams {
  format?: 'csv' | 'xlsx';
  region_id?: number;
}

export interface OverviewFilterParams {
  region_id?: number;
  period?: string;
}

export interface AnomaliesFilterParams {
  region_id?: number;
  office_id?: number;
  target_department?: TargetDepartment;
  status?: string;
}

export interface MaintenanceFilterParams {
  office_id?: number;
  task_type?: MaintenanceTaskType;
  status?: MaintenanceTaskStatus;
}

export const DEMO_ROLES: Array<{ code: RoleCode; label: string; shortHint: string }> = [
  {
    code: 'office_staff',
    label: 'Сотрудник ОПС',
    shortHint: 'Показания счётчиков, фото квитанций, отметки уборок',
  },
  {
    code: 'office_manager',
    label: 'Руководитель ОПС',
    shortHint: 'Паспорт отделения, перерасход и заявки на ТО',
  },
  {
    code: 'maintenance_service',
    label: 'Служба эксплуатации / СБ / ИТ',
    shortHint: 'Алерты АХД/СБ/ИТ, поверки приборов и ремонты',
  },
  {
    code: 'regional_manager',
    label: 'Региональный менеджер',
    shortHint: 'Сравнение ОПС региона, когорты и симулятор «Что если»',
  },
  {
    code: 'admin',
    label: 'Администратор',
    shortHint: 'Полный доступ, No-Code справочники и журнал аудита ИБ',
  },
];
