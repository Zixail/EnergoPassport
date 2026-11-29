from __future__ import annotations

import csv
import io
import os
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine, inspect, select, text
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
from app.models import Anomaly, MeterReading, PostOffice, Region, ResourceType, Tariff  # noqa: E402
from app.rate_limit import rate_limiter  # noqa: E402
from app.rbac import ActorContext  # noqa: E402
from app.routers import offices as offices_router  # noqa: E402
from app.schemas import PostOfficeUpdate  # noqa: E402
from app.seed_loader import init_and_seed_db  # noqa: E402
from app.services.analytics_engine import (  # noqa: E402
    _lookup_price,
    run_anomaly_detection,
    select_tariff_for_period,
)


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("LLM_PROVIDER", "local_fallback")
    get_settings.cache_clear()
    rate_limiter.reset()

    db_file = tmp_path / "r2_r3_r4.db"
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


def _login(client: TestClient, username: str) -> dict[str, str]:
    pwd = get_settings().DEMO_DEFAULT_PASSWORD
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": pwd})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_r2_passport_completeness_hierarchy_and_four_level_dual_scoring(isolated_env):
    client, TestSession = isolated_env

    # 1. Seeded offices include complete hero offices (>=90%) and partial 1C-imported offices (<90%)
    offices = client.get("/api/v1/offices").json()
    assert len(offices) >= 4
    complete_seeded = [o for o in offices if o["passport_completeness_pct"] >= 90.0]
    assert len(complete_seeded) >= 4
    for o in offices:
        assert 0.0 <= o["passport_completeness_pct"] <= 100.0
        assert o["low_data_reliability"] is (o["passport_completeness_pct"] < 90.0)
        assert 0.0 <= o["efficiency_score"] <= 100.0
        assert 0.0 <= o["heat_efficiency_score"] <= 100.0
        assert 0.0 <= o["other_resources_efficiency_score"] <= 100.0
        assert o["macroregion"]
        assert o["ufps_name"]
    if len(offices) >= 20:
        partial_seeded = [o for o in offices if o["passport_completeness_pct"] < 90.0]
        assert len(partial_seeded) >= 4

    # 2. Create a partial minimal office -> completeness < 90%, low_data_reliability=True
    regions = client.get("/api/v1/regions").json()
    mur = next(r for r in regions if r["code"] == "RU-MUR")
    assert mur["macroregion"] == "Макрорегион Северо-Запад"
    assert mur["ufps_name"]

    pcode = f"18{uuid4().hex[:4]}"
    r_create = client.post(
        "/api/v1/offices",
        headers={"X-Demo-Role": "admin"},
        json={
            "postal_code": pcode,
            "name": f"Частичный паспорт ОПС {pcode}",
            "region_id": mur["id"],
            "office_type": "urban_standard",
            "address": "г. Мурманск, ул. Тестовая, д. 1",
            "area_sqm": 110.0,
        },
    )
    assert r_create.status_code == 201
    created = r_create.json()
    assert created["passport_completeness_pct"] < 90.0
    assert created["low_data_reliability"] is True
    assert len(created["efficiency_levels"]) == 4
    assert [lvl["level"] for lvl in created["efficiency_levels"]] == [
        "rf",
        "macroregion",
        "ufps",
        "cohort",
    ]

    # 3. Overview reflects low completeness count and macroregion/ufps summaries
    ov = client.get("/api/v1/analytics/overview", params={"region_id": mur["id"]}).json()
    assert ov["low_completeness_offices_count"] >= 1
    assert len(ov["ufps_summary"]) == 1
    assert ov["ufps_summary"][0]["low_completeness_offices_count"] >= 1
    assert len(ov["macroregions_summary"]) == 1
    assert len(ov["efficiency_levels"]) == 4

    # 4. Patch missing fields & add equipment -> completeness rises >= 90%, low_data_reliability=False
    r_patch = client.patch(
        f"/api/v1/offices/{created['id']}",
        headers={"X-Demo-Role": "admin"},
        json={
            "lat": 68.97,
            "lon": 33.07,
            "responsible_name": "Тестов Т.Т.",
            "responsible_phone": "+7 (900) 111-22-33",
            "ownership_type": "own_building",
            "tso_name": "АО Мурманэнергосбыт",
            "tso_contract_number": "ТСО-TEST-01",
            "tso_temp_schedule": "115/70",
            "floor_plan_json": {"zones": [{"code": "hall", "area_sqm": 110}]},
        },
    )
    assert r_patch.status_code == 200
    assert client.post(
        f"/api/v1/offices/{created['id']}/equipment",
        headers={"X-Demo-Role": "admin"},
        json={"category": "lighting", "name": "LED", "quantity": 10, "power_kw": 0.036},
    ).status_code == 201

    updated = client.get(f"/api/v1/offices/{created['id']}").json()
    assert updated["passport_completeness_pct"] >= 90.0
    assert updated["low_data_reliability"] is False

    # 5. TwinBenchmarkResponse exposes dual-contour & 4-level scores
    bench = client.get(f"/api/v1/analytics/benchmark/{updated['id']}").json()
    assert 0.0 <= bench["efficiency_score"] <= 100.0
    assert 0.0 <= bench["heat_efficiency_score"] <= 100.0
    assert 0.0 <= bench["other_resources_efficiency_score"] <= 100.0
    assert len(bench["efficiency_levels"]) == 4

    # 6. Heat anomaly degrades heat_efficiency_score specifically without dropping other_resources_efficiency_score
    clean = next(o for o in offices if o["active_anomalies_count"] == 0)
    before_heat = clean["heat_efficiency_score"]
    before_other = clean["other_resources_efficiency_score"]

    with TestSession() as db:
        heat_rt = db.scalar(select(ResourceType).where(ResourceType.code == "heat"))
        assert heat_rt is not None
        db.add(
            Anomaly(
                office_id=clean["id"],
                resource_type_id=heat_rt.id,
                period="2026-11",
                severity="high",
                target_department="maintenance",
                anomaly_code="overheat_open_windows",
                actual_value=12.0,
                expected_twin_value=8.0,
                overconsumption_pct=50.0,
                potential_saving_rub_month=10000.0,
                potential_saving_rub_year=70000.0,
                explanation_ru="Перетоп",
                recommended_action_ru="Регулировка",
                status="open",
            )
        )
        db.commit()

    after_det = client.get(f"/api/v1/offices/{clean['id']}").json()
    assert after_det["heat_efficiency_score"] < before_heat
    assert after_det["other_resources_efficiency_score"] == pytest.approx(before_other, abs=0.01)


