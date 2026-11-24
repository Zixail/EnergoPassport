from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import AuditLog
from app.rbac import ROLE_DEFINITIONS, ActorContext, get_current_actor, require_roles
from app.schemas import AuditLogEntry, HealthResponse, RolesResponse

router = APIRouter()


@router.get("/health", response_model=HealthResponse, tags=["System"])
def get_health(db: Session = Depends(get_db)) -> HealthResponse:
    settings = get_settings()
    db_status = "connected"
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"

    return HealthResponse(
        status="ok" if db_status == "connected" else "degraded",
        db=db_status,
        llm_provider=settings.LLM_PROVIDER,
        demo_mode=settings.DEMO_MODE,
    )


@router.get("/auth/roles", response_model=RolesResponse, tags=["Auth & RBAC"])
def get_roles(actor: ActorContext = Depends(get_current_actor)) -> RolesResponse:
    return RolesResponse(
        current_role=actor.role,
        available_roles=list(ROLE_DEFINITIONS.values()),
    )


@router.get("/audit-logs", response_model=list[AuditLogEntry], tags=["Security & Audit"])
def list_audit_logs(
    limit: int = 100,
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(require_roles("maintenance_service", "admin")),
) -> list[AuditLogEntry]:
    safe_limit = max(1, min(limit, 500))
    rows = db.scalars(
        select(AuditLog).order_by(AuditLog.id.desc()).limit(safe_limit)
    ).all()
    return [AuditLogEntry.model_validate(r) for r in rows]
