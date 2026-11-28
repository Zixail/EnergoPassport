from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Anomaly, MaintenanceTask, MeterReading, PostOffice, ResourceType
from app.rbac import ActorContext, get_current_actor, require_roles, write_audit_log
from app.routers.maintenance import _task_to_out
from app.schemas import (
    ActFormat,
    AnomalyLifecycleResponse,
    AnomalyRecommendation,
    AnomalyStatusCode,
    AnomalyStatusUpdate,
    CompareMode,
    DepartmentAlerts,
    DepartmentCode,
    NetworkOverview,
    PeriodComparisonResponse,
    PeriodResourceComparison,
    ResourceCostItem,
    TwinBenchmarkResponse,
    WhatIfRequest,
    WhatIfResponse,
)
from app.services.analytics_engine import (
    build_anomaly_act_html,
    build_anomaly_act_xlsx,
    build_twin_benchmark,
    compute_hdd_month,
    compute_network_hierarchy_summary,
    get_ml_pipeline_diagnostics,
    load_offices_with_relations,
    run_what_if_simulation,
)

router = APIRouter(prefix="/analytics", tags=["Analytics & Economy"])

ALLOWED_ANOMALY_TRANSITIONS: dict[str, set[str]] = {
    "open": {"in_progress", "resolved", "false_positive"},
    "in_progress": {"resolved", "false_positive"},
    "resolved": set(),
    "false_positive": set(),
}


def _anomaly_to_out(a: Anomaly) -> AnomalyRecommendation:
    sev = a.severity if a.severity in ("low", "medium", "high", "critical") else "medium"
    dept = (
        a.target_department
        if a.target_department in ("maintenance", "security", "it", "hr")
        else "maintenance"
    )
    anom_status: AnomalyStatusCode = (
        a.status
        if a.status in ("open", "in_progress", "resolved", "false_positive")
        else "open"
    )  # type: ignore[assignment]
    return AnomalyRecommendation(
        id=a.id,
        office_id=a.office_id,
        postal_code=a.office.postal_code if a.office else "",
        office_name=a.office.name if a.office else "",
        resource_code=a.resource_type.code if a.resource_type else "electricity",
        period=a.period,
        severity=sev,  # type: ignore[arg-type]
        target_department=dept,  # type: ignore[arg-type]
        anomaly_code=a.anomaly_code,
        actual_value=a.actual_value,
        expected_twin_value=a.expected_twin_value,
        overconsumption_pct=a.overconsumption_pct,
        potential_saving_rub_month=a.potential_saving_rub_month,
        potential_saving_rub_year=a.potential_saving_rub_year,
        explanation_ru=a.explanation_ru,
        recommended_action_ru=a.recommended_action_ru,
        est_capex_rub=a.est_capex_rub,
        payback_months=a.payback_months,
        status=anom_status,
    )


