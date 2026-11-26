from __future__ import annotations

import base64
import json
import os
import sys
from datetime import datetime, timedelta, timezone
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
    AuditLog,
    MaintenanceTask,
    Meter,
    MeterReading,
    PostOffice,
    Region,
    User,
)
from app.rate_limit import rate_limiter  # noqa: E402
from app.rbac import (  # noqa: E402
    ROLE_DEFINITIONS,
    create_access_token,
    hash_password,
    sanitize_diff,
    verify_password,
)
from app.seed_loader import init_and_seed_db  # noqa: E402


DEMO_TEST_PASSWORD = "TestDemoPass!2026"


def _make_isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, db_name: str = "sec_test.db"):
    db_file = tmp_path / db_name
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
    return test_engine, TestSession


@pytest.fixture()
def isolated_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("LLM_PROVIDER", "local_fallback")
    monkeypatch.setenv("DEMO_DEFAULT_PASSWORD", DEMO_TEST_PASSWORD)
    monkeypatch.setenv("JWT_SECRET_KEY", "test-only-jwt-secret-key-at-least-32-chars")
    get_settings.cache_clear()
    rate_limiter.reset()

    test_engine, TestSession = _make_isolated_env(tmp_path, monkeypatch)
    with TestClient(main_mod.app) as client:
        yield client, TestSession

    main_mod.app.dependency_overrides.clear()
    rate_limiter.reset()
    get_settings.cache_clear()
    test_engine.dispose()


def test_demo_users_seeded_both_paths_and_empty_password_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    # Path 1: empty DEMO_DEFAULT_PASSWORD -> seeded as demo-disabled, login rejected
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("DEMO_DEFAULT_PASSWORD", "")
    get_settings.cache_clear()

    eng1, Sess1 = _make_isolated_env(tmp_path, monkeypatch, "path1.db")
    try:
        with TestClient(main_mod.app) as client:
            with Sess1() as db:
                users = db.scalars(select(User).order_by(User.id)).all()
                assert len(users) == 5
                assert {u.username for u in users} == {
                    "operator_190013",
                    "head_190013",
                    "eng_service",
                    "reg_director_nw",
                    "sys_admin",
                }
                assert all(u.password_hash == "demo-disabled" for u in users)
                assert verify_password("anything", "demo-disabled") is False

            r_fail = client.post(
                "/api/v1/auth/login",
                json={"username": "sys_admin", "password": "demo-disabled"},
            )
            assert r_fail.status_code == 401

        # Re-run init_and_seed_db with password configured -> idempotent upgrade without duplicates
        monkeypatch.setenv("DEMO_DEFAULT_PASSWORD", DEMO_TEST_PASSWORD)
        get_settings.cache_clear()
        with Sess1() as db:
            init_and_seed_db(db)
            users_after = db.scalars(select(User)).all()
            assert len(users_after) == 5
            assert all(verify_password(DEMO_TEST_PASSWORD, u.password_hash) for u in users_after)
    finally:
        main_mod.app.dependency_overrides.clear()
        get_settings.cache_clear()
        eng1.dispose()

    # Path 2: fallback dataset path (generate_seed blocked) -> FK-safe region_id/office_id mapping
    monkeypatch.setenv("DEMO_DEFAULT_PASSWORD", DEMO_TEST_PASSWORD)
    get_settings.cache_clear()
    monkeypatch.setitem(sys.modules, "data.generate_seed", None)

    eng2, Sess2 = _make_isolated_env(tmp_path, monkeypatch, "path2_fallback.db")
    try:
        with Sess2() as db:
            init_and_seed_db(db)
            users_fb = {u.username: u for u in db.scalars(select(User)).all()}
            assert len(users_fb) == 5
            spe = db.scalar(select(Region).where(Region.code == "RU-SPE"))
            off_190013 = db.scalar(select(PostOffice).where(PostOffice.postal_code == "190013"))
            assert spe is not None and off_190013 is not None
            assert users_fb["operator_190013"].region_id == spe.id
            assert users_fb["operator_190013"].office_id == off_190013.id
            assert users_fb["head_190013"].office_id == off_190013.id
            assert users_fb["reg_director_nw"].region_id == spe.id
            assert users_fb["sys_admin"].region_id is None
            assert users_fb["sys_admin"].password_hash.startswith("pbkdf2_sha256$")
            assert DEMO_TEST_PASSWORD not in users_fb["sys_admin"].password_hash
    finally:
        main_mod.app.dependency_overrides.clear()
        get_settings.cache_clear()
        eng2.dispose()


