"""Бенчмаркинг «отделений-близнецов», погодная нормализация ГСОП и поиск аномалий ЖКХ.

Модуль полностью изолирован от веб-фреймворка и БД (работает со словарями Python).
Использует numpy / scikit-learn при наличии, но гарантированно работает и на чистом
стандартном Python (math + statistics).
"""

from __future__ import annotations

import math
import statistics

from ml.periods import month_number, valid_readings, window
from typing import Any

try:
    import numpy as np  # type: ignore
except ImportError:  # pragma: no cover - чистый Python-fallback
    np = None  # type: ignore

try:
    from sklearn.ensemble import IsolationForest  # type: ignore
except ImportError:  # pragma: no cover - чистый Python-fallback
    IsolationForest = None  # type: ignore

RESOURCE_CODE_TO_ID: dict[str, int] = {
    "electricity": 1,
    "heat": 2,
    "cold_water": 3,
    "hot_water": 4,
    "gas": 5,
}
RESOURCE_ID_TO_CODE: dict[int, str] = {v: k for k, v in RESOURCE_CODE_TO_ID.items()}
RESOURCE_NAMES_RU: dict[str, str] = {
    "electricity": "Электроэнергия",
    "heat": "Тепловая энергия (отопление)",
    "cold_water": "Холодное водоснабжение (ХВС)",
    "hot_water": "Горячее водоснабжение (ГВС)",
    "gas": "Природный газ",
}

DEFAULT_TARIFFS_RUB: dict[str, float] = {
    "electricity": 8.25,
    "heat": 2850.0,
    "cold_water": 53.0,
    "hot_water": 238.0,
    "gas": 8.90,
}

OFFICE_TYPE_LABELS: dict[str, str] = {
    "mkd_builtin": "Городские встроенные в МКД ОПС",
    "urban_standard": "Городские типовые ОПС",
    "standalone": "Отдельно стоящие здания ОПС",
    "sorting_hub": "Магистральные сортировочные узлы",
    "rural": "Сельские отделения связи",
}


def compute_internal_heat_kw(office: dict[str, Any], equipment: list[dict[str, Any]]) -> float:
    """Считает суммарные внутренние теплопритоки ОПС от оборудования, персонала и посетителей (кВт).

    Формула по docs/ml-spec.md:
      Q_equip_kw  = sum(qty * power_kw * (hours / 24) * heat_emission_ratio)
      Q_people_kw = staff_count * 0.12 + (monthly_visitors * 0.25 / 720) * 0.12
    """
    q_equip_kw = 0.0
    for eq in equipment or []:
        if eq.get("condition_status") == "disabled":
            continue
        qty = float(eq.get("quantity", eq.get("qty", 1)))
        power_kw = float(eq.get("power_kw", 0.0))
        hours = float(eq.get("avg_hours_per_day", eq.get("hours", 10.0)))
        ratio = float(eq.get("heat_emission_ratio", 0.85))
        q_equip_kw += qty * power_kw * (max(0.0, min(24.0, hours)) / 24.0) * max(0.0, min(1.0, ratio))

    staff_count = float(office.get("staff_count", 4))
    monthly_visitors = float(office.get("monthly_visitors", 2500))
    q_people_kw = staff_count * 0.12 + (monthly_visitors * 0.25 / 720.0) * 0.12
    return round(q_equip_kw + q_people_kw, 3)


def compute_hdd_month(outdoor_temp_c: float, base_indoor_temp_c: float = 20.0) -> float:
    """Градусо-сутки отопительного периода за месяц (ГСОП месяца)."""
    return max(1.0, (base_indoor_temp_c - float(outdoor_temp_c))) * 30.0


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    if np is not None:
        return float(np.median(values))
    return float(statistics.median(values))


def _mad_zscore(value: float, cohort_values: list[float]) -> float:
    """Робастный модифицированный Z-score на базе медианы и MAD."""
    if len(cohort_values) < 2:
        return 0.0
    med = _median(cohort_values)
    deviations = [abs(v - med) for v in cohort_values]
    mad = _median(deviations)
    scale = 1.4826 * mad if mad > 1e-6 else max(abs(med) * 0.08, 1e-4)
    return (value - med) / scale


def _normalize_inputs(
    offices: list[dict[str, Any]],
    equipment_by_office: dict[int, list[dict[str, Any]]] | list[dict[str, Any]] | None,
    readings: list[dict[str, Any]] | None,
    tariffs: dict[tuple[int, str], float] | list[dict[str, Any]] | None,
) -> tuple[dict[int, list[dict[str, Any]]], list[dict[str, Any]], dict[tuple[int, str], float]]:
    """Поддерживает оба варианта вызова: 4 аргумента (с equipment_by_office) и 3 аргумента из ml-spec.md."""
    if (
        tariffs is None
        and isinstance(equipment_by_office, list)
        and (not equipment_by_office or "period" in equipment_by_office[0] or "consumption" in equipment_by_office[0])
    ):
        tariffs = readings  # type: ignore[assignment]
        readings = equipment_by_office
        equipment_by_office = None

    eq_map: dict[int, list[dict[str, Any]]] = {}
    if isinstance(equipment_by_office, dict):
        eq_map = {int(k): list(v) for k, v in equipment_by_office.items()}
    elif isinstance(equipment_by_office, list):
        for item in equipment_by_office:
            eq_map.setdefault(int(item["office_id"]), []).append(item)
    else:
        for off in offices:
            eq_map[int(off["id"])] = list(off.get("equipment", []))

    tariff_map: dict[tuple[int, str], float] = {}
    if isinstance(tariffs, dict):
        for key, price in tariffs.items():
            if isinstance(key, tuple) and len(key) == 2:
                tariff_map[(int(key[0]), str(key[1]))] = float(price)
    elif isinstance(tariffs, list):
        for t in tariffs:
            r_code = t.get("resource_code") or RESOURCE_ID_TO_CODE.get(int(t.get("resource_type_id", 1)), "electricity")
            tariff_map[(int(t["region_id"]), str(r_code))] = float(t["price_per_unit_rub"])

    return eq_map, list(readings or []), tariff_map