@router.get("/overview", response_model=NetworkOverview)
def get_network_overview(
    region_id: int | None = Query(default=None),
    period: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(get_current_actor),
) -> NetworkOverview:
    all_offices = load_offices_with_relations(db)
    offices = (
        [o for o in all_offices if o.region_id == region_id]
        if region_id is not None
        else all_offices
    )

    res_types = db.scalars(select(ResourceType).order_by(ResourceType.id)).all()
    res_by_id = {rt.id: rt for rt in res_types}
    res_code_by_id = {rt.id: rt.code for rt in res_types}
    hierarchy = compute_network_hierarchy_summary(offices, all_offices, res_code_by_id)

    cost_by_res_map: dict[int, float] = {rt.id: 0.0 for rt in res_types}
    total_cost_month = 0.0

    for off in offices:
        target_p = period or (max((r.period for r in off.readings), default=None))
        if not target_p:
            continue
        for r in off.readings:
            if r.period == target_p:
                cost_by_res_map[r.resource_type_id] = cost_by_res_map.get(r.resource_type_id, 0.0) + float(r.cost_rub)
                total_cost_month += float(r.cost_rub)

    office_ids = {o.id for o in offices}
    open_anomalies = [
        a
        for o in offices
        for a in o.anomalies
        if a.status in ("open", "in_progress")
    ]
    potential_year_rub = round(sum(a.potential_saving_rub_year for a in open_anomalies), 2)
    scaled_30k = (
        round(potential_year_rub * (30000.0 / len(offices)) * 0.65, 2)
        if offices
        else 0.0
    )

    dept_counts = {"maintenance": 0, "security": 0, "it": 0, "hr": 0}
    for a in open_anomalies:
        if a.target_department in dept_counts:
            dept_counts[a.target_department] += 1

    overdue_tasks = db.scalars(
        select(MaintenanceTask).where(MaintenanceTask.status == "overdue")
    ).all()
    overdue_cnt = sum(1 for t in overdue_tasks if t.office_id in office_ids)

    cost_items = [
        ResourceCostItem(
            resource_code=res_by_id[rid].code,
            resource_name=res_by_id[rid].name,
            cost_rub=round(cost_val, 2),
        )
        for rid, cost_val in cost_by_res_map.items()
        if rid in res_by_id and (cost_val > 0 or not res_by_id[rid].is_custom)
    ]

    return NetworkOverview(
        offices_count=len(offices),
        total_cost_month_rub=round(total_cost_month, 2),
        potential_saving_year_rub=potential_year_rub,
        scaled_30k_saving_year_rub=scaled_30k,
        active_anomalies_count=len(open_anomalies),
        overdue_tasks_count=overdue_cnt,
        passport_completeness_pct=hierarchy["passport_completeness_pct"],
        low_data_reliability=hierarchy["low_data_reliability"],
        low_completeness_offices_count=hierarchy["low_completeness_offices_count"],
        efficiency_score=hierarchy["efficiency_score"],
        heat_efficiency_score=hierarchy["heat_efficiency_score"],
        other_resources_efficiency_score=hierarchy["other_resources_efficiency_score"],
        efficiency_levels=hierarchy["efficiency_levels"],
        macroregions_summary=hierarchy["macroregions_summary"],
        ufps_summary=hierarchy["ufps_summary"],
        cost_by_resource=cost_items,
        alerts_by_department=DepartmentAlerts(**dept_counts),
    )


@router.get("/benchmark/{office_id}", response_model=TwinBenchmarkResponse)
def get_office_benchmark(
    office_id: int,
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(get_current_actor),
) -> TwinBenchmarkResponse:
    return build_twin_benchmark(db, office_id)


@router.get("/anomalies", response_model=list[AnomalyRecommendation])
def list_anomalies(
    region_id: int | None = Query(default=None),
    office_id: int | None = Query(default=None),
    target_department: DepartmentCode | None = Query(default=None),
    status: str | None = Query(default=None),
    period_from: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    period_to: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(get_current_actor),
) -> list[AnomalyRecommendation]:
    stmt = (
        select(Anomaly)
        .options(selectinload(Anomaly.office), selectinload(Anomaly.resource_type))
        .order_by(Anomaly.potential_saving_rub_year.desc(), Anomaly.id.desc())
    )
    if office_id is not None:
        stmt = stmt.where(Anomaly.office_id == office_id)
    if target_department:
        stmt = stmt.where(Anomaly.target_department == target_department)
    if status:
        stmt = stmt.where(Anomaly.status == status)
    if period_from:
        stmt = stmt.where(Anomaly.period >= period_from)
    if period_to:
        stmt = stmt.where(Anomaly.period <= period_to)

    rows = list(db.scalars(stmt).all())
    if region_id is not None:
        rows = [a for a in rows if a.office and a.office.region_id == region_id]

    return [_anomaly_to_out(a) for a in rows]


