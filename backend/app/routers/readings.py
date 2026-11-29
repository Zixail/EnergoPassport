from __future__ import annotations

import csv
from email.parser import BytesParser
from email.policy import default as email_default_policy
import importlib.util
import io
import re
from statistics import median
from typing import Any, Literal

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
    rows_dicts: list[dict[str, Any]] = []

    if filename.endswith(".xlsx"):
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        ws = wb.active
        if ws is not None:
            all_rows = list(ws.iter_rows(values_only=True))
            if all_rows:
                headers = [str(h or "").strip().lower() for h in all_rows[0]]
                for row in all_rows[1:]:
                    if any(cell is not None for cell in row):
                        rows_dicts.append(dict(zip(headers, row)))
    elif filename.endswith(".csv"):
        text_content = raw_bytes.decode("utf-8-sig", errors="replace")
        delimiter = ";" if text_content.splitlines() and ";" in text_content.splitlines()[0] else ","
        reader = csv.DictReader(io.StringIO(text_content), delimiter=delimiter)
        for row in reader:
            rows_dicts.append({(k or "").strip().lower(): v for k, v in row.items()})
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Поддерживаются только файлы форматов .csv и .xlsx.",
        )

    res_types = db.scalars(select(ResourceType)).all()
    res_by_id = {rt.id: rt for rt in res_types}
    res_by_code = {rt.code: rt for rt in res_types}
    meters = db.scalars(select(Meter).options(selectinload(Meter.office))).all()
    meter_by_serial = {m.serial_number.lower(): m for m in meters}
    meter_by_postal_res = {
        (m.office.postal_code, m.resource_type_id): m for m in meters if m.office
    }

    imported = 0
    skipped = 0
    errors: list[str] = []
    affected_targets: set[tuple[int, int, str]] = set()

    for idx, rdict in enumerate(rows_dicts, start=2):
        try:
            meter_id_val = rdict.get("meter_id")
            if meter_id_val not in (None, ""):
                resolved_meter_id = int(meter_id_val)
            elif rdict.get("serial_number"):
                m_found = meter_by_serial.get(str(rdict["serial_number"]).strip().lower())
                if not m_found:
                    raise ValueError(f"Счётчик '{rdict['serial_number']}' не найден.")
                resolved_meter_id = m_found.id
            else:
                pcode = str(rdict.get("postal_code") or "").strip()
                rcode = str(rdict.get("resource_code") or "electricity").strip()
                rt = res_by_code.get(rcode)
                m_found = meter_by_postal_res.get((pcode, rt.id)) if rt else None
                if not m_found:
                    raise ValueError(f"Не найден счётчик для ОПС '{pcode}' и ресурса '{rcode}'.")
                resolved_meter_id = m_found.id

            period_str = str(rdict.get("period") or "").strip()
            reading_val = float(str(rdict.get("reading_value")).replace(",", "."))
            night_pct = float(str(rdict.get("night_share_pct") or 20.0).replace(",", "."))
            out_t = (
                float(str(rdict["outdoor_temp_c"]).replace(",", "."))
                if rdict.get("outdoor_temp_c") not in (None, "")
                else None
            )
            in_t = (
                float(str(rdict["indoor_temp_c"]).replace(",", "."))
                if rdict.get("indoor_temp_c") not in (None, "")
                else None
            )
            sup_t = (
                float(str(rdict["supply_temp_c"]).replace(",", "."))
                if rdict.get("supply_temp_c") not in (None, "")
                else None
            )
            ret_t = (
                float(str(rdict["return_temp_c"]).replace(",", "."))
                if rdict.get("return_temp_c") not in (None, "")
                else None
            )

            create_req = MeterReadingCreate(
                meter_id=resolved_meter_id,
                period=period_str,
                reading_value=reading_val,
                night_share_pct=night_pct,
                outdoor_temp_c=out_t,
                indoor_temp_c=in_t,
                supply_temp_c=sup_t,
                return_temp_c=ret_t,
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
            errors.append(f"Строка {idx}: {http_exc.detail}")
        except Exception as exc:
            skipped += 1
            errors.append(f"Строка {idx}: {exc}")

    if affected_targets:
        recalculate_anomalies_for_targets(db, affected_targets)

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


@router.get("/export/readings", tags=["Integration & Export"])
def export_readings(
    format: Literal["csv", "xlsx"] = Query(default="csv"),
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
    ]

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
            if rcode in ("electricity", "heat", "cold_water"):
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
        ]
        writer.writerow([escape_formula_cell(cell) for cell in csv_row])

    csv_bytes = ("\ufeff" + out_str.getvalue()).encode("utf-8")
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="energopassport_readings.csv"'},
    )
