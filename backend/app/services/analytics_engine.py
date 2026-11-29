from __future__ import annotations

from datetime import date
import hashlib
import html
import io
import json
import logging
import os
import re
from statistics import median
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    Anomaly,
    CustomFieldDef,
    MaintenanceTask,
    Meter,
    MeterReading,
    OfficeEquipment,
    PostOffice,
    Region,
    ResourceType,
    Tariff,
)
from app.schemas import (
    BranchCompletenessSummary,
    EfficiencyClass,
    EfficiencyLevelScore,
    EquipmentOut,
    MeterOut,
    MetricComparisonItem,
    OwnershipType,
    PostOfficeDetail,
    PostOfficeSummary,
    TwinBenchmarkResponse,
    WeatherNormalizedPoint,
    WhatIfBreakdownItem,
    WhatIfRequest,
    WhatIfResponse,
)

logger = logging.getLogger(__name__)

DATE_ISO_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")
TSO_SCHEDULE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*/\s*(\d+(?:[.,]\d+)?)")
FORMULA_TRIGGER_CHARS = ("=", "+", "-", "@", "\t", "\r")
HEAT_ANOMALY_CODES: frozenset[str] = frozenset(
    {
        "overheat_open_windows",
        "envelope_heat_loss",
        "warm_winter_trap",
        "tso_underheating",
        "tso_return_temp_violation",
    }
)


def escape_formula_cell(value: Any) -> Any:
    """Экранирует строковые ячейки от CSV/Excel Formula Injection, не затрагивая числа."""
    if isinstance(value, str) and value.startswith(FORMULA_TRIGGER_CHARS):
        return f"'{value}"
    return value

MEASURE_TITLES: dict[str, str] = {
    "led_upgrade": "Замена люминесцентного освещения на светодиодное (LED)",
    "weather_automation": "Установка погодозависимой автоматики (ПЗА) на узле ввода тепла",
    "window_replacement": "Замена старых деревянных рам на энергосберегающие ПВХ-окна",
    "thermal_curtain": "Установка / настройка воздушной тепловой завесы входного тамбура",
    "night_power_policy": "Регламент ночного энергосбережения и защита от нецелевых подключений",
}

DEFAULT_TARIFF_PRICES: dict[str, float] = {
    "electricity": 7.4,
    "heat": 2650.0,
    "cold_water": 48.0,
    "hot_water": 210.0,
    "gas": 8.5,
}

ANTIFRAUD_ANOMALY_CODES: frozenset[str] = frozenset(
    {"antifraud_reading_tampering", "antifraud_fast_closure"}
)


def validate_custom_fields(
    db: Session,
    entity_type: str,
    custom_fields: dict[str, Any] | None,
) -> dict[str, Any]:
    """Проверяет типы пользовательских полей по справочнику CustomFieldDef."""
    if not custom_fields:
        return {}

    defs = db.scalars(
        select(CustomFieldDef).where(CustomFieldDef.entity_type == entity_type)
    ).all()
    defs_by_key = {d.field_key: d for d in defs}

    cleaned: dict[str, Any] = {}
    for key, val in custom_fields.items():
        if val is None:
            cleaned[key] = None
            continue
        field_def = defs_by_key.get(key)
        if field_def:
            ftype = field_def.field_type
            if ftype == "text" and not isinstance(val, str):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Поле '{key}' должно быть строкой (text).",
                )
            if ftype == "number" and (isinstance(val, bool) or not isinstance(val, (int, float))):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Поле '{key}' должно быть числом (number).",
                )
            if ftype == "boolean" and not isinstance(val, bool):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Поле '{key}' должно иметь логический тип (boolean).",
                )
            if ftype == "date":
                if not isinstance(val, str) or not DATE_ISO_RE.match(val):
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail=f"Поле '{key}' должно быть датой формата YYYY-MM-DD (date).",
                    )
                try:
                    date.fromisoformat(val)
                except ValueError as exc:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail=f"Поле '{key}' содержит несуществующую календарную дату '{val}'.",
                    ) from exc
        cleaned[key] = val

    return cleaned


def compute_internal_heat_gain_kw(office: PostOffice) -> float:
    """Суммарная среднесуточная теплоотдача оборудования, персонала и посетителей, кВт."""
    equip_kw = 0.0
    for eq in office.equipment:
        equip_kw += (
            float(eq.quantity)
            * float(eq.power_kw)
            * (float(eq.avg_hours_per_day) / 24.0)
            * float(eq.heat_emission_ratio)
        )
    people_kw = float(office.staff_count) * 0.12 + (float(office.monthly_visitors) * 0.25 / 720.0) * 0.12
    return round(equip_kw + people_kw, 2)


def compute_hdd_month(outdoor_temp_c: float | None, base_indoor_temp_c: float = 20.0) -> float:
    """Градусо-сутки отопительного периода за месяц (ГСОП месяца)."""
    if outdoor_temp_c is None:
        outdoor_temp_c = 2.0
    return max(1.0, (base_indoor_temp_c - float(outdoor_temp_c))) * 30.0


def _latest_period_for_office(office: PostOffice) -> str | None:
    if not office.readings:
        return None
    return max(r.period for r in office.readings)


def parse_tso_schedule(schedule: str | None) -> tuple[float, float] | None:
    """Разбирает температурный график ТСО формата '95/70' -> (95.0, 70.0)."""
    if not schedule or not isinstance(schedule, str):
        return None
    match = TSO_SCHEDULE_RE.search(schedule)
    if not match:
        return None
    supply = float(match.group(1).replace(",", "."))
    ret = float(match.group(2).replace(",", "."))
    if supply <= 20.0 or ret <= 15.0 or supply <= ret:
        return None
    return supply, ret


def expected_tso_temps(
    schedule: str | None,
    outdoor_temp_c: float | None,
    base_indoor_temp_c: float = 20.0,
) -> tuple[float, float] | None:
    """Рассчитывает нормативные температуры подачи и обратки по графику ТСО для заданной T_улицы."""
    parsed = parse_tso_schedule(schedule)
    if parsed is None:
        return None
    design_supply, design_return = parsed
    t_out = float(outdoor_temp_c) if outdoor_temp_c is not None else 0.0
    design_out = -25.0
    load_ratio = max(0.0, min(1.2, (base_indoor_temp_c - t_out) / (base_indoor_temp_c - design_out)))
    exp_supply = max(40.0, base_indoor_temp_c + (design_supply - base_indoor_temp_c) * (load_ratio ** 0.8))
    exp_return = max(30.0, base_indoor_temp_c + (design_return - base_indoor_temp_c) * (load_ratio ** 0.8))
    return round(exp_supply, 1), round(exp_return, 1)


def compute_passport_completeness(office: PostOffice) -> tuple[float, bool]:
    """Детерминированный расчёт полноты паспорта ОПС (0..100%) и флага сниженной достоверности (< 90%)."""
    checks: list[bool] = [
        bool(office.address and office.address.strip()),
        office.lat is not None and office.lon is not None,
        float(office.area_sqm or 0.0) > 0.0,
        office.ceiling_height_m is not None and float(office.ceiling_height_m) > 0.0,
        office.floors_total is not None and int(office.floors_total) >= 1 and office.floor_num is not None and int(office.floor_num) >= 1,
        bool(office.wall_material and office.wall_material.strip() and office.wall_material != "unknown"),
        bool(office.window_type and office.window_type.strip() and office.window_type != "unknown"),
        bool(office.heating_source and office.heating_source.strip() and office.heating_source != "unknown"),
        office.work_hours_per_week is not None and float(office.work_hours_per_week) > 0.0,
        office.staff_count is not None and int(office.staff_count) > 0,
        office.monthly_visitors is not None and int(office.monthly_visitors) > 0,
        bool(office.responsible_name and office.responsible_name.strip()),
        bool(office.responsible_phone and office.responsible_phone.strip()),
        office.ownership_type in ("own_building", "rented_mkd"),
        isinstance(office.floor_plan_json, dict) and len(office.floor_plan_json) > 0,
        len(office.equipment or []) > 0,
        len(office.meters or []) > 0,
    ]
    if office.heating_source == "central_tso":
        checks.extend(
            [
                bool(office.tso_name and office.tso_name.strip()),
                bool(office.tso_contract_number and office.tso_contract_number.strip()),
                bool(office.tso_temp_schedule and office.tso_temp_schedule.strip()),
            ]
        )

    pct = round((sum(1 for ok in checks if ok) / len(checks)) * 100.0, 1)
    return pct, pct < 90.0


def _clamp_score(value: float) -> float:
    return round(max(0.0, min(100.0, value)), 1)


_DEFAULT_ELEC_HEAT_SLOPE_KWH_HDD = 0.0295


def _electricity_for_scoring_per_sqm(
    office: PostOffice,
    elec_kwh: float,
    area: float,
    base_temp: float,
    res_code_by_id: dict[int, str],
    month_readings: list[MeterReading],
    fallback_outdoor_temp_c: float | None,
) -> float:
    """Возвращает удельную ЭЭ (кВт·ч/м²) для скоринга, исключая штатное электроотопление по ГСОП."""
    raw_per_sqm = elec_kwh / max(1.0, area)
    if office.heating_source != "electric_heating" or elec_kwh <= 0.0:
        return raw_per_sqm
    elec_out_t = next(
        (
            float(r.outdoor_temp_c)
            for r in month_readings
            if res_code_by_id.get(r.resource_type_id) == "electricity" and r.outdoor_temp_c is not None
        ),
        fallback_outdoor_temp_c,
    )
    if elec_out_t is not None and elec_out_t >= 12.0:
        return raw_per_sqm
    eh_hdd = compute_hdd_month(elec_out_t, base_temp)
    return max(0.0, raw_per_sqm - _DEFAULT_ELEC_HEAT_SLOPE_KWH_HDD * eh_hdd)


def _estimate_electric_heating_profile(
    target: PostOffice,
    peers: list[PostOffice],
    all_offices: list[PostOffice],
    res_code_by_id: dict[int, str],
) -> tuple[float, float]:
    """Оценивает летнюю базу ЭЭ (кВт·ч/м²) и погодный наклон обогрева (кВт·ч/(м²·ГСОП))."""
    warm_rates: list[float] = []
    for p in peers:
        for pr in p.readings:
            if (
                res_code_by_id.get(pr.resource_type_id) == "electricity"
                and pr.consumption > 0
                and pr.outdoor_temp_c is not None
                and pr.outdoor_temp_c >= 12.0
            ):
                warm_rates.append(pr.consumption / max(1.0, p.area_sqm))
    if not warm_rates:
        for r in target.readings:
            if (
                res_code_by_id.get(r.resource_type_id) == "electricity"
                and r.consumption > 0
                and r.outdoor_temp_c is not None
                and r.outdoor_temp_c >= 12.0
            ):
                warm_rates.append(r.consumption / max(1.0, target.area_sqm))

    base_elec_sqm = float(median(warm_rates)) if warm_rates else 10.5
    elec_heat_slopes: list[float] = []
    if target.heating_source == "electric_heating":
        ref_offices = [
            o for o in all_offices if o.id != target.id and o.heating_source == "electric_heating"
        ] or [target]
        for eo in ref_offices:
            eo_base_t = eo.region.base_indoor_temp_c if eo.region else 20.0
            eo_warm = [
                r.consumption / max(1.0, eo.area_sqm)
                for r in eo.readings
                if res_code_by_id.get(r.resource_type_id) == "electricity"
                and r.outdoor_temp_c is not None
                and r.outdoor_temp_c >= 12.0
                and r.consumption > 0
            ]
            eo_base_sqm = float(median(eo_warm)) if eo_warm else base_elec_sqm
            for r in eo.readings:
                if (
                    res_code_by_id.get(r.resource_type_id) == "electricity"
                    and r.outdoor_temp_c is not None
                    and r.outdoor_temp_c < 10.0
                    and r.consumption > 0
                ):
                    hdd_eo = compute_hdd_month(r.outdoor_temp_c, eo_base_t)
                    excess_sqm = max(0.0, (r.consumption / max(1.0, eo.area_sqm)) - eo_base_sqm)
                    if excess_sqm > 0:
                        elec_heat_slopes.append(excess_sqm / hdd_eo)
    elec_heat_slope = float(median(elec_heat_slopes)) if elec_heat_slopes else 0.028
    return base_elec_sqm, elec_heat_slope


def _expected_electric_heating_sqm(
    period: str,
    out_t: float | None,
    base_temp: float,
    base_elec_sqm: float,
    elec_heat_slope: float,
) -> float:
    """Расчётный удельный расход ЭЭ (кВт·ч/м²) для ОПС на электроотоплении при заданной погоде."""
    month_num = int(period.split("-")[1]) if "-" in period and period.split("-")[1].isdigit() else 1
    light_k = 1.05 if month_num in (11, 12, 1, 2) else 0.97
    base_sqm = base_elec_sqm * light_k
    t_val = float(out_t if out_t is not None else 2.0)
    if t_val < 12.0:
        hdd = compute_hdd_month(t_val, base_temp)
        return round(base_sqm + elec_heat_slope * hdd, 4)
    return round(base_sqm + max(0.0, t_val - 20.0) * 0.55, 4)


def _weather_adjusted_electric_heating_peer_sqm(
    peers: list[PostOffice],
    period: str,
    target_out_t: float | None,
    target_base_temp: float,
    base_elec_sqm: float,
    elec_heat_slope: float,
    res_code_by_id: dict[int, str],
) -> float | None:
    """Сравнивает электроотапливаемое ОПС только с аналогами на электроотоплении с поправкой на ГСОП."""
    t_out = float(target_out_t if target_out_t is not None else 2.0)
    target_hdd = compute_hdd_month(t_out, target_base_temp)
    adj_vals: list[float] = []

    for p in peers:
        if p.heating_source != "electric_heating":
            continue
        p_same = [
            r
            for r in p.readings
            if r.period == period and res_code_by_id.get(r.resource_type_id) == "electricity" and float(r.consumption or 0.0) > 0
        ]
        if p_same:
            chosen = p_same
        else:
            p_per = _latest_period_for_office(p)
            if not p_per:
                continue
            chosen = [
                r
                for r in p.readings
                if r.period == p_per and res_code_by_id.get(r.resource_type_id) == "electricity" and float(r.consumption or 0.0) > 0
            ]
        if not chosen:
            continue
        p_rate = sum(float(r.consumption) for r in chosen) / max(1.0, p.area_sqm)
        p_out = next((float(r.outdoor_temp_c) for r in chosen if r.outdoor_temp_c is not None), 2.0)
        p_base_t = p.region.base_indoor_temp_c if p.region else 20.0
        if t_out < 12.0 and p_out < 10.0:
            p_hdd = compute_hdd_month(p_out, p_base_t)
            adj_rate = base_elec_sqm + max(0.0, p_rate - base_elec_sqm) * (target_hdd / p_hdd)
            adj_vals.append(round(adj_rate, 4))
        elif t_out >= 12.0 and p_out >= 12.0:
            adj_vals.append(round(p_rate, 4))

    if adj_vals:
        return round(float(median(adj_vals)), 4)
    return None


