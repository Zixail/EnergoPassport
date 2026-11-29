from __future__ import annotations

import calendar
import csv
from datetime import date, datetime, timezone
from email.parser import BytesParser
from email.policy import default as email_default_policy
import importlib.util
import io
import re
from statistics import median
from typing import Any, Literal
import uuid
import xml.etree.ElementTree as ET

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.database import get_db
from app.models import Anomaly, Meter, MeterReading, PostOffice, ResourceType, Tariff
from app.rate_limit import rate_limit_ocr
from app.rbac import (
    ActorContext,
    assert_office_scope,
    assert_region_scope,
    get_current_actor,
    is_office_in_actor_scope,
    require_roles,
    write_audit_log,
)
from app.schemas import ImportResult, MeterReadingCreate, MeterReadingOut, OcrResult
from app.services.analytics_engine import (
    DEFAULT_TARIFF_PRICES,
    escape_formula_cell,
    recalculate_anomalies_for_targets,
    select_tariff_for_period,
)

router = APIRouter()

ALLOWED_OCR_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".pdf", ".txt"}

MULTIPART_FILE_OPENAPI: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {"file": {"type": "string", "format": "binary"}},
                }
            }
        },
    }
}

_HAS_MULTIPART = (
    importlib.util.find_spec("multipart") is not None
    or importlib.util.find_spec("python_multipart") is not None
)


async def _extract_uploaded_file(request: Request, max_bytes: int) -> tuple[str, bytes]:
    """Читает загруженный файл через python-multipart (в Docker) или stdlib MIME-парсер (в локальных тестах)."""
    content_len = request.headers.get("content-length")
    if content_len and content_len.isdigit() and int(content_len) > max_bytes + 65536:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Превышен допустимый размер загружаемого файла.",
        )

    if _HAS_MULTIPART:
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Поле 'file' обязательно в multipart/form-data.",
            )
        raw_bytes = await upload.read(max_bytes + 1)  # type: ignore[arg-type]
        if len(raw_bytes) > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Превышен допустимый размер загружаемого файла.",
            )
        fname = getattr(upload, "filename", None) or "upload.bin"
        return str(fname), raw_bytes

    body = await request.body()
    if len(body) > max_bytes + 65536:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Превышен допустимый размер загружаемого файла.",
        )
    ctype = request.headers.get("content-type", "")
    if "multipart/form-data" in ctype:
        mime_raw = f"Content-Type: {ctype}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8") + body
        msg = BytesParser(policy=email_default_policy).parsebytes(mime_raw)
        for part in msg.iter_parts():
            if part.get_param("name", header="content-disposition") == "file":
                payload = part.get_payload(decode=True) or b""
                if len(payload) > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail="Превышен допустимый размер загружаемого файла.",
                    )
                return part.get_filename() or "upload.bin", payload

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Ожидается multipart/form-data с полем 'file'.",
    )


def _reading_to_out(r: MeterReading, res_by_id: dict[int, ResourceType]) -> MeterReadingOut:
    rt = res_by_id.get(r.resource_type_id)
    return MeterReadingOut(
        id=r.id,
        meter_id=r.meter_id,
        office_id=r.office_id,
        resource_code=rt.code if rt else "unknown",
        unit=rt.unit if rt else "",
        period=r.period,
        reading_value=r.reading_value,
        consumption=r.consumption,
        night_share_pct=r.night_share_pct,
        outdoor_temp_c=r.outdoor_temp_c,
        indoor_temp_c=r.indoor_temp_c,
        supply_temp_c=r.supply_temp_c,
        return_temp_c=r.return_temp_c,
        cost_rub=r.cost_rub,
        source=r.source,
        anomaly_detected=r.anomaly_detected,
    )


def _create_or_update_reading_core(
    db: Session,
    payload: MeterReadingCreate,
    actor: ActorContext,
    res_by_id: dict[int, ResourceType],
    recalculate_anomalies: bool = True,
) -> MeterReading:
    meter = db.scalar(
        select(Meter)
        .options(selectinload(Meter.office))
        .where(Meter.id == payload.meter_id)
    )
    if not meter or not meter.office:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Прибор учёта id={payload.meter_id} не найден.",
        )
    assert_office_scope(actor, meter.office)

    settings = get_settings()
    rt = res_by_id.get(meter.resource_type_id)
    rcode = rt.code if rt else "electricity"

    # Читаем актуальные показания из БД (критично для многострочного импорта и проверок AF-1)
    meter_readings = list(
        db.scalars(select(MeterReading).where(MeterReading.meter_id == meter.id)).all()
    )
    existing_periods = [r.period for r in meter_readings]
    max_existing_period = max(existing_periods) if existing_periods else None
    existing_same_period = next((r for r in meter_readings if r.period == payload.period), None)
    old_reading_value = existing_same_period.reading_value if existing_same_period else None
    old_consumption = existing_same_period.consumption if existing_same_period else None

    prev_readings = [r for r in meter_readings if r.period < payload.period]
    prev = max(prev_readings, key=lambda x: (x.period, x.id)) if prev_readings else None

    if prev is not None and not payload.is_meter_replacement:
        diff = payload.reading_value - prev.reading_value
        if diff < 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Показание ({payload.reading_value}) меньше предыдущего периода {prev.period} "
                    f"({prev.reading_value}). Отрицательный расход запрещён без флага замены счётчика."
                ),
            )
        consumption = round(diff, 4)
    else:
        consumption = round(payload.reading_value, 4)

    region_tariffs = list(
        db.scalars(
            select(Tariff).where(
                Tariff.region_id == meter.office.region_id,
                Tariff.resource_type_id == meter.resource_type_id,
            )
        ).all()
    )
    tariff = select_tariff_for_period(
        region_tariffs,
        meter.office.region_id,
        meter.resource_type_id,
        period=payload.period,
    )
    day_price = tariff.price_per_unit_rub if tariff else DEFAULT_TARIFF_PRICES.get(rcode, 7.0)
    if tariff and tariff.night_price_rub is not None and rcode == "electricity":
        nf = max(0.0, min(100.0, payload.night_share_pct)) / 100.0
        cost_rub = round(consumption * ((1.0 - nf) * day_price + nf * tariff.night_price_rub), 2)
    else:
        cost_rub = round(consumption * day_price, 2)

    # Историческая медиана расхода по счётчику (используется для проверок антифрода AF-1)
    hist_vals = [r.consumption for r in meter_readings if r.period != payload.period and r.consumption > 0]
    hist_med = float(median(hist_vals)) if hist_vals else 0.0

    # Правило антифрода AF-1: правка/вставка задним числом, откат счётчика и занижение расхода
    is_backdated = max_existing_period is not None and payload.period < max_existing_period
    antifraud_reasons: list[str] = []
    if existing_same_period is not None and is_backdated:
        antifraud_reasons.append("backdated_period_edit")
    elif existing_same_period is None and is_backdated:
        antifraud_reasons.append("backdated_period_insert")

    if (
        existing_same_period is not None
        and not payload.is_meter_replacement
        and old_reading_value is not None
        and payload.reading_value < old_reading_value
    ):
        antifraud_reasons.append("reading_value_rollback")

    if existing_same_period is not None and old_consumption is not None and old_consumption > 0:
        drop_pct = ((old_consumption - consumption) / old_consumption) * 100.0
        if drop_pct >= settings.ANTIFRAUD_CONSUMPTION_DROP_PCT:
            antifraud_reasons.append("consumption_drop_over_30pct")

    is_edited_or_backdated = (existing_same_period is not None) or is_backdated
    if (
        is_edited_or_backdated
        and hist_med > 0
        and consumption <= hist_med * settings.ANTIFRAUD_MEDIAN_UNDERSTATEMENT_RATIO
    ):
        antifraud_reasons.append("consumption_below_median_threshold")

    if existing_same_period:
        old_val = existing_same_period.reading_value
        existing_same_period.reading_value = payload.reading_value
        existing_same_period.consumption = consumption
        existing_same_period.night_share_pct = payload.night_share_pct
        existing_same_period.outdoor_temp_c = payload.outdoor_temp_c
        existing_same_period.indoor_temp_c = payload.indoor_temp_c
        existing_same_period.supply_temp_c = payload.supply_temp_c
        existing_same_period.return_temp_c = payload.return_temp_c
        existing_same_period.cost_rub = cost_rub
        existing_same_period.source = payload.source
        record = existing_same_period
        audit_action = "reading_updated"
        diff_log: dict[str, Any] = {
            "meter_id": meter.id,
            "period": payload.period,
            "old_reading_value": old_val,
            "new_reading_value": payload.reading_value,
            "consumption": consumption,
        }
    else:
        record = MeterReading(
            meter_id=meter.id,
            office_id=meter.office_id,
            resource_type_id=meter.resource_type_id,
            period=payload.period,
            reading_value=payload.reading_value,
            consumption=consumption,
            night_share_pct=payload.night_share_pct,
            outdoor_temp_c=payload.outdoor_temp_c,
            indoor_temp_c=payload.indoor_temp_c,
            supply_temp_c=payload.supply_temp_c,
            return_temp_c=payload.return_temp_c,
            cost_rub=cost_rub,
            source=payload.source,
            anomaly_detected=False,
            created_by=actor.username,
        )
        db.add(record)
        db.flush()
        audit_action = "reading_created"
        diff_log = {
            "meter_id": meter.id,
            "period": payload.period,
            "reading_value": payload.reading_value,
            "consumption": consumption,
            "cost_rub": cost_rub,
        }

    if recalculate_anomalies:
        recalculate_anomalies_for_targets(
            db, [(meter.office_id, meter.resource_type_id, payload.period)]
        )

    write_audit_log(
        db=db,
        actor=actor,
        action=audit_action,
        entity_type="meter_reading",
        entity_id=record.id,
        diff_json=diff_log,
    )

    if antifraud_reasons:
        write_audit_log(
            db=db,
            actor=actor,
            action="antifraud_reading_tampering",
            entity_type="meter_reading",
            entity_id=record.id,
            diff_json={
                "meter_id": meter.id,
                "office_id": meter.office_id,
                "period": payload.period,
                "reasons": antifraud_reasons,
                "old_reading_value": old_reading_value,
                "new_reading_value": payload.reading_value,
                "old_consumption": old_consumption,
                "new_consumption": consumption,
                "hist_median_consumption": round(hist_med, 4),
                "max_existing_period": max_existing_period,
            },
        )
        existing_af_anom = db.scalar(
            select(Anomaly).where(
                Anomaly.office_id == meter.office_id,
                Anomaly.resource_type_id == meter.resource_type_id,
                Anomaly.period == payload.period,
                Anomaly.anomaly_code == "antifraud_reading_tampering",
                Anomaly.status.in_(["open", "in_progress"]),
            )
        )
        if not existing_af_anom:
            baseline_expected = (
                old_consumption
                if (old_consumption is not None and old_consumption > 0)
                else (hist_med if hist_med > 0 else consumption)
            )
            under_pct = (
                round(((baseline_expected - consumption) / baseline_expected) * 100.0, 1)
                if baseline_expected > 0 and consumption < baseline_expected
                else 0.0
            )
            sav_m_af = round(max(0.0, baseline_expected - consumption) * day_price, 2)
            db.add(
                Anomaly(
                    office_id=meter.office_id,
                    resource_type_id=meter.resource_type_id,
                    period=payload.period,
                    severity="critical",
                    target_department="security",
                    anomaly_code="antifraud_reading_tampering",
                    actual_value=round(consumption, 2),
                    expected_twin_value=round(baseline_expected, 2),
                    overconsumption_pct=under_pct,
                    potential_saving_rub_month=sav_m_af,
                    potential_saving_rub_year=round(sav_m_af * 12.0, 2),
                    explanation_ru=(
                        f"Антифрод AF-1: подозрительная корректировка показаний счётчика {meter.serial_number} "
                        f"за период {payload.period} (причины: {', '.join(antifraud_reasons)}; "
                        f"было {old_reading_value} -> стало {payload.reading_value})."
                    ),
                    recommended_action_ru=(
                        "Службе безопасности (СБ/ИБ) проверить первичные показания прибора учёта "
                        "и основания корректировки задним числом."
                    ),
                    est_capex_rub=0.0,
                    payback_months=0.0,
                    status="open",
                )
            )

    return record


