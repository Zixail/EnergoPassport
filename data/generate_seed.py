"""Детерминированный генератор синтетического демо-мира сети ОПС (Трек 3).

Генерирует:
- 4 климатических региона РФ (Мурманская обл., СПб и ЛО, Москва и МО, Краснодарский край / Сочи)
  с помесячной температурой за 12 месяцев (2025-12 .. 2026-11);
- 5 базовых видов ресурсов, региональные тарифы и настраиваемые справочники (No-Code);
- 30 отделений почтовой связи (по 7–8 на регион, включая чистые когорты «близнецов» ~130 м²)
  с цифровыми техпаспортами, вымышленными ФИО («(синтетические данные)»), оборудованием и счётчиками;
- помесячные показания счётчиков по физически осмысленной теплотехнической модели и 6 эталонных
  кейсов аномалий из docs/ml-spec.md (+ кейс микроклимата для HR);
- журнал эксплуатационных задач (уборки, плановое ТО, поверки приборов учёта, ремонты).

Запуск из корня проекта:
    python -m data.generate_seed
"""

from __future__ import annotations

import argparse
import json
import math
import re
import random
import sys
from typing import Any

PERIODS: list[str] = [
    "2025-12",
    "2026-01",
    "2026-02",
    "2026-03",
    "2026-04",
    "2026-05",
    "2026-06",
    "2026-07",
    "2026-08",
    "2026-09",
    "2026-10",
    "2026-11",
]

REGIONS_SPEC: list[dict[str, Any]] = [
    {
        "id": 1,
        "code": "RU-MUR",
        "name": "Мурманская область",
        "climate_zone": "north",
        "base_indoor_temp_c": 20.0,
        "heating_season_days": 250,
        "monthly_temps_c": {
            "2025-12": -12.4,
            "2026-01": -17.8,
            "2026-02": -15.1,
            "2026-03": -8.2,
            "2026-04": -2.1,
            "2026-05": 3.8,
            "2026-06": 10.2,
            "2026-07": 14.3,
            "2026-08": 12.0,
            "2026-09": 6.8,
            "2026-10": -1.5,
            "2026-11": -9.5,
        },
    },
    {
        "id": 2,
        "code": "RU-SPE",
        "name": "г. Санкт-Петербург и ЛО",
        "climate_zone": "temperate",
        "base_indoor_temp_c": 20.0,
        "heating_season_days": 210,
        "monthly_temps_c": {
            "2025-12": -4.6,
            "2026-01": -7.8,
            "2026-02": -6.1,
            "2026-03": -1.4,
            "2026-04": 5.2,
            "2026-05": 11.9,
            "2026-06": 16.6,
            "2026-07": 19.4,
            "2026-08": 17.8,
            "2026-09": 12.2,
            "2026-10": 5.4,
            "2026-11": -0.8,
        },
    },
    {
        "id": 3,
        "code": "RU-MOW",
        "name": "г. Москва и МО",
        "climate_zone": "continental",
        "base_indoor_temp_c": 20.0,
        "heating_season_days": 205,
        # Раннее похолодание в октябре (-3.5 °C) и ноябрьская атлантическая оттепель (+2.0 °C)
        # наглядно демонстрируют кейс warm_winter_trap («ловушка тёплой зимы»).
        "monthly_temps_c": {
            "2025-12": -5.8,
            "2026-01": -9.4,
            "2026-02": -7.2,
            "2026-03": -1.1,
            "2026-04": 6.9,
            "2026-05": 13.8,
            "2026-06": 18.1,
            "2026-07": 20.6,
            "2026-08": 18.9,
            "2026-09": 12.4,
            "2026-10": -3.5,
            "2026-11": 2.0,
        },
    },
    {
        "id": 4,
        "code": "RU-KDA",
        "name": "Краснодарский край / г. Сочи",
        "climate_zone": "south",
        "base_indoor_temp_c": 20.0,
        "heating_season_days": 115,
        "monthly_temps_c": {
            "2025-12": 7.6,
            "2026-01": 6.1,
            "2026-02": 6.7,
            "2026-03": 9.5,
            "2026-04": 13.9,
            "2026-05": 18.5,
            "2026-06": 23.4,
            "2026-07": 26.6,
            "2026-08": 27.1,
            "2026-09": 21.6,
            "2026-10": 16.0,
            "2026-11": 10.2,
        },
    },
]

RESOURCE_TYPES: list[dict[str, Any]] = [
    {"id": 1, "code": "electricity", "name": "Электроэнергия", "unit": "кВт·ч", "is_custom": False},
    {"id": 2, "code": "heat", "name": "Тепловая энергия (отопление)", "unit": "Гкал", "is_custom": False},
    {"id": 3, "code": "cold_water", "name": "Холодное водоснабжение (ХВС)", "unit": "м³", "is_custom": False},
    {"id": 4, "code": "hot_water", "name": "Горячее водоснабжение (ГВС)", "unit": "м³", "is_custom": False},
    {"id": 5, "code": "gas", "name": "Природный газ", "unit": "м³", "is_custom": False},
]

# Региональные коммерческие тарифы для юрлиц (₽ за ед. измерения)
REGIONAL_TARIFF_PRICES: dict[str, dict[str, tuple[float, float | None]]] = {
    "RU-MUR": {
        "electricity": (6.90, 4.40),
        "heat": (3420.0, None),
        "cold_water": (52.0, None),
        "hot_water": (245.0, None),
        "gas": (9.80, None),
    },
    "RU-SPE": {
        "electricity": (8.20, 5.10),
        "heat": (2580.0, None),
        "cold_water": (48.5, None),
        "hot_water": (218.0, None),
        "gas": (8.90, None),
    },
    "RU-MOW": {
        "electricity": (8.75, 5.45),
        "heat": (2940.0, None),
        "cold_water": (56.8, None),
        "hot_water": (256.0, None),
        "gas": (8.60, None),
    },
    "RU-KDA": {
        "electricity": (9.10, 5.80),
        "heat": (2790.0, None),
        "cold_water": (61.0, None),
        "hot_water": (248.0, None),
        "gas": (8.40, None),
    },
}

SYNTHETIC_MANAGERS: list[str] = [
    "Соколова Е.В. (синтетические данные)",
    "Морозов А.Н. (синтетические данные)",
    "Кузнецова О.С. (синтетические данные)",
    "Белов Д.И. (синтетические данные)",
    "Орлова Т.П. (синтетические данные)",
    "Громов И.К. (синтетические данные)",
    "Волкова Н.А. (синтетические данные)",
    "Зайцев П.В. (синтетические данные)",
    "Лебедева М.Р. (синтетические данные)",
    "Новиков С.Ю. (синтетические данные)",
]

WALL_FACTORS: dict[str, float] = {
    "monolith": 0.90,
    "brick": 1.00,
    "panel": 1.05,
    "wood": 1.16,
}

WINDOW_FACTORS: dict[str, float] = {
    "pvc_energy": 0.91,
    "pvc_single": 1.00,
    "wood_old": 1.23,
}


def _build_dictionaries() -> list[dict[str, Any]]:
    raw_items = [
        ("office_type", "mkd_builtin", "Встроенное в МКД отделение"),
        ("office_type", "urban_standard", "Городское типовое ОПС"),
        ("office_type", "standalone", "Отдельно стоящее здание ОПС"),
        ("office_type", "sorting_hub", "Магистральный / сортировочный узел"),
        ("office_type", "rural", "Сельское отделение связи"),
        ("wall_material", "brick", "Кирпичная кладка"),
        ("wall_material", "panel", "Железобетонная панель"),
        ("wall_material", "monolith", "Монолит-кирпич"),
        ("wall_material", "wood", "Деревянный брус"),
        ("window_type", "pvc_energy", "Энергосберегающий двухкамерный ПВХ"),
        ("window_type", "pvc_single", "Стандартный ПВХ-стеклопакет"),
        ("window_type", "wood_old", "Старые деревянные спаренные рамы"),
        ("heating_source", "central_tso", "Централизованное от ТСО"),
        ("heating_source", "own_gas_boiler", "Собственная газовая котельная"),
        ("heating_source", "electric_heating", "Электроотопление (конвекторы)"),
        ("equipment_category", "lighting", "Освещение зала и склада"),
        ("equipment_category", "it_server", "Серверное и сетевое оборудование"),
        ("equipment_category", "cash_desk", "Кассовые терминалы и АРМ"),
        ("equipment_category", "hvac", "Кондиционирование и вентиляция"),
        ("equipment_category", "thermal_curtain", "Воздушно-тепловые завесы"),
        ("equipment_category", "heater", "Электрообогреватели"),
        ("work_type", "cleaning", "Регламентная уборка помещений"),
        ("work_type", "maintenance", "Плановое ТО инженерных систем"),
        ("work_type", "verification", "Государственная поверка прибора учёта"),
        ("work_type", "repair", "Аварийно-восстановительный ремонт"),
    ]
    return [
        {
            "id": idx,
            "dict_group": group,
            "code": code,
            "label": label,
            "meta_json": {},
            "is_system": True,
        }
        for idx, (group, code, label) in enumerate(raw_items, start=1)
    ]