def test_ephemeral_jwt_secret_and_key_rotation(isolated_app, monkeypatch: pytest.MonkeyPatch):
    client, _ = isolated_app
    monkeypatch.setenv("JWT_SECRET_KEY", "")
    get_settings.cache_clear()
    s1 = get_settings().effective_jwt_secret
    get_settings.cache_clear()
    s2 = get_settings().effective_jwt_secret
    assert len(s1) >= 32
    assert s1 == s2

    r_login = client.post(
        "/api/v1/auth/login",
        json={"username": "sys_admin", "password": DEMO_TEST_PASSWORD},
    )
    assert r_login.status_code == 200
    token = r_login.json()["access_token"]

    r_ok = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r_ok.status_code == 200

    # Changing secret invalidates previously issued tokens
    monkeypatch.setenv("JWT_SECRET_KEY", "rotated-jwt-secret-key-at-least-32-characters")
    get_settings.cache_clear()
    r_revoked = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r_revoked.status_code == 401


def test_auth_login_and_me_all_5_roles(isolated_app):
    client, TestSession = isolated_app
    expected = {
        "operator_190013": "office_staff",
        "head_190013": "office_manager",
        "eng_service": "maintenance_service",
        "reg_director_nw": "regional_manager",
        "sys_admin": "admin",
    }

    tokens: dict[str, str] = {}
    for uname, role in expected.items():
        r_login = client.post(
            "/api/v1/auth/login",
            json={"username": uname, "password": DEMO_TEST_PASSWORD},
        )
        assert r_login.status_code == 200
        body = r_login.json()
        assert body["token_type"] == "bearer"
        assert body["expires_in"] > 0
        assert body["user"]["username"] == uname
        assert body["user"]["role"] == role
        assert body["user"]["auth_mode"] == "jwt"
        tokens[uname] = body["access_token"]

        r_me = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {body['access_token']}"},
        )
        assert r_me.status_code == 200
        assert r_me.json()["username"] == uname
        assert r_me.json()["role"] == role
        assert r_me.json()["auth_mode"] == "jwt"

    # Wrong password & unknown user
    r_bad_pw = client.post(
        "/api/v1/auth/login",
        json={"username": "sys_admin", "password": "wrong-password"},
    )
    assert r_bad_pw.status_code == 401
    r_unknown = client.post(
        "/api/v1/auth/login",
        json={"username": "nonexistent_user", "password": DEMO_TEST_PASSWORD},
    )
    assert r_unknown.status_code == 401

    with TestSession() as db:
        logs = db.scalars(
            select(AuditLog).where(AuditLog.action.in_(["auth_login_success", "auth_login_failed"]))
        ).all()
        assert any(l.action == "auth_login_success" for l in logs)
        assert any(l.action == "auth_login_failed" for l in logs)
        for l in logs:
            serialized = json.dumps(l.diff_json or {}, ensure_ascii=False)
            assert DEMO_TEST_PASSWORD not in serialized
            assert "wrong-password" not in serialized
            for tok in tokens.values():
                assert tok not in serialized