def _shift_period(period: str, compare_mode: CompareMode) -> str:
    year_str, month_str = period.split("-")
    year, month = int(year_str), int(month_str)
    if compare_mode == "yoy":
        return f"{year - 1:04d}-{month:02d}"
    # mom: previous calendar month
    if month == 1:
        return f"{year - 1:04d}-12"
    return f"{year:04d}-{month - 1:02d}"


@router.get("/period-comparison", response_model=PeriodComparisonResponse)
def compare_periods(
    compare_mode: CompareMode = Query(default="mom"),
    period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    region_id: int | None = Query(default=None),
    office_id: int | None = Query(default=None),
    resource_code: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(get_current_actor),
) -> PeriodComparisonResponse:
    offices = load_offices_with_relations(db)
    if region_id is not None:
        offices = [o for o in offices if o.region_id == region_id]
    if office_id is not None:
        offices = [o for o in offices if o.id == office_id]

    res_types = list(db.scalars(select(ResourceType).order_by(ResourceType.id)).all())
    if resource_code:
        res_types = [rt for rt in res_types if rt.code == resource_code]
    res_by_id = {rt.id: rt for rt in res_types}

    all_periods = [
        r.period
        for off in offices
        for r in off.readings
        if r.resource_type_id in res_by_id
    ]
    current_period = period or (max(all_periods) if all_periods else date.today().strftime("%Y-%m"))
    baseline_period = _shift_period(current_period, compare_mode)

    curr_cons: dict[int, float] = {rt.id: 0.0 for rt in res_types}
    base_cons: dict[int, float] = {rt.id: 0.0 for rt in res_types}
    curr_cost: dict[int, float] = {rt.id: 0.0 for rt in res_types}
    base_cost: dict[int, float] = {rt.id: 0.0 for rt in res_types}
    curr_heat_norms: list[float] = []
    base_heat_norms: list[float] = []

    for off in offices:
        area = max(1.0, float(off.area_sqm))
        base_temp = off.region.base_indoor_temp_c if off.region else 20.0
        for r in off.readings:
            rt = res_by_id.get(r.resource_type_id)
            if not rt:
                continue
            if r.period == current_period:
                curr_cons[rt.id] += float(r.consumption or 0.0)
                curr_cost[rt.id] += float(r.cost_rub or 0.0)
                if rt.code == "heat" and float(r.consumption or 0.0) > 0:
                    hdd = compute_hdd_month(r.outdoor_temp_c, base_temp)
                    curr_heat_norms.append(float(r.consumption) * 1000.0 / (area * hdd))
            elif r.period == baseline_period:
                base_cons[rt.id] += float(r.consumption or 0.0)
                base_cost[rt.id] += float(r.cost_rub or 0.0)
                if rt.code == "heat" and float(r.consumption or 0.0) > 0:
                    hdd = compute_hdd_month(r.outdoor_temp_c, base_temp)
                    base_heat_norms.append(float(r.consumption) * 1000.0 / (area * hdd))

    def _pct_delta(curr: float, base: float) -> float | None:
        if base <= 1e-9:
            return None
        return round(((curr - base) / base) * 100.0, 2)

    by_resource: list[PeriodResourceComparison] = []
    for rt in res_types:
        cc = round(curr_cons[rt.id], 3)
        bc = round(base_cons[rt.id], 3)
        cr = round(curr_cost[rt.id], 2)
        br = round(base_cost[rt.id], 2)
        if cc == 0.0 and bc == 0.0 and cr == 0.0 and br == 0.0 and rt.is_custom:
            continue

        wn_delta: float | None = None
        if rt.code == "heat" and curr_heat_norms and base_heat_norms:
            avg_curr = sum(curr_heat_norms) / len(curr_heat_norms)
            avg_base = sum(base_heat_norms) / len(base_heat_norms)
            wn_delta = _pct_delta(avg_curr, avg_base)

        by_resource.append(
            PeriodResourceComparison(
                resource_code=rt.code,
                resource_name=rt.name,
                unit=rt.unit,
                current_consumption=cc,
                baseline_consumption=bc,
                consumption_delta_pct=_pct_delta(cc, bc),
                current_cost_rub=cr,
                baseline_cost_rub=br,
                cost_delta_rub=round(cr - br, 2),
                cost_delta_pct=_pct_delta(cr, br),
                weather_normalized_delta_pct=wn_delta,
            )
        )

    total_curr_rub = round(sum(curr_cost.values()), 2)
    total_base_rub = round(sum(base_cost.values()), 2)
    return PeriodComparisonResponse(
        compare_mode=compare_mode,
        current_period=current_period,
        baseline_period=baseline_period,
        offices_count=len(offices),
        current_total_cost_rub=total_curr_rub,
        baseline_total_cost_rub=total_base_rub,
        cost_delta_rub=round(total_curr_rub - total_base_rub, 2),
        cost_delta_pct=_pct_delta(total_curr_rub, total_base_rub),
        by_resource=by_resource,
    )


