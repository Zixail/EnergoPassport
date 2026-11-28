from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


RoleCode = Literal[
    "office_staff",
    "office_manager",
    "maintenance_service",
    "regional_manager",
    "admin",
]

EfficiencyClass = Literal["A", "B", "C", "D", "E"]
OwnershipType = Literal["own_building", "rented_mkd"]
ReadingSource = Literal["manual", "excel_import", "ocr"]
SeverityLevel = Literal["low", "medium", "high", "critical"]
DepartmentCode = Literal["maintenance", "security", "it", "hr"]
TaskTypeCode = Literal["cleaning", "maintenance", "verification", "repair"]
TaskStatusCode = Literal["planned", "overdue", "done"]
AnomalyStatusCode = Literal["open", "in_progress", "resolved", "false_positive"]
EntityTypeCode = Literal["post_office", "equipment", "maintenance_task", "resource_type"]
CustomFieldTypeCode = Literal["text", "number", "date", "boolean"]
HierarchyLevelCode = Literal["rf", "macroregion", "ufps", "cohort"]
ActFormat = Literal["html", "xlsx"]
MeasureCode = Literal[
    "led_upgrade",
    "weather_automation",
    "window_replacement",
    "thermal_curtain",
    "night_power_policy",
]


class HealthResponse(BaseModel):
    status: str = "ok"
    db: str = "connected"
    llm_provider: str
    demo_mode: bool


class DemoResetRequest(BaseModel):
    office_count: int = Field(default=60, ge=10, le=150)
    months: int = Field(default=18, ge=12, le=24)


class DemoResetResponse(BaseModel):
    status: str = "ok"
    offices_count: int
    months: int
    readings_count: int
    anomalies_count: int


class RoleInfo(BaseModel):
    code: RoleCode
    label: str
    permissions: list[str]


class RolesResponse(BaseModel):
    current_role: RoleCode
    available_roles: list[RoleInfo]


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=256)


