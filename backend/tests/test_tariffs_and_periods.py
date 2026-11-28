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


@pytest.fixture()
def isolated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("LLM_PROVIDER", "local_fallback")
    get_settings.cache_clear()
    rate_limiter.reset()

    db_file = tmp_path / "tariffs_periods.db"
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


def test_tariffs_crud_and_audit_logs_and_cost_recalculation(isolated_client: TestClient):
    regions = isolated_client.get("/api/v1/regions").json()
    dicts = isolated_client.get("/api/v1/dictionaries").json()
    elec_rt = next(rt for rt in dicts["resource_types"] if rt["code"] == "electricity")
    reg_id = regions[0]["id"]

    # 1. GET /api/v1/tariffs with filters
    r_list = isolated_client.get(
        "/api/v1/tariffs",
        params={"region_id": reg_id, "resource_code": "electricity"},
        headers={"X-Demo-Role": "regional_manager"},
    )
    assert r_list.status_code == 200
    tariffs = r_list.json()
    assert len(tariffs) >= 1
    assert all(t["region_id"] == reg_id and t["resource_code"] == "electricity" for t in tariffs)

    # 2. POST /api/v1/tariffs (admin) -> 201 + audit_logs
    r_create = isolated_client.post(
        "/api/v1/tariffs",
        headers={"X-Demo-Role": "admin"},
        json={
            "region_id": reg_id,
            "resource_type_id": elec_rt["id"],
            "price_per_unit_rub": 9.5,
            "night_price_rub": 5.2,
            "valid_from": "2026-07-01",
        },
    )
    assert r_create.status_code == 201
    created = r_create.json()
    assert created["price_per_unit_rub"] == 9.5
    assert created["night_price_rub"] == 5.2
    assert created["valid_from"] == "2026-07-01"

    # Duplicate (region, resource, valid_from) -> 409
    r_dup = isolated_client.post(
        "/api/v1/tariffs",
        headers={"X-Demo-Role": "admin"},
        json={
            "region_id": reg_id,
            "resource_type_id": elec_rt["id"],
            "price_per_unit_rub": 10.0,
            "valid_from": "2026-07-01",
        },
    )
    assert r_dup.status_code == 409

    # 3. PATCH /api/v1/tariffs/{id} -> 200 + audit_logs (tariff_changed)
    r_patch = isolated_client.patch(
        f"/api/v1/tariffs/{created['id']}",
        headers={"X-Demo-Role": "admin"},
        json={"price_per_unit_rub": 10.25, "night_price_rub": 5.8, "valid_from": "2026-08-01"},
    )
    assert r_patch.status_code == 200
    updated = r_patch.json()
    assert updated["price_per_unit_rub"] == 10.25
    assert updated["night_price_rub"] == 5.8
    assert updated["valid_from"] == "2026-08-01"

    # Verify audit log recorded both tariff_created and tariff_changed
    logs = isolated_client.get("/api/v1/audit-logs", headers={"X-Demo-Role": "admin"}).json()
    assert any(l["action"] == "tariff_created" and l["entity_id"] == created["id"] for l in logs)
    changed_log = next(
        (l for l in logs if l["action"] == "tariff_changed" and l["entity_id"] == created["id"]),
        None,
    )
    assert changed_log is not None
    assert changed_log["diff_json"]["old_price_per_unit_rub"] == 9.5
    assert changed_log["diff_json"]["new_price_per_unit_rub"] == 10.25

    # 4. New reading uses the latest tariff (valid_from=2026-08-01)
    offices_in_reg = isolated_client.get("/api/v1/offices", params={"region_id": reg_id}).json()
    detail = isolated_client.get(f"/api/v1/offices/{offices_in_reg[0]['id']}").json()
    elec_meter = next(m for m in detail["meters"] if m["resource_code"] == "electricity")
    base_val = elec_meter["last_reading_value"] or 1000.0
    r_read = isolated_client.post(
        "/api/v1/readings",
        json={
            "meter_id": elec_meter["id"],
            "period": "2026-12",
            "reading_value": round(base_val + 100.0, 2),
            "night_share_pct": 0.0,
        },
    )
    assert r_read.status_code == 201
    assert r_read.json()["cost_rub"] == pytest.approx(1025.0, abs=0.05)


