from __future__ import annotations

import math
import threading
import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, Request, status

from app.config import get_settings
from app.rbac import ActorContext, get_current_actor, require_roles


class SlidingWindowRateLimiter:
    """Потокобезопасный ограничитель частоты запросов (sliding window)."""

    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check_and_consume(self, key: str, max_requests: int, window_seconds: int) -> None:
        limit = max(1, int(max_requests))
        window = max(1, int(window_seconds))
        now = time.monotonic()
        cutoff = now - window

        with self._lock:
            bucket = self._buckets[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= limit:
                retry_after = max(1, math.ceil(bucket[0] + window - now))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=(
                        f"Превышен лимит запросов ({limit} за {window} с). "
                        f"Повторите через {retry_after} с."
                    ),
                    headers={"Retry-After": str(retry_after)},
                )

            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


rate_limiter = SlidingWindowRateLimiter()


def _client_key(request: Request, actor: ActorContext, route_key: str) -> str:
    client_ip = request.client.host if request.client else "127.0.0.1"
    return f"{route_key}:{actor.username}:{actor.role}:{client_ip}"


def rate_limit_ai_chat(
    request: Request,
    actor: ActorContext = Depends(get_current_actor),
) -> ActorContext:
    settings = get_settings()
    rate_limiter.check_and_consume(
        key=_client_key(request, actor, "ai_chat"),
        max_requests=settings.RATE_LIMIT_AI_CHAT_REQUESTS,
        window_seconds=settings.RATE_LIMIT_WINDOW_SECONDS,
    )
    return actor


def rate_limit_ocr(
    request: Request,
    actor: ActorContext = Depends(
        require_roles("office_staff", "office_manager", "regional_manager", "admin")
    ),
) -> ActorContext:
    settings = get_settings()
    rate_limiter.check_and_consume(
        key=_client_key(request, actor, "readings_ocr"),
        max_requests=settings.RATE_LIMIT_OCR_REQUESTS,
        window_seconds=settings.RATE_LIMIT_WINDOW_SECONDS,
    )
    return actor
