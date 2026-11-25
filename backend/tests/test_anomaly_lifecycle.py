from __future__ import annotations

import os
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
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
from app.models import (  # noqa: E402
    Anomaly,
    MaintenanceTask,
    PostOffice,
    Region,
    ResourceType,
)
from app.rate_limit import rate_limiter  # noqa: E402

DEMO_TEST_PASSWORD = "TestDemoPass!2026"


@pytest.fixture()
def isolated_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("LLM_PROVIDER", "local_fallback")
    monkeypatch.setenv("DEMO_DEFAULT_PASSWORD", DEMO_TEST_PASSWORD)
    monkeypatch.setenv("JWT_SECRET_KEY", "test-only-jwt-secret-key-at-least-32-chars")
    monkeypatch.setenv("ANTIFRAUD_MIN_REPAIR_MINUTES", "30")
    get_settings.cache_clear()
    rate_limiter.reset()

    db_file = tmp_path / "anomaly_lifecycle_test.db"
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
        yield client, TestSession

    main_mod.app.dependency_overrides.clear()
    rate_limiter.reset()
    get_settings.cache_clear()
    test_engine.dispose()


def _create_test_anomaly(
    TestSession,
    *,
    office_id: int | None = None,
    region_code: str | None = None,
    status: str = "open",
    severity: str = "high",
    est_capex_rub: float = 12500.0,
    saving_year_rub: float = 48000.0,
    recommended_action_ru: str = "Проверить узел учёта и режим освещения.",
) -> int:
    with TestSession() as db:
        if office_id is not None:
            office = db.scalar(select(PostOffice).where(PostOffice.id == office_id))
        elif region_code is not None:
            office = db.scalar(
                select(PostOffice)
                .join(Region, PostOffice.region_id == Region.id)
                .where(Region.code == region_code)
                .order_by(PostOffice.id.asc())
            )
        else:
            office = db.scalar(select(PostOffice).order_by(PostOffice.id.asc()))
        assert office is not None
        rt = db.scalar(select(ResourceType).where(ResourceType.code == "electricity"))
        if rt is None:
            rt = db.scalar(select(ResourceType).order_by(ResourceType.id.asc()))
        assert rt is not None

        anom = Anomaly(
            office_id=office.id,
            resource_type_id=rt.id,
            period="2026-11",
            severity=severity,
            target_department="maintenance",
            anomaly_code="overconsumption_test",
            actual_value=5000.0,
            expected_twin_value=3200.0,
            overconsumption_pct=56.3,
            potential_saving_rub_month=round(saving_year_rub / 12.0, 2),
            potential_saving_rub_year=saving_year_rub,
            explanation_ru="Тестовое превышение потребления относительно эталона.",
            recommended_action_ru=recommended_action_ru,
            est_capex_rub=est_capex_rub,
            payback_months=3.1,
            status=status,
        )
        db.add(anom)
        db.commit()
        db.refresh(anom)
        return anom.id