class UserProfile(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    full_name: str
    role: RoleCode
    region_id: int | None = None
    office_id: int | None = None
    auth_mode: str = "jwt"


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserProfile


class RegionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    macroregion: str | None = None
    ufps_name: str | None = None
    climate_zone: str
    base_indoor_temp_c: float = 20.0
    heating_season_days: int


class EfficiencyLevelScore(BaseModel):
    level: HierarchyLevelCode
    name: str
    offices_count: int
    efficiency_score: float
    heat_efficiency_score: float
    other_resources_efficiency_score: float
    passport_completeness_pct: float
    low_data_reliability: bool


class BranchCompletenessSummary(BaseModel):
    name: str
    macroregion: str | None = None
    region_ids: list[int] = Field(default_factory=list)
    offices_count: int
    passport_completeness_pct: float
    low_data_reliability: bool
    low_completeness_offices_count: int
    efficiency_score: float
    heat_efficiency_score: float
    other_resources_efficiency_score: float


class PostOfficeSummary(BaseModel):
    id: int
    postal_code: str
    name: str
    region_id: int
    region_name: str
    macroregion: str | None = None
    ufps_name: str | None = None
    office_type: str
    ownership_type: OwnershipType | None = None
    address: str
    lat: float | None = None
    lon: float | None = None
    area_sqm: float
    monthly_visitors: int
    efficiency_class: EfficiencyClass
    efficiency_score: float = 100.0
    heat_efficiency_score: float = 100.0
    other_resources_efficiency_score: float = 100.0
    passport_completeness_pct: float = 100.0
    low_data_reliability: bool = False
    specific_kwh_per_sqm: float
    specific_gcal_per_sqm_hdd: float
    cost_per_visitor_rub: float
    total_cost_month_rub: float
    active_anomalies_count: int


class PostOfficeCreate(BaseModel):
    postal_code: str = Field(..., min_length=4, max_length=12)
    name: str = Field(..., min_length=2, max_length=200)
    region_id: int
    office_type: str = Field(..., min_length=2, max_length=64)
    ownership_type: OwnershipType | None = None
    tso_name: str | None = Field(default=None, max_length=200)
    tso_contract_number: str | None = Field(default=None, max_length=64)
    tso_temp_schedule: str | None = Field(default=None, max_length=32)
    address: str = Field(..., min_length=3, max_length=300)
    lat: float | None = None
    lon: float | None = None
    area_sqm: float = Field(..., gt=0)
    ceiling_height_m: float = Field(default=3.0, gt=0)
    floors_total: int = Field(default=1, ge=1)
    floor_num: int = Field(default=1, ge=1)
    wall_material: str = "brick"
    window_type: str = "pvc_single"
    has_cold_extension: bool = False
    heating_source: str = "central_tso"
    has_weather_automation: bool = False
    work_hours_per_week: float = Field(default=60.0, ge=0, le=168)
    staff_count: int = Field(default=5, ge=0)
    monthly_visitors: int = Field(default=3500, ge=0)
    responsible_name: str | None = None
    responsible_phone: str | None = None
    photo_url: str | None = None
    floor_plan_json: dict[str, Any] | None = None
    custom_fields: dict[str, Any] = Field(default_factory=dict)


class PostOfficeUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = Field(default=None, min_length=2, max_length=200)
    region_id: int | None = None
    office_type: str | None = Field(default=None, min_length=2, max_length=64)
    ownership_type: OwnershipType | None = None
    tso_name: str | None = Field(default=None, max_length=200)
    tso_contract_number: str | None = Field(default=None, max_length=64)
    tso_temp_schedule: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, min_length=3, max_length=300)
    lat: float | None = Field(default=None, allow_inf_nan=False)
    lon: float | None = Field(default=None, allow_inf_nan=False)
    area_sqm: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    ceiling_height_m: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    floors_total: int | None = Field(default=None, ge=1)
    floor_num: int | None = Field(default=None, ge=0)
    wall_material: str | None = Field(default=None, min_length=1, max_length=64)
    window_type: str | None = Field(default=None, min_length=1, max_length=64)
    has_cold_extension: bool | None = None
    heating_source: str | None = Field(default=None, min_length=1, max_length=64)
    has_weather_automation: bool | None = None
    work_hours_per_week: float | None = Field(default=None, ge=0, le=168, allow_inf_nan=False)
    staff_count: int | None = Field(default=None, ge=0)
    monthly_visitors: int | None = Field(default=None, ge=0)
    responsible_name: str | None = Field(default=None, max_length=128)
    responsible_phone: str | None = Field(default=None, max_length=32)
    photo_url: str | None = Field(default=None, max_length=300)
    floor_plan_json: dict[str, Any] | None = None
    custom_fields: dict[str, Any] | None = None

    @field_validator(
        "region_id",
        "lat",
        "lon",
        "area_sqm",
        "ceiling_height_m",
        "floors_total",
        "floor_num",
        "work_hours_per_week",
        "staff_count",
        "monthly_visitors",
        mode="before",
    )
    @classmethod
    def _reject_bool_for_numbers(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("Числовое поле не может принимать логическое значение (bool).")
        return value

    @model_validator(mode="after")
    def _reject_explicit_null_on_required_fields(self) -> "PostOfficeUpdate":
        non_nullable = (
            "name",
            "region_id",
            "office_type",
            "address",
            "area_sqm",
            "ceiling_height_m",
            "floors_total",
            "floor_num",
            "wall_material",
            "window_type",
            "has_cold_extension",
            "heating_source",
            "has_weather_automation",
            "work_hours_per_week",
            "staff_count",
            "monthly_visitors",
            "custom_fields",
        )
        for field_name in non_nullable:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"Поле '{field_name}' не может быть null.")
        return self


class EquipmentCreate(BaseModel):
    category: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=160)
    quantity: int = Field(..., ge=1)
    power_kw: float = Field(..., ge=0)
    avg_hours_per_day: float = Field(default=10.0, ge=0, le=24)
    heat_emission_ratio: float = Field(default=0.85, ge=0.0, le=1.0)
    condition_status: str = "ok"
    custom_fields: dict[str, Any] = Field(default_factory=dict)


