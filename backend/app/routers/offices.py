from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Meter, OfficeEquipment, PostOffice, Region, ResourceType
from app.rbac import (
    ActorContext,
    assert_office_scope,
    assert_region_scope,
    get_current_actor,
    require_roles,
    write_audit_log,
)
from app.schemas import (
    EquipmentCreate,
    EquipmentOut,
    PostOfficeCreate,
    PostOfficeDetail,
    PostOfficeSummary,
    PostOfficeUpdate,
    RegionOut,
)
from app.services.analytics_engine import (
    build_office_detail,
    build_office_summary,
    load_offices_with_relations,
    validate_custom_fields,
)

router = APIRouter(tags=["Registry & Passport"])


def _load_single_office(db: Session, office_id: int) -> PostOffice:
    office = db.scalar(
        select(PostOffice)
        .options(
            selectinload(PostOffice.region),
            selectinload(PostOffice.equipment),
            selectinload(PostOffice.meters).selectinload(Meter.readings),
            selectinload(PostOffice.readings),
            selectinload(PostOffice.anomalies),
        )
        .where(PostOffice.id == office_id)
    )
    if not office:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Отделение не найдено.")
    return office


@router.get("/regions", response_model=list[RegionOut])
def list_regions(
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(get_current_actor),
) -> list[RegionOut]:
    regions = db.scalars(select(Region).order_by(Region.id)).all()
    return [RegionOut.model_validate(r) for r in regions]


@router.get("/offices", response_model=list[PostOfficeSummary])
def list_offices(
    region_id: int | None = Query(default=None),
    office_type: str | None = Query(default=None),
    efficiency_class: str | None = Query(default=None),
    has_anomalies: bool | None = Query(default=None),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(get_current_actor),
) -> list[PostOfficeSummary]:
    offices = load_offices_with_relations(db)
    res_types = db.scalars(select(ResourceType)).all()
    res_code_by_id = {rt.id: rt.code for rt in res_types}

    search_norm = search.strip().lower() if search else None
    results: list[PostOfficeSummary] = []

    for off in offices:
        if region_id is not None and off.region_id != region_id:
            continue
        if office_type and off.office_type != office_type:
            continue
        if search_norm:
            haystack = f"{off.postal_code} {off.name} {off.address}".lower()
            if search_norm not in haystack:
                continue

        summary = build_office_summary(off, res_code_by_id)
        if efficiency_class and summary.efficiency_class != efficiency_class.upper():
            continue
        if has_anomalies is True and summary.active_anomalies_count == 0:
            continue
        if has_anomalies is False and summary.active_anomalies_count > 0:
            continue

        results.append(summary)

    return results


@router.post("/offices", response_model=PostOfficeDetail, status_code=status.HTTP_201_CREATED)
def create_office(
    payload: PostOfficeCreate,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(require_roles("regional_manager", "admin")),
) -> PostOfficeDetail:
    assert_region_scope(actor, payload.region_id)

    region = db.scalar(select(Region).where(Region.id == payload.region_id))
    if not region:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Регион id={payload.region_id} не найден.",
        )

    existing = db.scalar(select(PostOffice).where(PostOffice.postal_code == payload.postal_code))
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Отделение с индексом {payload.postal_code} уже существует.",
        )

    cleaned_cf = validate_custom_fields(db, "post_office", payload.custom_fields)
    data = payload.model_dump()
    data["custom_fields"] = cleaned_cf
    office = PostOffice(**data)
    db.add(office)
    db.flush()

    # Автоматически заводим базовые приборы учёта для нового ОПС
    res_types = {rt.code: rt for rt in db.scalars(select(ResourceType)).all()}
    prefixes = {"electricity": "ЭЭ", "heat": "ТЭ", "cold_water": "ХВ"}
    for rcode, prefix in prefixes.items():
        if rcode in res_types:
            db.add(
                Meter(
                    office_id=office.id,
                    resource_type_id=res_types[rcode].id,
                    serial_number=f"{prefix}-{office.postal_code}-01",
                    install_location="ВРУ / узел ввода ОПС",
                    installed_at="2026-01-01",
                    next_verification_date="2028-01-01",
                    is_active=True,
                )
            )

    write_audit_log(
        db=db,
        actor=actor,
        action="office_created",
        entity_type="post_office",
        entity_id=office.id,
        diff_json={"postal_code": office.postal_code, "name": office.name, "area_sqm": office.area_sqm},
    )
    db.commit()

    reloaded = _load_single_office(db, office.id)
    all_offices = load_offices_with_relations(db)
    res_by_id = {rt.id: rt for rt in res_types.values()}
    return build_office_detail(reloaded, res_by_id, all_offices=all_offices)


