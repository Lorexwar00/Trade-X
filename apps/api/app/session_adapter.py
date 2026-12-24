"""Optional browser-session adapter. Production stays fail-closed until a trusted issuer is selected.

The trusted issuer must create auth_session.session_id_hash = SHA-256 of a random
32-byte session token and set __Host-tx_session with Secure, HttpOnly,
SameSite=Lax, Path=/ and no Domain. This module resolves that cookie through a
server-side verifier; it does not issue sessions or add a login flow.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import time
from typing import Any, Awaitable, Callable, Iterable
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from app.auth_boundary import ASGIApp, AuthenticatedPrincipal

SESSION_COOKIE_NAME = "__Host-tx_session"
CSRF_HEADER_NAME = b"x-csrf-token"
_CSRF_LIFETIME_SECONDS = 900
_CSRF_FUTURE_SKEW_SECONDS = 60
_MAX_COOKIE_HEADER_BYTES = 8192
_RESOLVER = Callable[[bytes], UUID | None]


def _requires_browser_session(path: str) -> bool:
    return (
        path == "/api/v1/me"
        or path.startswith("/api/v1/me/")
        or path in {"/api/v1/auth/session", "/api/v1/auth/logout"}
    )


def session_token_hash(raw_token: bytes) -> bytes:
    if not isinstance(raw_token, bytes) or len(raw_token) != 32:
        raise ValueError("Session tokens must contain exactly 32 random bytes.")
    return hashlib.sha256(raw_token).digest()


def session_cookie_value(raw_token: bytes) -> str:
    session_token_hash(raw_token)
    return base64.urlsafe_b64encode(raw_token).rstrip(b"=").decode("ascii")


def session_hash_from_scope(scope: dict[str, Any]) -> bytes | None:
    cookie_headers = [
        value for name, value in scope.get("headers", [])
        if name.lower() == b"cookie"
    ]
    if not cookie_headers:
        return None
    joined = b"; ".join(cookie_headers)
    if len(joined) > _MAX_COOKIE_HEADER_BYTES:
        return None
    try:
        cookie_text = joined.decode("ascii")
    except UnicodeDecodeError:
        return None

    values: list[str] = []
    for item in cookie_text.split(";"):
        name, separator, value = item.strip().partition("=")
        if name == SESSION_COOKIE_NAME:
            if not separator:
                return None
            values.append(value.strip())
    if len(values) != 1 or len(values[0]) != 43:
        return None
    encoded = values[0]
    try:
        raw_token = base64.b64decode(
            (encoded + "=").encode("ascii"), altchars=b"-_", validate=True,
        )
    except (binascii.Error, UnicodeEncodeError, ValueError):
        return None
    if len(raw_token) != 32 or session_cookie_value(raw_token) != encoded:
        return None
    return session_token_hash(raw_token)


def session_csrf_token(session_hash: bytes, key: bytes, issued_at: int | None = None) -> str:
    if not isinstance(session_hash, bytes) or len(session_hash) != 32:
        raise ValueError("CSRF tokens require a 32-byte session hash.")
    if not isinstance(key, bytes) or len(key) < 32:
        raise ValueError("The CSRF signing key must contain at least 32 bytes.")
    timestamp = int(time.time()) if issued_at is None else issued_at
    if timestamp < 0:
        raise ValueError("CSRF token timestamp must be non-negative.")
    message = b"tx-csrf-v1\n" + session_hash.hex().encode("ascii") + b"\n" + str(timestamp).encode("ascii")
    signature = hmac.new(key, message, hashlib.sha256).digest()
    encoded = base64.urlsafe_b64encode(signature).rstrip(b"=").decode("ascii")
    return f"v1.{timestamp}.{encoded}"


def _valid_csrf_token(token: str, session_hash: bytes, key: bytes, now: int) -> bool:
    if len(token) > 128:
        return False
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != "v1" or not parts[1].isascii() or not parts[1].isdigit():
        return False
    try:
        issued_at = int(parts[1])
        actual = base64.b64decode(
            (parts[2] + "=").encode("ascii"), altchars=b"-_", validate=True,
        )
    except (ValueError, UnicodeEncodeError, binascii.Error):
        return False
    if len(actual) != 32 or now - issued_at > _CSRF_LIFETIME_SECONDS:
        return False
    canonical_actual = base64.urlsafe_b64encode(actual).rstrip(b"=").decode("ascii")
    if canonical_actual != parts[2]:
        return False
    if issued_at > now + _CSRF_FUTURE_SKEW_SECONDS:
        return False
    expected = session_csrf_token(session_hash, key, issued_at).split(".", 2)[2]
    return hmac.compare_digest(canonical_actual, expected)


def _header_values(scope: dict[str, Any], wanted: bytes) -> list[bytes]:
    return [
        value for name, value in scope.get("headers", [])
        if name.lower() == wanted
    ]


def _is_exact_origin(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        return (
            (parsed.scheme == "https" or (
                parsed.scheme == "http"
                and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
            ))
            and bool(parsed.netloc)
            and parsed.username is None
            and parsed.password is None
            and parsed.path == ""
            and parsed.query == ""
            and parsed.fragment == ""
            and value == f"{parsed.scheme}://{parsed.netloc}"
            and "*" not in value
        )
    except ValueError:
        return False


async def _send_failure(send: Callable[..., Awaitable[Any]], status: int, code: str) -> None:
    request_id = str(uuid4())
    message = (
        "Il servizio di sessione non è disponibile."
        if status == 503 else "La richiesta non è autorizzata."
    )
    body = json.dumps(
        {
            "error": {
                "code": code,
                "message": message,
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
            "status": status,
            "headers": [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"cache-control", b"no-store"),
                (b"x-request-id", request_id.encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def _private_response_send(
    send: Callable[..., Awaitable[Any]], csrf_token: str | None,
) -> Callable[..., Awaitable[Any]]:
    async def send_private(message: dict[str, Any]) -> None:
        if message.get("type") == "http.response.start":
            headers = [
                (name, value)
                for name, value in message.get("headers", [])
                if name.lower() not in {b"cache-control", b"x-csrf-token"}
            ]
            headers.append((b"cache-control", b"no-store"))
            if csrf_token is not None:
                headers.append((b"x-csrf-token", csrf_token.encode("ascii")))
            message = {**message, "headers": headers}
        await send(message)

    return send_private


class TrustedSessionMiddleware:
    """Opt-in verifier for opaque cookies; never trusts request identity claims.

    The deployment must set public_origin from trusted configuration and enforce the
    corresponding Host at its ingress. This middleware ignores Forwarded and
    X-Forwarded-* headers; the app does not infer its public origin from clients.
    """

    def __init__(
        self,
        app: ASGIApp,
        resolve_owner: _RESOLVER,
        *,
        csrf_hmac_key: bytes | None,
        public_origin: str,
        trusted_origins: Iterable[str],
    ) -> None:
        origins = frozenset(trusted_origins)
        if any(not _is_exact_origin(origin) for origin in origins):
            raise ValueError("Trusted origins must be exact HTTP(S) origins without paths or wildcards.")
        if not _is_exact_origin(public_origin) or public_origin not in origins:
            raise ValueError("The configured public origin must be an exact trusted origin.")
        if csrf_hmac_key is not None and (
            not isinstance(csrf_hmac_key, bytes) or len(csrf_hmac_key) < 32
        ):
            raise ValueError("The CSRF signing key must contain at least 32 bytes.")
        self.app = app
        self.resolve_owner = resolve_owner
        self.csrf_hmac_key = csrf_hmac_key
        self.public_origin = public_origin
        self.trusted_origins = origins

    async def __call__(
        self,
        scope: dict[str, Any],
        receive: Callable[..., Awaitable[Any]],
        send: Callable[..., Awaitable[Any]],
    ) -> None:
        if scope.get("type") != "http" or not _requires_browser_session(scope.get("path", "")):
            await self.app(scope, receive, send)
            return

        state = scope.setdefault("state", {})
        if not isinstance(state, dict):
            await _send_failure(send, 503, "dependency_unavailable")
            return
        # Ignore any pre-populated marker. Only this verified cookie path can set it.
        state.pop("tx_authenticated_principal", None)
        state.pop("tx_csrf_verified", None)

        host_values = _header_values(scope, b"host")
        try:
            expected_host = urlsplit(self.public_origin).netloc.encode("ascii").lower()
            request_host = host_values[0].decode("ascii").lower() if len(host_values) == 1 else None
        except (UnicodeEncodeError, UnicodeDecodeError):
            request_host = None
            expected_host = b""
        if request_host is None or request_host.encode("ascii") != expected_host:
            await _send_failure(send, 403, "csrf_failed")
            return

        session_hash = session_hash_from_scope(scope)
        if session_hash is None:
            await self.app(scope, receive, send)
            return
        try:
            owner_id = await asyncio.to_thread(self.resolve_owner, session_hash)
        except Exception:
            await _send_failure(send, 503, "dependency_unavailable")
            return
        if owner_id is None:
            await self.app(scope, receive, send)
            return
        if not isinstance(owner_id, UUID):
            await _send_failure(send, 503, "dependency_unavailable")
            return

        state["tx_authenticated_principal"] = AuthenticatedPrincipal(
            owner_id=owner_id,
            session_hash=session_hash,
        )

        method = scope.get("method", "GET").upper()
        if method not in {"GET", "HEAD", "OPTIONS"} and (
            not self.trusted_origins or self.csrf_hmac_key is None
        ):
            await _send_failure(send, 503, "dependency_unavailable")
            return

        origin_values = _header_values(scope, b"origin")
        fetch_site_values = _header_values(scope, b"sec-fetch-site")
        if len(origin_values) > 1 or len(fetch_site_values) > 1:
            await _send_failure(send, 403, "csrf_failed")
            return
        origin: str | None = None
        if origin_values:
            try:
                origin = origin_values[0].decode("ascii")
            except UnicodeDecodeError:
                await _send_failure(send, 403, "csrf_failed")
                return
            if origin != self.public_origin or origin not in self.trusted_origins:
                await _send_failure(send, 403, "csrf_failed")
                return
        if fetch_site_values and fetch_site_values[0].lower() != b"same-origin":
            await _send_failure(send, 403, "csrf_failed")
            return

        if method not in {"GET", "HEAD", "OPTIONS"}:
            if origin is None:
                await _send_failure(send, 403, "csrf_failed")
                return
            csrf_values = _header_values(scope, CSRF_HEADER_NAME)
            if len(csrf_values) != 1:
                await _send_failure(send, 403, "csrf_failed")
                return
            try:
                csrf_value = csrf_values[0].decode("ascii")
            except UnicodeDecodeError:
                await _send_failure(send, 403, "csrf_failed")
                return
            if not _valid_csrf_token(
                csrf_value, session_hash, self.csrf_hmac_key, int(time.time()),
            ):
                await _send_failure(send, 403, "csrf_failed")
                return
            state["tx_csrf_verified"] = True

        csrf_response = (
            session_csrf_token(session_hash, self.csrf_hmac_key)
            if self.csrf_hmac_key is not None else None
        )
        await self.app(scope, receive, _private_response_send(send, csrf_response))