class EquipmentOut(EquipmentCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    office_id: int


class MeterOut(BaseModel):
    id: int
    office_id: int
    resource_code: str
    resource_name: str
    unit: str
    serial_number: str
    install_location: str | None = None
    next_verification_date: str
    last_reading_value: float | None = None


class PostOfficeDetail(PostOfficeSummary):
    tso_name: str | None = None
    tso_contract_number: str | None = None
    tso_temp_schedule: str | None = None
    ceiling_height_m: float
    floors_total: int
    floor_num: int
    wall_material: str
    window_type: str
    has_cold_extension: bool
    heating_source: str
    has_weather_automation: bool
    work_hours_per_week: float
    staff_count: int
    responsible_name: str | None = None
    responsible_phone: str | None = None
    photo_url: str | None = None
    floor_plan_json: dict[str, Any] | None = None
    internal_heat_gain_kw: float = 0.0
    custom_fields: dict[str, Any] = Field(default_factory=dict)
    efficiency_levels: list[EfficiencyLevelScore] = Field(default_factory=list)
    equipment: list[EquipmentOut] = Field(default_factory=list)
    meters: list[MeterOut] = Field(default_factory=list)


class MeterReadingCreate(BaseModel):
    meter_id: int
    period: str = Field(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    reading_value: float = Field(..., ge=0)
    night_share_pct: float = Field(default=20.0, ge=0.0, le=100.0)
    outdoor_temp_c: float | None = None
    indoor_temp_c: float | None = None
    supply_temp_c: float | None = Field(default=None, allow_inf_nan=False)
    return_temp_c: float | None = Field(default=None, allow_inf_nan=False)
    source: ReadingSource = "manual"
    is_meter_replacement: bool = False


class MeterReadingOut(BaseModel):
    id: int
    meter_id: int
    office_id: int
    resource_code: str
    unit: str | None = None
    period: str
    reading_value: float
    consumption: float
    night_share_pct: float | None = None
    outdoor_temp_c: float | None = None
    indoor_temp_c: float | None = None
    supply_temp_c: float | None = None
    return_temp_c: float | None = None
    cost_rub: float
    source: str
    anomaly_detected: bool = False


class ImportResult(BaseModel):
    imported_rows: int
    skipped_rows: int
    errors: list[str]


class OcrResult(BaseModel):
    recognized: bool
    confidence: float
    resource_code: str
    serial_number: str | None = None
    period: str | None = None
    reading_value: float
    total_cost_rub: float | None = None
    raw_text: str | None = None


class ResourceCostItem(BaseModel):
    resource_code: str
    resource_name: str
    cost_rub: float


class DepartmentAlerts(BaseModel):
    maintenance: int = 0
    security: int = 0
    it: int = 0
    hr: int = 0


class NetworkOverview(BaseModel):
    offices_count: int
    total_cost_month_rub: float
    potential_saving_year_rub: float
    scaled_30k_saving_year_rub: float = 0.0
    active_anomalies_count: int
    overdue_tasks_count: int
    passport_completeness_pct: float = 100.0
    low_data_reliability: bool = False
    low_completeness_offices_count: int = 0
    efficiency_score: float = 100.0
    heat_efficiency_score: float = 100.0
    other_resources_efficiency_score: float = 100.0
    efficiency_levels: list[EfficiencyLevelScore] = Field(default_factory=list)
    macroregions_summary: list[BranchCompletenessSummary] = Field(default_factory=list)
    ufps_summary: list[BranchCompletenessSummary] = Field(default_factory=list)
    cost_by_resource: list[ResourceCostItem]
    alerts_by_department: DepartmentAlerts


class MetricComparisonItem(BaseModel):
    resource_code: str
    actual_per_sqm: float
    cohort_median_per_sqm: float
    diff_pct: float


class WeatherNormalizedPoint(BaseModel):
    period: str
    outdoor_temp_c: float
    raw_consumption: float
    weather_normalized_consumption: float
    cohort_expected: float


class TwinBenchmarkResponse(BaseModel):
    office_id: int
    cohort_description: str
    efficiency_score: float = 100.0
    heat_efficiency_score: float = 100.0
    other_resources_efficiency_score: float = 100.0
    efficiency_levels: list[EfficiencyLevelScore] = Field(default_factory=list)
    metrics_comparison: list[MetricComparisonItem]
    peers: list[PostOfficeSummary]
    weather_normalized_trend: list[WeatherNormalizedPoint]


class AnomalyRecommendation(BaseModel):
    id: int
    office_id: int
    postal_code: str
    office_name: str
    resource_code: str
    period: str
    severity: SeverityLevel
    target_department: DepartmentCode
    anomaly_code: str
    actual_value: float
    expected_twin_value: float
    overconsumption_pct: float
    potential_saving_rub_month: float
    potential_saving_rub_year: float
    explanation_ru: str
    recommended_action_ru: str
    est_capex_rub: float = 0.0
    payback_months: float = 0.0
    status: AnomalyStatusCode


_DATE_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class AnomalyStatusUpdate(BaseModel):
    status: AnomalyStatusCode
    comment: str | None = Field(default=None, max_length=1000)
    create_maintenance_task: bool = False
    task_type: TaskTypeCode = "repair"
    task_title: str | None = Field(default=None, min_length=2, max_length=200)
    contractor_name: str | None = Field(default=None, max_length=160)
    scheduled_date: str | None = None
    cost_rub: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)

    @field_validator("task_title", mode="before")
    @classmethod
    def _strip_task_title(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("scheduled_date")
    @classmethod
    def _validate_scheduled_date(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _DATE_ISO_RE.fullmatch(value):
            raise ValueError("scheduled_date must be in YYYY-MM-DD format")
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("scheduled_date must be a valid calendar date") from exc
        return value


class WhatIfRequest(BaseModel):
    office_ids: list[int] | None = None
    region_id: int | None = None
    measure_codes: list[MeasureCode] = Field(..., min_length=1)
    scale_to_network_size: int | None = Field(default=30000, ge=1)


class WhatIfBreakdownItem(BaseModel):
    measure_code: str
    measure_title: str
    capex_rub: float
    annual_saving_rub: float
    payback_months: float


class WhatIfResponse(BaseModel):
    selected_offices_count: int
    total_capex_rub: float
    annual_saving_rub: float
    payback_months: float
    scaled_network_size: int = 30000
    scaled_annual_saving_rub: float = 0.0
    breakdown: list[WhatIfBreakdownItem]


class MaintenanceTaskCreate(BaseModel):
    office_id: int
    task_type: TaskTypeCode
    title: str = Field(..., min_length=2, max_length=200)
    contractor_name: str | None = None
    scheduled_date: str
    cost_rub: float = Field(default=0.0, ge=0.0)
    linked_anomaly_id: int | None = None
    notes: str | None = None
    custom_fields: dict[str, Any] = Field(default_factory=dict)


class MaintenanceTaskUpdate(BaseModel):
    status: TaskStatusCode | None = None
    completed_date: str | None = None
    notes: str | None = None


class MaintenanceTaskOut(MaintenanceTaskCreate):
    id: int
    postal_code: str
    completed_date: str | None = None
    status: TaskStatusCode


class AnomalyLifecycleResponse(AnomalyRecommendation):
    maintenance_task: MaintenanceTaskOut | None = None


class ResourceTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    unit: str
    is_custom: bool


class DictionaryItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    dict_group: str
    code: str
    label: str


class DictionaryItemCreate(BaseModel):
    dict_group: str = Field(..., min_length=2, max_length=64)
    code: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=160)
    unit: str | None = None


class CustomFieldDefCreate(BaseModel):
    entity_type: EntityTypeCode
    field_key: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-zA-Z][a-zA-Z0-9_]*$")
    field_label: str = Field(..., min_length=1, max_length=160)
    field_type: CustomFieldTypeCode
    is_required: bool = False


class CustomFieldDefOut(CustomFieldDefCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int


class DictionariesBundle(BaseModel):
    resource_types: list[ResourceTypeOut]
    items: list[DictionaryItemOut]
    custom_fields: list[CustomFieldDefOut]


class AiChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    office_id: int | None = None
    region_id: int | None = None


class AiChatResponse(BaseModel):
    reply: str
    provider: str
    suggested_questions: list[str]


class AuditLogEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    timestamp: datetime
    user_role: str
    username: str
    action: str
    entity_type: str
    entity_id: int | None = None
    diff_json: dict[str, Any] | None = None


def _validate_iso_date_str(value: str | None, field_name: str) -> str | None:
    if value is None:
        return None
    if not _DATE_ISO_RE.fullmatch(value):
        raise ValueError(f"{field_name} must be in YYYY-MM-DD format")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a valid calendar date") from exc
    return value


class TariffCreate(BaseModel):
    region_id: int
    resource_type_id: int
    price_per_unit_rub: float = Field(..., gt=0.0, allow_inf_nan=False)
    night_price_rub: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    valid_from: str = Field(default="2026-01-01")

    @field_validator("valid_from")
    @classmethod
    def _validate_valid_from(cls, value: str) -> str:
        res = _validate_iso_date_str(value, "valid_from")
        assert res is not None
        return res


class TariffUpdate(BaseModel):
    price_per_unit_rub: float | None = Field(default=None, gt=0.0, allow_inf_nan=False)
    night_price_rub: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    valid_from: str | None = None

    @field_validator("valid_from")
    @classmethod
    def _validate_valid_from(cls, value: str | None) -> str | None:
        return _validate_iso_date_str(value, "valid_from")


class TariffOut(BaseModel):
    id: int
    region_id: int
    region_name: str
    resource_type_id: int
    resource_code: str
    resource_name: str
    unit: str
    price_per_unit_rub: float
    night_price_rub: float | None = None
    valid_from: str


CompareMode = Literal["mom", "yoy"]


class PeriodResourceComparison(BaseModel):
    resource_code: str
    resource_name: str
    unit: str
    current_consumption: float
    baseline_consumption: float
    consumption_delta_pct: float | None = None
    current_cost_rub: float
    baseline_cost_rub: float
    cost_delta_rub: float
    cost_delta_pct: float | None = None
    weather_normalized_delta_pct: float | None = None


class PeriodComparisonResponse(BaseModel):
    compare_mode: CompareMode
    current_period: str
    baseline_period: str
    offices_count: int
    current_total_cost_rub: float
    baseline_total_cost_rub: float
    cost_delta_rub: float
    cost_delta_pct: float | None = None
    by_resource: list[PeriodResourceComparison]


class VerificationCheckResponse(BaseModel):
    reference_date: str
    days_ahead: int
    checked_meters_count: int
    expiring_meters_count: int
    overdue_meters_count: int
    created_tasks_count: int
    updated_tasks_count: int
    tasks: list[MaintenanceTaskOut]
