from __future__ import annotations

import os
import secrets
from functools import lru_cache
from pathlib import Path
from pydantic import BaseModel, field_validator

_EPHEMERAL_JWT_SECRET: str = secrets.token_urlsafe(32)

try:
    from pydantic_settings import BaseSettings, SettingsConfigDict  # type: ignore

    _HAS_PYDANTIC_SETTINGS = True
except ImportError:
    BaseSettings = BaseModel  # type: ignore[misc,assignment]
    SettingsConfigDict = dict  # type: ignore[misc,assignment]
    _HAS_PYDANTIC_SETTINGS = False


ALLOWED_LLM_PROVIDERS = {
    "local_fallback",
    "ollama",
    "gigachat",
    "deepseek",
    "openai_compatible",
}


def _load_dotenv_fallback() -> dict[str, str]:
    values: dict[str, str] = {}
    for candidate in (Path(".env"), Path("../.env")):
        if candidate.is_file():
            for raw_line in candidate.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                values.setdefault(k.strip(), v.strip().strip("'\""))
    return values


class Settings(BaseSettings):
    """Конфигурация сервиса из переменных окружения с безопасными локальными дефолтами."""

    if _HAS_PYDANTIC_SETTINGS:
        model_config = SettingsConfigDict(
            env_file=(".env", "../.env"),
            env_file_encoding="utf-8",
            extra="ignore",
        )

    APP_ENV: str = "development"
    DEMO_MODE: bool = True
    DATABASE_URL: str = "sqlite:///./energopassport.db"
    CORS_ORIGINS: str = (
        "http://localhost:3000,http://localhost:5173,"
        "http://127.0.0.1:3000,http://127.0.0.1:5173"
    )

    # Разрешённые в РФ и локальные ИИ-провайдеры (п. 2.1 AGENTS.md)
    LLM_PROVIDER: str = "local_fallback"

    # Локальная модель через Ollama
    OLLAMA_BASE_URL: str = "http://host.docker.internal:11434"
    OLLAMA_MODEL: str = "qwen2.5:7b"

    # GigaChat API (Сбер)
    GIGACHAT_AUTH_KEY: str = ""
    GIGACHAT_SCOPE: str = "GIGACHAT_API_PERS"
    GIGACHAT_MODEL: str = "GigaChat"
    GIGACHAT_VERIFY_SSL: bool = False
    GIGACHAT_OAUTH_URL: str = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
    GIGACHAT_API_URL: str = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"

    # OpenAI-совместимый шлюз для доступных в РФ моделей (DeepSeek / Qwen / Cloud.ru)
    OPENAI_COMPAT_BASE_URL: str = "https://api.deepseek.com/v1"
    OPENAI_COMPAT_API_KEY: str = ""
    OPENAI_COMPAT_MODEL: str = "deepseek-chat"

    # Ограничения безопасности загружаемых файлов и промптов
    MAX_UPLOAD_SIZE_MB: int = 10
    LLM_TIMEOUT_SECONDS: float = 20.0

    # Контур JWT и демо-учёток (секреты и пароли задаются только через .env / ENV)
    JWT_SECRET_KEY: str = ""
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 480
    DEMO_DEFAULT_PASSWORD: str = ""

    # Пороги антифрода (AF-1 и AF-2)
    ANTIFRAUD_CONSUMPTION_DROP_PCT: float = 30.0
    ANTIFRAUD_MEDIAN_UNDERSTATEMENT_RATIO: float = 0.35
    ANTIFRAUD_MIN_REPAIR_MINUTES: int = 15

    # Параметры генератора синтетических демо-данных при инициализации пустой БД
    SEED_OFFICE_COUNT: int = 30
    SEED_MONTHS: int = 12

    # Rate limiting (запросов в скользящем окне)
    RATE_LIMIT_AI_CHAT_REQUESTS: int = 20
    RATE_LIMIT_OCR_REQUESTS: int = 10
    RATE_LIMIT_WINDOW_SECONDS: int = 60

    @property
    def effective_jwt_secret(self) -> str:
        return self.JWT_SECRET_KEY.strip() or _EPHEMERAL_JWT_SECRET

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def _ensure_database_url(cls, value: str | None) -> str:
        if not value or not str(value).strip():
            return "sqlite:///./energopassport.db"
        return str(value).strip()

    @field_validator("LLM_PROVIDER", mode="before")
    @classmethod
    def _validate_llm_provider(cls, value: str | None) -> str:
        if not value:
            return "local_fallback"
        normalized = str(value).strip().lower()
        if normalized not in ALLOWED_LLM_PROVIDERS:
            return "local_fallback"
        return normalized

    @property
    def cors_origins_list(self) -> list[str]:
        origins = [item.strip() for item in self.CORS_ORIGINS.split(",") if item.strip()]
        return origins or ["*"]


@lru_cache
def get_settings() -> Settings:
    if _HAS_PYDANTIC_SETTINGS:
        return Settings()
    file_vals = _load_dotenv_fallback()
    merged: dict[str, str] = {}
    for field_name in Settings.model_fields:
        if field_name in os.environ:
            merged[field_name] = os.environ[field_name]
        elif field_name in file_vals:
            merged[field_name] = file_vals[field_name]
    return Settings(**merged)