@router.get("/readings", response_model=list[MeterReadingOut], tags=["Meters & Readings"])
def list_readings(
    office_id: int | None = Query(default=None),
    postal_code: str | None = Query(default=None),
    resource_code: str | None = Query(default=None),
    period_from: str | None = Query(default=None),
    period_to: str | None = Query(default=None),
    limit: int | None = Query(default=None, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(get_current_actor),
) -> list[MeterReadingOut]:
    res_types = db.scalars(select(ResourceType)).all()
    res_by_id = {rt.id: rt for rt in res_types}
    res_by_code = {rt.code: rt for rt in res_types}

    stmt = select(MeterReading)
    if office_id is not None:
        stmt = stmt.where(MeterReading.office_id == office_id)
    if postal_code and postal_code.strip():
        q_pcode = f"%{postal_code.strip()}%"
        matching_ids = select(PostOffice.id).where(PostOffice.postal_code.ilike(q_pcode))
        stmt = stmt.where(MeterReading.office_id.in_(matching_ids))
    if resource_code:
        rt = res_by_code.get(resource_code)
        if not rt:
            return []
        stmt = stmt.where(MeterReading.resource_type_id == rt.id)
    if period_from:
        stmt = stmt.where(MeterReading.period >= period_from)
    if period_to:
        stmt = stmt.where(MeterReading.period <= period_to)

    stmt = stmt.order_by(MeterReading.period.desc(), MeterReading.id.desc())
    if offset > 0:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    rows = db.scalars(stmt).all()
    return [_reading_to_out(r, res_by_id) for r in rows]


@router.post(
    "/readings",
    response_model=MeterReadingOut,
    status_code=status.HTTP_201_CREATED,
    tags=["Meters & Readings"],
)
def create_reading(
    payload: MeterReadingCreate,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(
        require_roles("office_staff", "office_manager", "regional_manager", "admin")
    ),
) -> MeterReadingOut:
    res_by_id = {rt.id: rt for rt in db.scalars(select(ResourceType)).all()}
    record = _create_or_update_reading_core(db, payload, actor, res_by_id)
    db.commit()
    db.refresh(record)
    return _reading_to_out(record, res_by_id)


_ENTERPRISE_DATA_NS = "http://v8.1c.ru/edi/edi_stnd/EnterpriseData/1.16"
_ENTERPRISE_DATA_UUID_NS = uuid.UUID("7a4319b0-2c11-4d8e-9b1f-1c830090e51c")

# Классификатор ОКЕИ и номенклатура услуг для обмена с 1С:Предприятие 8.3 (ERP / БП / УН)
OKEI_RESOURCE_META: dict[str, tuple[str, str, str]] = {
    "electricity": ("245", "кВт·ч", "Электроэнергия"),
    "heat": ("233", "Гкал", "Тепловая энергия (отопление)"),
    "cold_water": ("113", "м3", "Холодное водоснабжение (ХВС)"),
    "hot_water": ("113", "м3", "Горячее водоснабжение (ГВС)"),
    "gas": ("113", "м3", "Природный газ (газоснабжение)"),
}

_RU_MONTHS_TO_NUM: dict[str, str] = {
    "январ": "01",
    "феврал": "02",
    "март": "03",
    "апрел": "04",
    "ма": "05",
    "июн": "06",
    "июл": "07",
    "август": "08",
    "сентябр": "09",
    "октябр": "10",
    "ноябр": "11",
    "декабр": "12",
}

_HEADER_ALIASES_1C: dict[str, str] = {
    "meter_id": "meter_id",
    "id счетчика": "meter_id",
    "ид счетчика": "meter_id",
    "ид прибора": "meter_id",
    "id прибора учета": "meter_id",
    "id пу": "meter_id",
    "serial_number": "serial_number",
    "серийный номер": "serial_number",
    "серийный номер пу": "serial_number",
    "заводской номер": "serial_number",
    "заводской номер пу": "serial_number",
    "номер пу": "serial_number",
    "номер прибора учета": "serial_number",
    "прибор учета": "serial_number",
    "счетчик": "serial_number",
    "номер счетчика": "serial_number",
    "postal_code": "postal_code",
    "индекс": "postal_code",
    "индекс опс": "postal_code",
    "почтовый индекс": "postal_code",
    "код опс": "postal_code",
    "код подразделения": "postal_code",
    "подразделение": "postal_code",
    "опс": "postal_code",
    "отделение": "postal_code",
    "resource_code": "resource_code",
    "ресурс": "resource_code",
    "вид ресурса": "resource_code",
    "код ресурса": "resource_code",
    "коммунальный ресурс": "resource_code",
    "вид коммунального ресурса": "resource_code",
    "номенклатура": "resource_code",
    "услуга": "resource_code",
    "okei_code": "okei_code",
    "код океи": "okei_code",
    "океи": "okei_code",
    "period": "period",
    "период": "period",
    "расчетный период": "period",
    "месяц": "period",
    "period_end_date": "period_end_date",
    "дата": "period_end_date",
    "дата документа": "period_end_date",
    "дата показания": "period_end_date",
    "reading_value": "reading_value",
    "показание": "reading_value",
    "показания": "reading_value",
    "текущее показание": "reading_value",
    "конечное показание": "reading_value",
    "показание пу": "reading_value",
    "показание на конец периода": "reading_value",
    "night_share_pct": "night_share_pct",
    "доля ночи": "night_share_pct",
    "доля ночного потребления": "night_share_pct",
    "доля ночного расхода": "night_share_pct",
    "ночной расход": "night_share_pct",
    "outdoor_temp_c": "outdoor_temp_c",
    "температура наружного воздуха": "outdoor_temp_c",
    "температура улицы": "outdoor_temp_c",
    "т наруж": "outdoor_temp_c",
    "indoor_temp_c": "indoor_temp_c",
    "температура в помещении": "indoor_temp_c",
    "температура зала": "indoor_temp_c",
    "т внутр": "indoor_temp_c",
    "supply_temp_c": "supply_temp_c",
    "температура подачи": "supply_temp_c",
    "т подачи": "supply_temp_c",
    "т1": "supply_temp_c",
    "return_temp_c": "return_temp_c",
    "температура обратки": "return_temp_c",
    "т обратки": "return_temp_c",
    "т2": "return_temp_c",
    "is_meter_replacement": "is_meter_replacement",
    "замена счетчика": "is_meter_replacement",
    "замена пу": "is_meter_replacement",
    "признак замены": "is_meter_replacement",
}

_KNOWN_CANONICAL_HEADERS = frozenset(_HEADER_ALIASES_1C.values())


def _canonical_1c_header(raw_header: Any) -> str:
    cleaned = str(raw_header or "").strip().lower().replace("ё", "е")
    cleaned = re.sub(r"[,%°()\[\]\"'«»]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return _HEADER_ALIASES_1C.get(cleaned, cleaned)


def _decode_1c_csv_bytes(raw_bytes: bytes) -> str:
    """Читает CSV из 1С и Excel: UTF-16 BOM, UTF-8/UTF-8-SIG или штатный Windows-1251 (ANSI 1С)."""
    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw_bytes.decode("utf-16", errors="replace")
    try:
        return raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw_bytes.decode("cp1251", errors="replace")


def _parse_1c_float(raw_val: Any) -> float:
    if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool):
        return float(raw_val)
    txt = str(raw_val if raw_val is not None else "").strip()
    if not txt:
        raise ValueError("Пустое числовое значение.")
    # Удаляем неразрывные и обычные пробелы разрядов из выгрузки 1С ("21 500,45" / "21\xa0500,45")
    txt = re.sub(r"[\s\u00a0\u202f]+", "", txt).replace(",", ".")
    if txt.startswith("'") and len(txt) > 1:
        txt = txt[1:]
    return float(txt)


def _normalize_1c_period(raw_val: Any) -> str:
    """Приводит период/дату из 1С или Excel (YYYY-MM, DD.MM.YYYY, datetime, Месяц YYYY) к YYYY-MM."""
    if isinstance(raw_val, (datetime, date)):
        return f"{raw_val.year:04d}-{raw_val.month:02d}"
    txt = str(raw_val or "").strip()
    if txt.startswith("'"):
        txt = txt[1:].strip()
    if not txt:
        return ""
    # YYYY-MM или YYYY-MM-DD (включая ISO datetime 1С 2026-11-30T23:59:59)
    m_iso = re.match(r"^(\d{4})[-/.](0?[1-9]|1[0-2])(?:[-/.]\d{1,2})?(?:[T\s].*)?$", txt)
    if m_iso:
        return f"{int(m_iso.group(1)):04d}-{int(m_iso.group(2)):02d}"
    # DD.MM.YYYY (штатный формат даты в 1С: "30.11.2026" или "01.11.2026 0:00:00")
    m_ru_date = re.match(r"^(\d{1,2})\.(0?[1-9]|1[0-2])\.(\d{4})(?:[T\s].*)?$", txt)
    if m_ru_date:
        return f"{int(m_ru_date.group(3)):04d}-{int(m_ru_date.group(2)):02d}"
    # MM.YYYY ("11.2026")
    m_my = re.match(r"^(0?[1-9]|1[0-2])[./-](\d{4})$", txt)
    if m_my:
        return f"{int(m_my.group(2)):04d}-{int(m_my.group(1)):02d}"
    # Текстовый период 1С ("Ноябрь 2026 г.")
    low = txt.lower().replace("ё", "е")
    y_match = re.search(r"\b(20\d{2})\b", low)
    if y_match:
        for stem, m_num in _RU_MONTHS_TO_NUM.items():
            if stem in low:
                return f"{y_match.group(1)}-{m_num}"
    return txt


def _normalize_postal_code_1c(raw_val: Any) -> str:
    if raw_val is None:
        return ""
    if isinstance(raw_val, int) and not isinstance(raw_val, bool):
        return str(raw_val).zfill(6) if 0 < raw_val < 1_000_000 else str(raw_val)
    if isinstance(raw_val, float) and raw_val.is_integer():
        ival = int(raw_val)
        return str(ival).zfill(6) if 0 < ival < 1_000_000 else str(ival)
    txt = str(raw_val).strip()
    if txt.endswith(".0") and txt[:-2].isdigit():
        txt = txt[:-2]
    m6 = re.search(r"\b(\d{6})\b", txt)
    return m6.group(1) if m6 else txt


def _normalize_resource_code_1c(raw_res: Any, raw_okei: Any = None) -> str:
    txt = str(raw_res or "").strip().lower().replace("ё", "е")
    if txt in ("electricity", "heat", "cold_water", "hot_water", "gas"):
        return txt
    if any(k in txt for k in ("электр", "ээ", "освещ", "квт")):
        return "electricity"
    if any(k in txt for k in ("тепл", "отопл", "гкал", "тэ")):
        return "heat"
    if any(k in txt for k in ("горяч", "гвс")):
        return "hot_water"
    if any(k in txt for k in ("холод", "хвс", "водоснаб", "вода")):
        return "cold_water"
    if "газ" in txt:
        return "gas"
    okei = str(raw_okei or "").strip()
    if okei.endswith(".0"):
        okei = okei[:-2]
    if okei == "245":
        return "electricity"
    if okei == "233":
        return "heat"
    if okei == "113":
        return "cold_water"
    return txt or "electricity"


def _parse_bool_1c(raw_val: Any) -> bool:
    if isinstance(raw_val, bool):
        return raw_val
    txt = str(raw_val or "").strip().lower()
    return txt in ("1", "true", "да", "истина", "yes")


def _extract_tabular_rows_1c(raw_rows: list[list[Any]]) -> list[tuple[int, dict[str, Any]]]:
    """Находит строку шапки (поддерживая отчёты 1С с заголовком над таблицей) и возвращает (row_num, dict)."""
    if not raw_rows:
        return []
    header_idx = 0
    for idx in range(min(len(raw_rows), 12)):
        cand = [_canonical_1c_header(c) for c in raw_rows[idx]]
        matched = sum(1 for c in cand if c in _KNOWN_CANONICAL_HEADERS)
        if matched >= 2 and ("reading_value" in cand or "period" in cand or "period_end_date" in cand):
            header_idx = idx
            break
    headers = [_canonical_1c_header(c) for c in raw_rows[header_idx]]
    parsed: list[tuple[int, dict[str, Any]]] = []
    for offset, row in enumerate(raw_rows[header_idx + 1 :], start=header_idx + 2):
        if not any(cell not in (None, "") and str(cell).strip() != "" for cell in row):
            continue
        rdict: dict[str, Any] = {}
        for col_idx, h_key in enumerate(headers):
            if not h_key:
                continue
            val = row[col_idx] if col_idx < len(row) else None
            if h_key not in rdict or rdict[h_key] in (None, ""):
                rdict[h_key] = val
        parsed.append((offset, rdict))
    return parsed


def _strip_xml_ns(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def _child_text(elem: ET.Element | None, *names: str) -> str | None:
    if elem is None:
        return None
    wanted = set(names)
    for ch in elem:
        if _strip_xml_ns(ch.tag) in wanted and ch.text is not None:
            val = ch.text.strip()
            if val != "":
                return val
    return None


def _find_child(elem: ET.Element | None, *names: str) -> ET.Element | None:
    if elem is None:
        return None
    wanted = set(names)
    for ch in elem:
        if _strip_xml_ns(ch.tag) in wanted:
            return ch
    return None


def _parse_1c_xml_rows(raw_bytes: bytes) -> list[tuple[int, dict[str, Any]]]:
    """Безопасный разбор пакета 1С XML (EnterpriseData 1.x или плоского реестра) без DTD/XXE."""
    head_lower = raw_bytes[:8192].lower()
    if b"<!doctype" in head_lower or b"<!entity" in head_lower:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Запрещены конструкции DOCTYPE/ENTITY в загружаемом XML-файле.",
        )
    try:
        xml_text = _decode_1c_csv_bytes(raw_bytes)
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Некорректный формат XML-файла 1С: {exc}",
        ) from exc

    parsed: list[tuple[int, dict[str, Any]]] = []
    item_idx = 1

    # Вариант 1: Пакет 1С EnterpriseData (<Message> -> <Body> -> <Документ....>)
    body_el = _find_child(root, "Body", "Тело")
    body = body_el if body_el is not None else root
    docs = [
        ch
        for ch in body
        if _strip_xml_ns(ch.tag).startswith(("Документ.", "DocumentObject."))
    ]
    if docs:
        for doc in docs:
            key_props = _find_child(doc, "КлючевыеСвойства", "KeyProperties")
            doc_date = (
                _child_text(key_props, "Дата", "Date")
                or _child_text(doc, "Период", "Дата", "Date")
                or ""
            )
            subdiv = _find_child(doc, "Подразделение", "Subdivision")
            doc_postal = (
                _child_text(subdiv, "Код", "Code", "ИндексОПС")
                or _child_text(doc, "ИндексОПС", "КодПодразделения", "postal_code")
                or ""
            )
            for section_name in ("Услуги", "Товары", "Показания", "Services", "Items"):
                sec = _find_child(doc, section_name)
                if sec is None:
                    continue
                for line_el in sec:
                    if _strip_xml_ns(line_el.tag) not in ("Строка", "Row", "Item"):
                        continue
                    item_idx += 1
                    nom_el = _find_child(line_el, "Номенклатура", "Item")
                    nom_name = (
                        _child_text(nom_el, "Наименование", "Description", "Код")
                        or _child_text(line_el, "Номенклатура", "ВидРесурса", "resource_code")
                        or ""
                    )
                    unit_el = _find_child(line_el, "ЕдиницаИзмерения", "Unit")
                    okei_val = _child_text(unit_el, "КодОКЕИ", "Code", "OKEICode") or _child_text(
                        line_el, "КодОКЕИ", "okei_code"
                    )
                    extra_props: dict[str, str] = {}
                    extra_sec = _find_child(line_el, "ДополнительныеРеквизиты", "AdditionalProperties")
                    if extra_sec is not None:
                        for prop_el in extra_sec:
                            p_name = _child_text(prop_el, "Свойство", "Имя", "Name")
                            p_val = _child_text(prop_el, "Значение", "Value")
                            if p_name and p_val is not None:
                                extra_props[p_name.strip().lower()] = p_val

                    rdict: dict[str, Any] = {
                        "meter_id": extra_props.get("идприбора")
                        or extra_props.get("meter_id")
                        or _child_text(line_el, "ИдПрибора", "meter_id"),
                        "serial_number": extra_props.get("серийныйномерпу")
                        or extra_props.get("serial_number")
                        or _child_text(line_el, "СерийныйНомерПУ", "ЗаводскойНомер", "serial_number"),
                        "postal_code": extra_props.get("индексопс")
                        or _child_text(line_el, "ИндексОПС", "postal_code")
                        or doc_postal,
                        "resource_code": extra_props.get("кодресурса")
                        or _child_text(line_el, "КодРесурса", "resource_code")
                        or nom_name,
                        "okei_code": okei_val,
                        "period": extra_props.get("период")
                        or _child_text(line_el, "Период", "period")
                        or doc_date,
                        "reading_value": extra_props.get("текущеепоказание")
                        or extra_props.get("reading_value")
                        or _child_text(line_el, "ТекущееПоказание", "Показание", "reading_value"),
                        "night_share_pct": extra_props.get("доляночногопотребления")
                        or _child_text(line_el, "ДоляНочногоПотребления", "night_share_pct"),
                        "outdoor_temp_c": extra_props.get("температуранаружноговоздуха")
                        or _child_text(line_el, "ТемператураНаружногоВоздуха", "outdoor_temp_c"),
                        "indoor_temp_c": extra_props.get("температуравпомещении")
                        or _child_text(line_el, "ТемператураВПомещении", "indoor_temp_c"),
                        "supply_temp_c": extra_props.get("температураподачи")
                        or _child_text(line_el, "ТемператураПодачи", "supply_temp_c"),
                        "return_temp_c": extra_props.get("температураобратки")
                        or _child_text(line_el, "ТемператураОбратки", "return_temp_c"),
                        "is_meter_replacement": extra_props.get("заменасчетчика")
                        or _child_text(line_el, "ЗаменаСчетчика", "is_meter_replacement"),
                    }
                    parsed.append((item_idx, rdict))
        return parsed

    # Вариант 2: Плоский XML-реестр (<Readings><Reading .../></Readings> или <Выгрузка1С><Строка>...</Строка>)
    for row_el in body:
        item_idx += 1
        rdict = {_canonical_1c_header(k): v for k, v in row_el.attrib.items()}
        for ch in row_el:
            ckey = _canonical_1c_header(_strip_xml_ns(ch.tag))
            if ch.text is not None and ch.text.strip() != "":
                rdict[ckey] = ch.text.strip()
        if rdict:
            parsed.append((item_idx, rdict))
    return parsed


