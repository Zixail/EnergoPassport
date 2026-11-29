from __future__ import annotations

import io
import os
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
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
from app.models import Meter  # noqa: E402
from app.rate_limit import rate_limiter  # noqa: E402


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("LLM_PROVIDER", "local_fallback")
    get_settings.cache_clear()
    rate_limiter.reset()

    db_file = tmp_path / "export_verif.db"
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


def test_multisheet_1c_xlsx_export_and_filters(isolated_env):
    client, _ = isolated_env

    r_xlsx = client.get(
        "/api/v1/export/readings",
        params={"format": "xlsx", "period_from": "2026-10", "period_to": "2026-11"},
        headers={"X-Demo-Role": "regional_manager"},
    )
    assert r_xlsx.status_code == 200
    assert "spreadsheetml.sheet" in r_xlsx.headers["content-type"]

    wb = load_workbook(io.BytesIO(r_xlsx.content), data_only=True)
    assert wb.sheetnames == [
        "Readings_1C_Export",
        "Regional_Summary",
        "Anomalies_And_Savings",
    ]

    # Sheet 1: Detailed meter readings
    ws_readings = wb["Readings_1C_Export"]
    r_rows = list(ws_readings.iter_rows(values_only=True))
    assert len(r_rows) >= 2
    r_headers = list(r_rows[0])
    assert "serial_number" in r_headers
    assert "next_verification_date" in r_headers
    period_idx = r_headers.index("period")
    assert all("2026-10" <= str(row[period_idx]) <= "2026-11" for row in r_rows[1:])

    # Sheet 2: Regional summary
    ws_reg = wb["Regional_Summary"]
    reg_rows = list(ws_reg.iter_rows(values_only=True))
    assert len(reg_rows) >= 5  # header + >=4 regions
    assert "region_code" in reg_rows[0]
    assert "potential_saving_year_rub" in reg_rows[0]

    # Sheet 3: Anomalies & savings
    ws_anom = wb["Anomalies_And_Savings"]
    anom_rows = list(ws_anom.iter_rows(values_only=True))
    assert len(anom_rows) >= 2
    assert "anomaly_code" in anom_rows[0]
    assert "recommended_action_ru" in anom_rows[0]