def compute_office_metrics(
    office: PostOffice,
    res_code_by_id: dict[int, str],
) -> dict[str, Any]:
    """Считает удельные КПЭ, полноту паспорта, индекс 0..100 (тепло + прочие ресурсы) и класс A..E."""
    latest_period = _latest_period_for_office(office)
    month_readings = [r for r in office.readings if r.period == latest_period] if latest_period else []

    area = max(1.0, float(office.area_sqm))
    visitors = max(1, int(office.monthly_visitors))
    base_temp = office.region.base_indoor_temp_c if office.region else 20.0
    v_factor = max(0.7, min(1.8, float(office.ceiling_height_m or 3.0) / 3.0))

    elec_kwh = 0.0
    heat_gcal = 0.0
    cold_water_m3 = 0.0
    gas_m3 = 0.0
    total_cost_rub = 0.0
    outdoor_temp_c: float | None = None
    heat_outdoor_temp_c: float | None = None

    for r in month_readings:
        rcode = res_code_by_id.get(r.resource_type_id, "")
        total_cost_rub += float(r.cost_rub or 0.0)
        if r.outdoor_temp_c is not None:
            outdoor_temp_c = float(r.outdoor_temp_c)
        if rcode == "electricity":
            elec_kwh += float(r.consumption or 0.0)
        elif rcode == "heat":
            heat_gcal += float(r.consumption or 0.0)
            if r.outdoor_temp_c is not None:
                heat_outdoor_temp_c = float(r.outdoor_temp_c)
        elif rcode == "cold_water":
            cold_water_m3 += float(r.consumption or 0.0)
        elif rcode == "gas":
            gas_m3 += float(r.consumption or 0.0)

    hdd = compute_hdd_month(heat_outdoor_temp_c if heat_outdoor_temp_c is not None else outdoor_temp_c, base_temp)
    specific_kwh_per_sqm = round(elec_kwh / area, 2)
    specific_gcal_per_sqm_hdd = round((heat_gcal * 1000.0) / (area * hdd), 4)
    cost_per_visitor_rub = round(total_cost_rub / visitors, 2)
    total_cost_month_rub = round(total_cost_rub, 2)

    active_anomalies = [
        a for a in office.anomalies if a.status in ("open", "in_progress")
    ]
    active_cnt = len(active_anomalies)
    has_critical = any(a.severity == "critical" for a in active_anomalies)
    has_high = any(a.severity == "high" for a in active_anomalies)

    # Расчёт раздельного индекса 0..100: Тепловой контур (ключевой) + Прочие ресурсы
    heat_base_score: float | None = None
    if heat_gcal > 0.0:
        norm_heat = (heat_gcal * 1000.0) / (area * hdd * v_factor)
        heat_base_score = 100.0 - max(0.0, (norm_heat - 0.038) / 0.065) * 70.0
    elif office.heating_source == "own_gas_boiler" and gas_m3 > 0.0:
        norm_gas = gas_m3 / (area * hdd * v_factor)
        heat_base_score = 100.0 - max(0.0, (norm_gas - 0.0040) / 0.0065) * 70.0
    else:
        # Ищем последний отопительный месяц в истории, если в последнем месяце тепла не было
        hist_heat = [
            r for r in office.readings
            if res_code_by_id.get(r.resource_type_id) == "heat" and float(r.consumption or 0.0) > 0.0
        ]
        if hist_heat:
            last_h = max(hist_heat, key=lambda r: (r.period, r.id))
            h_hdd = compute_hdd_month(last_h.outdoor_temp_c, base_temp)
            norm_heat = (float(last_h.consumption) * 1000.0) / (area * h_hdd * v_factor)
            heat_base_score = 100.0 - max(0.0, (norm_heat - 0.038) / 0.065) * 70.0
        else:
            env_score = 82.0
            if office.has_weather_automation:
                env_score += 8.0
            if office.window_type == "pvc_energy":
                env_score += 5.0
            elif office.window_type == "wood_old":
                env_score -= 12.0
            if office.has_cold_extension:
                env_score -= 8.0
            heat_base_score = env_score

    heat_base_score = max(5.0, min(99.0, heat_base_score))
    heat_penalty = 0.0
    other_penalty = 0.0
    sev_pen = {"critical": 30.0, "high": 22.0, "medium": 12.0, "low": 6.0}
    for anom in active_anomalies:
        rc = res_code_by_id.get(anom.resource_type_id, "")
        pen = sev_pen.get(anom.severity, 10.0)
        if (rc == "heat" or anom.anomaly_code in HEAT_ANOMALY_CODES) and anom.anomaly_code not in ANTIFRAUD_ANOMALY_CODES:
            heat_penalty += pen
        else:
            other_penalty += pen

    heat_efficiency_score = _clamp_score(heat_base_score - heat_penalty)

    scoring_elec_sqm = _electricity_for_scoring_per_sqm(
        office, elec_kwh, area, base_temp, res_code_by_id, month_readings, outdoor_temp_c
    )
    elec_score = 100.0 - max(0.0, (scoring_elec_sqm - 8.5) / 18.0) * 65.0 if elec_kwh > 0.0 else 86.0
    elec_score = max(5.0, min(99.0, elec_score))
    people_equiv = max(1.0, float(office.staff_count or 1) + float(visitors) / 1200.0)
    if cold_water_m3 > 0.0:
        water_per_person = cold_water_m3 / people_equiv
        water_score = max(5.0, min(99.0, 100.0 - max(0.0, (water_per_person - 1.6) / 3.5) * 65.0))
    else:
        water_score = 88.0
    other_base_score = 0.70 * elec_score + 0.30 * water_score
    other_resources_efficiency_score = _clamp_score(other_base_score - other_penalty)

    efficiency_score = _clamp_score(0.60 * heat_efficiency_score + 0.40 * other_resources_efficiency_score)
    completeness_pct, low_reliability = compute_passport_completeness(office)

    # Расчёт класса энергоэффективности A..E с учётом удельных затрат и активных аномалий
    score = 0
    if scoring_elec_sqm <= 9.5:
        score += 2
    elif scoring_elec_sqm <= 14.0:
        score += 1
    elif scoring_elec_sqm > 22.0:
        score -= 2

    if office.heating_source == "electric_heating" and heat_gcal == 0.0:
        if heat_base_score >= 70.0:
            score += 1
    elif specific_gcal_per_sqm_hdd <= 0.045:
        score += 2
    elif specific_gcal_per_sqm_hdd <= 0.068:
        score += 1
    elif specific_gcal_per_sqm_hdd > 0.095:
        score -= 2

    if office.has_weather_automation:
        score += 1
    if has_critical:
        score -= 3
    elif has_high:
        score -= 2
    elif active_cnt > 0:
        score -= 1

    if score >= 3 and active_cnt == 0:
        eff_class: EfficiencyClass = "A"
    elif score >= 1 and not has_critical and not has_high:
        eff_class = "B"
    elif score >= -1 and not has_critical:
        eff_class = "C"
    elif score >= -3:
        eff_class = "D"
    else:
        eff_class = "E"

    return {
        "efficiency_class": eff_class,
        "efficiency_score": efficiency_score,
        "heat_efficiency_score": heat_efficiency_score,
        "other_resources_efficiency_score": other_resources_efficiency_score,
        "passport_completeness_pct": completeness_pct,
        "low_data_reliability": low_reliability,
        "specific_kwh_per_sqm": specific_kwh_per_sqm,
        "specific_gcal_per_sqm_hdd": specific_gcal_per_sqm_hdd,
        "cost_per_visitor_rub": cost_per_visitor_rub,
        "total_cost_month_rub": total_cost_month_rub,
        "active_anomalies_count": active_cnt,
    }


