from __future__ import annotations

from datetime import date
import logging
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
    EfficiencyClass,
    EquipmentOut,
    MeterOut,
    MetricComparisonItem,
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


def compute_office_metrics(
    office: PostOffice,
    res_code_by_id: dict[int, str],
) -> dict[str, Any]:
    """Считает удельные КПЭ отделения и класс энергоэффективности за последний доступный месяц."""
    latest_period = _latest_period_for_office(office)
    month_readings = [r for r in office.readings if r.period == latest_period] if latest_period else []

    area = max(1.0, float(office.area_sqm))
    visitors = max(1, int(office.monthly_visitors))
    base_temp = office.region.base_indoor_temp_c if office.region else 20.0

    elec_kwh = 0.0
    heat_gcal = 0.0
    total_cost_rub = 0.0
    outdoor_temp_c: float | None = None

    for r in month_readings:
        rcode = res_code_by_id.get(r.resource_type_id, "")
        total_cost_rub += float(r.cost_rub or 0.0)
        if r.outdoor_temp_c is not None:
            outdoor_temp_c = float(r.outdoor_temp_c)
        if rcode == "electricity":
            elec_kwh += float(r.consumption or 0.0)
        elif rcode == "heat":
            heat_gcal += float(r.consumption or 0.0)

    hdd = compute_hdd_month(outdoor_temp_c, base_temp)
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

    # Расчёт класса энергоэффективности A..E с учётом удельных затрат и активных аномалий
    score = 0
    if specific_kwh_per_sqm <= 9.5:
        score += 2
    elif specific_kwh_per_sqm <= 14.0:
        score += 1
    elif specific_kwh_per_sqm > 22.0:
        score -= 2

    if specific_gcal_per_sqm_hdd <= 0.045:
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
        "specific_kwh_per_sqm": specific_kwh_per_sqm,
        "specific_gcal_per_sqm_hdd": specific_gcal_per_sqm_hdd,
        "cost_per_visitor_rub": cost_per_visitor_rub,
        "total_cost_month_rub": total_cost_month_rub,
        "active_anomalies_count": active_cnt,
    }


def build_office_summary(
    office: PostOffice,
    res_code_by_id: dict[int, str],
) -> PostOfficeSummary:
    metrics = compute_office_metrics(office, res_code_by_id)
    return PostOfficeSummary(
        id=office.id,
        postal_code=office.postal_code,
        name=office.name,
        region_id=office.region_id,
        region_name=office.region.name if office.region else "",
        office_type=office.office_type,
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
) -> PostOfficeDetail:
    res_code_by_id = {rid: rt.code for rid, rt in res_types_by_id.items()}
    summary = build_office_summary(office, res_code_by_id)

    meters_out: list[MeterOut] = []
    for m in office.meters:
        rt = res_types_by_id.get(m.resource_type_id)
        last_val: float | None = None
        if m.readings:
            latest_r = max(m.readings, key=lambda r: (r.period, r.id))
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

    return PostOfficeDetail(
        **summary.model_dump(),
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
        equipment=equipment_out,
        meters=meters_out,
    )


