from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Anomaly, MaintenanceTask, PostOffice, ResourceType
from app.rbac import ActorContext, get_current_actor
from app.schemas import (
    AnomalyRecommendation,
    DepartmentAlerts,
    DepartmentCode,
    NetworkOverview,
    ResourceCostItem,
    TwinBenchmarkResponse,
    WhatIfRequest,
    WhatIfResponse,
)
from app.services.analytics_engine import (
    build_twin_benchmark,
    load_offices_with_relations,
    run_what_if_simulation,
)

router = APIRouter(prefix="/analytics", tags=["Analytics & Economy"])


@router.get("/overview", response_model=NetworkOverview)
def get_network_overview(
    region_id: int | None = Query(default=None),
    period: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(get_current_actor),
) -> NetworkOverview:
    offices = load_offices_with_relations(db)
    if region_id is not None:
        offices = [o for o in offices if o.region_id == region_id]

    res_types = db.scalars(select(ResourceType).order_by(ResourceType.id)).all()
    res_by_id = {rt.id: rt for rt in res_types}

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

    rows = list(db.scalars(stmt).all())
    if region_id is not None:
        rows = [a for a in rows if a.office and a.office.region_id == region_id]

    out: list[AnomalyRecommendation] = []
    for a in rows:
        sev = a.severity if a.severity in ("low", "medium", "high", "critical") else "medium"
        dept = (
            a.target_department
            if a.target_department in ("maintenance", "security", "it", "hr")
            else "maintenance"
        )
        out.append(
            AnomalyRecommendation(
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
                status=a.status,
            )
        )
    return out


@router.post("/what-if", response_model=WhatIfResponse)
def simulate_what_if(
    payload: WhatIfRequest,
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(get_current_actor),
) -> WhatIfResponse:
    return run_what_if_simulation(db, payload)