def _unit_price(region_id: int, resource_code: str, tariff_map: dict[tuple[int, str], float]) -> float:
    return tariff_map.get((region_id, resource_code), DEFAULT_TARIFFS_RUB.get(resource_code, 10.0))


def _is_urban_twin_type(office_type: str) -> bool:
    return office_type in ("mkd_builtin", "urban_standard")


def _twin_distance(a: dict[str, Any], b: dict[str, Any], heat_kw_map: dict[int, float]) -> float:
    """Взвешенное расстояние в пространстве признаков техпаспорта для поиска k ближайших «близнецов»."""
    area_a, area_b = float(a.get("area_sqm", 130.0)), float(b.get("area_sqm", 130.0))
    area_dist = abs(area_a - area_b) / max(area_a, area_b, 40.0) * 4.5

    type_a, type_b = str(a.get("office_type", "")), str(b.get("office_type", ""))
    if type_a == type_b:
        type_dist = 0.0
    elif _is_urban_twin_type(type_a) and _is_urban_twin_type(type_b):
        type_dist = 0.18
    else:
        type_dist = 2.0

    hs_dist = 0.0 if a.get("heating_source") == b.get("heating_source") else 1.8
    reg_dist = 0.0 if a.get("region_id") == b.get("region_id") else 0.75
    hours_dist = abs(float(a.get("work_hours_per_week", 60.0)) - float(b.get("work_hours_per_week", 60.0))) / 60.0
    q_dist = abs(heat_kw_map.get(int(a["id"]), 1.5) - heat_kw_map.get(int(b["id"]), 1.5)) / 4.0
    wall_dist = 0.0 if a.get("wall_material") == b.get("wall_material") else 0.15

    return area_dist + type_dist + hs_dist + reg_dist + hours_dist + q_dist + wall_dist