def test_jwt_edge_cases_rejected_in_both_demo_modes(isolated_app, monkeypatch: pytest.MonkeyPatch):
    client, TestSession = isolated_app
    with TestSession() as db:
        user = db.scalar(select(User).where(User.username == "sys_admin"))
        assert user is not None
        expired_token, _ = create_access_token(user, expires_minutes=-5)
        # Ensure exp is definitely in the past by patching payload directly if needed
        valid_token, _ = create_access_token(user, expires_minutes=10)

    h_b64, p_b64, s_b64 = valid_token.split(".")
    tampered_sig = f"{h_b64}.{p_b64}.{'A' * len(s_b64)}"
    alg_none_hdr = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').decode().rstrip("=")
    alg_none_tok = f"{alg_none_hdr}.{p_b64}."

    bad_headers = [
        {"Authorization": f"Bearer {expired_token}"},
        {"Authorization": f"Bearer {tampered_sig}"},
        {"Authorization": f"Bearer {alg_none_tok}"},
        {"Authorization": "Bearer admin"},
        {"Authorization": "Bearer "},
        {"Authorization": "Basic dXNlcjpwYXNz"},
    ]

    for demo_val in ("true", "false"):
        monkeypatch.setenv("DEMO_MODE", demo_val)
        get_settings.cache_clear()
        for hdr in bad_headers:
            r = client.get("/api/v1/auth/me", headers=hdr)
            assert r.status_code == 401, f"Expected 401 for {hdr} with DEMO_MODE={demo_val}, got {r.status_code}"
            assert "Bearer" in r.headers.get("www-authenticate", "")


def test_demo_mode_true_vs_false_and_rbac(isolated_app, monkeypatch: pytest.MonkeyPatch):
    client, _ = isolated_app

    # DEMO_MODE=true: fallback to admin, X-Demo-Role works, unknown X-Demo-Role -> 400
    r_default = client.get("/api/v1/auth/me")
    assert r_default.status_code == 200
    assert r_default.json()["role"] == "admin"
    assert r_default.json()["auth_mode"] == "demo_default"

    r_hdr = client.get("/api/v1/auth/me", headers={"X-Demo-Role": "office_staff"})
    assert r_hdr.status_code == 200
    assert r_hdr.json()["role"] == "office_staff"
    assert r_hdr.json()["auth_mode"] == "demo_header"

    r_bad_role = client.get("/api/v1/auth/me", headers={"X-Demo-Role": "hacker"})
    assert r_bad_role.status_code == 400

    # Login as office_staff & admin
    staff_tok = client.post(
        "/api/v1/auth/login",
        json={"username": "operator_190013", "password": DEMO_TEST_PASSWORD},
    ).json()["access_token"]
    admin_tok = client.post(
        "/api/v1/auth/login",
        json={"username": "sys_admin", "password": DEMO_TEST_PASSWORD},
    ).json()["access_token"]

    # Valid Bearer JWT overrides X-Demo-Role even in DEMO_MODE=true
    r_override = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {staff_tok}", "X-Demo-Role": "admin"},
    )
    assert r_override.status_code == 200
    assert r_override.json()["role"] == "office_staff"
    assert r_override.json()["auth_mode"] == "jwt"

    # Switch to DEMO_MODE=false -> X-Demo-Role and unauthenticated requests MUST be 401
    monkeypatch.setenv("DEMO_MODE", "false")
    get_settings.cache_clear()

    for method, path in (
        ("GET", "/api/v1/auth/me"),
        ("GET", "/api/v1/auth/roles"),
        ("GET", "/api/v1/offices"),
        ("GET", "/api/v1/readings"),
        ("GET", "/api/v1/audit-logs"),
    ):
        assert client.request(method, path).status_code == 401
        assert client.request(method, path, headers={"X-Demo-Role": "admin"}).status_code == 401

    assert (
        client.post(
            "/api/v1/ai/chat",
            headers={"X-Demo-Role": "admin"},
            json={"message": "Привет"},
        ).status_code
        == 401
    )

    # Valid JWT works in DEMO_MODE=false and enforces RBAC 403
    assert client.get("/api/v1/offices", headers={"Authorization": f"Bearer {staff_tok}"}).status_code == 200
    r_staff_audit = client.get("/api/v1/audit-logs", headers={"Authorization": f"Bearer {staff_tok}"})
    assert r_staff_audit.status_code == 403

    r_staff_cf = client.post(
        "/api/v1/custom-fields",
        headers={"Authorization": f"Bearer {staff_tok}"},
        json={
            "entity_type": "post_office",
            "field_key": "forbidden_cf",
            "field_label": "Forbidden",
            "field_type": "text",
        },
    )
    assert r_staff_cf.status_code == 403

    r_admin_audit = client.get("/api/v1/audit-logs", headers={"Authorization": f"Bearer {admin_tok}"})
    assert r_admin_audit.status_code == 200


