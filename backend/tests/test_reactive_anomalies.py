from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("DEMO_MODE", "true")
os.environ.setdefault("LLM_PROVIDER", "local_fallback")

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
for p in (str(REPO_ROOT), str(BACKEND_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import app.main as main_mod  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.database import get_db  # noqa: E402
from app.rate_limit import rate_limiter  # noqa: E402


EFFICIENCY_RANK = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4}


@pytest.fixture()
def isolated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("LLM_PROVIDER", "local_fallback")
    get_settings.cache_clear()
    rate_limiter.reset()

    db_file = tmp_path / "reactive_anomalies.db"
    test_engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    TestSession = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    def _override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    main_mod.app.dependency_overrides[get_db] = _override_get_db
    monkeypatch.setattr(main_mod, "SessionLocal", TestSession)

    with TestClient(main_mod.app) as client:
        yield client

    main_mod.app.dependency_overrides.clear()
    rate_limiter.reset()
    get_settings.cache_clear()
    test_engine.dispose()


def _get_clean_office(client: TestClient) -> dict:
    offices = client.get("/api/v1/offices").json()
    clean = next((o for o in offices if o["active_anomalies_count"] == 0), offices[0])
    return client.get(f"/api/v1/offices/{clean['id']}").json()


def test_reactive_electricity_spike_creates_anomaly_and_degrades_efficiency_class(
    isolated_client: TestClient,
):
    office = _get_clean_office(isolated_client)
    elec_meter = next(m for m in office["meters"] if m["resource_code"] == "electricity")
    base_val = elec_meter["last_reading_value"] or 10000.0
    class_before = office["efficiency_class"]
    anoms_before = office["active_anomalies_count"]

    r_post = isolated_client.post(
        "/api/v1/readings",
        json={
            "meter_id": elec_meter["id"],
            "period": "2026-12",
            "reading_value": round(base_val + 3800.0, 2),
            "night_share_pct": 64.0,
            "outdoor_temp_c": -4.0,
            "indoor_temp_c": 21.0,
        },
    )
    assert r_post.status_code == 201
    assert r_post.json()["anomaly_detected"] is True

    anoms = isolated_client.get(
        "/api/v1/analytics/anomalies",
        params={"office_id": office["id"]},
    ).json()
    dec_anom = next((a for a in anoms if a["period"] == "2026-12" and a["resource_code"] == "electricity"), None)
    assert dec_anom is not None
    assert dec_anom["anomaly_code"] == "illegal_tap_mining"
    assert dec_anom["severity"] == "critical"
    assert dec_anom["target_department"] == "security"
    assert dec_anom["expected_twin_value"] > 0
    assert dec_anom["potential_saving_rub_month"] > 0
    assert dec_anom["potential_saving_rub_year"] > 0

    office_after = isolated_client.get(f"/api/v1/offices/{office['id']}").json()
    assert office_after["active_anomalies_count"] == anoms_before + 1
    assert EFFICIENCY_RANK[office_after["efficiency_class"]] > EFFICIENCY_RANK[class_before]


def test_reactive_update_same_period_updates_anomaly_in_place_and_preserves_antifraud(
    isolated_client: TestClient,
):
    office = _get_clean_office(isolated_client)
    elec_meter = next(m for m in office["meters"] if m["resource_code"] == "electricity")
    base_val = elec_meter["last_reading_value"] or 10000.0

    # 1. Сначала дневной перерасход -> overconsumption_spike (high, maintenance)
    r1 = isolated_client.post(
        "/api/v1/readings",
        json={
            "meter_id": elec_meter["id"],
            "period": "2026-12",
            "reading_value": round(base_val + 3200.0, 2),
            "night_share_pct": 20.0,
        },
    )
    assert r1.status_code == 201
    assert r1.json()["anomaly_detected"] is True

    anoms_1 = [
        a
        for a in isolated_client.get("/api/v1/analytics/anomalies", params={"office_id": office["id"]}).json()
        if a["period"] == "2026-12" and a["resource_code"] == "electricity"
    ]
    assert len(anoms_1) == 1
    assert anoms_1[0]["anomaly_code"] == "overconsumption_spike"
    first_id = anoms_1[0]["id"]

    # 2. Уточняем то же показание в большую сторону с высокой ночной долей -> обновление in-place без дублей
    r2 = isolated_client.post(
        "/api/v1/readings",
        json={
            "meter_id": elec_meter["id"],
            "period": "2026-12",
            "reading_value": round(base_val + 4100.0, 2),
            "night_share_pct": 66.0,
        },
    )
    assert r2.status_code == 201
    assert r2.json()["anomaly_detected"] is True

    anoms_2 = [
        a
        for a in isolated_client.get("/api/v1/analytics/anomalies", params={"office_id": office["id"]}).json()
        if a["period"] == "2026-12" and a["resource_code"] == "electricity"
    ]
    assert len(anoms_2) == 1
    assert anoms_2[0]["id"] == first_id
    assert anoms_2[0]["anomaly_code"] == "illegal_tap_mining"
    assert anoms_2[0]["severity"] == "critical"

    # 3. Откат показания к норме снимает энергетическую аномалию, но сохраняет антифрод-алерт AF-1
    r3 = isolated_client.post(
        "/api/v1/readings",
        json={
            "meter_id": elec_meter["id"],
            "period": "2026-12",
            "reading_value": round(base_val + 1100.0, 2),
            "night_share_pct": 18.0,
        },
    )
    assert r3.status_code == 201
    assert r3.json()["anomaly_detected"] is False

    anoms_3 = [
        a
        for a in isolated_client.get("/api/v1/analytics/anomalies", params={"office_id": office["id"]}).json()
        if a["period"] == "2026-12" and a["resource_code"] == "electricity"
    ]
    codes_3 = {a["anomaly_code"] for a in anoms_3}
    assert "illegal_tap_mining" not in codes_3
    assert "antifraud_reading_tampering" in codes_3


def test_reactive_heat_overheat_and_water_leak_classification(
    isolated_client: TestClient,
):
    office = _get_clean_office(isolated_client)
    heat_meter = next(m for m in office["meters"] if m["resource_code"] == "heat")
    water_meter = next(m for m in office["meters"] if m["resource_code"] == "cold_water")

    heat_base = heat_meter["last_reading_value"] or 100.0
    water_base = water_meter["last_reading_value"] or 400.0

    r_heat = isolated_client.post(
        "/api/v1/readings",
        json={
            "meter_id": heat_meter["id"],
            "period": "2026-12",
            "reading_value": round(heat_base + 12.5, 3),
            "outdoor_temp_c": -3.0,
            "indoor_temp_c": 26.5,
        },
    )
    assert r_heat.status_code == 201
    assert r_heat.json()["anomaly_detected"] is True

    r_water = isolated_client.post(
        "/api/v1/readings",
        json={
            "meter_id": water_meter["id"],
            "period": "2026-12",
            "reading_value": round(water_base + 70.0, 2),
            "night_share_pct": 55.0,
        },
    )
    assert r_water.status_code == 201
    assert r_water.json()["anomaly_detected"] is True

    anoms = isolated_client.get(
        "/api/v1/analytics/anomalies",
        params={"office_id": office["id"]},
    ).json()
    dec_codes = {a["anomaly_code"] for a in anoms if a["period"] == "2026-12"}
    assert "overheat_open_windows" in dec_codes
    assert "water_leak" in dec_codes


def test_reactive_batch_import_csv_creates_anomalies_and_updates_efficiency_class(
    isolated_client: TestClient,
):
    office = _get_clean_office(isolated_client)
    elec_meter = next(m for m in office["meters"] if m["resource_code"] == "electricity")
    water_meter = next(m for m in office["meters"] if m["resource_code"] == "cold_water")
    e_base = elec_meter["last_reading_value"] or 10000.0
    w_base = water_meter["last_reading_value"] or 400.0
    class_before = office["efficiency_class"]

    csv_content = (
        "meter_id;period;reading_value;night_share_pct;outdoor_temp_c;indoor_temp_c\n"
        f"{elec_meter['id']};2026-12;{round(e_base + 1150.0, 2)};18.0;-4.0;21.0\n"
        f"{water_meter['id']};2026-12;{round(w_base + 75.0, 2)};55.0;-4.0;21.0\n"
    )
    r_imp = isolated_client.post(
        "/api/v1/readings/import",
        headers={"X-Demo-Role": "office_manager"},
        files={"file": ("reactive_batch.csv", csv_content.encode("utf-8"), "text/csv")},
    )
    assert r_imp.status_code == 200
    assert r_imp.json() == {"imported_rows": 2, "skipped_rows": 0, "errors": []}

    readings_dec = isolated_client.get(
        "/api/v1/readings",
        params={"office_id": office["id"], "period_from": "2026-12", "period_to": "2026-12"},
    ).json()
    by_res = {r["resource_code"]: r for r in readings_dec}
    assert by_res["electricity"]["anomaly_detected"] is False
    assert by_res["cold_water"]["anomaly_detected"] is True

    anoms = isolated_client.get(
        "/api/v1/analytics/anomalies",
        params={"office_id": office["id"]},
    ).json()
    water_anom = next((a for a in anoms if a["period"] == "2026-12" and a["resource_code"] == "cold_water"), None)
    assert water_anom is not None
    assert water_anom["anomaly_code"] == "water_leak"

    office_after = isolated_client.get(f"/api/v1/offices/{office['id']}").json()
    assert office_after["active_anomalies_count"] >= 1
    assert EFFICIENCY_RANK[office_after["efficiency_class"]] > EFFICIENCY_RANK[class_before]