def load_offices_with_relations(db: Session) -> list[PostOffice]:
    stmt = (
        select(PostOffice)
        .options(
            selectinload(PostOffice.region),
            selectinload(PostOffice.equipment),
            selectinload(PostOffice.meters).selectinload(Meter.readings),
            selectinload(PostOffice.readings),
            selectinload(PostOffice.anomalies),
        )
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
        heat_penalty = 0.0 if other.heating_source == target.heating_source else 0.25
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
    cohort_description = (
        f"Когорта близнецов: {target.office_type} ({min_area}–{max_area} м², "
        f"стены: {target.wall_material}, теплоснабжение: {target.heating_source})"
    )

    latest_period = _latest_period_for_office(target)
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
        peer_vals = [v for p in peers if (v := _per_sqm_for(p)) is not None]
        if actual_val is None:
            continue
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

    # Медианная удельная норма близнецов
    peer_unit_norms: list[float] = []
    for p in peers:
        for pr in p.readings:
            if res_code_by_id.get(pr.resource_type_id) == trend_source_code and pr.consumption > 0:
                if trend_source_code == "heat":
                    hdd_p = compute_hdd_month(
                        pr.outdoor_temp_c,
                        p.region.base_indoor_temp_c if p.region else 20.0,
                    )
                    peer_unit_norms.append(pr.consumption / (max(1.0, p.area_sqm) * hdd_p))
                else:
                    peer_unit_norms.append(pr.consumption / max(1.0, p.area_sqm))

    median_norm = float(median(peer_unit_norms)) if peer_unit_norms else (0.000045 if trend_source_code == "heat" else 10.5)

    weather_trend: list[WeatherNormalizedPoint] = []
    base_temp = target.region.base_indoor_temp_c if target.region else 20.0
    std_hdd = 600.0

    for tr in trend_readings[-12:]:
        out_t = float(tr.outdoor_temp_c if tr.outdoor_temp_c is not None else 2.0)
        raw_c = round(float(tr.consumption), 3)
        if trend_source_code == "heat":
            hdd = compute_hdd_month(out_t, base_temp)
            norm_c = round(raw_c * (std_hdd / hdd), 3)
            expected_c = round(median_norm * target.area_sqm * hdd, 3)
        else:
            norm_c = raw_c
            expected_c = round(median_norm * target.area_sqm, 3)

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

    return TwinBenchmarkResponse(
        office_id=target.id,
        cohort_description=cohort_description,
        metrics_comparison=metrics_comparison,
        peers=peers_summaries,
        weather_normalized_trend=weather_trend,
    )


def _lookup_price(
    tariffs: list[Tariff],
    region_id: int,
    resource_type_id: int,
    resource_code: str,
) -> float:
    matching = [
        t for t in tariffs if t.region_id == region_id and t.resource_type_id == resource_type_id
    ]
    if matching:
        latest = max(matching, key=lambda t: (t.valid_from or "", t.id))
        return float(latest.price_per_unit_rub)
    return DEFAULT_TARIFF_PRICES.get(resource_code, 7.0)


def run_anomaly_detection(db: Session) -> int:
    """
    Запускает расчёт аномалий через ml.passport_benchmark (если модуль готов),
    либо выполняет встроенную физико-когортную детекцию по эталонным правилам ТЗ.
    Возвращает количество активных аномалий в БД.
    """
    existing_count = len(db.scalars(select(Anomaly.id)).all())
    if existing_count > 0:
        return existing_count

    offices = load_offices_with_relations(db)
    if not offices:
        return 0

    res_types = db.scalars(select(ResourceType)).all()
    res_by_id = {rt.id: rt for rt in res_types}
    res_by_code = {rt.code: rt for rt in res_types}
    tariffs = list(db.scalars(select(Tariff)).all())

    # 1. Расчёт через модуль ml/passport_benchmark.py
    created_from_ml = 0
    try:
        from ml.passport_benchmark import analyze_network  # type: ignore

        offices_payload = [
            {
                "id": o.id,
                "postal_code": o.postal_code,
                "name": o.name,
                "region_id": o.region_id,
                "office_type": o.office_type,
                "area_sqm": o.area_sqm,
                "wall_material": o.wall_material,
                "window_type": o.window_type,
                "has_cold_extension": o.has_cold_extension,
                "heating_source": o.heating_source,
                "has_weather_automation": o.has_weather_automation,
                "work_hours_per_week": o.work_hours_per_week,
                "staff_count": o.staff_count,
                "monthly_visitors": o.monthly_visitors,
                "equipment_heat_kw": compute_internal_heat_gain_kw(o),
            }
            for o in offices
        ]
        readings_payload = [
            {
                "id": r.id,
                "office_id": r.office_id,
                "resource_type_id": r.resource_type_id,
                "resource_code": res_by_id[r.resource_type_id].code if r.resource_type_id in res_by_id else "",
                "period": r.period,
                "consumption": r.consumption,
                "night_share_pct": r.night_share_pct,
                "outdoor_temp_c": r.outdoor_temp_c,
                "indoor_temp_c": r.indoor_temp_c,
                "cost_rub": r.cost_rub,
            }
            for o in offices
            for r in o.readings
        ]
        tariffs_payload = [
            {
                "region_id": t.region_id,
                "resource_type_id": t.resource_type_id,
                "resource_code": res_by_id[t.resource_type_id].code if t.resource_type_id in res_by_id else "",
                "price_per_unit_rub": t.price_per_unit_rub,
            }
            for t in tariffs
        ]
        ml_res = analyze_network(offices_payload, readings_payload, tariffs_payload)
        for item in ml_res.get("detected_anomalies", []):
            rcode = item.get("resource_code")
            rtype_id = item.get("resource_type_id") or (res_by_code[rcode].id if rcode in res_by_code else None)
            if not rtype_id or not item.get("office_id"):
                continue
            sav_m = float(item.get("potential_saving_rub_month", 0.0))
            sav_y = float(item.get("potential_saving_rub_year", round(sav_m * 12.0, 2)))
            db.add(
                Anomaly(
                    office_id=int(item["office_id"]),
                    resource_type_id=int(rtype_id),
                    period=str(item.get("period", "2026-11")),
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
            created_from_ml += 1
        if created_from_ml > 0:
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
            price = _lookup_price(tariffs, office.region_id, rt.id, rcode)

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
    price = _lookup_price(tariffs, office.region_id, rt.id, rcode)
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
    peer_unit_vals: list[float] = []
    for p in peers:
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

        # 2. Тепловая энергия: перетоп, теплопотери контура, ловушка тёплой зимы
        elif rcode == "heat":
            is_overheat = reading.indoor_temp_c is not None and float(reading.indoor_temp_c) >= 24.8
            if is_overheat or over_pct >= 25.0:
                baseline = expected if expected > 1e-6 else round(consumption * 0.75, 2)
                eff_over = max(over_pct, 28.0)
                sav_m = round(max(excess_units, consumption * 0.25) * price, 2)
                sav_y = round(sav_m * 7.0, 2)
                capex = 15000.0 if is_overheat else 165000.0
                payback = round(capex / sav_m, 1) if sav_m > 0 else 0.0
                anomaly_code = "overheat_open_windows" if is_overheat else "envelope_heat_loss"
                explanation = (
                    f"С учётом погодной нормализации (ГСОП месяца, T_улицы={reading.outdoor_temp_c or 0.0:.1f} °C) "
                    f"расход тепла за {reading.period} ({consumption:.2f} Гкал) превышает медиану близнецов ({baseline:.2f} Гкал) на {eff_over:.1f}%. "
                    + (
                        f"Средняя температура в клиентском зале {reading.indoor_temp_c:.1f} °C при норме 20 °C — фиксируется «перетоп с открытыми форточками» от ТСО."
                        if is_overheat
                        else f"Высокие трансмиссионные потери через ограждающие конструкции (окна: {office.window_type}, холодный тамбур: {'да' if office.has_cold_extension else 'нет'})."
                    )
                )
                action = (
                    "Направить акт-претензию в ТСО/УК на регулировку элеваторного узла и рассмотреть установку погодозависимой автоматики (ПЗА) по 261-ФЗ."
                    if is_overheat
                    else "Включить ОПС в адресную программу замены деревянных рам на энергосберегающие ПВХ-окна и установить воздушно-тепловую завесу тамбура."
                )
                return {
                    "severity": "high",
                    "target_department": "maintenance",
                    "anomaly_code": anomaly_code,
                    "actual_value": round(consumption, 2),
                    "expected_twin_value": round(baseline, 2),
                    "overconsumption_pct": round(eff_over, 1),
                    "potential_saving_rub_month": sav_m,
                    "potential_saving_rub_year": sav_y,
                    "explanation_ru": explanation,
                    "recommended_action_ru": action,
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

        existing_non_af = [
            a
            for a in office.anomalies
            if a.resource_type_id == resource_type_id
            and a.period == period
            and a.anomaly_code not in ANTIFRAUD_ANOMALY_CODES
        ]

        if detected is not None:
            for pr in period_readings:
                pr.anomaly_detected = True

            open_existing = next(
                (a for a in existing_non_af if a.status in ("open", "in_progress")),
                None,
            )
            if open_existing is not None:
                for field, val in detected.items():
                    setattr(open_existing, field, val)
            else:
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
        offices_dicts = [
            {
                "id": o.id,
                "postal_code": o.postal_code,
                "area_sqm": o.area_sqm,
                "window_type": o.window_type,
                "has_cold_extension": o.has_cold_extension,
                "has_weather_automation": o.has_weather_automation,
                "total_cost_month_rub": compute_office_metrics(o, res_code_by_id)["total_cost_month_rub"],
            }
            for o in selected
        ]
        sim_out = simulate_measures(offices_dicts, list(req.measure_codes), scale_target)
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