def _login_jwt(client: TestClient, username: str) -> str:
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": DEMO_TEST_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_valid_and_idempotent_status_transitions(isolated_app):
    client, TestSession = isolated_app
    headers = {"X-Demo-Role": "maintenance_service"}

    # 1. open -> in_progress -> resolved
    a1 = _create_test_anomaly(TestSession)
    r1 = client.patch(
        f"/api/v1/analytics/anomalies/{a1}",
        headers=headers,
        json={"status": "in_progress", "comment": "Взято в работу"},
    )
    assert r1.status_code == 200
    assert r1.json()["status"] == "in_progress"
    assert r1.json()["maintenance_task"] is None

    # Idempotent in_progress -> in_progress
    r1_idem = client.patch(
        f"/api/v1/analytics/anomalies/{a1}",
        headers=headers,
        json={"status": "in_progress", "comment": "Уточнение комментария"},
    )
    assert r1_idem.status_code == 200
    assert r1_idem.json()["status"] == "in_progress"

    r1_done = client.patch(
        f"/api/v1/analytics/anomalies/{a1}",
        headers=headers,
        json={"status": "resolved", "comment": "Замечание устранено"},
    )
    assert r1_done.status_code == 200
    assert r1_done.json()["status"] == "resolved"

    # 2. open -> in_progress -> false_positive
    a2 = _create_test_anomaly(TestSession)
    assert (
        client.patch(
            f"/api/v1/analytics/anomalies/{a2}",
            headers=headers,
            json={"status": "in_progress"},
        ).status_code
        == 200
    )
    r2_fp = client.patch(
        f"/api/v1/analytics/anomalies/{a2}",
        headers=headers,
        json={"status": "false_positive", "comment": "Разовая пиковая нагрузка"},
    )
    assert r2_fp.status_code == 200
    assert r2_fp.json()["status"] == "false_positive"

    # 3. Direct open -> resolved and open -> false_positive + idempotent open -> open
    a3 = _create_test_anomaly(TestSession)
    r3_idem = client.patch(
        f"/api/v1/analytics/anomalies/{a3}",
        headers=headers,
        json={"status": "open", "comment": "Оставляем открытой"},
    )
    assert r3_idem.status_code == 200
    assert r3_idem.json()["status"] == "open"

    r3_res = client.patch(
        f"/api/v1/analytics/anomalies/{a3}",
        headers=headers,
        json={"status": "resolved"},
    )
    assert r3_res.status_code == 200
    assert r3_res.json()["status"] == "resolved"

    a4 = _create_test_anomaly(TestSession)
    r4_fp = client.patch(
        f"/api/v1/analytics/anomalies/{a4}",
        headers=headers,
        json={"status": "false_positive"},
    )
    assert r4_fp.status_code == 200
    assert r4_fp.json()["status"] == "false_positive"


def test_forbidden_transitions_return_409_conflict(isolated_app):
    client, TestSession = isolated_app
    headers = {"X-Demo-Role": "admin"}

    # Terminal: resolved -> any
    a_res = _create_test_anomaly(TestSession, status="resolved")
    for target in ("open", "in_progress", "false_positive", "resolved"):
        resp = client.patch(
            f"/api/v1/analytics/anomalies/{a_res}",
            headers=headers,
            json={"status": target},
        )
        assert resp.status_code == 409, f"Expected 409 for resolved -> {target}, got {resp.status_code}"

    # Terminal: false_positive -> any
    a_fp = _create_test_anomaly(TestSession, status="false_positive")
    for target in ("open", "in_progress", "resolved", "false_positive"):
        resp = client.patch(
            f"/api/v1/analytics/anomalies/{a_fp}",
            headers=headers,
            json={"status": target},
        )
        assert resp.status_code == 409, f"Expected 409 for false_positive -> {target}, got {resp.status_code}"

    # Backward: in_progress -> open
    a_prog = _create_test_anomaly(TestSession, status="in_progress")
    resp_back = client.patch(
        f"/api/v1/analytics/anomalies/{a_prog}",
        headers=headers,
        json={"status": "open"},
    )
    assert resp_back.status_code == 409


