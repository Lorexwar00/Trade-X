"""In-process authentication boundary for owner-scoped API routes.

No HTTP header, cookie, URL, or request body is trusted by this module. A
future approved session adapter must attach an AuthenticatedPrincipal to the
ASGI scope only after validating the server-side session. Until that adapter
exists, /api/v1/me/* always fails closed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from uuid import UUID, uuid4
from typing import Any, Awaitable, Callable, Iterable, Mapping


@dataclass(frozen=True, slots=True)
class AuthenticatedPrincipal:
    """Verified internal identity and opaque DB session reference.

    The hash is set only by trusted server middleware after session validation;
    no request header, cookie text, URL, or body is converted to this type.
    """

    owner_id: UUID
    session_hash: bytes

    def __post_init__(self) -> None:
        if not isinstance(self.session_hash, bytes) or len(self.session_hash) != 32:
            raise ValueError("A verified principal requires a 32-byte session hash.")


ASGIApp = Callable[[dict[str, Any], Callable[..., Awaitable[Any]], Callable[..., Awaitable[Any]]], Awaitable[None]]


def _is_owner_scoped_path(path: str) -> bool:
    return path == "/api/v1/me" or path.startswith("/api/v1/me/")


def get_authenticated_principal(scope: dict[str, Any]) -> AuthenticatedPrincipal | None:
    state = scope.get("state")
    if not isinstance(state, dict):
        return None
    principal = state.get("tx_authenticated_principal")
    return principal if isinstance(principal, AuthenticatedPrincipal) else None


def sanitized_validation_errors(errors: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    """Return safe field locations only; never reflect rejected values or input."""
    allowed_fields = {"ui_language", "format_locale", "timezone_iana", "profile_display_currency"}
    result: list[dict[str, str]] = []
    for error in errors:
        location = error.get("loc", ())
        parts = [str(part) for part in location if str(part) not in {"body", "query", "path", "header"}]
        safe_path = parts[0] if parts and parts[0] in allowed_fields else "$"
        result.append(
            {
                "path": safe_path,
                "code": "invalid_value",
                "message": "Valore non valido.",
            }
        )
    return result


_REQUEST_ID_HEADER = b"x-request-id"


def _with_request_id_header(send: Callable[..., Awaitable[Any]], request_id: str) -> Callable[..., Awaitable[Any]]:
    """Wrap send so every HTTP response start carries exactly one X-Request-ID."""

    encoded = request_id.encode("ascii")

    async def send_with_request_id(message: dict[str, Any]) -> None:
        if message.get("type") == "http.response.start":
            headers = [
                (name, value)
                for name, value in message.get("headers", [])
                if name.lower() != _REQUEST_ID_HEADER
            ]
            headers.append((_REQUEST_ID_HEADER, encoded))
            message = {**message, "headers": headers}
        await send(message)

    return send_with_request_id


class FailClosedMeMiddleware:
    """Reject owner-scoped HTTP requests unless trusted middleware set identity."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Callable[..., Awaitable[Any]], send: Callable[..., Awaitable[Any]]) -> None:
        if scope.get("type") == "http":
            # Always a fresh server-generated UUID; never derived from client input.
            request_id = str(uuid4())
            state = scope.setdefault("state", {})
            if isinstance(state, dict):
                state["request_id"] = request_id
            send = _with_request_id_header(send, request_id)

            if _is_owner_scoped_path(scope.get("path", "")) and get_authenticated_principal(scope) is None:
                body = json.dumps(
                    {
                        "error": {
                            "code": "unauthenticated",
                            "message": "È richiesta una sessione valida.",
                            "field_errors": [],
                            "request_id": request_id,
                        }
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode("utf-8")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [
                            (b"content-type", b"application/json; charset=utf-8"),
                            (b"content-length", str(len(body)).encode("ascii")),
                            (b"cache-control", b"no-store"),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return

        await self.app(scope, receive, send)