def _build_custom_field_defs() -> list[dict[str, Any]]:
    return [
        {
            "id": 1,
            "entity_type": "post_office",
            "field_key": "has_accessible_ramp",
            "field_label": "Наличие пандуса с подогревом",
            "field_type": "boolean",
            "is_required": False,
        },
        {
            "id": 2,
            "entity_type": "post_office",
            "field_key": "tso_contract_number",
            "field_label": "Номер договора теплоснабжения",
            "field_type": "text",
            "is_required": False,
        },
        {
            "id": 3,
            "entity_type": "equipment",
            "field_key": "install_year",
            "field_label": "Год ввода в эксплуатацию",
            "field_type": "number",
            "is_required": False,
        },
        {
            "id": 4,
            "entity_type": "maintenance_task",
            "field_key": "warranty_until",
            "field_label": "Гарантия на работы до",
            "field_type": "date",
            "is_required": False,
        },
    ]


def _build_office_blueprints() -> list[dict[str, Any]]:
    """Возвращает 30 шаблонов ОПС (по 7–8 на регион) с чистыми группами «близнецов» ~130 м²."""
    return [
        # === Регион 1: Мурманская область (RU-MUR, 7 ОПС) ===
        {
            "postal_code": "183038",
            "name": "ОПС № 183038 Мурманск-Центр",
            "region_id": 1,
            "office_type": "urban_standard",
            "address": "г. Мурманск, пр-кт Ленина, д. 72 (учебный адрес)",
            "lat": 68.9707,
            "lon": 33.0749,
            "area_sqm": 134.0,
            "ceiling_height_m": 3.1,
            "floors_total": 5,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "wood_old",
            "has_cold_extension": True,
            "heating_source": "central_tso",
            "has_weather_automation": False,
            "work_hours_per_week": 60.0,
            "staff_count": 5,
            "monthly_visitors": 3700,
            "anomaly_case": "envelope_heat_loss",
        },
        {
            "postal_code": "183001",
            "name": "ОПС № 183001 Мурманск-Порт",
            "region_id": 1,
            "office_type": "urban_standard",
            "address": "г. Мурманск, ул. Траловая, д. 14 (учебный адрес)",
            "lat": 68.9650,
            "lon": 33.0580,
            "area_sqm": 129.0,
            "ceiling_height_m": 3.0,
            "floors_total": 5,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_energy",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": True,
            "work_hours_per_week": 60.0,
            "staff_count": 5,
            "monthly_visitors": 3450,
        },
        {
            "postal_code": "183010",
            "name": "ОПС № 183010 Мурманск-Первомайское",
            "region_id": 1,
            "office_type": "mkd_builtin",
            "address": "г. Мурманск, пр-кт Кольский, д. 108 (учебный адрес)",
            "lat": 68.9182,
            "lon": 33.0954,
            "area_sqm": 132.0,
            "ceiling_height_m": 3.0,
            "floors_total": 9,
            "floor_num": 1,
            "wall_material": "panel",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": False,
            "work_hours_per_week": 60.0,
            "staff_count": 5,
            "monthly_visitors": 3600,
        },
        {
            "postal_code": "183025",
            "name": "ОПС № 183025 Мурманск-Октябрьское",
            "region_id": 1,
            "office_type": "mkd_builtin",
            "address": "г. Мурманск, ул. Полярные Зори, д. 31 (учебный адрес)",
            "lat": 68.9585,
            "lon": 33.0912,
            "area_sqm": 128.0,
            "ceiling_height_m": 3.0,
            "floors_total": 5,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": False,
            "work_hours_per_week": 60.0,
            "staff_count": 5,
            "monthly_visitors": 3300,
        },
        {
            "postal_code": "183032",
            "name": "ОПС № 183032 Мурманск-Ленинское",
            "region_id": 1,
            "office_type": "urban_standard",
            "address": "г. Мурманск, пр-кт Героев-Североморцев, д. 45 (учебный адрес)",
            "lat": 69.0040,
            "lon": 33.0885,
            "area_sqm": 136.0,
            "ceiling_height_m": 3.0,
            "floors_total": 5,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_energy",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": True,
            "work_hours_per_week": 60.0,
            "staff_count": 5,
            "monthly_visitors": 3800,
        },
        {
            "postal_code": "184209",
            "name": "ОПС № 184209 Апатиты-Главное",
            "region_id": 1,
            "office_type": "standalone",
            "address": "Мурманская обл., г. Апатиты, ул. Ферсмана, д. 22 (учебный адрес)",
            "lat": 67.5680,
            "lon": 33.4031,
            "area_sqm": 245.0,
            "ceiling_height_m": 3.3,
            "floors_total": 2,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": True,
            "work_hours_per_week": 66.0,
            "staff_count": 8,
            "monthly_visitors": 6900,
        },
        {
            "postal_code": "184010",
            "name": "ОПС № 184010 Сельское Заполярное",
            "region_id": 1,
            "office_type": "rural",
            "address": "Мурманская обл., с. Ловозеро, ул. Советская, д. 8 (учебный адрес)",
            "lat": 68.0053,
            "lon": 35.0156,
            "area_sqm": 52.0,
            "ceiling_height_m": 2.8,
            "floors_total": 1,
            "floor_num": 1,
            "wall_material": "wood",
            "window_type": "wood_old",
            "has_cold_extension": True,
            "heating_source": "electric_heating",
            "has_weather_automation": False,
            "work_hours_per_week": 42.0,
            "staff_count": 2,
            "monthly_visitors": 920,
            "anomaly_case": "staff_microclimate_risk",
        },
        # === Регион 2: г. Санкт-Петербург и ЛО (RU-SPE, 8 ОПС) ===
        {
            "postal_code": "190013",
            "name": "ОПС № 190013 Санкт-Петербург (Адмиралтейское)",
            "region_id": 2,
            "office_type": "mkd_builtin",
            "address": "г. Санкт-Петербург, ул. Рузовская, д. 18 (учебный адрес)",
            "lat": 59.9145,
            "lon": 30.3264,
            "area_sqm": 132.0,
            "ceiling_height_m": 3.2,
            "floors_total": 6,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": False,
            "work_hours_per_week": 60.0,
            "staff_count": 5,
            "monthly_visitors": 4100,
            "anomaly_case": "illegal_tap_mining",
        },
        {
            "postal_code": "190025",
            "name": "ОПС № 190025 Санкт-Петербург (Владимирское)",
            "region_id": 2,
            "office_type": "mkd_builtin",
            "address": "г. Санкт-Петербург, ул. Марата, д. 29 (учебный адрес)",
            "lat": 59.9268,
            "lon": 30.3541,
            "area_sqm": 129.0,
            "ceiling_height_m": 3.1,
            "floors_total": 5,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": False,
            "work_hours_per_week": 60.0,
            "staff_count": 5,
            "monthly_visitors": 3850,
            "anomaly_case": "water_leak",
        },
        {
            "postal_code": "190001",
            "name": "ОПС № 190001 Санкт-Петербург (Гороховая)",
            "region_id": 2,
            "office_type": "mkd_builtin",
            "address": "г. Санкт-Петербург, ул. Гороховая, д. 41 (учебный адрес)",
            "lat": 59.9284,
            "lon": 30.3219,
            "area_sqm": 130.0,
            "ceiling_height_m": 3.1,
            "floors_total": 5,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": False,
            "work_hours_per_week": 60.0,
            "staff_count": 5,
            "monthly_visitors": 3950,
        },
        {
            "postal_code": "195220",
            "name": "ОПС № 195220 Санкт-Петербург (Политехническое)",
            "region_id": 2,
            "office_type": "mkd_builtin",
            "address": "г. Санкт-Петербург, Гражданский пр-кт, д. 24 (учебный адрес)",
            "lat": 60.0062,
            "lon": 30.3887,
            "area_sqm": 135.0,
            "ceiling_height_m": 3.0,
            "floors_total": 9,
            "floor_num": 1,
            "wall_material": "panel",
            "window_type": "pvc_energy",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": True,
            "work_hours_per_week": 60.0,
            "staff_count": 5,
            "monthly_visitors": 4200,
        },
        {
            "postal_code": "196105",
            "name": "ОПС № 196105 Санкт-Петербург (Московское)",
            "region_id": 2,
            "office_type": "urban_standard",
            "address": "г. Санкт-Петербург, Московский пр-кт, д. 154 (учебный адрес)",
            "lat": 59.8794,
            "lon": 30.3192,
            "area_sqm": 133.0,
            "ceiling_height_m": 3.1,
            "floors_total": 7,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": False,
            "work_hours_per_week": 60.0,
            "staff_count": 5,
            "monthly_visitors": 4050,
        },
        {
            "postal_code": "197198",
            "name": "ОПС № 197198 Санкт-Петербург (Петроградское)",
            "region_id": 2,
            "office_type": "mkd_builtin",
            "address": "г. Санкт-Петербург, Большой пр-кт П.С., д. 52 (учебный адрес)",
            "lat": 59.9602,
            "lon": 30.3048,
            "area_sqm": 127.0,
            "ceiling_height_m": 3.2,
            "floors_total": 6,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_energy",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": True,
            "work_hours_per_week": 60.0,
            "staff_count": 5,
            "monthly_visitors": 3900,
        },
        {
            "postal_code": "190960",
            "name": "МСП № 190960 Санкт-Петербург Южный узел",
            "region_id": 2,
            "office_type": "sorting_hub",
            "address": "г. Санкт-Петербург, Софийская ул., д. 82 (учебный адрес)",
            "lat": 59.8351,
            "lon": 30.4275,
            "area_sqm": 680.0,
            "ceiling_height_m": 4.2,
            "floors_total": 2,
            "floor_num": 1,
            "wall_material": "monolith",
            "window_type": "pvc_energy",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": True,
            "work_hours_per_week": 84.0,
            "staff_count": 18,
            "monthly_visitors": 16500,
        },
        {
            "postal_code": "188640",
            "name": "ОПС № 188640 Всеволожск-Пригородное",
            "region_id": 2,
            "office_type": "rural",
            "address": "Ленинградская обл., Всеволожский р-н, п. Романовка, д. 11 (учебный адрес)",
            "lat": 60.0432,
            "lon": 30.7124,
            "area_sqm": 58.0,
            "ceiling_height_m": 2.9,
            "floors_total": 1,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "own_gas_boiler",
            "has_weather_automation": False,
            "work_hours_per_week": 44.0,
            "staff_count": 2,
            "monthly_visitors": 1350,
        },
        # === Регион 3: г. Москва и МО (RU-MOW, 8 ОПС) ===
        {
            "postal_code": "101002",
            "name": "ОПС № 101002 Москва (Басманное)",
            "region_id": 3,
            "office_type": "mkd_builtin",
            "address": "г. Москва, ул. Покровка, д. 27 (учебный адрес)",
            "lat": 55.7604,
            "lon": 37.6492,
            "area_sqm": 130.0,
            "ceiling_height_m": 3.1,
            "floors_total": 7,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": False,
            "work_hours_per_week": 66.0,
            "staff_count": 6,
            "monthly_visitors": 4800,
            "anomaly_case": "overheat_open_windows",
        },
        {
            "postal_code": "101004",
            "name": "ОПС № 101004 Москва (Таганское)",
            "region_id": 3,
            "office_type": "urban_standard",
            "address": "г. Москва, ул. Воронцовская, д. 19 (учебный адрес)",
            "lat": 55.7382,
            "lon": 37.6588,
            "area_sqm": 132.0,
            "ceiling_height_m": 3.0,
            "floors_total": 8,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": False,
            "work_hours_per_week": 66.0,
            "staff_count": 6,
            "monthly_visitors": 4650,
            "anomaly_case": "warm_winter_trap",
        },
        {
            "postal_code": "101001",
            "name": "ОПС № 101001 Москва (Чистые пруды)",
            "region_id": 3,
            "office_type": "mkd_builtin",
            "address": "г. Москва, Мясницкая ул., д. 26А (учебный адрес)",
            "lat": 55.7642,
            "lon": 37.6381,
            "area_sqm": 131.0,
            "ceiling_height_m": 3.1,
            "floors_total": 6,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": False,
            "work_hours_per_week": 66.0,
            "staff_count": 6,
            "monthly_visitors": 4700,
        },
        {
            "postal_code": "101003",
            "name": "ОПС № 101003 Москва (Замоскворечье)",
            "region_id": 3,
            "office_type": "mkd_builtin",
            "address": "г. Москва, Пятницкая ул., д. 44 (учебный адрес)",
            "lat": 55.7367,
            "lon": 37.6285,
            "area_sqm": 128.0,
            "ceiling_height_m": 3.0,
            "floors_total": 5,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_energy",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": True,
            "work_hours_per_week": 66.0,
            "staff_count": 6,
            "monthly_visitors": 4550,
        },
        {
            "postal_code": "101005",
            "name": "ОПС № 101005 Москва (Сокольники)",
            "region_id": 3,
            "office_type": "urban_standard",
            "address": "г. Москва, Русаковская ул., д. 23 (учебный адрес)",
            "lat": 55.7889,
            "lon": 37.6780,
            "area_sqm": 135.0,
            "ceiling_height_m": 3.0,
            "floors_total": 9,
            "floor_num": 1,
            "wall_material": "panel",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": False,
            "work_hours_per_week": 66.0,
            "staff_count": 6,
            "monthly_visitors": 4900,
        },
        {
            "postal_code": "101006",
            "name": "ОПС № 101006 Москва (Академическое)",
            "region_id": 3,
            "office_type": "urban_standard",
            "address": "г. Москва, пр-кт 60-летия Октября, д. 16 (учебный адрес)",
            "lat": 55.6915,
            "lon": 37.5742,
            "area_sqm": 133.0,
            "ceiling_height_m": 3.0,
            "floors_total": 8,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_energy",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": True,
            "work_hours_per_week": 66.0,
            "staff_count": 6,
            "monthly_visitors": 4600,
        },
        {
            "postal_code": "102960",
            "name": "МСП № 102960 Москва Логистический центр",
            "region_id": 3,
            "office_type": "sorting_hub",
            "address": "г. Москва, Варшавское ш., д. 37А (учебный адрес)",
            "lat": 55.6840,
            "lon": 37.6215,
            "area_sqm": 760.0,
            "ceiling_height_m": 4.2,
            "floors_total": 3,
            "floor_num": 1,
            "wall_material": "monolith",
            "window_type": "pvc_energy",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": True,
            "work_hours_per_week": 84.0,
            "staff_count": 22,
            "monthly_visitors": 22400,
        },
        {
            "postal_code": "141580",
            "name": "ОПС № 141580 Солнечногорский р-н (Лунёво)",
            "region_id": 3,
            "office_type": "rural",
            "address": "Московская обл., п. Лунёво, ул. Школьная, д. 4 (учебный адрес)",
            "lat": 55.9985,
            "lon": 37.3812,
            "area_sqm": 62.0,
            "ceiling_height_m": 2.9,
            "floors_total": 1,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "own_gas_boiler",
            "has_weather_automation": False,
            "work_hours_per_week": 44.0,
            "staff_count": 2,
            "monthly_visitors": 1480,
        },
        # === Регион 4: Краснодарский край / г. Сочи (RU-KDA, 7 ОПС) ===
        {
            "postal_code": "354003",
            "name": "ОПС № 354003 Сочи (Макаренко)",
            "region_id": 4,
            "office_type": "urban_standard",
            "address": "Краснодарский край, г. Сочи, ул. Макаренко, д. 15 (учебный адрес)",
            "lat": 43.6085,
            "lon": 39.7418,
            "area_sqm": 133.0,
            "ceiling_height_m": 3.1,
            "floors_total": 5,
            "floor_num": 1,
            "wall_material": "monolith",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": False,
            "work_hours_per_week": 60.0,
            "staff_count": 5,
            "monthly_visitors": 4150,
            "anomaly_case": "it_no_sleep",
        },
        {
            "postal_code": "354000",
            "name": "ОПС № 354000 Сочи-Центральное",
            "region_id": 4,
            "office_type": "urban_standard",
            "address": "Краснодарский край, г. Сочи, ул. Навагинская, д. 9 (учебный адрес)",
            "lat": 43.5883,
            "lon": 39.7242,
            "area_sqm": 136.0,
            "ceiling_height_m": 3.2,
            "floors_total": 4,
            "floor_num": 1,
            "wall_material": "monolith",
            "window_type": "pvc_energy",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": True,
            "work_hours_per_week": 60.0,
            "staff_count": 5,
            "monthly_visitors": 4400,
        },
        {
            "postal_code": "354001",
            "name": "ОПС № 354001 Сочи (Донская)",
            "region_id": 4,
            "office_type": "mkd_builtin",
            "address": "Краснодарский край, г. Сочи, ул. Донская, д. 48 (учебный адрес)",
            "lat": 43.6167,
            "lon": 39.7289,
            "area_sqm": 128.0,
            "ceiling_height_m": 3.0,
            "floors_total": 9,
            "floor_num": 1,
            "wall_material": "panel",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": False,
            "work_hours_per_week": 60.0,
            "staff_count": 5,
            "monthly_visitors": 3900,
        },
        {
            "postal_code": "354002",
            "name": "ОПС № 354002 Сочи (Светлана)",
            "region_id": 4,
            "office_type": "mkd_builtin",
            "address": "Краснодарский край, г. Сочи, Курортный пр-кт, д. 74 (учебный адрес)",
            "lat": 43.5681,
            "lon": 39.7456,
            "area_sqm": 131.0,
            "ceiling_height_m": 3.1,
            "floors_total": 7,
            "floor_num": 1,
            "wall_material": "monolith",
            "window_type": "pvc_energy",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": True,
            "work_hours_per_week": 60.0,
            "staff_count": 5,
            "monthly_visitors": 4050,
        },
        {
            "postal_code": "354004",
            "name": "ОПС № 354004 Сочи (Хоста)",
            "region_id": 4,
            "office_type": "urban_standard",
            "address": "Краснодарский край, г. Сочи, ул. Платановая, д. 12 (учебный адрес)",
            "lat": 43.5142,
            "lon": 39.8669,
            "area_sqm": 127.0,
            "ceiling_height_m": 3.0,
            "floors_total": 5,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": False,
            "work_hours_per_week": 60.0,
            "staff_count": 5,
            "monthly_visitors": 3750,
        },
        {
            "postal_code": "350000",
            "name": "ОПС № 350000 Краснодар-Главпочтамт",
            "region_id": 4,
            "office_type": "standalone",
            "address": "г. Краснодар, ул. Карасунская, д. 68 (учебный адрес)",
            "lat": 45.0283,
            "lon": 38.9725,
            "area_sqm": 420.0,
            "ceiling_height_m": 3.8,
            "floors_total": 3,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_energy",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": True,
            "work_hours_per_week": 72.0,
            "staff_count": 14,
            "monthly_visitors": 14200,
        },
        {
            "postal_code": "354395",
            "name": "ОПС № 354395 Красная Поляна",
            "region_id": 4,
            "office_type": "rural",
            "address": "Краснодарский край, пгт Красная Поляна, ул. Турчинского, д. 51 (учебный адрес)",
            "lat": 43.6789,
            "lon": 40.2054,
            "area_sqm": 64.0,
            "ceiling_height_m": 2.9,
            "floors_total": 1,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_energy",
            "has_cold_extension": False,
            "heating_source": "own_gas_boiler",
            "has_weather_automation": True,
            "work_hours_per_week": 48.0,
            "staff_count": 3,
            "monthly_visitors": 2100,
        },
    ]