def test_validation_404_422_and_400_on_task_creation_with_terminal_target(isolated_app):
    client, TestSession = isolated_app
    headers = {"X-Demo-Role": "maintenance_service"}

    # 404 nonexistent ID and 422 non-integer path param
    r_404 = client.patch(
        "/api/v1/analytics/anomalies/999999",
        headers=headers,
        json={"status": "in_progress"},
    )
    assert r_404.status_code == 404

    r_non_int = client.patch(
        "/api/v1/analytics/anomalies/abc",
        headers=headers,
        json={"status": "in_progress"},
    )
    assert r_non_int.status_code == 422

    a_id = _create_test_anomaly(TestSession)

    # 422 invalid status
    assert (
        client.patch(
            f"/api/v1/analytics/anomalies/{a_id}",
            headers=headers,
            json={"status": "closed"},
        ).status_code
        == 422
    )

    # 422 invalid scheduled_date formats & invalid calendar dates
    for bad_date in (
        "2026/11/25",
        "2026-02-30",
        "2026-02-29",
        "2026-13-01",
        "2026-1-1",
        "",
        "25-11-2026",
        "not-a-date",
        "20261125",
    ):
        r_bad_date = client.patch(
            f"/api/v1/analytics/anomalies/{a_id}",
            headers=headers,
            json={
                "status": "in_progress",
                "create_maintenance_task": True,
                "scheduled_date": bad_date,
            },
        )
        assert r_bad_date.status_code == 422, f"Expected 422 for {bad_date}, got {r_bad_date.status_code}"

    # 422 negative cost_rub and short/whitespace-padded task_title
    assert (
        client.patch(
            f"/api/v1/analytics/anomalies/{a_id}",
            headers=headers,
            json={"status": "in_progress", "cost_rub": -10.0},
        ).status_code
        == 422
    )
    for bad_title in ("A", "   ", " A "):
        assert (
            client.patch(
                f"/api/v1/analytics/anomalies/{a_id}",
                headers=headers,
                json={"status": "in_progress", "task_title": bad_title},
            ).status_code
            == 422
        )

    # 422 overflow boundary lengths
    assert (
        client.patch(
            f"/api/v1/analytics/anomalies/{a_id}",
            headers=headers,
            json={"status": "in_progress", "task_title": "x" * 201},
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/v1/analytics/anomalies/{a_id}",
            headers=headers,
            json={"status": "in_progress", "comment": "c" * 1001},
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/v1/analytics/anomalies/{a_id}",
            headers=headers,
            json={"status": "in_progress", "contractor_name": "k" * 161},
        ).status_code
        == 422
    )

    # 400 create_maintenance_task=True with resolved or false_positive
    for target in ("resolved", "false_positive"):
        r_400 = client.patch(
            f"/api/v1/analytics/anomalies/{a_id}",
            headers=headers,
            json={"status": target, "create_maintenance_task": True},
        )
        assert r_400.status_code == 400

    # Ensure anomaly remained open after rejected requests
    with TestSession() as db:
        anom = db.scalar(select(Anomaly).where(Anomaly.id == a_id))
        assert anom is not None and anom.status == "open"

    # 200 valid boundary inputs on fresh open anomalies
    a_b1 = _create_test_anomaly(TestSession)
    r_b1 = client.patch(
        f"/api/v1/analytics/anomalies/{a_b1}",
        headers=headers,
        json={
            "status": "in_progress",
            "create_maintenance_task": True,
            "scheduled_date": "2024-02-29",
            "task_title": "AB",
            "comment": "c" * 1000,
            "contractor_name": "k" * 160,
        },
    )
    assert r_b1.status_code == 200
    assert r_b1.json()["maintenance_task"]["scheduled_date"] == "2024-02-29"
    assert r_b1.json()["maintenance_task"]["title"] == "AB"
    assert r_b1.json()["maintenance_task"]["contractor_name"] == "k" * 160
    assert r_b1.json()["maintenance_task"]["notes"] == "c" * 1000

    a_b2 = _create_test_anomaly(TestSession)
    r_b2 = client.patch(
        f"/api/v1/analytics/anomalies/{a_b2}",
        headers=headers,
        json={
            "status": "in_progress",
            "create_maintenance_task": True,
            "scheduled_date": "2026-02-28",
            "task_title": "x" * 200,
        },
    )
    assert r_b2.status_code == 200
    assert r_b2.json()["maintenance_task"]["scheduled_date"] == "2026-02-28"
    assert r_b2.json()["maintenance_task"]["title"] == "x" * 200


