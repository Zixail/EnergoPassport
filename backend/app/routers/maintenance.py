from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.database import get_db
from app.models import Anomaly, MaintenanceTask, Meter, PostOffice, ResourceType
from app.rbac import (
    ActorContext,
    assert_office_scope,
    assert_region_scope,
    get_current_actor,
    is_office_in_actor_scope,
    require_roles,
    write_audit_log,
)
from app.schemas import (
    MaintenanceTaskCreate,
    MaintenanceTaskOut,
    MaintenanceTaskUpdate,
    TaskStatusCode,
    TaskTypeCode,
    VerificationCheckResponse,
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
    assert_office_scope(actor, office)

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
    if task.office:
        assert_office_scope(actor, task.office)

    prev_status = task.status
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

    # Правило антифрода AF-2: сверхбыстрое закрытие аварийных / ремонтных работ
    if (
        payload.status == "done"
        and prev_status != "done"
        and (task.task_type == "repair" or task.linked_anomaly_id is not None)
    ):
        created_at = task.created_at
        if created_at is not None:
            if created_at.tzinfo is None:
                created_utc = created_at.replace(tzinfo=timezone.utc)
            else:
                created_utc = created_at.astimezone(timezone.utc)
            elapsed_seconds = (datetime.now(timezone.utc) - created_utc).total_seconds()
            settings = get_settings()
            min_seconds = settings.ANTIFRAUD_MIN_REPAIR_MINUTES * 60
            if elapsed_seconds < min_seconds:
                safe_elapsed = round(max(0.0, elapsed_seconds), 2)
                write_audit_log(
                    db=db,
                    actor=actor,
                    action="antifraud_fast_closure",
                    entity_type="maintenance_task",
                    entity_id=task.id,
                    diff_json={
                        "office_id": task.office_id,
                        "task_type": task.task_type,
                        "linked_anomaly_id": task.linked_anomaly_id,
                        "elapsed_seconds": safe_elapsed,
                        "min_repair_minutes": settings.ANTIFRAUD_MIN_REPAIR_MINUTES,
                        "status": "done",
                    },
                )
                rt_id: int | None = None
                if task.linked_anomaly_id is not None:
                    linked_anom = db.scalar(
                        select(Anomaly).where(Anomaly.id == task.linked_anomaly_id)
                    )
                    if linked_anom is not None:
                        rt_id = linked_anom.resource_type_id
                if rt_id is None:
                    elec_rt = db.scalar(select(ResourceType).where(ResourceType.code == "electricity"))
                    if elec_rt is not None:
                        rt_id = elec_rt.id
                    else:
                        first_rt = db.scalar(select(ResourceType).order_by(ResourceType.id.asc()))
                        rt_id = first_rt.id if first_rt is not None else None

                if rt_id is not None:
                    elapsed_min = round(safe_elapsed / 60.0, 2)
                    pct_fast = round(
                        max(0.0, (1.0 - safe_elapsed / max(1.0, float(min_seconds))) * 100.0),
                        1,
                    )
                    cost_val = round(float(task.cost_rub or 0.0), 2)
                    db.add(
                        Anomaly(
                            office_id=task.office_id,
                            resource_type_id=rt_id,
                            period=(task.completed_date or date.today().isoformat())[:7],
                            severity="high",
                            target_department="security",
                            anomaly_code="antifraud_fast_closure",
                            actual_value=elapsed_min,
                            expected_twin_value=float(settings.ANTIFRAUD_MIN_REPAIR_MINUTES),
                            overconsumption_pct=pct_fast,
                            potential_saving_rub_month=cost_val,
                            potential_saving_rub_year=cost_val,
                            explanation_ru=(
                                f"Антифрод AF-2: задача ТО/ремонта #{task.id} («{task.title}») "
                                f"закрыта за {elapsed_min} мин при нормативе минимум "
                                f"{settings.ANTIFRAUD_MIN_REPAIR_MINUTES} мин."
                            ),
                            recommended_action_ru=(
                                "Службе безопасности (СБ) провести выборочную выездную/фото-проверку "
                                "фактического выполнения работ и акта подрядчика."
                            ),
                            est_capex_rub=0.0,
                            payback_months=0.0,
                            status="open",
                        )
                    )

    db.commit()
    db.refresh(task)
    return _task_to_out(task)


@router.post("/check-verifications", response_model=VerificationCheckResponse)
def check_expiring_verifications(
    days_ahead: int = Query(default=30, ge=0, le=365),
    office_id: int | None = Query(default=None),
    region_id: int | None = Query(default=None),
    reference_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(
        require_roles("office_manager", "maintenance_service", "regional_manager", "admin")
    ),
) -> VerificationCheckResponse:
    """Автоконтроль истекающих сроков поверки ПУ (`meters.next_verification_date`) с генерацией напоминаний."""
    if reference_date:
        try:
            ref_date = date.fromisoformat(reference_date)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="reference_date должен быть корректной календарной датой YYYY-MM-DD.",
            ) from exc
    else:
        ref_date = date.today()

    if region_id is not None:
        assert_region_scope(actor, region_id)
    if office_id is not None:
        target_office = db.scalar(select(PostOffice).where(PostOffice.id == office_id))
        if not target_office:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Отделение не найдено.")
        assert_office_scope(actor, target_office)

    horizon = ref_date + timedelta(days=days_ahead)

    stmt = (
        select(Meter)
        .options(selectinload(Meter.office), selectinload(Meter.resource_type))
        .where(Meter.is_active.is_(True))
        .order_by(Meter.next_verification_date.asc(), Meter.id.asc())
    )
    if office_id is not None:
        stmt = stmt.where(Meter.office_id == office_id)

    meters = list(db.scalars(stmt).all())
    if region_id is not None:
        meters = [m for m in meters if m.office and m.office.region_id == region_id]
    meters = [m for m in meters if m.office and is_office_in_actor_scope(actor, m.office)]

    existing_verif_tasks = list(
        db.scalars(
            select(MaintenanceTask)
            .options(selectinload(MaintenanceTask.office))
            .where(
                MaintenanceTask.task_type == "verification",
                MaintenanceTask.status != "done",
            )
        ).all()
    )

    expiring_cnt = 0
    overdue_cnt = 0
    created_cnt = 0
    updated_cnt = 0
    affected_tasks: list[MaintenanceTask] = []

    for meter in meters:
        if not meter.office or not meter.next_verification_date:
            continue
        try:
            verif_date = date.fromisoformat(meter.next_verification_date[:10])
        except ValueError:
            continue

        if verif_date > horizon:
            continue

        is_overdue = verif_date < ref_date
        if is_overdue:
            overdue_cnt += 1
        else:
            expiring_cnt += 1

        # Ищем уже открытое напоминание по этому счётчику (защита от дублей, включая стартовые записи сида)
        matched_task: MaintenanceTask | None = None
        for t in existing_verif_tasks:
            if t.office_id != meter.office_id:
                continue
            cf = t.custom_fields or {}
            same_month_seed = (
                not cf.get("meter_id")
                and bool(t.scheduled_date)
                and t.scheduled_date[:7] == meter.next_verification_date[:7]
            )
            if (
                cf.get("meter_id") == meter.id
                or (
                    meter.serial_number
                    and (
                        meter.serial_number in (t.title or "")
                        or meter.serial_number in (t.notes or "")
                    )
                )
                or same_month_seed
            ):
                matched_task = t
                if not cf.get("meter_id"):
                    updated_cf = dict(cf)
                    updated_cf["meter_id"] = meter.id
                    updated_cf["serial_number"] = meter.serial_number
                    matched_task.custom_fields = updated_cf
                break

        if matched_task is not None:
            if is_overdue and matched_task.status == "planned":
                matched_task.status = "overdue"
                updated_cnt += 1
                write_audit_log(
                    db=db,
                    actor=actor,
                    action="verification_reminder_overdue",
                    entity_type="maintenance_task",
                    entity_id=matched_task.id,
                    diff_json={
                        "meter_id": meter.id,
                        "serial_number": meter.serial_number,
                        "next_verification_date": meter.next_verification_date,
                        "old_status": "planned",
                        "new_status": "overdue",
                    },
                )
            affected_tasks.append(matched_task)
            continue

        rt_name = meter.resource_type.name if meter.resource_type else "Прибор учёта"
        new_status: TaskStatusCode = "overdue" if is_overdue else "planned"
        verif_date_ru = verif_date.strftime("%d.%m.%Y")
        title = (
            f"Поверка прибора учёта {meter.serial_number} ({rt_name}) — "
            f"срок до {verif_date_ru}"
        )[:200]
        notes = (
            f"Автоконтроль сроков поверки ПУ: серийный номер {meter.serial_number}, "
            f"место установки: {meter.install_location or 'не указано'}."
        )
        new_task = MaintenanceTask(
            office_id=meter.office_id,
            task_type="verification",
            title=title,
            contractor_name="Метрологическая служба / АХД",
            scheduled_date=meter.next_verification_date[:10],
            status=new_status,
            cost_rub=0.0,
            notes=notes,
            custom_fields={
                "meter_id": meter.id,
                "serial_number": meter.serial_number,
                "auto_generated": True,
            },
        )
        db.add(new_task)
        db.flush()
        new_task.office = meter.office
        existing_verif_tasks.append(new_task)
        affected_tasks.append(new_task)
        created_cnt += 1

        write_audit_log(
            db=db,
            actor=actor,
            action="verification_reminder_created",
            entity_type="maintenance_task",
            entity_id=new_task.id,
            diff_json={
                "office_id": meter.office_id,
                "meter_id": meter.id,
                "serial_number": meter.serial_number,
                "next_verification_date": meter.next_verification_date,
                "status": new_status,
            },
        )

    db.commit()

    return VerificationCheckResponse(
        reference_date=ref_date.isoformat(),
        days_ahead=days_ahead,
        checked_meters_count=len(meters),
        expiring_meters_count=expiring_cnt,
        overdue_meters_count=overdue_cnt,
        created_tasks_count=created_cnt,
        updated_tasks_count=updated_cnt,
        tasks=[_task_to_out(t) for t in affected_tasks],
    )
