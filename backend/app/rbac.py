from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AuditLog
from app.schemas import RoleCode, RoleInfo


ROLE_DEFINITIONS: dict[RoleCode, RoleInfo] = {
    "office_staff": RoleInfo(
        code="office_staff",
        label="Сотрудник отделения (ОПС)",
        permissions=[
            "offices:read",
            "readings:read",
            "readings:create",
            "readings:ocr",
            "maintenance:read",
            "maintenance:complete",
            "analytics:basic",
            "ai:chat",
        ],
    ),
    "office_manager": RoleInfo(
        code="office_manager",
        label="Руководитель отделения",
        permissions=[
            "offices:read",
            "offices:edit",
            "equipment:manage",
            "readings:read",
            "readings:create",
            "readings:ocr",
            "readings:import",
            "readings:export",
            "maintenance:read",
            "maintenance:manage",
            "analytics:cohort",
            "ai:chat",
        ],
    ),
    "maintenance_service": RoleInfo(
        code="maintenance_service",
        label="Служба эксплуатации / СБ / ИТ",
        permissions=[
            "offices:read",
            "offices:edit",
            "equipment:manage",
            "readings:read",
            "readings:export",
            "maintenance:read",
            "maintenance:manage",
            "analytics:anomalies",
            "dictionaries:read",
            "audit:read",
            "ai:chat",
        ],
    ),
    "regional_manager": RoleInfo(
        code="regional_manager",
        label="Региональный менеджер",
        permissions=[
            "offices:read",
            "offices:create",
            "offices:edit",
            "equipment:manage",
            "readings:read",
            "readings:create",
            "readings:import",
            "readings:export",
            "maintenance:read",
            "maintenance:manage",
            "analytics:network",
            "analytics:what_if",
            "dictionaries:read",
            "ai:chat",
        ],
    ),
    "admin": RoleInfo(
        code="admin",
        label="Администратор системы",
        permissions=[
            "offices:read",
            "offices:create",
            "offices:edit",
            "equipment:manage",
            "readings:read",
            "readings:create",
            "readings:ocr",
            "readings:import",
            "readings:export",
            "maintenance:read",
            "maintenance:manage",
            "analytics:network",
            "analytics:what_if",
            "dictionaries:manage",
            "custom_fields:manage",
            "audit:read",
            "ai:chat",
        ],
    ),
}

DEMO_USERNAMES: dict[RoleCode, str] = {
    "office_staff": "operator_ops (демо)",
    "office_manager": "head_ops (демо)",
    "maintenance_service": "eng_security_service (демо)",
    "regional_manager": "macroregion_dir (демо)",
    "admin": "sysadmin_postcode (демо)",
}

SENSITIVE_DIFF_KEYS = {"password", "password_hash", "token", "secret", "api_key", "responsible_phone"}


@dataclass(frozen=True)
class ActorContext:
    role: RoleCode
    username: str
    ip_masked: str


def mask_ip(raw_ip: str | None) -> str:
    if not raw_ip:
        return "0.0.0.***"
    if "." in raw_ip:
        parts = raw_ip.split(".")
        if len(parts) == 4:
            return f"{parts[0]}.{parts[1]}.{parts[2]}.***"
    if ":" in raw_ip:
        parts = raw_ip.split(":")
        return ":".join(parts[:3]) + ":***"
    return "127.0.0.***"


def sanitize_diff(diff_json: dict[str, Any] | None) -> dict[str, Any] | None:
    """Маскирует чувствительные поля и телефоны перед записью в неизменяемый AuditLog."""
    if diff_json is None:
        return None
    sanitized: dict[str, Any] = {}
    for key, val in diff_json.items():
        if key.lower() in SENSITIVE_DIFF_KEYS and val is not None:
            text = str(val)
            sanitized[key] = f"{text[:4]}***{text[-2:]}" if len(text) > 6 else "***"
        elif isinstance(val, dict):
            sanitized[key] = sanitize_diff(val)
        else:
            sanitized[key] = val
    return sanitized


def get_current_actor(
    request: Request,
    x_demo_role: str | None = Header(default=None, alias="X-Demo-Role"),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> ActorContext:
    settings = get_settings()
    client_host = request.client.host if request.client else "127.0.0.1"
    masked_ip = mask_ip(client_host)

    if settings.DEMO_MODE:
        if x_demo_role:
            role_candidate = x_demo_role.strip().lower()
            if role_candidate not in ROLE_DEFINITIONS:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Неизвестная роль X-Demo-Role='{x_demo_role}'. "
                        f"Допустимые роли: {', '.join(ROLE_DEFINITIONS.keys())}"
                    ),
                )
            role: RoleCode = role_candidate  # type: ignore[assignment]
            return ActorContext(role=role, username=DEMO_USERNAMES[role], ip_masked=masked_ip)
        return ActorContext(role="admin", username=DEMO_USERNAMES["admin"], ip_masked=masked_ip)

    # Вне DEMO_MODE требуем заголовок авторизации Bearer <role_or_token>
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Требуется авторизация (Authorization: Bearer <token>).",
        )
    token_val = authorization.split(" ", 1)[1].strip().lower()
    if token_val in ROLE_DEFINITIONS:
        role = token_val  # type: ignore[assignment]
        return ActorContext(role=role, username=f"user_{role}", ip_masked=masked_ip)

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Недействительный токен авторизации.",
    )


def require_roles(*allowed_roles: RoleCode) -> Callable[[ActorContext], ActorContext]:
    allowed_set = set(allowed_roles)

    def _checker(actor: ActorContext = Depends(get_current_actor)) -> ActorContext:
        if actor.role not in allowed_set:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Недостаточно прав для роли '{actor.role}'. "
                    f"Требуется одна из ролей: {', '.join(allowed_roles)}."
                ),
            )
        return actor

    return _checker


def write_audit_log(
    db: Session,
    actor: ActorContext,
    action: str,
    entity_type: str,
    entity_id: int | None = None,
    diff_json: dict[str, Any] | None = None,
) -> AuditLog:
    entry = AuditLog(
        user_role=actor.role,
        username=actor.username,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        diff_json=sanitize_diff(diff_json),
        ip_masked=actor.ip_masked,
    )
    db.add(entry)
    db.flush()
    return entry
