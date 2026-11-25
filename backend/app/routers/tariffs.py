from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Region, ResourceType, Tariff
from app.rbac import ActorContext, require_roles, write_audit_log
from app.schemas import TariffCreate, TariffOut, TariffUpdate

router = APIRouter(prefix="/tariffs", tags=["No-Code Dictionaries"])


def _tariff_to_out(t: Tariff) -> TariffOut:
    return TariffOut(
        id=t.id,
        region_id=t.region_id,
        region_name=t.region.name if t.region else "",
        resource_type_id=t.resource_type_id,
        resource_code=t.resource_type.code if t.resource_type else "unknown",
        resource_name=t.resource_type.name if t.resource_type else "",
        unit=t.resource_type.unit if t.resource_type else "",
        price_per_unit_rub=t.price_per_unit_rub,
        night_price_rub=t.night_price_rub,
        valid_from=t.valid_from,
    )


@router.get("", response_model=list[TariffOut])
def list_tariffs(
    region_id: int | None = Query(default=None),
    resource_code: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(
        require_roles("maintenance_service", "regional_manager", "admin")
    ),
) -> list[TariffOut]:
    stmt = (
        select(Tariff)
        .options(selectinload(Tariff.region), selectinload(Tariff.resource_type))
        .order_by(Tariff.region_id.asc(), Tariff.resource_type_id.asc(), Tariff.valid_from.desc(), Tariff.id.desc())
    )
    if region_id is not None:
        stmt = stmt.where(Tariff.region_id == region_id)
    if resource_code:
        rt = db.scalar(select(ResourceType).where(ResourceType.code == resource_code))
        if not rt:
            return []
        stmt = stmt.where(Tariff.resource_type_id == rt.id)

    rows = db.scalars(stmt).all()
    return [_tariff_to_out(t) for t in rows]


@router.post("", response_model=TariffOut, status_code=status.HTTP_201_CREATED)
def create_tariff(
    payload: TariffCreate,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(require_roles("admin")),
) -> TariffOut:
    region = db.scalar(select(Region).where(Region.id == payload.region_id))
    if not region:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Регион id={payload.region_id} не найден.",
        )

    rt = db.scalar(select(ResourceType).where(ResourceType.id == payload.resource_type_id))
    if not rt:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Вид ресурса id={payload.resource_type_id} не найден.",
        )

    dup = db.scalar(
        select(Tariff).where(
            Tariff.region_id == payload.region_id,
            Tariff.resource_type_id == payload.resource_type_id,
            Tariff.valid_from == payload.valid_from,
        )
    )
    if dup:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Тариф для региона id={payload.region_id}, ресурса '{rt.code}' "
                f"с датой начала '{payload.valid_from}' уже существует."
            ),
        )

    tariff = Tariff(
        region_id=payload.region_id,
        resource_type_id=payload.resource_type_id,
        price_per_unit_rub=round(float(payload.price_per_unit_rub), 4),
        night_price_rub=(
            round(float(payload.night_price_rub), 4)
            if payload.night_price_rub is not None
            else None
        ),
        valid_from=payload.valid_from,
    )
    db.add(tariff)
    db.flush()

    write_audit_log(
        db=db,
        actor=actor,
        action="tariff_created",
        entity_type="tariff",
        entity_id=tariff.id,
        diff_json={
            "region_id": tariff.region_id,
            "resource_type_id": tariff.resource_type_id,
            "resource_code": rt.code,
            "price_per_unit_rub": tariff.price_per_unit_rub,
            "night_price_rub": tariff.night_price_rub,
            "valid_from": tariff.valid_from,
        },
    )
    db.commit()

    reloaded = db.scalar(
        select(Tariff)
        .options(selectinload(Tariff.region), selectinload(Tariff.resource_type))
        .where(Tariff.id == tariff.id)
    )
    return _tariff_to_out(reloaded or tariff)


@router.patch("/{tariff_id}", response_model=TariffOut)
def update_tariff(
    tariff_id: int,
    payload: TariffUpdate,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(require_roles("admin")),
) -> TariffOut:
    tariff = db.scalar(
        select(Tariff)
        .options(selectinload(Tariff.region), selectinload(Tariff.resource_type))
        .where(Tariff.id == tariff_id)
    )
    if not tariff:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Тариф id={tariff_id} не найден.",
        )

    provided_fields = payload.model_fields_set
    if not provided_fields:
        return _tariff_to_out(tariff)

    if "valid_from" in provided_fields and payload.valid_from is not None and payload.valid_from != tariff.valid_from:
        dup = db.scalar(
            select(Tariff).where(
                Tariff.region_id == tariff.region_id,
                Tariff.resource_type_id == tariff.resource_type_id,
                Tariff.valid_from == payload.valid_from,
                Tariff.id != tariff.id,
            )
        )
        if dup:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Тариф с датой начала '{payload.valid_from}' уже существует для данного региона и ресурса.",
            )

    diff: dict[str, Any] = {
        "region_id": tariff.region_id,
        "resource_type_id": tariff.resource_type_id,
        "resource_code": tariff.resource_type.code if tariff.resource_type else "unknown",
    }

    if "price_per_unit_rub" in provided_fields and payload.price_per_unit_rub is not None:
        old_price = tariff.price_per_unit_rub
        tariff.price_per_unit_rub = round(float(payload.price_per_unit_rub), 4)
        diff["old_price_per_unit_rub"] = old_price
        diff["new_price_per_unit_rub"] = tariff.price_per_unit_rub

    if "night_price_rub" in provided_fields:
        old_night = tariff.night_price_rub
        tariff.night_price_rub = (
            round(float(payload.night_price_rub), 4)
            if payload.night_price_rub is not None
            else None
        )
        diff["old_night_price_rub"] = old_night
        diff["new_night_price_rub"] = tariff.night_price_rub

    if "valid_from" in provided_fields and payload.valid_from is not None:
        old_vf = tariff.valid_from
        tariff.valid_from = payload.valid_from
        diff["old_valid_from"] = old_vf
        diff["new_valid_from"] = tariff.valid_from

    write_audit_log(
        db=db,
        actor=actor,
        action="tariff_changed",
        entity_type="tariff",
        entity_id=tariff.id,
        diff_json=diff,
    )
    db.commit()

    reloaded = db.scalar(
        select(Tariff)
        .options(selectinload(Tariff.region), selectinload(Tariff.resource_type))
        .where(Tariff.id == tariff.id)
    )
    return _tariff_to_out(reloaded or tariff)