def test_sensitive_diff_keys_redaction():
    raw = {
        "password": "MySecretPassword123",
        "password_hash": "pbkdf2_sha256$200000$abc$def",
        "password_plain": "plain_pw",
        "token": "tok_1234567890",
        "access_token": "eyJhbGciOiJIUzI1NiJ9.payload.sig",
        "refresh_token": "ref_987654321",
        "jwt": "jwt_secret_value",
        "authorization": "Bearer secret_token_here",
        "secret": "top_secret_value",
        "secret_key": "sk_live_12345",
        "api_key": "ak_test_99999",
        "responsible_phone": "+7 (900) 123-45-67",
        "nested": {
            "access_token": "nested_jwt_value",
            "safe_field": "visible",
        },
        "items": [
            {"password": "list_secret_password", "name": "item1"},
        ],
    }
    sanitized = sanitize_diff(raw)
    assert sanitized is not None
    assert sanitized["nested"]["safe_field"] == "visible"
    assert sanitized["items"][0]["name"] == "item1"
    dumped = json.dumps(sanitized, ensure_ascii=False)
    for forbidden in (
        "MySecretPassword123",
        "pbkdf2_sha256$200000$abc$def",
        "plain_pw",
        "tok_1234567890",
        "eyJhbGciOiJIUzI1NiJ9",
        "ref_987654321",
        "jwt_secret_value",
        "secret_token_here",
        "top_secret_value",
        "sk_live_12345",
        "ak_test_99999",
        "123-45",
        "nested_jwt_value",
        "list_secret_password",
    ):
        assert forbidden not in dumped


def test_antifraud_af1_reading_tampering_and_forward_non_trigger(isolated_app):
    client, TestSession = isolated_app

    with TestSession() as db:
        off = db.scalar(select(PostOffice).where(PostOffice.postal_code == "190013"))
        assert off is not None
        meter = db.scalar(select(Meter).where(Meter.office_id == off.id))
        assert meter is not None
        readings = list(
            db.scalars(
                select(MeterReading)
                .where(MeterReading.meter_id == meter.id)
                .order_by(MeterReading.period.asc())
            ).all()
        )
        assert len(readings) >= 3
        meter_id = meter.id
        office_id = off.id
        latest_r = readings[-1]
        prev_r = readings[-2]
        older_r = readings[1]

    # 1. Legitimate forward period (+125.0 like test_smoke.py) -> must NOT trigger AF-1
    r_fwd = client.post(
        "/api/v1/readings",
        json={
            "meter_id": meter_id,
            "period": "2026-12",
            "reading_value": round(latest_r.reading_value + 125.0, 2),
            "night_share_pct": 20.0,
        },
    )
    assert r_fwd.status_code == 201

    with TestSession() as db:
        af_logs_after_fwd = db.scalars(
            select(AuditLog).where(AuditLog.action == "antifraud_reading_tampering")
        ).all()
        assert len(af_logs_after_fwd) == 0

    # 2. Backdated period edit -> triggers backdated_period_edit + IB Anomaly
    r_back_edit = client.post(
        "/api/v1/readings",
        json={
            "meter_id": meter_id,
            "period": older_r.period,
            "reading_value": round(older_r.reading_value + 1.0, 2),
            "night_share_pct": 18.0,
        },
    )
    assert r_back_edit.status_code == 201

    # 3. Backdated period insert -> triggers backdated_period_insert
    r_back_insert = client.post(
        "/api/v1/readings",
        json={
            "meter_id": meter_id,
            "period": "2025-01",
            "reading_value": 100.0,
            "night_share_pct": 18.0,
        },
    )
    assert r_back_insert.status_code == 201

    # 4. Same-period rollback & >=30% drop & <=35% median on latest_r.period (which is < max 2026-12 too)
    # Pick reading_value >= prev_r.reading_value so negative-diff check passes, yet < latest_r.reading_value
    rollback_val = round(prev_r.reading_value + 5.0, 2)
    assert rollback_val < latest_r.reading_value
    r_rollback = client.post(
        "/api/v1/readings",
        json={
            "meter_id": meter_id,
            "period": latest_r.period,
            "reading_value": rollback_val,
            "night_share_pct": 18.0,
        },
    )
    assert r_rollback.status_code == 201

    with TestSession() as db:
        af_logs = db.scalars(
            select(AuditLog)
            .where(AuditLog.action == "antifraud_reading_tampering")
            .order_by(AuditLog.id.asc())
        ).all()
        assert len(af_logs) == 3
        all_reasons = {reason for log in af_logs for reason in (log.diff_json or {}).get("reasons", [])}
        assert "backdated_period_edit" in all_reasons
        assert "backdated_period_insert" in all_reasons
        assert "reading_value_rollback" in all_reasons
        assert "consumption_drop_over_30pct" in all_reasons
        assert "consumption_below_median_threshold" in all_reasons

        sec_anoms = db.scalars(
            select(Anomaly).where(
                Anomaly.office_id == office_id,
                Anomaly.anomaly_code == "antifraud_reading_tampering",
                Anomaly.target_department == "security",
            )
        ).all()
        assert len(sec_anoms) >= 1
        assert all(a.severity == "critical" and a.status == "open" for a in sec_anoms)


