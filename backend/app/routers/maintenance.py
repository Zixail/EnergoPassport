from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import MaintenanceTask, PostOffice
from app.rbac import ActorContext, get_current_actor, require_roles, write_audit_log
from app.schemas import (
    MaintenanceTaskCreate,
    MaintenanceTaskOut,
    MaintenanceTaskUpdate,
    TaskStatusCode,
    TaskTypeCode,
)
from app.services.analytics_engine import validate_custom_fields

router = APIRouter(prefix="/maintenance", tags=["Maintenance & Logs"])


def _task_to_out(task: MaintenanceTask) -> MaintenanceTaskOut:
    st: TaskStatusCode = (
        task.status if task.status in ("planned", "overdue", "done") else "planned"  # type: ignore[assignment]
    )
    tt: TaskTypeCode = (
        task.task_type
        if task.task_type in ("cleaning", "maintenance", "verification", "repair")
        else "maintenance"  # type: ignore[assignment]
    )
    return MaintenanceTaskOut(
        id=task.id,
        office_id=task.office_id,
        postal_code=task.office.postal_code if task.office else "",
        task_type=tt,
        title=task.title,
        contractor_name=task.contractor_name,
        scheduled_date=task.scheduled_date,
        completed_date=task.completed_date,
        status=st,
        cost_rub=task.cost_rub,
        linked_anomaly_id=task.linked_anomaly_id,
        notes=task.notes,
        custom_fields=task.custom_fields or {},
    )


@router.get("", response_model=list[MaintenanceTaskOut])
def list_maintenance_tasks(
    office_id: int | None = Query(default=None),
    task_type: TaskTypeCode | None = Query(default=None),
    status: TaskStatusCode | None = Query(default=None),
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(get_current_actor),
) -> list[MaintenanceTaskOut]:
    stmt = (
        select(MaintenanceTask)
        .options(selectinload(MaintenanceTask.office))
        .order_by(MaintenanceTask.scheduled_date.asc(), MaintenanceTask.id.desc())
    )
    if office_id is not None:
        stmt = stmt.where(MaintenanceTask.office_id == office_id)
    if task_type:
        stmt = stmt.where(MaintenanceTask.task_type == task_type)
    if status:
        stmt = stmt.where(MaintenanceTask.status == status)

    rows = db.scalars(stmt).all()
    return [_task_to_out(t) for t in rows]


@router.post("", response_model=MaintenanceTaskOut, status_code=status.HTTP_201_CREATED)
def create_maintenance_task(
    payload: MaintenanceTaskCreate,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(
        require_roles("office_manager", "maintenance_service", "regional_manager", "admin")
    ),
) -> MaintenanceTaskOut:
    office = db.scalar(select(PostOffice).where(PostOffice.id == payload.office_id))
    if not office:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Отделение не найдено.")

    cleaned_cf = validate_custom_fields(db, "maintenance_task", payload.custom_fields)
    task = MaintenanceTask(
        office_id=payload.office_id,
        task_type=payload.task_type,
        title=payload.title,
        contractor_name=payload.contractor_name,
        scheduled_date=payload.scheduled_date,
        status="planned",
        cost_rub=payload.cost_rub,
        linked_anomaly_id=payload.linked_anomaly_id,
        notes=payload.notes,
        custom_fields=cleaned_cf,
    )
    db.add(task)
    db.flush()

    write_audit_log(
        db=db,
        actor=actor,
        action="maintenance_task_created",
        entity_type="maintenance_task",
        entity_id=task.id,
        diff_json={"office_id": task.office_id, "task_type": task.task_type, "title": task.title},
    )
    db.commit()

    reloaded = db.scalar(
        select(MaintenanceTask)
        .options(selectinload(MaintenanceTask.office))
        .where(MaintenanceTask.id == task.id)
    )
    return _task_to_out(reloaded or task)


@router.patch("/{task_id}", response_model=MaintenanceTaskOut)
def update_maintenance_task(
    task_id: int,
    payload: MaintenanceTaskUpdate,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(get_current_actor),
) -> MaintenanceTaskOut:
    task = db.scalar(
        select(MaintenanceTask)
        .options(selectinload(MaintenanceTask.office))
        .where(MaintenanceTask.id == task_id)
    )
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Задача ТО не найдена.")

    changes: dict[str, str | None] = {}
    if payload.status is not None:
        task.status = payload.status
        changes["status"] = payload.status
        if payload.status == "done" and not payload.completed_date and not task.completed_date:
            task.completed_date = date.today().isoformat()
            changes["completed_date"] = task.completed_date
    if payload.completed_date is not None:
        task.completed_date = payload.completed_date
        changes["completed_date"] = payload.completed_date
    if payload.notes is not None:
        task.notes = payload.notes
        changes["notes"] = payload.notes

    write_audit_log(
        db=db,
        actor=actor,
        action="maintenance_task_updated",
        entity_type="maintenance_task",
        entity_id=task.id,
        diff_json=changes,
    )
    db.commit()
    db.refresh(task)
    return _task_to_out(task)
