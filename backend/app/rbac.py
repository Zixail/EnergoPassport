from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AuditLog
from app.schemas import RoleCode, RoleInfo

if TYPE_CHECKING:
    from app.models import PostOffice, User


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
        label="Руководитель АХО/АХД (куст ОПС)",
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
            "analytics:anomalies",
            "analytics:what_if",
            "dictionaries:read",
            "tariffs:read",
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
            "analytics:anomalies",
            "analytics:what_if",
            "dictionaries:manage",
            "tariffs:manage",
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

SENSITIVE_DIFF_KEYS = {
    "password",
    "password_hash",
    "password_plain",
    "token",
    "access_token",
    "refresh_token",
    "jwt",
    "authorization",
    "secret",
    "secret_key",
    "api_key",
    "responsible_phone",
}

PBKDF2_ITERATIONS = 200_000
bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class ActorContext:
    role: RoleCode
    username: str
    ip_masked: str
    user_id: int = 0
    full_name: str = ""
    region_id: int | None = None
    office_id: int | None = None
    auth_mode: str = "demo_header"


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


def _sanitize_value(val: Any) -> Any:
    if isinstance(val, dict):
        return sanitize_diff(val)
    if isinstance(val, list):
        return [_sanitize_value(item) for item in val]
    return val


def sanitize_diff(diff_json: dict[str, Any] | None) -> dict[str, Any] | None:
    """Маскирует чувствительные поля и телефоны перед записью в неизменяемый AuditLog."""
    if diff_json is None:
        return None
    sanitized: dict[str, Any] = {}
    for key, val in diff_json.items():
        key_l = str(key).lower()
        if key_l in SENSITIVE_DIFF_KEYS and val is not None:
            if key_l == "responsible_phone":
                text = str(val)
                sanitized[key] = f"{text[:4]}***{text[-2:]}" if len(text) > 6 else "***"
            else:
                sanitized[key] = "***"
        else:
            sanitized[key] = _sanitize_value(val)
    return sanitized


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def hash_password(password: str) -> str:
    if not password:
        raise ValueError("Password must not be empty")
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${_b64url_encode(salt)}${_b64url_encode(dk)}"