def test_tariffs_rbac_all_five_roles_and_validation_boundaries(isolated_client: TestClient):
    regions = isolated_client.get("/api/v1/regions").json()
    dicts = isolated_client.get("/api/v1/dictionaries").json()
    elec_rt = next(rt for rt in dicts["resource_types"] if rt["code"] == "electricity")
    tariffs = isolated_client.get("/api/v1/tariffs", headers={"X-Demo-Role": "admin"}).json()
    tid = tariffs[0]["id"]

    # GET /tariffs RBAC: office_staff & office_manager -> 403; maintenance/regional/admin -> 200
    for role in ("office_staff", "office_manager"):
        assert isolated_client.get("/api/v1/tariffs", headers={"X-Demo-Role": role}).status_code == 403
    for role in ("maintenance_service", "regional_manager", "admin"):
        assert isolated_client.get("/api/v1/tariffs", headers={"X-Demo-Role": role}).status_code == 200

    # POST & PATCH /tariffs RBAC: only admin allowed
    payload = {
        "region_id": regions[0]["id"],
        "resource_type_id": elec_rt["id"],
        "price_per_unit_rub": 8.8,
        "valid_from": "2026-09-01",
    }
    for role in ("office_staff", "office_manager", "maintenance_service", "regional_manager"):
        assert isolated_client.post("/api/v1/tariffs", headers={"X-Demo-Role": role}, json=payload).status_code == 403
        assert isolated_client.patch(
            f"/api/v1/tariffs/{tid}", headers={"X-Demo-Role": role}, json={"price_per_unit_rub": 8.9}
        ).status_code == 403

    # Validation boundaries: price <= 0, NaN, invalid calendar date, 404 region/tariff
    assert isolated_client.post(
        "/api/v1/tariffs",
        headers={"X-Demo-Role": "admin"},
        json={**payload, "price_per_unit_rub": 0.0},
    ).status_code == 422
    assert isolated_client.post(
        "/api/v1/tariffs",
        headers={"X-Demo-Role": "admin"},
        json={**payload, "valid_from": "2026-02-30"},
    ).status_code == 422
    r_nan = isolated_client.post(
        "/api/v1/tariffs",
        headers={"X-Demo-Role": "admin", "Content-Type": "application/json"},
        content=b'{"region_id": 1, "resource_type_id": 1, "price_per_unit_rub": NaN}',
    )
    assert r_nan.status_code == 422
    assert isolated_client.patch(
        "/api/v1/tariffs/999999",
        headers={"X-Demo-Role": "admin"},
        json={"price_per_unit_rub": 8.5},
    ).status_code == 404


def test_period_comparison_mom_and_yoy_and_anomalies_period_filter(isolated_client: TestClient):
    # 1. MoM comparison on seeded data (2026-11 vs 2026-10)
    r_mom = isolated_client.get(
        "/api/v1/analytics/period-comparison",
        params={"compare_mode": "mom", "period": "2026-11"},
    )
    assert r_mom.status_code == 200
    mom = r_mom.json()
    assert mom["compare_mode"] == "mom"
    assert mom["current_period"] == "2026-11"
    assert mom["baseline_period"] == "2026-10"
    assert mom["offices_count"] >= 4
    assert mom["current_total_cost_rub"] > 0
    assert mom["baseline_total_cost_rub"] > 0
    assert mom["cost_delta_pct"] is not None
    heat_item = next((x for x in mom["by_resource"] if x["resource_code"] == "heat"), None)
    assert heat_item is not None
    assert heat_item["weather_normalized_delta_pct"] is not None

    # 2. YoY comparison (2026-11 vs 2025-11) — insert 2025-11 reading for an office to verify exact delta
    offices = isolated_client.get("/api/v1/offices").json()
    detail = isolated_client.get(f"/api/v1/offices/{offices[0]['id']}").json()
    elec_meter = next(m for m in detail["meters"] if m["resource_code"] == "electricity")
    r_prev_yr = isolated_client.post(
        "/api/v1/readings",
        json={
            "meter_id": elec_meter["id"],
            "period": "2025-11",
            "reading_value": 1000.0,
            "is_meter_replacement": True,
        },
    )
    assert r_prev_yr.status_code == 201

    r_yoy = isolated_client.get(
        "/api/v1/analytics/period-comparison",
        params={
            "compare_mode": "yoy",
            "period": "2026-11",
            "office_id": detail["id"],
            "resource_code": "electricity",
        },
    )
    assert r_yoy.status_code == 200
    yoy = r_yoy.json()
    assert yoy["compare_mode"] == "yoy"
    assert yoy["baseline_period"] == "2025-11"
    assert yoy["offices_count"] == 1
    assert len(yoy["by_resource"]) == 1
    assert yoy["by_resource"][0]["baseline_consumption"] == pytest.approx(1000.0, abs=0.01)
    assert yoy["by_resource"][0]["consumption_delta_pct"] is not None

    # 3. Anomalies period_from / period_to filter
    r_anom_filt = isolated_client.get(
        "/api/v1/analytics/anomalies",
        params={"period_from": "2026-11", "period_to": "2026-11"},
    )
    assert r_anom_filt.status_code == 200
    anoms = r_anom_filt.json()
    assert len(anoms) >= 1
    assert all(a["period"] == "2026-11" for a in anoms)