def test_r3_ownership_tso_contour_and_printable_act_html_xlsx(isolated_env):
    client, _ = isolated_env

    # 1. Invalid ownership_type -> 422 on create & patch
    regions = client.get("/api/v1/regions").json()
    spe = next(r for r in regions if r["code"] == "RU-SPE")
    assert (
        client.post(
            "/api/v1/offices",
            headers={"X-Demo-Role": "admin"},
            json={
                "postal_code": "199888",
                "name": "ОПС Невалидное",
                "region_id": spe["id"],
                "office_type": "mkd_builtin",
                "ownership_type": "invalid_type",
                "address": "СПб, д. 1",
                "area_sqm": 120.0,
            },
        ).status_code
        == 422
    )

    pcode = f"19{uuid4().hex[:4]}"
    r_new = client.post(
        "/api/v1/offices",
        headers={"X-Demo-Role": "admin"},
        json={
            "postal_code": pcode,
            "name": f"<script>alert('xss')</script> ОПС {pcode}",
            "region_id": spe["id"],
            "office_type": "mkd_builtin",
            "ownership_type": "rented_mkd",
            "tso_name": "=CMD('calc') ГУП ТЭК",
            "tso_contract_number": "ТСО-777/26",
            "tso_temp_schedule": "95/70",
            "address": "г. Санкт-Петербург, Лиговский пр-кт, д. 10",
            "area_sqm": 130.0,
        },
    )
    assert r_new.status_code == 201
    office = r_new.json()
    assert office["ownership_type"] == "rented_mkd"
    assert office["tso_name"] == "=CMD('calc') ГУП ТЭК"
    assert office["tso_temp_schedule"] == "95/70"

    # PATCH invalid ownership_type -> 422
    assert (
        client.patch(
            f"/api/v1/offices/{office['id']}",
            headers={"X-Demo-Role": "admin"},
            json={"ownership_type": "lease_bad"},
        ).status_code
        == 422
    )

    # 2. Post heat reading with supply_temp_c underheating relative to 95/70 schedule at -15°C
    heat_meter = next(m for m in office["meters"] if m["resource_code"] == "heat")
    r_read = client.post(
        "/api/v1/readings",
        headers={"X-Demo-Role": "admin"},
        json={
            "meter_id": heat_meter["id"],
            "period": "2026-12",
            "reading_value": 4.5,
            "outdoor_temp_c": -15.0,
            "indoor_temp_c": 17.8,
            "supply_temp_c": 52.0,
            "return_temp_c": 44.0,
        },
    )
    assert r_read.status_code == 201
    rd = r_read.json()
    assert rd["supply_temp_c"] == 52.0
    assert rd["return_temp_c"] == 44.0
    assert rd["anomaly_detected"] is True

    anoms = client.get("/api/v1/analytics/anomalies", params={"office_id": office["id"]}).json()
    tso_anom = next((a for a in anoms if a["anomaly_code"] == "tso_underheating"), None)
    assert tso_anom is not None

    # 3. Act HTML & XLSX (including XSS escape & Formula Injection escape & 404)
    assert client.get("/api/v1/analytics/anomalies/999999/act").status_code == 404

    r_html = client.get(
        f"/api/v1/analytics/anomalies/{tso_anom['id']}/act",
        params={"format": "html"},
        headers={"X-Demo-Role": "office_staff"},
    )
    assert r_html.status_code == 200
    assert "text/html" in r_html.headers["content-type"]
    assert "<script>alert('xss')</script>" not in r_html.text
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in r_html.text
    assert "ТСО-777/26" in r_html.text
    assert "52.0" in r_html.text

    r_xlsx = client.get(
        f"/api/v1/analytics/anomalies/{tso_anom['id']}/act",
        params={"format": "xlsx"},
        headers={"X-Demo-Role": "office_staff"},
    )
    assert r_xlsx.status_code == 200
    assert "spreadsheetml.sheet" in r_xlsx.headers["content-type"]
    wb = load_workbook(io.BytesIO(r_xlsx.content), data_only=False)
    ws = wb.active
    vals = [row[1] for row in ws.iter_rows(values_only=True)]
    assert any(isinstance(v, str) and v.startswith("'=CMD('calc')") for v in vals)

    # 4. Return pipe over-temp (tso_return_temp_violation) on next period
    r_ret = client.post(
        "/api/v1/readings",
        headers={"X-Demo-Role": "admin"},
        json={
            "meter_id": heat_meter["id"],
            "period": "2027-01",
            "reading_value": 9.0,
            "outdoor_temp_c": -15.0,
            "indoor_temp_c": 21.0,
            "supply_temp_c": 80.0,
            "return_temp_c": 76.0,
        },
    )
    assert r_ret.status_code == 201
    assert r_ret.json()["anomaly_detected"] is True
    anoms_jan = client.get("/api/v1/analytics/anomalies", params={"office_id": office["id"]}).json()
    assert any(a["period"] == "2027-01" and a["anomaly_code"] == "tso_return_temp_violation" for a in anoms_jan)