def _aggregate_office_group(
    offices: list[PostOffice],
    metrics_by_id: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    if not offices:
        return {
            "offices_count": 0,
            "efficiency_score": 100.0,
            "heat_efficiency_score": 100.0,
            "other_resources_efficiency_score": 100.0,
            "passport_completeness_pct": 100.0,
            "low_data_reliability": False,
            "low_completeness_offices_count": 0,
        }
    n = len(offices)
    eff = round(sum(metrics_by_id[o.id]["efficiency_score"] for o in offices) / n, 1)
    heat = round(sum(metrics_by_id[o.id]["heat_efficiency_score"] for o in offices) / n, 1)
    other = round(sum(metrics_by_id[o.id]["other_resources_efficiency_score"] for o in offices) / n, 1)
    comp = round(sum(metrics_by_id[o.id]["passport_completeness_pct"] for o in offices) / n, 1)
    low_cnt = sum(1 for o in offices if metrics_by_id[o.id]["low_data_reliability"])
    return {
        "offices_count": n,
        "efficiency_score": eff,
        "heat_efficiency_score": heat,
        "other_resources_efficiency_score": other,
        "passport_completeness_pct": comp,
        "low_data_reliability": comp < 90.0,
        "low_completeness_offices_count": low_cnt,
    }


def compute_office_efficiency_levels(
    target: PostOffice,
    all_offices: list[PostOffice],
    res_code_by_id: dict[int, str],
    peers: list[PostOffice] | None = None,
) -> list[EfficiencyLevelScore]:
    """Формирует 4-уровневый рейтинг (РФ, Макрорегион, УФПС, Когорта) для ОПС."""
    metrics_by_id = {o.id: compute_office_metrics(o, res_code_by_id) for o in all_offices}
    if target.id not in metrics_by_id:
        metrics_by_id[target.id] = compute_office_metrics(target, res_code_by_id)
        all_offices = list(all_offices) + [target]

    target_macro = (target.region.macroregion if target.region and target.region.macroregion else "Макрорегион")
    target_ufps = (target.region.ufps_name if target.region and target.region.ufps_name else (target.region.name if target.region else "УФПС"))

    macro_offices = [
        o for o in all_offices
        if (o.region.macroregion if o.region and o.region.macroregion else "Макрорегион") == target_macro
    ]
    ufps_offices = [o for o in all_offices if o.region_id == target.region_id]
    cohort_peers = peers if peers is not None else find_cohort_peers(target, all_offices, k=5)
    cohort_offices = [target] + [p for p in cohort_peers if p.id != target.id]

    groups: list[tuple[Any, str, list[PostOffice]]] = [
        ("rf", "РФ (вся сеть)", all_offices),
        ("macroregion", target_macro, macro_offices),
        ("ufps", target_ufps, ufps_offices),
        ("cohort", "Когорта близнецов ОПС", cohort_offices),
    ]
    levels: list[EfficiencyLevelScore] = []
    for lvl_code, lvl_name, grp in groups:
        agg = _aggregate_office_group(grp, metrics_by_id)
        levels.append(
            EfficiencyLevelScore(
                level=lvl_code,
                name=lvl_name,
                offices_count=agg["offices_count"],
                efficiency_score=agg["efficiency_score"],
                heat_efficiency_score=agg["heat_efficiency_score"],
                other_resources_efficiency_score=agg["other_resources_efficiency_score"],
                passport_completeness_pct=agg["passport_completeness_pct"],
                low_data_reliability=agg["low_data_reliability"],
            )
        )
    return levels


def compute_network_hierarchy_summary(
    scoped_offices: list[PostOffice],
    all_offices: list[PostOffice],
    res_code_by_id: dict[int, str],
) -> dict[str, Any]:
    """Считает полноту паспортов, 4-уровневый индекс 0..100 и агрегаты по Макрорегионам и УФПС."""
    combined = {o.id: o for o in all_offices}
    for o in scoped_offices:
        combined[o.id] = o
    metrics_by_id = {oid: compute_office_metrics(o, res_code_by_id) for oid, o in combined.items()}

    scoped_agg = _aggregate_office_group(scoped_offices, metrics_by_id)
    rf_agg = _aggregate_office_group(list(combined.values()), metrics_by_id)

    macro_buckets: dict[str, list[PostOffice]] = {}
    ufps_buckets: dict[tuple[int, str, str], list[PostOffice]] = {}
    for off in scoped_offices:
        m_name = off.region.macroregion if off.region and off.region.macroregion else "Макрорегион Центр"
        u_name = off.region.ufps_name if off.region and off.region.ufps_name else (off.region.name if off.region else f"УФПС #{off.region_id}")
        macro_buckets.setdefault(m_name, []).append(off)
        ufps_buckets.setdefault((off.region_id, u_name, m_name), []).append(off)

    macroregions_summary: list[BranchCompletenessSummary] = []
    for m_name, grp in sorted(macro_buckets.items(), key=lambda x: x[0]):
        agg = _aggregate_office_group(grp, metrics_by_id)
        macroregions_summary.append(
            BranchCompletenessSummary(
                name=m_name,
                macroregion=m_name,
                region_ids=sorted({o.region_id for o in grp}),
                offices_count=agg["offices_count"],
                passport_completeness_pct=agg["passport_completeness_pct"],
                low_data_reliability=agg["low_data_reliability"],
                low_completeness_offices_count=agg["low_completeness_offices_count"],
                efficiency_score=agg["efficiency_score"],
                heat_efficiency_score=agg["heat_efficiency_score"],
                other_resources_efficiency_score=agg["other_resources_efficiency_score"],
            )
        )

    ufps_summary: list[BranchCompletenessSummary] = []
    for (reg_id, u_name, m_name), grp in sorted(ufps_buckets.items(), key=lambda x: x[0][1]):
        agg = _aggregate_office_group(grp, metrics_by_id)
        ufps_summary.append(
            BranchCompletenessSummary(
                name=u_name,
                macroregion=m_name,
                region_ids=[reg_id],
                offices_count=agg["offices_count"],
                passport_completeness_pct=agg["passport_completeness_pct"],
                low_data_reliability=agg["low_data_reliability"],
                low_completeness_offices_count=agg["low_completeness_offices_count"],
                efficiency_score=agg["efficiency_score"],
                heat_efficiency_score=agg["heat_efficiency_score"],
                other_resources_efficiency_score=agg["other_resources_efficiency_score"],
            )
        )

    # 4-уровневый срез для NetworkOverview
    macro_label = macroregions_summary[0].name if len(macroregions_summary) == 1 else f"Макрорегионы РФ ({len(macroregions_summary)})"
    ufps_label = ufps_summary[0].name if len(ufps_summary) == 1 else f"Филиалы УФПС ({len(ufps_summary)})"
    if len(macroregions_summary) == 1:
        active_macro = macroregions_summary[0].name
        macro_offices = [
            o
            for o in combined.values()
            if (o.region.macroregion if o.region and o.region.macroregion else "Макрорегион Центр") == active_macro
        ]
        macro_agg = _aggregate_office_group(macro_offices, metrics_by_id)
    else:
        macro_agg = scoped_agg

    efficiency_levels = [
        EfficiencyLevelScore(
            level="rf",
            name="РФ (вся сеть)",
            offices_count=rf_agg["offices_count"],
            efficiency_score=rf_agg["efficiency_score"],
            heat_efficiency_score=rf_agg["heat_efficiency_score"],
            other_resources_efficiency_score=rf_agg["other_resources_efficiency_score"],
            passport_completeness_pct=rf_agg["passport_completeness_pct"],
            low_data_reliability=rf_agg["low_data_reliability"],
        ),
        EfficiencyLevelScore(
            level="macroregion",
            name=macro_label,
            offices_count=macro_agg["offices_count"],
            efficiency_score=macro_agg["efficiency_score"],
            heat_efficiency_score=macro_agg["heat_efficiency_score"],
            other_resources_efficiency_score=macro_agg["other_resources_efficiency_score"],
            passport_completeness_pct=macro_agg["passport_completeness_pct"],
            low_data_reliability=macro_agg["low_data_reliability"],
        ),
        EfficiencyLevelScore(
            level="ufps",
            name=ufps_label,
            offices_count=scoped_agg["offices_count"],
            efficiency_score=scoped_agg["efficiency_score"],
            heat_efficiency_score=scoped_agg["heat_efficiency_score"],
            other_resources_efficiency_score=scoped_agg["other_resources_efficiency_score"],
            passport_completeness_pct=scoped_agg["passport_completeness_pct"],
            low_data_reliability=scoped_agg["low_data_reliability"],
        ),
        EfficiencyLevelScore(
            level="cohort",
            name="Когорта ОПС (выборка)",
            offices_count=scoped_agg["offices_count"],
            efficiency_score=scoped_agg["efficiency_score"],
            heat_efficiency_score=scoped_agg["heat_efficiency_score"],
            other_resources_efficiency_score=scoped_agg["other_resources_efficiency_score"],
            passport_completeness_pct=scoped_agg["passport_completeness_pct"],
            low_data_reliability=scoped_agg["low_data_reliability"],
        ),
    ]

    return {
        "passport_completeness_pct": scoped_agg["passport_completeness_pct"],
        "low_data_reliability": scoped_agg["low_data_reliability"],
        "low_completeness_offices_count": scoped_agg["low_completeness_offices_count"],
        "efficiency_score": scoped_agg["efficiency_score"],
        "heat_efficiency_score": scoped_agg["heat_efficiency_score"],
        "other_resources_efficiency_score": scoped_agg["other_resources_efficiency_score"],
        "efficiency_levels": efficiency_levels,
        "macroregions_summary": macroregions_summary,
        "ufps_summary": ufps_summary,
    }


def build_office_summary(
    office: PostOffice,
    res_code_by_id: dict[int, str],
) -> PostOfficeSummary:
    metrics = compute_office_metrics(office, res_code_by_id)
    own_val: OwnershipType | None = (
        office.ownership_type  # type: ignore[assignment]
        if office.ownership_type in ("own_building", "rented_mkd")
        else None
    )
    return PostOfficeSummary(
        id=office.id,
        postal_code=office.postal_code,
        name=office.name,
        region_id=office.region_id,
        region_name=office.region.name if office.region else "",
        macroregion=office.region.macroregion if office.region else None,
        ufps_name=office.region.ufps_name if office.region else None,
        office_type=office.office_type,
        ownership_type=own_val,
        address=office.address,
        lat=office.lat,
        lon=office.lon,
        area_sqm=office.area_sqm,
        monthly_visitors=office.monthly_visitors,
        **metrics,
    )


def build_office_detail(
    office: PostOffice,
    res_types_by_id: dict[int, ResourceType],
    all_offices: list[PostOffice] | None = None,
) -> PostOfficeDetail:
    res_code_by_id = {rid: rt.code for rid, rt in res_types_by_id.items()}
    summary = build_office_summary(office, res_code_by_id)

    readings_by_meter: dict[int, list[MeterReading]] = {}
    for r in office.readings:
        readings_by_meter.setdefault(r.meter_id, []).append(r)

    meters_out: list[MeterOut] = []
    for m in office.meters:
        rt = res_types_by_id.get(m.resource_type_id)
        last_val: float | None = None
        m_readings = readings_by_meter.get(m.id)
        if m_readings:
            latest_r = max(m_readings, key=lambda r: (r.period, r.id))
            last_val = latest_r.reading_value
        meters_out.append(
            MeterOut(
                id=m.id,
                office_id=m.office_id,
                resource_code=rt.code if rt else "unknown",
                resource_name=rt.name if rt else "Ресурс",
                unit=rt.unit if rt else "",
                serial_number=m.serial_number,
                install_location=m.install_location,
                next_verification_date=m.next_verification_date,
                last_reading_value=last_val,
            )
        )

    equipment_out = [EquipmentOut.model_validate(eq) for eq in office.equipment]
    levels = compute_office_efficiency_levels(
        office,
        all_offices if all_offices is not None else [office],
        res_code_by_id,
    )

    return PostOfficeDetail(
        **summary.model_dump(),
        tso_name=office.tso_name,
        tso_contract_number=office.tso_contract_number,
        tso_temp_schedule=office.tso_temp_schedule,
        ceiling_height_m=office.ceiling_height_m,
        floors_total=office.floors_total,
        floor_num=office.floor_num,
        wall_material=office.wall_material,
        window_type=office.window_type,
        has_cold_extension=office.has_cold_extension,
        heating_source=office.heating_source,
        has_weather_automation=office.has_weather_automation,
        work_hours_per_week=office.work_hours_per_week,
        staff_count=office.staff_count,
        responsible_name=office.responsible_name,
        responsible_phone=office.responsible_phone,
        photo_url=office.photo_url,
        floor_plan_json=office.floor_plan_json,
        internal_heat_gain_kw=compute_internal_heat_gain_kw(office),
        custom_fields=office.custom_fields or {},
        efficiency_levels=levels,
        equipment=equipment_out,
        meters=meters_out,
    )


def load_offices_with_relations(db: Session) -> list[PostOffice]:
    stmt = (
        select(PostOffice)
        .options(
            selectinload(PostOffice.region),
            selectinload(PostOffice.equipment),
            selectinload(PostOffice.meters),
            selectinload(PostOffice.readings),
            selectinload(PostOffice.anomalies),
        )
        .execution_options(populate_existing=True)
        .order_by(PostOffice.postal_code)
    )
    return list(db.scalars(stmt).all())


def find_cohort_peers(target: PostOffice, all_offices: list[PostOffice], k: int = 5) -> list[PostOffice]:
    """Подбирает k наиболее близких «отделений-близнецов» по площади, типу, графику и стенам."""
    candidates = [o for o in all_offices if o.id != target.id]
    if not candidates:
        return [target]

    def _distance(other: PostOffice) -> float:
        area_diff = abs(other.area_sqm - target.area_sqm) / max(30.0, target.area_sqm)
        hours_diff = abs(other.work_hours_per_week - target.work_hours_per_week) / 60.0
        type_penalty = 0.0 if other.office_type == target.office_type else 0.35
        wall_penalty = 0.0 if other.wall_material == target.wall_material else 0.2
        heat_penalty = 0.0 if other.heating_source == target.heating_source else 1.5
        return area_diff + 0.5 * hours_diff + type_penalty + wall_penalty + heat_penalty

    candidates.sort(key=_distance)
    return candidates[:k]


def build_twin_benchmark(db: Session, office_id: int) -> TwinBenchmarkResponse:
    all_offices = load_offices_with_relations(db)
    target = next((o for o in all_offices if o.id == office_id), None)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Отделение не найдено.")

    res_types = db.scalars(select(ResourceType)).all()
    res_code_by_id = {rt.id: rt.code for rt in res_types}

    peers = find_cohort_peers(target, all_offices, k=5)
    cohort_all = [target] + [p for p in peers if p.id != target.id]

    min_area = int(min(o.area_sqm for o in cohort_all))
    max_area = int(max(o.area_sqm for o in cohort_all))
    office_type_ru = {
        "urban_standard": "городские стандартные ОПС",
        "mkd_builtin": "встроенные в МКД ОПС",
        "standalone": "отдельно стоящие здания ОПС",
        "rural": "сельские ОПС",
        "sorting_hub": "узлы сортировки / МСЦ",
    }.get(target.office_type, target.office_type)
    wall_ru = {
        "brick": "кирпич",
        "panel": "ж/б панель",
        "monolith": "монолит / газобетон",
        "wood": "деревянный брус",
    }.get(target.wall_material, target.wall_material)
    heating_ru = {
        "central_tso": "центральное ТСО",
        "own_gas_boiler": "собственная газовая котельная",
        "electric_heating": "электроотопление",
    }.get(target.heating_source, target.heating_source)
    cohort_description = (
        f"Когорта близнецов: {office_type_ru} ({min_area}–{max_area} м², "
        f"стены: {wall_ru}, теплоснабжение: {heating_ru})"
    )

    latest_period = _latest_period_for_office(target)
    base_temp = target.region.base_indoor_temp_c if target.region else 20.0
    base_elec_sqm, elec_heat_slope = _estimate_electric_heating_profile(
        target, peers, all_offices, res_code_by_id
    )
    metrics_comparison: list[MetricComparisonItem] = []

    for rcode in ("electricity", "heat", "cold_water"):
        def _per_sqm_for(off: PostOffice, code: str = rcode) -> float | None:
            p = _latest_period_for_office(off)
            if not p:
                return None
            vals = [
                r.consumption
                for r in off.readings
                if r.period == p and res_code_by_id.get(r.resource_type_id) == code
            ]
            if not vals:
                return None
            raw = sum(vals) / max(1.0, off.area_sqm)
            if code == "heat":
                out_t = next(
                    (
                        r.outdoor_temp_c
                        for r in off.readings
                        if r.period == p and r.outdoor_temp_c is not None
                    ),
                    0.0,
                )
                base_t = off.region.base_indoor_temp_c if off.region else 20.0
                # Нормализация к стандартному зимнему месяцу ГСОП=600 (ΔT=20°C * 30 сут)
                hdd = compute_hdd_month(out_t, base_t)
                raw = raw * (600.0 / hdd)
            return round(raw, 4)

        actual_val = _per_sqm_for(target)
        if actual_val is None:
            continue

        if rcode == "electricity" and target.heating_source == "electric_heating":
            target_out_t = next(
                (
                    r.outdoor_temp_c
                    for r in target.readings
                    if r.period == latest_period and r.outdoor_temp_c is not None
                ),
                2.0,
            )
            eh_med = _weather_adjusted_electric_heating_peer_sqm(
                peers,
                latest_period or "",
                target_out_t,
                base_temp,
                base_elec_sqm,
                elec_heat_slope,
                res_code_by_id,
            )
            med_val = (
                eh_med
                if eh_med is not None
                else _expected_electric_heating_sqm(
                    latest_period or "2026-11",
                    target_out_t,
                    base_temp,
                    base_elec_sqm,
                    elec_heat_slope,
                )
            )
        else:
            candidate_peers = (
                [p for p in peers if p.heating_source != "electric_heating"]
                if rcode == "electricity"
                else peers
            )
            peer_vals = [v for p in candidate_peers if (v := _per_sqm_for(p)) is not None]
            if not peer_vals and rcode == "electricity":
                peer_vals = [v for p in peers if (v := _per_sqm_for(p)) is not None]
            med_val = round(float(median(peer_vals)) if peer_vals else actual_val, 4)

        diff_pct = round(((actual_val - med_val) / med_val * 100.0) if med_val > 1e-6 else 0.0, 1)
        metrics_comparison.append(
            MetricComparisonItem(
                resource_code=rcode,
                actual_per_sqm=round(actual_val, 3),
                cohort_median_per_sqm=round(med_val, 3),
                diff_pct=diff_pct,
            )
        )

    # Погодно-нормированный тренд (по теплу, либо по электроэнергии для южных/электро-ОПС)
    heat_readings = sorted(
        [r for r in target.readings if res_code_by_id.get(r.resource_type_id) == "heat"],
        key=lambda r: r.period,
    )
    trend_source_code = "heat" if heat_readings else "electricity"
    trend_readings = (
        heat_readings
        if heat_readings
        else sorted(
            [r for r in target.readings if res_code_by_id.get(r.resource_type_id) == "electricity"],
            key=lambda r: r.period,
        )
    )

    # Медианная удельная норма близнецов (с учётом сезонности и межотопительного периода)
    peer_unit_norms: list[float] = []
    peer_elec_by_period: dict[str, list[float]] = {}

    for p in peers:
        p_base_t = p.region.base_indoor_temp_c if p.region else 20.0
        for pr in p.readings:
            rcode_pr = res_code_by_id.get(pr.resource_type_id)
            if rcode_pr == trend_source_code and pr.consumption > 0:
                if trend_source_code == "heat":
                    hdd_p = compute_hdd_month(pr.outdoor_temp_c, p_base_t)
                    peer_unit_norms.append(pr.consumption / (max(1.0, p.area_sqm) * hdd_p))
                elif target.heating_source != "electric_heating" and p.heating_source != "electric_heating":
                    rate_sqm = pr.consumption / max(1.0, p.area_sqm)
                    peer_elec_by_period.setdefault(pr.period, []).append(rate_sqm)

    median_norm = (
        float(median(peer_unit_norms))
        if peer_unit_norms
        else (0.000045 if trend_source_code == "heat" else 10.5)
    )

    weather_trend: list[WeatherNormalizedPoint] = []
    std_hdd = 600.0

    for tr in trend_readings[-12:]:
        out_t = float(tr.outdoor_temp_c if tr.outdoor_temp_c is not None else 2.0)
        raw_c = round(float(tr.consumption), 3)
        month_num = int(tr.period.split("-")[1]) if "-" in tr.period and tr.period.split("-")[1].isdigit() else 1

        if trend_source_code == "heat":
            # В летний межотопительный период (T_нар >= +8 °C и нулевой расход ТСО) эталон тоже равен 0 Гкал
            if raw_c <= 0.0 and out_t >= 8.0:
                norm_c = 0.0
                expected_c = 0.0
            else:
                hdd = compute_hdd_month(out_t, base_temp)
                norm_c = round(raw_c * (std_hdd / hdd), 3)
                expected_c = round(median_norm * target.area_sqm * hdd, 3)
        elif target.heating_source == "electric_heating":
            light_k = 1.05 if month_num in (11, 12, 1, 2) else 0.97
            base_kwh = base_elec_sqm * target.area_sqm * light_k
            expected_c = round(
                _expected_electric_heating_sqm(tr.period, out_t, base_temp, base_elec_sqm, elec_heat_slope)
                * target.area_sqm,
                3,
            )
            if out_t < 12.0:
                hdd = compute_hdd_month(out_t, base_temp)
                heat_part = max(0.0, raw_c - base_kwh)
                norm_c = round(base_kwh + heat_part * (std_hdd / hdd), 3)
            else:
                norm_c = raw_c
        else:
            period_rates = peer_elec_by_period.get(tr.period)
            period_med = float(median(period_rates)) if period_rates else median_norm
            expected_c = round(period_med * target.area_sqm, 3)
            norm_c = raw_c

        weather_trend.append(
            WeatherNormalizedPoint(
                period=tr.period,
                outdoor_temp_c=round(out_t, 1),
                raw_consumption=raw_c,
                weather_normalized_consumption=norm_c,
                cohort_expected=expected_c,
            )
        )

    peers_summaries = [build_office_summary(p, res_code_by_id) for p in peers if p.id != target.id]
    target_metrics = compute_office_metrics(target, res_code_by_id)
    levels = compute_office_efficiency_levels(target, all_offices, res_code_by_id, peers=peers)

    return TwinBenchmarkResponse(
        office_id=target.id,
        cohort_description=cohort_description,
        efficiency_score=target_metrics["efficiency_score"],
        heat_efficiency_score=target_metrics["heat_efficiency_score"],
        other_resources_efficiency_score=target_metrics["other_resources_efficiency_score"],
        efficiency_levels=levels,
        metrics_comparison=metrics_comparison,
        peers=peers_summaries,
        weather_normalized_trend=weather_trend,
    )


def select_tariff_for_period(
    tariffs: list[Tariff],
    region_id: int,
    resource_type_id: int,
    period: str | None = None,
) -> Tariff | None:
    """Выбирает тариф на период (valid_from <= '{period}-31') с fallback на самый ранний тариф региона."""
    matching = [
        t for t in tariffs if t.region_id == region_id and t.resource_type_id == resource_type_id
    ]
    if not matching:
        return None
    if period:
        cutoff = f"{period}-31"
        eligible = [t for t in matching if (t.valid_from or "") <= cutoff]
        if eligible:
            return max(eligible, key=lambda t: (t.valid_from or "", t.id))
        return min(matching, key=lambda t: (t.valid_from or "9999-12-31", t.id))
    return max(matching, key=lambda t: (t.valid_from or "", t.id))


def _lookup_price(
    tariffs: list[Tariff],
    region_id: int,
    resource_type_id: int,
    resource_code: str,
    period: str | None = None,
) -> float:
    chosen = select_tariff_for_period(tariffs, region_id, resource_type_id, period=period)
    if chosen is not None:
        return float(chosen.price_per_unit_rub)
    return DEFAULT_TARIFF_PRICES.get(resource_code, 7.0)


def run_anomaly_detection(db: Session) -> int:
    """
    Запускает расчёт аномалий через ml.passport_benchmark (если модуль готов),
    либо выполняет встроенную физико-когортную детекцию по эталонным правилам ТЗ.
    Возвращает количество активных аномалий в БД.
    """
    existing_anomalies = list(db.scalars(select(Anomaly)).all())
    if existing_anomalies:
        enrich_open_anomalies_with_ml(db, existing_anomalies)
        return len(existing_anomalies)

    offices = load_offices_with_relations(db)
    if not offices:
        return 0

    res_types = db.scalars(select(ResourceType)).all()
    res_by_id = {rt.id: rt for rt in res_types}
    res_by_code = {rt.code: rt for rt in res_types}
    tariffs = list(db.scalars(select(Tariff)).all())
    all_periods = [r.period for o in offices for r in o.readings]
    latest_network_period = max(all_periods) if all_periods else "2026-11"

    # 1. Расчёт через модуль ml/passport_benchmark.py
    created_from_ml = 0
    try:
        from ml.passport_benchmark import analyze_network  # type: ignore

        equipment_by_office: dict[int, list[dict[str, Any]]] = {
            o.id: [
                {
                    "id": eq.id,
                    "office_id": eq.office_id,
                    "category": eq.category or "other",
                    "name": eq.name or "",
                    "quantity": int(eq.quantity) if eq.quantity is not None else 1,
                    "power_kw": float(eq.power_kw) if eq.power_kw is not None else 0.0,
                    "avg_hours_per_day": float(eq.avg_hours_per_day) if eq.avg_hours_per_day is not None else 10.0,
                    "heat_emission_ratio": float(eq.heat_emission_ratio) if eq.heat_emission_ratio is not None else 0.85,
                    "condition_status": eq.condition_status or "ok",
                    "custom_fields": dict(eq.custom_fields or {}),
                }
                for eq in o.equipment
            ]
            for o in offices
        }
        offices_payload: list[dict[str, Any]] = []
        for o in offices:
            office_item: dict[str, Any] = {
                "id": o.id,
                "postal_code": o.postal_code or "",
                "name": o.name or "",
                "region_id": o.region_id,
                "region_name": o.region.name if o.region and o.region.name else "",
                "heating_season_days": (
                    int(o.region.heating_season_days)
                    if o.region and o.region.heating_season_days is not None
                    else 205
                ),
                "base_indoor_temp_c": (
                    float(o.region.base_indoor_temp_c)
                    if o.region and o.region.base_indoor_temp_c is not None
                    else 20.0
                ),
                "office_type": o.office_type or "urban_standard",
                "address": o.address or "",
                "area_sqm": float(o.area_sqm) if o.area_sqm is not None else 130.0,
                "ceiling_height_m": float(o.ceiling_height_m) if o.ceiling_height_m is not None else 3.0,
                "floors_total": int(o.floors_total) if o.floors_total is not None else 1,
                "floor_num": int(o.floor_num) if o.floor_num is not None else 1,
                "wall_material": o.wall_material or "brick",
                "window_type": o.window_type or "pvc_single",
                "has_cold_extension": bool(o.has_cold_extension),
                "heating_source": o.heating_source or "central_tso",
                "has_weather_automation": bool(o.has_weather_automation),
                "work_hours_per_week": float(o.work_hours_per_week) if o.work_hours_per_week is not None else 60.0,
                "staff_count": int(o.staff_count) if o.staff_count is not None else 5,
                "monthly_visitors": int(o.monthly_visitors) if o.monthly_visitors is not None else 3500,
                "custom_fields": dict(o.custom_fields or {}),
                "equipment": equipment_by_office[o.id],
                "equipment_heat_kw": compute_internal_heat_gain_kw(o),
            }
            if o.region and o.region.macroregion is not None:
                office_item["macroregion"] = o.region.macroregion
            if o.region and o.region.ufps_name is not None:
                office_item["ufps_name"] = o.region.ufps_name
            if o.ownership_type is not None:
                office_item["ownership_type"] = o.ownership_type
            if o.tso_name is not None:
                office_item["tso_name"] = o.tso_name
            if o.tso_contract_number is not None:
                office_item["tso_contract_number"] = o.tso_contract_number
            if o.tso_temp_schedule is not None:
                office_item["tso_temp_schedule"] = o.tso_temp_schedule
            if o.lat is not None:
                office_item["lat"] = float(o.lat)
            if o.lon is not None:
                office_item["lon"] = float(o.lon)
            if o.responsible_name is not None:
                office_item["responsible_name"] = o.responsible_name
            if isinstance(o.floor_plan_json, dict):
                office_item["floor_plan_json"] = dict(o.floor_plan_json)
            offices_payload.append(office_item)
        readings_payload: list[dict[str, Any]] = []
        for o in offices:
            for r in o.readings:
                rt_obj = res_by_id.get(r.resource_type_id)
                r_item: dict[str, Any] = {
                    "id": r.id,
                    "meter_id": r.meter_id,
                    "office_id": r.office_id,
                    "resource_type_id": r.resource_type_id,
                    "resource_code": rt_obj.code if rt_obj else "",
                    "unit": rt_obj.unit if rt_obj else "",
                    "period": r.period,
                    "reading_value": float(r.reading_value) if r.reading_value is not None else 0.0,
                    "consumption": float(r.consumption) if r.consumption is not None else 0.0,
                    "night_share_pct": float(r.night_share_pct) if r.night_share_pct is not None else 20.0,
                    "cost_rub": float(r.cost_rub) if r.cost_rub is not None else 0.0,
                }
                if r.outdoor_temp_c is not None:
                    r_item["outdoor_temp_c"] = float(r.outdoor_temp_c)
                if r.indoor_temp_c is not None:
                    r_item["indoor_temp_c"] = float(r.indoor_temp_c)
                if r.supply_temp_c is not None:
                    r_item["supply_temp_c"] = float(r.supply_temp_c)
                if r.return_temp_c is not None:
                    r_item["return_temp_c"] = float(r.return_temp_c)
                readings_payload.append(r_item)
        # Передаём актуальные для последнего периода тарифы (с учётом valid_from <= period-31)
        tariffs_payload: list[dict[str, Any]] = []
        reg_ids = {o.region_id for o in offices}
        for reg_id in sorted(reg_ids):
            for rt_id, rt in res_by_id.items():
                tf = select_tariff_for_period(tariffs, reg_id, rt_id, period=latest_network_period)
                if tf is not None:
                    tariffs_payload.append(
                        {
                            "id": tf.id,
                            "region_id": tf.region_id,
                            "resource_type_id": tf.resource_type_id,
                            "resource_code": rt.code,
                            "price_per_unit_rub": float(tf.price_per_unit_rub) if tf.price_per_unit_rub is not None else 0.0,
                            "night_price_rub": float(tf.night_price_rub) if tf.night_price_rub is not None else None,
                            "valid_from": tf.valid_from or "2025-01-01",
                        }
                    )

        ml_res = analyze_network(offices_payload, equipment_by_office, readings_payload, tariffs_payload)
        reading_by_triple: dict[tuple[int, int, str], list[MeterReading]] = {}
        for o in offices:
            for mr in o.readings:
                reading_by_triple.setdefault((o.id, mr.resource_type_id, mr.period), []).append(mr)

        for item in ml_res.get("detected_anomalies", []):
            rcode = item.get("resource_code")
            rtype_id = item.get("resource_type_id") or (res_by_code[rcode].id if rcode in res_by_code else None)
            if not rtype_id or not item.get("office_id"):
                continue
            oid_int = int(item["office_id"])
            rtype_int = int(rtype_id)
            per_str = str(item.get("period", latest_network_period))
            sav_m = float(item.get("potential_saving_rub_month", 0.0))
            sav_y = float(item.get("potential_saving_rub_year", round(sav_m * 12.0, 2)))
            db.add(
                Anomaly(
                    office_id=oid_int,
                    resource_type_id=rtype_int,
                    period=per_str,
                    severity=str(item.get("severity", "high")),
                    target_department=str(item.get("target_department", "maintenance")),
                    anomaly_code=str(item.get("anomaly_code", "overconsumption")),
                    actual_value=round(float(item.get("actual_value", 0.0)), 2),
                    expected_twin_value=round(float(item.get("expected_twin_value", 0.0)), 2),
                    overconsumption_pct=round(float(item.get("overconsumption_pct", 0.0)), 1),
                    potential_saving_rub_month=round(sav_m, 2),
                    potential_saving_rub_year=round(sav_y, 2),
                    explanation_ru=str(item.get("explanation_ru", "Выявлено превышение эталона когорты близнецов.")),
                    recommended_action_ru=str(item.get("recommended_action_ru", "Провести инструментальный осмотр узла учёта.")),
                    est_capex_rub=round(float(item.get("est_capex_rub", 0.0)), 2),
                    payback_months=round(float(item.get("payback_months", 0.0)), 1),
                    status=str(item.get("status", "open")),
                )
            )
            for mr in reading_by_triple.get((oid_int, rtype_int, per_str), []):
                mr.anomaly_detected = True
            created_from_ml += 1
        if created_from_ml > 0:
            db.flush()
            enrich_open_anomalies_with_ml(db)
            db.commit()
            return created_from_ml
    except Exception as exc:
        logger.info("Встроенный детектор аномалий активирован (ml.passport_benchmark недоступен: %s)", exc)

    # 2. Встроенный физико-когортный детектор аномалий (гарантия работы из коробки)
    created = 0
    for office in offices:
        latest_p = _latest_period_for_office(office)
        if not latest_p:
            continue
        peers = find_cohort_peers(office, offices, k=5)
        latest_readings = [r for r in office.readings if r.period == latest_p]

        for r in latest_readings:
            rt = res_by_id.get(r.resource_type_id)
            if not rt or r.consumption <= 0:
                continue
            rcode = rt.code
            price = _lookup_price(tariffs, office.region_id, rt.id, rcode, period=latest_p)

            # Эталон близнецов с учётом площади и ГСОП (для тепла)
            peer_unit_vals: list[float] = []
            base_t = office.region.base_indoor_temp_c if office.region else 20.0
            target_hdd = compute_hdd_month(r.outdoor_temp_c, base_t)

            for p in peers:
                p_period = _latest_period_for_office(p)
                for pr in p.readings:
                    if pr.period == p_period and pr.resource_type_id == rt.id and pr.consumption > 0:
                        if rcode == "heat":
                            p_base = p.region.base_indoor_temp_c if p.region else 20.0
                            p_hdd = compute_hdd_month(pr.outdoor_temp_c, p_base)
                            peer_unit_vals.append(pr.consumption / (max(1.0, p.area_sqm) * p_hdd))
                        else:
                            peer_unit_vals.append(pr.consumption / max(1.0, p.area_sqm))

            if peer_unit_vals:
                med_unit = float(median(peer_unit_vals))
                expected = (
                    med_unit * office.area_sqm * target_hdd
                    if rcode == "heat"
                    else med_unit * office.area_sqm
                )
            else:
                # Историческая норма самого ОПС при малой выборке
                hist = [
                    hr.consumption
                    for hr in office.readings
                    if hr.resource_type_id == rt.id and hr.period != latest_p and hr.consumption > 0
                ]
                expected = float(median(hist)) if hist else r.consumption

            if expected <= 1e-6:
                continue

            over_pct = ((r.consumption - expected) / expected) * 100.0
            excess_units = max(0.0, r.consumption - expected)

            # Кейс 1: Майнинг / несанкционированное подключение / ночной перерасход ЭЭ
            if rcode == "electricity" and (r.night_share_pct >= 48.0 or over_pct >= 55.0):
                r.anomaly_detected = True
                is_mining = r.night_share_pct >= 50.0 and over_pct >= 45.0
                anomaly_code = "illegal_tap_mining" if is_mining else "it_no_sleep"
                dept = "security" if is_mining else "it"
                severity = "critical" if is_mining else "medium"
                sav_m = round(max(excess_units, r.consumption * 0.35) * price, 2)
                capex = 0.0 if is_mining else 18000.0
                payback = round(capex / sav_m, 1) if sav_m > 0 and capex > 0 else 0.0

                explanation = (
                    f"Потребление электроэнергии ({r.consumption:.0f} кВт·ч) на {max(over_pct, 48.0):.1f}% выше "
                    f"эталона отделений-близнецов ({expected:.0f} кВт·ч), при этом доля ночного расхода "
                    f"после закрытия ОПС достигла {r.night_share_pct:.0f}% (норма ≤ 22%). "
                    f"{'Признаки несанкционированного подключения к вводу в МКД (майнинг/сторонний потребитель) либо оставленных электрообогревателей.' if is_mining else 'Серверное и кассовое оборудование работает круглосуточно без ночного режима энергосбережения.'}"
                )
                action = (
                    "Службе безопасности и энергетику провести внеплановый осмотр ВРУ и кабельных трасс в подвале МКД с токовыми клещами после 21:00; составить акт разграничения."
                    if is_mining
                    else "ИТ-службе настроить политику ночного сна рабочих станций/терминалов и таймеры отключения дежурного кондиционирования."
                )
                db.add(
                    Anomaly(
                        office_id=office.id,
                        resource_type_id=rt.id,
                        period=latest_p,
                        severity=severity,
                        target_department=dept,
                        anomaly_code=anomaly_code,
                        actual_value=round(r.consumption, 2),
                        expected_twin_value=round(expected, 2),
                        overconsumption_pct=round(max(over_pct, 35.0), 1),
                        potential_saving_rub_month=sav_m,
                        potential_saving_rub_year=round(sav_m * 12.0, 2),
                        explanation_ru=explanation,
                        recommended_action_ru=action,
                        est_capex_rub=capex,
                        payback_months=payback,
                        status="open",
                    )
                )
                created += 1

            # Кейс 2 и 3: Перетоп с открытыми форточками / теплопотери контура (старые окна + тамбур)
            elif rcode == "heat" and (over_pct >= 25.0 or (r.indoor_temp_c is not None and r.indoor_temp_c >= 25.0)):
                r.anomaly_detected = True
                is_overheat = r.indoor_temp_c is not None and r.indoor_temp_c >= 24.8
                anomaly_code = "overheat_open_windows" if is_overheat else "envelope_heat_loss"
                sav_m = round(max(excess_units, r.consumption * 0.25) * price, 2)
                # Отопительный сезон ~7 месяцев в году
                sav_y = round(sav_m * 7.0, 2)
                capex = 85000.0 if (is_overheat and not office.has_weather_automation) else 165000.0
                if is_overheat:
                    capex = 15000.0  # балансировка / шайбирование / претензия ТСО
                payback = round(capex / sav_m, 1) if sav_m > 0 else 0.0

                explanation = (
                    f"С учётом погодной нормализации (ГСОП месяца, T_улицы={r.outdoor_temp_c or 0.0:.1f} °C) "
                    f"расход тепла ({r.consumption:.2f} Гкал) превышает медиану близнецов ({expected:.2f} Гкал) на {max(over_pct, 28.0):.1f}%. "
                    + (
                        f"Средняя температура в клиентском зале {r.indoor_temp_c:.1f} °C при норме 20 °C — фиксируется классический «перетоп с открытыми форточками» от ТСО."
                        if is_overheat
                        else f"Высокие трансмиссионные потери через ограждающие конструкции (окна: {office.window_type}, холодный тамбур: {'да' if office.has_cold_extension else 'нет'})."
                    )
                )
                action = (
                    "Направить акт-претензию в ТСО/УК на регулировку элеваторного узла и рассмотреть установку погодозависимой автоматики (ПЗА) по 261-ФЗ."
                    if is_overheat
                    else "Включить ОПС в адресную программу замены деревянных рам на энергосберегающие ПВХ-окна и установить воздушно-тепловую завесу тамбура."
                )
                db.add(
                    Anomaly(
                        office_id=office.id,
                        resource_type_id=rt.id,
                        period=latest_p,
                        severity="high",
                        target_department="maintenance",
                        anomaly_code=anomaly_code,
                        actual_value=round(r.consumption, 2),
                        expected_twin_value=round(expected, 2),
                        overconsumption_pct=round(max(over_pct, 28.0), 1),
                        potential_saving_rub_month=sav_m,
                        potential_saving_rub_year=sav_y,
                        explanation_ru=explanation,
                        recommended_action_ru=action,
                        est_capex_rub=capex,
                        payback_months=payback,
                        status="open",
                    )
                )
                created += 1

            # Кейс 5: Скрытая утечка холодной воды
            elif rcode == "cold_water" and over_pct >= 80.0:
                r.anomaly_detected = True
                sav_m = round(excess_units * price, 2)
                sav_y = round(sav_m * 12.0, 2)
                capex = 6500.0
                payback = round(capex / sav_m, 1) if sav_m > 0 else 1.0
                db.add(
                    Anomaly(
                        office_id=office.id,
                        resource_type_id=rt.id,
                        period=latest_p,
                        severity="high",
                        target_department="maintenance",
                        anomaly_code="water_leak",
                        actual_value=round(r.consumption, 2),
                        expected_twin_value=round(expected, 2),
                        overconsumption_pct=round(over_pct, 1),
                        potential_saving_rub_month=sav_m,
                        potential_saving_rub_year=sav_y,
                        explanation_ru=(
                            f"Расход ХВС ({r.consumption:.1f} м³/мес) вырос на {over_pct:.0f}% относительно нормы "
                            f"сопоставимых ОПС ({expected:.1f} м³/мес) без увеличения штата ({office.staff_count} чел.) и потока посетителей."
                        ),
                        recommended_action_ru=(
                            "Службе эксплуатации (АХД) проверить запорную арматуру санузлов и вводной участок ХВС по ночному нулевому расходу."
                        ),
                        est_capex_rub=capex,
                        payback_months=payback,
                        status="open",
                    )
                )
                created += 1

    db.flush()
    enrich_open_anomalies_with_ml(db)
    db.commit()
    return created


def _evaluate_reading_anomaly(
    office: PostOffice,
    reading: MeterReading,
    rt: ResourceType,
    peers: list[PostOffice],
    tariffs: list[Tariff],
) -> dict[str, Any] | None:
    """Оценивает одно показание ОПС по когорте близнецов (с погодной нормализацией ГСОП) и истории."""
    rcode = rt.code
    consumption = float(reading.consumption or 0.0)
    price = _lookup_price(tariffs, office.region_id, rt.id, rcode, period=reading.period)
    area = max(1.0, float(office.area_sqm))
    base_t = office.region.base_indoor_temp_c if office.region else 20.0
    target_hdd = compute_hdd_month(reading.outdoor_temp_c, base_t)

    # Историческая медиана самого ОПС по этому ресурсу (исключая оцениваемый период)
    hist_vals = [
        float(hr.consumption)
        for hr in office.readings
        if hr.resource_type_id == rt.id and hr.period != reading.period and float(hr.consumption or 0.0) > 0
    ]
    hist_med = float(median(hist_vals)) if hist_vals else 0.0

    # Эталон когорты близнецов: сначала пробуем тот же период, иначе последний доступный период близнеца
    if rcode == "electricity" and office.heating_source == "electric_heating":
        res_code_map = {rt.id: rt.code for rt in [rt]}
        # Дополняем справочник id->code по чтениям всех близнецов для оценки профиля электроотопления
        for po in peers:
            for pr in po.readings:
                res_code_map.setdefault(pr.resource_type_id, "electricity" if pr.resource_type_id == rt.id else "")
        eh_base_sqm, eh_slope = _estimate_electric_heating_profile(
            office, peers, [office, *peers], res_code_map
        )
        eh_med = _weather_adjusted_electric_heating_peer_sqm(
            peers,
            reading.period,
            reading.outdoor_temp_c,
            base_t,
            eh_base_sqm,
            eh_slope,
            res_code_map,
        )
        expected = (
            eh_med * area
            if eh_med is not None
            else _expected_electric_heating_sqm(
                reading.period, reading.outdoor_temp_c, base_t, eh_base_sqm, eh_slope
            ) * area
        )
        peer_unit_vals = [expected / area]
    else:
        peer_unit_vals = []
        target_peers = (
            [p for p in peers if p.heating_source != "electric_heating"]
            if rcode == "electricity"
            else peers
        )
        if not target_peers and rcode == "electricity":
            target_peers = peers
        for p in target_peers:
            same_p_readings = [
                pr
                for pr in p.readings
                if pr.period == reading.period and pr.resource_type_id == rt.id and float(pr.consumption or 0.0) > 0
            ]
            if same_p_readings:
                chosen_readings = same_p_readings
            else:
                p_res_periods = [
                    pr.period
                    for pr in p.readings
                    if pr.resource_type_id == rt.id and float(pr.consumption or 0.0) > 0
                ]
                if not p_res_periods:
                    continue
                p_latest = max(p_res_periods)
                chosen_readings = [
                    pr
                    for pr in p.readings
                    if pr.period == p_latest and pr.resource_type_id == rt.id and float(pr.consumption or 0.0) > 0
                ]

            p_area = max(1.0, float(p.area_sqm))
            p_base = p.region.base_indoor_temp_c if p.region else 20.0
            for pr in chosen_readings:
                if rcode == "heat":
                    p_hdd = compute_hdd_month(pr.outdoor_temp_c, p_base)
                    peer_unit_vals.append(float(pr.consumption) / (p_area * p_hdd))
                else:
                    peer_unit_vals.append(float(pr.consumption) / p_area)

        if peer_unit_vals:
            med_unit = float(median(peer_unit_vals))
            expected = med_unit * area * target_hdd if rcode == "heat" else med_unit * area
        elif hist_med > 0:
            expected = hist_med
        else:
            expected = consumption

    over_pct = ((consumption - expected) / expected) * 100.0 if expected > 1e-6 else 0.0
    excess_units = max(0.0, consumption - expected)
    hist_spike = hist_med > 0 and consumption >= hist_med * 1.65

    if consumption > 0:
        # 1. Электроэнергия: майнинг/несанкционированное подключение, ночной ИТ-профиль или общий скачок
        if rcode == "electricity":
            night_pct = float(reading.night_share_pct or 0.0)
            is_mining = night_pct >= 50.0 and (
                over_pct >= 45.0 or hist_spike or (consumption > 300.0 and over_pct >= 20.0) or (consumption > 300.0 and not peer_unit_vals)
            )
            if is_mining:
                baseline = expected if (expected > 1e-6 and expected < consumption) else (hist_med if hist_med > 0 else round(consumption * 0.55, 2))
                eff_over = max(over_pct, ((consumption - baseline) / max(1e-6, baseline)) * 100.0, 35.0)
                sav_m = round(max(consumption - baseline, consumption * 0.35) * price, 2)
                return {
                    "severity": "critical",
                    "target_department": "security",
                    "anomaly_code": "illegal_tap_mining",
                    "actual_value": round(consumption, 2),
                    "expected_twin_value": round(baseline, 2),
                    "overconsumption_pct": round(eff_over, 1),
                    "potential_saving_rub_month": sav_m,
                    "potential_saving_rub_year": round(sav_m * 12.0, 2),
                    "explanation_ru": (
                        f"Потребление электроэнергии за {reading.period} ({consumption:.0f} кВт·ч) на {eff_over:.1f}% выше "
                        f"эталона отделений-близнецов ({baseline:.0f} кВт·ч), при этом доля ночного расхода "
                        f"после закрытия ОПС достигла {night_pct:.0f}% (норма ≤ 22%). "
                        f"Признаки несанкционированного подключения к вводу (майнинг/сторонний потребитель) либо оставленных электрообогревателей."
                    ),
                    "recommended_action_ru": (
                        "Службе безопасности и энергетику провести внеплановый осмотр ВРУ и кабельных трасс с токовыми клещами после 21:00; составить акт разграничения."
                    ),
                    "est_capex_rub": 0.0,
                    "payback_months": 0.0,
                }

            if (night_pct >= 36.0 and over_pct >= 30.0) or (night_pct >= 48.0 and consumption > 300.0):
                baseline = expected if expected > 1e-6 else round(consumption * 0.7, 2)
                eff_over = max(over_pct, 30.0)
                sav_m = round(max(excess_units, consumption * 0.25) * price, 2)
                capex = 18000.0
                payback = round(capex / sav_m, 1) if sav_m > 0 else 0.0
                return {
                    "severity": "medium",
                    "target_department": "it",
                    "anomaly_code": "it_no_sleep",
                    "actual_value": round(consumption, 2),
                    "expected_twin_value": round(baseline, 2),
                    "overconsumption_pct": round(eff_over, 1),
                    "potential_saving_rub_month": sav_m,
                    "potential_saving_rub_year": round(sav_m * 12.0, 2),
                    "explanation_ru": (
                        f"Расход электроэнергии за {reading.period} ({consumption:.0f} кВт·ч) превышает эталон близнецов "
                        f"({baseline:.0f} кВт·ч) на {eff_over:.1f}%, доля ночной нагрузки — {night_pct:.0f}%. "
                        f"Серверное и кассовое оборудование работает круглосуточно без ночного профиля энергосбережения."
                    ),
                    "recommended_action_ru": (
                        "ИТ-службе настроить политику ночного сна рабочих станций/терминалов и таймеры отключения дежурного кондиционирования."
                    ),
                    "est_capex_rub": capex,
                    "payback_months": payback,
                }

            if over_pct >= 55.0 or hist_spike:
                baseline = expected if (expected > 1e-6 and expected < consumption) else (hist_med if hist_med > 0 else round(consumption * 0.6, 2))
                eff_over = round(((consumption - baseline) / max(1e-6, baseline)) * 100.0, 1)
                sav_m = round(max(0.0, consumption - baseline) * price, 2)
                return {
                    "severity": "high",
                    "target_department": "maintenance",
                    "anomaly_code": "overconsumption_spike",
                    "actual_value": round(consumption, 2),
                    "expected_twin_value": round(baseline, 2),
                    "overconsumption_pct": max(eff_over, 35.0),
                    "potential_saving_rub_month": sav_m,
                    "potential_saving_rub_year": round(sav_m * 12.0, 2),
                    "explanation_ru": (
                        f"При вводе показаний за {reading.period} выявлен скачок расхода электроэнергии ({consumption:.0f} кВт·ч) "
                        f"против эталона {baseline:.0f} кВт·ч (+{max(eff_over, 35.0):.1f}%)."
                    ),
                    "recommended_action_ru": "Провести внеплановую проверку узла учёта и силовых линий ОПС.",
                    "est_capex_rub": 0.0,
                    "payback_months": 0.0,
                }

        # 2. Тепловая энергия: перетоп, график ТСО, теплопотери контура, ловушка тёплой зимы
        elif rcode == "heat":
            is_overheat = reading.indoor_temp_c is not None and float(reading.indoor_temp_c) >= 24.8
            if is_overheat:
                baseline = expected if expected > 1e-6 else round(consumption * 0.75, 2)
                eff_over = max(over_pct, 28.0)
                sav_m = round(max(excess_units, consumption * 0.25) * price, 2)
                sav_y = round(sav_m * 7.0, 2)
                capex = 15000.0
                payback = round(capex / sav_m, 1) if sav_m > 0 else 0.0
                return {
                    "severity": "high",
                    "target_department": "maintenance",
                    "anomaly_code": "overheat_open_windows",
                    "actual_value": round(consumption, 2),
                    "expected_twin_value": round(baseline, 2),
                    "overconsumption_pct": round(eff_over, 1),
                    "potential_saving_rub_month": sav_m,
                    "potential_saving_rub_year": sav_y,
                    "explanation_ru": (
                        f"С учётом погодной нормализации (ГСОП месяца, T_улицы={reading.outdoor_temp_c or 0.0:.1f} °C) "
                        f"расход тепла за {reading.period} ({consumption:.2f} Гкал) превышает медиану близнецов ({baseline:.2f} Гкал) на {eff_over:.1f}%. "
                        f"Средняя температура в клиентском зале {reading.indoor_temp_c:.1f} °C при норме 20 °C — фиксируется «перетоп с открытыми форточками» от ТСО."
                    ),
                    "recommended_action_ru": (
                        "Направить акт-претензию в ТСО/УК на регулировку элеваторного узла и рассмотреть установку погодозависимой автоматики (ПЗА) по 261-ФЗ."
                    ),
                    "est_capex_rub": capex,
                    "payback_months": payback,
                }

            # Контроль температурного графика ТСО (T_подачи / T_обратки)
            exp_tso = expected_tso_temps(office.tso_temp_schedule, reading.outdoor_temp_c, base_t)
            if exp_tso is not None:
                exp_supply, exp_return = exp_tso
                t_out_val = float(reading.outdoor_temp_c) if reading.outdoor_temp_c is not None else 0.0
                sup_t = float(reading.supply_temp_c) if reading.supply_temp_c is not None else None
                ret_t = float(reading.return_temp_c) if reading.return_temp_c is not None else None

                # Недогрев от ТСО (T_подачи ниже договорного графика)
                if (
                    sup_t is not None
                    and t_out_val <= 8.0
                    and sup_t < exp_supply - 8.0
                    and (reading.indoor_temp_c is None or float(reading.indoor_temp_c) < 20.5)
                ):
                    deficit_c = round(exp_supply - sup_t, 1)
                    recalc_frac = min(0.5, max(0.1, deficit_c / max(exp_supply, 40.0)))
                    sav_m = round(max(1200.0, consumption * recalc_frac * price), 2)
                    tso_label = office.tso_name or "ТСО"
                    return {
                        "severity": "high",
                        "target_department": "maintenance",
                        "anomaly_code": "tso_underheating",
                        "actual_value": round(consumption, 2),
                        "expected_twin_value": round(expected if expected > 1e-6 else consumption * (1.0 - recalc_frac), 2),
                        "overconsumption_pct": round(recalc_frac * 100.0, 1),
                        "potential_saving_rub_month": sav_m,
                        "potential_saving_rub_year": round(sav_m * 7.0, 2),
                        "explanation_ru": (
                            f"Нарушение температурного графика {tso_label} ({office.tso_temp_schedule}) за {reading.period}: "
                            f"фактическая температура подачи теплоносителя {sup_t:.1f} °C при норме {exp_supply:.1f} °C "
                            f"(недогрев -{deficit_c:.1f} °C при T_улицы={t_out_val:+.1f} °C)."
                        ),
                        "recommended_action_ru": (
                            "Оформить Акт замера температуры теплоносителя и направить претензию в ТСО/УК на перерасчёт платы."
                        ),
                        "est_capex_rub": 0.0,
                        "payback_months": 0.0,
                    }

                # Завышенная обратка (риск штрафа ТСО за перегрев обратного трубопровода)
                if ret_t is not None and (
                    ret_t > exp_return + 8.0
                    or (sup_t is not None and sup_t >= 45.0 and (sup_t - ret_t) < 8.0)
                ):
                    excess_ret_c = round(max(ret_t - exp_return, 8.0), 1)
                    sav_m = round(max(1500.0, consumption * 0.15 * price), 2)
                    tso_label = office.tso_name or "ТСО"
                    return {
                        "severity": "high",
                        "target_department": "maintenance",
                        "anomaly_code": "tso_return_temp_violation",
                        "actual_value": round(consumption, 2),
                        "expected_twin_value": round(expected if expected > 1e-6 else consumption * 0.85, 2),
                        "overconsumption_pct": round(max(over_pct, 15.0), 1),
                        "potential_saving_rub_month": sav_m,
                        "potential_saving_rub_year": round(sav_m * 7.0, 2),
                        "explanation_ru": (
                            f"Риск штрафа со стороны {tso_label} по графику {office.tso_temp_schedule} за {reading.period}: "
                            f"фактическая температура обратки {ret_t:.1f} °C (норма ≤ {exp_return:.1f} °C, превышение +{excess_ret_c:.1f} °C)."
                        ),
                        "recommended_action_ru": (
                            "Провести балансировку системы отопления / регулировку элеваторного узла ИТП и зафиксировать параметры Актом."
                        ),
                        "est_capex_rub": 12000.0,
                        "payback_months": round(12000.0 / sav_m, 1) if sav_m > 0 else 0.0,
                    }

            if over_pct >= 25.0:
                baseline = expected if expected > 1e-6 else round(consumption * 0.75, 2)
                eff_over = max(over_pct, 28.0)
                sav_m = round(max(excess_units, consumption * 0.25) * price, 2)
                sav_y = round(sav_m * 7.0, 2)
                capex = 165000.0
                payback = round(capex / sav_m, 1) if sav_m > 0 else 0.0
                win_ru = {
                    "wood_old": "старые деревянные рамы",
                    "pvc_single": "однокамерные ПВХ",
                    "pvc_energy": "энергосберегающие ПВХ",
                }.get(str(office.window_type or ""), str(office.window_type or "не указано"))
                return {
                    "severity": "high",
                    "target_department": "maintenance",
                    "anomaly_code": "envelope_heat_loss",
                    "actual_value": round(consumption, 2),
                    "expected_twin_value": round(baseline, 2),
                    "overconsumption_pct": round(eff_over, 1),
                    "potential_saving_rub_month": sav_m,
                    "potential_saving_rub_year": sav_y,
                    "explanation_ru": (
                        f"С учётом погодной нормализации (ГСОП месяца, наружная температура {reading.outdoor_temp_c or 0.0:.1f} °C) "
                        f"расход тепла за {reading.period} ({consumption:.2f} Гкал) превышает медиану близнецов ({baseline:.2f} Гкал) на {eff_over:.1f}%. "
                        f"Повышенные трансмиссионные потери через ограждающие конструкции (остекление: {win_ru}, холодный тамбур: {'да' if office.has_cold_extension else 'нет'})."
                    ),
                    "recommended_action_ru": (
                        "Включить ОПС в адресную программу замены деревянных рам на энергосберегающие ПВХ-окна и установить воздушно-тепловую завесу тамбура."
                    ),
                    "est_capex_rub": capex,
                    "payback_months": payback,
                }

            # Ловушка тёплой зимы: сырой расход упал <= -6%, но удельный по ГСОП вырос >= +10%
            prev_heat = [
                hr
                for hr in office.readings
                if hr.resource_type_id == rt.id and hr.period < reading.period and float(hr.consumption or 0.0) > 0
            ]
            if prev_heat and over_pct >= 10.0:
                prev_r = max(prev_heat, key=lambda x: x.period)
                prev_c = float(prev_r.consumption)
                raw_change_pct = ((consumption - prev_c) / prev_c) * 100.0
                prev_hdd = compute_hdd_month(prev_r.outdoor_temp_c, base_t)
                prev_norm = prev_c / (area * prev_hdd)
                curr_norm = consumption / (area * target_hdd)
                norm_change_pct = ((curr_norm - prev_norm) / prev_norm) * 100.0 if prev_norm > 0 else 0.0
                if raw_change_pct <= -6.0 and norm_change_pct >= 10.0:
                    sav_m = round(max(excess_units, consumption * 0.12) * price, 2)
                    capex = 9500.0
                    return {
                        "severity": "medium",
                        "target_department": "maintenance",
                        "anomaly_code": "warm_winter_trap",
                        "actual_value": round(consumption, 2),
                        "expected_twin_value": round(expected, 2),
                        "overconsumption_pct": round(over_pct, 1),
                        "potential_saving_rub_month": sav_m,
                        "potential_saving_rub_year": round(sav_m * 6.5, 2),
                        "explanation_ru": (
                            f"Ловушка «тёплой зимы» за {reading.period}: сырой расход Гкал снизился на {abs(raw_change_pct):.0f}% "
                            f"к {prev_r.period}, но после погодной нормализации по ГСОП удельный расход вырос на +{norm_change_pct:.0f}%."
                        ),
                        "recommended_action_ru": "Провести ревизию регулирующего клапана и датчика наружной температуры ИТП.",
                        "est_capex_rub": capex,
                        "payback_months": round(capex / sav_m, 1) if sav_m > 0 else 0.0,
                    }

        # 3. Холодная вода: скрытая утечка ХВС
        elif rcode == "cold_water":
            if over_pct >= 80.0 or hist_spike:
                baseline = expected if (expected > 1e-6 and expected < consumption) else (hist_med if hist_med > 0 else round(consumption * 0.5, 2))
                eff_over = round(((consumption - baseline) / max(1e-6, baseline)) * 100.0, 1)
                sav_m = round(max(0.0, consumption - baseline) * price, 2)
                capex = 6500.0
                return {
                    "severity": "high",
                    "target_department": "maintenance",
                    "anomaly_code": "water_leak",
                    "actual_value": round(consumption, 2),
                    "expected_twin_value": round(baseline, 2),
                    "overconsumption_pct": max(eff_over, 65.0),
                    "potential_saving_rub_month": sav_m,
                    "potential_saving_rub_year": round(sav_m * 12.0, 2),
                    "explanation_ru": (
                        f"Расход ХВС за {reading.period} ({consumption:.1f} м³/мес) вырос на {max(eff_over, 65.0):.0f}% относительно нормы "
                        f"сопоставимых ОПС ({baseline:.1f} м³/мес) без увеличения штата ({office.staff_count} чел.) и потока посетителей."
                    ),
                    "recommended_action_ru": (
                        "Службе эксплуатации (АХД) проверить запорную арматуру санузлов и вводной участок ХВС по ночному нулевому расходу."
                    ),
                    "est_capex_rub": capex,
                    "payback_months": round(capex / sav_m, 1) if sav_m > 0 else 1.0,
                }

        # 4. Прочие и пользовательские ресурсы (ГВС, газ, No-Code ресурсы)
        else:
            if over_pct >= 65.0 or hist_spike:
                baseline = expected if (expected > 1e-6 and expected < consumption) else (hist_med if hist_med > 0 else round(consumption * 0.6, 2))
                eff_over = round(((consumption - baseline) / max(1e-6, baseline)) * 100.0, 1)
                sav_m = round(max(0.0, consumption - baseline) * price, 2)
                return {
                    "severity": "high",
                    "target_department": "maintenance",
                    "anomaly_code": "overconsumption_spike",
                    "actual_value": round(consumption, 2),
                    "expected_twin_value": round(baseline, 2),
                    "overconsumption_pct": max(eff_over, 35.0),
                    "potential_saving_rub_month": sav_m,
                    "potential_saving_rub_year": round(sav_m * 12.0, 2),
                    "explanation_ru": (
                        f"При вводе показаний по ресурсу «{rt.name}» за {reading.period} выявлен скачок расхода "
                        f"({consumption:.2f} {rt.unit}) относительно эталона ({baseline:.2f} {rt.unit}, +{max(eff_over, 35.0):.1f}%)."
                    ),
                    "recommended_action_ru": "Провести внеплановую проверку прибора учёта и герметичности инженерных коммуникаций.",
                    "est_capex_rub": 0.0,
                    "payback_months": 0.0,
                }

    # 5. Нарушение температурного комфорта персонала (срез HR)
    if reading.indoor_temp_c is not None and float(reading.indoor_temp_c) <= 17.5 and rcode in ("heat", "electricity"):
        baseline = round(consumption * 0.86, 2) if consumption > 0 else 1.0
        sav_m = round(max(2400.0, max(0.0, consumption - baseline) * price), 2)
        capex = 38000.0
        return {
            "severity": "medium",
            "target_department": "hr",
            "anomaly_code": "staff_microclimate_risk",
            "actual_value": round(consumption, 2),
            "expected_twin_value": baseline,
            "overconsumption_pct": 14.0,
            "potential_saving_rub_month": sav_m,
            "potential_saving_rub_year": round(sav_m * 7.0, 2),
            "explanation_ru": (
                f"Нарушение температурного комфорта персонала за {reading.period} (СанПиН 1.2.3685-21): "
                f"температура в помещении опустилась до {reading.indoor_temp_c:.1f} °C."
            ),
            "recommended_action_ru": (
                "Утепление входной двери и проверка отопительных приборов для защиты здоровья персонала."
            ),
            "est_capex_rub": capex,
            "payback_months": round(capex / sav_m, 1) if sav_m > 0 else 0.0,
        }

    return None


def recalculate_anomalies_for_targets(
    db: Session,
    targets: set[tuple[int, int, str]] | list[tuple[int, int, str]],
) -> int:
    """
    Реактивно пересчитывает аномалии для затронутых троек (office_id, resource_type_id, period)
    после сохранения/обновления показаний (POST /readings и POST /readings/import).
    Не затрагивает антифрод-алерты (ANTIFRAUD_ANOMALY_CODES) и не удаляет аномалии со связанными задачами ТО.
    Возвращает количество активных (созданных/обновлённых) аномалий по переданным целям.
    """
    unique_targets = list(dict.fromkeys(targets))
    if not unique_targets:
        return 0

    db.flush()
    ml_confirmations = _build_ml_confirmation_lookup(db)

    all_offices = load_offices_with_relations(db)
    office_by_id = {o.id: o for o in all_offices}
    res_by_id = {rt.id: rt for rt in db.scalars(select(ResourceType)).all()}
    tariffs = list(db.scalars(select(Tariff)).all())
    peers_cache: dict[int, list[PostOffice]] = {}

    active_count = 0
    for office_id, resource_type_id, period in unique_targets:
        office = office_by_id.get(office_id)
        rt = res_by_id.get(resource_type_id)
        if not office or not rt:
            continue

        if office_id not in peers_cache:
            peers_cache[office_id] = find_cohort_peers(office, all_offices, k=5)
        peers = peers_cache[office_id]

        period_readings = [
            r
            for r in office.readings
            if r.resource_type_id == resource_type_id and r.period == period
        ]
        if not period_readings:
            continue

        # Если по одному ресурсу в ОПС несколько счётчиков, оцениваем последнее/наибольшее показание
        target_reading = max(period_readings, key=lambda r: (float(r.consumption or 0.0), r.id))
        detected = _evaluate_reading_anomaly(office, target_reading, rt, peers, tariffs)
        if detected is not None:
            ml_note = ml_confirmations.get((office_id, rt.code, period))
            detected["explanation_ru"] = _append_ml_confirmation(
                str(detected.get("explanation_ru") or ""),
                ml_note,
            )

        existing_non_af = list(
            db.scalars(
                select(Anomaly)
                .where(
                    Anomaly.office_id == office_id,
                    Anomaly.resource_type_id == resource_type_id,
                    Anomaly.period == period,
                    Anomaly.anomaly_code.notin_(ANTIFRAUD_ANOMALY_CODES),
                )
                .execution_options(populate_existing=True)
            ).all()
        )

        if detected is not None:
            open_existing = next(
                (a for a in existing_non_af if a.status in ("open", "in_progress")),
                None,
            )
            fp_existing_list = [a for a in existing_non_af if a.status == "false_positive"]
            if open_existing is not None:
                for pr in period_readings:
                    pr.anomaly_detected = True
                for field, val in detected.items():
                    setattr(open_existing, field, val)
                active_count += 1
            elif fp_existing_list:
                max_fp_actual = max(float(a.actual_value or 0.0) for a in fp_existing_list)
                curr_cons = float(target_reading.consumption or 0.0)
                if round(curr_cons, 2) > round(max_fp_actual, 2) + 1e-6:
                    for pr in period_readings:
                        pr.anomaly_detected = True
                    db.add(
                        Anomaly(
                            office_id=office_id,
                            resource_type_id=resource_type_id,
                            period=period,
                            status="open",
                            **detected,
                        )
                    )
                    active_count += 1
                else:
                    # Не пересоздаём open-дубль поверх false_positive без роста расхода
                    for pr in period_readings:
                        pr.anomaly_detected = False
            else:
                for pr in period_readings:
                    pr.anomaly_detected = True
                db.add(
                    Anomaly(
                        office_id=office_id,
                        resource_type_id=resource_type_id,
                        period=period,
                        status="open",
                        **detected,
                    )
                )
                active_count += 1
        else:
            for pr in period_readings:
                pr.anomaly_detected = False

            for anom in existing_non_af:
                if anom.status != "open":
                    continue
                has_linked_task = (
                    db.scalar(
                        select(MaintenanceTask.id).where(MaintenanceTask.linked_anomaly_id == anom.id)
                    )
                    is not None
                )
                if has_linked_task:
                    anom.status = "resolved"
                else:
                    db.delete(anom)

    db.flush()
    return active_count


def run_what_if_simulation(db: Session, req: WhatIfRequest) -> WhatIfResponse:
    """Сценарное моделирование «Что если» с интеграцией ml.what_if_simulator и надёжным расчётом."""
    offices = load_offices_with_relations(db)
    if req.office_ids:
        id_set = set(req.office_ids)
        selected = [o for o in offices if o.id in id_set]
    elif req.region_id is not None:
        selected = [o for o in offices if o.region_id == req.region_id]
    else:
        selected = offices

    if not selected:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Не найдено отделений для выбранного фильтра сценария.",
        )

    scale_target = req.scale_to_network_size or 30000

    # Расчёт через модуль ml/what_if_simulator.py
    try:
        from ml.what_if_simulator import simulate_measures  # type: ignore

        res_types = db.scalars(select(ResourceType)).all()
        res_code_by_id = {rt.id: rt.code for rt in res_types}
        offices_dicts: list[dict[str, Any]] = []
        annual_costs_by_office: dict[int, dict[str, float]] = {}

        for o in selected:
            # Считаем годовые затраты по ресурсам только при наличии достаточной истории (>= 6 периодов),
            # чтобы один зимний месяц не искажал годовую оценку CAPEX/ROI в ml/what_if_simulator
            periods_o = sorted({r.period for r in o.readings})[-12:]
            period_set = set(periods_o)
            res_costs: dict[str, float] = {}
            if len(periods_o) >= 6:
                for r in o.readings:
                    if r.period in period_set:
                        rc = res_code_by_id.get(r.resource_type_id)
                        if rc:
                            res_costs[rc] = res_costs.get(rc, 0.0) + float(r.cost_rub or 0.0)
                if len(periods_o) < 12:
                    scale_m = 12.0 / len(periods_o)
                    res_costs = {k: round(v * scale_m, 2) for k, v in res_costs.items()}
                else:
                    res_costs = {k: round(v, 2) for k, v in res_costs.items()}

            if res_costs:
                annual_costs_by_office[o.id] = res_costs

            office_dict: dict[str, Any] = {
                "id": o.id,
                "postal_code": o.postal_code or "",
                "region_id": o.region_id,
                "area_sqm": float(o.area_sqm) if o.area_sqm is not None else 130.0,
                "ceiling_height_m": float(o.ceiling_height_m) if o.ceiling_height_m is not None else 3.0,
                "wall_material": o.wall_material or "brick",
                "window_type": o.window_type or "pvc_single",
                "has_cold_extension": bool(o.has_cold_extension),
                "heating_source": o.heating_source or "central_tso",
                "has_weather_automation": bool(o.has_weather_automation),
                "work_hours_per_week": float(o.work_hours_per_week) if o.work_hours_per_week is not None else 60.0,
                "staff_count": int(o.staff_count) if o.staff_count is not None else 5,
                "monthly_visitors": int(o.monthly_visitors) if o.monthly_visitors is not None else 3500,
                "equipment": [
                    {
                        "category": eq.category or "other",
                        "name": eq.name or "",
                        "quantity": int(eq.quantity) if eq.quantity is not None else 1,
                        "power_kw": float(eq.power_kw) if eq.power_kw is not None else 0.0,
                        "avg_hours_per_day": float(eq.avg_hours_per_day) if eq.avg_hours_per_day is not None else 10.0,
                        "heat_emission_ratio": float(eq.heat_emission_ratio) if eq.heat_emission_ratio is not None else 0.85,
                        "condition_status": eq.condition_status or "ok",
                    }
                    for eq in o.equipment
                ],
                "total_cost_month_rub": compute_office_metrics(o, res_code_by_id)["total_cost_month_rub"],
            }
            if o.ownership_type is not None:
                office_dict["ownership_type"] = o.ownership_type
            if o.tso_name is not None:
                office_dict["tso_name"] = o.tso_name
            if o.tso_contract_number is not None:
                office_dict["tso_contract_number"] = o.tso_contract_number
            if o.tso_temp_schedule is not None:
                office_dict["tso_temp_schedule"] = o.tso_temp_schedule
            if res_costs:
                office_dict["annual_costs_by_resource"] = res_costs
            offices_dicts.append(office_dict)
        sim_out = simulate_measures(
            offices_dicts,
            annual_costs_by_office if annual_costs_by_office else None,
            list(req.measure_codes),
            scale_target,
        )
        if isinstance(sim_out, dict) and "breakdown" in sim_out:
            breakdown = [
                WhatIfBreakdownItem(
                    measure_code=str(b["measure_code"]),
                    measure_title=str(b.get("measure_title") or MEASURE_TITLES.get(b["measure_code"], b["measure_code"])),
                    capex_rub=round(float(b.get("capex_rub", 0.0)), 2),
                    annual_saving_rub=round(float(b.get("annual_saving_rub", 0.0)), 2),
                    payback_months=round(float(b.get("payback_months", 0.0)), 1),
                )
                for b in sim_out["breakdown"]
            ]
            total_capex = round(float(sim_out.get("total_capex_rub", sim_out.get("capex_rub", 0.0))), 2)
            annual_saving = round(float(sim_out.get("annual_saving_rub", 0.0)), 2)
            payback = round((total_capex / (annual_saving / 12.0)), 1) if annual_saving > 0 else 0.0
            scaled_saving = round(
                float(sim_out.get("scaled_annual_saving_rub", annual_saving * (scale_target / len(selected)))),
                2,
            )
            return WhatIfResponse(
                selected_offices_count=len(selected),
                total_capex_rub=total_capex,
                annual_saving_rub=annual_saving,
                payback_months=payback,
                scaled_network_size=scale_target,
                scaled_annual_saving_rub=scaled_saving,
                breakdown=breakdown,
            )
    except Exception:
        pass

    # Встроенный физико-экономический расчёт по реальным паспортам и затратам ОПС из БД
    res_types = db.scalars(select(ResourceType)).all()
    res_code_by_id = {rt.id: rt.code for rt in res_types}

    elec_month_total = 0.0
    heat_month_total = 0.0
    for o in selected:
        lp = _latest_period_for_office(o)
        for r in o.readings:
            if r.period == lp:
                rc = res_code_by_id.get(r.resource_type_id)
                if rc == "electricity":
                    elec_month_total += float(r.cost_rub)
                elif rc == "heat":
                    heat_month_total += float(r.cost_rub)

    # Оценка годовых базовых затрат выбранных ОПС
    annual_elec_rub = max(elec_month_total * 12.0, len(selected) * 140000.0)
    annual_heat_rub = max(heat_month_total * 7.0, len(selected) * 185000.0)
    avg_area = sum(o.area_sqm for o in selected) / len(selected)

    breakdown_items: list[WhatIfBreakdownItem] = []
    for code in req.measure_codes:
        if code == "led_upgrade":
            # Доля освещения ~32% электропотребления, экономия LED ~50%
            capex = round(sum(o.area_sqm * 420.0 for o in selected), 2)
            saving = round(annual_elec_rub * 0.32 * 0.50, 2)
        elif code == "weather_automation":
            eligible = [o for o in selected if not o.has_weather_automation]
            cnt = len(eligible) or len(selected)
            capex = round(cnt * 135000.0, 2)
            saving = round(annual_heat_rub * (cnt / len(selected)) * 0.19, 2)
        elif code == "window_replacement":
            old_win = [o for o in selected if o.window_type == "wood_old"]
            cnt = len(old_win) or max(1, len(selected) // 2)
            capex = round(cnt * avg_area * 1350.0, 2)
            saving = round(annual_heat_rub * (cnt / len(selected)) * 0.16, 2)
        elif code == "thermal_curtain":
            cold_ext = [o for o in selected if o.has_cold_extension]
            cnt = len(cold_ext) or len(selected)
            capex = round(cnt * 38000.0, 2)
            saving = round(annual_heat_rub * (cnt / len(selected)) * 0.09, 2)
        else:  # night_power_policy
            capex = round(len(selected) * 4500.0, 2)  # реле времени + организационный регламент
            saving = round(annual_elec_rub * 0.14, 2)

        payback_m = round(capex / (saving / 12.0), 1) if saving > 0 else 0.0
        breakdown_items.append(
            WhatIfBreakdownItem(
                measure_code=code,
                measure_title=MEASURE_TITLES.get(code, code),
                capex_rub=capex,
                annual_saving_rub=saving,
                payback_months=payback_m,
            )
        )

    total_capex = round(sum(b.capex_rub for b in breakdown_items), 2)
    total_annual_saving = round(sum(b.annual_saving_rub for b in breakdown_items), 2)
    total_payback = (
        round(total_capex / (total_annual_saving / 12.0), 1)
        if total_annual_saving > 0
        else 0.0
    )
    # Консервативный коэффициент применимости 0.65 при экстраполяции на все 30 000 ОПС страны
    scale_factor = (scale_target / len(selected)) * 0.65 if len(selected) < scale_target else 1.0
    scaled_saving = round(total_annual_saving * scale_factor, 2)

    return WhatIfResponse(
        selected_offices_count=len(selected),
        total_capex_rub=total_capex,
        annual_saving_rub=total_annual_saving,
        payback_months=total_payback,
        scaled_network_size=scale_target,
        scaled_annual_saving_rub=scaled_saving,
        breakdown=breakdown_items,
    )


_ACT_MONTHS_RU = {
    "01": "январь",
    "02": "февраль",
    "03": "март",
    "04": "апрель",
    "05": "май",
    "06": "июнь",
    "07": "июль",
    "08": "август",
    "09": "сентябрь",
    "10": "октябрь",
    "11": "ноябрь",
    "12": "декабрь",
}

_ACT_CODE_REPLACEMENTS = (
    ("wood_old", "старые деревянные рамы"),
    ("pvc_single", "однокамерные ПВХ"),
    ("pvc_energy", "энергосберегающие ПВХ"),
    ("central_tso", "центральное теплоснабжение (ТСО)"),
    ("own_gas_boiler", "собственная газовая котельная"),
    ("electric_heating", "электроотопление"),
    ("rented_mkd", "встроенное помещение в МКД"),
    ("own_building", "собственное здание"),
    ("T_улицы=", "наружная температура "),
    ("T_зала=", "температура в зале "),
    ("T_подачи=", "подача "),
    ("T_обратки=", "обратка "),
)


def _clean_synthetic_tag(value: str | None) -> str:
    cleaned = re.sub(
        r"\s*\((?:учебный адрес|синтетические данные|тестовые данные|синтетика|тест)\)",
        "",
        str(value or ""),
        flags=re.IGNORECASE,
    ).strip()
    return cleaned


def _humanize_act_text(value: str | None) -> str:
    txt = _clean_synthetic_tag(value)
    for raw_token, ru_token in _ACT_CODE_REPLACEMENTS:
        txt = txt.replace(raw_token, ru_token)
    return txt


def _format_act_rub(value: float | int | None) -> str:
    if value is None:
        return "—"
    num = float(value)
    if abs(num - round(num)) < 0.01:
        return f"{int(round(num)):,}".replace(",", " ")
    return f"{num:,.2f}".replace(",", " ").replace(".", ",")


def _format_act_period(period: str | None) -> str:
    raw = str(period or "").strip()
    if len(raw) == 7 and raw[4] == "-":
        m_name = _ACT_MONTHS_RU.get(raw[5:7])
        if m_name:
            return f"{m_name} {raw[:4]} г."
    return raw or "—"


def _format_act_date(iso_date: str) -> str:
    if len(iso_date) == 10 and iso_date[4] == "-" and iso_date[7] == "-":
        return f"{iso_date[8:10]}.{iso_date[5:7]}.{iso_date[:4]} г."
    return iso_date


_ACT_MONTHS_GENITIVE_RU = {
    "01": "января",
    "02": "февраля",
    "03": "марта",
    "04": "апреля",
    "05": "мая",
    "06": "июня",
    "07": "июля",
    "08": "августа",
    "09": "сентября",
    "10": "октября",
    "11": "ноября",
    "12": "декабря",
}


def _format_act_date_gost(iso_date: str) -> str:
    if len(iso_date) == 10 and iso_date[4] == "-" and iso_date[7] == "-":
        m_gen = _ACT_MONTHS_GENITIVE_RU.get(iso_date[5:7])
        if m_gen:
            return f"«{iso_date[8:10]}» {m_gen} {iso_date[:4]} г."
    return iso_date


def _extract_city_from_address(address: str) -> str:
    cleaned = _clean_synthetic_tag(address)
    if not cleaned:
        return "г. Москва"
    parts = [p.strip() for p in cleaned.split(",") if p.strip()]
    for part in parts:
        if part.startswith(("г.", "г ", "п.", "пгт", "с.")):
            return part
    return parts[0]


def _build_anomaly_act_context(db: Session, anomaly: Anomaly) -> dict[str, Any]:
    office = anomaly.office
    region = office.region if office else None
    rt = anomaly.resource_type
    res_code = rt.code if rt else "unknown"
    reading = db.scalar(
        select(MeterReading)
        .where(
            MeterReading.office_id == anomaly.office_id,
            MeterReading.resource_type_id == anomaly.resource_type_id,
            MeterReading.period == anomaly.period,
        )
        .order_by(MeterReading.id.desc())
    )
    meter = db.scalar(
        select(Meter)
        .where(
            Meter.office_id == anomaly.office_id,
            Meter.resource_type_id == anomaly.resource_type_id,
        )
        .order_by(Meter.id.asc())
    )

    ownership_label = (
        "Арендованное / встроенное помещение в жилом МКД"
        if (office and office.ownership_type == "rented_mkd")
        else (
            "Собственное здание АО «Почта России»"
            if (office and office.ownership_type == "own_building")
            else "Основной фонд ОПС"
        )
    )
    cf = (office.custom_fields or {}) if office else {}
    uk_name = str(cf.get("uk_company_name") or "").strip()
    tso_name = (office.tso_name if office else None) or uk_name or "Теплоснабжающая организация / УК"
    tso_contract = (office.tso_contract_number if office else None) or cf.get("tso_contract_number") or "Б/Н"
    tso_schedule = (office.tso_temp_schedule if office else None) or "95/70"

    base_t = region.base_indoor_temp_c if region else 20.0
    out_t = reading.outdoor_temp_c if reading else None
    in_t = reading.indoor_temp_c if reading else None
    sup_t = reading.supply_temp_c if reading else None
    ret_t = reading.return_temp_c if reading else None
    night_pct = reading.night_share_pct if reading else None
    hdd_val = round(compute_hdd_month(out_t, base_t), 1) if out_t is not None else None
    exp_tso = expected_tso_temps(tso_schedule, out_t, base_t) if res_code == "heat" else None

    dept_labels = {
        "maintenance": "Служба эксплуатации (АХД)",
        "security": "Служба экономической и информационной безопасности (СБ)",
        "it": "Департамент ИТ-инфраструктуры",
        "hr": "Служба охраны труда и работы с персоналом",
    }
    dept_label = dept_labels.get(str(anomaly.target_department or ""), "Профильная служба УФПС")

    is_heat = res_code == "heat"
    is_water = res_code in ("cold_water", "hot_water")
    is_mkd = bool(office is not None and office.ownership_type == "rented_mkd")

    if is_heat:
        is_heat_claim = (
            anomaly.anomaly_code in ("overheat_open_windows", "tso_underheating", "tso_return_temp_violation", "warm_winter_trap")
            or is_mkd
        )
        act_kind = "heat_claim" if is_heat_claim else "heat_audit"
        act_title = (
            "АКТ-ПРЕТЕНЗИЯ В ТСО / УК НА ПЕРЕРАСЧЁТ ПЛАТЫ ЗА ТЕПЛОСНАБЖЕНИЕ И РЕГУЛИРОВКУ ИТП"
            if is_heat_claim
            else "АКТ КОМИССИОННОГО ОБСЛЕДОВАНИЯ ТЕПЛОВОГО КОНТУРА И УЗЛА УЧЁТА ОПС"
        )
    elif is_water:
        act_kind = "water_claim" if is_mkd else "water_audit"
        act_title = (
            "АКТ ОБСЛЕДОВАНИЯ УЗЛА ВОДОСНАБЖЕНИЯ И ПРЕТЕНЗИЯ В УК / РСО"
            if is_mkd
            else "АКТ КОМИССИОННОГО ОБСЛЕДОВАНИЯ СИСТЕМЫ ВОДОСНАБЖЕНИЯ ОПС"
        )
    elif anomaly.target_department == "security":
        act_kind = "security_audit"
        act_title = "АКТ КОМИССИОННОЙ ПРОВЕРКИ ЭЛЕКТРОПОТРЕБЛЕНИЯ И ВНУТРЕННЕГО КОНТРОЛЯ (СБ / АХД)"
    else:
        act_kind = "internal_audit"
        act_title = "АКТ КОМИССИОННОГО ОБСЛЕДОВАНИЯ ЭНЕРГОПОТРЕБЛЕНИЯ ОПС"

    raw_expl = str(anomaly.explanation_ru or "")
    ml_match = _ML_CONFIRMATION_RE.search(raw_expl)
    ml_verification_note = ml_match.group(0).strip() if ml_match else None
    clean_expl = _ML_CONFIRMATION_RE.sub("", raw_expl).strip()

    today_iso = date.today().isoformat()
    return {
        "act_kind": act_kind,
        "is_heat": is_heat,
        "is_water": is_water,
        "is_mkd": is_mkd,
        "act_number": f"ЭП-{anomaly.id}/{anomaly.period}",
        "act_date": today_iso,
        "act_date_ru": _format_act_date(today_iso),
        "act_date_gost": _format_act_date_gost(today_iso),
        "act_title": act_title,
        "postal_code": office.postal_code if office else "",
        "office_name": office.name if office else "",
        "address": office.address if office else "",
        "city_label": _extract_city_from_address(office.address if office else ""),
        "area_sqm": office.area_sqm if office else 0.0,
        "meter_serial": meter.serial_number if meter else "по паспорту узла учёта",
        "meter_verif_date": _format_act_date(str(meter.next_verification_date)[:10]) if (meter and meter.next_verification_date) else "в пределах МПИ",
        "macroregion": (region.macroregion if region and region.macroregion else "Макрорегион"),
        "ufps_name": (region.ufps_name if region and region.ufps_name else (region.name if region else "")),
        "ownership_label": ownership_label,
        "responsible_name": (office.responsible_name if office else None) or "Руководитель АХО / ОПС",
        "dept_label": dept_label,
        "tso_name": tso_name,
        "uk_or_water_org": uk_name or "Управляющая компания / Водоканал",
        "tso_contract": tso_contract,
        "tso_schedule": tso_schedule,
        "resource_code": res_code,
        "resource_name": rt.name if rt else "Коммунальный ресурс",
        "unit": rt.unit if rt else "",
        "period": anomaly.period,
        "period_ru": _format_act_period(anomaly.period),
        "anomaly_code": anomaly.anomaly_code,
        "severity": anomaly.severity,
        "actual_value": anomaly.actual_value,
        "expected_twin_value": anomaly.expected_twin_value,
        "overconsumption_pct": anomaly.overconsumption_pct,
        "potential_saving_rub_month": anomaly.potential_saving_rub_month,
        "potential_saving_rub_year": anomaly.potential_saving_rub_year,
        "outdoor_temp_c": out_t,
        "indoor_temp_c": in_t,
        "supply_temp_c": sup_t,
        "return_temp_c": ret_t,
        "night_share_pct": night_pct,
        "exp_supply_temp_c": exp_tso[0] if exp_tso else None,
        "exp_return_temp_c": exp_tso[1] if exp_tso else None,
        "hdd_month": hdd_val,
        "explanation_ru": clean_expl,
        "ml_verification_note": ml_verification_note,
        "recommended_action_ru": anomaly.recommended_action_ru,
    }


def build_anomaly_act_html(db: Session, anomaly: Anomaly) -> str:
    """Формирует строгий чёрно-белый деловой бланк A4 по ГОСТ Р 7.0.97-2016 (html.escape)."""
    ctx = _build_anomaly_act_context(db, anomaly)
    anomaly_labels_ru = {
        "illegal_tap_mining": "несанкционированное подключение сторонней нагрузки",
        "overheat_open_windows": "перетоп помещения сверх температурного графика",
        "envelope_heat_loss": "повышенные теплопотери через ограждающие конструкции",
        "water_leak": "скрытая утечка в системе водоснабжения",
        "it_no_sleep": "круглосуточная работа ИТ-оборудования вне рабочей смены",
        "staff_microclimate_risk": "отклонение температурного режима рабочих мест от СанПиН",
        "warm_winter_trap": "превышение удельного расхода тепла в период оттепели",
        "tso_underheating": "недогрев теплоносителя на вводе со стороны ТСО",
        "tso_return_temp_violation": "завышение температуры обратной сетевой воды",
        "overconsumption_spike": "сверхнормативный скачок потребления ресурса",
        "overconsumption": "превышение когортного норматива потребления",
    }

    clean_addr = _clean_synthetic_tag(ctx["address"]) or str(ctx["address"] or "—")
    clean_resp = _clean_synthetic_tag(ctx["responsible_name"]) or "Руководитель АХО / ОПС"
    clean_tso = _clean_synthetic_tag(ctx["tso_name"]) or str(ctx["tso_name"] or "—")
    clean_uk = _clean_synthetic_tag(ctx["uk_or_water_org"]) or "Управляющая компания / РСО"
    clean_expl = _humanize_act_text(ctx["explanation_ru"]) or "—"
    clean_rec = _humanize_act_text(ctx["recommended_action_ru"]) or "—"

    e = lambda v: html.escape(str(v)) if v is not None else "—"
    digits = 2 if ctx["resource_code"] == "heat" else 1
    actual_fmt = f"{float(ctx['actual_value'] or 0.0):.{digits}f}"
    expected_fmt = f"{float(ctx['expected_twin_value'] or 0.0):.{digits}f}"
    over_fmt = f"{float(ctx['overconsumption_pct'] or 0.0):.1f}"
    area_fmt = f"{float(ctx['area_sqm'] or 0.0):.1f}".replace(".", ",")
    rub_m_fmt = _format_act_rub(ctx["potential_saving_rub_month"])
    rub_y_fmt = _format_act_rub(ctx["potential_saving_rub_year"])
    anom_label = anomaly_labels_ru.get(str(ctx["anomaly_code"]), str(ctx["anomaly_code"]))

    if ctx["is_heat"]:
        act_subtitle = (
            "комиссионного обследования системы теплоснабжения и фиксации параметров качества для перерасчёта платы"
            if ctx["act_kind"] == "heat_claim"
            else "комиссионного обследования теплопотребляющей установки и ограждающих конструкций объекта"
        )
        basis_text = (
            f"данные коммерческого учёта тепловой энергии за {e(ctx['period_ru'])}, "
            f"договор теплоснабжения № {e(ctx['tso_contract'])} с {e(clean_tso)} "
            f"(температурный график {e(ctx['tso_schedule'])} °C), требования Федерального закона № 261-ФЗ "
            f"и Правил коммерческого учёта тепловой энергии, теплоносителя (утв. ПП РФ № 1034)."
        )
        third_member_line = f"Представитель теплоснабжающей организации / УК ({e(clean_tso)}): ____________________________________"
        third_sign_role = f"Представитель ТСО / УК ({e(clean_tso)})"
        refusal_note = (
            "Примечание: в случае неявки надлежаще уведомлённого представителя ТСО / УК либо отказа от подписания "
            "настоящего акта в строке подписи делается соответствующая отметка в порядке п. 108–110 ПП РФ № 354."
        )
    elif ctx["is_water"] and ctx["is_mkd"]:
        act_subtitle = "комиссионного обследования узла холодного водоснабжения и фиксации сверхнормативного расхода"
        basis_text = (
            f"данные приборного учёта водоснабжения за {e(ctx['period_ru'])}, обращение службы эксплуатации УФПС "
            f"в {e(clean_uk)}, требования Федерального закона № 261-ФЗ и ПП РФ № 354."
        )
        third_member_line = f"Представитель управляющей организации / РСО ({e(clean_uk)}): ____________________________________"
        third_sign_role = f"Представитель УК / РСО ({e(clean_uk)})"
        refusal_note = (
            "Примечание: при отказе представителя управляющей организации / РСО от подписания акта "
            "делается отметка об отказе с удостоверением подписями членов комиссии."
        )
    else:
        act_subtitle = "комиссионной проверки потребления энергетических ресурсов и соблюдения эксплуатационного режима ОПС"
        basis_text = (
            f"данные контрольного мониторинга энергопотребления за {e(ctx['period_ru'])}, "
            f"предписание подразделения «{e(ctx['dept_label'])}» и требования Федерального закона № 261-ФЗ "
            f"«Об энергосбережении и о повышении энергетической эффективности»."
        )
        third_member_line = f"Представитель подразделения ({e(ctx['dept_label'])}): ____________________________________"
        third_sign_role = f"Представитель подразделения ({e(ctx['dept_label'])})"
        refusal_note = ""

    table_rows: list[str] = [
        f"<tr><td>1</td><td>Вид энергетического ресурса и прибор учёта</td>"
        f"<td>{e(ctx['resource_name'])}, ПУ № {e(ctx['meter_serial'])} (поверка до {e(ctx['meter_verif_date'])})</td></tr>",
        f"<tr><td>2</td><td>Характер зафиксированного отклонения</td><td>{e(anom_label)}</td></tr>",
        f"<tr><td>3</td><td>Фактический расход за {e(ctx['period_ru'])}</td><td>{e(actual_fmt)} {e(ctx['unit'])}</td></tr>",
        (
            f"<tr><td>4</td><td>Ожидаемый расход после выполнения мероприятий</td>"
            f"<td>{e(expected_fmt)} {e(ctx['unit'])}</td></tr>"
            if ctx["anomaly_code"] == "staff_microclimate_risk"
            else f"<tr><td>4</td><td>Расчётный норматив по сопоставимой группе ОПС</td>"
            f"<td>{e(expected_fmt)} {e(ctx['unit'])} (превышение факта над нормой: +{e(over_fmt)}%)</td></tr>"
        ),
    ]
    next_idx = 5

    if ctx["is_heat"]:
        out_str = f"{float(ctx['outdoor_temp_c']):.1f} °C" if ctx["outdoor_temp_c"] is not None else "—"
        in_str = f"{float(ctx['indoor_temp_c']):.1f} °C" if ctx["indoor_temp_c"] is not None else "—"
        hdd_str = f"{float(ctx['hdd_month']):.1f} °C·сут" if ctx["hdd_month"] is not None else "—"
        table_rows.append(
            f"<tr><td>{next_idx}</td><td>Температура наружного воздуха / воздуха в помещении ОПС</td>"
            f"<td>{e(out_str)} / {e(in_str)} (норма СанПиН 20,0 °C; ГСОП периода {e(hdd_str)})</td></tr>"
        )
        next_idx += 1
        if ctx["supply_temp_c"] is not None or ctx["return_temp_c"] is not None:
            sup_str = f"{float(ctx['supply_temp_c']):.1f} °C" if ctx["supply_temp_c"] is not None else "—"
            ret_str = f"{float(ctx['return_temp_c']):.1f} °C" if ctx["return_temp_c"] is not None else "—"
            esup_str = f"{float(ctx['exp_supply_temp_c']):.1f} °C" if ctx["exp_supply_temp_c"] is not None else "—"
            eret_str = f"{float(ctx['exp_return_temp_c']):.1f} °C" if ctx["exp_return_temp_c"] is not None else "—"
            table_rows.append(
                f"<tr><td>{next_idx}</td><td>Температура сетевой воды на вводе (T1 подача / T2 обратка)</td>"
                f"<td>Факт: T1 = {e(sup_str)}, T2 = {e(ret_str)}; по графику {e(ctx['tso_schedule'])} °C: "
                f"T1 = {e(esup_str)}, T2 = {e(eret_str)}</td></tr>"
            )
            next_idx += 1
        elif ctx["exp_supply_temp_c"] is not None and ctx["exp_return_temp_c"] is not None:
            table_rows.append(
                f"<tr><td>{next_idx}</td><td>Норматив сетевой воды по графику договора ({e(ctx['tso_schedule'])} °C)</td>"
                f"<td>T1 = {float(ctx['exp_supply_temp_c']):.1f} °C, T2 = {float(ctx['exp_return_temp_c']):.1f} °C "
                f"(фактические значения T1/T2 вносятся при инструментальном замере ИТП)</td></tr>"
            )
            next_idx += 1
    else:
        if ctx["night_share_pct"] is not None:
            table_rows.append(
                f"<tr><td>{next_idx}</td><td>Доля потребления в нерабочее (ночное) время</td>"
                f"<td>{float(ctx['night_share_pct']):.1f}% от месячного расхода</td></tr>"
            )
            next_idx += 1
        if ctx["indoor_temp_c"] is not None or ctx["outdoor_temp_c"] is not None:
            out_str = f"{float(ctx['outdoor_temp_c']):.1f} °C" if ctx["outdoor_temp_c"] is not None else "—"
            in_str = f"{float(ctx['indoor_temp_c']):.1f} °C" if ctx["indoor_temp_c"] is not None else "—"
            table_rows.append(
                f"<tr><td>{next_idx}</td><td>Температура наружного воздуха / помещения ОПС</td>"
                f"<td>{e(out_str)} / {e(in_str)}</td></tr>"
            )
            next_idx += 1

    money_label = (
        "Расчётная стоимость сверхнормативного объёма (база перерасчёта)"
        if ctx["act_kind"] in ("heat_claim", "water_claim")
        else "Расчётная величина финансовых потерь от перерасхода"
    )
    table_rows.append(
        f"<tr><td>{next_idx}</td><td>{e(money_label)}</td>"
        f"<td><b>{e(rub_m_fmt)} руб./мес.</b> ({e(rub_y_fmt)} руб. в годовом исчислении)</td></tr>"
    )
    rows_html = "\n        ".join(table_rows)
    note_html = f'<p class="footnote">{e(refusal_note)}</p>' if refusal_note else ""

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="utf-8" />
  <title>Акт № {e(ctx['act_number'])} — ОПС {e(ctx['postal_code'])}</title>
  <style>
    * {{ box-sizing: border-box; }}
    html, body {{ margin: 0; padding: 0; background: #E5E7EB; color: #000000; font-family: 'Times New Roman', Times, Georgia, serif; font-size: 12pt; line-height: 1.3; }}
    .toolbar {{ max-width: 210mm; margin: 14px auto 10px; display: flex; justify-content: space-between; align-items: center; gap: 12px; background: #FFFFFF; border: 1px solid #9CA3AF; padding: 8px 14px; font-family: Arial, sans-serif; font-size: 13px; color: #111827; }}
    .print-btn {{ background: #111827; color: #FFFFFF; border: 1px solid #111827; padding: 6px 14px; font-size: 13px; cursor: pointer; }}
    .print-btn:hover {{ background: #374151; }}
    .sheet {{ width: 210mm; min-height: 297mm; margin: 0 auto 24px; background: #FFFFFF; color: #000000; padding: 20mm 15mm 20mm 25mm; box-shadow: 0 2px 12px rgba(0, 0, 0, 0.18); }}
    .gost-top {{ width: 100%; border-collapse: collapse; margin-bottom: 16pt; }}
    .gost-top td {{ border: none; padding: 0; vertical-align: top; font-size: 11pt; line-height: 1.25; }}
    .org-stamp {{ width: 52%; padding-right: 12pt; }}
    .org-title {{ font-weight: bold; text-transform: uppercase; }}
    .approve-block {{ width: 48%; padding-left: 18pt; }}
    .approve-word {{ font-weight: bold; text-transform: uppercase; letter-spacing: 0.04em; margin-bottom: 3pt; }}
    .doc-title {{ text-align: center; font-size: 13pt; font-weight: bold; text-transform: uppercase; margin: 12pt 0 2pt; }}
    .doc-subtitle {{ text-align: center; font-size: 11.5pt; font-weight: bold; margin: 0 0 12pt; }}
    .place-date {{ display: flex; justify-content: space-between; font-size: 11.5pt; margin-bottom: 12pt; }}
    p {{ margin: 0 0 6pt; text-align: justify; }}
    p.indent {{ text-indent: 12.5mm; }}
    .section-heading {{ font-weight: bold; margin: 10pt 0 5pt; text-align: left; }}
    .commission-list {{ margin: 4pt 0 8pt; }}
    .commission-list div {{ margin-bottom: 4pt; text-align: left; }}
    table.data-table {{ width: 100%; border-collapse: collapse; margin: 6pt 0 10pt; font-size: 11pt; line-height: 1.25; }}
    table.data-table th, table.data-table td {{ border: 1px solid #000000; padding: 4pt 6pt; text-align: left; vertical-align: top; background: #FFFFFF; color: #000000; }}
    table.data-table th {{ font-weight: bold; text-align: center; }}
    table.data-table td:first-child {{ width: 7%; text-align: center; }}
    table.data-table td:nth-child(2) {{ width: 43%; }}
    .opinion-line {{ border-bottom: 1px solid #000000; height: 16pt; margin: 2pt 0 10pt; }}
    .signatures {{ margin-top: 14pt; page-break-inside: avoid; font-size: 11pt; }}
    .sign-row {{ display: flex; justify-content: space-between; align-items: flex-end; gap: 12pt; margin-top: 14pt; }}
    .sign-post {{ width: 44%; }}
    .sign-field {{ width: 26%; text-align: center; border-bottom: 1px solid #000000; padding-bottom: 1pt; }}
    .sign-name {{ width: 26%; text-align: center; border-bottom: 1px solid #000000; padding-bottom: 1pt; }}
    .sign-hints {{ display: flex; justify-content: space-between; gap: 12pt; font-size: 9pt; margin-top: 1pt; }}
    .sign-hints span:nth-child(1) {{ width: 44%; }}
    .sign-hints span:nth-child(2) {{ width: 26%; text-align: center; }}
    .sign-hints span:nth-child(3) {{ width: 26%; text-align: center; }}
    .footnote {{ margin-top: 12pt; font-size: 9.5pt; line-height: 1.2; text-align: justify; }}
    @page {{ size: A4 portrait; margin: 20mm 15mm 20mm 25mm; }}
    @media print {{
      html, body {{ background: #FFFFFF; }}
      .no-print {{ display: none !important; }}
      .sheet {{ width: auto; min-height: 0; margin: 0; padding: 0; box-shadow: none; }}
    }}
  </style>
</head>
<body>
  <div class="toolbar no-print">
    <span>Печатная форма документа (ГОСТ Р 7.0.97-2016)</span>
    <button type="button" class="print-btn" onclick="window.print()">Печать / Сохранить в PDF</button>
  </div>

  <main class="sheet">
    <table class="gost-top">
      <tr>
        <td class="org-stamp">
          <div class="org-title">Акционерное общество «Почта России»</div>
          <div>(АО «Почта России»)</div>
          <div>{e(ctx['macroregion'])}</div>
          <div>{e(ctx['ufps_name'])}</div>
          <div>Отделение почтовой связи № {e(ctx['postal_code'])}</div>
        </td>
        <td class="approve-block">
          <div class="approve-word">УТВЕРЖДАЮ</div>
          <div>Руководитель службы эксплуатации (АХД)</div>
          <div>{e(ctx['ufps_name'])}</div>
          <div style="margin-top: 14pt;">_______________ / ___________________ /</div>
          <div style="margin-top: 4pt;">{e(ctx['act_date_gost'])} &nbsp;&nbsp;М.П.</div>
        </td>
      </tr>
    </table>

    <div class="doc-title">АКТ № {e(ctx['act_number'])}</div>
    <div class="doc-subtitle">{e(act_subtitle)}</div>

    <div class="place-date">
      <span>{e(ctx['city_label'])}</span>
      <span>{e(ctx['act_date_gost'])}</span>
    </div>

    <p class="indent"><b>Основание:</b> {basis_text}</p>

    <div class="commission-list">
      <div><b>Комиссия в составе:</b></div>
      <div>Председатель комиссии — представитель АХО / АХД: {e(clean_resp)}</div>
      <div>Член комиссии — представитель ОПС № {e(ctx['postal_code'])}: ____________________________________</div>
      <div>Член комиссии — {third_member_line}</div>
    </div>

    <p class="indent">
      составила настоящий акт по результатам обследования и сверки приборного учёта объекта недвижимости:
      <b>{e(ctx['office_name'])}</b>, расположенного по адресу: {e(clean_addr)}
      (общая отапливаемая площадь — {e(area_fmt)} кв. м; правовой режим помещения — {e(ctx['ownership_label'])}).
    </p>

    <div class="section-heading">1. Показатели потребления и параметры режима за {e(ctx['period_ru'])}</div>
    <table class="data-table">
      <thead>
        <tr>
          <th>№ п/п</th>
          <th>Наименование контролируемого показателя</th>
          <th>Фактическое и нормативное значение</th>
        </tr>
      </thead>
      <tbody>
        {rows_html}
      </tbody>
    </table>

    <div class="section-heading">2. Установленные комиссией обстоятельства</div>
    <p class="indent">{e(clean_expl)}</p>

    <div class="section-heading">3. Заключение комиссии и подлежащие выполнению мероприятия</div>
    <p class="indent">{e(clean_rec)}</p>

    <div class="section-heading">4. Особые мнения членов комиссии (при наличии)</div>
    <div class="opinion-line"></div>

    <p class="indent">
      Настоящий акт составлен в 2 (двух) экземплярах, имеющих равную юридическую силу, по одному экземпляру для каждой из заинтересованных сторон.
    </p>

    <div class="signatures">
      <div style="font-weight: bold;">Подписи членов комиссии:</div>

      <div class="sign-row">
        <div class="sign-post">Председатель комиссии (АХО / АХД УФПС)</div>
        <div class="sign-field">&nbsp;</div>
        <div class="sign-name">{e(clean_resp)}</div>
      </div>
      <div class="sign-hints"><span></span><span>(подпись)</span><span>(И.О. Фамилия)</span></div>

      <div class="sign-row">
        <div class="sign-post">Начальник / представитель ОПС № {e(ctx['postal_code'])}</div>
        <div class="sign-field">&nbsp;</div>
        <div class="sign-name">&nbsp;</div>
      </div>
      <div class="sign-hints"><span></span><span>(подпись)</span><span>(И.О. Фамилия)</span></div>

      <div class="sign-row">
        <div class="sign-post">{third_sign_role}</div>
        <div class="sign-field">&nbsp;</div>
        <div class="sign-name">&nbsp;</div>
      </div>
      <div class="sign-hints"><span></span><span>(подпись, М.П.)</span><span>(И.О. Фамилия)</span></div>
    </div>

    {note_html}
  </main>
</body>
</html>"""


def build_anomaly_act_xlsx(db: Session, anomaly: Anomaly) -> bytes:
    """Формирует защищённый от Formula Injection печатный XLSX Акт осмотра / претензию в ТСО/УК."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    ctx = _build_anomaly_act_context(db, anomaly)
    wb = Workbook()
    ws = wb.active
    ws.title = "Акт_ОПС"

    header_fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
    bold_font = Font(bold=True)

    rows: list[tuple[str, Any]] = [
        ("Документ", ctx["act_title"]),
        ("Номер и дата акта", f"{ctx['act_number']} от {ctx['act_date_ru']}"),
        ("ОПС (индекс, наименование)", f"{ctx['postal_code']} — {ctx['office_name']}"),
        ("Макрорегион / УФПС", f"{ctx['macroregion']} / {ctx['ufps_name']}"),
        ("Адрес", _clean_synthetic_tag(ctx["address"]) or ctx["address"]),
        ("Площадь, м²", ctx["area_sqm"]),
        ("Форма размещения", ctx["ownership_label"]),
        ("Ответственное лицо АХО / ОПС", _clean_synthetic_tag(ctx["responsible_name"]) or ctx["responsible_name"]),
    ]
    if ctx["is_heat"]:
        rows.extend(
            [
                ("ТСО / УК", _clean_synthetic_tag(ctx["tso_name"]) or ctx["tso_name"]),
                ("Договор ТСО / график", f"{ctx['tso_contract']} / {ctx['tso_schedule']} °C"),
            ]
        )
    elif ctx["is_water"] and ctx["is_mkd"]:
        rows.append(("Обслуживающая организация (УК / РСО)", _clean_synthetic_tag(ctx["uk_or_water_org"])))
    else:
        rows.append(("Профильное подразделение контроля", ctx["dept_label"]))

    rows.extend(
        [
            ("Отчётный период", ctx["period_ru"]),
            ("Ресурс", ctx["resource_name"]),
            (f"Фактический расход ({ctx['unit']})", ctx["actual_value"]),
            (f"Норма когорты ({ctx['unit']})", ctx["expected_twin_value"]),
            ("Отклонение к эталону, %", ctx["overconsumption_pct"]),
        ]
    )
    if ctx["is_heat"]:
        rows.extend(
            [
                ("ГСОП месяца, °C·сут", ctx["hdd_month"]),
                ("Температура наружного воздуха, °C", ctx["outdoor_temp_c"]),
                ("Температура в помещении ОПС, °C", ctx["indoor_temp_c"]),
                ("Подача фактическая, °C", ctx["supply_temp_c"]),
                ("Обратка фактическая, °C", ctx["return_temp_c"]),
                ("Подача по графику ТСО, °C", ctx["exp_supply_temp_c"]),
                ("Обратка по графику ТСО, °C", ctx["exp_return_temp_c"]),
            ]
        )
    elif ctx["night_share_pct"] is not None:
        rows.append(("Доля ночного потребления, %", ctx["night_share_pct"]))

    rows.extend(
        [
            ("Финансовая оценка перерасхода (₽/мес)", ctx["potential_saving_rub_month"]),
            ("Финансовая оценка перерасхода (₽/год)", ctx["potential_saving_rub_year"]),
            ("Установленные обстоятельства", _humanize_act_text(ctx["explanation_ru"])),
            ("Требуемые мероприятия", _humanize_act_text(ctx["recommended_action_ru"])),
        ]
    )
    if ctx["ml_verification_note"]:
        rows.append(("Верификация АИС", ctx["ml_verification_note"]))

    ws.append(["Параметр", "Значение"])
    for cell in ws[1]:
        cell.font = bold_font
        cell.fill = header_fill
    for label, val in rows:
        ws.append([escape_formula_cell(label), escape_formula_cell(val)])

    ws.column_dimensions["A"].width = 40
    ws.column_dimensions["B"].width = 78
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


_ML_IFOREST_BUNDLE_INITIALIZED = False
_ML_IFOREST_BUNDLE: dict[str, Any] | None = None
_ML_PIPELINE_CACHE_KEY: str | None = None
_ML_PIPELINE_CACHE_RESULT: dict[str, Any] | None = None
_ML_CONFIRMATION_RE = re.compile(
    r"\s*Подтверждено (?:ML-конвейером|статистической ML-моделью|моделью Isolation Forest)\s*\([^)]*\)\."
)
_ML_HEATING_BASE_C = 20.0


def _get_trusted_isolation_forest_bundle() -> dict[str, Any] | None:
    """Обучает и кеширует в памяти доверенный bundle ресурсного Isolation Forest (база ГСОП 20 °C)."""
    global _ML_IFOREST_BUNDLE_INITIALIZED, _ML_IFOREST_BUNDLE
    if _ML_IFOREST_BUNDLE_INITIALIZED:
        return _ML_IFOREST_BUNDLE
    _ML_IFOREST_BUNDLE_INITIALIZED = True
    try:
        from data.generate_seed import generate_dataset  # type: ignore
        from ml.data_quality import validate_dataset  # type: ignore
        from ml.feature_engineering import build_features  # type: ignore
        from ml.isolation_forest_detector import fit_isolation_forest  # type: ignore

        train_ds = generate_dataset(
            777,
            office_count=120,
            months=24,
            end_period="2024-11",
            consumption_model="legacy",
        )
        for tf in train_ds.get("tariffs", []):
            tf["valid_from"] = "2022-01-01"
        quality = validate_dataset(train_ds, config={"deduplicate_identical": True})
        features = build_features(
            train_ds,
            config={
                "heating_base_c": _ML_HEATING_BASE_C,
                "confirm_gas_heating_by_passport": True,
                "confirm_electric_heating_by_passport": True,
            },
            quality_report=quality,
        )
        _ML_IFOREST_BUNDLE = fit_isolation_forest(
            features,
            config={"contamination": 0.04},
        )
    except Exception as exc:
        logger.info("Ресурсный Isolation Forest недоступен в текущем окружении (%s)", type(exc).__name__)
        _ML_IFOREST_BUNDLE = None
    return _ML_IFOREST_BUNDLE


def build_ml_dataset_from_db(db: Session) -> dict[str, list[dict[str, Any]]]:
    """Собирает полный контракт dataset из таблиц БД для ml.integration_pipeline.analyze_dataset."""
    regions = list(db.scalars(select(Region).order_by(Region.id)).all())
    res_types = list(db.scalars(select(ResourceType).order_by(ResourceType.id)).all())
    res_by_id = {rt.id: rt for rt in res_types}
    offices = load_offices_with_relations(db)
    tariffs = list(db.scalars(select(Tariff).order_by(Tariff.id)).all())

    regions_out = [
        {
            "id": reg.id,
            "code": reg.code,
            "name": reg.name,
            "macroregion": reg.macroregion,
            "ufps_name": reg.ufps_name,
            "climate_zone": reg.climate_zone,
            "base_indoor_temp_c": float(reg.base_indoor_temp_c),
            "heating_season_days": int(reg.heating_season_days),
        }
        for reg in regions
    ]
    res_out = [
        {
            "id": rt.id,
            "code": rt.code,
            "name": rt.name,
            "unit": rt.unit,
            "is_custom": bool(rt.is_custom),
        }
        for rt in res_types
    ]
    offices_out: list[dict[str, Any]] = []
    equip_out: list[dict[str, Any]] = []
    meters_out: list[dict[str, Any]] = []
    readings_out: list[dict[str, Any]] = []

    for off in sorted(offices, key=lambda o: o.id):
        off_dict: dict[str, Any] = {
            "id": off.id,
            "postal_code": off.postal_code,
            "name": off.name,
            "region_id": off.region_id,
            "office_type": off.office_type,
            "ownership_type": off.ownership_type,
            "tso_name": off.tso_name,
            "tso_contract_number": off.tso_contract_number,
            "tso_temp_schedule": off.tso_temp_schedule,
            "area_sqm": float(off.area_sqm),
            "ceiling_height_m": float(off.ceiling_height_m) if off.ceiling_height_m is not None else None,
            "floors_total": int(off.floors_total) if off.floors_total is not None else None,
            "floor_num": int(off.floor_num) if off.floor_num is not None else None,
            "wall_material": off.wall_material,
            "window_type": off.window_type,
            "has_cold_extension": bool(off.has_cold_extension),
            "heating_source": off.heating_source,
            "has_weather_automation": bool(off.has_weather_automation),
            "work_hours_per_week": float(off.work_hours_per_week) if off.work_hours_per_week is not None else None,
            "staff_count": int(off.staff_count) if off.staff_count is not None else None,
            "monthly_visitors": int(off.monthly_visitors) if off.monthly_visitors is not None else None,
            "custom_fields": dict(off.custom_fields or {}),
        }
        offices_out.append(off_dict)

        for eq in sorted(off.equipment, key=lambda item: item.id):
            equip_out.append(
                {
                    "id": eq.id,
                    "office_id": eq.office_id,
                    "category": eq.category,
                    "name": eq.name,
                    "quantity": int(eq.quantity),
                    "power_kw": float(eq.power_kw),
                    "avg_hours_per_day": float(eq.avg_hours_per_day),
                    "heat_emission_ratio": float(eq.heat_emission_ratio),
                    "condition_status": eq.condition_status,
                    "custom_fields": dict(eq.custom_fields or {}),
                }
            )

        for m in sorted(off.meters, key=lambda item: item.id):
            rt = res_by_id.get(m.resource_type_id)
            meters_out.append(
                {
                    "id": m.id,
                    "office_id": m.office_id,
                    "resource_type_id": m.resource_type_id,
                    "resource_code": rt.code if rt else None,
                    "unit": rt.unit if rt else None,
                    "serial_number": m.serial_number,
                    "installed_at": m.installed_at,
                    "next_verification_date": m.next_verification_date,
                    "is_active": bool(m.is_active),
                }
            )

        for r in sorted(off.readings, key=lambda item: item.id):
            rt = res_by_id.get(r.resource_type_id)
            readings_out.append(
                {
                    "id": r.id,
                    "meter_id": r.meter_id,
                    "office_id": r.office_id,
                    "resource_type_id": r.resource_type_id,
                    "resource_code": rt.code if rt else None,
                    "unit": rt.unit if rt else None,
                    "period": r.period,
                    "reading_value": float(r.reading_value) if r.reading_value is not None else None,
                    "consumption": float(r.consumption) if r.consumption is not None else None,
                    "night_share_pct": float(r.night_share_pct) if r.night_share_pct is not None else None,
                    "outdoor_temp_c": float(r.outdoor_temp_c) if r.outdoor_temp_c is not None else None,
                    "indoor_temp_c": float(r.indoor_temp_c) if r.indoor_temp_c is not None else None,
                    "supply_temp_c": float(r.supply_temp_c) if r.supply_temp_c is not None else None,
                    "return_temp_c": float(r.return_temp_c) if r.return_temp_c is not None else None,
                    "cost_rub": float(r.cost_rub) if r.cost_rub is not None else None,
                }
            )

    tariffs_out = [
        {
            "id": tf.id,
            "region_id": tf.region_id,
            "resource_type_id": tf.resource_type_id,
            "resource_code": res_by_id[tf.resource_type_id].code if tf.resource_type_id in res_by_id else None,
            "price_per_unit_rub": float(tf.price_per_unit_rub),
            "night_price_rub": float(tf.night_price_rub) if tf.night_price_rub is not None else None,
            "valid_from": tf.valid_from,
        }
        for tf in tariffs
    ]

    return {
        "regions": regions_out,
        "resource_types": res_out,
        "post_offices": offices_out,
        "office_equipment": equip_out,
        "meters": meters_out,
        "meter_readings": readings_out,
        "tariffs": tariffs_out,
    }


def _compute_ml_dataset_digest(dataset: dict[str, list[dict[str, Any]]]) -> str:
    """Вычисляет детерминированный SHA-256 отпечаток всех значимых полей датасета."""
    canonical = json.dumps(dataset, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _ensure_ml_pipeline_cache(db: Session) -> dict[str, Any]:
    """Возвращает актуальный результат analyze_dataset, пересчитывая его при любом изменении SHA-256."""
    global _ML_PIPELINE_CACHE_KEY, _ML_PIPELINE_CACHE_RESULT

    dataset = build_ml_dataset_from_db(db)
    cache_key = _compute_ml_dataset_digest(dataset)

    if _ML_PIPELINE_CACHE_KEY != cache_key or _ML_PIPELINE_CACHE_RESULT is None:
        from ml.integration_pipeline import analyze_dataset  # type: ignore

        bundle = _get_trusted_isolation_forest_bundle()
        _ML_PIPELINE_CACHE_RESULT = analyze_dataset(
            dataset,
            isolation_forest_bundle=bundle,
            config={
                "isolation_forest": {"mode": "directional"},
                "feature_engineering": {
                    "heating_base_c": _ML_HEATING_BASE_C,
                    "confirm_gas_heating_by_passport": True,
                    "confirm_electric_heating_by_passport": True,
                },
            },
        )
        _ML_PIPELINE_CACHE_KEY = cache_key

    return _ML_PIPELINE_CACHE_RESULT


def _append_ml_confirmation(explanation_ru: str, ml_note: str | None) -> str:
    cleaned = _ML_CONFIRMATION_RE.sub("", explanation_ru or "").rstrip()
    if not ml_note:
        return cleaned
    return f"{cleaned} {ml_note}".strip()


def _build_ml_confirmation_lookup(db: Session) -> dict[tuple[int, str, str], str]:
    """Строит индекс подтверждений статмодели и Isolation Forest по ключу (office_id, resource_code, period)."""
    try:
        raw_ml = _ensure_ml_pipeline_cache(db)
    except Exception:
        return {}

    stat_by_key: dict[tuple[int, str, str], float] = {}
    for pred in raw_ml.get("statistical_predictions") or []:
        if pred.get("status") in ("anomaly", "suspicious") and pred.get("anomaly_score") is not None:
            key = (int(pred["office_id"]), str(pred["resource_code"]), str(pred["period"]))
            stat_by_key[key] = float(pred["anomaly_score"])

    if_by_key: dict[tuple[int, str, str], float] = {}
    for pred in raw_ml.get("isolation_forest_predictions") or []:
        if (
            pred.get("prediction_available")
            and pred.get("status") == "anomaly"
            and pred.get("anomaly_score") is not None
        ):
            key = (int(pred["office_id"]), str(pred["resource_code"]), str(pred["period"]))
            if_by_key[key] = float(pred["anomaly_score"])

    notes: dict[tuple[int, str, str], str] = {}
    for key in set(stat_by_key) | set(if_by_key):
        s_score = stat_by_key.get(key)
        f_score = if_by_key.get(key)
        if s_score is not None and f_score is not None:
            notes[key] = (
                f"Подтверждено ML-конвейером (стат. детектор: {s_score:.2f}, Isolation Forest: {f_score:.2f})."
            )
        elif s_score is not None:
            notes[key] = f"Подтверждено статистической ML-моделью (скор {s_score:.2f})."
        elif f_score is not None:
            notes[key] = f"Подтверждено моделью Isolation Forest (скор {f_score:.2f})."
    return notes


def enrich_open_anomalies_with_ml(db: Session, anomalies: list[Anomaly] | None = None) -> None:
    """Идемпотентно синхронизирует подтверждения ML-моделей на открытых не-антифрод аномалиях."""
    rows = anomalies if anomalies is not None else list(db.scalars(select(Anomaly)).all())
    candidates = [
        a
        for a in rows
        if a.status in ("open", "in_progress")
        and a.anomaly_code not in ANTIFRAUD_ANOMALY_CODES
    ]
    if not candidates:
        return

    res_code_by_id = {rt.id: rt.code for rt in db.scalars(select(ResourceType)).all()}
    confirmations = _build_ml_confirmation_lookup(db)

    updated = False
    for anom in candidates:
        rcode = res_code_by_id.get(anom.resource_type_id, "")
        # Нарушение микроклимата оценивается по датчику температуры в зале, а не по пику счётчика
        note = (
            None
            if anom.anomaly_code == "staff_microclimate_risk"
            else confirmations.get((anom.office_id, rcode, anom.period))
        )
        new_expl = _append_ml_confirmation(anom.explanation_ru, note)
        if new_expl != (anom.explanation_ru or "").strip():
            anom.explanation_ru = new_expl
            updated = True
    if updated and anomalies is not None:
        db.commit()


def warmup_ml_pipeline(db: Session) -> None:
    """Прогревает доверенный bundle Isolation Forest и кеш ML-конвейера при старте сервера."""
    _get_trusted_isolation_forest_bundle()
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            _ensure_ml_pipeline_cache(db)
        except Exception as exc:
            logger.warning("Не удалось прогреть кеш ML-конвейера на старте: %s", type(exc).__name__)


def get_ml_pipeline_diagnostics(db: Session, office_id: int | None = None) -> dict[str, Any]:
    """Возвращает профиль summary или office единого ML-конвейера (Data Quality, Statistical, IF, R01..R12)."""
    if office_id is not None:
        exists = db.scalar(select(PostOffice.id).where(PostOffice.id == office_id))
        if exists is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Отделение не найдено.")

    from ml.result_views import build_result_view  # type: ignore

    raw_result = _ensure_ml_pipeline_cache(db)
    if office_id is not None:
        return build_result_view(raw_result, profile="office", office_id=office_id)
    return build_result_view(raw_result, profile="summary")
