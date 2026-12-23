"""Minimal ASGI client with test-only trusted-principal injection."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.parse import urlsplit

from app.auth_boundary import AuthenticatedPrincipal


def request(
    app: Any,
    method: str,
    path: str,
    *,
    principal: AuthenticatedPrincipal | None = None,
    headers: dict[str, str] | None = None,
    body: bytes = b"",
) -> tuple[int, dict[str, str], bytes]:
    async def run() -> tuple[int, dict[str, str], bytes]:
        response_messages: list[dict[str, Any]] = []
        sent_body = False
        url = urlsplit(path)
        request_headers = []
        for name, value in (headers or {}).items():
            request_headers.append((name.lower().encode("ascii"), value.encode("latin-1")))
        if not any(name == b"host" for name, _ in request_headers):
            request_headers.insert(0, (b"host", b"testserver"))
        if body and not any(name == b"content-length" for name, _ in request_headers):
            request_headers.append((b"content-length", str(len(body)).encode("ascii")))

        scope: dict[str, Any] = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": url.path,
            "raw_path": url.path.encode("ascii"),
            "query_string": url.query.encode("ascii"),
            "root_path": "",
            "headers": request_headers,
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
            "state": {},
        }

        async def receive() -> dict[str, Any]:
            nonlocal sent_body
            if sent_body:
                return {"type": "http.disconnect"}
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message: dict[str, Any]) -> None:
            response_messages.append(message)

        if principal is None:
            await app(scope, receive, send)
        else:
            async def trusted_test_wrapper(inner_scope, inner_receive, inner_send):
                inner_scope.setdefault("state", {})["tx_authenticated_principal"] = principal
                await app(inner_scope, inner_receive, inner_send)

            await trusted_test_wrapper(scope, receive, send)

        start = next(message for message in response_messages if message["type"] == "http.response.start")
        chunks = [message.get("body", b"") for message in response_messages if message["type"] == "http.response.body"]
        decoded_headers = {key.decode("latin-1"): value.decode("latin-1") for key, value in start["headers"]}
        return start["status"], decoded_headers, b"".join(chunks)

    return asyncio.run(run())


def response_json(body: bytes) -> dict[str, Any]:
    return json.loads(body.decode("utf-8"))