def test_r4_formula_injection_escaping_preserves_negative_floats(isolated_env):
    client, TestSession = isolated_env

    # Inject dangerous strings on an office & anomaly, keep negative float outdoor_temp_c = -17.8
    with TestSession() as db:
        office = db.scalar(select(PostOffice).where(PostOffice.postal_code == "183038"))
        assert office is not None
        office.name = "=CMD('calc')"
        rt_heat = db.scalar(select(ResourceType).where(ResourceType.code == "heat"))
        assert rt_heat is not None
        reading = db.scalar(
            select(MeterReading).where(
                MeterReading.office_id == office.id,
                MeterReading.resource_type_id == rt_heat.id,
                MeterReading.period == "2026-01",
            )
        )
        if reading is not None:
            reading.outdoor_temp_c = -17.8
        anom = db.scalar(select(Anomaly).where(Anomaly.office_id == office.id))
        if anom is not None:
            anom.recommended_action_ru = "@SUM(A1:A2)"
        if office.region is not None:
            office.region.name = "+RegionMalicious"
        db.commit()

    # 1. XLSX all 3 sheets
    r_xlsx = client.get(
        "/api/v1/export/readings",
        params={"format": "xlsx"},
        headers={"X-Demo-Role": "admin"},
    )
    assert r_xlsx.status_code == 200
    wb = load_workbook(io.BytesIO(r_xlsx.content), data_only=False)

    # Sheet 1: string escaped, negative float preserved as numeric
    ws1 = wb["Readings_1C_Export"]
    rows1 = list(ws1.iter_rows(values_only=True))
    hdr1 = list(rows1[0])
    name_idx1 = hdr1.index("office_name")
    reg_idx1 = hdr1.index("region")
    tout_idx1 = hdr1.index("outdoor_temp_c")
    assert any(row[name_idx1] == "'=CMD('calc')" for row in rows1[1:])
    assert any(row[reg_idx1] == "'+RegionMalicious" for row in rows1[1:])
    neg_temps = [row[tout_idx1] for row in rows1[1:] if isinstance(row[tout_idx1], (int, float)) and row[tout_idx1] < 0]
    assert -17.8 in neg_temps
    assert not any(isinstance(row[tout_idx1], str) and row[tout_idx1].startswith("'-") for row in rows1[1:])

    # Sheet 2: Regional_Summary string escaped
    ws2 = wb["Regional_Summary"]
    rows2 = list(ws2.iter_rows(values_only=True))
    reg_idx2 = list(rows2[0]).index("region_name")
    assert any(row[reg_idx2] == "'+RegionMalicious" for row in rows2[1:])

    # Sheet 3: Anomalies_And_Savings string escaped
    ws3 = wb["Anomalies_And_Savings"]
    rows3 = list(ws3.iter_rows(values_only=True))
    act_idx3 = list(rows3[0]).index("recommended_action_ru")
    name_idx3 = list(rows3[0]).index("office_name")
    assert any(row[name_idx3] == "'=CMD('calc')" for row in rows3[1:])
    assert any(row[act_idx3] == "'@SUM(A1:A2)" for row in rows3[1:])

    # 2. CSV export: string escaped, negative float stays "-17.8" without leading quote
    r_csv = client.get(
        "/api/v1/export/readings",
        params={"format": "csv"},
        headers={"X-Demo-Role": "admin"},
    )
    assert r_csv.status_code == 200
    csv_rows = list(csv.reader(io.StringIO(r_csv.content.decode("utf-8-sig")), delimiter=";"))
    hdr_c = csv_rows[0]
    c_name = hdr_c.index("office_name")
    c_tout = hdr_c.index("outdoor_temp_c")
    assert any(row[c_name] == "'=CMD('calc')" for row in csv_rows[1:])
    assert any(row[c_tout] == "-17.8" for row in csv_rows[1:])
    assert not any(row[c_tout].startswith("'-") for row in csv_rows[1:])


def test_r4_false_positive_sync_and_no_duplicate_without_growth(isolated_env):
    client, TestSession = isolated_env
    offices = client.get("/api/v1/offices").json()
    clean = next(o for o in offices if o["active_anomalies_count"] == 0)
    detail = client.get(f"/api/v1/offices/{clean['id']}").json()
    elec_meter = next(m for m in detail["meters"] if m["resource_code"] == "electricity")
    base_val = elec_meter["last_reading_value"] or 10000.0

    # 1. Create anomaly via high night-share electricity reading
    r1 = client.post(
        "/api/v1/readings",
        headers={"X-Demo-Role": "admin"},
        json={
            "meter_id": elec_meter["id"],
            "period": "2026-12",
            "reading_value": round(base_val + 3600.0, 2),
            "night_share_pct": 62.0,
        },
    )
    assert r1.status_code == 201
    assert r1.json()["anomaly_detected"] is True

    anoms = [
        a
        for a in client.get("/api/v1/analytics/anomalies", params={"office_id": detail["id"]}).json()
        if a["period"] == "2026-12" and a["resource_code"] == "electricity"
    ]
    assert len(anoms) == 1
    anom_id = anoms[0]["id"]

    # 2. Mark as false_positive -> MeterReading.anomaly_detected resets to False
    r_fp = client.patch(
        f"/api/v1/analytics/anomalies/{anom_id}",
        headers={"X-Demo-Role": "maintenance_service"},
        json={"status": "false_positive", "comment": "Подтверждённая нагрузка ПВЗ"},
    )
    assert r_fp.status_code == 200
    with TestSession() as db:
        mr = db.scalar(
            select(MeterReading).where(
                MeterReading.meter_id == elec_meter["id"],
                MeterReading.period == "2026-12",
            )
        )
        assert mr is not None
        assert mr.anomaly_detected is False

    # 3. Re-submit SAME consumption -> must NOT create new open duplicate, keeps anomaly_detected=False
    r2 = client.post(
        "/api/v1/readings",
        headers={"X-Demo-Role": "admin"},
        json={
            "meter_id": elec_meter["id"],
            "period": "2026-12",
            "reading_value": round(base_val + 3600.0, 2),
            "night_share_pct": 64.0,
            "indoor_temp_c": 22.0,
        },
    )
    assert r2.status_code == 201
    assert r2.json()["anomaly_detected"] is False
    anoms_after_same = [
        a
        for a in client.get("/api/v1/analytics/anomalies", params={"office_id": detail["id"]}).json()
        if a["period"] == "2026-12" and a["resource_code"] == "electricity"
    ]
    assert len(anoms_after_same) == 1
    assert anoms_after_same[0]["status"] == "false_positive"

    # 4. Submit STRICTLY HIGHER consumption -> creates new open anomaly and sets anomaly_detected=True
    r3 = client.post(
        "/api/v1/readings",
        headers={"X-Demo-Role": "admin"},
        json={
            "meter_id": elec_meter["id"],
            "period": "2026-12",
            "reading_value": round(base_val + 4500.0, 2),
            "night_share_pct": 66.0,
        },
    )
    assert r3.status_code == 201
    assert r3.json()["anomaly_detected"] is True
    anoms_after_growth = [
        a
        for a in client.get("/api/v1/analytics/anomalies", params={"office_id": detail["id"]}).json()
        if a["period"] == "2026-12" and a["resource_code"] == "electricity"
    ]
    assert any(a["status"] == "open" and a["id"] != anom_id for a in anoms_after_growth)


