from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import func, inspect, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import Base, engine
from app.models import (
    Anomaly,
    AuditLog,
    CustomFieldDef,
    DictionaryItem,
    MaintenanceTask,
    Meter,
    MeterReading,
    OfficeEquipment,
    PostOffice,
    Region,
    ResourceType,
    Tariff,
    User,
)
from app.rbac import hash_password
from app.services.analytics_engine import (
    DEFAULT_TARIFF_PRICES,
    run_anomaly_detection,
    select_tariff_for_period,
)

logger = logging.getLogger(__name__)

REGION_HIERARCHY_DEFAULTS: dict[str, tuple[str, str]] = {
    "RU-MUR": ("Макрорегион Северо-Запад", "УФПС Мурманской области"),
    "RU-SPE": ("Макрорегион Северо-Запад", "УФПС г. Санкт-Петербурга и Ленинградской области"),
    "RU-MOW": ("Макрорегион Москва", "УФПС г. Москвы и Московской области"),
    "RU-KDA": ("Макрорегион Юг", "УФПС Краснодарского края"),
}

REGION_TSO_DEFAULTS: dict[str, tuple[str, str]] = {
    "RU-MUR": ("АО «Мурманэнергосбыт»", "115/70"),
    "RU-SPE": ("ГУП «ТЭК СПб»", "95/70"),
    "RU-MOW": ("ПАО «МОЭК»", "95/70"),
    "RU-KDA": ("МУП «Сочитеплоэнерго»", "90/70"),
}

# Негероические ОПС с частично заполненными карточками после первичного импорта из 1С (~75% полноты, сводная полнота по УФПС ~84–87% < 90%)
PARTIAL_1C_POSTAL_CODES: set[str] = {
    "183010",
    "183025",
    "183032",
    "184209",
    "195220",
    "196105",
    "197198",
    "190960",
    "188640",
    "101001",
    "101005",
    "101006",
    "102960",
    "141580",
    "354001",
    "354002",
    "354004",
    "354395",
}

BASE_RESOURCE_TYPES = [
    ("electricity", "Электроэнергия", "кВт·ч"),
    ("heat", "Тепловая энергия", "Гкал"),
    ("cold_water", "Холодное водоснабжение (ХВС)", "м³"),
    ("hot_water", "Горячее водоснабжение (ГВС)", "м³"),
    ("gas", "Природный газ", "м³"),
]

BASE_DICTIONARIES = [
    ("office_type", "urban_standard", "Городское стандартное ОПС"),
    ("office_type", "mkd_builtin", "Встроенное в МКД ОПС"),
    ("office_type", "standalone", "Отдельно стоящее здание ОПС"),
    ("office_type", "rural", "Сельское ОПС"),
    ("office_type", "sorting_hub", "Узел сортировки / МСЦ"),
    ("wall_material", "brick", "Кирпич"),
    ("wall_material", "panel", "Железобетонная панель"),
    ("wall_material", "monolith", "Монолит / газобетон"),
    ("wall_material", "wood", "Деревянный брус"),
    ("equipment_category", "lighting", "Освещение"),
    ("equipment_category", "it_server", "Серверное и сетевое ИТ-оборудование"),
    ("equipment_category", "cash_desk", "Кассовые терминалы и ОКНО"),
    ("equipment_category", "hvac", "Кондиционирование и вентиляция"),
    ("equipment_category", "thermal_curtain", "Воздушно-тепловая завеса"),
    ("equipment_category", "heater", "Бытовой / масляный электрообогреватель"),
    ("work_type", "cleaning", "Регулярная и генеральная уборка"),
    ("work_type", "maintenance", "Плановое ТО инженерных сетей"),
    ("work_type", "verification", "Метрологическая поверка прибора учёта"),
    ("work_type", "repair", "Текущий и энергосервисный ремонт"),
]

BASE_CUSTOM_FIELDS = [
    ("post_office", "uk_company_name", "Управляющая компания / ТСО", "text", False),
    ("post_office", "has_night_security_alarm", "Постановка на ночную пультовую охрану", "boolean", False),
    ("equipment", "inventory_number", "Инвентарный номер ОС", "text", False),
    ("maintenance_task", "act_date", "Дата акта выполненных работ", "date", False),
]

DEFAULT_DEMO_USERS: list[dict[str, Any]] = [
    {
        "username": "operator_190013",
        "full_name": "Смирнова А.В. (синтетические данные)",
        "role": "office_staff",
        "region_code": "RU-SPE",
        "postal_code": "190013",
    },
    {
        "username": "head_190013",
        "full_name": "Соколова Е.В. (синтетические данные)",
        "role": "office_manager",
        "region_code": "RU-SPE",
        "postal_code": "190013",
    },
    {
        "username": "eng_service",
        "full_name": "Крылов М.Д. — Инженер АХД/СБ/ИТ (синтетические данные)",
        "role": "maintenance_service",
        "region_code": None,
        "postal_code": None,
    },
    {
        "username": "reg_director_nw",
        "full_name": "Власов И.С. — Директор макрорегиона (синтетические данные)",
        "role": "regional_manager",
        "region_code": "RU-SPE",
        "postal_code": None,
    },
    {
        "username": "sys_admin",
        "full_name": "Администратор ЭнергоПаспорта (синтетические данные)",
        "role": "admin",
        "region_code": None,
        "postal_code": None,
    },
]

_DEMO_USER_HINTS = {u["username"]: u for u in DEFAULT_DEMO_USERS}


def _ensure_base_catalogs(db: Session) -> dict[str, ResourceType]:
    existing_rt = {rt.code: rt for rt in db.scalars(select(ResourceType)).all()}
    for code, name, unit in BASE_RESOURCE_TYPES:
        if code not in existing_rt:
            rt = ResourceType(code=code, name=name, unit=unit, is_custom=False)
            db.add(rt)
            db.flush()
            existing_rt[code] = rt

    if (db.scalar(select(func.count(DictionaryItem.id))) or 0) == 0:
        for group, code, label in BASE_DICTIONARIES:
            db.add(DictionaryItem(dict_group=group, code=code, label=label, is_system=True))

    if (db.scalar(select(func.count(CustomFieldDef.id))) or 0) == 0:
        for etype, fkey, flabel, ftype, req in BASE_CUSTOM_FIELDS:
            db.add(
                CustomFieldDef(
                    entity_type=etype,
                    field_key=fkey,
                    field_label=flabel,
                    field_type=ftype,
                    is_required=req,
                )
            )
    db.flush()
    return existing_rt