def test_import_template_download_xlsx_and_csv_roundtrip(isolated_env):
    client, _ = isolated_env

    # RBAC: office_staff cannot download import template
    assert client.get(
        "/api/v1/readings/import/template?format=xlsx",
        headers={"X-Demo-Role": "office_staff"},
    ).status_code == 403

    # XLSX template has 2 sheets and can be directly re-imported
    r_tpl_xlsx = client.get(
        "/api/v1/readings/import/template?format=xlsx",
        headers={"X-Demo-Role": "office_manager"},
    )
    assert r_tpl_xlsx.status_code == 200
    assert "spreadsheetml.sheet" in r_tpl_xlsx.headers["content-type"]
    wb = load_workbook(io.BytesIO(r_tpl_xlsx.content), data_only=True)
    assert wb.sheetnames == ["Import_Template", "Instructions"]
    tpl_rows = list(wb["Import_Template"].iter_rows(values_only=True))
    assert len(tpl_rows) >= 2
    assert "meter_id" in tpl_rows[0] and "reading_value" in tpl_rows[0]

    # Round-trip import of the downloaded XLSX template succeeds cleanly
    r_imp = client.post(
        "/api/v1/readings/import",
        headers={"X-Demo-Role": "office_manager"},
        files={
            "file": (
                "template.xlsx",
                r_tpl_xlsx.content,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert r_imp.status_code == 200
    assert r_imp.json()["imported_rows"] >= 1
    assert r_imp.json()["skipped_rows"] == 0

    # CSV template
    r_tpl_csv = client.get(
        "/api/v1/readings/import/template?format=csv",
        headers={"X-Demo-Role": "admin"},
    )
    assert r_tpl_csv.status_code == 200
    assert r_tpl_csv.content.startswith(b"\xef\xbb\xbf")
    assert "meter_id;serial_number;postal_code" in r_tpl_csv.content.decode("utf-8-sig")


def test_meter_verification_autocontrol_generates_deduped_and_upgraded_reminders(isolated_env):
    client, TestSession = isolated_env

    # Set deterministic verification dates on two meters of the first office
    with TestSession() as db:
        meters = list(db.scalars(select(Meter).order_by(Meter.id.asc()).limit(2)).all())
        assert len(meters) == 2
        m_upcoming_id, m_overdue_id = meters[0].id, meters[1].id
        office_id = meters[0].office_id
        meters[0].next_verification_date = "2026-12-10"  # upcoming within 30d of 2026-11-25
        meters[1].next_verification_date = "2026-11-01"  # overdue relative to 2026-11-25
        db.commit()

    # RBAC: office_staff -> 403
    assert client.post(
        "/api/v1/maintenance/check-verifications",
        params={"reference_date": "2026-11-25", "days_ahead": 30, "office_id": office_id},
        headers={"X-Demo-Role": "office_staff"},
    ).status_code == 403

    # 1. First run creates 2 reminders (1 planned, 1 overdue)
    r1 = client.post(
        "/api/v1/maintenance/check-verifications",
        params={"reference_date": "2026-11-25", "days_ahead": 30, "office_id": office_id},
        headers={"X-Demo-Role": "maintenance_service"},
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["expiring_meters_count"] >= 1
    assert d1["overdue_meters_count"] >= 1
    assert d1["created_tasks_count"] >= 2
    by_mid = {t["custom_fields"].get("meter_id"): t for t in d1["tasks"]}
    assert by_mid[m_upcoming_id]["status"] == "planned"
    assert by_mid[m_overdue_id]["status"] == "overdue"

    # 2. Second run on the same date is idempotent (0 duplicates created)
    r2 = client.post(
        "/api/v1/maintenance/check-verifications",
        params={"reference_date": "2026-11-25", "days_ahead": 30, "office_id": office_id},
        headers={"X-Demo-Role": "maintenance_service"},
    )
    assert r2.status_code == 200
    assert r2.json()["created_tasks_count"] == 0
    assert r2.json()["updated_tasks_count"] == 0

    # 3. Run after 2026-12-10 upgrades the upcoming reminder from planned -> overdue
    r3 = client.post(
        "/api/v1/maintenance/check-verifications",
        params={"reference_date": "2026-12-20", "days_ahead": 30, "office_id": office_id},
        headers={"X-Demo-Role": "admin"},
    )
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["created_tasks_count"] == 0
    assert d3["updated_tasks_count"] >= 1
    by_mid_3 = {t["custom_fields"].get("meter_id"): t for t in d3["tasks"]}
    assert by_mid_3[m_upcoming_id]["status"] == "overdue"

    # Audit log captures creation and overdue transition
    logs = client.get("/api/v1/audit-logs", headers={"X-Demo-Role": "admin"}).json()
    actions = {l["action"] for l in logs}
    assert "verification_reminder_created" in actions
    assert "verification_reminder_overdue" in actions


def test_custom_fields_validation_all_types_and_entities_and_5_role_rbac(isolated_env):
    client, _ = isolated_env
    sfx = uuid4().hex[:5]

    # Define custom fields across post_office, equipment, and maintenance_task
    defs = [
        ("post_office", f"cf_txt_{sfx}", "text"),
        ("post_office", f"cf_num_{sfx}", "number"),
        ("post_office", f"cf_dt_{sfx}", "date"),
        ("post_office", f"cf_bool_{sfx}", "boolean"),
        ("equipment", f"eq_num_{sfx}", "number"),
        ("maintenance_task", f"mt_dt_{sfx}", "date"),
    ]
    for etype, fkey, ftype in defs:
        r = client.post(
            "/api/v1/custom-fields",
            headers={"X-Demo-Role": "admin"},
            json={
                "entity_type": etype,
                "field_key": fkey,
                "field_label": f"Поле {fkey}",
                "field_type": ftype,
            },
        )
        assert r.status_code == 201

    office = client.get("/api/v1/offices").json()[0]
    oid = office["id"]

    # Boundary type rejections on post_office (including bool-as-number and invalid calendar date 2026-02-30)
    bad_payloads = [
        {f"cf_txt_{sfx}": 123},
        {f"cf_num_{sfx}": "not_a_number"},
        {f"cf_num_{sfx}": True},
        {f"cf_dt_{sfx}": "2026-02-30"},
        {f"cf_dt_{sfx}": "31-12-2026"},
        {f"cf_bool_{sfx}": "yes"},
    ]
    for cf_bad in bad_payloads:
        r_bad = client.patch(
            f"/api/v1/offices/{oid}",
            headers={"X-Demo-Role": "admin"},
            json={"custom_fields": cf_bad},
        )
        assert r_bad.status_code == 422, f"Expected 422 for {cf_bad}, got {r_bad.status_code}"

    # Valid values including explicit null
    r_ok = client.patch(
        f"/api/v1/offices/{oid}",
        headers={"X-Demo-Role": "admin"},
        json={
            "custom_fields": {
                f"cf_txt_{sfx}": "строка",
                f"cf_num_{sfx}": 42.5,
                f"cf_dt_{sfx}": "2026-11-25",
                f"cf_bool_{sfx}": True,
            }
        },
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["custom_fields"][f"cf_num_{sfx}"] == 42.5

    # Equipment & maintenance_task custom_fields validation
    assert client.post(
        f"/api/v1/offices/{oid}/equipment",
        headers={"X-Demo-Role": "admin"},
        json={
            "category": "lighting",
            "name": "LED",
            "quantity": 1,
            "power_kw": 0.05,
            "custom_fields": {f"eq_num_{sfx}": False},
        },
    ).status_code == 422

    assert client.post(
        "/api/v1/maintenance",
        headers={"X-Demo-Role": "admin"},
        json={
            "office_id": oid,
            "task_type": "maintenance",
            "title": "Проверка",
            "scheduled_date": "2026-12-01",
            "custom_fields": {f"mt_dt_{sfx}": "2026-02-31"},
        },
    ).status_code == 422

    # 5-role RBAC matrix verification for new endpoints
    for role in ("office_staff", "office_manager", "maintenance_service", "regional_manager", "admin"):
        r_cmp = client.get("/api/v1/analytics/period-comparison", headers={"X-Demo-Role": role})
        assert r_cmp.status_code == 200
        r_ver = client.post(
            "/api/v1/maintenance/check-verifications",
            params={"reference_date": "2026-11-25", "office_id": oid},
            headers={"X-Demo-Role": role},
        )
        expected_ver = 403 if role == "office_staff" else 200
        assert r_ver.status_code == expected_ver


def test_1c_enterprise_import_export_roundtrip_and_formats(isolated_env):
    import xml.etree.ElementTree as ET

    client, _ = isolated_env
    offices = client.get("/api/v1/offices").json()
    target_off = client.get(f"/api/v1/offices/{offices[0]['id']}").json()
    pcode = target_off["postal_code"]
    elec_meter = next(m for m in target_off["meters"] if m["resource_code"] == "electricity")
    heat_meter = next(m for m in target_off["meters"] if m["resource_code"] == "heat")
    e_base = float(elec_meter["last_reading_value"] or 10000.0)
    h_base = float(heat_meter["last_reading_value"] or 100.0)

    # 1. Real 1C Windows-1251 CSV with title banner above header, Cyrillic 1C columns,
    #    non-breaking spaces in numbers ("21 500,45"), DD.MM.YYYY dates, night_share=0,
    #    and reverse chronological order (2027-01 BEFORE 2026-12 -> must NOT trigger false AF-1!)
    val_dec_str = f"{e_base + 120.5:,.2f}".replace(",", "\u00a0").replace(".", ",")
    val_jan_str = f"{e_base + 250.75:,.2f}".replace(",", "\u00a0").replace(".", ",")
    val_heat_str = f"{h_base + 3.4:,.2f}".replace(",", " ").replace(".", ",")
    cp1251_csv = (
        "Ведомость показаний ПУ из 1С:Управление недвижимостью;;;\r\n"
        "Организация: АО «Почта России»;;;\r\n"
        "Индекс ОПС;Заводской номер ПУ;Вид ресурса;Дата документа;Текущее показание;Доля ночного потребления;Т подачи;Т обратки\r\n"
        f"ОПС {pcode};{elec_meter['serial_number']};Электроэнергия;31.01.2027;{val_jan_str};0;;\r\n"
        f"ОПС {pcode};{elec_meter['serial_number']};Электроэнергия;31.12.2026;{val_dec_str};15,5;;\r\n"
        f"{pcode};;Тепловая энергия;Декабрь 2026 г.;{val_heat_str};0;72,5;51,0\r\n"
    ).encode("cp1251")

    r_imp_1c = client.post(
        "/api/v1/readings/import",
        headers={"X-Demo-Role": "office_manager"},
        files={"file": ("1c_export_ansi.csv", cp1251_csv, "text/csv")},
    )
    assert r_imp_1c.status_code == 200, r_imp_1c.text
    assert r_imp_1c.json() == {"imported_rows": 3, "skipped_rows": 0, "errors": []}

    # Verify exact monthly deltas & night_share=0 preserved & zero false AF-1 alerts
    jan_rows = client.get(
        "/api/v1/readings",
        params={"office_id": target_off["id"], "period_from": "2027-01", "period_to": "2027-01"},
    ).json()
    jan_elec = next(r for r in jan_rows if r["resource_code"] == "electricity")
    assert abs(jan_elec["consumption"] - 130.25) < 0.05
    assert jan_elec["night_share_pct"] == 0.0

    sec_anoms = client.get(
        "/api/v1/analytics/anomalies",
        params={"office_id": target_off["id"], "target_department": "security"},
    ).json()
    assert not any(
        a["anomaly_code"] == "antifraud_reading_tampering" and a["period"] in ("2026-12", "2027-01")
        for a in sec_anoms
    )

    # 2. Export 1C EnterpriseData 1.16 XML and verify schema, OKEI codes & deterministic GUIDs
    r_xml = client.get(
        "/api/v1/export/readings",
        params={"format": "xml", "period_from": "2026-12", "period_to": "2027-01"},
        headers={"X-Demo-Role": "regional_manager"},
    )
    assert r_xml.status_code == 200
    assert "application/xml" in r_xml.headers["content-type"]
    root = ET.fromstring(r_xml.content)
    assert root.tag.endswith("Message")
    xml_str = r_xml.content.decode("utf-8")
    assert "EnterpriseData/1.16" in xml_str
    assert "Документ.ПоступлениеТоваровУслуг" in xml_str
    assert "<КодОКЕИ>245</КодОКЕИ>" in xml_str
    assert "<КодОКЕИ>233</КодОКЕИ>" in xml_str
    assert "2026-12-31T23:59:59" in xml_str

    # 3. Round-trip re-import of exported 1C EnterpriseData XML & CSV succeeds cleanly
    r_xml_rt = client.post(
        "/api/v1/readings/import",
        headers={"X-Demo-Role": "admin"},
        files={"file": ("1c_ed.xml", r_xml.content, "application/xml")},
    )
    assert r_xml_rt.status_code == 200
    assert r_xml_rt.json()["imported_rows"] >= 3
    assert r_xml_rt.json()["skipped_rows"] == 0

    r_csv_exp = client.get(
        "/api/v1/export/readings",
        params={"format": "csv", "period_from": "2027-01", "period_to": "2027-01"},
        headers={"X-Demo-Role": "admin"},
    )
    assert r_csv_exp.status_code == 200
    csv_hdr = r_csv_exp.content.decode("utf-8-sig").splitlines()[0]
    assert "okei_code" in csv_hdr and "period_end_date" in csv_hdr and "contract_number" in csv_hdr

    r_csv_rt = client.post(
        "/api/v1/readings/import",
        headers={"X-Demo-Role": "admin"},
        files={"file": ("roundtrip.csv", r_csv_exp.content, "text/csv")},
    )
    assert r_csv_rt.status_code == 200
    assert r_csv_rt.json()["imported_rows"] >= 1
    assert r_csv_rt.json()["skipped_rows"] == 0

    # 4. XXE / DTD entity attack in XML is strictly rejected with 400
    xxe_payload = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        b"<Message>&xxe;</Message>"
    )
    r_xxe = client.post(
        "/api/v1/readings/import",
        headers={"X-Demo-Role": "admin"},
        files={"file": ("evil.xml", xxe_payload, "application/xml")},
    )
    assert r_xxe.status_code == 400