def _period_end_date(period_ym: str) -> str:
    m = re.match(r"^(\d{4})-(0[1-9]|1[0-2])$", str(period_ym or "").strip())
    if not m:
        return ""
    year, month = int(m.group(1)), int(m.group(2))
    last_day = calendar.monthrange(year, month)[1]
    return f"{year:04d}-{month:02d}-{last_day:02d}"


def _resolve_supplier_1c(office: PostOffice | None, rcode: str) -> tuple[str, str]:
    cf = (office.custom_fields or {}) if office else {}
    pcode = office.postal_code if office else "000000"
    reg_code = office.region.code if (office and office.region) else ""
    if rcode == "heat":
        sup = str(cf.get("tso_name") or "").strip()
        ctr = str(cf.get("tso_contract") or "").strip()
        if sup or ctr:
            return (sup or "ТСО по договору филиала", ctr or f"ТСО-{pcode}/26")
    default_suppliers: dict[tuple[str, str], str] = {
        ("RU-MOW", "electricity"): "АО «Мосэнергосбыт»",
        ("RU-MOW", "heat"): "ПАО «МОЭК»",
        ("RU-MOW", "cold_water"): "АО «Мосводоканал»",
        ("RU-MOW", "hot_water"): "ПАО «МОЭК»",
        ("RU-MOW", "gas"): "АО «МОСГАЗ»",
        ("RU-SPE", "electricity"): "АО «Петербургская сбытовая компания»",
        ("RU-SPE", "heat"): "ГУП «ТЭК СПб»",
        ("RU-SPE", "cold_water"): "ГУП «Водоканал Санкт-Петербурга»",
        ("RU-SPE", "hot_water"): "ГУП «ТЭК СПб»",
        ("RU-SPE", "gas"): "ООО «Газпром межрегионгаз Санкт-Петербург»",
        ("RU-MUR", "electricity"): "АО «АтомЭнергоСбыт» (Мурманск)",
        ("RU-MUR", "heat"): "АО «Мурманэнергосбыт»",
        ("RU-MUR", "cold_water"): "ГОУП «Мурманскводоканал»",
        ("RU-MUR", "hot_water"): "АО «Мурманэнергосбыт»",
        ("RU-MUR", "gas"): "АО «Мурманоблгаз»",
        ("RU-KDA", "electricity"): "ПАО «ТНС энерго Кубань»",
        ("RU-KDA", "heat"): "АО «Краснодартеплосеть»",
        ("RU-KDA", "cold_water"): "ООО «Краснодар Водоканал»",
        ("RU-KDA", "hot_water"): "АО «Краснодартеплосеть»",
        ("RU-KDA", "gas"): "ООО «Газпром межрегионгаз Краснодар»",
    }
    prefix_map = {"electricity": "ЭЭ", "heat": "ТСО", "cold_water": "ХВС", "hot_water": "ГВС", "gas": "ГАЗ"}
    sup_name = default_suppliers.get((reg_code, rcode), "РСО по договору филиала УФПС")
    ctr_num = f"{prefix_map.get(rcode, 'РСО')}-{pcode}/26"
    return sup_name, ctr_num