@router.patch("/anomalies/{id}", response_model=AnomalyLifecycleResponse)
def update_anomaly_status(
    id: int,
    payload: AnomalyStatusUpdate,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(
        require_roles("maintenance_service", "regional_manager", "admin")
    ),
) -> AnomalyLifecycleResponse:
    anomaly = db.scalar(
        select(Anomaly)
        .options(selectinload(Anomaly.office), selectinload(Anomaly.resource_type))
        .where(Anomaly.id == id)
    )
    if not anomaly:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Аномалия не найдена.",
        )

    if (
        actor.role == "regional_manager"
        and actor.region_id is not None
        and (anomaly.office is None or anomaly.office.region_id != actor.region_id)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Недостаточно прав для управления аномалиями другого региона.",
        )

    prev_status = anomaly.status
    if prev_status in ("resolved", "false_positive"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Аномалия #{anomaly.id} уже находится в терминальном статусе "
                f"'{prev_status}' и не может быть изменена."
            ),
        )

    if payload.status != prev_status and payload.status not in ALLOWED_ANOMALY_TRANSITIONS.get(
        prev_status, set()
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Недопустимый переход статуса аномалии: '{prev_status}' -> '{payload.status}'.",
        )

    linked_task: MaintenanceTask | None = None
    if payload.create_maintenance_task:
        if payload.status in ("resolved", "false_positive"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Нельзя автоматически создать задачу ТО при закрытии аномалии (resolved / false_positive).",
            )

        existing_task = db.scalar(
            select(MaintenanceTask)
            .options(selectinload(MaintenanceTask.office))
            .where(
                MaintenanceTask.linked_anomaly_id == anomaly.id,
                MaintenanceTask.status != "done",
            )
            .order_by(MaintenanceTask.id.desc())
        )
        if existing_task is not None:
            linked_task = existing_task
        else:
            title_source = (
                payload.task_title.strip()
                if payload.task_title and payload.task_title.strip()
                else f"Устранение аномалии #{anomaly.id}: {anomaly.recommended_action_ru}"
            )
            scheduled = payload.scheduled_date or (date.today() + timedelta(days=7)).isoformat()
            cost_val = round(
                float(
                    payload.cost_rub
                    if payload.cost_rub is not None
                    else max(0.0, float(anomaly.est_capex_rub or 0.0))
                ),
                2,
            )
            notes_val = payload.comment if payload.comment is not None else anomaly.explanation_ru
            linked_task = MaintenanceTask(
                office_id=anomaly.office_id,
                task_type=payload.task_type,
                title=title_source[:200],
                contractor_name=payload.contractor_name,
                scheduled_date=scheduled,
                status="planned",
                cost_rub=cost_val,
                linked_anomaly_id=anomaly.id,
                notes=notes_val,
            )
            db.add(linked_task)
            db.flush()
            write_audit_log(
                db=db,
                actor=actor,
                action="maintenance_task_created",
                entity_type="maintenance_task",
                entity_id=linked_task.id,
                diff_json={
                    "office_id": linked_task.office_id,
                    "task_type": linked_task.task_type,
                    "title": linked_task.title,
                    "linked_anomaly_id": anomaly.id,
                    "scheduled_date": linked_task.scheduled_date,
                    "cost_rub": linked_task.cost_rub,
                },
            )

    anomaly.status = payload.status
    if payload.status == "false_positive":
        other_active = db.scalar(
            select(Anomaly.id).where(
                Anomaly.office_id == anomaly.office_id,
                Anomaly.resource_type_id == anomaly.resource_type_id,
                Anomaly.period == anomaly.period,
                Anomaly.id != anomaly.id,
                Anomaly.status.in_(["open", "in_progress"]),
            )
        )
        if other_active is None:
            readings_to_reset = db.scalars(
                select(MeterReading).where(
                    MeterReading.office_id == anomaly.office_id,
                    MeterReading.resource_type_id == anomaly.resource_type_id,
                    MeterReading.period == anomaly.period,
                )
            ).all()
            for mr in readings_to_reset:
                mr.anomaly_detected = False

    write_audit_log(
        db=db,
        actor=actor,
        action="anomaly_status_updated",
        entity_type="anomaly",
        entity_id=anomaly.id,
        diff_json={
            "office_id": anomaly.office_id,
            "anomaly_code": anomaly.anomaly_code,
            "old_status": prev_status,
            "new_status": anomaly.status,
            "comment": payload.comment,
            "linked_task_id": linked_task.id if linked_task is not None else None,
        },
    )
    db.commit()

    reloaded_anomaly = db.scalar(
        select(Anomaly)
        .options(selectinload(Anomaly.office), selectinload(Anomaly.resource_type))
        .where(Anomaly.id == anomaly.id)
    )
    reloaded_task: MaintenanceTask | None = None
    if linked_task is not None:
        reloaded_task = db.scalar(
            select(MaintenanceTask)
            .options(selectinload(MaintenanceTask.office))
            .where(MaintenanceTask.id == linked_task.id)
        )

    base_out = _anomaly_to_out(reloaded_anomaly or anomaly)
    return AnomalyLifecycleResponse(
        **base_out.model_dump(),
        maintenance_task=_task_to_out(reloaded_task) if reloaded_task is not None else None,
    )


