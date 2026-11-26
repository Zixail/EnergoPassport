from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Region(Base):
    __tablename__ = "regions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    macroregion: Mapped[str | None] = mapped_column(String(128), nullable=True)
    ufps_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    climate_zone: Mapped[str] = mapped_column(String(64), nullable=False)
    base_indoor_temp_c: Mapped[float] = mapped_column(Float, nullable=False, default=20.0)
    heating_season_days: Mapped[int] = mapped_column(Integer, nullable=False, default=205)

    offices: Mapped[list["PostOffice"]] = relationship(back_populates="region")
    tariffs: Mapped[list["Tariff"]] = relationship(back_populates="region")


class PostOffice(Base):
    __tablename__ = "post_offices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    postal_code: Mapped[str] = mapped_column(String(12), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    region_id: Mapped[int] = mapped_column(ForeignKey("regions.id"), nullable=False, index=True)
    office_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    ownership_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    tso_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    tso_contract_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tso_temp_schedule: Mapped[str | None] = mapped_column(String(32), nullable=True)
    address: Mapped[str] = mapped_column(String(300), nullable=False)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    area_sqm: Mapped[float] = mapped_column(Float, nullable=False)
    ceiling_height_m: Mapped[float] = mapped_column(Float, nullable=False, default=3.0)
    floors_total: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    floor_num: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    wall_material: Mapped[str] = mapped_column(String(64), nullable=False, default="brick")
    window_type: Mapped[str] = mapped_column(String(64), nullable=False, default="pvc_single")
    has_cold_extension: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    heating_source: Mapped[str] = mapped_column(String(64), nullable=False, default="central_tso")
    has_weather_automation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    work_hours_per_week: Mapped[float] = mapped_column(Float, nullable=False, default=60.0)
    staff_count: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    monthly_visitors: Mapped[int] = mapped_column(Integer, nullable=False, default=3500)
    responsible_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    responsible_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    photo_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    floor_plan_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    custom_fields: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    region: Mapped["Region"] = relationship(back_populates="offices")
    equipment: Mapped[list["OfficeEquipment"]] = relationship(
        back_populates="office", cascade="all, delete-orphan"
    )
    meters: Mapped[list["Meter"]] = relationship(
        back_populates="office", cascade="all, delete-orphan"
    )
    readings: Mapped[list["MeterReading"]] = relationship(
        back_populates="office", cascade="all, delete-orphan"
    )
    anomalies: Mapped[list["Anomaly"]] = relationship(
        back_populates="office", cascade="all, delete-orphan"
    )
    maintenance_tasks: Mapped[list["MaintenanceTask"]] = relationship(
        back_populates="office", cascade="all, delete-orphan"
    )