@router.post(
    "/readings/import",
    response_model=ImportResult,
    tags=["Meters & Readings"],
    openapi_extra=MULTIPART_FILE_OPENAPI,
)
async def import_readings(
    request: Request,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(
        require_roles("office_manager", "maintenance_service", "regional_manager", "admin")
    ),
) -> ImportResult:
    settings = get_settings()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    orig_filename, raw_bytes = await _extract_uploaded_file(request, max_bytes)

    filename = orig_filename.lower()
    numbered_rows: list[tuple[int, dict[str, Any]]] = []

    if filename.endswith(".xlsx"):
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        ws = wb.active
        if ws is not None:
            all_rows = [list(r) for r in ws.iter_rows(values_only=True)]
            numbered_rows = _extract_tabular_rows_1c(all_rows)
    elif filename.endswith(".csv"):
        text_content = _decode_1c_csv_bytes(raw_bytes)
        lines = [ln for ln in text_content.splitlines() if ln.strip()]
        sample_head = "\n".join(lines[:5])
        if ";" in sample_head:
            delimiter = ";"
        elif "\t" in sample_head:
            delimiter = "\t"
        else:
            delimiter = ","
        raw_csv_rows = list(csv.reader(io.StringIO(text_content), delimiter=delimiter))
        numbered_rows = _extract_tabular_rows_1c(raw_csv_rows)
    elif filename.endswith(".xml"):
        numbered_rows = _parse_1c_xml_rows(raw_bytes)
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Поддерживаются только файлы форматов .csv, .xlsx и .xml (1С EnterpriseData).",
        )

    res_types = db.scalars(select(ResourceType)).all()
    res_by_id = {rt.id: rt for rt in res_types}
    res_by_code = {rt.code: rt for rt in res_types}
    meters = db.scalars(select(Meter).options(selectinload(Meter.office))).all()
    meter_by_id = {m.id: m for m in meters}
    meter_by_serial = {m.serial_number.lower(): m for m in meters}
    meter_by_postal_res = {
        (m.office.postal_code, m.resource_type_id): m for m in meters if m.office
    }

    # Хронологическая сортировка пакета по периоду (ASC) с сохранением исходного номера строки:
    # выгрузки из 1С часто идут от новых месяцев к старым (DESC), и без сортировки вставка
    # более раннего месяца после позднего из того же файла ложно триггерит антифрод AF-1.
    def _batch_sort_key(item: tuple[int, dict[str, Any]]) -> tuple[int, str, int]:
        row_num, rdict = item
        p_norm = _normalize_1c_period(rdict.get("period") or rdict.get("period_end_date"))
        is_valid_ym = 0 if re.match(r"^\d{4}-(0[1-9]|1[0-2])$", p_norm) else 1
        return (is_valid_ym, p_norm, row_num)

    ordered_rows = sorted(numbered_rows, key=_batch_sort_key)

    imported = 0
    skipped = 0
    indexed_errors: list[tuple[int, str]] = []
    affected_targets: set[tuple[int, int, str]] = set()

    for idx, rdict in ordered_rows:
        try:
            meter_id_val = rdict.get("meter_id")
            if meter_id_val not in (None, ""):
                resolved_meter_id = int(_parse_1c_float(meter_id_val))
            elif rdict.get("serial_number") not in (None, ""):
                s_clean = str(rdict["serial_number"]).strip()
                if s_clean.startswith("'"):
                    s_clean = s_clean[1:].strip()
                m_found = meter_by_serial.get(s_clean.lower())
                if not m_found:
                    raise ValueError(f"Счётчик '{rdict['serial_number']}' не найден.")
                resolved_meter_id = m_found.id
            else:
                pcode = _normalize_postal_code_1c(rdict.get("postal_code"))
                rcode = _normalize_resource_code_1c(rdict.get("resource_code"), rdict.get("okei_code"))
                rt = res_by_code.get(rcode)
                m_found = meter_by_postal_res.get((pcode, rt.id)) if rt else None
                if not m_found:
                    raise ValueError(f"Не найден счётчик для ОПС '{pcode}' и ресурса '{rcode}'.")
                resolved_meter_id = m_found.id

            m_obj = meter_by_id.get(resolved_meter_id)
            m_rt = res_by_id.get(m_obj.resource_type_id) if m_obj else None
            default_night = 20.0 if (m_rt is None or m_rt.code == "electricity") else 0.0

            period_str = _normalize_1c_period(rdict.get("period") or rdict.get("period_end_date"))
            reading_val = _parse_1c_float(rdict.get("reading_value"))
            raw_night = rdict.get("night_share_pct")
            night_pct = _parse_1c_float(raw_night) if raw_night not in (None, "") else default_night
            out_t = (
                _parse_1c_float(rdict["outdoor_temp_c"])
                if rdict.get("outdoor_temp_c") not in (None, "")
                else None
            )
            in_t = (
                _parse_1c_float(rdict["indoor_temp_c"])
                if rdict.get("indoor_temp_c") not in (None, "")
                else None
            )
            sup_t = (
                _parse_1c_float(rdict["supply_temp_c"])
                if rdict.get("supply_temp_c") not in (None, "")
                else None
            )
            ret_t = (
                _parse_1c_float(rdict["return_temp_c"])
                if rdict.get("return_temp_c") not in (None, "")
                else None
            )
            is_repl = _parse_bool_1c(rdict.get("is_meter_replacement"))

            create_req = MeterReadingCreate(
                meter_id=resolved_meter_id,
                period=period_str,
                reading_value=reading_val,
                night_share_pct=night_pct,
                outdoor_temp_c=out_t,
                indoor_temp_c=in_t,
                supply_temp_c=sup_t,
                return_temp_c=ret_t,
                is_meter_replacement=is_repl,
                source="excel_import",
            )
            rec = _create_or_update_reading_core(
                db, create_req, actor, res_by_id, recalculate_anomalies=False
            )
            affected_targets.add((rec.office_id, rec.resource_type_id, rec.period))
            imported += 1
        except HTTPException as http_exc:
            if http_exc.status_code == status.HTTP_403_FORBIDDEN:
                db.rollback()
                raise
            skipped += 1
            indexed_errors.append((idx, f"Строка {idx}: {http_exc.detail}"))
        except Exception as exc:
            skipped += 1
            indexed_errors.append((idx, f"Строка {idx}: {exc}"))

    if affected_targets:
        recalculate_anomalies_for_targets(db, affected_targets)

    errors = [msg for _, msg in sorted(indexed_errors, key=lambda x: x[0])]

    write_audit_log(
        db=db,
        actor=actor,
        action="readings_batch_import",
        entity_type="meter_reading",
        entity_id=None,
        diff_json={"filename": orig_filename, "imported_rows": imported, "skipped_rows": skipped},
    )
    db.commit()
    return ImportResult(imported_rows=imported, skipped_rows=skipped, errors=errors[:30])