def test_antifraud_af2_fast_closure_and_non_triggers(isolated_app):
    client, TestSession = isolated_app

    with TestSession() as db:
        office = db.scalar(select(PostOffice).order_by(PostOffice.id.asc()))
        anom = db.scalar(select(Anomaly).order_by(Anomaly.id.asc()))
        assert office is not None
        office_id = office.id
        anom_id = anom.id if anom else None

    # 1. Fast closure of newly created repair task -> triggers AF-2
    r_create_repair = client.post(
        "/api/v1/maintenance",
        json={
            "office_id": office_id,
            "task_type": "repair",
            "title": "Аварийный ремонт щита ВРУ",
            "scheduled_date": "2026-11-30",
            "cost_rub": 12000.0,
            "linked_anomaly_id": anom_id,
        },
    )
    assert r_create_repair.status_code == 201
    repair_id = r_create_repair.json()["id"]

    r_close_fast = client.patch(
        f"/api/v1/maintenance/{repair_id}",
        json={"status": "done", "notes": "Закрыто мгновенно"},
    )
    assert r_close_fast.status_code == 200

    # 2. Aged repair task (created 30 min ago) -> must NOT trigger AF-2
    r_create_aged = client.post(
        "/api/v1/maintenance",
        json={
            "office_id": office_id,
            "task_type": "repair",
            "title": "Нормативный ремонт автоматики",
            "scheduled_date": "2026-11-30",
            "cost_rub": 5000.0,
        },
    )
    assert r_create_aged.status_code == 201
    aged_id = r_create_aged.json()["id"]

    with TestSession() as db:
        aged_task = db.scalar(select(MaintenanceTask).where(MaintenanceTask.id == aged_id))
        assert aged_task is not None
        aged_task.created_at = datetime.now(timezone.utc) - timedelta(minutes=30)
        db.commit()

    r_close_aged = client.patch(
        f"/api/v1/maintenance/{aged_id}",
        json={"status": "done"},
    )
    assert r_close_aged.status_code == 200

    # 3. Newly created cleaning task (non-repair, no linked_anomaly_id) -> must NOT trigger AF-2
    r_create_clean = client.post(
        "/api/v1/maintenance",
        json={
            "office_id": office_id,
            "task_type": "cleaning",
            "title": "Плановая уборка зала",
            "scheduled_date": "2026-11-30",
            "cost_rub": 1500.0,
        },
    )
    assert r_create_clean.status_code == 201
    clean_id = r_create_clean.json()["id"]
    assert client.patch(f"/api/v1/maintenance/{clean_id}", json={"status": "done"}).status_code == 200

    # 4. Newly created maintenance task linked to an anomaly -> MUST trigger AF-2 on fast closure
    if anom_id is not None:
        r_create_linked = client.post(
            "/api/v1/maintenance",
            json={
                "office_id": office_id,
                "task_type": "maintenance",
                "title": "Устранение аномалии по связи",
                "scheduled_date": "2026-11-30",
                "cost_rub": 3000.0,
                "linked_anomaly_id": anom_id,
            },
        )
        assert r_create_linked.status_code == 201
        linked_id = r_create_linked.json()["id"]
        assert client.patch(f"/api/v1/maintenance/{linked_id}", json={"status": "done"}).status_code == 200

    with TestSession() as db:
        af2_logs = db.scalars(
            select(AuditLog)
            .where(AuditLog.action == "antifraud_fast_closure")
            .order_by(AuditLog.id.asc())
        ).all()
        expected_ids = [repair_id, linked_id] if anom_id is not None else [repair_id]
        assert [l.entity_id for l in af2_logs] == expected_ids

        af2_anoms = db.scalars(
            select(Anomaly).where(
                Anomaly.anomaly_code == "antifraud_fast_closure",
                Anomaly.target_department == "security",
            )
        ).all()
        assert len(af2_anoms) == len(expected_ids)
        assert all(a.severity == "high" and a.status == "open" for a in af2_anoms)