def test_auto_create_maintenance_task_defaults_custom_dedup_and_af2(isolated_app):
    client, TestSession = isolated_app
    headers = {"X-Demo-Role": "maintenance_service"}

    # 1. Default values & duplicate prevention
    a1 = _create_test_anomaly(TestSession, est_capex_rub=15400.0)
    expected_default_date = (date.today() + timedelta(days=7)).isoformat()

    r1 = client.patch(
        f"/api/v1/analytics/anomalies/{a1}",
        headers=headers,
        json={"status": "in_progress", "create_maintenance_task": True},
    )
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["status"] == "in_progress"
    task1 = body1["maintenance_task"]
    assert task1 is not None
    assert task1["linked_anomaly_id"] == a1
    assert task1["office_id"] == body1["office_id"]
    assert task1["status"] == "planned"
    assert task1["task_type"] == "repair"
    assert task1["scheduled_date"] == expected_default_date
    assert task1["cost_rub"] == 15400.0
    assert task1["title"].startswith(f"Устранение аномалии #{a1}:")
    assert task1["notes"] == body1["explanation_ru"]

    # Repeated call with create_maintenance_task=True reuses existing non-done task
    r1_dup = client.patch(
        f"/api/v1/analytics/anomalies/{a1}",
        headers=headers,
        json={
            "status": "in_progress",
            "create_maintenance_task": True,
            "task_title": "Повторный заголовок не должен создать дубль",
        },
    )
    assert r1_dup.status_code == 200
    assert r1_dup.json()["maintenance_task"]["id"] == task1["id"]

    with TestSession() as db:
        linked_tasks = db.scalars(
            select(MaintenanceTask).where(MaintenanceTask.linked_anomaly_id == a1)
        ).all()
        assert len(linked_tasks) == 1

    # Visible in GET /api/v1/maintenance
    r_maint = client.get("/api/v1/maintenance", params={"office_id": body1["office_id"]}, headers=headers)
    assert r_maint.status_code == 200
    assert any(t["id"] == task1["id"] and t["linked_anomaly_id"] == a1 for t in r_maint.json())

    # AF-2 fast-closure check when closing auto-created task immediately
    r_close = client.patch(
        f"/api/v1/maintenance/{task1['id']}",
        headers=headers,
        json={"status": "done"},
    )
    assert r_close.status_code == 200
    assert r_close.json()["status"] == "done"

    with TestSession() as db:
        af2_anom = db.scalar(
            select(Anomaly).where(
                Anomaly.office_id == body1["office_id"],
                Anomaly.anomaly_code == "antifraud_fast_closure",
                Anomaly.target_department == "security",
            )
        )
        assert af2_anom is not None

    # Follow-up task creation after prior linked task is "done" (plus task_title trimming)
    r1_followup = client.patch(
        f"/api/v1/analytics/anomalies/{a1}",
        headers=headers,
        json={
            "status": "in_progress",
            "create_maintenance_task": True,
            "task_title": "  Повторный выезд по аномалии  ",
        },
    )
    assert r1_followup.status_code == 200
    followup_task = r1_followup.json()["maintenance_task"]
    assert followup_task is not None
    assert followup_task["id"] != task1["id"]
    assert followup_task["status"] == "planned"
    assert followup_task["title"] == "Повторный выезд по аномалии"

    with TestSession() as db:
        linked_tasks_after = db.scalars(
            select(MaintenanceTask).where(MaintenanceTask.linked_anomaly_id == a1)
        ).all()
        assert len(linked_tasks_after) == 2

    # 2. Custom field overrides
    a2 = _create_test_anomaly(TestSession, est_capex_rub=9000.0)
    r2 = client.patch(
        f"/api/v1/analytics/anomalies/{a2}",
        headers=headers,
        json={
            "status": "in_progress",
            "create_maintenance_task": True,
            "task_type": "verification",
            "task_title": "Внеплановая поверка счётчика ОПС",
            "contractor_name": "ООО ЭнергоСервис",
            "scheduled_date": "2026-12-15",
            "cost_rub": 4200.5,
            "comment": "Выезд согласован с РЭС",
        },
    )
    assert r2.status_code == 200
    task2 = r2.json()["maintenance_task"]
    assert task2 is not None
    assert task2["task_type"] == "verification"
    assert task2["title"] == "Внеплановая поверка счётчика ОПС"
    assert task2["contractor_name"] == "ООО ЭнергоСервис"
    assert task2["scheduled_date"] == "2026-12-15"
    assert task2["cost_rub"] == 4200.5
    assert task2["notes"] == "Выезд согласован с РЭС"

    # 3. Negative est_capex_rub clamping, explicit cost_rub=0.0 preservation, and >220-char title truncation
    a_neg_capex = _create_test_anomaly(TestSession, est_capex_rub=-500.0)
    r_neg = client.patch(
        f"/api/v1/analytics/anomalies/{a_neg_capex}",
        headers=headers,
        json={"status": "in_progress", "create_maintenance_task": True},
    )
    assert r_neg.status_code == 200
    assert r_neg.json()["maintenance_task"]["cost_rub"] == 0.0

    a_zero_cost = _create_test_anomaly(TestSession, est_capex_rub=9000.0)
    r_zero = client.patch(
        f"/api/v1/analytics/anomalies/{a_zero_cost}",
        headers=headers,
        json={"status": "in_progress", "create_maintenance_task": True, "cost_rub": 0.0},
    )
    assert r_zero.status_code == 200
    assert r_zero.json()["maintenance_task"]["cost_rub"] == 0.0

    a_long_rec = _create_test_anomaly(
        TestSession,
        recommended_action_ru="Длинная рекомендация: " + ("А" * 225),
    )
    r_long = client.patch(
        f"/api/v1/analytics/anomalies/{a_long_rec}",
        headers=headers,
        json={"status": "in_progress", "create_maintenance_task": True},
    )
    assert r_long.status_code == 200
    long_title = r_long.json()["maintenance_task"]["title"]
    assert len(long_title) == 200
    assert long_title.startswith(f"Устранение аномалии #{a_long_rec}:")