_OCR_DIGIT_LOOKALIKES = str.maketrans({"О": "0", "о": "0", "O": "0", "o": "0", "З": "3", "з": "3", "Б": "6"})


def _enrich_serial_from_db(
    db: Session,
    raw_text: str,
    resource_code: str,
    serial_number: str | None,
) -> str | None:
    if serial_number:
        return serial_number
    postal_match = re.search(r"\b(\d{6})\b", raw_text)
    pcode: str | None = postal_match.group(1) if postal_match else None
    if pcode is None:
        ops_match = re.search(r"опс\s*№?\s*([0-9ОоOoЗзБ]{6})\b", raw_text, flags=re.IGNORECASE)
        if ops_match:
            candidate = ops_match.group(1).translate(_OCR_DIGIT_LOOKALIKES)
            if candidate.isdigit():
                pcode = candidate
    if not pcode:
        return None
    rt = db.scalar(select(ResourceType).where(ResourceType.code == resource_code))
    off = db.scalar(select(PostOffice).where(PostOffice.postal_code == pcode))
    if off and rt:
        m = db.scalar(
            select(Meter).where(Meter.office_id == off.id, Meter.resource_type_id == rt.id)
        )
        if m:
            return m.serial_number
    return None


@router.post(
    "/readings/ocr",
    response_model=OcrResult,
    tags=["Meters & Readings"],
    openapi_extra=MULTIPART_FILE_OPENAPI,
)
async def ocr_meter_receipt(
    request: Request,
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(rate_limit_ocr),
) -> OcrResult:
    settings = get_settings()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    fname, raw_bytes = await _extract_uploaded_file(request, max_bytes)
    dot_idx = fname.rfind(".")
    ext = fname[dot_idx:].lower() if dot_idx != -1 else ""
    if ext and ext not in ALLOWED_OCR_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Недопустимое расширение файла '{ext}'. Разрешены изображения и PDF.",
        )

    from ml.receipt_ocr import (  # type: ignore
        _IMAGE_SIGNATURES,
        _extract_fields_from_text,
        parse_meter_image,
    )

    # 1. Бинарные изображения (PNG, JPEG, BMP, WEBP, TIFF): реальный локальный RapidOCR на CPU
    if raw_bytes.startswith(_IMAGE_SIGNATURES):
        ocr_dict = parse_meter_image(raw_bytes, fname)
        if isinstance(ocr_dict, dict) and ocr_dict.get("recognized") and ocr_dict.get("reading_value") is not None:
            rcode = str(ocr_dict.get("resource_code") or "electricity")
            raw_txt = str(ocr_dict.get("raw_text") or "")
            serial = _enrich_serial_from_db(db, raw_txt, rcode, ocr_dict.get("serial_number"))
            return OcrResult(
                recognized=True,
                confidence=float(ocr_dict.get("confidence", 0.0)),
                resource_code=rcode,
                serial_number=serial,
                period=ocr_dict.get("period"),
                reading_value=round(float(ocr_dict["reading_value"]), 2),
                total_cost_rub=ocr_dict.get("total_cost_rub"),
                raw_text=raw_txt or None,
            )
        return OcrResult(
            recognized=False,
            confidence=0.0,
            resource_code=str(ocr_dict.get("resource_code") or "electricity") if isinstance(ocr_dict, dict) else "electricity",
            serial_number=None,
            period=None,
            reading_value=0.0,
            total_cost_rub=None,
            raw_text=(
                str(ocr_dict.get("raw_text"))
                if isinstance(ocr_dict, dict) and ocr_dict.get("raw_text")
                else "На изображении не удалось распознать показания прибора учёта"
            ),
        )

    # 2. Текстовые квитанции (.txt): строгий разбор реквизитов без фабрикации значений
    try:
        decoded_text = raw_bytes[:65536].decode("utf-8-sig")
    except UnicodeDecodeError:
        return OcrResult(
            recognized=False,
            confidence=0.0,
            resource_code="electricity",
            serial_number=None,
            period=None,
            reading_value=0.0,
            total_cost_rub=None,
            raw_text="Неподдерживаемый или повреждённый бинарный файл",
        )

    if not decoded_text.strip():
        return OcrResult(
            recognized=False,
            confidence=0.0,
            resource_code="electricity",
            serial_number=None,
            period=None,
            reading_value=0.0,
            total_cost_rub=None,
            raw_text="Пустой документ",
        )

    extracted = _extract_fields_from_text(decoded_text, fname) or {}
    if extracted.get("reading_value") is None:
        return OcrResult(
            recognized=False,
            confidence=0.0,
            resource_code=str(extracted.get("resource_code") or "electricity"),
            serial_number=None,
            period=None,
            reading_value=0.0,
            total_cost_rub=None,
            raw_text="Показание прибора учёта отсутствует или неоднозначно",
        )

    rcode = str(extracted.get("resource_code") or "electricity")
    serial = _enrich_serial_from_db(db, decoded_text, rcode, extracted.get("serial_number"))
    cost_val = (
        round(float(extracted["total_cost_rub"]), 2)
        if extracted.get("total_cost_rub") is not None
        else None
    )
    return OcrResult(
        recognized=True,
        confidence=0.95,
        resource_code=rcode,
        serial_number=serial,
        period=extracted.get("period"),
        reading_value=round(float(extracted["reading_value"]), 2),
        total_cost_rub=cost_val,
        raw_text=decoded_text.strip()[:1000] or None,
    )