@router.get("/anomalies/{id}/act")
def download_anomaly_act(
    id: int,
    format: ActFormat = Query(default="html"),
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(get_current_actor),
) -> Response:
    """Выгрузка печатного Акта обследования / Акта-претензии в ТСО или УК (HTML / XLSX)."""
    anomaly = db.scalar(
        select(Anomaly)
        .options(
            selectinload(Anomaly.office).selectinload(PostOffice.region),
            selectinload(Anomaly.resource_type),
        )
        .where(Anomaly.id == id)
    )
    if not anomaly:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Аномалия не найдена.",
        )

    if format == "xlsx":
        content = build_anomaly_act_xlsx(db, anomaly)
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="act_anomaly_{anomaly.id}.xlsx"'},
        )

    html_body = build_anomaly_act_html(db, anomaly)
    return Response(
        content=html_body.encode("utf-8"),
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="act_anomaly_{anomaly.id}.html"'},
    )


@router.post("/what-if", response_model=WhatIfResponse)
def simulate_what_if(
    payload: WhatIfRequest,
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(get_current_actor),
) -> WhatIfResponse:
    return run_what_if_simulation(db, payload)


@router.get("/ml-diagnostics", response_model=dict[str, object])
def get_ml_diagnostics(
    office_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(get_current_actor),
) -> dict[str, object]:
    """Профиль сводной или объектной диагностики ML-конвейера (Data Quality, Statistical, IF, R01..R12)."""
    return get_ml_pipeline_diagnostics(db, office_id=office_id)
