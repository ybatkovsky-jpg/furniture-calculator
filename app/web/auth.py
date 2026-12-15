"""Аутентификация веб-менеджера и владелец заказа (SEC-01, SEC-02).

До этого модуля владелец заказа брался из заголовка `X-Client-Id`, который
задавал сам клиент: любой мог назваться чужим менеджером и перезаписать
заказ. Теперь:

* личность определяется токеном (`X-Manager-Token`/`Bearer`) или подписанной
  сессионной cookie `fc_manager`;
* `X-Client-Id` не используется вообще;
* в локальном режиме (токены не заданы и `ENV != prod`) identity — `local`;
* в `ENV=prod` пустой реестр менеджеров запрещён на старте.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response

from app.config import settings

COOKIE_NAME = "fc_manager"
HEADER_NAME = "X-Manager-Token"


@dataclass(frozen=True)
class ManagerIdentity:
    """Аутентифицированный менеджер. `id` — владелец заказов."""

    id: str
    role: str = "manager"


def _secret() -> bytes:
    configured = (settings.web_session_secret or "").strip()
    if configured:
        return configured.encode("utf-8")
    material = (
        f"fc-session:{settings.web_manager_token}:{settings.web_managers}"
    )
    return hashlib.sha256(material.encode("utf-8")).digest()


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def issue_session(identity: ManagerIdentity, *, now: int | None = None) -> str:
    """Подписанная cookie: payload.signature (HMAC-SHA256)."""
    issued = int(now if now is not None else time.time())
    payload = {"sub": identity.id, "exp": issued + settings.web_session_ttl_hours * 3600}
    body = _b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(_secret(), body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def verify_session(cookie: str, *, now: int | None = None) -> str | None:
    """Проверить подпись и срок; вернуть identity или None."""
    if not cookie or "." not in cookie:
        return None
    body, signature = cookie.rsplit(".", 1)
    expected = hmac.new(_secret(), body.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        payload = json.loads(_b64decode(body))
    except (ValueError, json.JSONDecodeError):
        return None
    if int(payload.get("exp") or 0) <= int(now if now is not None else time.time()):
        return None
    identity = str(payload.get("sub") or "").strip()
    return identity or None


def identity_for_token(token: str) -> ManagerIdentity | None:
    """Найти менеджера по токену (constant-time сравнение)."""
    supplied = (token or "").strip()
    if not supplied:
        return None
    for identity, expected in settings.technologist_tokens.items():
        if hmac.compare_digest(supplied, expected):
            return ManagerIdentity(identity, role="technologist")
    for identity, expected in settings.manager_tokens.items():
        if hmac.compare_digest(supplied, expected):
            return ManagerIdentity(identity)
    return None


def resolve_manager(request: Request) -> ManagerIdentity | None:
    """Личность из заголовка, cookie или локального режима."""
    header_token = request.headers.get(HEADER_NAME, "")
    if not header_token:
        authorization = request.headers.get("Authorization", "")
        if authorization.lower().startswith("bearer "):
            header_token = authorization[7:].strip()
    if header_token:
        return identity_for_token(header_token)

    cookie = request.cookies.get(COOKIE_NAME, "")
    if cookie:
        identity = verify_session(cookie)
        if identity:
            if identity in settings.technologist_tokens:
                return ManagerIdentity(identity, role="technologist")
            known = settings.manager_tokens
            if not known or identity in known:
                return ManagerIdentity(identity)
        return None

    if not settings.manager_tokens and not settings.is_production:
        return ManagerIdentity("local")
    return None


def require_manager(request: Request) -> ManagerIdentity:
    manager = getattr(request.state, "manager", None)
    if manager is None:
        raise HTTPException(401, "Нужна аутентификация менеджера")
    return manager


def session_response(identity: ManagerIdentity) -> JSONResponse:
    response = JSONResponse({"manager": identity.id, "role": identity.role})
    response.set_cookie(
        COOKIE_NAME,
        issue_session(identity),
        max_age=settings.web_session_ttl_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path="/",
    )
    return response


def clear_session_response() -> Response:
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


def validate_web_startup() -> None:
    """Fail-closed: в prod веб без реестра менеджеров не запускается."""
    if settings.is_production and not settings.manager_tokens:
        raise RuntimeError(
            "ENV=prod, но WEB_MANAGERS/WEB_MANAGER_TOKEN пуст. Веб-интерфейс "
            "не запускается без токена менеджера: иначе утверждение смет и "
            "запись заказов открыты всем."
        )
