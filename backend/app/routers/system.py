from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import AuditLog, User
from app.rbac import (
    ROLE_DEFINITIONS,
    ActorContext,
    create_access_token,
    get_current_actor,
    mask_ip,
    require_roles,
    verify_password,
    write_audit_log,
)
from app.schemas import (
    AuditLogEntry,
    DemoResetRequest,
    DemoResetResponse,
    HealthResponse,
    LoginRequest,
    RoleCode,
    RolesResponse,
    TokenResponse,
    UserProfile,
)
from app.seed_loader import reset_and_reseed_demo_db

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


@router.post("/auth/login", response_model=TokenResponse, tags=["Auth & RBAC"])
def login_for_access_token(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenResponse:
    username = payload.username.strip()
    masked_ip = mask_ip(request.client.host if request.client else "127.0.0.1")
    user = db.scalar(select(User).where(User.username == username))

    if (
        user is None
        or user.role not in ROLE_DEFINITIONS
        or not verify_password(payload.password, user.password_hash)
    ):
        db.add(
            AuditLog(
                user_role=user.role if user else "anonymous",
                username=user.username if user else "unknown_account",
                action="auth_login_failed",
                entity_type="user",
                entity_id=user.id if user else None,
                diff_json={"reason": "invalid_credentials"},
                ip_masked=masked_ip,
            )
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный логин или пароль.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token, expires_in = create_access_token(user)
    db.add(
        AuditLog(
            user_role=user.role,
            username=user.username,
            action="auth_login_success",
            entity_type="user",
            entity_id=user.id,
            diff_json={"auth_mode": "jwt"},
            ip_masked=masked_ip,
        )
    )
    db.commit()

    role_code: RoleCode = user.role  # type: ignore[assignment]
    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=expires_in,
        user=UserProfile(
            id=user.id,
            username=user.username,
            full_name=user.full_name,
            role=role_code,
            region_id=user.region_id,
            office_id=user.office_id,
            auth_mode="jwt",
        ),
    )


@router.get("/auth/me", response_model=UserProfile, tags=["Auth & RBAC"])
def get_current_user_profile(
    actor: ActorContext = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> UserProfile:
    if actor.auth_mode == "jwt":
        user = db.scalar(select(User).where(User.username == actor.username))
        if user and user.role in ROLE_DEFINITIONS:
            role_code: RoleCode = user.role  # type: ignore[assignment]
            return UserProfile(
                id=user.id,
                username=user.username,
                full_name=user.full_name,
                role=role_code,
                region_id=user.region_id,
                office_id=user.office_id,
                auth_mode="jwt",
            )
        return UserProfile(
            id=actor.user_id,
            username=actor.username,
            full_name=actor.full_name or actor.username,
            role=actor.role,
            region_id=actor.region_id,
            office_id=actor.office_id,
            auth_mode="jwt",
        )

    user = db.scalar(select(User).where(User.role == actor.role).order_by(User.id.asc()))
    if user:
        return UserProfile(
            id=user.id,
            username=user.username,
            full_name=user.full_name,
            role=actor.role,
            region_id=user.region_id,
            office_id=user.office_id,
            auth_mode=actor.auth_mode,
        )
    return UserProfile(
        id=actor.user_id,
        username=actor.username,
        full_name=actor.full_name or actor.username,
        role=actor.role,
        region_id=actor.region_id,
        office_id=actor.office_id,
        auth_mode=actor.auth_mode,
    )


@router.get("/auth/roles", response_model=RolesResponse, tags=["Auth & RBAC"])
def get_roles(actor: ActorContext = Depends(get_current_actor)) -> RolesResponse:
    return RolesResponse(
        current_role=actor.role,
        available_roles=list(ROLE_DEFINITIONS.values()),
    )


@router.post("/system/demo-reset", response_model=DemoResetResponse, tags=["System"])
def reset_demo_stand(
    payload: DemoResetRequest | None = None,
    db: Session = Depends(get_db),
    actor: ActorContext = Depends(require_roles("admin")),
) -> DemoResetResponse:
    settings = get_settings()
    if not settings.DEMO_MODE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Сброс и перегенерация данных доступны только при включённом DEMO_MODE=true.",
        )
    req = payload or DemoResetRequest()
    stats = reset_and_reseed_demo_db(db, office_count=req.office_count, months=req.months)
    write_audit_log(
        db=db,
        actor=actor,
        action="demo_stand_reset",
        entity_type="post_office",
        entity_id=None,
        diff_json=stats,
    )
    db.commit()
    return DemoResetResponse(status="ok", **stats)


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