def test_r4_rbac_labels_analytics_open_and_region_office_scoping(isolated_env):
    client, _ = isolated_env

    # 1. office_manager label check
    r_roles = client.get("/api/v1/auth/roles").json()
    om_role = next(r for r in r_roles["available_roles"] if r["code"] == "office_manager")
    assert om_role["label"] == "Руководитель АХО/АХД (куст ОПС)"

    # 2. All GET /analytics/* including /act open to all 5 roles
    anoms = client.get("/api/v1/analytics/anomalies").json()
    assert len(anoms) >= 1
    sample_anom_id = anoms[0]["id"]
    sample_office_id = anoms[0]["office_id"]
    for role in ("office_staff", "office_manager", "maintenance_service", "regional_manager", "admin"):
        hdr = {"X-Demo-Role": role}
        assert client.get("/api/v1/analytics/overview", headers=hdr).status_code == 200
        assert client.get(f"/api/v1/analytics/benchmark/{sample_office_id}", headers=hdr).status_code == 200
        assert client.get("/api/v1/analytics/anomalies", headers=hdr).status_code == 200
        assert client.get("/api/v1/analytics/period-comparison", headers=hdr).status_code == 200
        assert client.get(f"/api/v1/analytics/anomalies/{sample_anom_id}/act", headers=hdr).status_code == 200

    # 3. JWT scoping enforcement
    h_staff = _login(client, "operator_190013")     # region_id=RU-SPE, office_id=190013
    h_mgr = _login(client, "head_190013")           # region_id=RU-SPE (cluster)
    h_reg = _login(client, "reg_director_nw")       # region_id=RU-SPE
    h_maint = _login(client, "eng_service")         # unrestricted
    h_admin = _login(client, "sys_admin")           # unrestricted

    all_offices = client.get("/api/v1/offices", headers=h_admin).json()
    regions = client.get("/api/v1/regions", headers=h_admin).json()
    mur_reg = next(r for r in regions if r["code"] == "RU-MUR")
    spe_reg = next(r for r in regions if r["code"] == "RU-SPE")
    off_190025 = client.get(
        f"/api/v1/offices/{next(o['id'] for o in all_offices if o['postal_code'] == '190025')}"
    ).json()
    off_mur = client.get(
        f"/api/v1/offices/{next(o['id'] for o in all_offices if o['region_id'] == mur_reg['id'])}"
    ).json()

    # office_staff cannot post reading for another office in the same region
    m_190025 = next(m for m in off_190025["meters"] if m["resource_code"] == "electricity")
    assert (
        client.post(
            "/api/v1/readings",
            headers=h_staff,
            json={
                "meter_id": m_190025["id"],
                "period": "2026-12",
                "reading_value": (m_190025["last_reading_value"] or 1000.0) + 100.0,
            },
        ).status_code
        == 403
    )

    # office_manager cannot mutate, import, export, or check verifications for another region (RU-MUR)
    assert (
        client.patch(
            f"/api/v1/offices/{off_mur['id']}",
            headers=h_mgr,
            json={"staff_count": 10},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/offices/{off_mur['id']}/equipment",
            headers=h_mgr,
            json={"category": "lighting", "name": "LED", "quantity": 1, "power_kw": 0.04},
        ).status_code
        == 403
    )
    m_mur = next(m for m in off_mur["meters"] if m["resource_code"] == "electricity")
    assert (
        client.post(
            "/api/v1/readings",
            headers=h_mgr,
            json={
                "meter_id": m_mur["id"],
                "period": "2026-12",
                "reading_value": (m_mur["last_reading_value"] or 1000.0) + 100.0,
            },
        ).status_code
        == 403
    )
    csv_mur = f"meter_id;period;reading_value\n{m_mur['id']};2026-12;{(m_mur['last_reading_value'] or 1000.0) + 50.0}\n".encode()
    assert (
        client.post(
            "/api/v1/readings/import",
            headers=h_mgr,
            files={"file": ("mur.csv", csv_mur, "text/csv")},
        ).status_code
        == 403
    )
    assert (
        client.get(
            "/api/v1/export/readings",
            params={"format": "csv", "region_id": mur_reg["id"]},
            headers=h_mgr,
        ).status_code
        == 403
    )
    r_exp_mgr = client.get("/api/v1/export/readings", params={"format": "csv"}, headers=h_mgr)
    assert r_exp_mgr.status_code == 200
    assert off_mur["postal_code"] not in r_exp_mgr.text

    # check-verifications scoping
    assert (
        client.post(
            "/api/v1/maintenance/check-verifications",
            params={"office_id": off_mur["id"], "reference_date": "2026-11-25"},
            headers=h_mgr,
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/maintenance/check-verifications",
            params={"region_id": mur_reg["id"], "reference_date": "2026-11-25"},
            headers=h_mgr,
        ).status_code
        == 403
    )
    r_cv_mgr = client.post(
        "/api/v1/maintenance/check-verifications",
        params={"reference_date": "2026-11-25", "days_ahead": 365},
        headers=h_mgr,
    )
    assert r_cv_mgr.status_code == 200
    r_cv_admin = client.post(
        "/api/v1/maintenance/check-verifications",
        params={"reference_date": "2026-11-25", "days_ahead": 365},
        headers=h_admin,
    )
    assert r_cv_admin.status_code == 200
    assert 0 < r_cv_mgr.json()["checked_meters_count"] < r_cv_admin.json()["checked_meters_count"]

    # regional_manager cannot create office in another region or move an office across regions
    assert (
        client.post(
            "/api/v1/offices",
            headers=h_reg,
            json={
                "postal_code": "189999",
                "name": "Чужой регион",
                "region_id": mur_reg["id"],
                "office_type": "rural",
                "address": "Мурманск",
                "area_sqm": 80.0,
            },
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/offices/{off_190025['id']}",
            headers=h_reg,
            json={"region_id": mur_reg["id"]},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/offices/{off_190025['id']}",
            headers=h_reg,
            json={"region_id": spe_reg["id"]},
        ).status_code
        == 200
    )

    # maintenance_service has unrestricted network access on verifications
    assert (
        client.post(
            "/api/v1/maintenance/check-verifications",
            params={"office_id": off_mur["id"], "reference_date": "2026-11-25"},
            headers=h_maint,
        ).status_code
        == 200
    )