def test_rbac_all_five_roles_demo_and_jwt_and_regional_scope(
    isolated_app, monkeypatch: pytest.MonkeyPatch
):
    client, TestSession = isolated_app

    # 0. /api/v1/auth/roles permissions contract
    r_roles = client.get("/api/v1/auth/roles")
    assert r_roles.status_code == 200
    perms_by_role = {
        item["code"]: set(item["permissions"])
        for item in r_roles.json()["available_roles"]
    }
    for allowed_role in ("maintenance_service", "regional_manager", "admin"):
        assert "analytics:anomalies" in perms_by_role[allowed_role]
    for denied_role in ("office_staff", "office_manager"):
        assert "analytics:anomalies" not in perms_by_role[denied_role]

    # 1. X-Demo-Role checks (DEMO_MODE=true)
    a_demo = _create_test_anomaly(TestSession, region_code="RU-SPE")
    for denied_role in ("office_staff", "office_manager"):
        r_403 = client.patch(
            f"/api/v1/analytics/anomalies/{a_demo}",
            headers={"X-Demo-Role": denied_role},
            json={"status": "in_progress"},
        )
        assert r_403.status_code == 403, f"Expected 403 for {denied_role}, got {r_403.status_code}"

    for allowed_role in ("maintenance_service", "regional_manager", "admin"):
        a_id = _create_test_anomaly(TestSession, region_code="RU-SPE")
        r_200 = client.patch(
            f"/api/v1/analytics/anomalies/{a_id}",
            headers={"X-Demo-Role": allowed_role},
            json={"status": "in_progress"},
        )
        assert r_200.status_code == 200, f"Expected 200 for {allowed_role}, got {r_200.status_code}"

    # 2. JWT checks with DEMO_MODE=false
    tokens = {
        "office_staff": _login_jwt(client, "operator_190013"),
        "office_manager": _login_jwt(client, "head_190013"),
        "maintenance_service": _login_jwt(client, "eng_service"),
        "regional_manager": _login_jwt(client, "reg_director_nw"),  # RU-SPE only
        "admin": _login_jwt(client, "sys_admin"),
    }

    # Find an office outside RU-SPE for cross-region RBAC test
    with TestSession() as db:
        other_office = db.scalar(
            select(PostOffice)
            .join(Region, PostOffice.region_id == Region.id)
            .where(Region.code != "RU-SPE")
            .order_by(PostOffice.id.asc())
        )
        assert other_office is not None
        other_office_id = other_office.id

    a_spe = _create_test_anomaly(TestSession, region_code="RU-SPE")
    a_other = _create_test_anomaly(TestSession, office_id=other_office_id)

    monkeypatch.setenv("DEMO_MODE", "false")
    get_settings.cache_clear()

    # Unauthenticated -> 401
    assert (
        client.patch(
            f"/api/v1/analytics/anomalies/{a_spe}",
            json={"status": "in_progress"},
        ).status_code
        == 401
    )
    assert (
        client.patch(
            f"/api/v1/analytics/anomalies/{a_spe}",
            headers={"X-Demo-Role": "admin"},
            json={"status": "in_progress"},
        ).status_code
        == 401
    )

    # Denied roles via JWT -> 403
    for denied_role in ("office_staff", "office_manager"):
        assert (
            client.patch(
                f"/api/v1/analytics/anomalies/{a_spe}",
                headers={"Authorization": f"Bearer {tokens[denied_role]}"},
                json={"status": "in_progress"},
            ).status_code
            == 403
        )

    # regional_manager (RU-SPE) -> 403 on other region, 200 on own region
    assert (
        client.patch(
            f"/api/v1/analytics/anomalies/{a_other}",
            headers={"Authorization": f"Bearer {tokens['regional_manager']}"},
            json={"status": "in_progress"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/analytics/anomalies/{a_spe}",
            headers={"Authorization": f"Bearer {tokens['regional_manager']}"},
            json={"status": "in_progress"},
        ).status_code
        == 200
    )

    # maintenance_service & admin -> 200 across regions
    assert (
        client.patch(
            f"/api/v1/analytics/anomalies/{a_other}",
            headers={"Authorization": f"Bearer {tokens['maintenance_service']}"},
            json={"status": "in_progress"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/analytics/anomalies/{a_other}",
            headers={"Authorization": f"Bearer {tokens['admin']}"},
            json={"status": "resolved"},
        ).status_code
        == 200
    )


def test_audit_logs_and_downstream_analytics_impact(isolated_app):
    client, TestSession = isolated_app
    headers = {"X-Demo-Role": "admin"}

    # Pick an office without active anomalies (prefer A/B/C class so critical degrades it clearly)
    offices = client.get("/api/v1/offices", headers=headers).json()
    clean_office = next(
        (o for o in offices if o["active_anomalies_count"] == 0 and o["efficiency_class"] in ("A", "B", "C")),
        next((o for o in offices if o["active_anomalies_count"] == 0), offices[0]),
    )
    office_id = clean_office["id"]

    # Create 2 active anomalies on that office and verify overview + office detail counts
    a1 = _create_test_anomaly(
        TestSession, office_id=office_id, severity="critical", saving_year_rub=60000.0
    )
    a2 = _create_test_anomaly(
        TestSession, office_id=office_id, severity="high", saving_year_rub=40000.0
    )

    ov_before = client.get("/api/v1/analytics/overview", headers=headers).json()
    off_before = client.get(f"/api/v1/offices/{office_id}", headers=headers).json()
    assert off_before["active_anomalies_count"] == clean_office["active_anomalies_count"] + 2
    if clean_office["efficiency_class"] in ("A", "B"):
        assert off_before["efficiency_class"] > clean_office["efficiency_class"]

    # Transition a1 -> in_progress with create_maintenance_task=True (still active!)
    r_prog = client.patch(
        f"/api/v1/analytics/anomalies/{a1}",
        headers=headers,
        json={
            "status": "in_progress",
            "comment": "Назначен ремонт",
            "create_maintenance_task": True,
        },
    )
    assert r_prog.status_code == 200
    task_id = r_prog.json()["maintenance_task"]["id"]

    off_mid = client.get(f"/api/v1/offices/{office_id}", headers=headers).json()
    assert off_mid["active_anomalies_count"] == off_before["active_anomalies_count"]

    # Close both anomalies (resolved and false_positive)
    assert (
        client.patch(
            f"/api/v1/analytics/anomalies/{a1}",
            headers=headers,
            json={"status": "resolved", "comment": "Работа выполнена"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/analytics/anomalies/{a2}",
            headers=headers,
            json={"status": "false_positive", "comment": "Погрешность датчика"},
        ).status_code
        == 200
    )

    ov_after = client.get("/api/v1/analytics/overview", headers=headers).json()
    off_after = client.get(f"/api/v1/offices/{office_id}", headers=headers).json()
    assert ov_after["active_anomalies_count"] == ov_before["active_anomalies_count"] - 2
    assert ov_after["potential_saving_year_rub"] == pytest.approx(
        ov_before["potential_saving_year_rub"] - 100000.0, rel=1e-4
    )
    assert off_after["active_anomalies_count"] == clean_office["active_anomalies_count"]
    assert off_after["efficiency_class"] == clean_office["efficiency_class"]

    # Verify audit logs recorded anomaly_status_updated and maintenance_task_created
    logs = client.get("/api/v1/audit-logs", params={"limit": 50}, headers=headers).json()
    anom_logs = [
        l for l in logs if l["action"] == "anomaly_status_updated" and l["entity_id"] in (a1, a2)
    ]
    assert len(anom_logs) == 3
    assert any(
        l["entity_id"] == a1
        and l["entity_type"] == "anomaly"
        and l["diff_json"]["old_status"] == "open"
        and l["diff_json"]["new_status"] == "in_progress"
        and l["diff_json"]["linked_task_id"] == task_id
        for l in anom_logs
    )
    assert any(
        l["entity_id"] == a2
        and l["diff_json"]["old_status"] == "open"
        and l["diff_json"]["new_status"] == "false_positive"
        for l in anom_logs
    )

    task_logs = [
        l for l in logs if l["action"] == "maintenance_task_created" and l["entity_id"] == task_id
    ]
    assert len(task_logs) == 1
    assert task_logs[0]["diff_json"]["linked_anomaly_id"] == a1


def test_in_progress_anomaly_preserved_on_normal_reading_recalc(isolated_app):
    client, TestSession = isolated_app
    headers = {"X-Demo-Role": "admin"}

    offices = client.get("/api/v1/offices", headers=headers).json()
    clean = next((o for o in offices if o["active_anomalies_count"] == 0), offices[0])
    office = client.get(f"/api/v1/offices/{clean['id']}", headers=headers).json()
    elec_meter = next(m for m in office["meters"] if m["resource_code"] == "electricity")
    base_val = elec_meter["last_reading_value"] or 10000.0

    # 1. Submit overconsumption reading -> creates reactive "open" anomaly
    r_over = client.post(
        "/api/v1/readings",
        headers=headers,
        json={
            "meter_id": elec_meter["id"],
            "period": "2026-12",
            "reading_value": round(base_val + 3200.0, 2),
            "night_share_pct": 20.0,
        },
    )
    assert r_over.status_code == 201
    assert r_over.json()["anomaly_detected"] is True

    anoms_1 = [
        a
        for a in client.get(
            "/api/v1/analytics/anomalies",
            params={"office_id": office["id"]},
            headers=headers,
        ).json()
        if a["period"] == "2026-12"
        and a["resource_code"] == "electricity"
        and not a["anomaly_code"].startswith("antifraud_")
    ]
    assert len(anoms_1) == 1
    anom_id = anoms_1[0]["id"]
    assert anoms_1[0]["status"] == "open"

    # 2. Transition anomaly to "in_progress"
    r_prog = client.patch(
        f"/api/v1/analytics/anomalies/{anom_id}",
        headers=headers,
        json={"status": "in_progress", "comment": "Взято в работу до корректировки показаний"},
    )
    assert r_prog.status_code == 200
    assert r_prog.json()["status"] == "in_progress"

    # 3. Submit normal reading for same (office_id, resource_type_id, period)
    r_norm = client.post(
        "/api/v1/readings",
        headers=headers,
        json={
            "meter_id": elec_meter["id"],
            "period": "2026-12",
            "reading_value": round(base_val + 1100.0, 2),
            "night_share_pct": 18.0,
        },
    )
    assert r_norm.status_code == 201
    assert r_norm.json()["anomaly_detected"] is False

    # Verify in_progress anomaly is preserved across reactive recalculation
    with TestSession() as db:
        preserved = db.scalar(select(Anomaly).where(Anomaly.id == anom_id))
        assert preserved is not None
        assert preserved.status == "in_progress"


def test_openapi_anomaly_lifecycle_schema_parity():
    openapi_path = REPO_ROOT / "docs" / "openapi.yaml"
    if not openapi_path.is_file():
        pytest.skip("docs/openapi.yaml отсутствует в окружении запуска")

    yaml_spec = yaml.safe_load(openapi_path.read_text(encoding="utf-8"))
    app_spec = main_mod.app.openapi()
    yaml_schemas = yaml_spec["components"]["schemas"]
    app_schemas = app_spec["components"]["schemas"]

    assert "/api/v1/analytics/anomalies/{id}" in app_spec["paths"]
    assert "patch" in app_spec["paths"]["/api/v1/analytics/anomalies/{id}"]
    assert "/analytics/anomalies/{id}" in yaml_spec["paths"]
    assert "patch" in yaml_spec["paths"]["/analytics/anomalies/{id}"]

    app_patch = app_spec["paths"]["/api/v1/analytics/anomalies/{id}"]["patch"]
    yaml_patch = yaml_spec["paths"]["/analytics/anomalies/{id}"]["patch"]

    assert [p["name"] for p in app_patch.get("parameters", []) if p.get("in") == "path"] == ["id"]
    assert [p["name"] for p in yaml_patch.get("parameters", []) if p.get("in") == "path"] == ["id"]
    assert set(yaml_patch["responses"].keys()) == {"200", "400", "401", "403", "404", "409", "422"}

    assert yaml_schemas["AnomalyStatusUpdate"].get("required") == app_schemas[
        "AnomalyStatusUpdate"
    ].get("required") == ["status"]
    assert set(yaml_schemas["AnomalyStatusUpdate"]["properties"].keys()) == set(
        app_schemas["AnomalyStatusUpdate"]["properties"].keys()
    )
    lifecycle_props = set(yaml_schemas["AnomalyRecommendation"]["properties"].keys()) | set(
        yaml_schemas["AnomalyLifecycleResponse"]["allOf"][1]["properties"].keys()
    )
    assert lifecycle_props == set(app_schemas["AnomalyLifecycleResponse"]["properties"].keys())
    assert yaml_schemas["AnomalyStatusCode"]["enum"] == [
        "open",
        "in_progress",
        "resolved",
        "false_positive",
    ]


@pytest.mark.parametrize("raw_cost", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_cost_rub_returns_422_instead_of_500(isolated_app, raw_cost: str):
    client, TestSession = isolated_app
    headers = {
        "X-Demo-Role": "maintenance_service",
        "Content-Type": "application/json",
    }
    a_id = _create_test_anomaly(TestSession)

    raw_payload = (
        f'{{"status":"in_progress","create_maintenance_task":true,"cost_rub":{raw_cost}}}'
    ).encode("utf-8")

    resp = client.patch(
        f"/api/v1/analytics/anomalies/{a_id}",
        headers=headers,
        content=raw_payload,
    )
    assert resp.status_code == 422, f"Expected 422 for cost_rub={raw_cost}, got {resp.status_code}: {resp.text}"
    body = resp.json()
    assert isinstance(body.get("detail"), list) and len(body["detail"]) >= 1
    assert any(err.get("loc") == ["body", "cost_rub"] for err in body["detail"])
    assert any(err.get("input") == raw_cost for err in body["detail"])

    with TestSession() as db:
        anom = db.scalar(select(Anomaly).where(Anomaly.id == a_id))
        assert anom is not None and anom.status == "open"
        tasks = db.scalars(
            select(MaintenanceTask).where(MaintenanceTask.linked_anomaly_id == a_id)
        ).all()
        assert tasks == []