@router.get("/readings/import/template", tags=["Integration & Export"])
def download_import_template(
    format: Literal["xlsx", "csv"] = Query(default="xlsx"),
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(
        require_roles("office_manager", "maintenance_service", "regional_manager", "admin")
    ),
) -> Response:
    """Скачивание шаблона CSV / XLSX для массового импорта показаний приборов учёта."""
    template_headers = [
        "meter_id",
        "serial_number",
        "postal_code",
        "resource_code",
        "period",
        "reading_value",
        "night_share_pct",
        "outdoor_temp_c",
        "indoor_temp_c",
        "supply_temp_c",
        "return_temp_c",
    ]

    sample_meters = list(
        db.scalars(
            select(Meter)
            .options(
                selectinload(Meter.office),
                selectinload(Meter.resource_type),
                selectinload(Meter.readings),
            )
            .order_by(Meter.id.asc())
            .limit(2)
        ).all()
    )

    example_rows: list[list[Any]] = []
    for m in sample_meters:
        rcode = m.resource_type.code if m.resource_type else "electricity"
        pcode = m.office.postal_code if m.office else "190000"
        latest_r = max(m.readings, key=lambda r: (r.period, r.id)) if m.readings else None
        next_val = round((latest_r.reading_value if latest_r else 1000.0) + 120.0, 2)
        sup_ex = 74.0 if rcode == "heat" else None
        ret_ex = 52.0 if rcode == "heat" else None
        example_rows.append(
            [m.id, m.serial_number, pcode, rcode, "2026-12", next_val, 20.0, -3.5, 21.0, sup_ex, ret_ex]
        )

    if not example_rows:
        example_rows = [
            [1, "ЭЭ-190000-01", "190000", "electricity", "2026-12", 21500.0, 20.0, -3.5, 21.0, None, None],
            [2, "ТЭ-190000-01", "190000", "heat", "2026-12", 215.4, 45.0, -3.5, 21.0, 74.0, 52.0],
        ]

    if format == "csv":
        out_str = io.StringIO()
        writer = csv.writer(out_str, delimiter=";")
        writer.writerow(template_headers)
        for erow in example_rows:
            writer.writerow(erow)
        csv_bytes = ("\ufeff" + out_str.getvalue()).encode("utf-8")
        return Response(
            content=csv_bytes,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="energopassport_import_template.csv"'
            },
        )

    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Import_Template"
    ws.append(template_headers)
    header_fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
    header_font = Font(bold=True)
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
    ws.freeze_panes = "A2"

    for erow in example_rows:
        ws.append(erow)

    ws_help = wb.create_sheet(title="Instructions")
    ws_help.append(["Поле", "Обязательность", "Описание"])
    for cell in ws_help[1]:
        cell.font = header_font
        cell.fill = header_fill
    ws_help.append(["meter_id / serial_number / (postal_code + resource_code)", "Обязательно (один из способов)", "Идентификация счётчика при импорте"])
    ws_help.append(["period", "Обязательно", "Расчётный месяц в формате YYYY-MM (например, 2026-12)"])
    ws_help.append(["reading_value", "Обязательно", "Абсолютное показание счётчика (>= предыдущего периода)"])
    ws_help.append(["night_share_pct", "Опционально", "Доля ночного расхода 0..100% (по умолчанию 20)"])
    ws_help.append(["outdoor_temp_c", "Опционально", "Средняя температура наружного воздуха за месяц, °C"])
    ws_help.append(["indoor_temp_c", "Опционально", "Средняя температура в клиентском зале ОПС, °C"])

    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="energopassport_import_template.xlsx"'
        },
    )


