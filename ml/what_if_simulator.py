"""Сценарный симулятор «Что если» (What-If) для оценки CAPEX, экономии в ₽ и масштабирования на 30 000 ОПС.

Поддерживает все 5 энергосервисных мер из docs/ml-spec.md с учётом мультипликативного
взаимодействия мер (без завышения суммарного процента экономии при совместном выборе).
"""

from __future__ import annotations

from typing import Any

MEASURE_CATALOG: dict[str, dict[str, Any]] = {
    "led_upgrade": {
        "title": "Модернизация освещения на LED + датчики присутствия в подсобных зонах",
        "target_group": "electricity",
        "description_ru": "Замена люминесцентных светильников ЛПО 4x18 на светодиодные панели (экономия ~50% на освещении).",
    },
    "weather_automation": {
        "title": "Установка погодозависимой автоматики (ПЗА) на узлах теплоснабжения",
        "target_group": "heating",
        "description_ru": "Автоматическое снижение подачи тепла в оттепели и нерабочие часы (экономия 15–22% Гкал/газа).",
    },
    "window_replacement": {
        "title": "Замена старых деревянных рам на энергосберегающие ПВХ-стеклопакеты",
        "target_group": "heating",
        "description_ru": "Устранение инфильтрации холодного воздуха в зданиях со старым остеклением (экономия 14–18% тепла).",
    },
    "thermal_curtain": {
        "title": "Монтаж и автоматизация воздушно-тепловых завес входных тамбуров",
        "target_group": "heating",
        "description_ru": "Отсечка холодного воздуха при высоком клиентском потоке и наличии неотапливаемых пристроек.",
    },
    "night_power_policy": {
        "title": "Ночной энергосберегающий режим ИТ-стоек, АРМ и мастер-выключатель ОПС",
        "target_group": "electricity",
        "description_ru": "Автоотключение дежурных потребителей после закрытия ОПС и ночной эко-режим серверных кондиционеров.",
    },
}


def _estimate_default_annual_costs(office: dict[str, Any]) -> dict[str, float]:
    """Резервная оценка годовых затрат по паспорту, если annual_costs_by_office не передан явно."""
    if isinstance(office.get("annual_costs_by_resource"), dict):
        return {str(k): float(v) for k, v in office["annual_costs_by_resource"].items()}
    area = float(office.get("area_sqm", 130.0))
    hs = str(office.get("heating_source", "central_tso"))
    elec = area * 1120.0
    costs = {"electricity": elec, "cold_water": area * 65.0}
    if hs == "central_tso":
        costs["heat"] = area * 1280.0
        costs["hot_water"] = area * 110.0
    elif hs == "own_gas_boiler":
        costs["gas"] = area * 620.0
    else:
        costs["electricity"] = elec + area * 950.0
    return costs


def _measure_office_effect(
    measure_code: str,
    office: dict[str, Any],
    costs: dict[str, float],
) -> tuple[float, dict[str, float]]:
    """Возвращает (capex_rub, {resource_code: fraction_saved}) для одного ОПС и одной меры."""
    area = max(35.0, float(office.get("area_sqm", 130.0)))
    hs = str(office.get("heating_source", "central_tso"))
    win = str(office.get("window_type", "pvc_single"))
    has_pza = bool(office.get("has_weather_automation", False))
    has_ext = bool(office.get("has_cold_extension", False))
    visitors = int(office.get("monthly_visitors", 3000))

    heat_res = "heat" if hs == "central_tso" else ("gas" if hs == "own_gas_boiler" else "electricity")
    has_heating_bill = costs.get(heat_res, 0.0) > 0

    if measure_code == "led_upgrade":
        # Если в отделении нет ПЗА и энергоокон, там стоят старые ЛПО (~32% света -> 50% экономии = 16% чека ЭЭ)
        has_old_lighting = not has_pza and win != "pvc_energy"
        frac = 0.165 if has_old_lighting else 0.055
        capex = area * (410.0 if has_old_lighting else 160.0)
        return capex, {"electricity": frac}

    if measure_code == "weather_automation":
        if has_pza or not has_heating_bill or hs == "electric_heating":
            return 0.0, {}
        frac = 0.195 if hs == "central_tso" else 0.155
        capex = 155000.0 + area * 240.0
        return capex, {heat_res: frac}

    if measure_code == "window_replacement":
        if not has_heating_bill:
            return 0.0, {}
        if win == "wood_old":
            frac = 0.165 if heat_res != "electricity" else 0.12
            capex = area * 1350.0
            return capex, {heat_res: frac}
        if win == "pvc_single" and int(office.get("region_id", 2)) == 1:
            return area * 920.0, {heat_res: 0.07}
        return 0.0, {}

    if measure_code == "thermal_curtain":
        if not has_heating_bill:
            return 0.0, {}
        if has_ext or visitors >= 3200:
            frac = 0.115 if has_ext else 0.075
            if heat_res == "electricity":
                frac *= 0.65
            capex = 64000.0 if area > 300.0 else 46000.0
            return capex, {heat_res: frac}
        return 0.0, {}

    if measure_code == "night_power_policy":
        frac = 0.125 if area >= 110.0 else 0.085
        capex = 14500.0 if area <= 300.0 else 26000.0
        return capex, {"electricity": frac}

    return 0.0, {}


