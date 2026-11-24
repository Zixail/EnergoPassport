from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import CustomFieldDef, DictionaryItem, Region, ResourceType, Tariff
from app.rbac import ActorContext, get_current_actor, require_roles, write_audit_log
from app.schemas import (
    CustomFieldDefCreate,
    CustomFieldDefOut,
    DictionariesBundle,
    DictionaryItemCreate,
    DictionaryItemOut,
    ResourceTypeOut,
)

router = APIRouter(tags=["No-Code Dictionaries"])


@router.get("/dictionaries", response_model=DictionariesBundle)
def get_dictionaries(
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(get_current_actor),
) -> DictionariesBundle:
    res_types = db.scalars(select(ResourceType).order_by(ResourceType.id)).all()
    items = db.scalars(select(DictionaryItem).order_by(DictionaryItem.dict_group, DictionaryItem.id)).all()
    cfields = db.scalars(select(CustomFieldDef).order_by(CustomFieldDef.entity_type, CustomFieldDef.id)).all()

    return DictionariesBundle(
        resource_types=[ResourceTypeOut.model_validate(rt) for rt in res_types],
        items=[DictionaryItemOut.model_validate(i) for i in items],
        custom_fields=[CustomFieldDefOut.model_validate(cf) for cf in cfields],
    )


@router.post(
    "/dictionaries",
    response_model=ResourceTypeOut | DictionaryItemOut,
    status_code=status.HTTP_201_CREATED,
)
def add_dictionary_item(
    payload: DictionaryItemCreate,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(require_roles("admin")),
) -> ResourceTypeOut | DictionaryItemOut:
    if payload.dict_group == "resource_type":
        existing = db.scalar(select(ResourceType).where(ResourceType.code == payload.code))
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Вид ресурса '{payload.code}' уже существует.",
            )
        rt = ResourceType(
            code=payload.code,
            name=payload.label,
            unit=payload.unit or "усл. ед.",
            is_custom=True,
        )
        db.add(rt)
        db.flush()

        for reg in db.scalars(select(Region)).all():
            db.add(
                Tariff(
                    region_id=reg.id,
                    resource_type_id=rt.id,
                    price_per_unit_rub=10.0,
                    valid_from="2026-01-01",
                )
            )

        write_audit_log(
            db=db,
            actor=actor,
            action="resource_type_added",
            entity_type="resource_type",
            entity_id=rt.id,
            diff_json={"code": rt.code, "name": rt.name, "unit": rt.unit},
        )
        db.commit()
        db.refresh(rt)
        return ResourceTypeOut.model_validate(rt)

    dup = db.scalar(
        select(DictionaryItem).where(
            DictionaryItem.dict_group == payload.dict_group,
            DictionaryItem.code == payload.code,
        )
    )
    if dup:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Элемент '{payload.code}' в группе '{payload.dict_group}' уже существует.",
        )

    item = DictionaryItem(
        dict_group=payload.dict_group,
        code=payload.code,
        label=payload.label,
        is_system=False,
    )
    db.add(item)
    db.flush()

    write_audit_log(
        db=db,
        actor=actor,
        action="dictionary_item_added",
        entity_type="dictionary",
        entity_id=item.id,
        diff_json={"dict_group": item.dict_group, "code": item.code, "label": item.label},
    )
    db.commit()
    db.refresh(item)
    return DictionaryItemOut.model_validate(item)


@router.post("/custom-fields", response_model=CustomFieldDefOut, status_code=status.HTTP_201_CREATED)
def add_custom_field_def(
    payload: CustomFieldDefCreate,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(require_roles("admin")),
) -> CustomFieldDefOut:
    existing = db.scalar(
        select(CustomFieldDef).where(
            CustomFieldDef.entity_type == payload.entity_type,
            CustomFieldDef.field_key == payload.field_key,
        )
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Поле '{payload.field_key}' уже определено для сущности '{payload.entity_type}'.",
        )

    cf = CustomFieldDef(
        entity_type=payload.entity_type,
        field_key=payload.field_key,
        field_label=payload.field_label,
        field_type=payload.field_type,
        is_required=payload.is_required,
    )
    db.add(cf)
    db.flush()

    write_audit_log(
        db=db,
        actor=actor,
        action="custom_field_added",
        entity_type="custom_field_def",
        entity_id=cf.id,
        diff_json=payload.model_dump(),
    )
    db.commit()
    db.refresh(cf)
    return CustomFieldDefOut.model_validate(cf)