def test_rate_limit_ai_chat_and_ocr_with_auth_before_429(
    isolated_app, monkeypatch: pytest.MonkeyPatch
):
    client, _ = isolated_app
    monkeypatch.setenv("RATE_LIMIT_AI_CHAT_REQUESTS", "3")
    monkeypatch.setenv("RATE_LIMIT_OCR_REQUESTS", "2")
    monkeypatch.setenv("RATE_LIMIT_WINDOW_SECONDS", "60")
    get_settings.cache_clear()
    rate_limiter.reset()

    # 1. /ai/chat rate limit (3 allowed, 4th -> 429 + Retry-After)
    for _ in range(3):
        r = client.post("/api/v1/ai/chat", json={"message": "Краткая сводка по сети"})
        assert r.status_code == 200

    r_429_ai = client.post("/api/v1/ai/chat", json={"message": "Четвёртый запрос"})
    assert r_429_ai.status_code == 429
    assert int(r_429_ai.headers["Retry-After"]) >= 1

    # Auth runs before rate limit in DEMO_MODE=false
    monkeypatch.setenv("DEMO_MODE", "false")
    get_settings.cache_clear()
    r_unauth_ai = client.post("/api/v1/ai/chat", json={"message": "Без токена"})
    assert r_unauth_ai.status_code == 401

    monkeypatch.setenv("DEMO_MODE", "true")
    get_settings.cache_clear()

    # 2. /readings/ocr rate limit (2 allowed, 3rd -> 429 + Retry-After)
    for _ in range(2):
        r_ocr = client.post(
            "/api/v1/readings/ocr",
            files={"file": ("meter_190000_elec.jpg", b"fake-jpeg-190000", "image/jpeg")},
        )
        assert r_ocr.status_code == 200

    r_429_ocr = client.post(
        "/api/v1/readings/ocr",
        files={"file": ("meter_190000_elec.jpg", b"fake-jpeg-190000", "image/jpeg")},
    )
    assert r_429_ocr.status_code == 429
    assert int(r_429_ocr.headers["Retry-After"]) >= 1

    # RBAC (403) runs BEFORE rate limit even for unauthorized role
    r_403_ocr = client.post(
        "/api/v1/readings/ocr",
        headers={"X-Demo-Role": "maintenance_service"},
        files={"file": ("meter_190000_elec.jpg", b"fake-jpeg-190000", "image/jpeg")},
    )
    assert r_403_ocr.status_code == 403

    # Auth (401) runs BEFORE rate limit on /readings/ocr in DEMO_MODE=false
    monkeypatch.setenv("DEMO_MODE", "false")
    get_settings.cache_clear()
    r_401_ocr = client.post(
        "/api/v1/readings/ocr",
        files={"file": ("meter_190000_elec.jpg", b"fake-jpeg-190000", "image/jpeg")},
    )
    assert r_401_ocr.status_code == 401