def _payback_months(capex: float | None, annual_savings: float | None) -> float | None:
    """None means the payback is unknown or there is no positive saving."""
    import math
    if capex is None or annual_savings is None or not math.isfinite(capex) or not math.isfinite(annual_savings) or capex < 0 or annual_savings <= 0:
        return None
    return round(capex / annual_savings * 12, 1)


def simulate_measures(
    offices: list[dict[str, Any]],
    annual_costs_by_office: dict[int, dict[str, float]] | list[str] | None = None,
    measure_codes: list[str] | int | None = None,
    scale_to_network_size: int | None = 30000,
) -> dict[str, Any]:
    """Моделирует экономический эффект выбранного пакета энергосервисных мер.

    Поддерживает обе сигнатуры:
      1) simulate_measures(offices, annual_costs_by_office, measure_codes, scale_to_network_size=30000)
      2) simulate_measures(offices, measure_codes, scale_to_network_size=30000)
    """
    if isinstance(annual_costs_by_office, list):
        if isinstance(measure_codes, int):
            scale_to_network_size = measure_codes
        selected_codes = [str(c) for c in annual_costs_by_office]
        costs_lookup: dict[int, dict[str, float]] = {}
    else:
        costs_lookup = {
            int(oid): {str(rk): float(rv) for rk, rv in rmap.items()}
            for oid, rmap in (annual_costs_by_office or {}).items()
        }
        selected_codes = [str(c) for c in (measure_codes if isinstance(measure_codes, list) else [])]

    # Убираем дубликаты с сохранением порядка и фильтруем поддерживаемые коды
    seen: set[str] = set()
    valid_codes: list[str] = []
    for code in selected_codes:
        if code in MEASURE_CATALOG and code not in seen:
            seen.add(code)
            valid_codes.append(code)

    measure_capex: dict[str, float] = {c: 0.0 for c in valid_codes}
    measure_saving: dict[str, float] = {c: 0.0 for c in valid_codes}
    measure_offices_cnt: dict[str, int] = {c: 0 for c in valid_codes}
    savings_by_resource: dict[str, float] = {}

    for off in offices:
        oid = int(off["id"])
        off_costs = (
            costs_lookup[oid]
            if (isinstance(annual_costs_by_office, dict) and oid in costs_lookup)
            else _estimate_default_annual_costs(off)
        )

        # Собираем индивидуальные доли экономии по ресурсам для мультипликативной свёртки
        per_res_fracs: dict[str, list[tuple[str, float]]] = {}
        for code in valid_codes:
            capex, res_fracs = _measure_office_effect(code, off, off_costs)
            if capex <= 0.0 and not res_fracs:
                continue
            measure_capex[code] += capex
            measure_offices_cnt[code] += 1
            for r_code, frac in res_fracs.items():
                if frac > 0.0:
                    per_res_fracs.setdefault(r_code, []).append((code, frac))

        for r_code, code_frac_list in per_res_fracs.items():
            base_cost = float(off_costs.get(r_code, 0.0))
            if base_cost <= 0.0:
                continue
            rem = 1.0
            raw_sum = 0.0
            for _, frac in code_frac_list:
                rem *= 1.0 - min(0.65, frac)
                raw_sum += frac
            combined_frac = 1.0 - rem
            total_res_saving = base_cost * combined_frac
            savings_by_resource[r_code] = round(savings_by_resource.get(r_code, 0.0) + total_res_saving, 2)

            # Пропорционально распределяем совместную экономию между выбранными мерами
            for code, frac in code_frac_list:
                share = (frac / raw_sum) if raw_sum > 0 else 0.0
                measure_saving[code] += total_res_saving * share

    breakdown: list[dict[str, Any]] = []
    for code in valid_codes:
        m_cap = round(measure_capex[code], 0)
        m_sav = round(measure_saving[code], 0)
        m_payback = _payback_months(m_cap, m_sav)
        if m_payback is None:
            m_payback = 0.0  # Legacy backend requires float; see contract limitation.
        breakdown.append(
            {
                "measure_code": code,
                "measure_title": MEASURE_CATALOG[code]["title"],
                "applicable_offices_count": measure_offices_cnt[code],
                "capex_rub": m_cap,
                "annual_saving_rub": m_sav,
                "payback_months": m_payback,
                "description_ru": MEASURE_CATALOG[code]["description_ru"],
            }
        )

    total_capex = round(sum(item["capex_rub"] for item in breakdown), 0)
    annual_saving = round(sum(item["annual_saving_rub"] for item in breakdown), 0)
    payback_months = _payback_months(total_capex, annual_saving)
    if payback_months is None:
        payback_months = 0.0  # Legacy backend requires float.

    offices_count = len(offices)
    scale_ratio = (float(scale_to_network_size) / offices_count) if (scale_to_network_size and offices_count > 0) else 0.0
    scaled_saving = round(annual_saving * scale_ratio, 0) if scale_ratio > 0 else 0.0
    scaled_capex = round(total_capex * scale_ratio, 0) if scale_ratio > 0 else 0.0

    return {
        "selected_offices_count": offices_count,
        "total_capex_rub": total_capex,
        "capex_rub": total_capex,
        "annual_saving_rub": annual_saving,
        "payback_months": payback_months,
        "savings_by_resource_rub": {k: round(v, 0) for k, v in savings_by_resource.items()},
        "breakdown": breakdown,
        "scaled_network_size": scale_to_network_size,
        "scaled_capex_rub": scaled_capex,
        "scaled_annual_saving_rub": scaled_saving,
    }
