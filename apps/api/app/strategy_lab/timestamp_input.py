"""Strict timestamps for caller-supplied historical CSV/JSON evidence.

This boundary accepts RFC-3339-like ISO instants only. It intentionally does
not guess a timezone, parse locale-specific dates, or coerce dates into times.
"""
from __future__ import annotations

from datetime import datetime, timezone
import re

_INSTANT = re.compile(
    r"\A[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])\Z"
)


def parse_timestamp(value: object) -> datetime:
    """Return a UTC-aware instant or fail closed; never infer a local zone."""
    if type(value) is not str or len(value) > 40 or not _INSTANT.fullmatch(value):
        raise ValueError("timestamp must be an explicit ISO-8601 instant with timezone")
    if value.endswith("-00:00"):
        raise ValueError("unknown UTC offset is not accepted")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("timestamp timezone is required")
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError("invalid calendar timestamp") from exc