def _build_1c_enterprisedata_xml(
    rows: list[MeterReading],
    tariffs_by_reg_res: dict[tuple[int, int], list[Tariff]],
) -> bytes:
    """Формирует пакет обмена XML в формате 1С EnterpriseData 1.16 (Документ.ПоступлениеТоваровУслуг)."""
    ET.register_namespace("", _ENTERPRISE_DATA_NS)
    ET.register_namespace("xs", "http://www.w3.org/2001/XMLSchema")
    ET.register_namespace("xsi", "http://www.w3.org/2001/XMLSchema-instance")

    msg = ET.Element(
        f"{{{_ENTERPRISE_DATA_NS}}}Message",
        {
            "xmlns:xs": "http://www.w3.org/2001/XMLSchema",
            "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
        },
    )
    hdr = ET.SubElement(msg, f"{{{_ENTERPRISE_DATA_NS}}}Header")
    ET.SubElement(hdr, f"{{{_ENTERPRISE_DATA_NS}}}Format").text = _ENTERPRISE_DATA_NS
    ET.SubElement(hdr, f"{{{_ENTERPRISE_DATA_NS}}}CreationDate").text = (
        datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    avail = ET.SubElement(hdr, f"{{{_ENTERPRISE_DATA_NS}}}AvailableVersion")
    avail.text = "1.16"
    sender = ET.SubElement(hdr, f"{{{_ENTERPRISE_DATA_NS}}}Sender")
    ET.SubElement(sender, f"{{{_ENTERPRISE_DATA_NS}}}Code").text = "POSTCODE_ENERGOPASSPORT"
    ET.SubElement(sender, f"{{{_ENTERPRISE_DATA_NS}}}Name").text = "АИС «Почта.ЭнергоПаспорт»"
    recipient = ET.SubElement(hdr, f"{{{_ENTERPRISE_DATA_NS}}}Recipient")
    ET.SubElement(recipient, f"{{{_ENTERPRISE_DATA_NS}}}Code").text = "1C_ENTERPRISE_83"
    ET.SubElement(recipient, f"{{{_ENTERPRISE_DATA_NS}}}Name").text = (
        "1С:Предприятие 8.3 (ERP / Бухгалтерия / Управление недвижимостью)"
    )

    body = ET.SubElement(msg, f"{{{_ENTERPRISE_DATA_NS}}}Body")

    # Группируем строки по (ОПС, период, поставщик РСО/ТСО) -> отдельный документ поступления услуг в 1С
    grouped: dict[tuple[int, str, str, str], list[MeterReading]] = {}
    for r in rows:
        if not r.office:
            continue
        rcode = r.resource_type.code if r.resource_type else "electricity"
        sup_name, ctr_num = _resolve_supplier_1c(r.office, rcode)
        key = (r.office_id, r.period, sup_name, ctr_num)
        grouped.setdefault(key, []).append(r)

    for (office_id, period_ym, sup_name, ctr_num), grp_rows in grouped.items():
        office = grp_rows[0].office
        pcode = office.postal_code if office else str(office_id)
        end_dt = _period_end_date(period_ym) or f"{period_ym}-28"
        doc_guid = str(
            uuid.uuid5(_ENTERPRISE_DATA_UUID_NS, f"ptu:{pcode}:{period_ym}:{ctr_num}")
        )
        doc_num = f"ЭП-{pcode}-{period_ym.replace('-', '')}"
        doc_total = round(sum(float(x.cost_rub or 0.0) for x in grp_rows), 2)

        doc_el = ET.SubElement(
            body, f"{{{_ENTERPRISE_DATA_NS}}}Документ.ПоступлениеТоваровУслуг"
        )
        kp = ET.SubElement(doc_el, f"{{{_ENTERPRISE_DATA_NS}}}КлючевыеСвойства")
        ET.SubElement(kp, f"{{{_ENTERPRISE_DATA_NS}}}Ссылка").text = doc_guid
        ET.SubElement(kp, f"{{{_ENTERPRISE_DATA_NS}}}Дата").text = f"{end_dt}T23:59:59"
        ET.SubElement(kp, f"{{{_ENTERPRISE_DATA_NS}}}Номер").text = doc_num

        ET.SubElement(doc_el, f"{{{_ENTERPRISE_DATA_NS}}}ХозяйственнаяОперация").text = (
            "ПокупкаУПоставщика"
        )
        ET.SubElement(doc_el, f"{{{_ENTERPRISE_DATA_NS}}}Валюта").text = "643"
        ET.SubElement(doc_el, f"{{{_ENTERPRISE_DATA_NS}}}СуммаВключаетНДС").text = "true"
        ET.SubElement(doc_el, f"{{{_ENTERPRISE_DATA_NS}}}СуммаДокумента").text = f"{doc_total:.2f}"

        org_el = ET.SubElement(doc_el, f"{{{_ENTERPRISE_DATA_NS}}}Организация")
        ET.SubElement(org_el, f"{{{_ENTERPRISE_DATA_NS}}}Наименование").text = "АО «Почта России»"
        ET.SubElement(org_el, f"{{{_ENTERPRISE_DATA_NS}}}ИНН").text = "7724490000"

        sub_el = ET.SubElement(doc_el, f"{{{_ENTERPRISE_DATA_NS}}}Подразделение")
        ET.SubElement(sub_el, f"{{{_ENTERPRISE_DATA_NS}}}Код").text = pcode
        ET.SubElement(sub_el, f"{{{_ENTERPRISE_DATA_NS}}}Наименование").text = (
            office.name if office else f"ОПС {pcode}"
        )
        ET.SubElement(sub_el, f"{{{_ENTERPRISE_DATA_NS}}}УФПС").text = (
            office.region.name if (office and office.region) else ""
        )

        cnt_el = ET.SubElement(doc_el, f"{{{_ENTERPRISE_DATA_NS}}}Контрагент")
        ET.SubElement(cnt_el, f"{{{_ENTERPRISE_DATA_NS}}}Наименование").text = sup_name

        ctr_el = ET.SubElement(doc_el, f"{{{_ENTERPRISE_DATA_NS}}}Договор")
        ET.SubElement(ctr_el, f"{{{_ENTERPRISE_DATA_NS}}}Номер").text = ctr_num
        ET.SubElement(ctr_el, f"{{{_ENTERPRISE_DATA_NS}}}Наименование").text = (
            f"Договор энергоснабжения № {ctr_num}"
        )

        srv_sec = ET.SubElement(doc_el, f"{{{_ENTERPRISE_DATA_NS}}}Услуги")
        for r in grp_rows:
            rcode = r.resource_type.code if r.resource_type else "electricity"
            okei_code, okei_unit, nom_title = OKEI_RESOURCE_META.get(
                rcode, ("245", r.resource_type.unit if r.resource_type else "ед.", rcode)
            )
            reg_id = r.office.region_id if r.office else 0
            cand_tariffs = tariffs_by_reg_res.get((reg_id, r.resource_type_id), [])
            t_obj = select_tariff_for_period(
                cand_tariffs, reg_id, r.resource_type_id, period=r.period
            )
            base_price = (
                t_obj.price_per_unit_rub if t_obj else DEFAULT_TARIFF_PRICES.get(rcode, 7.0)
            )
            cons = float(r.consumption or 0.0)
            cost = float(r.cost_rub or 0.0)
            eff_price = round(cost / cons, 4) if cons > 0 else round(float(base_price), 4)

            line_el = ET.SubElement(srv_sec, f"{{{_ENTERPRISE_DATA_NS}}}Строка")
            nom_el = ET.SubElement(line_el, f"{{{_ENTERPRISE_DATA_NS}}}Номенклатура")
            ET.SubElement(nom_el, f"{{{_ENTERPRISE_DATA_NS}}}Код").text = f"RES-{rcode.upper()}"
            ET.SubElement(nom_el, f"{{{_ENTERPRISE_DATA_NS}}}Наименование").text = nom_title

            unit_el = ET.SubElement(line_el, f"{{{_ENTERPRISE_DATA_NS}}}ЕдиницаИзмерения")
            ET.SubElement(unit_el, f"{{{_ENTERPRISE_DATA_NS}}}КодОКЕИ").text = okei_code
            ET.SubElement(unit_el, f"{{{_ENTERPRISE_DATA_NS}}}Наименование").text = okei_unit

            ET.SubElement(line_el, f"{{{_ENTERPRISE_DATA_NS}}}Количество").text = f"{cons:.4f}"
            ET.SubElement(line_el, f"{{{_ENTERPRISE_DATA_NS}}}Цена").text = f"{eff_price:.4f}"
            ET.SubElement(line_el, f"{{{_ENTERPRISE_DATA_NS}}}Сумма").text = f"{cost:.2f}"
            ET.SubElement(line_el, f"{{{_ENTERPRISE_DATA_NS}}}СтавкаНДС").text = "НДС20"

            extra_el = ET.SubElement(line_el, f"{{{_ENTERPRISE_DATA_NS}}}ДополнительныеРеквизиты")
            props_pairs: list[tuple[str, str | None]] = [
                ("ИдПрибора", str(r.meter_id)),
                ("СерийныйНомерПУ", r.meter.serial_number if r.meter else ""),
                ("ИндексОПС", pcode),
                ("КодРесурса", rcode),
                ("Период", r.period),
                ("ТекущееПоказание", f"{float(r.reading_value):.4f}"),
                ("ДоляНочногоПотребления", f"{float(r.night_share_pct or 0.0):.2f}"),
                (
                    "ТемператураНаружногоВоздуха",
                    f"{r.outdoor_temp_c:.2f}" if r.outdoor_temp_c is not None else None,
                ),
                (
                    "ТемператураВПомещении",
                    f"{r.indoor_temp_c:.2f}" if r.indoor_temp_c is not None else None,
                ),
                (
                    "ТемператураПодачи",
                    f"{r.supply_temp_c:.2f}" if r.supply_temp_c is not None else None,
                ),
                (
                    "ТемператураОбратки",
                    f"{r.return_temp_c:.2f}" if r.return_temp_c is not None else None,
                ),
                ("ДатаОчереднойПоверки", r.meter.next_verification_date if r.meter else None),
                ("ПризнакАномалии", "true" if r.anomaly_detected else "false"),
            ]
            for p_key, p_val in props_pairs:
                if p_val is None or p_val == "":
                    continue
                p_el = ET.SubElement(extra_el, f"{{{_ENTERPRISE_DATA_NS}}}Строка")
                ET.SubElement(p_el, f"{{{_ENTERPRISE_DATA_NS}}}Свойство").text = p_key
                ET.SubElement(p_el, f"{{{_ENTERPRISE_DATA_NS}}}Значение").text = p_val

    ET.indent(msg, space="  ")
    return ET.tostring(msg, encoding="utf-8", xml_declaration=True)


@router.get("/export/readings", tags=["Integration & Export"])
def export_readings(
    format: Literal["csv", "xlsx", "xml"] = Query(default="csv"),
    region_id: int | None = Query(default=None),
    period_from: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    period_to: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(
        require_roles("office_manager", "maintenance_service", "regional_manager", "admin")
    ),
) -> Response:
    if region_id is not None:
        assert_region_scope(actor, region_id)

    stmt = (
        select(MeterReading)
        .options(
            selectinload(MeterReading.office).selectinload(PostOffice.region),
            selectinload(MeterReading.meter),
            selectinload(MeterReading.resource_type),
        )
        .order_by(MeterReading.period.desc(), MeterReading.office_id)
    )
    if period_from:
        stmt = stmt.where(MeterReading.period >= period_from)
    if period_to:
        stmt = stmt.where(MeterReading.period <= period_to)

    rows = list(db.scalars(stmt).all())
    rows = [r for r in rows if r.office and is_office_in_actor_scope(actor, r.office)]
    if region_id is not None:
        rows = [r for r in rows if r.office and r.office.region_id == region_id]

    all_tariffs = list(db.scalars(select(Tariff)).all())
    tariffs_by_reg_res: dict[tuple[int, int], list[Tariff]] = {}
    for t in all_tariffs:
        tariffs_by_reg_res.setdefault((t.region_id, t.resource_type_id), []).append(t)

    if format == "xml":
        xml_bytes = _build_1c_enterprisedata_xml(rows, tariffs_by_reg_res)
        return Response(
            content=xml_bytes,
            media_type="application/xml; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="energopassport_1c_enterprisedata.xml"'
            },
        )

    headers = [
        "period",
        "postal_code",
        "office_name",
        "region",
        "resource_code",
        "unit",
        "serial_number",
        "reading_value",
        "consumption",
        "night_share_pct",
        "outdoor_temp_c",
        "indoor_temp_c",
        "supply_temp_c",
        "return_temp_c",
        "cost_rub",
        "source",
        "anomaly_detected",
        "next_verification_date",
        "period_end_date",
        "okei_code",
        "tariff_rub",
        "supplier_name",
        "contract_number",
    ]

    def _accounting_tail(r: MeterReading) -> tuple[str, str, float, str, str]:
        rcode = r.resource_type.code if r.resource_type else "electricity"
        okei_code = OKEI_RESOURCE_META.get(rcode, ("245", "", ""))[0]
        reg_id = r.office.region_id if r.office else 0
        cand_t = tariffs_by_reg_res.get((reg_id, r.resource_type_id), [])
        t_obj = select_tariff_for_period(cand_t, reg_id, r.resource_type_id, period=r.period)
        base_price = t_obj.price_per_unit_rub if t_obj else DEFAULT_TARIFF_PRICES.get(rcode, 7.0)
        cons = float(r.consumption or 0.0)
        cost = float(r.cost_rub or 0.0)
        eff_tariff = round(cost / cons, 4) if cons > 0 else round(float(base_price), 4)
        sup_name, ctr_num = _resolve_supplier_1c(r.office, rcode)
        return (_period_end_date(r.period), okei_code, eff_tariff, sup_name, ctr_num)

    if format == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill

        wb = Workbook()
        header_fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
        header_font = Font(bold=True)

        def _style_header(sheet: Any) -> None:
            for cell in sheet[1]:
                cell.font = header_font
                cell.fill = header_fill
            sheet.freeze_panes = "A2"

        # Лист 1: Детальная ведомость счётчиков и показаний для 1С
        ws = wb.active
        ws.title = "Readings_1C_Export"
        ws.append(headers)
        _style_header(ws)
        for r in rows:
            end_dt, okei_code, eff_tariff, sup_name, ctr_num = _accounting_tail(r)
            raw_row = [
                r.period,
                r.office.postal_code if r.office else "",
                r.office.name if r.office else "",
                r.office.region.name if (r.office and r.office.region) else "",
                r.resource_type.code if r.resource_type else "",
                r.resource_type.unit if r.resource_type else "",
                r.meter.serial_number if r.meter else "",
                r.reading_value,
                r.consumption,
                r.night_share_pct,
                r.outdoor_temp_c,
                r.indoor_temp_c,
                r.supply_temp_c,
                r.return_temp_c,
                r.cost_rub,
                r.source,
                r.anomaly_detected,
                r.meter.next_verification_date if r.meter else "",
                end_dt,
                okei_code,
                eff_tariff,
                sup_name,
                ctr_num,
            ]
            ws.append([escape_formula_cell(cell) for cell in raw_row])

        # Загружаем аномалии с учётом тех же фильтров (region_id / period_from / period_to / scope)
        anom_stmt = (
            select(Anomaly)
            .options(
                selectinload(Anomaly.office).selectinload(PostOffice.region),
                selectinload(Anomaly.resource_type),
            )
            .order_by(Anomaly.potential_saving_rub_year.desc(), Anomaly.id.desc())
        )
        if period_from:
            anom_stmt = anom_stmt.where(Anomaly.period >= period_from)
        if period_to:
            anom_stmt = anom_stmt.where(Anomaly.period <= period_to)
        anomalies = list(db.scalars(anom_stmt).all())
        anomalies = [a for a in anomalies if a.office and is_office_in_actor_scope(actor, a.office)]
        if region_id is not None:
            anomalies = [a for a in anomalies if a.office and a.office.region_id == region_id]

        # Лист 2: Сводка по регионам
        ws_reg = wb.create_sheet(title="Regional_Summary")
        ws_reg.append(
            [
                "region_code",
                "region_name",
                "climate_zone",
                "offices_count",
                "readings_count",
                "total_electricity_kwh",
                "total_heat_gcal",
                "total_cold_water_m3",
                "total_hot_water_m3",
                "total_gas_m3",
                "total_cost_rub",
                "active_anomalies_count",
                "potential_saving_year_rub",
            ]
        )
        _style_header(ws_reg)

        reg_stats: dict[int, dict[str, Any]] = {}
        office_stmt = select(PostOffice).options(selectinload(PostOffice.region))
        if region_id is not None:
            office_stmt = office_stmt.where(PostOffice.region_id == region_id)
        for off in db.scalars(office_stmt).all():
            if not off.region or not is_office_in_actor_scope(actor, off):
                continue
            bucket = reg_stats.setdefault(
                off.region.id,
                {
                    "region_code": off.region.code,
                    "region_name": off.region.name,
                    "climate_zone": off.region.climate_zone,
                    "office_ids": set(),
                    "readings_count": 0,
                    "electricity": 0.0,
                    "heat": 0.0,
                    "cold_water": 0.0,
                    "hot_water": 0.0,
                    "gas": 0.0,
                    "total_cost_rub": 0.0,
                    "active_anomalies_count": 0,
                    "potential_saving_year_rub": 0.0,
                },
            )
            bucket["office_ids"].add(off.id)

        for r in rows:
            if not r.office or not r.office.region:
                continue
            bucket = reg_stats.get(r.office.region.id)
            if not bucket:
                continue
            bucket["readings_count"] += 1
            bucket["total_cost_rub"] += float(r.cost_rub or 0.0)
            rcode = r.resource_type.code if r.resource_type else ""
            if rcode in ("electricity", "heat", "cold_water", "hot_water", "gas"):
                bucket[rcode] += float(r.consumption or 0.0)

        for a in anomalies:
            if not a.office or not a.office.region:
                continue
            bucket = reg_stats.get(a.office.region.id)
            if not bucket:
                continue
            if a.status in ("open", "in_progress"):
                bucket["active_anomalies_count"] += 1
                bucket["potential_saving_year_rub"] += float(a.potential_saving_rub_year or 0.0)

        for bucket in sorted(reg_stats.values(), key=lambda x: x["region_code"]):
            reg_row = [
                bucket["region_code"],
                bucket["region_name"],
                bucket["climate_zone"],
                len(bucket["office_ids"]),
                bucket["readings_count"],
                round(bucket["electricity"], 2),
                round(bucket["heat"], 3),
                round(bucket["cold_water"], 2),
                round(bucket["hot_water"], 2),
                round(bucket["gas"], 2),
                round(bucket["total_cost_rub"], 2),
                bucket["active_anomalies_count"],
                round(bucket["potential_saving_year_rub"], 2),
            ]
            ws_reg.append([escape_formula_cell(cell) for cell in reg_row])

        # Лист 3: Реестр перерасхода и мер экономии
        ws_anom = wb.create_sheet(title="Anomalies_And_Savings")
        ws_anom.append(
            [
                "anomaly_id",
                "period",
                "postal_code",
                "office_name",
                "region",
                "resource_code",
                "severity",
                "target_department",
                "anomaly_code",
                "status",
                "actual_value",
                "expected_twin_value",
                "overconsumption_pct",
                "potential_saving_rub_month",
                "potential_saving_rub_year",
                "est_capex_rub",
                "payback_months",
                "recommended_action_ru",
            ]
        )
        _style_header(ws_anom)
        for a in anomalies:
            anom_row = [
                a.id,
                a.period,
                a.office.postal_code if a.office else "",
                a.office.name if a.office else "",
                a.office.region.name if (a.office and a.office.region) else "",
                a.resource_type.code if a.resource_type else "",
                a.severity,
                a.target_department,
                a.anomaly_code,
                a.status,
                a.actual_value,
                a.expected_twin_value,
                a.overconsumption_pct,
                a.potential_saving_rub_month,
                a.potential_saving_rub_year,
                a.est_capex_rub,
                a.payback_months,
                a.recommended_action_ru,
            ]
            ws_anom.append([escape_formula_cell(cell) for cell in anom_row])

        buf = io.BytesIO()
        wb.save(buf)
        return Response(
            content=buf.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="energopassport_readings.xlsx"'},
        )

    out_str = io.StringIO()
    writer = csv.writer(out_str, delimiter=";")
    writer.writerow(headers)
    for r in rows:
        end_dt, okei_code, eff_tariff, sup_name, ctr_num = _accounting_tail(r)
        csv_row = [
            r.period,
            r.office.postal_code if r.office else "",
            r.office.name if r.office else "",
            r.office.region.name if (r.office and r.office.region) else "",
            r.resource_type.code if r.resource_type else "",
            r.resource_type.unit if r.resource_type else "",
            r.meter.serial_number if r.meter else "",
            r.reading_value,
            r.consumption,
            r.night_share_pct,
            r.outdoor_temp_c if r.outdoor_temp_c is not None else "",
            r.indoor_temp_c if r.indoor_temp_c is not None else "",
            r.supply_temp_c if r.supply_temp_c is not None else "",
            r.return_temp_c if r.return_temp_c is not None else "",
            r.cost_rub,
            r.source,
            "1" if r.anomaly_detected else "0",
            r.meter.next_verification_date if r.meter else "",
            end_dt,
            okei_code,
            eff_tariff,
            sup_name,
            ctr_num,
        ]
        writer.writerow([escape_formula_cell(cell) for cell in csv_row])

    csv_bytes = ("\ufeff" + out_str.getvalue()).encode("utf-8")
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="energopassport_readings.csv"'},
    )