def _generate_equipment_for_office(
    office: dict[str, Any],
    anomaly_case: str | None,
    next_eq_id: int,
) -> tuple[list[dict[str, Any]], int]:
    """Формирует перечень оборудования ОПС с коэффициентами теплоотдачи."""
    area = float(office["area_sqm"])
    staff = int(office["staff_count"])
    daily_work_h = round(float(office["work_hours_per_week"]) / 6.0, 1)
    items: list[dict[str, Any]] = []

    def add_item(
        category: str,
        name: str,
        quantity: int,
        power_kw: float,
        avg_hours: float,
        heat_ratio: float,
        status: str = "ok",
        install_year: int = 2022,
    ) -> None:
        nonlocal next_eq_id
        items.append(
            {
                "id": next_eq_id,
                "office_id": office["id"],
                "category": category,
                "name": name,
                "quantity": quantity,
                "power_kw": round(power_kw, 3),
                "avg_hours_per_day": round(avg_hours, 1),
                "heat_emission_ratio": round(heat_ratio, 2),
                "condition_status": status,
                "custom_fields": {"install_year": install_year},
            }
        )
        next_eq_id += 1

    # 1. Освещение (люминесцентные ЛПО 4x18 у половины объектов без ПЗА для потенциала LED-апгрейда)
    use_old_lamps = not office["has_weather_automation"] and office["window_type"] != "pvc_energy"
    fixtures_qty = max(4, round(area / 12.0))
    if use_old_lamps:
        add_item(
            "lighting",
            "Светильники люминесцентные ЛПО 4x18",
            fixtures_qty,
            0.076,
            daily_work_h,
            0.88,
            status="wear",
            install_year=2016,
        )
    else:
        add_item(
            "lighting",
            "Светильники светодиодные ДВО 36 Вт",
            fixtures_qty,
            0.036,
            daily_work_h,
            0.72,
            status="ok",
            install_year=2023,
        )

    # 2. Кассовые терминалы и АРМ операторов
    cash_qty = max(1, staff - 1)
    add_item(
        "cash_desk",
        "АРМ оператора ОПС + фискальный регистратор",
        cash_qty,
        0.24,
        daily_work_h,
        0.92,
        status="ok",
        install_year=2022,
    )

    # 3. Серверный шкаф и ИБП (в кейсе it_no_sleep работает 24/7 на повышенной мощности со сплитом)
    if anomaly_case == "it_no_sleep":
        add_item(
            "it_server",
            "Серверная стойка ОПС + ИБП 3000 ВА (без ночного эко-профиля)",
            1,
            0.78,
            24.0,
            0.95,
            status="wear",
            install_year=2019,
        )
        add_item(
            "hvac",
            "Сплит-система серверной 24/7 (неинверторная)",
            1,
            0.68,
            24.0,
            0.35,
            status="wear",
            install_year=2018,
        )
    else:
        srv_power = 0.95 if office["office_type"] == "sorting_hub" else 0.36
        add_item(
            "it_server",
            "Телекоммуникационный шкаф ОПС + ИБП",
            1,
            srv_power,
            24.0,
            0.94,
            status="ok",
            install_year=2023,
        )

    # 4. Кондиционирование зала для юга и крупных узлов
    if office["region_id"] == 4 or office["office_type"] in ("sorting_hub", "standalone"):
        ac_qty = max(1, round(area / 95.0))
        add_item(
            "hvac",
            "Кондиционер зала обслуживания сплит-типа",
            ac_qty,
            1.15,
            4.5 if office["region_id"] == 4 else 2.0,
            0.30,
            status="ok",
            install_year=2021,
        )

    # 5. Тепловая завеса или электроконвекторы
    if office["heating_source"] == "electric_heating":
        conv_qty = max(3, round(area / 15.0))
        add_item(
            "heater",
            "Электроконвектор настенный 1.5 кВт",
            conv_qty,
            1.50,
            11.0,
            0.98,
            status="wear" if anomaly_case == "staff_microclimate_risk" else "ok",
            install_year=2017,
        )
    elif office["office_type"] == "sorting_hub" or (office["region_id"] == 1 and not office["has_cold_extension"]):
        add_item(
            "thermal_curtain",
            "Воздушно-тепловая завеса входной группы",
            1,
            3.0,
            2.5,
            0.90,
            status="ok",
            install_year=2022,
        )

    return items, next_eq_id