class OfficeEquipment(Base):
    __tablename__ = "office_equipment"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    office_id: Mapped[int] = mapped_column(ForeignKey("post_offices.id"), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    power_kw: Mapped[float] = mapped_column(Float, nullable=False)
    avg_hours_per_day: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    heat_emission_ratio: Mapped[float] = mapped_column(Float, nullable=False, default=0.85)
    condition_status: Mapped[str] = mapped_column(String(32), nullable=False, default="ok")
    custom_fields: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    office: Mapped["PostOffice"] = relationship(back_populates="equipment")


class ResourceType(Base):
    __tablename__ = "resource_types"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    is_custom: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Tariff(Base):
    __tablename__ = "tariffs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    region_id: Mapped[int] = mapped_column(ForeignKey("regions.id"), nullable=False, index=True)
    resource_type_id: Mapped[int] = mapped_column(
        ForeignKey("resource_types.id"), nullable=False, index=True
    )
    price_per_unit_rub: Mapped[float] = mapped_column(Float, nullable=False)
    night_price_rub: Mapped[float | None] = mapped_column(Float, nullable=True)
    valid_from: Mapped[str] = mapped_column(String(16), nullable=False, default="2026-01-01")

    region: Mapped["Region"] = relationship(back_populates="tariffs")
    resource_type: Mapped["ResourceType"] = relationship()


class Meter(Base):
    __tablename__ = "meters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    office_id: Mapped[int] = mapped_column(ForeignKey("post_offices.id"), nullable=False, index=True)
    resource_type_id: Mapped[int] = mapped_column(
        ForeignKey("resource_types.id"), nullable=False, index=True
    )
    serial_number: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    install_location: Mapped[str | None] = mapped_column(String(160), nullable=True)
    installed_at: Mapped[str | None] = mapped_column(String(16), nullable=True)
    next_verification_date: Mapped[str] = mapped_column(
        String(16), nullable=False, default="2027-06-01"
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    office: Mapped["PostOffice"] = relationship(back_populates="meters")
    resource_type: Mapped["ResourceType"] = relationship()
    readings: Mapped[list["MeterReading"]] = relationship(
        back_populates="meter", cascade="all, delete-orphan"
    )


class MeterReading(Base):
    __tablename__ = "meter_readings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    meter_id: Mapped[int] = mapped_column(ForeignKey("meters.id"), nullable=False, index=True)
    office_id: Mapped[int] = mapped_column(ForeignKey("post_offices.id"), nullable=False, index=True)
    resource_type_id: Mapped[int] = mapped_column(
        ForeignKey("resource_types.id"), nullable=False, index=True
    )
    period: Mapped[str] = mapped_column(String(7), nullable=False, index=True)
    reading_value: Mapped[float] = mapped_column(Float, nullable=False)
    consumption: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    night_share_pct: Mapped[float] = mapped_column(Float, nullable=False, default=20.0)
    outdoor_temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    indoor_temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    supply_temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    return_temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_rub: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    anomaly_detected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    meter: Mapped["Meter"] = relationship(back_populates="readings")
    office: Mapped["PostOffice"] = relationship(back_populates="readings")
    resource_type: Mapped["ResourceType"] = relationship()


class Anomaly(Base):
    __tablename__ = "anomalies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    office_id: Mapped[int] = mapped_column(ForeignKey("post_offices.id"), nullable=False, index=True)
    resource_type_id: Mapped[int] = mapped_column(
        ForeignKey("resource_types.id"), nullable=False, index=True
    )
    period: Mapped[str] = mapped_column(String(7), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="medium")
    target_department: Mapped[str] = mapped_column(String(32), nullable=False, default="maintenance")
    anomaly_code: Mapped[str] = mapped_column(String(64), nullable=False)
    actual_value: Mapped[float] = mapped_column(Float, nullable=False)
    expected_twin_value: Mapped[float] = mapped_column(Float, nullable=False)
    overconsumption_pct: Mapped[float] = mapped_column(Float, nullable=False)
    potential_saving_rub_month: Mapped[float] = mapped_column(Float, nullable=False)
    potential_saving_rub_year: Mapped[float] = mapped_column(Float, nullable=False)
    explanation_ru: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_action_ru: Mapped[str] = mapped_column(Text, nullable=False)
    est_capex_rub: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    payback_months: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")

    office: Mapped["PostOffice"] = relationship(back_populates="anomalies")
    resource_type: Mapped["ResourceType"] = relationship()


class MaintenanceTask(Base):
    __tablename__ = "maintenance_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    office_id: Mapped[int] = mapped_column(ForeignKey("post_offices.id"), nullable=False, index=True)
    task_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    contractor_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    scheduled_date: Mapped[str] = mapped_column(String(16), nullable=False)
    completed_date: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="planned", index=True)
    cost_rub: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    linked_anomaly_id: Mapped[int | None] = mapped_column(ForeignKey("anomalies.id"), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    custom_fields: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    office: Mapped["PostOffice"] = relationship(back_populates="maintenance_tasks")


class DictionaryItem(Base):
    __tablename__ = "dictionaries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    dict_group: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(160), nullable=False)
    meta_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class CustomFieldDef(Base):
    __tablename__ = "custom_field_defs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    field_key: Mapped[str] = mapped_column(String(64), nullable=False)
    field_label: Mapped[str] = mapped_column(String(160), nullable=False)
    field_type: Mapped[str] = mapped_column(String(24), nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="office_staff")
    region_id: Mapped[int | None] = mapped_column(ForeignKey("regions.id"), nullable=True)
    office_id: Mapped[int | None] = mapped_column(ForeignKey("post_offices.id"), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False, default="demo-disabled")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    user_role: Mapped[str] = mapped_column(String(32), nullable=False)
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    diff_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    ip_masked: Mapped[str | None] = mapped_column(String(64), nullable=True)