def test_r4_period_based_tariff_selection_and_earliest_fallback(isolated_env):
    client, TestSession = isolated_env

    offices = client.get("/api/v1/offices").json()
    office = client.get(f"/api/v1/offices/{offices[0]['id']}").json()
    elec_meter = next(m for m in office["meters"] if m["resource_code"] == "electricity")
    reg_id = office["region_id"]

    with TestSession() as db:
        elec_rt = db.scalar(select(ResourceType).where(ResourceType.code == "electricity"))
        assert elec_rt is not None
        # Clear existing electricity tariffs for this region and insert 2026-01-01 (8.0) and 2026-08-01 (12.0)
        for t in db.scalars(
            select(Tariff).where(
                Tariff.region_id == reg_id,
                Tariff.resource_type_id == elec_rt.id,
            )
        ).all():
            db.delete(t)
        db.flush()
        db.add(
            Tariff(
                region_id=reg_id,
                resource_type_id=elec_rt.id,
                price_per_unit_rub=8.0,
                night_price_rub=None,
                valid_from="2026-01-01",
            )
        )
        db.add(
            Tariff(
                region_id=reg_id,
                resource_type_id=elec_rt.id,
                price_per_unit_rub=12.0,
                night_price_rub=None,
                valid_from="2026-08-01",
            )
        )
        db.commit()

        tariffs = list(db.scalars(select(Tariff)).all())
        assert select_tariff_for_period(tariffs, reg_id, elec_rt.id, "2026-07").price_per_unit_rub == 8.0
        assert select_tariff_for_period(tariffs, reg_id, elec_rt.id, "2026-08").price_per_unit_rub == 12.0
        assert select_tariff_for_period(tariffs, reg_id, elec_rt.id, "2025-11").price_per_unit_rub == 8.0
        assert _lookup_price(tariffs, reg_id, elec_rt.id, "electricity", period="2026-07") == 8.0
        assert _lookup_price(tariffs, reg_id, elec_rt.id, "electricity", period="2026-08") == 12.0

    # Verify API POST /readings uses period-aware tariff
    r_before = client.post(
        "/api/v1/readings",
        headers={"X-Demo-Role": "admin"},
        json={
            "meter_id": elec_meter["id"],
            "period": "2025-11",
            "reading_value": 100.0,
            "is_meter_replacement": True,
        },
    )
    assert r_before.status_code == 201
    assert r_before.json()["cost_rub"] == pytest.approx(800.0, abs=0.05)

    r_jul = client.post(
        "/api/v1/readings",
        headers={"X-Demo-Role": "admin"},
        json={
            "meter_id": elec_meter["id"],
            "period": "2026-07",
            "reading_value": 200.0,
            "is_meter_replacement": True,
        },
    )
    assert r_jul.status_code == 201
    assert r_jul.json()["cost_rub"] == pytest.approx(1600.0, abs=0.05)

    r_aug = client.post(
        "/api/v1/readings",
        headers={"X-Demo-Role": "admin"},
        json={
            "meter_id": elec_meter["id"],
            "period": "2026-08",
            "reading_value": 300.0,
        },
    )
    assert r_aug.status_code == 201
    assert r_aug.json()["cost_rub"] == pytest.approx(1200.0, abs=0.05)


def test_r4_ml_passthrough_detects_it_no_sleep_and_idempotent_schema_migration(tmp_path: Path):
    # 1. Verify ml/passport_benchmark receives full equipment -> detects it_no_sleep on 354003
    db_file = tmp_path / "ml_pass.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)
    Session = sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    with Session() as db:
        init_and_seed_db(db)
        anoms = db.scalars(select(Anomaly).where(Anomaly.anomaly_code == "it_no_sleep")).all()
        assert len(anoms) >= 1
    eng.dispose()

    # 2. Verify idempotent ALTER TABLE migration on legacy schema missing R2/R3 columns
    legacy_db = tmp_path / "legacy_upgrade.db"
    eng_leg = create_engine(f"sqlite:///{legacy_db}", connect_args={"check_same_thread": False}, future=True)
    with eng_leg.begin() as conn:
        conn.execute(text(
            "CREATE TABLE regions (id INTEGER PRIMARY KEY, code VARCHAR(16) UNIQUE NOT NULL, "
            "name VARCHAR(128) NOT NULL, climate_zone VARCHAR(64) NOT NULL, "
            "base_indoor_temp_c FLOAT NOT NULL, heating_season_days INTEGER NOT NULL)"
        ))
        conn.execute(text(
            "INSERT INTO regions VALUES (1, 'RU-SPE', 'СПб', 'temperate', 20.0, 210)"
        ))
        conn.execute(text(
            "CREATE TABLE post_offices (id INTEGER PRIMARY KEY, postal_code VARCHAR(12) UNIQUE NOT NULL, "
            "name VARCHAR(200) NOT NULL, region_id INTEGER NOT NULL, office_type VARCHAR(64) NOT NULL, "
            "address VARCHAR(300) NOT NULL, lat FLOAT, lon FLOAT, area_sqm FLOAT NOT NULL, "
            "ceiling_height_m FLOAT NOT NULL, floors_total INTEGER NOT NULL, floor_num INTEGER NOT NULL, "
            "wall_material VARCHAR(64) NOT NULL, window_type VARCHAR(64) NOT NULL, "
            "has_cold_extension BOOLEAN NOT NULL, heating_source VARCHAR(64) NOT NULL, "
            "has_weather_automation BOOLEAN NOT NULL, work_hours_per_week FLOAT NOT NULL, "
            "staff_count INTEGER NOT NULL, monthly_visitors INTEGER NOT NULL, "
            "responsible_name VARCHAR(128), responsible_phone VARCHAR(32), photo_url VARCHAR(300), "
            "floor_plan_json JSON, custom_fields JSON NOT NULL)"
        ))
        conn.execute(text(
            "INSERT INTO post_offices VALUES (1, '190000', 'ОПС 190000', 1, 'mkd_builtin', 'Адрес', "
            "59.9, 30.3, 120.0, 3.0, 5, 1, 'brick', 'pvc_single', 0, 'central_tso', 0, 60.0, 5, 3000, "
            "'Иванов', '+7900', NULL, NULL, '{}')"
        ))
        conn.execute(text(
            "CREATE TABLE meter_readings (id INTEGER PRIMARY KEY, meter_id INTEGER NOT NULL, "
            "office_id INTEGER NOT NULL, resource_type_id INTEGER NOT NULL, period VARCHAR(7) NOT NULL, "
            "reading_value FLOAT NOT NULL, consumption FLOAT NOT NULL, night_share_pct FLOAT NOT NULL, "
            "outdoor_temp_c FLOAT, indoor_temp_c FLOAT, cost_rub FLOAT NOT NULL, source VARCHAR(32) NOT NULL, "
            "anomaly_detected BOOLEAN NOT NULL, created_by VARCHAR(64) NOT NULL, created_at DATETIME NOT NULL)"
        ))

    SessLeg = sessionmaker(bind=eng_leg, autoflush=False, autocommit=False, expire_on_commit=False)
    with SessLeg() as db:
        init_and_seed_db(db)
        reg = db.scalar(select(Region).where(Region.code == "RU-SPE"))
        off = db.scalar(select(PostOffice).where(PostOffice.postal_code == "190000"))
        assert reg is not None and reg.macroregion == "Макрорегион Северо-Запад" and reg.ufps_name
        assert off is not None and off.ownership_type == "rented_mkd" and off.tso_name and off.tso_temp_schedule

    insp = inspect(eng_leg)
    assert {"macroregion", "ufps_name"}.issubset({c["name"] for c in insp.get_columns("regions")})
    assert {"ownership_type", "tso_name", "tso_contract_number", "tso_temp_schedule"}.issubset(
        {c["name"] for c in insp.get_columns("post_offices")}
    )
    assert {"supply_temp_c", "return_temp_c"}.issubset({c["name"] for c in insp.get_columns("meter_readings")})
    eng_leg.dispose()