def _equipment_heat_kw(equipment: list[dict[str, Any]]) -> float:
    return sum(
        float(eq["quantity"])
        * float(eq["power_kw"])
        * (float(eq["avg_hours_per_day"]) / 24.0)
        * float(eq["heat_emission_ratio"])
        for eq in equipment
    )


def generate_dataset(seed: int = 42, *, office_count: int = 30, months: int = 12, end_period: str | None = None, consumption_model: str = "legacy") -> dict[str, Any]:
    """Generate a reproducible synthetic dataset with an inclusive end month."""
    if consumption_model not in ("legacy", "physical"):
        raise ValueError("consumption_model must be legacy or physical")
    for name, value in (("seed", seed), ("office_count", office_count), ("months", months)):
        if type(value) is not int:
            raise TypeError(f"{name} must be an integer")
    if office_count < 1 or months < 1:
        raise ValueError("office_count and months must be positive")
    if office_count * months > 250_000:
        raise ValueError("office_count * months must not exceed 250000 (memory limit)")
    end = "2026-11" if end_period is None else end_period
    if not isinstance(end, str) or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", end) or int(end[:4]) < 1:
        raise ValueError("end_period must be a valid YYYY-MM month")
    last = int(end[:4]) * 12 + int(end[5:]) - 1
    if last - months + 1 < 12:
        raise ValueError("history starts before year 0001")
    periods = [f"{n // 12:04d}-{n % 12 + 1:02d}" for n in range(last - months + 1, last + 1)]
    rng = random.Random(seed)

    regions: list[dict[str, Any]] = [
        {
            "id": r["id"],
            "code": r["code"],
            "name": r["name"],
            "climate_zone": r["climate_zone"],
            "base_indoor_temp_c": r["base_indoor_temp_c"],
            "heating_season_days": r["heating_season_days"],
            "monthly_temps_c": dict(r["monthly_temps_c"]),
        }
        for r in REGIONS_SPEC
    ]
    if periods != PERIODS:
        for region in regions:
            seasonal = {key[5:]: value for key, value in region["monthly_temps_c"].items()}
            region["monthly_temps_c"] = {period: seasonal[period[5:]] for period in periods}
    if consumption_model == "physical":
        from data.consumption_model import regional_temperature
        for region in regions:
            region["monthly_temps_c"] = {p: regional_temperature(seed, region["id"], p, t) for p, t in region["monthly_temps_c"].items()}
    region_by_id = {r["id"]: r for r in regions}
    resource_by_code = {rt["code"]: rt for rt in RESOURCE_TYPES}

    # Тарифы (4 региона x 5 ресурсов)
    tariffs: list[dict[str, Any]] = []
    tariff_id = 1
    tariff_lookup: dict[tuple[int, str], float] = {}
    night_tariff_lookup: dict[tuple[int, str], float | None] = {}
    for reg in regions:
        reg_prices = REGIONAL_TARIFF_PRICES[reg["code"]]
        for rt in RESOURCE_TYPES:
            day_price, night_price = reg_prices[rt["code"]]
            tariffs.append(
                {
                    "id": tariff_id,
                    "region_id": reg["id"],
                    "region_code": reg["code"],
                    "resource_type_id": rt["id"],
                    "resource_code": rt["code"],
                    "price_per_unit_rub": day_price,
                    "night_price_rub": night_price,
                    "valid_from": "2025-12-01",
                }
            )
            tariff_lookup[(reg["id"], rt["code"])] = day_price
            night_tariff_lookup[(reg["id"], rt["code"])] = night_price
            tariff_id += 1

    post_offices: list[dict[str, Any]] = []
    office_equipment: list[dict[str, Any]] = []
    meters: list[dict[str, Any]] = []
    meter_readings: list[dict[str, Any]] = []
    maintenance_tasks: list[dict[str, Any]] = []

    eq_id = 1
    meter_id = 1
    reading_id = 1
    task_id = 1

    blueprints = _build_office_blueprints()

    templates = blueprints[:]
    extra_locations_by_region: dict[int, tuple[tuple[str, str], ...]] = {
        1: (
            ("Мурманск (Первомайское)", "г. Мурманск, Кольский пр-кт"),
            ("Североморск", "Мурманская обл., г. Североморск, ул. Сафонова"),
            ("Апатиты", "Мурманская обл., г. Апатиты, ул. Ферсмана"),
            ("Мончегорск", "Мурманская обл., г. Мончегорск, пр-кт Металлургов"),
            ("Кандалакша", "Мурманская обл., г. Кандалакша, ул. Первомайская"),
            ("Оленегорск", "Мурманская обл., г. Оленегорск, Строительный пр-кт"),
            ("Кола", "Мурманская обл., г. Кола, пр-кт Защитников Заполярья"),
        ),
        2: (
            ("Санкт-Петербург (Выборгское)", "г. Санкт-Петербург, пр-кт Энгельса"),
            ("Санкт-Петербург (Приморское)", "г. Санкт-Петербург, Богатырский пр-кт"),
            ("Санкт-Петербург (Невское)", "г. Санкт-Петербург, пр-кт Большевиков"),
            ("Санкт-Петербург (Калининское)", "г. Санкт-Петербург, Гражданский пр-кт"),
            ("Гатчина", "Ленинградская обл., г. Гатчина, пр-кт 25 Октября"),
            ("Всеволожск", "Ленинградская обл., г. Всеволожск, Всеволожский пр-кт"),
            ("Выборг", "Ленинградская обл., г. Выборг, пр-кт Ленина"),
        ),
        3: (
            ("Москва (Сокольники)", "г. Москва, ул. Русаковская"),
            ("Москва (Хамовники)", "г. Москва, Комсомольский пр-кт"),
            ("Москва (Таганское)", "г. Москва, ул. Таганская"),
            ("Москва (Замоскворечье)", "г. Москва, ул. Пятницкая"),
            ("Химки", "Московская обл., г. Химки, Юбилейный пр-кт"),
            ("Мытищи", "Московская обл., г. Мытищи, Олимпийский пр-кт"),
            ("Подольск", "Московская обл., г. Подольск, пр-кт Ленина"),
        ),
        4: (
            ("Сочи (Хостинское)", "Краснодарский край, г. Сочи, Курортный пр-кт"),
            ("Сочи (Адлерское)", "Краснодарский край, г. Сочи, ул. Ленина"),
            ("Сочи (Лазаревское)", "Краснодарский край, г. Сочи, ул. Победы"),
            ("Краснодар (Центральное)", "г. Краснодар, ул. Красная"),
            ("Краснодар (Прикубанское)", "г. Краснодар, ул. Тургенева"),
            ("Новороссийск", "Краснодарский край, г. Новороссийск, пр-кт Ленина"),
            ("Туапсе", "Краснодарский край, г. Туапсе, ул. Маршала Жукова"),
        ),
    }
    postal_base_by_region: dict[int, int] = {1: 183101, 2: 191101, 3: 105101, 4: 350101}
    postal_seq_by_region: dict[int, int] = {1: 0, 2: 0, 3: 0, 4: 0}
    used_postal_codes: set[str] = {str(item["postal_code"]) for item in templates}

    for extra in range(max(0, office_count - len(templates))):
        # Cycle across regions instead of repeating the original region blocks.
        region_id = extra % 4 + 1
        candidates = [bp for bp in templates if bp["region_id"] == region_id]
        bp = dict(candidates[(extra // 4) % len(candidates)])
        bp.pop("anomaly_case", None)
        while True:
            seq = postal_seq_by_region[region_id]
            postal_seq_by_region[region_id] = seq + 1
            code = f"{postal_base_by_region[region_id] + seq:06d}"
            if code not in used_postal_codes:
                used_postal_codes.add(code)
                break
        locs = extra_locations_by_region[region_id]
        loc_title, street_prefix = locs[(extra // 4) % len(locs)]
        house_num = ((extra * 7) % 88) + 3
        factor = rng.uniform(0.80, 1.20)
        bp.update(
            postal_code=code,
            name=f"ОПС № {code} {loc_title}",
            address=f"{street_prefix}, д. {house_num} (учебный адрес)",
            lat=round(float(bp["lat"]) + (((extra % 9) - 4) * 0.005), 4),
            lon=round(float(bp["lon"]) + ((((extra // 4) % 9) - 4) * 0.006), 4),
            area_sqm=round(bp["area_sqm"] * factor, 1),
            staff_count=max(1, round(bp["staff_count"] * factor * rng.uniform(0.9, 1.1))),
            monthly_visitors=max(1, round(bp["monthly_visitors"] * factor * rng.uniform(0.85, 1.15))),
            work_hours_per_week=round(bp["work_hours_per_week"] * rng.uniform(0.95, 1.05), 1),
        )
        blueprints.append(bp)

    for idx, bp in enumerate(blueprints[:office_count], start=1):
        reg = region_by_id[bp["region_id"]]
        anomaly_case: str | None = bp.get("anomaly_case") if consumption_model == "legacy" else None
        office = {
            "id": idx,
            "postal_code": bp["postal_code"],
            "name": bp["name"],
            "region_id": bp["region_id"],
            "region_code": reg["code"],
            "region_name": reg["name"],
            "office_type": bp["office_type"],
            "address": bp["address"],
            "lat": bp["lat"],
            "lon": bp["lon"],
            "area_sqm": bp["area_sqm"],
            "ceiling_height_m": bp["ceiling_height_m"],
            "floors_total": bp["floors_total"],
            "floor_num": bp["floor_num"],
            "wall_material": bp["wall_material"],
            "window_type": bp["window_type"],
            "has_cold_extension": bp["has_cold_extension"],
            "heating_source": bp["heating_source"],
            "has_weather_automation": bp["has_weather_automation"],
            "work_hours_per_week": bp["work_hours_per_week"],
            "staff_count": bp["staff_count"],
            "monthly_visitors": bp["monthly_visitors"],
            "responsible_name": SYNTHETIC_MANAGERS[(idx - 1) % len(SYNTHETIC_MANAGERS)],
            "responsible_phone": f"+7 (900) 000-{idx:02d}-{(idx * 3) % 100:02d}",
            "photo_url": f"/assets/offices/ops_{bp['postal_code']}.svg",
            "floor_plan_json": {
                "zones": [
                    {"code": "client_hall", "title": "Клиентский зал", "area_sqm": round(bp["area_sqm"] * 0.55, 1)},
                    {"code": "parcel_storage", "title": "Посылочная кладовая", "area_sqm": round(bp["area_sqm"] * 0.30, 1)},
                    {"code": "tech_it", "title": "Узел учёта и ИТ-шкаф", "area_sqm": round(bp["area_sqm"] * 0.15, 1)},
                ]
            },
            "custom_fields": {
                "has_accessible_ramp": bp["office_type"] in ("sorting_hub", "standalone"),
                "tso_contract_number": f"ТСО-{bp['postal_code']}/25",
            },
        }
        post_offices.append(office)

        eq_items, eq_id = _generate_equipment_for_office(office, anomaly_case, eq_id)
        office_equipment.extend(eq_items)
        eq_heat_kw = round(_equipment_heat_kw(eq_items), 3)
        people_heat_kw = (
            office["staff_count"] * 0.12
            + (office["monthly_visitors"] * 0.25 / 720.0) * 0.12
        )
        internal_heat_kw = eq_heat_kw + people_heat_kw

        # Определяем набор приборов учёта по схеме теплоснабжения
        office_resources = ["electricity", "cold_water"]
        if office["heating_source"] == "central_tso":
            office_resources.extend(["heat", "hot_water"])
        elif office["heating_source"] == "own_gas_boiler":
            office_resources.append("gas")

        prefix_map = {
            "electricity": "ЭЭ",
            "heat": "ТЭ",
            "cold_water": "ХВС",
            "hot_water": "ГВС",
            "gas": "ГАЗ",
        }
        loc_map = {
            "electricity": "ВРУ 0.4 кВ (щитовая)",
            "heat": "ИТП / Тепловой узел ввода",
            "cold_water": "Водомерный узел ХВС",
            "hot_water": "Узел учёта ГВС",
            "gas": "Котельная (газовый коллектор)",
        }

        for r_code in office_resources:
            rt = resource_by_code[r_code]
            # Нескольким счётчикам ставим близкую/просроченную дату поверки для журнала ТО
            if idx in (1, 8, 16) and r_code in ("electricity", "heat"):
                next_verif = "2026-11-15"
            else:
                next_verif = f"2027-{(idx % 9) + 1:02d}-20"

            curr_meter_id = meter_id
            meter_id += 1
            serial_no = f"{prefix_map[r_code]}-{office['postal_code']}-01"

            # Начальное показание счётчика перед декабрём 2025
            running_reading = round(rng.uniform(4200.0, 12800.0), 1)
            if office["postal_code"] == "190001" and r_code == "electricity":
                running_reading = 11200.0

            for period in periods:
                t_out = float(reg["monthly_temps_c"][period])
                month_num = int(period.split("-")[1])
                noise = rng.uniform(0.982, 1.018)

                # Температура в помещении по умолчанию
                t_in = round(20.8 + rng.uniform(-0.4, 0.5), 1)
                if t_out > 22.0:
                    t_in = round(23.2 + rng.uniform(-0.3, 0.5), 1)

                consumption = 0.0
                night_share = round(18.5 + rng.uniform(-2.0, 2.5), 1)

                if r_code == "electricity":
                    # Базовый расход по паспортному оборудованию + бытовые нужды ОПС
                    eq_monthly_kwh = sum(
                        e["quantity"] * e["power_kw"] * e["avg_hours_per_day"] * 30.0
                        for e in eq_items
                        if e["category"] not in ("hvac", "heater")
                    )
                    aux_kwh = office["area_sqm"] * 4.3 + office["staff_count"] * 38.0
                    winter_light_k = 1.07 if month_num in (11, 12, 1, 2) else 0.96
                    ac_kwh = max(0.0, t_out - 20.0) * office["area_sqm"] * 0.62
                    elec_heat_kwh = 0.0
                    if office["heating_source"] == "electric_heating" and t_out < 12.0:
                        hdd = max(1.0, 20.0 - t_out) * 30.0
                        elec_heat_kwh = office["area_sqm"] * hdd * 0.029
                        night_share = round(34.0 + rng.uniform(-1.5, 1.5), 1)

                    consumption = (eq_monthly_kwh * winter_light_k + aux_kwh + ac_kwh + elec_heat_kwh) * noise

                    if anomaly_case == "illegal_tap_mining" and period in ("2026-09", "2026-10", "2026-11"):
                        # Майнинг-ферма / несанкционированная врезка в МКД: 2.1x к близнецам и 62% ночью
                        consumption = consumption * 2.08
                        night_share = 62.0 if period == "2026-11" else 60.5
                    elif anomaly_case == "it_no_sleep":
                        # Круглосуточная серверная стойка + сплит без ночного сна (~+48% к близнецам)
                        surcharge = sum(
                            e["quantity"] * e["power_kw"] * 24.0 * 30.0
                            for e in eq_items
                            if e["category"] == "hvac"
                        ) * 0.28
                        consumption = consumption + surcharge
                        night_share = 44.5

                elif r_code == "heat":
                    is_heating_month = t_out < 11.5
                    if is_heating_month:
                        hdd = max(1.0, (20.0 - t_out)) * 30.0
                        wall_f = WALL_FACTORS.get(office["wall_material"], 1.0)
                        win_f = WINDOW_FACTORS.get(office["window_type"], 1.0)
                        ext_f = 1.11 if office["has_cold_extension"] else 1.0
                        auto_f = 0.89 if office["has_weather_automation"] else 1.0
                        h_f = float(office["ceiling_height_m"]) / 3.0

                        base_clean_gcal = max(
                            0.18,
                            office["area_sqm"] * h_f * hdd * 0.0000385 * wall_f * win_f * ext_f * auto_f
                            - internal_heat_kw * 0.24 * min(1.0, hdd / 600.0),
                        )
                        consumption = base_clean_gcal * noise
                        night_share = round(33.0 + rng.uniform(-1.5, 1.5), 1)

                        if anomaly_case == "overheat_open_windows":
                            # При околонулевой температуре ТСО жарит без ПЗА -> 26.5 °C и +42% Гкал
                            if t_out > -4.5:
                                consumption = base_clean_gcal * 1.42
                                t_in = 26.5 if period == "2026-11" else 26.1
                            else:
                                consumption = base_clean_gcal * 1.20
                                t_in = 24.8
                        elif anomaly_case == "envelope_heat_loss":
                            # Деревянные рамы + холодный тамбур дают ~+38% Гкал к утеплённым близнецам в мороз
                            consumption = base_clean_gcal * (0.94 if t_out < -5.0 else 0.92)
                            t_in = 18.2 if t_out < -5.0 else 19.0
                        elif anomaly_case == "warm_winter_trap":
                            # В ноябрьскую оттепель (+2 °C после -3.5 °C в октябре) сбился клапан ИТП:
                            # абсолютный расход упал на ~12% к октябрю, но нормированный по ГСОП вырос на +15%!
                            if period == "2026-10":
                                consumption = base_clean_gcal * 1.00
                                t_in = 21.1
                            elif period == "2026-11":
                                consumption = base_clean_gcal * 1.152
                                t_in = 23.4
                    else:
                        consumption = 0.0
                        night_share = 0.0

                elif r_code == "cold_water":
                    base_m3 = office["staff_count"] * 1.45 + office["monthly_visitors"] * 0.0012
                    consumption = base_m3 * noise
                    night_share = round(9.5 + rng.uniform(-1.5, 2.0), 1)
                    if anomaly_case == "water_leak" and period in ("2026-10", "2026-11"):
                        # Скрытая утечка запорной арматуры ХВС: рост в 3.4 раза без роста штата и посетителей
                        consumption = base_m3 * (3.42 if period == "2026-11" else 2.85)
                        night_share = 48.5

                elif r_code == "hot_water":
                    base_hw = office["staff_count"] * 0.62 + office["monthly_visitors"] * 0.00045
                    consumption = base_hw * noise
                    night_share = round(6.5 + rng.uniform(-1.0, 1.5), 1)

                elif r_code == "gas":
                    if t_out < 12.0:
                        hdd = max(1.0, (20.0 - t_out)) * 30.0
                        wall_f = WALL_FACTORS.get(office["wall_material"], 1.0)
                        win_f = WINDOW_FACTORS.get(office["window_type"], 1.0)
                        auto_f = 0.88 if office["has_weather_automation"] else 1.0
                        consumption = office["area_sqm"] * hdd * 0.0044 * wall_f * win_f * auto_f * noise
                        if idx == 60 and period in ("2026-10", "2026-11"):
                            # Закоксованность теплообменника / падение КПД газового котла (~+62% расхода газа)
                            consumption = consumption * 1.62
                        night_share = 34.0
                    else:
                        # Летом только подогрев воды в газовом двухконтурном котле
                        consumption = (16.0 + office["staff_count"] * 3.5) * noise
                        night_share = 12.0

                if anomaly_case == "staff_microclimate_risk" and t_out < -2.0:
                    t_in = 16.8

                physical_visitors = office["monthly_visitors"]
                if consumption_model == "physical":
                    from data.consumption_model import calculate_month
                    result = calculate_month(seed, office, eq_items, period, t_out, office_resources)
                    consumption = result["resources"].get(r_code, 0.0)
                    night_share = result["night_share"].get(r_code, 0.0)
                    t_out = result["outdoor_temp_c"]
                    physical_visitors = result["visitors"]
                consumption = round(max(0.0, consumption), 2)
                running_reading = round(running_reading + consumption, 2)
                unit_price = tariff_lookup[(office["region_id"], r_code)]
                night_price = night_tariff_lookup[(office["region_id"], r_code)]
                if r_code == "electricity" and night_price is not None:
                    night_fraction = max(0.0, min(100.0, night_share)) / 100.0
                    unit_price = (1.0 - night_fraction) * unit_price + night_fraction * night_price
                cost_rub = round(consumption * unit_price, 2)

                reading_source = (
                    "excel_import"
                    if period < "2026-10"
                    else (
                        "excel_import"
                        if idx % 3 == 0
                        else ("ocr" if (idx % 5 == 0 and r_code == "electricity") else "manual")
                    )
                )
                meter_readings.append(
                    {
                        "id": reading_id,
                        "meter_id": curr_meter_id,
                        "office_id": office["id"],
                        "resource_type_id": rt["id"],
                        "resource_code": r_code,
                        "unit": rt["unit"],
                        "period": period,
                        "reading_value": running_reading,
                        "consumption": consumption,
                        "night_share_pct": round(night_share, 1),
                        "outdoor_temp_c": t_out,
                        "indoor_temp_c": t_in,
                        "equipment_heat_kw": eq_heat_kw,
                        "monthly_visitors": physical_visitors,
                        "cost_rub": cost_rub,
                        "source": reading_source,
                        "created_by": "system_seed",
                        "created_at": f"{period}-25T10:00:00Z",
                    }
                )
                reading_id += 1

            meters.append(
                {
                    "id": curr_meter_id,
                    "office_id": office["id"],
                    "resource_type_id": rt["id"],
                    "resource_code": r_code,
                    "resource_name": rt["name"],
                    "unit": rt["unit"],
                    "serial_number": serial_no,
                    "install_location": loc_map[r_code],
                    "installed_at": "2022-09-01",
                    "next_verification_date": next_verif,
                    "is_active": True,
                    "last_reading_value": running_reading,
                }
            )

        # Стартовые задачи в журнал эксплуатации (уборки, ТО, поверки, ремонты)
        maintenance_tasks.append(
            {
                "id": task_id,
                "office_id": office["id"],
                "postal_code": office["postal_code"],
                "task_type": "cleaning",
                "title": "Плановая уборка клиентского зала и входной группы",
                "contractor_name": "ООО «Сервис-Клининг Регион»",
                "scheduled_date": f"2026-11-{10 + (idx % 12):02d}",
                "completed_date": f"2026-11-{10 + (idx % 12):02d}",
                "status": "done",
                "cost_rub": round(office["area_sqm"] * 45.0, 0),
                "linked_anomaly_id": None,
                "notes": "Выполнено по графику с фотофиксацией",
                "custom_fields": {},
            }
        )
        task_id += 1

        if idx % 3 == 1:
            planned_variants = [
                ("Сезонная ревизия теплового узла и промывка грязевиков", "АО «ТеплоИнжиниринг»", "2026-12-03", 14500.0),
                ("Проверка автоматики ВРУ и протяжка контактных соединений", "ООО «ЭнергоМонтаж-Сеть»", "2026-12-07", 9800.0),
                ("Техобслуживание воздушно-тепловой завесы и доводчиков тамбура", "Служба эксплуатации УФПС", "2026-12-11", 7200.0),
                ("Балансировка стояков отопления и контроль теплоизоляции ввода", "ООО «РегионТеплоСервис»", "2026-12-15", 12400.0),
                ("Ревизия запорной арматуры ХВС и обратных клапанов узла учёта", "АХД филиала УФПС", "2026-12-19", 6400.0),
            ]
            p_title, p_contractor, p_date, p_cost = planned_variants[(idx // 3) % len(planned_variants)]
            maintenance_tasks.append(
                {
                    "id": task_id,
                    "office_id": office["id"],
                    "postal_code": office["postal_code"],
                    "task_type": "maintenance",
                    "title": p_title,
                    "contractor_name": p_contractor,
                    "scheduled_date": p_date,
                    "completed_date": None,
                    "status": "planned",
                    "cost_rub": p_cost,
                    "linked_anomaly_id": None,
                    "notes": "Плановый график подготовки к зимним нагрузкам",
                    "custom_fields": {"warranty_until": "2027-05-01"},
                }
            )
            task_id += 1

        if idx in (1, 8, 16):
            overdue_spec = {
                1: ("Метрологическая поверка теплосчётчика ИТП", "ФБУ «Мурманский ЦСМ»", "2026-11-11", 8200.0),
                8: ("Государственная поверка трёхфазного счётчика электроэнергии", "ФБУ «Тест-С.-Петербург»", "2026-11-16", 6800.0),
                16: ("Поверка расходомера подающего трубопровода узла учёта тепла", "ФБУ «Ростест-Москва»", "2026-11-21", 7500.0),
            }
            v_title, v_contractor, v_date, v_cost = overdue_spec[idx]
            maintenance_tasks.append(
                {
                    "id": task_id,
                    "office_id": office["id"],
                    "postal_code": office["postal_code"],
                    "task_type": "verification",
                    "title": v_title,
                    "contractor_name": v_contractor,
                    "scheduled_date": v_date,
                    "completed_date": None,
                    "status": "overdue",
                    "cost_rub": v_cost,
                    "linked_anomaly_id": None,
                    "notes": "Истёк межповерочный интервал, требуется внеплановая поверка прибора учёта",
                    "custom_fields": {},
                }
            )
            task_id += 1

        if anomaly_case in ("envelope_heat_loss", "water_leak", "overheat_open_windows"):
            repair_specs = {
                "envelope_heat_loss": (
                    "Уплотнение притворов деревянных окон и диагностика холодного тамбура",
                    "Служба АХД макрорегиона",
                    "2026-11-30",
                    9500.0,
                ),
                "water_leak": (
                    "Ремонт запорной арматуры ХВС и устранение утечки в санузле",
                    "Аварийная бригада АХД",
                    "2026-11-29",
                    6500.0,
                ),
                "overheat_open_windows": (
                    "Комиссионный замер перетопа с УК/ТСО и регулировка элеваторного узла",
                    "Инженерная служба УФПС",
                    "2026-12-01",
                    8500.0,
                ),
            }
            r_title, r_contractor, r_date, r_cost = repair_specs[anomaly_case]
            maintenance_tasks.append(
                {
                    "id": task_id,
                    "office_id": office["id"],
                    "postal_code": office["postal_code"],
                    "task_type": "repair",
                    "title": r_title,
                    "contractor_name": r_contractor,
                    "scheduled_date": r_date,
                    "completed_date": None,
                    "status": "planned",
                    "cost_rub": r_cost,
                    "linked_anomaly_id": None,
                    "notes": "Создано по сигналу системы энергомониторинга",
                    "custom_fields": {},
                }
            )
            task_id += 1

    demo_users = [
        {
            "id": 1,
            "username": "operator_190013",
            "full_name": "Смирнова А.В. (синтетические данные)",
            "role": "office_staff",
            "region_id": 2,
            "office_id": 8,
        },
        {
            "id": 2,
            "username": "head_190013",
            "full_name": "Соколова Е.В. (синтетические данные)",
            "role": "office_manager",
            "region_id": 2,
            "office_id": 8,
        },
        {
            "id": 3,
            "username": "eng_service",
            "full_name": "Крылов М.Д. — Инженер АХД/СБ/ИТ (синтетические данные)",
            "role": "maintenance_service",
            "region_id": None,
            "office_id": None,
        },
        {
            "id": 4,
            "username": "reg_director_nw",
            "full_name": "Власов И.С. — Директор макрорегиона (синтетические данные)",
            "role": "regional_manager",
            "region_id": 2,
            "office_id": None,
        },
        {
            "id": 5,
            "username": "sys_admin",
            "full_name": "Администратор ЭнергоПаспорта (синтетические данные)",
            "role": "admin",
            "region_id": None,
            "office_id": None,
        },
    ]

    if office_count < 8:
        demo_users = [user for user in demo_users if user["office_id"] is None]

    return {
        "periods": list(periods),
        "regions": regions,
        "resource_types": [dict(rt) for rt in RESOURCE_TYPES],
        "tariffs": tariffs,
        "dictionaries": _build_dictionaries(),
        "custom_field_defs": _build_custom_field_defs(),
        "post_offices": post_offices,
        "office_equipment": office_equipment,
        "meters": meters,
        "meter_readings": meter_readings,
        "maintenance_tasks": maintenance_tasks,
        "demo_users": demo_users,
    }


def build_tariffs_lookup(tariffs: list[dict[str, Any]]) -> dict[tuple[int, str], float]:
    """Преобразует список тарифов в быстрый словарь (region_id, resource_code) -> price_per_unit_rub."""
    id_to_code = {rt["id"]: rt["code"] for rt in RESOURCE_TYPES}
    lookup: dict[tuple[int, str], float] = {}
    for item in tariffs:
        r_code = item.get("resource_code") or id_to_code.get(int(item["resource_type_id"]), "electricity")
        lookup[(int(item["region_id"]), str(r_code))] = float(item["price_per_unit_rub"])
    return lookup


def group_equipment_by_office(office_equipment: list[dict[str, Any]]) -> dict[int, list[dict[str, Any]]]:
    """Группирует оборудование техпаспорта по office_id."""
    grouped: dict[int, list[dict[str, Any]]] = {}
    for eq in office_equipment:
        grouped.setdefault(int(eq["office_id"]), []).append(eq)
    return grouped


def compute_annual_costs_by_office(readings: list[dict[str, Any]], end_period: str | None = None) -> dict[int, dict[str, float]]:
    """Считает годовые затраты каждого отделения в разбивке по видам ресурсов (₽/год)."""
    id_to_code = {rt["id"]: rt["code"] for rt in RESOURCE_TYPES}
    totals: dict[int, dict[str, float]] = {}
    from ml.periods import window
    for r in window(readings, end_period):
        oid = int(r["office_id"])
        r_code = r.get("resource_code") or id_to_code.get(int(r.get("resource_type_id", 1)), "electricity")
        by_res = totals.setdefault(oid, {})
        by_res[r_code] = round(by_res.get(r_code, 0.0) + float(r.get("cost_rub", 0.0)), 2)
    return totals


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Synthetic dataset generator")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--offices", type=int)
    parser.add_argument("--months", type=int)
    parser.add_argument("--end-period")
    parser.add_argument("--consumption-model", choices=("legacy", "physical"), default="legacy")
    parser.add_argument("--profile", choices=("demo", "research", "stress"), default="demo")
    parser.add_argument("--output", help="Save full JSON to this file")
    parser.add_argument("--summary-only", action="store_true", help="Summary only; the dataset is still generated in memory")
    args = parser.parse_args()
    if args.output and args.summary_only:
        parser.error("--output and --summary-only cannot be combined")
    profiles = {"demo": (30, 12), "research": (500, 36), "stress": (5000, 36)}
    offices, months = profiles[args.profile]
    try:
        ds = generate_dataset(seed=args.seed, office_count=args.offices if args.offices is not None else offices,
                              months=args.months if args.months is not None else months, end_period=args.end_period,
                              consumption_model=args.consumption_model)
    except (TypeError, ValueError) as exc:
        parser.error(str(exc))
    if args.output:
        with open(args.output, "w", encoding="utf-8") as output:
            json.dump(ds, output, ensure_ascii=False)
    total_cost = sum(r["cost_rub"] for r in ds["meter_readings"])
    overdue_cnt = sum(1 for t in ds["maintenance_tasks"] if t["status"] == "overdue")

    print("=== Синтетический демо-мир «Почта.ЭнергоПаспорт» успешно сгенерирован ===")
    print(f"  Регионов климата      : {len(ds['regions'])} ({', '.join(r['code'] for r in ds['regions'])})")
    print(f"  Периодов истории      : {len(ds['periods'])} ({ds['periods'][0]} .. {ds['periods'][-1]})")
    print(f"  Отделений связи (ОПС) : {len(ds['post_offices'])}")
    print(f"  Единиц оборудования   : {len(ds['office_equipment'])}")
    print(f"  Приборов учёта        : {len(ds['meters'])}")
    print(f"  Помесячных показаний  : {len(ds['meter_readings'])}")
    print(f"  Задач эксплуатации ТО : {len(ds['maintenance_tasks'])} (просрочено: {overdue_cnt})")
    print(f"  Годовой оборот ЖКХ    : {total_cost:,.0f} руб.".replace(",", " "))


if __name__ == "__main__":
    main()