def verify_password(plain_password: str, stored_hash: str) -> bool:
    if not plain_password or not stored_hash or stored_hash == "demo-disabled":
        return False

    if stored_hash.startswith("pbkdf2_sha256$"):
        parts = stored_hash.split("$")
        if len(parts) != 4:
            return False
        _, iter_str, salt_b64, dk_b64 = parts
        try:
            iterations = int(iter_str)
            if iterations <= 0:
                return False
            salt = _b64url_decode(salt_b64)
            expected_dk = _b64url_decode(dk_b64)
        except Exception:
            return False
        actual_dk = hashlib.pbkdf2_hmac("sha256", plain_password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(actual_dk, expected_dk)

    if stored_hash.startswith(("$2a$", "$2b$", "$2y$")):
        try:
            import bcrypt  # type: ignore

            return bool(bcrypt.checkpw(plain_password.encode("utf-8"), stored_hash.encode("utf-8")))
        except Exception:
            return False

    return False


def create_access_token(user: User, expires_minutes: int | None = None) -> tuple[str, int]:
    settings = get_settings()
    if settings.JWT_ALGORITHM.upper() != "HS256":
        raise ValueError(f"Unsupported JWT_ALGORITHM: {settings.JWT_ALGORITHM}")

    ttl_minutes = expires_minutes if expires_minutes is not None else settings.JWT_EXPIRE_MINUTES
    expires_in = int(ttl_minutes) * 60
    now = int(time.time())
    exp = now + expires_in

    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user.username,
        "uid": user.id,
        "role": user.role,
        "full_name": user.full_name,
        "region_id": user.region_id,
        "office_id": user.office_id,
        "iat": now,
        "exp": exp,
        "jti": secrets.token_hex(8),
    }

    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(settings.effective_jwt_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}", expires_in


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def decode_access_token(token: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3 or any(not part for part in parts):
        raise _unauthorized("Недействительный формат токена авторизации.")

    h_b64, p_b64, s_b64 = parts
    try:
        header = json.loads(_b64url_decode(h_b64).decode("utf-8"))
        sig_bytes = _b64url_decode(s_b64)
    except Exception:
        raise _unauthorized("Недействительный токен авторизации.")

    if not isinstance(header, dict) or header.get("alg") != "HS256":
        raise _unauthorized("Неподдерживаемый алгоритм подписи JWT.")
    if header.get("typ") not in (None, "JWT"):
        raise _unauthorized("Некорректный тип токена JWT.")

    settings = get_settings()
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    expected_sig = hmac.new(
        settings.effective_jwt_secret.encode("utf-8"),
        signing_input,
        hashlib.sha256,
    ).digest()
    if not hmac.compare_digest(sig_bytes, expected_sig):
        raise _unauthorized("Неверная подпись токена авторизации.")

    try:
        payload = json.loads(_b64url_decode(p_b64).decode("utf-8"))
    except Exception:
        raise _unauthorized("Недействительное содержимое токена авторизации.")

    if not isinstance(payload, dict):
        raise _unauthorized("Недействительное содержимое токена авторизации.")

    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or isinstance(exp, bool) or float(exp) <= time.time():
        raise _unauthorized("Срок действия токена авторизации истёк.")

    sub = payload.get("sub")
    role = payload.get("role")
    if not isinstance(sub, str) or not sub.strip():
        raise _unauthorized("В токене отсутствует субъект (sub).")
    if not isinstance(role, str) or role not in ROLE_DEFINITIONS:
        raise _unauthorized("В токене указана недопустимая роль.")

    return payload


def get_current_actor(
    request: Request,
    x_demo_role: str | None = Header(default=None, alias="X-Demo-Role"),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> ActorContext:
    settings = get_settings()
    client_host = request.client.host if request.client else "127.0.0.1"
    masked_ip = mask_ip(client_host)
    raw_auth = request.headers.get("authorization")

    if credentials is not None:
        if credentials.scheme.lower() != "bearer" or not credentials.credentials.strip():
            raise _unauthorized("Требуется валидный токен Bearer.")
        claims = decode_access_token(credentials.credentials.strip())
        jwt_role: RoleCode = claims["role"]  # type: ignore[assignment]
        return ActorContext(
            role=jwt_role,
            username=str(claims["sub"]),
            ip_masked=masked_ip,
            user_id=int(claims.get("uid") or 0),
            full_name=str(claims.get("full_name") or ""),
            region_id=claims.get("region_id"),
            office_id=claims.get("office_id"),
            auth_mode="jwt",
        )

    if raw_auth is not None:
        raise _unauthorized("Некорректный заголовок Authorization. Ожидается Bearer <token>.")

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
            return ActorContext(
                role=role,
                username=DEMO_USERNAMES[role],
                ip_masked=masked_ip,
                full_name=ROLE_DEFINITIONS[role].label,
                auth_mode="demo_header",
            )
        return ActorContext(
            role="admin",
            username=DEMO_USERNAMES["admin"],
            ip_masked=masked_ip,
            full_name=ROLE_DEFINITIONS["admin"].label,
            auth_mode="demo_default",
        )

    raise _unauthorized("Требуется авторизация (Authorization: Bearer <token>).")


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


def is_office_in_actor_scope(actor: ActorContext, office: PostOffice) -> bool:
    if actor.role in ("admin", "maintenance_service"):
        return True
    if actor.role in ("office_manager", "regional_manager"):
        if actor.region_id is not None:
            return office.region_id == actor.region_id
        if actor.office_id is not None:
            return office.id == actor.office_id
        return True
    if actor.role == "office_staff":
        if actor.office_id is not None:
            return office.id == actor.office_id
        if actor.region_id is not None:
            return office.region_id == actor.region_id
        return True
    return True


def assert_region_scope(actor: ActorContext, target_region_id: int | None) -> None:
    if actor.role in ("admin", "maintenance_service"):
        return
    if actor.role in ("office_manager", "regional_manager", "office_staff"):
        if actor.region_id is not None and target_region_id != actor.region_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Недостаточно прав для операций с объектами другого региона (УФПС).",
            )


def assert_office_scope(actor: ActorContext, office: PostOffice) -> None:
    if actor.role in ("admin", "maintenance_service"):
        return
    if not is_office_in_actor_scope(actor, office):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Недостаточно прав для операций с объектом вне вашей зоны ответственности.",
        )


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