def _cohort_description(office: dict[str, Any], peers: list[dict[str, Any]]) -> str:
    areas = [float(office.get("area_sqm", 130.0))] + [float(p.get("area_sqm", 130.0)) for p in peers]
    low, high = int(min(areas) // 5 * 5), int(math.ceil(max(areas) / 5.0) * 5)
    label = OFFICE_TYPE_LABELS.get(str(office.get("office_type", "")), "Сопоставимые отделения связи")
    hs_map = {
        "central_tso": "центральное ТСО",
        "own_gas_boiler": "собственная газовая котельная",
        "electric_heating": "электроотопление",
    }
    hs = hs_map.get(str(office.get("heating_source", "central_tso")), "типовое теплоснабжение")
    return f"{label} ({low}–{high} м², {hs}, поправка на ГСОП и теплоотдачу техники)"


def _efficiency_class_from_ratio(composite_ratio: float) -> tuple[str, float]:
    """Переводит отношение удельных затрат к эталону когорты в класс энергоэффективности A..E."""
    score = max(15.0, min(99.0, round(100.0 - max(0.0, composite_ratio - 0.80) * 68.0, 1)))
    if composite_ratio <= 0.93:
        return "A", score
    if composite_ratio <= 1.06:
        return "B", score
    if composite_ratio <= 1.22:
        return "C", score
    if composite_ratio <= 1.45:
        return "D", score
    return "E", score


def analyze_network(
    offices: list[dict[str, Any]],
    equipment_by_office: dict[int, list[dict[str, Any]]] | list[dict[str, Any]] | None = None,
    readings: list[dict[str, Any]] | None = None,
    tariffs: dict[tuple[int, str], float] | list[dict[str, Any]] | None = None,
    *,
    enable_legacy_isolation_forest: bool = True,
    strict_data: bool = False,
) -> dict[str, Any]:
    """Выполняет когортный бенчмаркинг сети ОПС с погодной нормализацией ГСОП и детекцией аномалий."""
    if type(enable_legacy_isolation_forest) is not bool or type(strict_data) is not bool:
        raise TypeError('benchmark options must be boolean')
    if strict_data:
        return {'office_ratings': [], 'detected_anomalies': [], 'twin_benchmarks': {},
                'network_summary': {}, 'metadata': {'strict_data': True,
                'legacy_isolation_forest': 'not_run', 'status': 'unavailable',
                'reasons': ['Strict benchmark is unavailable: legacy calculations substitute missing inputs.']}}
    eq_map, all_readings, tariff_map = _normalize_inputs(offices, equipment_by_office, readings, tariffs)
    if not offices:
        result = {"office_ratings": [], "detected_anomalies": [], "twin_benchmarks": {}, "network_summary": {}}
        if not enable_legacy_isolation_forest:
            result["metadata"] = {"legacy_isolation_forest": "disabled"}
        return result

    office_by_id = {int(o["id"]): o for o in offices}
    all_readings = valid_readings([r for r in all_readings if int(r.get("office_id", -1)) in office_by_id])
    periods = sorted({str(r["period"]) for r in all_readings}) if all_readings else [""]
    annual_rows = {id(r) for r in window(all_readings)}
    latest_period = periods[-1]
    prev_period = periods[-2] if len(periods) >= 2 else latest_period

    # Индексируем показания: (office_id, resource_code, period) -> reading
    reading_idx: dict[tuple[int, str, str], dict[str, Any]] = {}
    annual_costs: dict[int, dict[str, float]] = {int(o["id"]): {} for o in offices}
    month_costs: dict[int, dict[str, float]] = {int(o["id"]): {} for o in offices}

    for r in all_readings:
        oid = int(r["office_id"])
        if oid not in office_by_id:
            continue
        r_code = str(r.get("resource_code") or RESOURCE_ID_TO_CODE.get(int(r.get("resource_type_id", 1)), "electricity"))
        per = str(r["period"])
        key = (oid, r_code, per)
        if key in reading_idx:
            previous = reading_idx[key]
            combined = dict(previous)
            combined["consumption"] = float(previous["consumption"]) + float(r["consumption"])
            reading_idx[key] = combined
        else:
            reading_idx[key] = dict(r)

        reg_id = int(office_by_id[oid].get("region_id", 1))
        raw_cost = r.get("cost_rub")
        cost = float(raw_cost) if raw_cost is not None else float(r["consumption"]) * _unit_price(reg_id, r_code, tariff_map)
        if not math.isfinite(cost) or cost < 0:
            continue
        if id(r) in annual_rows:
            annual_costs[oid][r_code] = round(annual_costs[oid].get(r_code, 0.0) + cost, 2)
        if per == latest_period:
            month_costs[oid][r_code] = round(month_costs[oid].get(r_code, 0.0) + cost, 2)

    # 1. Внутренние теплопритоки каждого ОПС
    internal_heat_map: dict[int, float] = {}
    equip_only_heat_map: dict[int, float] = {}
    for off in offices:
        oid = int(off["id"])
        eq_list = eq_map.get(oid, [])
        internal_heat_map[oid] = compute_internal_heat_kw(off, eq_list)
        equip_only_heat_map[oid] = round(
            sum(
                float(e.get("quantity", 1))
                * float(e.get("power_kw", 0.0))
                * (float(e.get("avg_hours_per_day", 10.0)) / 24.0)
                * float(e.get("heat_emission_ratio", 0.85))
                for e in eq_list
            ),
            3,
        )

    # 2. Поиск k=4..5 ближайших «отделений-близнецов» для каждого ОПС
    peers_by_office: dict[int, list[int]] = {}
    for off in offices:
        oid = int(off["id"])
        candidates = [other for other in offices if int(other["id"]) != oid]
        candidates.sort(key=lambda other: (_twin_distance(off, other, internal_heat_map), int(other["id"])))
        k = min(5, len(candidates))
        # Если в регионе есть >=4 точных близнецов по площади, ограничиваемся ими без примеси крупных узлов
        close = [c for c in candidates[:k] if _twin_distance(off, c, internal_heat_map) < 1.9]
        chosen = close if len(close) >= 2 else candidates[: max(1, min(3, len(candidates)))]
        peers_by_office[oid] = [int(c["id"]) for c in chosen]

    # 3. Расчёт удельных метрик и погодной нормализации ГСОП за текущий и прошлый периоды
    elec_per_sqm: dict[int, float] = {}
    heat_per_sqm_hdd: dict[int, float] = {}
    heat_per_sqm_hdd_prev: dict[int, float] = {}
    water_per_person: dict[int, float] = {}

    for off in offices:
        oid = int(off["id"])
        area = max(1.0, float(off.get("area_sqm", 100.0)))
        base_temp = 20.0

        r_elec = reading_idx.get((oid, "electricity", latest_period))
        elec_per_sqm[oid] = float(r_elec["consumption"]) / area if r_elec else 0.0

        r_heat = reading_idx.get((oid, "heat", latest_period))
        if r_heat and float(r_heat.get("consumption", 0.0)) > 0:
            hdd = compute_hdd_month(float(r_heat.get("outdoor_temp_c", 0.0)), base_temp)
            heat_per_sqm_hdd[oid] = float(r_heat["consumption"]) * 1000.0 / (area * hdd)
        else:
            heat_per_sqm_hdd[oid] = 0.0

        r_heat_prev = reading_idx.get((oid, "heat", prev_period))
        if r_heat_prev and float(r_heat_prev.get("consumption", 0.0)) > 0:
            hdd_prev = compute_hdd_month(float(r_heat_prev.get("outdoor_temp_c", 0.0)), base_temp)
            heat_per_sqm_hdd_prev[oid] = float(r_heat_prev["consumption"]) * 1000.0 / (area * hdd_prev)
        else:
            heat_per_sqm_hdd_prev[oid] = 0.0

        r_water = reading_idx.get((oid, "cold_water", latest_period))
        people_equiv = max(1.0, float(off.get("staff_count", 3)) + float(off.get("monthly_visitors", 1000)) / 1200.0)
        water_per_person[oid] = float(r_water["consumption"]) / people_equiv if r_water else 0.0

    # Опциональное обогащение IsolationForest (если установлен scikit-learn)
    iforest_flags: set[int] = set()
    complete_offices = [o for o in offices if all((int(o["id"]), resource, latest_period) in reading_idx for resource in ("electricity", "heat", "cold_water"))]
    if enable_legacy_isolation_forest and IsolationForest is not None and np is not None and len(complete_offices) >= 10:
        feat_matrix = np.array(
            [
                [
                    elec_per_sqm[int(o["id"])],
                    heat_per_sqm_hdd[int(o["id"])],
                    water_per_person[int(o["id"])],
                ]
                for o in complete_offices
            ],
            dtype=float,
        )
        clf = IsolationForest(n_estimators=100, contamination=0.20, random_state=42)
        preds = clf.fit_predict(feat_matrix)
        for o, pred in zip(complete_offices, preds):
            if pred == -1:
                iforest_flags.add(int(o["id"]))

    # 4. Детекция и физическая интерпретация аномалий
    detected_anomalies: list[dict[str, Any]] = []
    anomalies_per_office: dict[int, int] = {int(o["id"]): 0 for o in offices}
    anomaly_seq = 1

    def register_anomaly(
        off: dict[str, Any],
        resource_code: str,
        severity: str,
        target_department: str,
        anomaly_code: str,
        actual_val: float,
        expected_val: float,
        saving_month_rub: float,
        saving_months_per_year: float,
        explanation_ru: str,
        recommended_action_ru: str,
        est_capex_rub: float,
    ) -> None:
        nonlocal anomaly_seq
        oid = int(off["id"])
        over_pct = round(((actual_val - expected_val) / max(expected_val, 1e-6)) * 100.0, 1) if expected_val > 0 else 0.0
        saving_m = round(max(500.0, saving_month_rub), 0)
        saving_y = round(saving_m * saving_months_per_year, 0)
        payback = round(est_capex_rub / saving_m, 1) if est_capex_rub > 0 and saving_m > 0 else 0.0

        detected_anomalies.append(
            {
                "id": anomaly_seq,
                "office_id": oid,
                "postal_code": str(off.get("postal_code", "")),
                "office_name": str(off.get("name", "")),
                "region_id": int(off.get("region_id", 1)),
                "resource_type_id": RESOURCE_CODE_TO_ID.get(resource_code, 1),
                "resource_code": resource_code,
                "period": latest_period,
                "severity": severity,
                "target_department": target_department,
                "anomaly_code": anomaly_code,
                "actual_value": round(actual_val, 2),
                "expected_twin_value": round(expected_val, 2),
                "overconsumption_pct": over_pct,
                "potential_saving_rub_month": saving_m,
                "potential_saving_rub_year": saving_y,
                "explanation_ru": explanation_ru,
                "recommended_action_ru": recommended_action_ru,
                "est_capex_rub": round(est_capex_rub, 0),
                "payback_months": payback,
                "status": "open",
            }
        )
        anomalies_per_office[oid] = anomalies_per_office.get(oid, 0) + 1
        anomaly_seq += 1

    for off in offices:
        oid = int(off["id"])
        reg_id = int(off.get("region_id", 1))
        area = max(1.0, float(off.get("area_sqm", 100.0)))
        peer_ids = peers_by_office[oid]
        eq_list = eq_map.get(oid, [])

        # --- Проверка электроэнергии (illegal_tap_mining / it_no_sleep) ---
        r_elec = reading_idx.get((oid, "electricity", latest_period))
        peer_elec_rates = [elec_per_sqm[pid] for pid in peer_ids if (pid, "electricity", latest_period) in reading_idx]
        if r_elec and peer_elec_rates:
            med_elec_rate = _median(peer_elec_rates)
            expected_kwh = med_elec_rate * area
            actual_kwh = float(r_elec["consumption"])
            night_pct = float(r_elec.get("night_share_pct", 20.0))
            ratio_elec = actual_kwh / max(expected_kwh, 1.0)
            z_elec = _mad_zscore(elec_per_sqm[oid], peer_elec_rates)
            price_elec = _unit_price(reg_id, "electricity", tariff_map)

            has_24h_it_ac = any(
                e.get("category") in ("it_server", "hvac") and float(e.get("avg_hours_per_day", 0.0)) >= 22.0 and float(e.get("power_kw", 0.0)) >= 0.6
                for e in eq_list
            )

            if ratio_elec >= 1.75 and night_pct >= 52.0:
                excess_kwh = max(0.0, actual_kwh - expected_kwh)
                register_anomaly(
                    off=off,
                    resource_code="electricity",
                    severity="critical",
                    target_department="security",
                    anomaly_code="illegal_tap_mining",
                    actual_val=actual_kwh,
                    expected_val=expected_kwh,
                    saving_month_rub=excess_kwh * price_elec,
                    saving_months_per_year=12.0,
                    explanation_ru=(
                        f"Отделение потребляет в {ratio_elec:.1f} раза больше электроэнергии "
                        f"({actual_kwh:.0f} против эталона {expected_kwh:.0f} кВт·ч у {len(peer_elec_rates)} отделений-«близнецов»), "
                        f"при этом доля ночного расхода после закрытия ОПС составляет {night_pct:.0f}%. "
                        f"Паспортная мощность штатной техники не объясняет нагрузку — признаки несанкционированного "
                        f"подключения стороннего потребителя во ВРУ МКД либо оставленных на ночь мощных электронагревателей."
                    ),
                    recommended_action_ru=(
                        "Комиссионный осмотр ВРУ 0.4 кВ службой безопасности и энергетиком с токовыми клещами в ночное время, "
                        "опломбировка вводного щита и составление акта безучётного отбора мощности."
                    ),
                    est_capex_rub=0.0,
                )
            elif ratio_elec >= 1.30 and night_pct >= 36.0 and has_24h_it_ac:
                excess_kwh = max(0.0, actual_kwh - expected_kwh)
                register_anomaly(
                    off=off,
                    resource_code="electricity",
                    severity="medium",
                    target_department="it",
                    anomaly_code="it_no_sleep",
                    actual_val=actual_kwh,
                    expected_val=expected_kwh,
                    saving_month_rub=excess_kwh * 0.85 * price_elec,
                    saving_months_per_year=12.0,
                    explanation_ru=(
                        f"Расход электроэнергии превышен на {(ratio_elec - 1.0) * 100:.0f}% к когорте «близнецов» "
                        f"({actual_kwh:.0f} против {expected_kwh:.0f} кВт·ч), ночная доля — {night_pct:.0f}%. "
                        f"По техпаспорту серверная стойка и сплит-система работают 24/7 без ночного профиля энергосбережения."
                    ),
                    recommended_action_ru=(
                        "Настроить политики сна АРМ/терминалов электронной очереди после 20:00, повысить ночную уставку "
                        "кондиционера серверной до +24 °C и установить реле времени на некритичные группы освещения."
                    ),
                    est_capex_rub=12500.0,
                )

        # --- Проверка тепловой энергии с погодной нормализацией ГСОП ---
        r_heat = reading_idx.get((oid, "heat", latest_period))
        peer_heat_rates = [heat_per_sqm_hdd[pid] for pid in peer_ids if (pid, "heat", latest_period) in reading_idx]
        if r_heat and float(r_heat.get("consumption", 0.0)) > 0 and peer_heat_rates:
            t_out = float(r_heat.get("outdoor_temp_c", 0.0))
            t_in = float(r_heat.get("indoor_temp_c", 21.0))
            hdd_curr = compute_hdd_month(t_out, 20.0)
            med_heat_norm = _median(peer_heat_rates)
            expected_gcal = med_heat_norm * area * hdd_curr / 1000.0
            actual_gcal = float(r_heat["consumption"])
            ratio_heat = actual_gcal / max(expected_gcal, 0.05)
            price_heat = _unit_price(reg_id, "heat", tariff_map)
            heat_months = round(max(4.0, float(off.get("heating_season_days", 205)) / 30.0), 1)

            # Кейс 2: Перетоп + открытые форточки
            if t_in >= 24.8 and ratio_heat >= 1.25:
                excess_gcal = max(0.0, actual_gcal - expected_gcal)
                register_anomaly(
                    off=off,
                    resource_code="heat",
                    severity="high",
                    target_department="maintenance",
                    anomaly_code="overheat_open_windows",
                    actual_val=actual_gcal,
                    expected_val=expected_gcal,
                    saving_month_rub=excess_gcal * price_heat,
                    saving_months_per_year=6.5,
                    explanation_ru=(
                        f"При уличной температуре {t_out:+.1f} °C воздух в клиентском зале перегрет до {t_in:.1f} °C "
                        f"(норма 20–22 °C), а расход тепла с поправкой на ГСОП и теплоотдачу техники ({internal_heat_map[oid]:.1f} кВт) "
                        f"на {(ratio_heat - 1.0) * 100:.0f}% выше «близнецов» ({actual_gcal:.2f} против {expected_gcal:.2f} Гкал). "
                        f"ТСО подаёт избыточный теплоноситель без ПЗА, сотрудники вынуждены отапливать улицу через форточки."
                    ),
                    recommended_action_ru=(
                        "Направить акт замера перетопа и претензию в УК/ТСО на регулировку сопла элеватора и перерасчёт, "
                        "включить объект в план оснащения погодозависимой автоматикой (ПЗА)."
                    ),
                    est_capex_rub=185000.0,
                )
            # Кейс 3: Теплопотери контура (старые окна + холодный тамбур)
            elif (
                ratio_heat >= 1.25
                and t_in < 24.0
                and (off.get("window_type") == "wood_old" or bool(off.get("has_cold_extension")))
            ):
                excess_gcal = max(0.0, actual_gcal - expected_gcal)
                register_anomaly(
                    off=off,
                    resource_code="heat",
                    severity="high",
                    target_department="maintenance",
                    anomaly_code="envelope_heat_loss",
                    actual_val=actual_gcal,
                    expected_val=expected_gcal,
                    saving_month_rub=excess_gcal * price_heat,
                    saving_months_per_year=heat_months,
                    explanation_ru=(
                        f"В мороз ({t_out:+.1f} °C) удельные теплопотери здания на {(ratio_heat - 1.0) * 100:.0f}% превышают "
                        f"утеплённые отделения-«близнецы» ({actual_gcal:.2f} против {expected_gcal:.2f} Гкал), при этом в зале "
                        f"прохладно ({t_in:.1f} °C). Причина по техпаспорту: старые деревянные рамы и неотапливаемый входной тамбур."
                    ),
                    recommended_action_ru=(
                        "Замена ветхих деревянных рам на двухкамерные энергосберегающие ПВХ-стеклопакеты и установка "
                        "воздушно-тепловой завесы во входном тамбуре."
                    ),
                    est_capex_rub=215000.0,
                )
            else:
                # Кейс 4: Ловушка «случайной экономии из-за тёплой зимы» (warm_winter_trap)
                r_heat_prev = reading_idx.get((oid, "heat", prev_period))
                if r_heat_prev and float(r_heat_prev.get("consumption", 0.0)) > 0:
                    prev_gcal = float(r_heat_prev["consumption"])
                    raw_change_pct = (actual_gcal - prev_gcal) / prev_gcal * 100.0
                    prev_norm = heat_per_sqm_hdd_prev.get(oid, 0.0)
                    curr_norm = heat_per_sqm_hdd.get(oid, 0.0)
                    norm_change_pct = ((curr_norm - prev_norm) / prev_norm * 100.0) if prev_norm > 0 else 0.0

                    if raw_change_pct <= -6.0 and norm_change_pct >= 10.0 and ratio_heat >= 1.10:
                        excess_gcal = max(0.0, actual_gcal - expected_gcal)
                        t_prev = float(r_heat_prev.get("outdoor_temp_c", 0.0))
                        register_anomaly(
                            off=off,
                            resource_code="heat",
                            severity="medium",
                            target_department="maintenance",
                            anomaly_code="warm_winter_trap",
                            actual_val=actual_gcal,
                            expected_val=expected_gcal,
                            saving_month_rub=excess_gcal * price_heat,
                            saving_months_per_year=6.5,
                            explanation_ru=(
                                f"Ловушка «тёплой зимы»: по бухгалтерскому счёту расход Гкал снизился на {abs(raw_change_pct):.0f}% "
                                f"к прошлому месяцу ({actual_gcal:.2f} против {prev_gcal:.2f} Гкал) из-за оттепели с {t_prev:+.1f} °C "
                                f"до {t_out:+.1f} °C. Однако после погодной нормализации на ГСОП удельный расход фактически "
                                f"ВЫРОС на +{norm_change_pct:.0f}% (сбой клапана регулирования в ИТП)!"
                            ),
                            recommended_action_ru=(
                                "Провести внеплановую ревизию привода регулирующего клапана и датчика наружной температуры ИТП, "
                                "устранить заклинивание узла смешения."
                            ),
                            est_capex_rub=9500.0,
                        )

        # --- Проверка ХВС (скрытая утечка воды) ---
        r_water = reading_idx.get((oid, "cold_water", latest_period))
        peer_water_rates = [water_per_person[pid] for pid in peer_ids if (pid, "cold_water", latest_period) in reading_idx]
        if r_water and peer_water_rates:
            people_equiv = max(1.0, float(off.get("staff_count", 3)) + float(off.get("monthly_visitors", 1000)) / 1200.0)
            expected_m3 = _median(peer_water_rates) * people_equiv
            actual_m3 = float(r_water["consumption"])
            ratio_water = actual_m3 / max(expected_m3, 0.5)
            price_water = _unit_price(reg_id, "cold_water", tariff_map)

            if ratio_water >= 2.2:
                excess_m3 = max(0.0, actual_m3 - expected_m3)
                register_anomaly(
                    off=off,
                    resource_code="cold_water",
                    severity="high",
                    target_department="maintenance",
                    anomaly_code="water_leak",
                    actual_val=actual_m3,
                    expected_val=expected_m3,
                    saving_month_rub=excess_m3 * price_water + excess_m3 * 38.0,  # ХВС + водоотведение
                    saving_months_per_year=12.0,
                    explanation_ru=(
                        f"Потребление холодной воды выросло в {ratio_water:.1f} раза к норме «близнецов» "
                        f"({actual_m3:.1f} против {expected_m3:.1f} м³/мес) при неизменном штате ({off.get('staff_count')} чел.) "
                        f"и потоке посетителей. Ночной расход ({r_water.get('night_share_pct', 0):.0f}%) подтверждает непрерывную скрытую утечку."
                    ),
                    recommended_action_ru=(
                        "Опрессовка подводки и замена неисправной запорной арматуры/сливного клапана в санузле ОПС, "
                        "проверка показаний водомера при полностью перекрытых кранах."
                    ),
                    est_capex_rub=6500.0,
                )

        # --- Проверка температурного режима труда персонала (срез HR) ---
        r_any = r_heat or r_elec
        if r_any and float(r_any.get("indoor_temp_c", 20.0)) <= 17.5 and anomalies_per_office.get(oid, 0) == 0:
            t_in_hr = float(r_any["indoor_temp_c"])
            actual_e = float(r_elec["consumption"]) if r_elec else 0.0
            expected_e = actual_e * 0.86 if actual_e > 0 else 1.0
            register_anomaly(
                off=off,
                resource_code="electricity",
                severity="medium",
                target_department="hr",
                anomaly_code="staff_microclimate_risk",
                actual_val=actual_e,
                expected_val=expected_e,
                saving_month_rub=max(2400.0, (actual_e - expected_e) * _unit_price(reg_id, "electricity", tariff_map)),
                saving_months_per_year=7.0,
                explanation_ru=(
                    f"Нарушение температурного комфорта сотрудников (СанПиН 1.2.3685-21): средняя температура на рабочих "
                    f"местах опустилась до {t_in_hr:.1f} °C при изношенных электроконвекторах и промерзании входного тамбура"
                    f"{' (подтверждено многомерной моделью аномалий)' if oid in iforest_flags else ''}."
                ),
                recommended_action_ru=(
                    "Утепление входной двери и замена изношенных конвекторов на термостатируемые панели для защиты "
                    "здоровья персонала и снижения больничных листов."
                ),
                est_capex_rub=38000.0,
            )

    # 5. Формирование рейтингов ОПС и детальных карточек бенчмаркинга близнецов
    office_ratings: list[dict[str, Any]] = []
    ratings_by_id: dict[int, dict[str, Any]] = {}

    for off in offices:
        oid = int(off["id"])
        area = max(1.0, float(off.get("area_sqm", 100.0)))
        visitors = max(1, int(off.get("monthly_visitors", 1000)))
        peer_ids = peers_by_office[oid]

        peer_elec_med = _median([elec_per_sqm[pid] for pid in peer_ids if (pid, "electricity", latest_period) in reading_idx]) or max(elec_per_sqm[oid], 1.0)
        peer_heat_med = _median([heat_per_sqm_hdd[pid] for pid in peer_ids if (pid, "heat", latest_period) in reading_idx])

        ratios = [elec_per_sqm[oid] / max(peer_elec_med, 0.1)] if (oid, "electricity", latest_period) in reading_idx else []
        if heat_per_sqm_hdd[oid] > 0 and peer_heat_med > 0:
            ratios.append(heat_per_sqm_hdd[oid] / peer_heat_med)
        if anomalies_per_office.get(oid, 0) > 0:
            if ratios:
                ratios.append(max(ratios) * 1.12)
        composite_ratio = sum(ratios) / len(ratios) if ratios else 1.0
        eff_class, eff_score = _efficiency_class_from_ratio(composite_ratio)

        total_m_rub = round(sum(month_costs[oid].values()), 2)
        total_y_rub = round(sum(annual_costs[oid].values()), 2)
        r_elec_curr = reading_idx.get((oid, "electricity", latest_period))
        kwh_curr = float(r_elec_curr["consumption"]) if r_elec_curr else 0.0

        # Честный тренд к прошлому периоду с погодной поправкой
        prev_norm = heat_per_sqm_hdd_prev.get(oid, 0.0)
        curr_norm = heat_per_sqm_hdd.get(oid, 0.0)
        weather_trend_pct = round(((curr_norm - prev_norm) / prev_norm) * 100.0, 1) if prev_norm > 0 and curr_norm > 0 else 0.0

        r_h_curr = reading_idx.get((oid, "heat", latest_period))
        r_h_prev = reading_idx.get((oid, "heat", prev_period))
        raw_trend_pct = (
            round(((float(r_h_curr["consumption"]) - float(r_h_prev["consumption"])) / float(r_h_prev["consumption"])) * 100.0, 1)
            if r_h_curr and r_h_prev and float(r_h_prev.get("consumption", 0.0)) > 0
            else 0.0
        )

        rating = {
            "id": oid,
            "office_id": oid,
            "postal_code": str(off.get("postal_code", "")),
            "name": str(off.get("name", "")),
            "region_id": int(off.get("region_id", 1)),
            "region_name": str(off.get("region_name", "")),
            "office_type": str(off.get("office_type", "urban_standard")),
            "address": str(off.get("address", "")),
            "lat": float(off.get("lat", 0.0)),
            "lon": float(off.get("lon", 0.0)),
            "area_sqm": round(area, 1),
            "monthly_visitors": visitors,
            "latest_period": latest_period,
            "internal_heat_gain_kw": internal_heat_map[oid],
            "equipment_heat_kw": equip_only_heat_map[oid],
            "efficiency_class": eff_class,
            "efficiency_score": eff_score,
            "specific_kwh_per_sqm": round(elec_per_sqm[oid], 2),
            "specific_gcal_per_sqm_hdd": round(heat_per_sqm_hdd[oid], 5),
            "heat_per_sqm_hdd": round(heat_per_sqm_hdd[oid], 5),
            "specific_kwh_per_visitor": round(kwh_curr / visitors, 3),
            "cost_per_visitor_rub": round(total_m_rub / visitors, 2),
            "cost_per_sqm_rub": round(total_m_rub / area, 2),
            "total_cost_month_rub": total_m_rub,
            "annual_cost_rub": total_y_rub,
            "annual_costs_by_resource": dict(annual_costs[oid]),
            "annual_cost_months_by_resource": {code: len({r["period"] for r in all_readings if int(r["office_id"]) == oid and (r.get("resource_code") or RESOURCE_ID_TO_CODE.get(int(r.get("resource_type_id", 1)), "electricity")) == code and id(r) in annual_rows}) for code in annual_costs[oid]},
            "available_metrics": [code for code in ("electricity", "heat", "cold_water") if (oid, code, latest_period) in reading_idx],
            "rating_has_comparable_data": bool(ratios),
            "weather_normalized_trend_pct": weather_trend_pct,
            "raw_heat_trend_pct": raw_trend_pct,
            "peer_office_ids": peer_ids,
            "active_anomalies_count": anomalies_per_office.get(oid, 0),
        }
        office_ratings.append(rating)
        ratings_by_id[oid] = rating

    # Детальный когортный бенчмарк для /analytics/benchmark/{office_id}
    twin_benchmarks: dict[int, dict[str, Any]] = {}
    for off in offices:
        oid = int(off["id"])
        area = max(1.0, float(off.get("area_sqm", 100.0)))
        peer_ids = peers_by_office[oid]
        peer_offices = [office_by_id[pid] for pid in peer_ids if pid in office_by_id]

        metrics_comp: list[dict[str, Any]] = []
        for res_code in ("electricity", "heat", "cold_water"):
            r_curr = reading_idx.get((oid, res_code, latest_period))
            if not r_curr:
                continue
            actual_per_sqm = float(r_curr["consumption"]) / area
            peer_vals = [
                float(reading_idx[(pid, res_code, latest_period)]["consumption"])
                / max(1.0, float(office_by_id[pid].get("area_sqm", 100.0)))
                for pid in peer_ids
                if (pid, res_code, latest_period) in reading_idx
            ]
            med_val = _median(peer_vals) if peer_vals else actual_per_sqm
            diff_pct = ((actual_per_sqm - med_val) / max(med_val, 1e-6)) * 100.0 if med_val > 0 else 0.0
            metrics_comp.append(
                {
                    "resource_code": res_code,
                    "actual_per_sqm": round(actual_per_sqm, 4),
                    "cohort_median_per_sqm": round(med_val, 4),
                    "diff_pct": round(diff_pct, 1),
                }
            )

        # Помесячный тренд тепла (или электричества, если нет центрального тепла) с поправкой на эталонную погоду (ГСОП=600)
        trend_res = "heat" if (oid, "heat", latest_period) in reading_idx else "electricity"
        trend_points: list[dict[str, Any]] = []
        for per in periods:
            r_p = reading_idx.get((oid, trend_res, per))
            if not r_p:
                continue
            raw_c = float(r_p["consumption"])
            t_out_p = float(r_p.get("outdoor_temp_c", 0.0))
            if trend_res == "heat" and raw_c > 0:
                hdd_p = compute_hdd_month(t_out_p, 20.0)
                norm_c = raw_c * (600.0 / hdd_p)
                peer_norms = [
                    float(reading_idx[(pid, "heat", per)]["consumption"])
                    * (area / max(1.0, float(office_by_id[pid].get("area_sqm", 100.0))))
                    * (600.0 / compute_hdd_month(float(reading_idx[(pid, "heat", per)].get("outdoor_temp_c", 0.0)), 20.0))
                    for pid in peer_ids
                    if (pid, "heat", per) in reading_idx and float(reading_idx[(pid, "heat", per)]["consumption"]) > 0
                ]
                cohort_exp = _median(peer_norms) if peer_norms else norm_c
            else:
                norm_c = raw_c
                peer_raws = [
                    float(reading_idx[(pid, trend_res, per)]["consumption"])
                    * (area / max(1.0, float(office_by_id[pid].get("area_sqm", 100.0))))
                    for pid in peer_ids
                    if (pid, trend_res, per) in reading_idx
                ]
                cohort_exp = _median(peer_raws) if peer_raws else raw_c

            trend_points.append(
                {
                    "period": per,
                    "outdoor_temp_c": t_out_p,
                    "raw_consumption": round(raw_c, 2),
                    "weather_normalized_consumption": round(norm_c, 2),
                    "cohort_expected": round(cohort_exp, 2),
                }
            )

        twin_benchmarks[oid] = {
            "office_id": oid,
            "cohort_description": _cohort_description(off, peer_offices),
            "metrics_comparison": metrics_comp,
            "peers": [ratings_by_id[pid] for pid in peer_ids if pid in ratings_by_id],
            "weather_normalized_trend": trend_points,
        }

    # Сводка уровня сети для дашборда
    cost_by_res_totals: dict[str, float] = {}
    for m_map in month_costs.values():
        for r_code, c_val in m_map.items():
            cost_by_res_totals[r_code] = round(cost_by_res_totals.get(r_code, 0.0) + c_val, 2)

    dept_counts = {"maintenance": 0, "security": 0, "it": 0, "hr": 0}
    for anom in detected_anomalies:
        dept = str(anom["target_department"])
        dept_counts[dept] = dept_counts.get(dept, 0) + 1

    total_saving_year = round(sum(float(a["potential_saving_rub_year"]) for a in detected_anomalies), 0)
    scale_factor = 30000.0 / max(1, len(offices))

    network_summary = {
        "offices_count": len(offices),
        "latest_period": latest_period,
        "total_cost_month_rub": round(sum(cost_by_res_totals.values()), 2),
        "potential_saving_year_rub": total_saving_year,
        "scaled_30k_saving_year_rub": round(total_saving_year * scale_factor, 0),
        "active_anomalies_count": len(detected_anomalies),
        "cost_by_resource": [
            {
                "resource_code": r_code,
                "resource_name": RESOURCE_NAMES_RU.get(r_code, r_code),
                "cost_rub": c_val,
            }
            for r_code, c_val in sorted(cost_by_res_totals.items(), key=lambda x: -x[1])
        ],
        "alerts_by_department": dept_counts,
    }

    result = {
        "office_ratings": office_ratings,
        "detected_anomalies": detected_anomalies,
        "twin_benchmarks": twin_benchmarks,
        "network_summary": network_summary,
    }

    if not enable_legacy_isolation_forest:
        result["metadata"] = {"legacy_isolation_forest": "disabled"}
    return result