def test_openapi_yaml_sync_with_app_openapi():
    openapi_path = REPO_ROOT / "docs" / "openapi.yaml"
    if not openapi_path.is_file():
        pytest.skip("docs/openapi.yaml отсутствует в окружении запуска")

    yaml_spec = yaml.safe_load(openapi_path.read_text(encoding="utf-8"))
    app_spec = main_mod.app.openapi()

    sec_schemes = yaml_spec.get("components", {}).get("securitySchemes", {})
    assert "BearerAuth" in sec_schemes
    assert "DemoRoleHeader" in sec_schemes

    # Compare all /api/v1/* paths and HTTP methods
    yaml_ops: dict[tuple[str, str], dict] = {}
    for p, methods in yaml_spec["paths"].items():
        for m, op in methods.items():
            yaml_ops[(f"/api/v1{p}", m.lower())] = op

    app_ops: dict[tuple[str, str], dict] = {}
    for p, methods in app_spec["paths"].items():
        if not p.startswith("/api/v1"):
            continue
        for m, op in methods.items():
            app_ops[(p, m.lower())] = op

    assert set(yaml_ops.keys()) == set(app_ops.keys())

    # Compare query/path parameter names (excluding X-Demo-Role header handled via securitySchemes)
    for key, app_op in app_ops.items():
        yaml_op = yaml_ops[key]
        app_params = {
            par["name"]
            for par in app_op.get("parameters", [])
            if par.get("name") not in ("X-Demo-Role", "Authorization")
        }
        yaml_params = {par["name"] for par in yaml_op.get("parameters", [])}
        assert yaml_params == app_params, f"Parameter drift on {key}: {yaml_params} != {app_params}"

    # Verify /auth/login, /auth/me, and 429 + Retry-After docs
    assert ("/api/v1/auth/login", "post") in yaml_ops
    assert ("/api/v1/auth/me", "get") in yaml_ops
    assert "401" in yaml_ops[("/api/v1/auth/login", "post")]["responses"]
    assert "401" in yaml_ops[("/api/v1/auth/me", "get")]["responses"]
    for rl_key in (("/api/v1/ai/chat", "post"), ("/api/v1/readings/ocr", "post")):
        resp_429 = yaml_ops[rl_key]["responses"].get("429")
        assert resp_429 is not None
        assert "Retry-After" in resp_429.get("headers", {})

    # Verify key schema property parity with app.openapi()
    yaml_schemas = yaml_spec["components"]["schemas"]
    app_schemas = app_spec["components"]["schemas"]
    for name in (
        "LoginRequest",
        "UserProfile",
        "TokenResponse",
        "PostOfficeCreate",
        "PostOfficeUpdate",
        "MeterReadingCreate",
    ):
        assert set(yaml_schemas[name]["properties"].keys()) == set(
            app_schemas[name]["properties"].keys()
        ), f"Property drift in schema {name}"

    # PostOfficeDetail uses allOf in yaml_spec
    detail_props = set(yaml_schemas["PostOfficeSummary"]["properties"].keys()) | set(
        yaml_schemas["PostOfficeDetail"]["allOf"][1]["properties"].keys()
    )
    assert detail_props == set(app_schemas["PostOfficeDetail"]["properties"].keys())
    assert yaml_schemas["RoleCode"]["enum"] == list(ROLE_DEFINITIONS.keys())