def test_iter2_fractional_false_positive_stays_suppressed_and_grows_on_increase(isolated_env):
    client, TestSession = isolated_env
    offices = client.get("/api/v1/offices").json()
    clean = next(o for o in offices if o["active_anomalies_count"] == 0)
    detail = client.get(f"/api/v1/offices/{clean['id']}").json()
    elec_meter = next(m for m in detail["meters"] if m["resource_code"] == "electricity")
    heat_meter = next(m for m in detail["meters"] if m["resource_code"] == "heat")
    e_base = elec_meter["last_reading_value"] or 10000.0
    h_base = heat_meter["last_reading_value"] or 100.0

    # A. Fractional electricity (3600.004 -> actual_value=3600.0)
    r_e1 = client.post(
        "/api/v1/readings",
        headers={"X-Demo-Role": "admin"},
        json={
            "meter_id": elec_meter["id"],
            "period": "2027-03",
            "reading_value": round(e_base + 3600.004, 4),
            "night_share_pct": 62.0,
        },
    )
    assert r_e1.status_code == 201
    assert r_e1.json()["consumption"] == pytest.approx(3600.004, abs=1e-4)
    assert r_e1.json()["anomaly_detected"] is True

    e_anoms = [
        a
        for a in client.get("/api/v1/analytics/anomalies", params={"office_id": detail["id"]}).json()
        if a["period"] == "2027-03" and a["resource_code"] == "electricity"
    ]
    assert len(e_anoms) == 1
    assert client.patch(
        f"/api/v1/analytics/anomalies/{e_anoms[0]['id']}",
        headers={"X-Demo-Role": "maintenance_service"},
        json={"status": "false_positive", "comment": "Ложная тревога по дробному расходу"},
    ).status_code == 200

    # Re-submit exact same 3600.004 -> stays suppressed
    r_e2 = client.post(
        "/api/v1/readings",
        headers={"X-Demo-Role": "admin"},
        json={
            "meter_id": elec_meter["id"],
            "period": "2027-03",
            "reading_value": round(e_base + 3600.004, 4),
            "night_share_pct": 63.0,
        },
    )
    assert r_e2.status_code == 201
    assert r_e2.json()["anomaly_detected"] is False
    e_anoms_after = [
        a
        for a in client.get("/api/v1/analytics/anomalies", params={"office_id": detail["id"]}).json()
        if a["period"] == "2027-03" and a["resource_code"] == "electricity"
    ]
    assert len(e_anoms_after) == 1
    assert e_anoms_after[0]["status"] == "false_positive"

    # B. Fractional heat (4.524 Gcal -> actual_value=4.52)
    r_h1 = client.post(
        "/api/v1/readings",
        headers={"X-Demo-Role": "admin"},
        json={
            "meter_id": heat_meter["id"],
            "period": "2027-03",
            "reading_value": round(h_base + 4.524, 4),
            "outdoor_temp_c": -12.0,
            "indoor_temp_c": 25.5,
        },
    )
    assert r_h1.status_code == 201
    assert r_h1.json()["consumption"] == pytest.approx(4.524, abs=1e-4)
    assert r_h1.json()["anomaly_detected"] is True

    h_anoms = [
        a
        for a in client.get("/api/v1/analytics/anomalies", params={"office_id": detail["id"]}).json()
        if a["period"] == "2027-03" and a["resource_code"] == "heat"
    ]
    assert len(h_anoms) == 1
    h_fp_id = h_anoms[0]["id"]
    assert client.patch(
        f"/api/v1/analytics/anomalies/{h_fp_id}",
        headers={"X-Demo-Role": "maintenance_service"},
        json={"status": "false_positive", "comment": "Подтверждённый расход тепла"},
    ).status_code == 200

    with TestSession() as db:
        mr_h = db.scalar(
            select(MeterReading).where(
                MeterReading.meter_id == heat_meter["id"],
                MeterReading.period == "2027-03",
            )
        )
        assert mr_h is not None
        assert mr_h.anomaly_detected is False

    # Re-submit exact same 4.524 Gcal with updated temp metadata -> stays suppressed
    r_h2 = client.post(
        "/api/v1/readings",
        headers={"X-Demo-Role": "admin"},
        json={
            "meter_id": heat_meter["id"],
            "period": "2027-03",
            "reading_value": round(h_base + 4.524, 4),
            "outdoor_temp_c": -11.5,
            "indoor_temp_c": 25.5,
        },
    )
    assert r_h2.status_code == 201
    assert r_h2.json()["anomaly_detected"] is False
    h_anoms_same = [
        a
        for a in client.get("/api/v1/analytics/anomalies", params={"office_id": detail["id"]}).json()
        if a["period"] == "2027-03" and a["resource_code"] == "heat"
    ]
    assert len(h_anoms_same) == 1
    assert h_anoms_same[0]["status"] == "false_positive"

    # Submit genuinely higher heat consumption (5.104 Gcal) -> triggers new open anomaly
    r_h3 = client.post(
        "/api/v1/readings",
        headers={"X-Demo-Role": "admin"},
        json={
            "meter_id": heat_meter["id"],
            "period": "2027-03",
            "reading_value": round(h_base + 5.104, 4),
            "outdoor_temp_c": -11.5,
            "indoor_temp_c": 25.5,
        },
    )
    assert r_h3.status_code == 201
    assert r_h3.json()["anomaly_detected"] is True
    h_anoms_growth = [
        a
        for a in client.get("/api/v1/analytics/anomalies", params={"office_id": detail["id"]}).json()
        if a["period"] == "2027-03" and a["resource_code"] == "heat"
    ]
    assert any(a["status"] == "open" and a["id"] != h_fp_id for a in h_anoms_growth)


