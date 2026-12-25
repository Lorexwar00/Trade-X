"""Raw request body limits for authenticated Strategy Lab writes."""

from __future__ import annotations

import json
from typing import Any, Awaitable, Callable

from app.auth_boundary import ASGIApp


STRATEGY_LAB_MAX_BODY_BYTES = 2_000_000
_STRATEGY_WRITE_PATH = "/api/v1/me/strategies"


def _is_limited_request(scope: dict[str, Any]) -> bool:
    path = scope.get("path", "")
    return (
        scope.get("type") == "http"
        and scope.get("method") == "POST"
        and (path == _STRATEGY_WRITE_PATH or path.startswith(_STRATEGY_WRITE_PATH + "/"))
    )


async def _send_too_large(
    scope: dict[str, Any],
    send: Callable[..., Awaitable[Any]],
) -> None:
    state = scope.get("state")
    request_id = state.get("request_id", "unavailable") if isinstance(state, dict) else "unavailable"
    body = json.dumps(
        {
            "error": {
                "code": "request_too_large",
                "message": "Il corpo della richiesta supera il limite consentito.",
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
            "status": 413,
            "headers": [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"cache-control", b"no-store"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class StrategyLabBodyLimitMiddleware:
    """Bound raw bytes before Starlette or FastAPI parses a strategy write."""

    def __init__(self, app: ASGIApp, maximum_bytes: int = STRATEGY_LAB_MAX_BODY_BYTES) -> None:
        if type(maximum_bytes) is not int or maximum_bytes < 0:
            raise ValueError("maximum_bytes must be a non-negative integer")
        self.app = app
        self.maximum_bytes = maximum_bytes

    async def __call__(
        self,
        scope: dict[str, Any],
        receive: Callable[..., Awaitable[Any]],
        send: Callable[..., Awaitable[Any]],
    ) -> None:
        if not _is_limited_request(scope):
            await self.app(scope, receive, send)
            return

        for name, value in scope.get("headers", []):
            if name.lower() == b"content-length":
                try:
                    if int(value) > self.maximum_bytes:
                        await _send_too_large(scope, send)
                        return
                except (TypeError, ValueError):
                    pass
                break

        body = bytearray()
        while True:
            message = await receive()
            if message.get("type") == "http.disconnect":
                return
            if message.get("type") != "http.request":
                continue
            chunk = message.get("body", b"")
            if not isinstance(chunk, bytes) or len(chunk) > self.maximum_bytes - len(body):
                await _send_too_large(scope, send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        request_body = bytes(body)
        del body
        replayed = False

        async def replay_receive() -> dict[str, Any]:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": request_body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)