def _build_fallback_dataset() -> dict[str, Any]:
    """Встроенный мини-мир на 4 региона и 4 показательных ОПС (фолбэк, если data/generate_seed.py ещё в работе)."""
    periods = ["2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]
    temp_by_region = {
        "RU-SPE": [16.5, 19.2, 17.8, 11.4, 5.1, -2.5],
        "RU-MUR": [9.4, 13.5, 11.0, 6.2, -1.5, -11.8],
        "RU-MOW": [18.0, 21.1, 19.0, 12.0, 5.5, -3.2],
        "RU-KDA": [23.5, 27.4, 27.9, 22.1, 15.8, 9.6],
    }

    regions = [
        {
            "code": "RU-SPE",
            "name": "г. Санкт-Петербург и ЛО",
            "macroregion": "Макрорегион Северо-Запад",
            "ufps_name": "УФПС г. Санкт-Петербурга и Ленинградской области",
            "climate_zone": "temperate",
            "base_indoor_temp_c": 20.0,
            "heating_season_days": 210,
        },
        {
            "code": "RU-MUR",
            "name": "Мурманская область",
            "macroregion": "Макрорегион Северо-Запад",
            "ufps_name": "УФПС Мурманской области",
            "climate_zone": "north",
            "base_indoor_temp_c": 20.0,
            "heating_season_days": 250,
        },
        {
            "code": "RU-MOW",
            "name": "г. Москва и МО",
            "macroregion": "Макрорегион Москва",
            "ufps_name": "УФПС г. Москвы и Московской области",
            "climate_zone": "temperate",
            "base_indoor_temp_c": 20.0,
            "heating_season_days": 205,
        },
        {
            "code": "RU-KDA",
            "name": "Краснодарский край / г. Сочи",
            "macroregion": "Макрорегион Юг",
            "ufps_name": "УФПС Краснодарского края",
            "climate_zone": "south",
            "base_indoor_temp_c": 20.0,
            "heating_season_days": 120,
        },
    ]

    offices = [
        {
            "postal_code": "190000",
            "name": "ОПС № 190000 Санкт-Петербург (Эталон ПЗА + LED)",
            "region_code": "RU-SPE",
            "office_type": "mkd_builtin",
            "address": "г. Санкт-Петербург, ул. Почтамтская, д. 9 (синтетика)",
            "lat": 59.9325,
            "lon": 30.3005,
            "area_sqm": 140.0,
            "ceiling_height_m": 3.2,
            "floors_total": 5,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_energy",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": True,
            "work_hours_per_week": 64.0,
            "staff_count": 6,
            "monthly_visitors": 5400,
            "responsible_name": "Соколова Е.А. (тестовые данные)",
            "responsible_phone": "+7 (900) 000-19-00",
            "custom_fields": {"uk_company_name": "ООО ЖКС №1 Адмиралтейский (тест)", "has_night_security_alarm": True},
            "equipment": [
                {"category": "lighting", "name": "Светодиодные панели LED 36 Вт", "quantity": 18, "power_kw": 0.036, "avg_hours_per_day": 11.0, "heat_emission_ratio": 0.65},
                {"category": "cash_desk", "name": "АРМ оператора ОПС + ФР", "quantity": 4, "power_kw": 0.22, "avg_hours_per_day": 10.5, "heat_emission_ratio": 0.90},
                {"category": "it_server", "name": "Телекоммуникационный шкаф ОПС", "quantity": 1, "power_kw": 0.45, "avg_hours_per_day": 24.0, "heat_emission_ratio": 0.95},
            ],
        },
        {
            "postal_code": "190013",
            "name": "ОПС № 190013 Санкт-Петербург (Кейс СБ: ночной скачок ЭЭ в МКД)",
            "region_code": "RU-SPE",
            "office_type": "mkd_builtin",
            "address": "г. Санкт-Петербург, Загородный пр-кт, д. 42 (синтетика)",
            "lat": 59.9214,
            "lon": 30.3348,
            "area_sqm": 135.0,
            "ceiling_height_m": 3.2,
            "floors_total": 6,
            "floor_num": 1,
            "wall_material": "brick",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": False,
            "work_hours_per_week": 64.0,
            "staff_count": 6,
            "monthly_visitors": 5100,
            "responsible_name": "Морозов Д.В. (тестовые данные)",
            "responsible_phone": "+7 (900) 000-19-13",
            "custom_fields": {"uk_company_name": "ТСЖ Загородный-42 (тест)", "has_night_security_alarm": True},
            "equipment": [
                {"category": "lighting", "name": "Светильники ЛПО 4x18", "quantity": 20, "power_kw": 0.072, "avg_hours_per_day": 11.0, "heat_emission_ratio": 0.85},
                {"category": "cash_desk", "name": "АРМ оператора ОПС + ФР", "quantity": 4, "power_kw": 0.24, "avg_hours_per_day": 10.5, "heat_emission_ratio": 0.90},
                {"category": "it_server", "name": "Серверная стойка + ИБП", "quantity": 1, "power_kw": 0.55, "avg_hours_per_day": 24.0, "heat_emission_ratio": 0.95},
            ],
        },
        {
            "postal_code": "183038",
            "name": "ОПС № 183038 Мурманск (Кейс АХД: перетоп + старые окна)",
            "region_code": "RU-MUR",
            "office_type": "mkd_builtin",
            "address": "г. Мурманск, пр-кт Ленина, д. 82 (синтетика)",
            "lat": 68.9707,
            "lon": 33.0749,
            "area_sqm": 150.0,
            "ceiling_height_m": 3.1,
            "floors_total": 5,
            "floor_num": 1,
            "wall_material": "panel",
            "window_type": "wood_old",
            "has_cold_extension": True,
            "heating_source": "central_tso",
            "has_weather_automation": False,
            "work_hours_per_week": 60.0,
            "staff_count": 7,
            "monthly_visitors": 4800,
            "responsible_name": "Северов А.П. (тестовые данные)",
            "responsible_phone": "+7 (900) 000-18-38",
            "custom_fields": {"uk_company_name": "АО Мурманэнергосбыт (тест)", "has_night_security_alarm": True},
            "equipment": [
                {"category": "lighting", "name": "Светильники ЛПО 4x18", "quantity": 22, "power_kw": 0.072, "avg_hours_per_day": 12.0, "heat_emission_ratio": 0.85},
                {"category": "thermal_curtain", "name": "Тепловая завеса 6 кВт (требует ТО)", "quantity": 1, "power_kw": 6.0, "avg_hours_per_day": 5.0, "heat_emission_ratio": 0.98, "condition_status": "wear"},
                {"category": "cash_desk", "name": "АРМ оператора ОПС", "quantity": 4, "power_kw": 0.22, "avg_hours_per_day": 10.0, "heat_emission_ratio": 0.90},
            ],
        },
        {
            "postal_code": "354000",
            "name": "ОПС № 354000 Сочи (Кейс АХД: утечка ХВС и летний пик HVAC)",
            "region_code": "RU-KDA",
            "office_type": "standalone",
            "address": "г. Сочи, ул. Воровского, д. 1/2 (синтетика)",
            "lat": 43.5855,
            "lon": 39.7231,
            "area_sqm": 145.0,
            "ceiling_height_m": 3.3,
            "floors_total": 2,
            "floor_num": 1,
            "wall_material": "monolith",
            "window_type": "pvc_single",
            "has_cold_extension": False,
            "heating_source": "central_tso",
            "has_weather_automation": True,
            "work_hours_per_week": 66.0,
            "staff_count": 7,
            "monthly_visitors": 6900,
            "responsible_name": "Южина М.С. (тестовые данные)",
            "responsible_phone": "+7 (900) 000-35-40",
            "custom_fields": {"uk_company_name": "МУП Сочиводоканал (тест)", "has_night_security_alarm": True},
            "equipment": [
                {"category": "hvac", "name": "Сплит-системы зала обслуживания", "quantity": 3, "power_kw": 2.4, "avg_hours_per_day": 9.0, "heat_emission_ratio": 0.30},
                {"category": "lighting", "name": "Светодиодные панели LED 36 Вт", "quantity": 16, "power_kw": 0.036, "avg_hours_per_day": 11.0, "heat_emission_ratio": 0.65},
                {"category": "cash_desk", "name": "АРМ оператора ОПС", "quantity": 5, "power_kw": 0.22, "avg_hours_per_day": 11.0, "heat_emission_ratio": 0.90},
            ],
        },
    ]

    readings: list[dict[str, Any]] = []
    for off in offices:
        pcode = off["postal_code"]
        rcode_reg = off["region_code"]
        temps = temp_by_region[rcode_reg]

        acc_elec = 12000.0
        acc_heat = 85.0
        acc_water = 410.0

        for idx, per in enumerate(periods):
            t_out = temps[idx]
            # Электроэнергия
            base_elec = 1280.0 + (450.0 if (rcode_reg == "RU-KDA" and t_out > 22.0) else 0.0)
            night_pct = 18.0
            if pcode == "190013" and per in ("2026-10", "2026-11"):
                base_elec = 2980.0  # в 2.2 раза выше близнеца 190000!
                night_pct = 62.0    # классический ночной майнинг/подключение соседей в МКД!

            acc_elec = round(acc_elec + base_elec, 1)
            readings.append(
                {
                    "postal_code": pcode,
                    "resource_code": "electricity",
                    "period": per,
                    "reading_value": acc_elec,
                    "consumption": base_elec,
                    "night_share_pct": night_pct,
                    "outdoor_temp_c": t_out,
                    "indoor_temp_c": 21.5,
                    "source": "manual",
                }
            )

            # Тепловая энергия (в отопительные месяцы t_out < 10°C)
            heat_cons = 0.0
            indoor_t = 20.5
            if t_out < 10.5:
                hdd = max(1.0, (20.0 - t_out)) * 30.0
                heat_cons = round(off["area_sqm"] * hdd * 0.000043, 3)
                if pcode == "183038":
                    heat_cons = round(heat_cons * 1.44, 3)  # +44% перетоп и старые окна!
                    indoor_t = 26.4

            acc_heat = round(acc_heat + heat_cons, 3)
            readings.append(
                {
                    "postal_code": pcode,
                    "resource_code": "heat",
                    "period": per,
                    "reading_value": acc_heat,
                    "consumption": heat_cons,
                    "night_share_pct": 45.0,
                    "outdoor_temp_c": t_out,
                    "indoor_temp_c": indoor_t,
                    "source": "manual",
                }
            )

            # Холодная вода
            water_cons = 14.5
            if pcode == "354000" and per == "2026-11":
                water_cons = 51.0  # скрытая утечка ХВС x3.5!
            acc_water = round(acc_water + water_cons, 2)
            readings.append(
                {
                    "postal_code": pcode,
                    "resource_code": "cold_water",
                    "period": per,
                    "reading_value": acc_water,
                    "consumption": water_cons,
                    "night_share_pct": 12.0 if water_cons < 25 else 54.0,
                    "outdoor_temp_c": t_out,
                    "indoor_temp_c": indoor_t,
                    "source": "manual",
                }
            )

    tasks = [
        {
            "postal_code": "190013",
            "task_type": "verification",
            "title": "Внеплановая проверка счётчика ЭЭ и осмотр ВРУ подвала МКД",
            "contractor_name": "Служба безопасности + Энергоконтроль СЗ",
            "scheduled_date": "2026-11-18",
            "status": "overdue",
            "cost_rub": 0.0,
            "notes": "Подозрение на несанкционированное ночное подключение (доля ночи 62%).",
        },
        {
            "postal_code": "183038",
            "task_type": "maintenance",
            "title": "Регулировка элеваторного узла отопления и ревизия тепловой завесы",
            "contractor_name": "ООО АрктикТеплоСервис (тест)",
            "scheduled_date": "2026-11-29",
            "status": "planned",
            "cost_rub": 14500.0,
            "notes": "Устранение перетопа (26.4 °C в клиентском зале).",
        },
        {
            "postal_code": "354000",
            "task_type": "repair",
            "title": "Устранение скрытой утечки запорной арматуры санузла ХВС",
            "contractor_name": "АХД Южного макрорегиона",
            "scheduled_date": "2026-11-27",
            "status": "planned",
            "cost_rub": 6500.0,
            "notes": "Скачок расхода ХВС до 51 м³/мес.",
        },
        {
            "postal_code": "190000",
            "task_type": "cleaning",
            "title": "Ежемесячная генеральная уборка клиентского зала и витражей",
            "contractor_name": "ООО Чистый Город (тест)",
            "scheduled_date": "2026-11-15",
            "completed_date": "2026-11-15",
            "status": "done",
            "cost_rub": 8200.0,
            "notes": "Выполнено по графику без замечаний.",
        },
    ]

    return {
        "regions": regions,
        "post_offices": offices,
        "meter_readings": readings,
        "maintenance_tasks": tasks,
        "demo_users": [dict(u) for u in DEFAULT_DEMO_USERS],
    }


def _load_dataset_into_db(
    db: Session,
    dataset: dict[str, Any],
    res_by_code: dict[str, ResourceType],
) -> None:
    # 1. Регионы
    region_by_code: dict[str, Region] = {}
    region_by_ext_id: dict[int, Region] = {}
    for idx, r_raw in enumerate(dataset.get("regions", []), start=1):
        rcode_str = str(r_raw["code"])
        default_macro, default_ufps = REGION_HIERARCHY_DEFAULTS.get(
            rcode_str, ("Макрорегион Центр", f"УФПС ({r_raw['name']})")
        )
        reg = Region(
            code=rcode_str,
            name=str(r_raw["name"]),
            macroregion=r_raw.get("macroregion") or default_macro,
            ufps_name=r_raw.get("ufps_name") or default_ufps,
            climate_zone=str(r_raw.get("climate_zone", "temperate")),
            base_indoor_temp_c=float(r_raw.get("base_indoor_temp_c", 20.0)),
            heating_season_days=int(r_raw.get("heating_season_days", 205)),
        )
        db.add(reg)
        db.flush()
        region_by_code[reg.code] = reg
        region_by_ext_id[int(r_raw.get("id", idx))] = reg

    if not region_by_code:
        default_reg = Region(
            code="RU-SPE",
            name="г. Санкт-Петербург и ЛО",
            macroregion="Макрорегион Северо-Запад",
            ufps_name="УФПС г. Санкт-Петербурга и Ленинградской области",
            climate_zone="temperate",
            base_indoor_temp_c=20.0,
            heating_season_days=210,
        )
        db.add(default_reg)
        db.flush()
        region_by_code[default_reg.code] = default_reg
        region_by_ext_id[1] = default_reg

    first_region = next(iter(region_by_code.values()))

    # 2. Тарифы (из датасета или региональные дефолты)
    raw_tariffs = dataset.get("tariffs") or []
    all_tariffs: list[Tariff] = []
    tariff_keys: set[tuple[int, int]] = set()

    if raw_tariffs:
        for t_raw in raw_tariffs:
            reg = (
                region_by_code.get(str(t_raw.get("region_code", "")))
                or region_by_ext_id.get(int(t_raw.get("region_id", 0) or 0))
                or first_region
            )
            rcode = str(t_raw.get("resource_code", "electricity"))
            rt = res_by_code.get(rcode)
            if not rt:
                continue
            tf = Tariff(
                region_id=reg.id,
                resource_type_id=rt.id,
                price_per_unit_rub=float(t_raw.get("price_per_unit_rub", DEFAULT_TARIFF_PRICES.get(rcode, 7.0))),
                night_price_rub=float(t_raw["night_price_rub"]) if t_raw.get("night_price_rub") is not None else None,
                valid_from=(
                    "2025-01-01"
                    if str(t_raw.get("valid_from", "")) in ("", "2026-01-01")
                    else str(t_raw["valid_from"])
                ),
            )
            db.add(tf)
            db.flush()
            all_tariffs.append(tf)
            tariff_keys.add((reg.id, rt.id))

    regional_multiplier = {"RU-MUR": 1.18, "RU-SPE": 1.0, "RU-MOW": 1.06, "RU-KDA": 0.96}
    for reg in region_by_code.values():
        mult = regional_multiplier.get(reg.code, 1.0)
        for rcode, rt in res_by_code.items():
            if (reg.id, rt.id) not in tariff_keys:
                day_price = round(DEFAULT_TARIFF_PRICES.get(rcode, 7.0) * mult, 2)
                night_price = round(day_price * 0.58, 2) if rcode == "electricity" else None
                tf = Tariff(
                    region_id=reg.id,
                    resource_type_id=rt.id,
                    price_per_unit_rub=day_price,
                    night_price_rub=night_price,
                    valid_from="2025-01-01",
                )
                db.add(tf)
                db.flush()
                all_tariffs.append(tf)
                tariff_keys.add((reg.id, rt.id))

    # 3. Отделения и оборудование
    raw_offices = dataset.get("post_offices") or dataset.get("offices") or []
    office_by_postal: dict[str, PostOffice] = {}
    office_by_ext_id: dict[int, PostOffice] = {}

    for idx, o_raw in enumerate(raw_offices, start=1):
        reg = (
            region_by_code.get(str(o_raw.get("region_code", "")))
            or region_by_ext_id.get(int(o_raw.get("region_id", 0) or 0))
            or first_region
        )
        o_type = str(o_raw.get("office_type", "urban_standard"))
        h_src = str(o_raw.get("heating_source", "central_tso"))
        cf_raw = dict(o_raw.get("custom_fields") or {})
        pcode_str = str(o_raw["postal_code"])
        is_partial_1c = (pcode_str in PARTIAL_1C_POSTAL_CODES) or (idx > 30 and (idx - 31) % 3 != 2)
        own_type = None if is_partial_1c else (
            o_raw.get("ownership_type") or (
                "rented_mkd" if o_type == "mkd_builtin" else "own_building"
            )
        )
        default_tso_name, default_tso_sched = REGION_TSO_DEFAULTS.get(
            reg.code, ("Региональная ТСО", "95/70")
        )
        resp_phone = str(o_raw.get("responsible_phone", "+7 (900) 000-00-00"))
        if is_partial_1c:
            tso_name = None
            tso_contract = None
            tso_sched = None
            floor_plan = None
            cf_raw.pop("tso_contract_number", None)
            if idx > 30:
                cf_raw["partial_1c_import"] = True
        else:
            tso_name = o_raw.get("tso_name") or (default_tso_name if h_src == "central_tso" else None)
            tso_contract = o_raw.get("tso_contract_number") or cf_raw.get("tso_contract_number") or (
                f"ТСО-{pcode_str}/26" if h_src == "central_tso" else None
            )
            tso_sched = o_raw.get("tso_temp_schedule") or (default_tso_sched if h_src == "central_tso" else None)
            floor_plan = o_raw.get("floor_plan_json") or {
                "zones": [
                    {"code": "client_hall", "title": "Клиентский зал", "area_sqm": round(float(o_raw.get("area_sqm", 120.0)) * 0.6, 1)},
                    {"code": "tech", "title": "Узел ввода и подсобная зона", "area_sqm": round(float(o_raw.get("area_sqm", 120.0)) * 0.4, 1)},
                ]
            }
            cf_raw.setdefault("uk_company_name", tso_name or default_tso_name)
            cf_raw.setdefault("has_night_security_alarm", True)

        off = PostOffice(
            postal_code=pcode_str,
            name=str(o_raw["name"]),
            region_id=reg.id,
            office_type=o_type,
            ownership_type=own_type,
            tso_name=tso_name,
            tso_contract_number=tso_contract,
            tso_temp_schedule=tso_sched,
            address=str(o_raw.get("address", f"ОПС {pcode_str} (синтетика)")),
            lat=float(o_raw["lat"]) if o_raw.get("lat") is not None else None,
            lon=float(o_raw["lon"]) if o_raw.get("lon") is not None else None,
            area_sqm=float(o_raw.get("area_sqm", 120.0)),
            ceiling_height_m=float(o_raw.get("ceiling_height_m", 3.0)),
            floors_total=int(o_raw.get("floors_total", 1)),
            floor_num=int(o_raw.get("floor_num", 1)),
            wall_material=str(o_raw.get("wall_material", "brick")),
            window_type=str(o_raw.get("window_type", "pvc_single")),
            has_cold_extension=bool(o_raw.get("has_cold_extension", False)),
            heating_source=h_src,
            has_weather_automation=bool(o_raw.get("has_weather_automation", False)),
            work_hours_per_week=float(o_raw.get("work_hours_per_week", 60.0)),
            staff_count=int(o_raw.get("staff_count", 5)),
            monthly_visitors=int(o_raw.get("monthly_visitors", 3500)),
            responsible_name=o_raw.get("responsible_name", "Иванов И.И. (тестовые данные)"),
            responsible_phone=resp_phone,
            photo_url=o_raw.get("photo_url"),
            floor_plan_json=floor_plan,
            custom_fields=cf_raw,
        )
        db.add(off)
        db.flush()
        office_by_postal[off.postal_code] = off
        office_by_ext_id[int(o_raw.get("id", idx))] = off

        for eq_raw in o_raw.get("equipment") or []:
            db.add(
                OfficeEquipment(
                    office_id=off.id,
                    category=str(eq_raw.get("category", "lighting")),
                    name=str(eq_raw.get("name", "Оборудование ОПС")),
                    quantity=int(eq_raw.get("quantity", 1)),
                    power_kw=float(eq_raw.get("power_kw", 0.1)),
                    avg_hours_per_day=float(eq_raw.get("avg_hours_per_day", 10.0)),
                    heat_emission_ratio=float(eq_raw.get("heat_emission_ratio", 0.85)),
                    condition_status=str(eq_raw.get("condition_status", "ok")),
                    custom_fields=eq_raw.get("custom_fields") or {},
                )
            )

    for eq_raw in dataset.get("office_equipment") or []:
        off = (
            office_by_postal.get(str(eq_raw.get("postal_code", "")))
            or office_by_ext_id.get(int(eq_raw.get("office_id", 0) or 0))
        )
        if off:
            db.add(
                OfficeEquipment(
                    office_id=off.id,
                    category=str(eq_raw.get("category", "lighting")),
                    name=str(eq_raw.get("name", "Оборудование ОПС")),
                    quantity=int(eq_raw.get("quantity", 1)),
                    power_kw=float(eq_raw.get("power_kw", 0.1)),
                    avg_hours_per_day=float(eq_raw.get("avg_hours_per_day", 10.0)),
                    heat_emission_ratio=float(eq_raw.get("heat_emission_ratio", 0.85)),
                    condition_status=str(eq_raw.get("condition_status", "ok")),
                    custom_fields=eq_raw.get("custom_fields") or {},
                )
            )

    # 4. Приборы учёта (из датасета + автосоздание под базовые ресурсы каждого ОПС)
    meter_by_office_res: dict[tuple[int, int], Meter] = {}
    meter_by_ext_id: dict[int, Meter] = {}

    for idx, m_raw in enumerate(dataset.get("meters") or [], start=1):
        off = (
            office_by_postal.get(str(m_raw.get("postal_code", "")))
            or office_by_ext_id.get(int(m_raw.get("office_id", 0) or 0))
        )
        rcode = str(m_raw.get("resource_code", "electricity"))
        rt = res_by_code.get(rcode)
        if not off or not rt:
            continue
        meter = Meter(
            office_id=off.id,
            resource_type_id=rt.id,
            serial_number=str(m_raw.get("serial_number") or f"{rcode[:2].upper()}-{off.postal_code}-01"),
            install_location=m_raw.get("install_location", "Узел ввода ОПС"),
            installed_at=str(m_raw.get("installed_at", "2023-05-01")),
            next_verification_date=str(m_raw.get("next_verification_date", "2027-05-01")),
            is_active=bool(m_raw.get("is_active", True)),
        )
        db.add(meter)
        db.flush()
        meter_by_office_res[(off.id, rt.id)] = meter
        meter_by_ext_id[int(m_raw.get("id", idx))] = meter

    prefix_ru = {"electricity": "ЭЭ", "heat": "ТЭ", "cold_water": "ХВ", "hot_water": "ГВ", "gas": "ГЗ"}
    for off in office_by_postal.values():
        default_codes = ["electricity", "cold_water"]
        if off.heating_source == "central_tso":
            default_codes.append("heat")
        elif off.heating_source == "own_gas_boiler":
            default_codes.append("gas")
        for rcode in default_codes:
            rt = res_by_code[rcode]
            if (off.id, rt.id) not in meter_by_office_res:
                verif_date = "2026-11-10" if off.postal_code == "190013" and rcode == "electricity" else "2027-09-01"
                meter = Meter(
                    office_id=off.id,
                    resource_type_id=rt.id,
                    serial_number=f"{prefix_ru.get(rcode, 'ПУ')}-{off.postal_code}-01",
                    install_location="ВРУ / узел ввода ОПС",
                    installed_at="2022-09-01",
                    next_verification_date=verif_date,
                    is_active=True,
                )
                db.add(meter)
                db.flush()
                meter_by_office_res[(off.id, rt.id)] = meter

    # 5. Помесячные показания
    raw_readings = dataset.get("meter_readings") or dataset.get("readings") or []
    for r_raw in raw_readings:
        off = (
            office_by_postal.get(str(r_raw.get("postal_code", "")))
            or office_by_ext_id.get(int(r_raw.get("office_id", 0) or 0))
        )
        rcode = str(r_raw.get("resource_code", "electricity"))
        rt = res_by_code.get(rcode)
        if not off or not rt:
            continue

        meter = (
            meter_by_ext_id.get(int(r_raw.get("meter_id", 0) or 0))
            or meter_by_office_res.get((off.id, rt.id))
        )
        if not meter:
            meter = Meter(
                office_id=off.id,
                resource_type_id=rt.id,
                serial_number=f"{prefix_ru.get(rcode, 'ПУ')}-{off.postal_code}-01",
                install_location="Узел ввода ОПС",
                installed_at="2022-09-01",
                next_verification_date="2027-09-01",
                is_active=True,
            )
            db.add(meter)
            db.flush()
            meter_by_office_res[(off.id, rt.id)] = meter

        cons = max(0.0, float(r_raw.get("consumption", 0.0)))
        r_val = float(r_raw.get("reading_value", cons))
        night_pct = float(r_raw.get("night_share_pct", r_raw.get("night_Share_pct", 20.0)))
        period_str = str(r_raw["period"])

        tf = select_tariff_for_period(all_tariffs, off.region_id, rt.id, period=period_str)
        if r_raw.get("cost_rub") is not None:
            cost_rub = round(float(r_raw["cost_rub"]), 2)
        elif tf:
            if tf.night_price_rub is not None and rcode == "electricity":
                nf = max(0.0, min(100.0, night_pct)) / 100.0
                cost_rub = round(cons * ((1.0 - nf) * tf.price_per_unit_rub + nf * tf.night_price_rub), 2)
            else:
                cost_rub = round(cons * tf.price_per_unit_rub, 2)
        else:
            cost_rub = round(cons * DEFAULT_TARIFF_PRICES.get(rcode, 7.0), 2)

        db.add(
            MeterReading(
                meter_id=meter.id,
                office_id=off.id,
                resource_type_id=rt.id,
                period=period_str,
                reading_value=r_val,
                consumption=cons,
                night_share_pct=night_pct,
                outdoor_temp_c=float(r_raw["outdoor_temp_c"]) if r_raw.get("outdoor_temp_c") is not None else None,
                indoor_temp_c=float(r_raw["indoor_temp_c"]) if r_raw.get("indoor_temp_c") is not None else None,
                supply_temp_c=float(r_raw["supply_temp_c"]) if r_raw.get("supply_temp_c") is not None else None,
                return_temp_c=float(r_raw["return_temp_c"]) if r_raw.get("return_temp_c") is not None else None,
                cost_rub=cost_rub,
                source=str(r_raw.get("source", "manual")),
                anomaly_detected=bool(r_raw.get("anomaly_detected", False)),
                created_by="seed_loader",
            )
        )

    # 6. Задачи эксплуатации и ТО
    for t_raw in dataset.get("maintenance_tasks") or dataset.get("tasks") or []:
        off = (
            office_by_postal.get(str(t_raw.get("postal_code", "")))
            or office_by_ext_id.get(int(t_raw.get("office_id", 0) or 0))
        )
        if not off:
            continue
        db.add(
            MaintenanceTask(
                office_id=off.id,
                task_type=str(t_raw.get("task_type", "maintenance")),
                title=str(t_raw.get("title", "Плановое обслуживание ОПС")),
                contractor_name=t_raw.get("contractor_name"),
                scheduled_date=str(t_raw.get("scheduled_date", "2026-11-30")),
                completed_date=t_raw.get("completed_date"),
                status=str(t_raw.get("status", "planned")),
                cost_rub=float(t_raw.get("cost_rub", 0.0)),
                notes=t_raw.get("notes"),
                custom_fields=t_raw.get("custom_fields") or {},
            )
        )

    # 7. Предзаполненные аномалии из генератора (если генератор вернул их явно)
    for a_raw in dataset.get("anomalies") or []:
        off = (
            office_by_postal.get(str(a_raw.get("postal_code", "")))
            or office_by_ext_id.get(int(a_raw.get("office_id", 0) or 0))
        )
        rcode = str(a_raw.get("resource_code", "electricity"))
        rt = res_by_code.get(rcode)
        if not off or not rt:
            continue
        sav_m = float(a_raw.get("potential_saving_rub_month", 0.0))
        sav_y = float(a_raw.get("potential_saving_rub_year", sav_m * 12.0))
        db.add(
            Anomaly(
                office_id=off.id,
                resource_type_id=rt.id,
                period=str(a_raw.get("period", "2026-11")),
                severity=str(a_raw.get("severity", "high")),
                target_department=str(a_raw.get("target_department", "maintenance")),
                anomaly_code=str(a_raw.get("anomaly_code", "overconsumption")),
                actual_value=float(a_raw.get("actual_value", 0.0)),
                expected_twin_value=float(a_raw.get("expected_twin_value", 0.0)),
                overconsumption_pct=float(a_raw.get("overconsumption_pct", 0.0)),
                potential_saving_rub_month=sav_m,
                potential_saving_rub_year=sav_y,
                explanation_ru=str(a_raw.get("explanation_ru", "")),
                recommended_action_ru=str(a_raw.get("recommended_action_ru", "")),
                est_capex_rub=float(a_raw.get("est_capex_rub", 0.0)),
                payback_months=float(a_raw.get("payback_months", 0.0)),
                status=str(a_raw.get("status", "open")),
            )
        )

    # 8. Демо-пользователи (5 ролей)
    _ensure_demo_users(
        db=db,
        dataset=dataset,
        region_by_code=region_by_code,
        region_by_ext_id=region_by_ext_id,
        office_by_postal=office_by_postal,
        office_by_ext_id=office_by_ext_id,
    )

    # Стартовая запись неизменяемого аудит-лога
    db.add(
        AuditLog(
            user_role="admin",
            username="system_bootstrap",
            action="seed_initialized",
            entity_type="post_office",
            entity_id=None,
            diff_json={"offices_loaded": len(office_by_postal), "synthetic_only": True},
            ip_masked="127.0.0.***",
        )
    )
    db.commit()


def _ensure_maintenance_created_at_column(db: Session) -> None:
    bind = db.get_bind() or engine
    insp = inspect(bind)
    if not insp.has_table("maintenance_tasks"):
        return
    cols = {c["name"] for c in insp.get_columns("maintenance_tasks")}
    if "created_at" in cols:
        return
    if bind.dialect.name == "postgresql":
        db.execute(
            text("ALTER TABLE maintenance_tasks ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()")
        )
    else:
        db.execute(text("ALTER TABLE maintenance_tasks ADD COLUMN created_at DATETIME"))
        db.execute(
            text("UPDATE maintenance_tasks SET created_at = CURRENT_TIMESTAMP WHERE created_at IS NULL")
        )
    db.commit()


def _ensure_schema_columns(db: Session) -> None:
    """Идемпотентная миграция новых столбцов для SQLite и PostgreSQL без Alembic."""
    _ensure_maintenance_created_at_column(db)
    bind = db.get_bind() or engine
    insp = inspect(bind)
    is_pg = bind.dialect.name == "postgresql"

    migrations: list[tuple[str, list[tuple[str, str, str]]]] = [
        (
            "regions",
            [
                ("macroregion", "VARCHAR(128)", "VARCHAR(128)"),
                ("ufps_name", "VARCHAR(160)", "VARCHAR(160)"),
            ],
        ),
        (
            "post_offices",
            [
                ("ownership_type", "VARCHAR(32)", "VARCHAR(32)"),
                ("tso_name", "VARCHAR(200)", "VARCHAR(200)"),
                ("tso_contract_number", "VARCHAR(64)", "VARCHAR(64)"),
                ("tso_temp_schedule", "VARCHAR(32)", "VARCHAR(32)"),
            ],
        ),
        (
            "meter_readings",
            [
                ("supply_temp_c", "DOUBLE PRECISION", "FLOAT"),
                ("return_temp_c", "DOUBLE PRECISION", "FLOAT"),
            ],
        ),
    ]

    changed = False
    for table_name, col_defs in migrations:
        if not insp.has_table(table_name):
            continue
        existing = {c["name"] for c in insp.get_columns(table_name)}
        for col_name, pg_type, sqlite_type in col_defs:
            if col_name in existing:
                continue
            if is_pg:
                db.execute(text(f"ALTER TABLE {table_name} ADD COLUMN IF NOT EXISTS {col_name} {pg_type}"))
            else:
                db.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {sqlite_type}"))
            changed = True
    if changed:
        db.commit()


def _backfill_hierarchy_and_tso(db: Session) -> None:
    """Заполняет иерархию макрорегионов/УФПС и базовые поля ТСО/владения на существующих записях."""
    changed = False
    regions = db.scalars(select(Region)).all()
    reg_by_id = {r.id: r for r in regions}
    for reg in regions:
        default_macro, default_ufps = REGION_HIERARCHY_DEFAULTS.get(
            reg.code, ("Макрорегион Центр", f"УФПС ({reg.name})")
        )
        if not reg.macroregion:
            reg.macroregion = default_macro
            changed = True
        if not reg.ufps_name:
            reg.ufps_name = default_ufps
            changed = True

    for off in db.scalars(select(PostOffice)).all():
        reg = reg_by_id.get(off.region_id)
        reg_code = reg.code if reg else ""
        is_partial_office = (
            off.postal_code in PARTIAL_1C_POSTAL_CODES
            or bool((off.custom_fields or {}).get("partial_1c_import"))
        )
        if not off.ownership_type and not is_partial_office:
            off.ownership_type = "rented_mkd" if off.office_type == "mkd_builtin" else "own_building"
            changed = True
        if off.heating_source == "central_tso" and not is_partial_office:
            default_tso_name, default_tso_sched = REGION_TSO_DEFAULTS.get(
                reg_code, ("Региональная ТСО", "95/70")
            )
            if not off.tso_name:
                off.tso_name = default_tso_name
                changed = True
            if not off.tso_contract_number:
                cf = off.custom_fields or {}
                off.tso_contract_number = str(cf.get("tso_contract_number") or f"ТСО-{off.postal_code}/26")
                changed = True
            if not off.tso_temp_schedule:
                off.tso_temp_schedule = default_tso_sched
                changed = True

    # Выравнивание двухзонной стоимости ЭЭ и даты старта базовых тарифов на ранее созданных БД
    all_tariffs = list(db.scalars(select(Tariff)).all())
    tariffs_by_region_res: dict[tuple[int, int], list[Tariff]] = {}
    for tf in all_tariffs:
        tariffs_by_region_res.setdefault((tf.region_id, tf.resource_type_id), []).append(tf)
    for grp in tariffs_by_region_res.values():
        if len(grp) == 1 and grp[0].valid_from == "2026-01-01":
            grp[0].valid_from = "2025-01-01"
            changed = True

    elec_rt = db.scalar(select(ResourceType).where(ResourceType.code == "electricity"))
    if elec_rt is not None:
        office_reg_map = {o.id: o.region_id for o in db.scalars(select(PostOffice)).all()}
        seed_elec_readings = db.scalars(
            select(MeterReading).where(
                MeterReading.resource_type_id == elec_rt.id,
                MeterReading.created_by == "seed_loader",
            )
        ).all()
        for r in seed_elec_readings:
            reg_id = office_reg_map.get(r.office_id)
            if reg_id is None:
                continue
            tf = select_tariff_for_period(all_tariffs, reg_id, elec_rt.id, period=r.period)
            if tf and tf.night_price_rub is not None and r.consumption is not None:
                nf = max(0.0, min(100.0, float(r.night_share_pct or 0.0))) / 100.0
                expected_cost = round(
                    float(r.consumption) * ((1.0 - nf) * float(tf.price_per_unit_rub) + nf * float(tf.night_price_rub)),
                    2,
                )
                if abs(float(r.cost_rub or 0.0) - expected_cost) > 0.02:
                    r.cost_rub = expected_cost
                    changed = True

    if changed:
        db.commit()


def _ensure_demo_users(
    db: Session,
    dataset: dict[str, Any] | None = None,
    region_by_code: dict[str, Region] | None = None,
    region_by_ext_id: dict[int, Region] | None = None,
    office_by_postal: dict[str, PostOffice] | None = None,
    office_by_ext_id: dict[int, PostOffice] | None = None,
) -> None:
    settings = get_settings()
    demo_password = settings.DEMO_DEFAULT_PASSWORD.strip()
    reg_code_map = region_by_code or {r.code: r for r in db.scalars(select(Region)).all()}
    reg_ext_map = region_by_ext_id or {}
    off_postal_map = office_by_postal or {o.postal_code: o for o in db.scalars(select(PostOffice)).all()}
    off_ext_map = office_by_ext_id or {}

    raw_users = (dataset.get("demo_users") if dataset else None) or DEFAULT_DEMO_USERS
    for u_raw in raw_users:
        username = str(u_raw.get("username", "")).strip()
        if not username:
            continue

        hint = _DEMO_USER_HINTS.get(username, {})
        reg_obj: Region | None = None
        if u_raw.get("region_code"):
            reg_obj = reg_code_map.get(str(u_raw["region_code"]))
        if reg_obj is None and u_raw.get("region_id") is not None:
            reg_obj = reg_ext_map.get(int(u_raw["region_id"]))
        if reg_obj is None and hint.get("region_code"):
            reg_obj = reg_code_map.get(str(hint["region_code"]))

        off_obj: PostOffice | None = None
        if u_raw.get("postal_code"):
            off_obj = off_postal_map.get(str(u_raw["postal_code"]))
        if off_obj is None and u_raw.get("office_id") is not None:
            off_obj = off_ext_map.get(int(u_raw["office_id"]))
        if off_obj is None and hint.get("postal_code"):
            off_obj = off_postal_map.get(str(hint["postal_code"]))

        existing = db.scalar(select(User).where(User.username == username))
        if existing is None:
            pwd_hash = hash_password(demo_password) if demo_password else "demo-disabled"
            db.add(
                User(
                    username=username,
                    full_name=str(u_raw.get("full_name", username)),
                    role=str(u_raw.get("role", "office_staff")),
                    region_id=reg_obj.id if reg_obj else None,
                    office_id=off_obj.id if off_obj else None,
                    password_hash=pwd_hash,
                )
            )
        elif existing.password_hash == "demo-disabled" and demo_password:
            existing.password_hash = hash_password(demo_password)

    db.commit()


def init_and_seed_db(db: Session) -> None:
    """Создаёт таблицы БД и наполняет стартовым демо-миром, если база пуста."""
    settings = get_settings()
    bind = db.get_bind() or engine
    Base.metadata.create_all(bind=bind)
    _ensure_schema_columns(db)
    res_by_code = _ensure_base_catalogs(db)
    db.commit()

    offices_cnt = db.scalar(select(func.count(PostOffice.id))) or 0
    if offices_cnt == 0:
        seed_offices = max(4, min(150, int(settings.SEED_OFFICE_COUNT)))
        seed_months = max(12, min(24, int(settings.SEED_MONTHS)))
        dataset: dict[str, Any] | None = None
        try:
            from data.generate_seed import generate_dataset  # type: ignore

            candidate = generate_dataset(office_count=seed_offices, months=seed_months)
            if isinstance(candidate, dict) and (candidate.get("post_offices") or candidate.get("offices")):
                dataset = candidate
                logger.info(
                    "Загружен синтетический датасет (%s ОПС × %s мес.) из data.generate_seed.",
                    seed_offices,
                    seed_months,
                )
        except Exception as exc:
            logger.info(
                "Модуль data.generate_seed недоступен (%s) — загружается резервный сид.",
                exc,
            )

        if dataset is None:
            dataset = _build_fallback_dataset()

        _load_dataset_into_db(db, dataset, res_by_code)
    else:
        _backfill_hierarchy_and_tso(db)
        _ensure_demo_users(db)

    run_anomaly_detection(db)


def reset_and_reseed_demo_db(
    db: Session,
    office_count: int = 60,
    months: int = 18,
) -> dict[str, int]:
    """Очищает рабочие таблицы демо-стенда и заново наполняет БД синтетическим датасетом заданного объёма."""
    from sqlalchemy import delete

    safe_offices = max(10, min(150, int(office_count)))
    safe_months = max(12, min(24, int(months)))

    db.execute(delete(User))
    db.execute(delete(MaintenanceTask))
    db.execute(delete(Anomaly))
    db.execute(delete(MeterReading))
    db.execute(delete(Meter))
    db.execute(delete(OfficeEquipment))
    db.execute(delete(PostOffice))
    db.execute(delete(Tariff))
    db.execute(delete(Region))
    db.execute(delete(CustomFieldDef))
    db.execute(delete(DictionaryItem))
    db.execute(delete(ResourceType).where(ResourceType.is_custom.is_(True)))
    db.flush()
    db.expunge_all()

    res_by_code = _ensure_base_catalogs(db)
    db.flush()

    from data.generate_seed import generate_dataset  # type: ignore

    dataset = generate_dataset(office_count=safe_offices, months=safe_months)
    _load_dataset_into_db(db, dataset, res_by_code)
    run_anomaly_detection(db)

    offices_cnt = int(db.scalar(select(func.count(PostOffice.id))) or 0)
    readings_cnt = int(db.scalar(select(func.count(MeterReading.id))) or 0)
    anomalies_cnt = int(
        db.scalar(select(func.count(Anomaly.id)).where(Anomaly.status.in_(["open", "in_progress"]))) or 0
    )
    return {
        "offices_count": offices_cnt,
        "months": safe_months,
        "readings_count": readings_cnt,
        "anomalies_count": anomalies_cnt,
    }