def test_iter2_patch_office_validation_422_and_office_manager_region_guard(isolated_env):
    client, TestSession = isolated_env
    offices = client.get("/api/v1/offices").json()
    office = offices[0]
    oid = office["id"]

    invalid_payloads = [
        {"area_sqm": "bad"},
        {"area_sqm": 0},
        {"tso_name": 12345},
        {"floor_plan_json": "bad"},
        {"floors_total": 0},
        {"floor_num": -1},
        {"staff_count": -5},
        {"work_hours_per_week": 200},
        {"region_id": True},
        {"area_sqm": None},
    ]
    for bad in invalid_payloads:
        resp = client.patch(
            f"/api/v1/offices/{oid}",
            headers={"X-Demo-Role": "admin"},
            json=bad,
        )
        assert resp.status_code == 422, f"Expected 422 for {bad}, got {resp.status_code}: {resp.text}"

    # Unknown extra keys are ignored without breaking existing callers
    r_ok = client.patch(
        f"/api/v1/offices/{oid}",
        headers={"X-Demo-Role": "admin"},
        json={"unknown_extra_key": "ignored", "staff_count": 9},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["staff_count"] == 9

    # office_manager with region_id=None and office_id=oid cannot change region_id
    regions = client.get("/api/v1/regions").json()
    other_reg = next(r for r in regions if r["id"] != office["region_id"])
    actor_om_office_only = ActorContext(
        role="office_manager",
        username="om_office_only",
        ip_masked="127.0.0.x",
        region_id=None,
        office_id=oid,
        auth_mode="jwt",
    )
    with TestSession() as db:
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as exc_info:
            offices_router.update_office(
                office_id=oid,
                patch_data=PostOfficeUpdate(region_id=other_reg["id"]),
                db=db,
                actor=actor_om_office_only,
            )
        assert exc_info.value.status_code == 403


def test_iter2_overview_macroregion_level_aggregates_all_macroregion_offices(isolated_env):
    client, _ = isolated_env
    regions = client.get("/api/v1/regions").json()
    mur = next(r for r in regions if r["code"] == "RU-MUR")
    spe = next(r for r in regions if r["code"] == "RU-SPE")
    all_offices = client.get("/api/v1/offices").json()
    mur_count = sum(1 for o in all_offices if o["region_id"] == mur["id"])
    nw_count = sum(1 for o in all_offices if o["region_id"] in (mur["id"], spe["id"]))
    assert mur_count == 7
    assert nw_count == 15

    ov = client.get("/api/v1/analytics/overview", params={"region_id": mur["id"]}).json()
    levels = {lvl["level"]: lvl for lvl in ov["efficiency_levels"]}
    assert levels["rf"]["offices_count"] == len(all_offices)
    assert levels["macroregion"]["name"] == "Макрорегион Северо-Запад"
    assert levels["macroregion"]["offices_count"] == nw_count
    assert levels["ufps"]["offices_count"] == mur_count


def test_iter2_run_anomaly_detection_handles_null_temps_without_ml_fallback(
    isolated_env, caplog: pytest.LogCaptureFixture
):
    _, TestSession = isolated_env
    with TestSession() as db:
        heat_rt = db.scalar(select(ResourceType).where(ResourceType.code == "heat"))
        assert heat_rt is not None
        # Remove seeded anomalies and set outdoor_temp_c/indoor_temp_c=None on a heat reading
        for anom in db.scalars(select(Anomaly)).all():
            db.delete(anom)
        heat_reading = db.scalar(
            select(MeterReading)
            .where(MeterReading.resource_type_id == heat_rt.id)
            .order_by(MeterReading.period.desc(), MeterReading.id.desc())
        )
        assert heat_reading is not None
        heat_reading.outdoor_temp_c = None
        heat_reading.indoor_temp_c = None
        heat_reading.supply_temp_c = None
        heat_reading.return_temp_c = None
        db.commit()

        caplog.clear()
        with caplog.at_level("INFO", logger="app.services.analytics_engine"):
            created = run_anomaly_detection(db)

        assert created > 0
        assert not any(
            "ml.passport_benchmark недоступен" in rec.message for rec in caplog.records
        ), f"Unexpected ML fallback: {[r.message for r in caplog.records]}"


def test_iter2_tso_violation_not_masked_when_heat_overconsumption_ge_25pct(isolated_env):
    client, _ = isolated_env
    regions = client.get("/api/v1/regions").json()
    spe = next(r for r in regions if r["code"] == "RU-SPE")

    pcode = f"19{uuid4().hex[:4]}"
    r_off = client.post(
        "/api/v1/offices",
        headers={"X-Demo-Role": "admin"},
        json={
            "postal_code": pcode,
            "name": f"ОПС ТСО-Маскинг {pcode}",
            "region_id": spe["id"],
            "office_type": "mkd_builtin",
            "ownership_type": "rented_mkd",
            "tso_name": "ГУП ТЭК",
            "tso_contract_number": "ТСО-MASK-01",
            "tso_temp_schedule": "95/70",
            "address": "г. Санкт-Петербург, Невский пр., д. 50",
            "area_sqm": 120.0,
        },
    )
    assert r_off.status_code == 201
    office = r_off.json()
    heat_meter = next(m for m in office["meters"] if m["resource_code"] == "heat")

    # 1. High heat consumption (over_pct >= 25%) + return_temp_c=76.0 (violates 95/70) -> tso_return_temp_violation
    r_ret = client.post(
        "/api/v1/readings",
        headers={"X-Demo-Role": "admin"},
        json={
            "meter_id": heat_meter["id"],
            "period": "2027-04",
            "reading_value": 25.0,
            "outdoor_temp_c": -15.0,
            "indoor_temp_c": 21.0,
            "supply_temp_c": 80.0,
            "return_temp_c": 76.0,
        },
    )
    assert r_ret.status_code == 201
    assert r_ret.json()["anomaly_detected"] is True
    anoms_apr = [
        a
        for a in client.get("/api/v1/analytics/anomalies", params={"office_id": office["id"]}).json()
        if a["period"] == "2027-04"
    ]
    assert any(a["anomaly_code"] == "tso_return_temp_violation" for a in anoms_apr)

    # 2. High heat consumption (over_pct >= 25%) with normal/None TSO temps -> envelope_heat_loss preserved
    r_env = client.post(
        "/api/v1/readings",
        headers={"X-Demo-Role": "admin"},
        json={
            "meter_id": heat_meter["id"],
            "period": "2027-05",
            "reading_value": 50.0,
            "is_meter_replacement": False,
            "outdoor_temp_c": -15.0,
            "indoor_temp_c": 20.0,
        },
    )
    assert r_env.status_code == 201
    assert r_env.json()["anomaly_detected"] is True
    anoms_may = [
        a
        for a in client.get("/api/v1/analytics/anomalies", params={"office_id": office["id"]}).json()
        if a["period"] == "2027-05"
    ]
    assert any(a["anomaly_code"] == "envelope_heat_loss" for a in anoms_may)


def test_iter3_run_anomaly_detection_handles_null_lat_lon_without_ml_fallback(
    isolated_env, caplog: pytest.LogCaptureFixture
):
    client, TestSession = isolated_env
    regions = client.get("/api/v1/regions").json()
    spe = next(r for r in regions if r["code"] == "RU-SPE")

    # 1. Create a new office without lat/lon (and nullable passport fields left as None)
    pcode = f"19{uuid4().hex[:4]}"
    r_create = client.post(
        "/api/v1/offices",
        headers={"X-Demo-Role": "admin"},
        json={
            "postal_code": pcode,
            "name": f"ОПС без координат {pcode}",
            "region_id": spe["id"],
            "office_type": "mkd_builtin",
            "address": "г. Санкт-Петербург, ул. Тестовая, д. 5",
            "area_sqm": 120.0,
        },
    )
    assert r_create.status_code == 201
    created_office = r_create.json()
    assert created_office["lat"] is None
    assert created_office["lon"] is None

    # 2. Explicitly clear lat/lon and other nullable fields via PATCH on an existing seeded office
    offices = client.get("/api/v1/offices").json()
    existing_id = next(o["id"] for o in offices if o["id"] != created_office["id"])
    r_patch = client.patch(
        f"/api/v1/offices/{existing_id}",
        headers={"X-Demo-Role": "admin"},
        json={
            "lat": None,
            "lon": None,
            "ownership_type": None,
            "tso_name": None,
            "tso_contract_number": None,
            "tso_temp_schedule": None,
            "responsible_name": None,
            "floor_plan_json": None,
        },
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["lat"] is None
    assert r_patch.json()["lon"] is None

    # 3. Clear anomalies and run run_anomaly_detection -> ml.passport_benchmark must succeed without fallback
    with TestSession() as db:
        for anom in db.scalars(select(Anomaly)).all():
            db.delete(anom)
        db.commit()

        caplog.clear()
        with caplog.at_level("INFO", logger="app.services.analytics_engine"):
            created = run_anomaly_detection(db)

        assert created > 0
        assert not any(
            "ml.passport_benchmark недоступен" in rec.message for rec in caplog.records
        ), f"Unexpected ML fallback: {[r.message for r in caplog.records]}"

    # 4. Also verify what-if simulation succeeds on the minimal office without lat/lon/tso fields
    r_sim = client.post(
        "/api/v1/analytics/what-if",
        json={
            "office_ids": [created_office["id"], existing_id],
            "measure_codes": ["led_upgrade", "weather_automation"],
        },
    )
    assert r_sim.status_code == 200
    assert r_sim.json()["selected_offices_count"] == 2


def test_r4_electric_heating_benchmark_score_and_reactive_consistency(isolated_env):
    client, _ = isolated_env

    # Reset demo stand to full 60 offices so Murmansk electric_heating offices (184010, 183107) are loaded
    r_reset = client.post(
        "/api/v1/system/demo-reset",
        headers={"X-Demo-Role": "admin"},
        json={"preset": "extended"},
    )
    assert r_reset.status_code == 200

    offices = client.get("/api/v1/offices").json()
    off_184010 = next(o for o in offices if o["postal_code"] == "184010")
    off_183107 = next(o for o in offices if o["postal_code"] == "183107")

    # 1. Fair efficiency score: normal winter electric heating is NOT crushed to ~5 in elec_score
    assert off_184010["other_resources_efficiency_score"] >= 70.0
    assert off_184010["efficiency_score"] >= 60.0
    assert off_183107["other_resources_efficiency_score"] >= 80.0
    assert off_183107["efficiency_score"] >= 70.0

    # 2. Benchmark metrics_comparison for electric_heating matches weather-adjusted electric peers (not gas offices)
    bench = client.get(f"/api/v1/analytics/benchmark/{off_184010['id']}").json()
    elec_metric = next(m for m in bench["metrics_comparison"] if m["resource_code"] == "electricity")
    assert elec_metric["cohort_median_per_sqm"] > 25.0
    assert abs(elec_metric["diff_pct"]) < 15.0
    assert bench["peers"][0]["postal_code"] == "183107"

    # 3. Gas-heated peer metrics do NOT get distorted by electric_heating offices
    off_gas = next(o for o in offices if o["postal_code"] == "191108")
    bench_gas = client.get(f"/api/v1/analytics/benchmark/{off_gas['id']}").json()
    elec_gas = next(m for m in bench_gas["metrics_comparison"] if m["resource_code"] == "electricity")
    assert elec_gas["cohort_median_per_sqm"] < 18.0

    # 4. Submitting a normal winter reading (-12C) for electric_heating does NOT trigger false overconsumption_spike
    det = client.get(f"/api/v1/offices/{off_183107['id']}").json()
    elec_meter = next(m for m in det["meters"] if m["resource_code"] == "electricity")
    base_val = float(elec_meter["last_reading_value"] or 30000.0)
    r_post = client.post(
        "/api/v1/readings",
        headers={"X-Demo-Role": "office_manager"},
        json={
            "meter_id": elec_meter["id"],
            "period": "2026-12",
            "reading_value": round(base_val + 2550.0, 2),
            "night_share_pct": 22.0,
            "outdoor_temp_c": -12.0,
            "indoor_temp_c": 20.5,
        },
    )
    assert r_post.status_code == 201
    assert r_post.json()["anomaly_detected"] is False
    anoms = client.get(
        "/api/v1/analytics/anomalies",
        params={"office_id": off_183107["id"]},
    ).json()
    assert not any(
        a["period"] == "2026-12" and a["anomaly_code"] == "overconsumption_spike"
        for a in anoms
    )

    # 5. ML pipeline (statistical + Isolation Forest) respects electric_heating climate on 184010
    #    and microclimate anomaly does NOT carry misleading consumption-ML confirmation
    ml_diag = client.get(
        "/api/v1/analytics/ml-diagnostics",
        params={"office_id": off_184010["id"]},
    ).json()
    stat_nov = next(
        p
        for p in ml_diag["statistical_predictions"]
        if p["resource_code"] == "electricity" and p["period"] == "2026-11"
    )
    if_nov = next(
        p
        for p in ml_diag["isolation_forest_predictions"]
        if p["resource_code"] == "electricity" and p["period"] == "2026-11"
    )
    assert stat_nov["status"] == "normal"
    assert stat_nov["predicted_anomaly"] is False
    assert if_nov["status"] == "normal"
    assert if_nov["predicted_anomaly"] is False

    anoms_184010 = client.get(
        "/api/v1/analytics/anomalies",
        params={"office_id": off_184010["id"]},
    ).json()
    hr_anom = next(a for a in anoms_184010 if a["anomaly_code"] == "staff_microclimate_risk")
    assert "Подтверждено " not in hr_anom["explanation_ru"]
