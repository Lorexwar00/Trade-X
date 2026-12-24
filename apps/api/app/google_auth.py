"""Single-account Google OIDC login and opaque Trade-X session lifecycle.

The public browser talks to these endpoints only through the same-origin web
proxy. No request parameter, forwarded identity, or provider email chooses an
owner: Google verifies the ID token, the exact configured email is allowlisted,
and PostgreSQL permanently binds the first accepted Google subject.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from app import database
from app.auth_boundary import get_authenticated_principal
from app.session_adapter import (
    SESSION_COOKIE_NAME,
    session_cookie_value,
    session_token_hash,
)

GOOGLE_ISSUER = "https://accounts.google.com"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_CERT_ENDPOINT = "https://www.googleapis.com/oauth2/v1/certs"
GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
OAUTH_STATE_COOKIE = "__Host-tx_oauth"
OAUTH_STATE_TTL_SECONDS = 600
SESSION_TTL_SECONDS = 12 * 60 * 60
CALLBACK_PATH = "/api/auth/google/callback"
_COOKIE_LIMIT = 8192
_SUBJECT_RE = re.compile(r"^[A-Za-z0-9._:-]{1,512}$")
_EMAIL_RE = re.compile(r"^[^\s@]{1,254}@[^\s@]{1,254}$")


class OAuthConfigurationError(RuntimeError):
    pass


class OAuthFlowError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class GoogleSettings:
    client_id: str
    client_secret: str
    allowed_email: str
    public_origin: str
    state_hmac_key: bytes
    allowed_subject: str | None

    @property
    def redirect_uri(self) -> str:
        return self.public_origin + CALLBACK_PATH


def _configured_key(name: str, *, required: bool = True) -> bytes | None:
    raw = os.environ.get(name)
    if not raw:
        if required:
            raise OAuthConfigurationError(f"{name} is not configured")
        return None
    if not re.fullmatch(r"[0-9a-fA-F]{64}", raw):
        raise OAuthConfigurationError(f"{name} must be 32 bytes encoded as 64 hex characters")
    return bytes.fromhex(raw)


def _exact_https_origin(raw: str) -> bool:
    try:
        parsed = urlsplit(raw)
        return bool(
            parsed.scheme == "https"
            and parsed.netloc
            and parsed.hostname
            and parsed.username is None
            and parsed.password is None
            and parsed.path == ""
            and parsed.query == ""
            and parsed.fragment == ""
            and raw == f"https://{parsed.netloc}"
            and "*" not in raw
        )
    except ValueError:
        return False


def google_settings() -> GoogleSettings:
    """Load complete server-only configuration or fail closed."""
    client_id = os.environ.get("TX_GOOGLE_CLIENT_ID", "")
    client_secret = os.environ.get("TX_GOOGLE_CLIENT_SECRET", "")
    allowed_email = os.environ.get("TX_GOOGLE_ALLOWED_EMAIL", "").strip().lower()
    public_origin = os.environ.get("TX_PUBLIC_ORIGIN", "")
    if not client_id or len(client_id) > 1024 or any(ch.isspace() for ch in client_id):
        raise OAuthConfigurationError("TX_GOOGLE_CLIENT_ID is not configured")
    if not client_secret or len(client_secret) > 4096:
        raise OAuthConfigurationError("TX_GOOGLE_CLIENT_SECRET is not configured")
    if not _EMAIL_RE.fullmatch(allowed_email):
        raise OAuthConfigurationError("TX_GOOGLE_ALLOWED_EMAIL is not a valid single email")
    if not _exact_https_origin(public_origin):
        raise OAuthConfigurationError("TX_PUBLIC_ORIGIN must be the exact public HTTPS web origin")
    subject = os.environ.get("TX_GOOGLE_ALLOWED_SUB", "").strip() or None
    if subject is not None and not _SUBJECT_RE.fullmatch(subject):
        raise OAuthConfigurationError("TX_GOOGLE_ALLOWED_SUB is invalid")
    state_key = _configured_key("TX_OIDC_STATE_HMAC_KEY_HEX")
    assert state_key is not None
    return GoogleSettings(
        client_id=client_id,
        client_secret=client_secret,
        allowed_email=allowed_email,
        public_origin=public_origin,
        state_hmac_key=state_key,
        allowed_subject=subject,
    )


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str, *, max_bytes: int = 4096) -> bytes:
    if not value or len(value) > max_bytes * 2 or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError("invalid base64url")
    decoded = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    if _b64url(decoded) != value or len(decoded) > max_bytes:
        raise ValueError("non-canonical base64url")
    return decoded


def _state_cookie_value(
    settings: GoogleSettings,
    *,
    state: str,
    nonce: str,
    verifier: str,
    issued_at: int,
) -> str:
    payload = json.dumps(
        {"v": 1, "state": state, "nonce": nonce, "verifier": verifier, "iat": issued_at},
        separators=(",", ":"), sort_keys=True,
    ).encode("utf-8")
    encoded = _b64url(payload)
    signature = hmac.new(settings.state_hmac_key, b"tx-google-state-v1\n" + encoded.encode("ascii"), hashlib.sha256).digest()
    return encoded + "." + _b64url(signature)


def _read_state_cookie(settings: GoogleSettings, value: str, *, expected_state: str, now: int | None = None) -> dict[str, Any]:
    if len(value) > 2048 or value.count(".") != 1:
        raise OAuthFlowError("invalid OAuth state")
    encoded, signature_text = value.split(".", 1)
    try:
        signature = _b64url_decode(signature_text, max_bytes=32)
        expected = hmac.new(settings.state_hmac_key, b"tx-google-state-v1\n" + encoded.encode("ascii"), hashlib.sha256).digest()
        if len(signature) != 32 or not hmac.compare_digest(signature, expected):
            raise OAuthFlowError("invalid OAuth state")
        payload = json.loads(_b64url_decode(encoded, max_bytes=1024).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError, binascii.Error):
        raise OAuthFlowError("invalid OAuth state") from None
    if not isinstance(payload, dict) or set(payload) != {"v", "state", "nonce", "verifier", "iat"} or payload.get("v") != 1:
        raise OAuthFlowError("invalid OAuth state")
    current = int(time.time()) if now is None else now
    issued_at = payload.get("iat")
    state = payload.get("state")
    nonce = payload.get("nonce")
    verifier = payload.get("verifier")
    if (
        not isinstance(issued_at, int) or isinstance(issued_at, bool)
        or issued_at < current - OAUTH_STATE_TTL_SECONDS
        or issued_at > current + 60
        or not isinstance(state, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", state)
        or not isinstance(nonce, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", nonce)
        or not isinstance(verifier, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", verifier)
        or not isinstance(expected_state, str)
        or not hmac.compare_digest(state, expected_state)
    ):
        raise OAuthFlowError("invalid OAuth state")
    return payload


def _cookie_values(request: Request, wanted: str) -> list[str]:
    raw_headers = [
        value for name, value in request.scope.get("headers", [])
        if name.lower() == b"cookie"
    ]
    joined = b"; ".join(raw_headers)
    if len(joined) > _COOKIE_LIMIT:
        return []
    try:
        text = joined.decode("ascii")
    except UnicodeDecodeError:
        return []
    values: list[str] = []
    for pair in text.split(";"):
        name, sep, value = pair.strip().partition("=")
        if name == wanted:
            if not sep:
                return []
            values.append(value.strip())
    return values


def _one_query_value(request: Request, name: str, *, max_length: int) -> str:
    values = request.query_params.getlist(name)
    if len(values) != 1 or not values[0] or len(values[0]) > max_length:
        raise OAuthFlowError("invalid OAuth callback")
    return values[0]


def _cookie_header(name: str, value: str, *, max_age: int) -> str:
    if not re.fullmatch(r"__[A-Za-z0-9_-]+", name) or not value or any(ch in value for ch in ";,\r\n"):
        raise ValueError("invalid cookie")
    return f"{name}={value}; Path=/; Max-Age={max_age}; Secure; HttpOnly; SameSite=Lax"


def _clear_cookie_header(name: str) -> str:
    return f"{name}=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Lax"


def _no_store(response: Response) -> Response:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return response


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _google_cert_request(url, method='GET', **kwargs):
    if url != GOOGLE_CERT_ENDPOINT or method.upper() != 'GET':
        raise OAuthFlowError('unexpected certificate endpoint')
    req = urllib.request.Request(url,method='GET',headers={'Accept':'application/json'})
    with urllib.request.build_opener(_NoRedirect()).open(req, timeout=8) as response:
        data=response.read(65537)
        if response.status != 200 or len(data)>65536:
            raise OAuthFlowError('certificate response invalid')
        return SimpleNamespace(status=response.status,data=data,headers=response.headers)


def _exchange_code(code: str, verifier: str, settings: GoogleSettings) -> dict[str, Any]:
    body = urllib.parse.urlencode({
        "code": code,
        "client_id": settings.client_id,
        "client_secret": settings.client_secret,
        "redirect_uri": settings.redirect_uri,
        "grant_type": "authorization_code",
        "code_verifier": verifier,
    }).encode("ascii")
    req = urllib.request.Request(
        GOOGLE_TOKEN_ENDPOINT,
        data=body,
        headers={"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.build_opener(_NoRedirect()).open(req, timeout=8) as response:
            if response.status != 200:
                raise OAuthFlowError("Google token exchange failed")
            raw = response.read(32_769)
            if len(raw) > 32_768:
                raise OAuthFlowError("Google token response too large")
    except (urllib.error.URLError, TimeoutError, OSError):
        raise OAuthFlowError("Google token exchange unavailable") from None
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise OAuthFlowError("invalid Google token response") from None
    if not isinstance(payload, dict) or not isinstance(payload.get("id_token"), str):
        raise OAuthFlowError("Google did not return an ID token")
    return payload


def _verified_google_claims(token: str, settings: GoogleSettings) -> dict[str, Any]:
    # Google's maintained verifier validates RS256 signature, issuer, audience,
    # expiry and issued-at against Google's HTTPS certificate endpoint.
    from google.oauth2 import id_token

    try:
        claims = id_token.verify_oauth2_token(
            token,
            _google_cert_request,
            audience=settings.client_id,
            clock_skew_in_seconds=60,
        )
    except Exception:
        raise OAuthFlowError("Google identity token is invalid") from None
    if not isinstance(claims, dict):
        raise OAuthFlowError("Google identity token is invalid")
    issuer = claims.get("iss")
    subject = claims.get("sub")
    email = claims.get("email")
    if (
        issuer not in {"https://accounts.google.com", "accounts.google.com"}
        or not isinstance(subject, str) or not _SUBJECT_RE.fullmatch(subject)
        or not isinstance(email, str) or email.strip().lower() != settings.allowed_email
        or claims.get("email_verified") is not True
        or not isinstance(claims.get("nonce"), str)
    ):
        raise OAuthFlowError("Google account is not allowlisted")
    if settings.allowed_subject is not None and not hmac.compare_digest(subject, settings.allowed_subject):
        raise OAuthFlowError("Google account is not allowlisted")
    # Do not accept a mismatched authorized party when Google returns multiple audiences.
    audience = claims.get("aud")
    authorized_party = claims.get("azp")
    if (
        (isinstance(audience, str) and audience != settings.client_id)
        or (isinstance(audience, list) and (settings.client_id not in audience or (len(audience) > 1 and authorized_party != settings.client_id)))
        or (not isinstance(audience, (str, list)))
        or (authorized_party is not None and authorized_party != settings.client_id)
    ):
        raise OAuthFlowError("Google account is not allowlisted")
    return claims


def _auth_error(status: int, code: str, message: str) -> JSONResponse:
    response = JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "field_errors": []}},
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )
    return response


router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])


@router.get("/google/start", include_in_schema=False)
async def google_start() -> Response:
    try:
        settings = google_settings()
    except OAuthConfigurationError:
        return _auth_error(503, "auth_not_configured", "Accesso non configurato.")
    state = _b64url(secrets.token_bytes(32))
    nonce = _b64url(secrets.token_bytes(32))
    verifier = _b64url(secrets.token_bytes(32))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    issued_at = int(time.time())
    signed_state = _state_cookie_value(
        settings, state=state, nonce=nonce, verifier=verifier, issued_at=issued_at,
    )
    url = GOOGLE_AUTH_ENDPOINT + "?" + urllib.parse.urlencode({
        "client_id": settings.client_id,
        "redirect_uri": settings.redirect_uri,
        "response_type": "code",
        "scope": "openid email",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    })
    response = JSONResponse({"authorization_url": url}, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})
    response.headers.append("Set-Cookie", _cookie_header(OAUTH_STATE_COOKIE, signed_state, max_age=OAUTH_STATE_TTL_SECONDS))
    return response


@router.get("/google/callback", include_in_schema=False)
async def google_callback(request: Request) -> Response:
    try:
        settings = google_settings()
        code = _one_query_value(request, "code", max_length=4096)
        state = _one_query_value(request, "state", max_length=256)
        cookies = _cookie_values(request, OAUTH_STATE_COOKIE)
        if len(cookies) != 1:
            raise OAuthFlowError("invalid OAuth state")
        state_payload = _read_state_cookie(settings, cookies[0], expected_state=state)
        token_payload = await asyncio.to_thread(_exchange_code, code, state_payload["verifier"], settings)
        claims = await asyncio.to_thread(_verified_google_claims, token_payload["id_token"], settings)
        if not hmac.compare_digest(claims["nonce"], state_payload["nonce"]):
            raise OAuthFlowError("invalid OAuth nonce")
        raw_token = secrets.token_bytes(32)
        now = datetime.now(timezone.utc)
        expiry = now + timedelta(seconds=SESSION_TTL_SECONDS)
        owner_id = await asyncio.to_thread(
            database.issue_google_session,
            session_token_hash(raw_token),
            claims["sub"],
            now,
            expiry,
        )
        if owner_id is None:
            raise OAuthFlowError("Google account is not allowed")
        response = RedirectResponse("/strategy-lab", status_code=303)
        response.headers.append("Set-Cookie", _clear_cookie_header(OAUTH_STATE_COOKIE))
        response.headers.append(
            "Set-Cookie",
            _cookie_header(SESSION_COOKIE_NAME, session_cookie_value(raw_token), max_age=SESSION_TTL_SECONDS),
        )
        return _no_store(response)
    except OAuthConfigurationError:
        response = _auth_error(503, "auth_not_configured", "Accesso non configurato.")
    except (OAuthFlowError, database.StoreUnauthenticated):
        response = _auth_error(401, "oauth_failed", "Accesso Google non completato o account non autorizzato.")
    except Exception:
        # DB/provider outages must not expose internal detail or mint a local session.
        response = _auth_error(503, "auth_unavailable", "Accesso temporaneamente non disponibile.")
    response.headers.append("Set-Cookie", _clear_cookie_header(OAUTH_STATE_COOKIE))
    return response


@router.get("/session", include_in_schema=False)
async def auth_session(request: Request) -> Response:
    if get_authenticated_principal(request.scope) is None:
        return _auth_error(401, "unauthenticated", "Accedi per continuare.")
    return _no_store(JSONResponse({"authenticated": True}))


@router.post("/logout", include_in_schema=False)
async def logout(request: Request) -> Response:
    principal = get_authenticated_principal(request.scope)
    if principal is None or request.scope.get("state", {}).get("tx_csrf_verified") is not True:
        return _auth_error(401, "unauthenticated", "Accedi per continuare.")
    try:
        await asyncio.to_thread(database.revoke_google_session, principal)
    except Exception:
        return _auth_error(503, "auth_unavailable", "Disconnessione temporaneamente non disponibile.")
    response = Response(status_code=204, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})
    response.headers.append("Set-Cookie", _clear_cookie_header(SESSION_COOKIE_NAME))
    return response

