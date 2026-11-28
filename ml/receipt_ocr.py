"""Локальный модуль OCR для распознавания фото счётчиков и сканов квитанций ЖКХ.

Пытается использовать open-source движок `rapidocr_onnxruntime` (работает локально на CPU без внешних API).
При недоступности движка или ошибке возвращает отрицательный результат.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
import re
from typing import Any

try:
    from rapidocr_onnxruntime import RapidOCR  # type: ignore
except ImportError:  # pragma: no cover - безопасный fallback без тяжёлых пакетов
    RapidOCR = None  # type: ignore

MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024  # ИБ-ограничение: не более 10 МБ на загружаемый файл
_OCR_INSTANCE: Any = None

_MONTH_RU_MAP: dict[str, str] = {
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

_IMAGE_SIGNATURES: tuple[bytes, ...] = (
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"BM",
    b"RIFF",
    b"II*\x00",
    b"MM\x00*",
)


_DEFAULT_REC_MODEL_PATH = "/opt/rapidocr/eslav_PP-OCRv5_rec_mobile.onnx"


def _get_ocr_engine() -> Any:
    global _OCR_INSTANCE
    if RapidOCR is None:
        return None
    if _OCR_INSTANCE is None:
        try:
            rec_path = os.environ.get("RAPIDOCR_REC_MODEL_PATH", _DEFAULT_REC_MODEL_PATH)
            if rec_path and Path(rec_path).is_file():
                _OCR_INSTANCE = RapidOCR(rec_model_path=rec_path)
            else:
                _OCR_INSTANCE = RapidOCR()
        except Exception:
            _OCR_INSTANCE = None
    return _OCR_INSTANCE


def _parse_float(num_str: str) -> float | None:
    cleaned = re.sub(r"[\s\u00a0]+", "", num_str).replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _detect_resource(text: str, safe_filename: str) -> str:
    combined = f"{text}\n{safe_filename}".lower()
    if re.search(r"тепл|гкал|отопл|heat|gcal|teplo", combined):
        return "heat"
    if re.search(r"гвс|горяч\w*\s*вод|hot[_-]?water|gvs", combined):
        return "hot_water"
    if re.search(r"хвс|холодн\w*\s*вод|водоснаб|water|hvs|cws", combined):
        return "cold_water"
    if re.search(r"\bгаз\w*|gas\b|м3\s*газ", combined):
        return "gas"
    return "electricity"


def _extract_period(text: str, safe_filename: str) -> str | None:
    combined = f"{text}\n{safe_filename}"
    m_iso = re.search(r"(202[4-9])[-_/.](0[1-9]|1[0-2])", combined)
    if m_iso:
        return f"{m_iso.group(1)}-{m_iso.group(2)}"

    m_ru_num = re.search(r"(0[1-9]|1[0-2])[./](202[4-9])", combined)
    if m_ru_num:
        return f"{m_ru_num.group(2)}-{m_ru_num.group(1)}"

    lower = combined.lower()
    m_year = re.search(r"\b(202[4-9])\b", lower)
    year = m_year.group(1) if m_year else None
    for stem, mm in _MONTH_RU_MAP.items():
        if stem in lower and year:
            return f"{year}-{mm}"
    return None


def _extract_fields_from_text(raw_text: str, safe_filename: str) -> dict[str, Any]:
    resource_code = _detect_resource(raw_text, safe_filename)
    period = _extract_period(raw_text, safe_filename)

    serial_match = re.search(
        r"(?:серийн\w*\s*№?|сч[её]тчик\s*№?|прибор\s*№?|л/с|лицев\w*\s*сч[её]т|№)\s*[:#№]*\s*([А-ЯЁA-Z0-9][А-ЯЁA-Z0-9\-/]{4,22})",
        raw_text, flags=re.IGNORECASE,
    )
    serial_number = serial_match.group(1).upper() if serial_match else None

    # Capture the whole token so invalid signs, separators and non-finite values
    # cannot be silently truncated into a valid positive number.
    number = r"[+-]?(?:\d[\d \u00a0.,]*|nan|inf(?:inity)?)"
    reading_pattern = r"(?:текущ\w*\s*показан\w*|показан\w*|значение\s*сч[её]тчика|расход)\s*[:=№]*\s*(" + number + r")"
    cost_pattern = r"(?:итого\s*к\s*оплате|к\s*оплате|сумма\s*к\s*оплате|начислено|итого)\s*[:=]*\s*(" + number + r")"

    def values(pattern: str) -> list[float | None]:
        result = []
        for match in re.finditer(pattern, raw_text, flags=re.IGNORECASE):
            token = match.group(1).strip()
            if not re.fullmatch(r"[+]?\d+(?:[ \u00a0]\d{3})*(?:[.,]\d+)?", token):
                result.append(None)
                continue
            value = _parse_float(token)
            result.append(value if value is not None and math.isfinite(value) and value >= 0 else None)
        return result

    readings = values(reading_pattern)
    costs = values(cost_pattern)
    if not readings and re.fullmatch(r"\s*\d{4,7}(?:[.,]\d{1,3})?\s*", raw_text):
        readings = [_parse_float(raw_text)]
    reading_val = readings[0] if len(readings) == 1 else None
    cost_val = costs[0] if len(costs) == 1 else None
    if costs and (len(costs) != 1 or cost_val is None):
        reading_val = None

    return {
        "resource_code": resource_code,
        "serial_number": serial_number,
        "period": period,
        "reading_value": reading_val,
        "total_cost_rub": cost_val,
    }


def _failure(reason: str) -> dict[str, Any]:
    # reading_value is required as a number by the existing backend schema.
    return {"recognized": False, "confidence": 0.0, "resource_code": "electricity",
            "serial_number": None, "period": None, "reading_value": 0.0,
            "total_cost_rub": None, "raw_text": reason}


def parse_meter_image(file_bytes: bytes, filename: str) -> dict[str, Any]:
    """Распознаёт изображение локальным OCR; имя файла не является источником данных."""
    if not isinstance(file_bytes, bytes):
        return _failure("Некорректный тип файла")
    if not file_bytes:
        return _failure("Пустой файл")
    if len(file_bytes) > MAX_FILE_SIZE_BYTES:
        return _failure("Превышен максимальный размер файла (10 МБ)")
    if not file_bytes.startswith(_IMAGE_SIGNATURES):
        return _failure("Неподдерживаемое или повреждённое изображение")
    try:
        engine = _get_ocr_engine()
        if engine is None:
            return _failure("OCR-движок недоступен")
        result, _ = engine(file_bytes)
        if not result:
            return _failure("OCR не распознал текст")
        lines = [row[1].strip() for row in result
                 if len(row) >= 2 and isinstance(row[1], str) and row[1].strip()]
        joined_text = "\n".join(lines)
        if not joined_text:
            return _failure("OCR не распознал текст")
        extracted = _extract_fields_from_text(joined_text, "")
        reading = extracted["reading_value"]
        if reading is None or not math.isfinite(reading) or reading < 0:
            return _failure("Показание отсутствует, неоднозначно или некорректно")
        scores = []
        for row in result:
            if len(row) >= 2 and isinstance(row[1], str) and row[1].strip():
                if len(row) < 3 or isinstance(row[2], bool) or not isinstance(row[2], (float, int)):
                    scores = []
                    break
                score = float(row[2])
                if not math.isfinite(score) or not 0 <= score <= 1:
                    scores = []
                    break
                scores.append(score)
        cost = extracted["total_cost_rub"]
        return {"recognized": True, "confidence": round(sum(scores) / len(scores), 2) if scores else 0.0,
                "resource_code": extracted["resource_code"], "serial_number": extracted["serial_number"],
                "period": extracted["period"], "reading_value": round(reading, 2),
                "total_cost_rub": round(cost, 2) if cost is not None else None,
                "raw_text": joined_text[:1000]}
    except Exception:
        return _failure("Ошибка распознавания изображения")