@router.get("/offices/{office_id}", response_model=PostOfficeDetail)
def get_office_detail(
    office_id: int,
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(get_current_actor),
) -> PostOfficeDetail:
    office = _load_single_office(db, office_id)
    all_offices = load_offices_with_relations(db)
    res_by_id = {rt.id: rt for rt in db.scalars(select(ResourceType)).all()}
    return build_office_detail(office, res_by_id, all_offices=all_offices)


@router.patch("/offices/{office_id}", response_model=PostOfficeDetail)
def update_office(
    office_id: int,
    patch_data: PostOfficeUpdate,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(
        require_roles("office_manager", "maintenance_service", "regional_manager", "admin")
    ),
) -> PostOfficeDetail:
    office = _load_single_office(db, office_id)
    assert_office_scope(actor, office)
    changed_fields: dict[str, Any] = {}
    updates = patch_data.model_dump(exclude_unset=True)

    for key, val in updates.items():
        if key == "custom_fields" and isinstance(val, dict):
            merged = dict(office.custom_fields or {})
            merged.update(val)
            office.custom_fields = validate_custom_fields(db, "post_office", merged)
            changed_fields["custom_fields"] = val
        elif key == "region_id":
            target_reg_id = int(val)
            if (
                actor.role == "office_manager"
                and actor.region_id is None
                and actor.office_id is not None
                and target_reg_id != office.region_id
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Недостаточно прав для перевода отделения в другой регион (УФПС).",
                )
            assert_region_scope(actor, target_reg_id)
            reg_exists = db.scalar(select(Region).where(Region.id == target_reg_id))
            if not reg_exists:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Регион id={target_reg_id} не найден.",
                )
            office.region_id = target_reg_id
            changed_fields["region_id"] = target_reg_id
        else:
            setattr(office, key, val)
            changed_fields[key] = val

    write_audit_log(
        db=db,
        actor=actor,
        action="office_updated",
        entity_type="post_office",
        entity_id=office.id,
        diff_json=changed_fields,
    )
    db.commit()

    reloaded = _load_single_office(db, office_id)
    all_offices = load_offices_with_relations(db)
    res_by_id = {rt.id: rt for rt in db.scalars(select(ResourceType)).all()}
    return build_office_detail(reloaded, res_by_id, all_offices=all_offices)


@router.post(
    "/offices/{office_id}/equipment",
    response_model=EquipmentOut,
    status_code=status.HTTP_201_CREATED,
)
def add_office_equipment(
    office_id: int,
    payload: EquipmentCreate,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(
        require_roles("office_manager", "maintenance_service", "regional_manager", "admin")
    ),
) -> EquipmentOut:
    office = db.scalar(select(PostOffice).where(PostOffice.id == office_id))
    if not office:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Отделение не найдено.")
    assert_office_scope(actor, office)

    cleaned_cf = validate_custom_fields(db, "equipment", payload.custom_fields)
    eq = OfficeEquipment(
        office_id=office_id,
        category=payload.category,
        name=payload.name,
        quantity=payload.quantity,
        power_kw=payload.power_kw,
        avg_hours_per_day=payload.avg_hours_per_day,
        heat_emission_ratio=payload.heat_emission_ratio,
        condition_status=payload.condition_status,
        custom_fields=cleaned_cf,
    )
    db.add(eq)
    db.flush()

    write_audit_log(
        db=db,
        actor=actor,
        action="equipment_added",
        entity_type="equipment",
        entity_id=eq.id,
        diff_json={"office_id": office_id, "name": eq.name, "power_kw": eq.power_kw, "quantity": eq.quantity},
    )
    db.commit()
    db.refresh(eq)
    return EquipmentOut.model_validate(eq)
