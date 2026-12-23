"""Signed, owner- and page-size-bound opaque cursor tokens."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from uuid import UUID


# Matches the Cursor query parameter (maxLength 2048) in docs/openapi-v1-candidate.yaml.
MAX_CURSOR_LENGTH = 2048


class InvalidCursor(ValueError):
    pass


class CursorKeyUnavailable(RuntimeError):
    pass


def _key() -> bytes:
    raw = os.environ.get("TX_CURSOR_HMAC_KEY", "")
    try:
        key = bytes.fromhex(raw)
    except ValueError:
        raise CursorKeyUnavailable from None
    if len(key) < 32:
        raise CursorKeyUnavailable
    return key


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    if not value or len(value) > MAX_CURSOR_LENGTH or any(char not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-" for char in value):
        raise InvalidCursor
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except Exception:
        raise InvalidCursor from None


def encode_account_cursor(owner_id: UUID, created_at: datetime, account_id: UUID, limit: int) -> str:
    key = _key()
    if created_at.tzinfo is None or created_at.utcoffset() is None:
        raise ValueError("cursor timestamp must be timezone-aware")
    payload = {
        "v": 1,
        "owner": str(owner_id),
        "created_at": created_at.astimezone(timezone.utc).isoformat(timespec="microseconds"),
        "id": str(account_id),
        "limit": limit,
        "sort": "created_at_desc_id_desc",
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    signature = hmac.new(key, raw, hashlib.sha256).digest()
    return f"{_b64encode(raw)}.{_b64encode(signature)}"


def decode_account_cursor(token: str, owner_id: UUID, limit: int) -> tuple[datetime, UUID]:
    try:
        key = _key()
        if not isinstance(token, str) or len(token) > MAX_CURSOR_LENGTH or token.count(".") != 1:
            raise InvalidCursor
        encoded, signature = token.split(".", 1)
        raw = _b64decode(encoded)
        supplied_signature = _b64decode(signature)
        expected_signature = hmac.new(key, raw, hashlib.sha256).digest()
        if not hmac.compare_digest(supplied_signature, expected_signature):
            raise InvalidCursor
        payload = json.loads(raw.decode("utf-8"))
        if set(payload) != {"v", "owner", "created_at", "id", "limit", "sort"}:
            raise InvalidCursor
        if payload["v"] != 1 or payload["owner"] != str(owner_id):
            raise InvalidCursor
        if payload["limit"] != limit or payload["sort"] != "created_at_desc_id_desc":
            raise InvalidCursor
        created_at = datetime.fromisoformat(payload["created_at"])
        if created_at.tzinfo is None or created_at.utcoffset() is None:
            raise InvalidCursor
        account_id = UUID(payload["id"])
        return created_at.astimezone(timezone.utc), account_id
    except CursorKeyUnavailable:
        raise
    except InvalidCursor:
        raise
    except Exception:
        raise InvalidCursor from None


def encode_strategy_cursor(owner_id: UUID, created_at: datetime, strategy_id: UUID, limit: int) -> str:
    key = _key()
    if created_at.tzinfo is None or created_at.utcoffset() is None:
        raise ValueError("cursor timestamp must be timezone-aware")
    payload = {
        "v": 1,
        "scope": "strategy-list",
        "owner": str(owner_id),
        "created_at": created_at.astimezone(timezone.utc).isoformat(timespec="microseconds"),
        "id": str(strategy_id),
        "limit": limit,
        "sort": "created_at_desc_id_desc",
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    signature = hmac.new(key, raw, hashlib.sha256).digest()
    return f"{_b64encode(raw)}.{_b64encode(signature)}"


def decode_strategy_cursor(token: str, owner_id: UUID, limit: int) -> tuple[datetime, UUID]:
    try:
        key = _key()
        if not isinstance(token, str) or len(token) > MAX_CURSOR_LENGTH or token.count(".") != 1:
            raise InvalidCursor
        encoded, signature = token.split(".", 1)
        raw = _b64decode(encoded)
        supplied_signature = _b64decode(signature)
        expected_signature = hmac.new(key, raw, hashlib.sha256).digest()
        if not hmac.compare_digest(supplied_signature, expected_signature):
            raise InvalidCursor
        payload = json.loads(raw.decode("utf-8"))
        if set(payload) != {"v", "scope", "owner", "created_at", "id", "limit", "sort"}:
            raise InvalidCursor
        if payload["v"] != 1 or payload["scope"] != "strategy-list" or payload["owner"] != str(owner_id):
            raise InvalidCursor
        if payload["limit"] != limit or payload["sort"] != "created_at_desc_id_desc":
            raise InvalidCursor
        created_at = datetime.fromisoformat(payload["created_at"])
        if created_at.tzinfo is None or created_at.utcoffset() is None:
            raise InvalidCursor
        return created_at.astimezone(timezone.utc), UUID(payload["id"])
    except CursorKeyUnavailable:
        raise
    except InvalidCursor:
        raise
    except Exception:
        raise InvalidCursor from None


def encode_strategy_run_cursor(owner_id: UUID, strategy_id: UUID, created_at: datetime, run_id: UUID, limit: int) -> str:
    key = _key()
    if created_at.tzinfo is None or created_at.utcoffset() is None:
        raise ValueError("cursor timestamp must be timezone-aware")
    payload = {
        "v": 1,
        "scope": "strategy-runs",
        "owner": str(owner_id),
        "strategy_id": str(strategy_id),
        "created_at": created_at.astimezone(timezone.utc).isoformat(timespec="microseconds"),
        "id": str(run_id),
        "limit": limit,
        "sort": "created_at_desc_id_desc",
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    signature = hmac.new(key, raw, hashlib.sha256).digest()
    return f"{_b64encode(raw)}.{_b64encode(signature)}"


def decode_strategy_run_cursor(token: str, owner_id: UUID, strategy_id: UUID, limit: int) -> tuple[datetime, UUID]:
    try:
        key = _key()
        if not isinstance(token, str) or len(token) > MAX_CURSOR_LENGTH or token.count(".") != 1:
            raise InvalidCursor
        encoded, signature = token.split(".", 1)
        raw = _b64decode(encoded)
        supplied_signature = _b64decode(signature)
        expected_signature = hmac.new(key, raw, hashlib.sha256).digest()
        if not hmac.compare_digest(supplied_signature, expected_signature):
            raise InvalidCursor
        payload = json.loads(raw.decode("utf-8"))
        if set(payload) != {"v", "scope", "owner", "strategy_id", "created_at", "id", "limit", "sort"}:
            raise InvalidCursor
        if payload["v"] != 1 or payload["scope"] != "strategy-runs":
            raise InvalidCursor
        if payload["owner"] != str(owner_id) or payload["strategy_id"] != str(strategy_id):
            raise InvalidCursor
        if payload["limit"] != limit or payload["sort"] != "created_at_desc_id_desc":
            raise InvalidCursor
        created_at = datetime.fromisoformat(payload["created_at"])
        if created_at.tzinfo is None or created_at.utcoffset() is None:
            raise InvalidCursor
        return created_at.astimezone(timezone.utc), UUID(payload["id"])
    except CursorKeyUnavailable:
        raise
    except InvalidCursor:
        raise
    except Exception:
        raise InvalidCursor from None
