"""Calendar windows and conservative reading deduplication for analytics.

Rows without meter_id are assumed to describe a single meter per office/resource.
Conflicting rows cannot be resolved safely and raise ValueError.
"""
import math
import re


def month_number(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", value):
        return None
    year, month = map(int, value.split("-"))
    return year * 12 + month - 1 if year >= 1 else None


def valid_readings(readings):
    unique = {}
    for row in readings:
        month = month_number(row.get("period"))
        try:
            consumption = float(row["consumption"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if month is None or not math.isfinite(consumption) or consumption < 0:
            continue
        resource = row.get("resource_code") or row.get("resource_type_id", 1)
        key = (row.get("office_id"), resource, row.get("meter_id"), month)
        if key in unique:
            # Database identifiers and ingestion metadata do not change the measurement.
            ignored = {"id", "created_by", "created_at", "source"}
            a = {k: v for k, v in unique[key].items() if k not in ignored}
            b = {k: v for k, v in row.items() if k not in ignored}
            if a != b:
                raise ValueError(f"Conflicting readings for {key}")
        else:
            unique[key] = row
    return list(unique.values())


def window(readings, end_period=None):
    rows = valid_readings(readings)
    if end_period is not None and month_number(end_period) is None:
        raise ValueError("Invalid end period; expected YYYY-MM")
    end = month_number(end_period) if end_period is not None else max((month_number(r["period"]) for r in rows), default=None)
    return [r for r in rows if end is not None and end - 11 <= month_number(r["period"]) <= end]
